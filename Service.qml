import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

// Preflight's background half. Loaded when the shell starts, no window. It:
//   - adds the post-update hook and the Update > Preflight menu entry (once, idempotent),
//   - looks for a pending Omarchy release every few hours (same pace as the built-in update icon),
//   - builds the report as soon as one appears,
//   - and sends one notification whenever the risk for that release changes.
// The panel reads everything it shows from here (the shell hands it this object as `service`).
Item {
  id: root

  // Set by the shell.
  property var shell: null
  property var manifest: null

  readonly property string pluginId: "io.github.cjdotson12.preflight"
  readonly property string pluginDir: decodeURIComponent(String(Qt.resolvedUrl(".")).replace(/^file:\/\//, "")).replace(/\/$/, "")
  readonly property string backend: pluginDir + "/backend/preflight.py"

  property var status: Model.parseStatus(null)
  property var report: ({ ok: false, error: "", sections: [] })
  property bool checking: false
  property bool analyzing: false
  property string analyzeError: ""
  // The release the last automatic analysis ran for, so a failure is not retried in a loop.
  property string _autoAnalyzedFor: ""

  readonly property int checkHours: status.ok ? status.config.checkHours : 6
  readonly property bool autoAnalyze: status.ok ? status.config.autoAnalyze : true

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

  function loadReport() { if (!reportProc.running) reportProc.running = true }

  function openPanel(view) {
    if (root.shell && typeof root.shell.summon === "function")
      root.shell.summon(root.pluginId, JSON.stringify({ view: view || "" }))
  }

  function dismissVerify() {
    oneShot.createObject(root, { command: argv(["dismiss-verify"]), running: true })
    var s = status
    s.verify = null
    status = s
    statusChanged()
  }

  // Records what is installed right now, then the caller starts the update.
  function beginUpdate(onReady) {
    var p = oneShot.createObject(root, { command: argv(["begin-update"]) })
    p.exited.connect(function() { if (onReady) onReady() })
    p.running = true
  }

  function run(command) {
    oneShot.createObject(root, { command: command, running: true })
  }

  Component {
    id: oneShot
    Process {
      id: proc
      onExited: proc.destroy()
    }
  }

  // Ways in that live outside the shell: the post-update hook and the menu row.
  Process {
    id: installProc
    command: root.argv(["install"])
    running: true
    stdout: StdioCollector {}
    onExited: function(exitCode) {
      var r = Model.lastJson(stdout.text)
      if (!r || r.ok !== true) console.warn("preflight: could not add the hook or menu entry:", stdout.text)
    }
  }

  Process {
    id: statusProc
    stdout: StdioCollector {}
    onExited: function(exitCode) {
      root.checking = false
      var s = Model.parseStatus(stdout.text)
      root.status = s
      if (!s.ok) return
      if (s.report && (!root.report.ok || root.report.target !== s.report.target || root.report.generatedAt !== s.report.generatedAt)) root.loadReport()
      if (s.report) notifyProc.running = true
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

  // Sends at most one notification per change in risk; the backend remembers what it sent.
  Process {
    id: notifyProc
    command: root.argv(["notify"])
  }

  IpcHandler {
    target: "preflight"
    function open(): void { root.openPanel("") }
    function refresh(): void { root.refresh(true) }
    function analyze(): void { root.analyze() }
  }

  Timer {
    interval: Math.max(1, root.checkHours) * 3600 * 1000
    running: true
    repeat: true
    onTriggered: root.refresh(true)
  }

  // First look shortly after the shell starts, from the cache when it is fresh.
  Timer {
    interval: 5000
    running: true
    onTriggered: root.refresh(false)
  }
}
