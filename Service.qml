import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

// Runs backend/preflight.py and holds what the UI shows.
Item {
  id: root

  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "")).replace(/\/$/, "")
  readonly property string backend: pluginDir + "/backend/preflight.py"

  // From the widget settings.
  property int checkHours: 6
  property bool githubLookups: true
  property bool autoAnalyze: true

  property var status: ({ ok: false, error: "", pending: 0, target: "", current: "", plugins: [], report: null, verify: null })
  property var report: ({ ok: false, error: "", sections: [] })
  property bool checking: false
  property bool analyzing: false
  property string analyzeError: ""
  // The target the last automatic analysis ran for, so a failure is not retried in a loop.
  property string _autoAnalyzedFor: ""

  readonly property var env: githubLookups ? ({}) : ({ PREFLIGHT_NO_GITHUB: "1" })

  function argv(args) { return ["python3", backend].concat(args) }

  function refresh(fresh) {
    if (statusProc.running) return
    checking = true
    statusProc.command = argv(fresh ? ["status", "--fresh"] : ["status"])
    statusProc.running = true
  }

  function analyze() {
    if (analyzeProc.running) return
    analyzing = true
    analyzeError = ""
    analyzeProc.running = true
  }

  function loadReport() {
    if (!reportProc.running) reportProc.running = true
  }

  function dismissVerify() {
    oneShot.createObject(root, { command: argv(["dismiss-verify"]), running: true })
    var s = status
    s.verify = null
    status = s
    statusChanged()
  }

  // Records what is installed now, then the caller opens the update terminal.
  function beginUpdate(onReady) {
    var p = oneShot.createObject(root, { command: argv(["begin-update"]) })
    p.exited.connect(function() { if (onReady) onReady() })
    p.running = true
  }

  Component {
    id: oneShot
    Process {
      id: proc
      onExited: proc.destroy()
    }
  }

  Process {
    id: statusProc
    environment: root.env
    stdout: StdioCollector {}
    onExited: function(exitCode) {
      root.checking = false
      var s = Model.parseStatus(stdout.text)
      root.status = s
      if (!s.ok) return
      // A report exists for this target: load it for the panel.
      if (s.report && (!root.report.ok || root.report.target !== s.report.target || root.report.generatedAt !== s.report.generatedAt)) root.loadReport()
      // A new Omarchy release appeared and nothing has looked at it yet.
      if (root.autoAnalyze && s.target !== "" && !s.report && !root.analyzing && root._autoAnalyzedFor !== s.target) {
        root._autoAnalyzedFor = s.target
        root.analyze()
      }
    }
  }

  Process {
    id: analyzeProc
    command: root.argv(["analyze"])
    environment: root.env
    stdout: StdioCollector {}
    onExited: function(exitCode) {
      root.analyzing = false
      var r = Model.parseReport(stdout.text)
      if (r.ok) root.report = r
      else root.analyzeError = r.error
      root.refresh(false)
    }
  }

  Process {
    id: reportProc
    command: root.argv(["report"])
    stdout: StdioCollector {}
    onExited: function(exitCode) {
      var r = Model.parseReport(stdout.text)
      if (r.ok) root.report = r
    }
  }

  Timer {
    interval: Math.max(1, root.checkHours) * 3600 * 1000
    running: true
    repeat: true
    onTriggered: root.refresh(true)
  }

  // First look shortly after the shell starts, from the cache when it is fresh.
  Timer {
    interval: 4000
    running: true
    onTriggered: root.refresh(false)
  }
}
