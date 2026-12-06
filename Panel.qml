import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Preflight's report window. Summoned, never in the bar:
//   omarchy-shell shell summon io.github.cjdotson12.preflight '{}'
//   omarchy-shell shell summon io.github.cjdotson12.preflight '{"view":"after"}'
// It reads everything from the service half (`service`), which the shell hands over on load.
//
// Two readers in mind: someone new to Linux, who needs to know whether to update and what to do,
// in plain words; and someone who wants the paths, versions and commands. The overview answers the
// first, every item carries a "what to do" line, and "Technical details" (T) reveals the rest.
Item {
  id: root

  // Set by the shell.
  property var shell: null
  property var manifest: null
  property var service: null

  property bool opened: false
  property string view: "report"       // "report" | "after"
  property int selected: 0             // 0 is the overview, then one row per section
  property double now: Date.now()
  property bool technical: false
  property string copied: ""           // the command just copied, for a moment

  readonly property var svc: service
  readonly property var status: svc ? svc.status : Model.parseStatus(null)
  readonly property bool hasTarget: status.ok && status.target !== ""
  readonly property bool reportCurrent: !!svc && svc.report.ok && hasTarget && svc.report.target === status.target
  readonly property var sections: reportCurrent ? Model.orderedSections(svc.report.sections) : []
  readonly property var summary: reportCurrent ? svc.report.summary : Model.parseSummary(null)
  readonly property var current: selected >= 1 && selected <= sections.length ? sections[selected - 1] : null
  readonly property var verify: status.ok ? status.verify : null
  readonly property string targetName: Model.shortVersion(status.target)

  readonly property color foreground: Commons.Color.popups.text
  readonly property color urgent: Commons.Color.urgent
  readonly property color accent: Commons.Color.accent
  readonly property color dim: Qt.darker(foreground, 1.45)
  readonly property string fontFamily: Style.font.family

  function glyph(cp) { return String.fromCodePoint(cp) }
  readonly property string planeGlyph: glyph(0xF05D5)
  readonly property string okGlyph: glyph(0xF05E0)
  readonly property string warnGlyph: glyph(0xF0026)
  readonly property string highGlyph: glyph(0xF0028)
  readonly property string infoGlyph: glyph(0xF02FC)
  readonly property string linkGlyph: glyph(0xF03CC)
  readonly property string closeGlyph: glyph(0xF0156)
  readonly property string copyGlyph: glyph(0xF018F)
  readonly property string overviewGlyph: glyph(0xF05D5)

  function sevGlyph(sev) { return sev === "high" ? highGlyph : (sev === "warn" ? warnGlyph : (sev === "ok" ? okGlyph : infoGlyph)) }
  function sevColor(sev) { return sev === "high" ? urgent : (sev === "warn" ? accent : (sev === "ok" ? foreground : dim)) }
  function riskSev(risk) { return risk === "high" ? "high" : (risk === "medium" ? "warn" : "ok") }

  // ---- panel contract -----------------------------------------------------------

  function open(payloadJson) {
    root.now = Date.now()
    root.view = Model.initialView(payloadJson, root.status)
    root.selected = 0
    root.technical = root.status.ok ? root.status.config.showTechnical : false
    root.opened = true
    if (svc) svc.refresh(false)
  }

  function close() { root.opened = false }

  function dismiss() {
    if (root.shell && typeof root.shell.hide === "function") root.shell.hide((root.manifest && root.manifest.id) || "io.github.cjdotson12.preflight")
    else close()
  }

  // ---- actions ------------------------------------------------------------------

  function runUpdate() {
    if (!svc || !hasTarget) return
    svc.beginUpdate(function() {
      svc.run(["omarchy-launch-floating-terminal-with-presentation", "omarchy-update"])
    })
    dismiss()
  }

  function restoreSnapshot() {
    if (!svc) return
    // limine-snapper-restore lists the snapshots and asks before touching anything.
    svc.run(["omarchy-launch-floating-terminal-with-presentation", "omarchy-snapshot restore"])
    dismiss()
  }

  function copy(text) {
    if (!svc || !text) return
    svc.run(["wl-copy", "--", text])
    root.copied = text
    copiedTimer.restart()
  }

  function setTechnical(on) {
    root.technical = on
    if (svc) svc.run(svc.argv(["set", "showTechnical", on ? "true" : "false"]))
  }

  function openUrl(u) {
    var safe = Model.safeUrl(u)
    if (safe !== "") Qt.openUrlExternally(safe)
  }

  function notesUrl() {
    for (var i = 0; i < sections.length; i++) if (sections[i].id === "notes") return sections[i].url
    return ""
  }

  function selectSection(id) {
    for (var i = 0; i < sections.length; i++) if (sections[i].id === id) { selected = i + 1; detail.contentY = 0; return }
  }

  function move(delta) {
    var count = sections.length + 1
    selected = Math.max(0, Math.min(count - 1, selected + delta))
    detail.contentY = 0
  }

  onSectionsChanged: if (selected > sections.length) selected = 0

  Timer { id: copiedTimer; interval: 1600; onTriggered: root.copied = "" }

  OverlayWindow {
    shown: root.opened
    WlrLayershell.namespace: "omarchy-preflight"

    Rectangle {
      anchors.fill: parent
      color: Commons.Color.menu.scrim
      MouseArea { anchors.fill: parent; onClicked: root.dismiss() }
    }

    Item {
      id: keyCatcher
      anchors.fill: parent
      focus: true

      Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape) { root.dismiss(); event.accepted = true }
        else if (event.key === Qt.Key_Down || event.key === Qt.Key_J) { root.move(1); event.accepted = true }
        else if (event.key === Qt.Key_Up || event.key === Qt.Key_K) { root.move(-1); event.accepted = true }
        else if (event.key === Qt.Key_PageDown) { detail.flick(0, -1600); afterFlick.flick(0, -1600); event.accepted = true }
        else if (event.key === Qt.Key_PageUp) { detail.flick(0, 1600); afterFlick.flick(0, 1600); event.accepted = true }
        else if (event.key === Qt.Key_T) { root.setTechnical(!root.technical); event.accepted = true }
        else if (event.key === Qt.Key_Tab && root.verify) { root.view = root.view === "after" ? "report" : "after"; event.accepted = true }
        else if (event.key === Qt.Key_R && root.view === "report" && root.svc) { root.svc.analyze(); event.accepted = true }
        else if (event.key === Qt.Key_U && root.view === "report" && root.hasTarget) { root.runUpdate(); event.accepted = true }
      }

      Rectangle {
        id: card
        anchors.centerIn: parent
        width: Math.min(parent.width - Style.space(64), Style.space(1000))
        height: Math.min(parent.height - Style.space(64), Style.space(740))
        radius: Style.cornerRadius * 2
        color: Commons.Color.popups.background
        border.width: Math.max(1, Style.normalBorderWidth)
        border.color: Commons.Color.popups.border

        // Clicks inside the card never reach the scrim.
        MouseArea { anchors.fill: parent; onClicked: {} }

        ColumnLayout {
          anchors.fill: parent
          anchors.margins: Style.space(20)
          spacing: Style.space(14)

          // ---- Header --------------------------------------------------------
          RowLayout {
            Layout.fillWidth: true
            spacing: Style.space(12)

            PlainText { text: root.planeGlyph; font.pixelSize: Style.font.display; color: root.accent }
            ColumnLayout {
              Layout.fillWidth: true
              spacing: Style.space(2)
              PlainText {
                Layout.fillWidth: true
                font.pixelSize: Style.font.title
                font.bold: true
                text: root.view === "after" && root.verify
                  ? "Omarchy " + Model.shortVersion(root.verify.to) + " is installed"
                  : (root.hasTarget ? "Omarchy " + root.targetName + " is ready to install"
                                    : (root.status.ok ? "Omarchy is up to date" : "Preflight"))
              }
              PlainText {
                Layout.fillWidth: true
                color: root.dim
                font.pixelSize: Style.font.bodySmall
                wrapMode: Text.Wrap
                text: {
                  var s = root.status
                  if (!root.svc) return "Preflight's background service isn't running. Turn the plugin off and on again: omarchy plugin enable io.github.cjdotson12.preflight"
                  if (!s.ok) return root.svc.checking ? "Checking for updates…" : (s.error || "Not checked yet")
                  if (root.view === "after" && root.verify) return "You updated from " + Model.shortVersion(root.verify.from) + ". Here's what Preflight checked afterwards."
                  var parts = []
                  if (s.current !== "") parts.push("You have " + Model.shortVersion(s.current))
                  var when = Model.ago(s.checkedAt, root.now)
                  if (when !== "") parts.push("checked " + when)
                  return parts.join(" · ")
                }
              }
            }

            // Next / last update switch, only once there is a "last".
            Row {
              visible: root.verify !== null
              spacing: Style.space(4)
              Repeater {
                model: [{ id: "report", label: "Next update" }, { id: "after", label: "Last update" }]
                CursorSurface {
                  required property var modelData
                  width: tabLabel.implicitWidth + Style.space(20)
                  height: Style.space(28)
                  radius: Style.cornerRadius
                  foreground: root.foreground
                  current: root.view === modelData.id
                  hasCursor: tabMouse.containsMouse
                  PlainText {
                    id: tabLabel
                    anchors.centerIn: parent
                    text: modelData.label
                    font.pixelSize: Style.font.bodySmall
                    font.bold: root.view === modelData.id
                    color: root.view === modelData.id ? root.foreground : root.dim
                  }
                  MouseArea { id: tabMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.view = modelData.id }
                }
              }
            }

            Rectangle {
              visible: root.view === "report" && root.reportCurrent && !root.svc.analyzing
              implicitWidth: riskText.implicitWidth + Style.space(18)
              implicitHeight: riskText.implicitHeight + Style.space(10)
              radius: height / 2
              color: "transparent"
              border.width: 1
              border.color: root.sevColor(root.riskSev(root.reportCurrent ? root.svc.report.risk : "low"))
              PlainText {
                id: riskText
                anchors.centerIn: parent
                text: root.reportCurrent ? Model.riskLabel(root.svc.report.risk) : ""
                color: parent.border.color
                font.pixelSize: Style.font.caption
                font.bold: true
              }
            }

            PanelActionButton {
              iconText: root.closeGlyph
              tooltipText: "Close (Esc)"
              foreground: root.dim
              onClicked: root.dismiss()
            }
          }

          PanelSeparator { Layout.fillWidth: true; foreground: root.foreground }

          // ---- Body: next update ---------------------------------------------------
          RowLayout {
            visible: root.view === "report"
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Style.space(16)

            // Left: the overview, then one row per section, worst first.
            Flickable {
              Layout.preferredWidth: Math.min(Style.space(320), card.width * 0.36)
              Layout.fillHeight: true
              contentHeight: sectionList.implicitHeight
              clip: true
              boundsBehavior: Flickable.StopAtBounds
              interactive: contentHeight > height

              Column {
                id: sectionList
                width: parent.width
                spacing: Style.space(2)

                NavRow {
                  width: sectionList.width
                  rowIndex: 0
                  glyphText: root.overviewGlyph
                  glyphColor: root.accent
                  title: "Overview"
                  subtitle: root.reportCurrent ? root.summary.verdict.split(".")[0] : "Start here"
                }
                Repeater {
                  model: root.sections
                  NavRow {
                    required property var modelData
                    required property int index
                    width: sectionList.width
                    rowIndex: index + 1
                    glyphText: root.sevGlyph(modelData.severity)
                    glyphColor: root.sevColor(modelData.severity)
                    title: modelData.title
                    subtitle: modelData.headline
                  }
                }
              }
            }

            Rectangle { Layout.fillHeight: true; width: 1; color: root.foreground; opacity: 0.12 }

            // Right: the overview, the selected section, or what's going on when there's no report yet.
            Flickable {
              id: detail
              Layout.fillWidth: true
              Layout.fillHeight: true
              contentHeight: detailCol.implicitHeight
              clip: true
              boundsBehavior: Flickable.StopAtBounds
              interactive: contentHeight > height

              Column {
                id: detailCol
                width: detail.width - Style.space(8)
                spacing: Style.space(14)

                // ---- no report yet
                PlainText {
                  visible: !root.reportCurrent
                  width: parent.width
                  wrapMode: Text.Wrap
                  color: root.svc && root.svc.analyzeError !== "" && !root.svc.analyzing ? root.urgent : root.dim
                  text: {
                    if (!root.svc) return ""
                    if (root.svc.analyzing) return "Downloading Omarchy " + root.targetName + " and comparing it with this computer. This takes a few seconds…"
                    if (root.svc.analyzeError !== "") return "The check didn't finish: " + root.svc.analyzeError + "\n\nPress Check to try again. You can still update without it."
                    if (root.hasTarget) return "Not checked yet. Press Check to see what this update changes on this computer."
                    if (root.status.ok) return "There's no Omarchy update waiting. When one arrives, Preflight compares it with this computer and sends you a notification saying whether it's safe to install and what will change."
                    return ""
                  }
                }
                Repeater {
                  model: !root.hasTarget && root.status.ok ? root.status.plugins : []
                  PlainText {
                    required property var modelData
                    width: detailCol.width
                    wrapMode: Text.Wrap
                    text: "Plugin " + modelData.id + " has an update (" + (modelData.commits === 1 ? "1 change" : modelData.commits + " changes") + "): omarchy plugin update " + modelData.id
                  }
                }

                // ---- overview
                Column {
                  visible: root.reportCurrent && root.selected === 0
                  width: parent.width
                  spacing: Style.space(16)

                  RowLayout {
                    width: parent.width
                    spacing: Style.space(10)
                    PlainText {
                      Layout.alignment: Qt.AlignTop
                      text: root.sevGlyph(root.riskSev(root.reportCurrent ? root.svc.report.risk : "low"))
                      color: root.sevColor(root.riskSev(root.reportCurrent ? root.svc.report.risk : "low"))
                      font.pixelSize: Style.font.title
                    }
                    PlainText {
                      Layout.fillWidth: true
                      wrapMode: Text.Wrap
                      text: root.summary.verdict
                      font.pixelSize: Style.font.title
                      font.bold: true
                    }
                  }

                  // The facts everyone asks: how big, will it restart, can I undo it.
                  Flow {
                    width: parent.width
                    spacing: Style.space(8)
                    Repeater {
                      model: {
                        var f = []
                        if (root.summary.download !== "") f.push({ text: root.summary.download, sev: "info" })
                        f.push(root.summary.restart ? { text: "Restart needed afterwards", sev: "warn" } : { text: "No restart needed", sev: "ok" })
                        f.push(root.summary.undo ? { text: "You can undo it", sev: "ok" } : { text: "Can't be undone", sev: "high" })
                        return f
                      }
                      Rectangle {
                        required property var modelData
                        implicitWidth: factRow.implicitWidth + Style.space(18)
                        implicitHeight: factRow.implicitHeight + Style.space(10)
                        radius: height / 2
                        color: "transparent"
                        border.width: 1
                        border.color: Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.2)
                        Row {
                          id: factRow
                          anchors.centerIn: parent
                          spacing: Style.space(6)
                          PlainText { text: root.sevGlyph(modelData.sev); color: root.sevColor(modelData.sev); font.pixelSize: Style.font.bodySmall }
                          PlainText { text: modelData.text; font.pixelSize: Style.font.bodySmall }
                        }
                      }
                    }
                  }

                  // What to do first, as a numbered list.
                  Column {
                    visible: root.summary.before.length > 0
                    width: parent.width
                    spacing: Style.space(10)
                    Heading { text: "Before you update" }
                    Repeater {
                      model: root.summary.before
                      ColumnLayout {
                        required property var modelData
                        required property int index
                        width: parent.width
                        spacing: Style.space(4)
                        PlainText { Layout.fillWidth: true; wrapMode: Text.Wrap; text: (index + 1) + ". " + modelData.title; font.bold: true }
                        PlainText { Layout.fillWidth: true; Layout.leftMargin: Style.space(20); wrapMode: Text.Wrap; text: modelData.action; color: root.foreground }
                        CommandBox { Layout.fillWidth: true; Layout.leftMargin: Style.space(20); command: modelData.command; visible: modelData.command !== "" }
                      }
                    }
                  }

                  // What will be different afterwards.
                  Column {
                    visible: root.summary.notice.length > 0
                    width: parent.width
                    spacing: Style.space(6)
                    Heading { text: "What you'll notice afterwards" }
                    Repeater {
                      model: root.summary.notice
                      PlainText { required property string modelData; width: parent.width; wrapMode: Text.Wrap; text: "•  " + modelData }
                    }
                    LinkText {
                      visible: root.summary.noticeMore > 0
                      text: "…and " + root.summary.noticeMore + " more. See What changes on this computer."
                      onActivated: root.selectSection("changes")
                    }
                  }

                  PlainText {
                    visible: root.summary.before.length === 0
                    width: parent.width
                    wrapMode: Text.Wrap
                    color: root.dim
                    text: "There's nothing you need to do first. When you're ready, press Update now: a terminal opens and asks you to confirm before anything starts."
                  }

                  // What the icons mean.
                  Column {
                    width: parent.width
                    spacing: Style.space(4)
                    Heading { text: "What the icons mean" }
                    Repeater {
                      model: Model.LEGEND
                      Row {
                        required property var modelData
                        spacing: Style.space(8)
                        PlainText { text: root.sevGlyph(modelData.severity); color: root.sevColor(modelData.severity); font.pixelSize: Style.font.bodySmall }
                        PlainText { text: modelData.label; color: root.dim; font.pixelSize: Style.font.bodySmall }
                      }
                    }
                    PlainText {
                      width: parent.width
                      wrapMode: Text.Wrap
                      color: root.dim
                      font.pixelSize: Style.font.bodySmall
                      text: "Pick a topic on the left for the details. Press T to show technical details (file paths, versions and the exact changes)."
                    }
                  }
                }

                // ---- one section
                Column {
                  visible: root.reportCurrent && root.current !== null
                  width: parent.width
                  spacing: Style.space(14)
                  PlainText {
                    width: parent.width
                    text: root.current ? root.current.title : ""
                    font.pixelSize: Style.font.heading
                    font.bold: true
                  }
                  PlainText {
                    visible: root.current !== null && root.current.explain !== ""
                    width: parent.width
                    wrapMode: Text.Wrap
                    color: root.dim
                    text: root.current ? root.current.explain : ""
                  }
                  Repeater {
                    model: root.current ? root.current.items : []
                    ItemRow { required property var modelData; width: detailCol.width; entry: modelData }
                  }
                  PlainText {
                    visible: root.current !== null && root.current.items.length === 0
                    width: parent.width
                    wrapMode: Text.Wrap
                    text: root.current ? root.current.headline + ". Nothing to do." : ""
                  }
                }
              }
            }
          }

          // ---- Body: after the last update ---------------------------------------
          Flickable {
            id: afterFlick
            visible: root.view === "after"
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentHeight: afterCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height
            Column {
              id: afterCol
              width: parent.width - Style.space(8)
              spacing: Style.space(14)
              PlainText {
                width: parent.width
                wrapMode: Text.Wrap
                font.pixelSize: Style.font.title
                font.bold: true
                text: root.verify ? (root.verify.ok ? "Everything Preflight checks came through the update." : "Something didn't come through the update.") : ""
              }
              Repeater {
                model: root.verify ? root.verify.items : []
                ItemRow { required property var modelData; width: afterCol.width; entry: modelData }
              }
              PlainText {
                visible: root.verify !== null && root.verify.canRestore
                width: parent.width
                wrapMode: Text.Wrap
                text: "If you'd rather go back: Omarchy took a snapshot just before this update. Restore snapshot opens a terminal that lists your snapshots; pick the one from before the update and confirm. " + (root.verify ? root.verify.restoreNote : "")
              }
            }
          }

          PanelSeparator { Layout.fillWidth: true; foreground: root.foreground }

          // ---- Actions -------------------------------------------------------------
          RowLayout {
            Layout.fillWidth: true
            spacing: Style.space(8)

            Button {
              visible: root.view === "report" && root.hasTarget
              text: "Update now"
              bordered: true
              foreground: root.foreground
              accent: root.accent
              tooltipText: "Opens a terminal that runs omarchy update. It asks you to confirm before anything starts (U)"
              onClicked: root.runUpdate()
            }
            Button {
              visible: root.view === "report" && root.hasTarget
              enabled: !!root.svc && !root.svc.analyzing
              text: root.svc && root.svc.analyzing ? "Checking…" : (root.reportCurrent ? "Check again" : "Check")
              foreground: root.foreground
              accent: root.accent
              tooltipText: "Compare the waiting update with this computer again (R)"
              onClicked: root.svc.analyze()
            }
            Button {
              visible: root.view === "report" && !root.hasTarget
              enabled: !!root.svc && !root.svc.checking
              text: root.svc && root.svc.checking ? "Checking…" : "Check for updates"
              foreground: root.foreground
              accent: root.accent
              onClicked: root.svc.refresh(true)
            }
            Button {
              visible: root.view === "after" && root.verify !== null && root.verify.canRestore
              text: "Restore snapshot…"
              bordered: true
              foreground: root.urgent
              accent: root.urgent
              tooltipText: "Opens the snapshot list in a terminal; nothing happens until you pick one and confirm"
              onClicked: root.restoreSnapshot()
            }
            Button {
              visible: root.view === "after" && root.verify !== null
              text: "Got it"
              foreground: root.foreground
              accent: root.accent
              tooltipText: "Hide this until the next update"
              onClicked: { root.svc.dismissVerify(); root.view = "report" }
            }
            Item { Layout.fillWidth: true }
            Button {
              text: root.technical ? "Hide technical details" : "Show technical details"
              foreground: root.dim
              accent: root.accent
              tooltipText: "File paths, versions, package names and the exact changes (T)"
              onClicked: root.setTechnical(!root.technical)
            }
            PanelActionButton {
              visible: root.view === "report" && root.notesUrl() !== ""
              iconText: root.linkGlyph
              tooltipText: "Full release notes on omarchy.org"
              foreground: root.dim
              onClicked: root.openUrl(root.notesUrl())
            }
          }
          PlainText {
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignRight
            color: root.dim
            font.pixelSize: Style.font.caption
            text: (root.view === "report" ? "↑↓ topics · " : "") + "PgUp/PgDn scroll · T technical details" + (root.verify ? " · Tab next/last update" : "") + " · Esc close"
          }
        }
      }
    }
  }

  // ---- Components -------------------------------------------------------------------

  component PlainText: Text {
    textFormat: Text.PlainText
    color: root.foreground
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
    elide: wrapMode === Text.NoWrap ? Text.ElideRight : Text.ElideNone
  }

  component Heading: PlainText {
    font.pixelSize: Style.font.caption
    font.bold: true
    font.capitalization: Font.AllUppercase
    font.letterSpacing: 1
    color: root.dim
  }

  component LinkText: PlainText {
    id: lt
    signal activated()
    color: root.accent
    font.underline: ltMouse.containsMouse
    MouseArea { id: ltMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: lt.activated() }
  }

  component NavRow: CursorSurface {
    id: nr
    property int rowIndex: 0
    property string glyphText: ""
    property color glyphColor: root.foreground
    property string title: ""
    property string subtitle: ""
    height: Style.space(52)
    radius: Style.cornerRadius
    foreground: root.foreground
    current: root.selected === rowIndex
    hasCursor: nrMouse.containsMouse
    MouseArea {
      id: nrMouse
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: { root.selected = nr.rowIndex; detail.contentY = 0 }
    }
    RowLayout {
      anchors.fill: parent
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(10)
      spacing: Style.space(10)
      PlainText { text: nr.glyphText; color: nr.glyphColor; font.pixelSize: Style.font.heading }
      ColumnLayout {
        Layout.fillWidth: true
        spacing: 0
        PlainText { Layout.fillWidth: true; text: nr.title; font.bold: root.selected === nr.rowIndex }
        PlainText { Layout.fillWidth: true; text: nr.subtitle; color: root.dim; font.pixelSize: Style.font.bodySmall }
      }
    }
  }

  // A command shown on its own line, with a button that copies it.
  component CommandBox: Rectangle {
    id: cb
    property string command: ""
    implicitHeight: cbRow.implicitHeight + Style.space(10)
    radius: Style.cornerRadius
    color: Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.06)
    RowLayout {
      id: cbRow
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(10)
      anchors.rightMargin: Style.space(4)
      spacing: Style.space(8)
      PlainText {
        Layout.fillWidth: true
        wrapMode: Text.WrapAnywhere
        text: cb.command
        font.pixelSize: Style.font.bodySmall
      }
      PlainText {
        visible: root.copied === cb.command
        text: "Copied"
        color: root.accent
        font.pixelSize: Style.font.caption
      }
      PanelActionButton {
        iconText: root.copyGlyph
        tooltipText: "Copy this command, then paste it in a terminal (Super + Enter opens one)"
        foreground: root.dim
        onClicked: root.copy(cb.command)
      }
    }
  }

  component ItemRow: ColumnLayout {
    id: ir
    property var entry: ({})
    spacing: Style.space(4)

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(8)
      PlainText {
        Layout.alignment: Qt.AlignTop
        text: root.sevGlyph(ir.entry.severity)
        color: root.sevColor(ir.entry.severity)
      }
      PlainText {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        text: ir.entry.title || ""
        font.bold: ir.entry.severity === "high" || ir.entry.severity === "warn"
        color: ir.entry.url !== "" ? root.accent : root.foreground
        font.underline: ir.entry.url !== "" && linkMouse.containsMouse
        MouseArea {
          id: linkMouse
          anchors.fill: parent
          enabled: ir.entry.url !== ""
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onClicked: root.openUrl(ir.entry.url)
        }
      }
    }
    PlainText {
      visible: (ir.entry.detail || "") !== ""
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(24)
      wrapMode: Text.Wrap
      text: ir.entry.detail || ""
      color: root.foreground
      opacity: 0.85
      font.pixelSize: Style.font.bodySmall
    }
    PlainText {
      visible: (ir.entry.action || "") !== ""
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(24)
      wrapMode: Text.Wrap
      text: "What to do: " + (ir.entry.action || "")
      color: ir.entry.severity === "high" ? root.urgent : root.accent
      font.pixelSize: Style.font.bodySmall
    }
    CommandBox {
      visible: (ir.entry.command || "") !== ""
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(24)
      command: ir.entry.command || ""
    }
    PlainText {
      visible: root.technical && (ir.entry.tech || "") !== ""
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(24)
      wrapMode: Text.WrapAnywhere
      text: ir.entry.tech || ""
      color: root.dim
      font.pixelSize: Style.font.caption
    }
  }
}
