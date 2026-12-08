import QtQuick
import Quickshell
import Quickshell.Io
import "Model.js" as Model

// Preflight's background half. Loaded when the shell starts, no window. It:
//   - writes nothing outside its own folders on its own: the post-update hook and the Update > Preflight
//     menu entry are added only when you press "Add both" on the panel's setup card,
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

  // The Known problems page's opt-in: include this computer's model in the GitHub search, then look again.
  function setHardwareLookups(on) {
    var p = oneShot.createObject(root, { command: argv(["set", "hardwareLookups", on ? "true" : "false"]) })
    p.exited.connect(function() { root.refresh(false); root.analyze() })
    p.running = true
  }

  // The setup card's two answers. Both refresh the status so the card goes away.
  function setUp(accept) {
    var p = oneShot.createObject(root, { command: argv([accept ? "install" : "setup-skip"]) })
    p.exited.connect(function() { root.refresh(false) })
    p.running = true
  }

  Process {
    id: statusProc
    stdout: StdioCollector {}
    onExited: function(exitCode) {
      root.checking = false
      var s = Model.parseStatus(stdout.text)
      root.status = s
      if (!s.ok) return
      // First run: one notification pointing at the setup card (the backend makes sure it's sent once).
      if (!s.setup.asked) welcomeProc.running = true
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

  Process {
    id: welcomeProc
    command: root.argv(["welcome"])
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
