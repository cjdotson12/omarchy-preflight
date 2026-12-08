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

  readonly property string chevronDown: glyph(0xF0140)
  readonly property string chevronRight: glyph(0xF0142)
  readonly property string downloadGlyph: glyph(0xF01DA)
  readonly property string restartGlyph: glyph(0xF0709)
  readonly property string undoGlyph: glyph(0xF054C)

  function tint(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  function firstSentence(t) { var i = t.indexOf(". "); return i < 0 ? t : t.slice(0, i + 1) }
  function restSentences(t) { var i = t.indexOf(". "); return i < 0 ? "" : t.slice(i + 2) }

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
    // The callback runs after this panel has closed, so it holds the service itself, not this panel's property.
    var service = svc
    service.beginUpdate(function() {
      service.run(["omarchy-launch-floating-terminal-with-presentation", "omarchy-update"])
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

  // The scroll area the keyboard moves: the report's details, or the last-update view.
  function pane() { return root.view === "after" ? afterFlick : detail }
  // PgUp/PgDn move exactly one screen, keeping a little of the previous one in view.
  function page(direction) { var p = pane(); p.scrollBy(direction * p.height * 0.85) }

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
        else if (event.key === Qt.Key_PageDown) { root.page(1); event.accepted = true }
        else if (event.key === Qt.Key_PageUp) { root.page(-1); event.accepted = true }
        else if (event.key === Qt.Key_Home) { root.pane().contentY = 0; event.accepted = true }
        else if (event.key === Qt.Key_End) { root.pane().scrollBy(root.pane().contentHeight); event.accepted = true }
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
            ScrollPane {
              Layout.preferredWidth: Math.min(Style.space(320), card.width * 0.36)
              Layout.fillHeight: true
              contentHeight: sectionList.implicitHeight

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
                  Column {
                    required property var modelData
                    required property int index
                    width: sectionList.width
                    spacing: Style.space(2)
                    // A heading each time the severity changes says what the icons below it mean.
                    Heading {
                      visible: index === 0 || root.sections[index - 1].severity !== modelData.severity
                      leftPadding: Style.space(10)
                      topPadding: Style.space(10)
                      bottomPadding: Style.space(2)
                      text: Model.groupLabel(modelData.severity)
                      color: modelData.severity === "high" ? root.urgent : root.dim
                    }
                    NavRow {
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
            }

            Rectangle { Layout.fillHeight: true; width: 1; color: root.foreground; opacity: 0.12 }

            // Right: the overview, the selected section, or what's going on when there's no report yet.
            ScrollPane {
              id: detail
              Layout.fillWidth: true
              Layout.fillHeight: true
              contentHeight: detailCol.implicitHeight

              Column {
                id: detailCol
                width: detail.width - Style.space(8)
                spacing: Style.space(14)

                // ---- first run: how to open Preflight later. Preflight never edits your menu or hotkeys itself,
                // so this shows the lines to paste and where.
                Rectangle {
                  id: introCard
                  visible: root.svc !== null && root.status.ok && !root.status.intro.seen && (root.selected === 0 || !root.reportCurrent)
                  width: parent.width
                  implicitHeight: introCol.implicitHeight + Style.space(28)
                  radius: Style.cornerRadius * 1.5
                  color: root.tint(root.accent, 0.08)
                  border.width: 1
                  border.color: root.tint(root.accent, 0.4)
                  ColumnLayout {
                    id: introCol
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: Style.space(14)
                    spacing: Style.space(10)
                    PlainText { text: "Opening Preflight"; font.bold: true; font.pixelSize: Style.font.heading }
                    PlainText {
                      Layout.fillWidth: true
                      wrapMode: Text.Wrap
                      font.pixelSize: Style.font.bodySmall
                      text: "When an update is ready, Preflight sends a notification: click it to come here. After an update, it checks your plugins on its own and tells you how it went."
                    }
                    PlainText {
                      Layout.fillWidth: true
                      wrapMode: Text.Wrap
                      font.pixelSize: Style.font.bodySmall
                      text: "To open it any time with Super + Alt + U, paste this line at the end of " + root.status.intro.bindingsPath + ". Preflight doesn't change that file itself."
                    }
                    CommandBox { Layout.fillWidth: true; command: root.status.intro.keybinding }
                    PlainText {
                      Layout.fillWidth: true
                      wrapMode: Text.Wrap
                      font.pixelSize: Style.font.bodySmall
                      color: root.dim
                      text: "Open the file with: omarchy launch editor " + root.status.intro.bindingsPath + ". Prefer the Omarchy menu? The README has the line for Update → Preflight."
                    }
                    Button {
                      text: "Got it"
                      bordered: true
                      foreground: root.foreground
                      accent: root.accent
                      tooltipText: "Hide this card. The README has these lines too"
                      onClicked: root.svc.introSeen()
                    }
                  }
                }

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
                  id: overviewCol
                  visible: root.reportCurrent && root.selected === 0
                  width: parent.width
                  spacing: Style.space(18)

                  readonly property string riskSevNow: root.riskSev(root.reportCurrent ? root.svc.report.risk : "low")

                  // The answer, big: is it safe?
                  Rectangle {
                    width: parent.width
                    implicitHeight: heroRow.implicitHeight + Style.space(28)
                    radius: Style.cornerRadius * 1.5
                    color: root.tint(overviewCol.riskSevNow === "high" ? root.urgent : root.accent, 0.10)
                    border.width: 1
                    border.color: root.tint(overviewCol.riskSevNow === "high" ? root.urgent : root.accent, 0.35)
                    RowLayout {
                      id: heroRow
                      anchors.left: parent.left
                      anchors.right: parent.right
                      anchors.verticalCenter: parent.verticalCenter
                      anchors.leftMargin: Style.space(16)
                      anchors.rightMargin: Style.space(16)
                      spacing: Style.space(14)
                      PlainText {
                        // "Safe, changes ahead" is still safe: a check, not a warning triangle.
                        text: overviewCol.riskSevNow === "high" ? root.highGlyph : root.okGlyph
                        color: overviewCol.riskSevNow === "high" ? root.urgent : root.accent
                        font.pixelSize: Style.font.display
                      }
                      ColumnLayout {
                        Layout.fillWidth: true
                        spacing: Style.space(2)
                        PlainText { Layout.fillWidth: true; wrapMode: Text.Wrap; text: root.firstSentence(root.summary.verdict); font.pixelSize: Style.font.title; font.bold: true }
                        PlainText { Layout.fillWidth: true; wrapMode: Text.Wrap; visible: text !== ""; text: root.restSentences(root.summary.verdict); color: root.dim }
                      }
                    }
                  }

                  // The three facts everyone asks: how big, will it restart, can I undo it.
                  RowLayout {
                    width: parent.width
                    spacing: Style.space(10)
                    StatTile {
                      visible: root.summary.download !== ""
                      glyphText: root.downloadGlyph
                      value: Model.splitFact(root.summary.download).value
                      label: Model.splitFact(root.summary.download).label
                    }
                    StatTile {
                      glyphText: root.restartGlyph
                      glyphColor: root.summary.restart ? root.accent : root.foreground
                      value: root.summary.restart ? "Restart" : "No restart"
                      label: root.summary.restart ? "needed afterwards" : "needed"
                    }
                    StatTile {
                      glyphText: root.undoGlyph
                      glyphColor: root.summary.undo ? root.foreground : root.urgent
                      value: root.summary.undo ? "Undo" : "No undo"
                      label: root.summary.undo ? "snapshot taken first" : "no snapshot set up"
                    }
                  }

                  // What to do first.
                  Column {
                    width: parent.width
                    spacing: Style.space(8)
                    Heading { text: "Before you update" }
                    RowLayout {
                      visible: root.summary.before.length === 0
                      width: parent.width
                      spacing: Style.space(10)
                      PlainText { text: root.okGlyph; Layout.alignment: Qt.AlignTop }
                      PlainText {
                        Layout.fillWidth: true
                        wrapMode: Text.Wrap
                        text: "Nothing to do. Press Update now when you're ready; it asks before it starts."
                      }
                    }
                    Repeater {
                      model: root.summary.before
                      Rectangle {
                        required property var modelData
                        required property int index
                        width: parent.width
                        implicitHeight: stepRow.implicitHeight + Style.space(20)
                        radius: Style.cornerRadius
                        color: root.tint(root.urgent, 0.08)
                        border.width: 1
                        border.color: root.tint(root.urgent, 0.4)
                        RowLayout {
                          id: stepRow
                          anchors.left: parent.left
                          anchors.right: parent.right
                          anchors.top: parent.top
                          anchors.margins: Style.space(10)
                          spacing: Style.space(10)
                          Rectangle {
                            Layout.alignment: Qt.AlignTop
                            implicitWidth: Style.space(24)
                            implicitHeight: Style.space(24)
                            radius: width / 2
                            color: root.urgent
                            PlainText { anchors.centerIn: parent; text: index + 1; font.bold: true; font.pixelSize: Style.font.bodySmall; color: Commons.Color.popups.background }
                          }
                          ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Style.space(6)
                            PlainText { Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData.title; font.bold: true }
                            PlainText { Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData.action; font.pixelSize: Style.font.bodySmall }
                            CommandBox { Layout.fillWidth: true; command: modelData.command; visible: modelData.command !== "" }
                          }
                        }
                      }
                    }
                  }

                  // What will be different afterwards: swaps drawn as before → after, the rest as short lines.
                  Column {
                    visible: root.summary.notice.length > 0
                    width: parent.width
                    spacing: Style.space(8)
                    Heading { text: "What you'll notice afterwards" }
                    Repeater {
                      model: root.summary.notice
                      Item {
                        required property var modelData
                        width: parent.width
                        implicitHeight: modelData.visual ? noticeVisual.implicitHeight : noticeLine.implicitHeight
                        VisualView { id: noticeVisual; visible: !!modelData.visual; width: parent.width; v: modelData.visual }
                        RowLayout {
                          id: noticeLine
                          visible: !modelData.visual
                          width: parent.width
                          spacing: Style.space(8)
                          PlainText { Layout.alignment: Qt.AlignTop; text: "•"; color: root.accent }
                          PlainText { Layout.fillWidth: true; wrapMode: Text.Wrap; text: modelData.text; font.pixelSize: Style.font.bodySmall }
                        }
                      }
                    }
                    LinkText {
                      visible: root.summary.noticeMore > 0
                      text: "+ " + root.summary.noticeMore + " more in What changes on this computer"
                      font.pixelSize: Style.font.bodySmall
                      onActivated: root.selectSection("changes")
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
                  Column {
                    width: parent.width
                    spacing: Style.space(8)
                    Repeater {
                      model: root.current ? root.current.items : []
                      ItemRow { required property var modelData; width: detailCol.width; entry: modelData }
                    }
                  }
                  // Hardware-specific issue searches are opt-in; this is the switch, next to the values it sends.
                  RowLayout {
                    visible: root.current !== null && root.current.id === "issues" && root.svc !== null
                             && root.current.items.some(function(i) { return i.title.indexOf("computers like yours") >= 0 })
                    spacing: Style.space(8)
                    Button {
                      text: root.status.config.hardwareLookups ? "Stop including my computer" : "Include my computer"
                      bordered: !root.status.config.hardwareLookups
                      foreground: root.foreground
                      accent: root.accent
                      enabled: root.svc !== null && !root.svc.analyzing
                      tooltipText: root.status.config.hardwareLookups
                        ? "Search GitHub for this release's regressions only"
                        : "Adds the values listed above to the GitHub issue search, then checks again"
                      onClicked: root.svc.setHardwareLookups(!root.status.config.hardwareLookups)
                    }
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
          ScrollPane {
            id: afterFlick
            visible: root.view === "after"
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentHeight: afterCol.implicitHeight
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
              Column {
                width: parent.width
                spacing: Style.space(8)
                Repeater {
                  model: root.verify ? root.verify.items : []
                  ItemRow { required property var modelData; width: afterCol.width; entry: modelData }
                }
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

  // A scroll area that moves with your hand, the way Omarchy's own menu does: a touchpad scrolls by exactly the
  // distance you move, and each wheel notch moves three lines, straight away. Qt's default turns each notch into
  // a short eased flick, which trails behind the wheel. A thin bar shows where you are when there's more.
  component ScrollPane: Flickable {
    id: sp
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    interactive: contentHeight > height
    readonly property real lineStep: Style.space(40)

    function scrollBy(dy) {
      var bottom = Math.max(0, contentHeight - height)
      contentY = Math.max(0, Math.min(bottom, contentY + dy))
    }

    WheelHandler {
      target: null
      acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
      onWheel: function(event) {
        if (sp.contentHeight <= sp.height) return
        var dy = event.pixelDelta.y !== 0 ? event.pixelDelta.y : event.angleDelta.y / 120 * sp.lineStep * 3
        sp.scrollBy(-dy)
        event.accepted = true
      }
    }

    Rectangle {
      parent: sp
      visible: sp.contentHeight > sp.height
      anchors.right: parent.right
      width: Style.space(3)
      radius: width / 2
      color: root.foreground
      opacity: sp.moving || sp.dragging ? 0.45 : 0.18
      height: Math.max(Style.space(24), sp.height * sp.height / Math.max(1, sp.contentHeight))
      y: (sp.height - height) * (sp.contentY / Math.max(1, sp.contentHeight - sp.height))
      Behavior on opacity { NumberAnimation { duration: 150 } }
    }
  }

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

  // A finding as a card. Anything that asks something of you stays open with a "What to do" box; the rest
  // shows a quiet "Nothing to do" tag and folds its explanation away (click to open, T opens everything).
  component ItemRow: Rectangle {
    id: ir
    property var entry: ({})
    readonly property bool act: Model.needsAction(entry)
    readonly property string rest: Model.actionRest(entry)
    readonly property bool hasMore: (entry.detail || "") !== "" || (!act && rest !== "") || (entry.command || "") !== ""
                                   || (entry.tech || "") !== ""
    property bool open: act || entry.severity === "high"
    readonly property bool showBody: open || root.technical
    readonly property color tone: root.sevColor(entry.severity)

    implicitHeight: irCol.implicitHeight + Style.space(20)
    radius: Style.cornerRadius
    color: entry.severity === "high" ? root.tint(root.urgent, 0.08) : root.tint(root.foreground, 0.04)
    border.width: entry.severity === "high" ? 1 : 0
    border.color: root.tint(root.urgent, 0.45)

    ColumnLayout {
      id: irCol
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.top: parent.top
      anchors.margins: Style.space(10)
      spacing: Style.space(8)

      Item {
        Layout.fillWidth: true
        implicitHeight: irHead.implicitHeight
        MouseArea {
          id: headMouse
          anchors.fill: parent
          hoverEnabled: true
          enabled: ir.entry.url !== "" || (ir.hasMore && !root.technical)
          cursorShape: Qt.PointingHandCursor
          onClicked: ir.entry.url !== "" ? root.openUrl(ir.entry.url) : (ir.open = !ir.open)
        }
        RowLayout {
          id: irHead
          width: parent.width
          spacing: Style.space(10)
          PlainText { Layout.alignment: Qt.AlignTop; text: root.sevGlyph(ir.entry.severity); color: ir.tone }
          ColumnLayout {
            Layout.fillWidth: true
            spacing: Style.space(2)
            PlainText {
              Layout.fillWidth: true
              wrapMode: Text.Wrap
              text: ir.entry.title || ""
              font.bold: ir.entry.severity === "high" || ir.entry.severity === "warn"
              color: ir.entry.url !== "" ? root.accent : root.foreground
              font.underline: ir.entry.url !== "" && headMouse.containsMouse
            }
            PlainText { visible: (ir.entry.meta || "") !== ""; text: ir.entry.meta || ""; color: root.dim; font.pixelSize: Style.font.caption }
          }
          Pill { visible: !ir.act && (ir.entry.action || "") !== ""; label: "Nothing to do"; Layout.alignment: Qt.AlignTop }
          PlainText {
            visible: ir.hasMore && !root.technical && ir.entry.url === ""
            Layout.alignment: Qt.AlignTop
            text: ir.open ? root.chevronDown : root.chevronRight
            color: root.dim
          }
        }
      }

      VisualView { visible: ir.entry.visual !== null && ir.entry.visual !== undefined; Layout.fillWidth: true; Layout.leftMargin: Style.space(26); v: ir.entry.visual || null }

      PlainText {
        visible: ir.showBody && (ir.entry.detail || "") !== ""
        Layout.fillWidth: true
        Layout.leftMargin: Style.space(26)
        wrapMode: Text.Wrap
        text: ir.entry.detail || ""
        color: root.dim
        font.pixelSize: Style.font.bodySmall
      }
      PlainText {
        visible: ir.showBody && !ir.act && ir.rest !== ""
        Layout.fillWidth: true
        Layout.leftMargin: Style.space(26)
        wrapMode: Text.Wrap
        text: ir.rest
        font.pixelSize: Style.font.bodySmall
      }

      // What to do, set apart so it's the one thing you read.
      Rectangle {
        visible: ir.act
        Layout.fillWidth: true
        Layout.leftMargin: Style.space(26)
        implicitHeight: actCol.implicitHeight + Style.space(14)
        radius: Style.cornerRadius
        color: root.tint(ir.entry.severity === "high" ? root.urgent : root.accent, 0.10)
        ColumnLayout {
          id: actCol
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.leftMargin: Style.space(10)
          anchors.rightMargin: Style.space(10)
          spacing: Style.space(2)
          PlainText { text: "What to do"; font.pixelSize: Style.font.caption; font.bold: true; color: ir.entry.severity === "high" ? root.urgent : root.accent }
          PlainText { Layout.fillWidth: true; wrapMode: Text.Wrap; text: ir.entry.action || ""; font.pixelSize: Style.font.bodySmall }
        }
      }

      CommandBox {
        visible: (ir.entry.command || "") !== "" && (ir.act || ir.showBody)
        Layout.fillWidth: true
        Layout.leftMargin: Style.space(26)
        command: ir.entry.command || ""
      }
      PlainText {
        visible: root.technical && (ir.entry.tech || "") !== ""
        Layout.fillWidth: true
        Layout.leftMargin: Style.space(26)
        wrapMode: Text.WrapAnywhere
        text: ir.entry.tech || ""
        color: root.dim
        font.pixelSize: Style.font.caption
      }
    }
  }

  // Before → after, chips, or a small table: whatever the finding carries.
  component VisualView: Column {
    id: vv
    property var v: null
    readonly property string kind: v ? v.kind : ""
    spacing: Style.space(6)

    Repeater {
      model: vv.kind === "swap" ? vv.v.swaps : []
      Flow {
        id: swapFlow
        required property var modelData
        readonly property var swap: modelData
        width: vv.width
        spacing: Style.space(6)
        Repeater {
          model: swapFlow.swap.from
          Chip { required property string modelData; label: modelData; struck: true }
        }
        PlainText { text: "→"; color: root.accent; height: Style.space(24); verticalAlignment: Text.AlignVCenter }
        Chip { label: swapFlow.swap.to; strong: true }
        PlainText {
          visible: swapFlow.swap.role !== ""
          text: swapFlow.swap.role
          color: root.dim
          height: Style.space(24)
          verticalAlignment: Text.AlignVCenter
          font.pixelSize: Style.font.bodySmall
        }
      }
    }

    Flow {
      visible: vv.kind === "chips"
      width: vv.width
      spacing: Style.space(6)
      Repeater {
        model: vv.kind === "chips" ? vv.v.items : []
        Chip { required property string modelData; label: modelData }
      }
      PlainText {
        visible: vv.kind === "chips" && vv.v.more > 0
        text: "+" + (vv.v ? vv.v.more : 0) + " more"
        color: root.dim
        height: Style.space(24)
        verticalAlignment: Text.AlignVCenter
        font.pixelSize: Style.font.bodySmall
      }
    }

    Repeater {
      model: vv.kind === "rows" ? vv.v.rows : []
      RowLayout {
        required property var modelData
        width: vv.width
        spacing: Style.space(12)
        Item {
          Layout.preferredWidth: modelData.keys !== "" ? Math.min(vv.width * 0.45, Style.space(250)) : Math.min(vv.width * 0.3, Style.space(150))
          Layout.alignment: Qt.AlignTop
          implicitHeight: modelData.keys !== "" ? caps.implicitHeight : rowName.implicitHeight
          KeyCaps { id: caps; visible: modelData.keys !== ""; combo: modelData.keys }
          PlainText { id: rowName; visible: modelData.keys === ""; width: parent.width; text: modelData.name; font.bold: true; font.pixelSize: Style.font.bodySmall; wrapMode: Text.Wrap }
        }
        PlainText { Layout.fillWidth: true; Layout.alignment: Qt.AlignTop; wrapMode: Text.Wrap; text: modelData.note; color: root.dim; font.pixelSize: Style.font.bodySmall }
        Pill { visible: modelData.tag !== ""; label: modelData.tag; tone: modelData.tag === "removed" ? root.urgent : root.accent; Layout.alignment: Qt.AlignTop }
      }
    }
    PlainText {
      visible: vv.kind === "rows" && vv.v.more > 0
      text: "+" + (vv.v ? vv.v.more : 0) + " more"
      color: root.dim
      font.pixelSize: Style.font.bodySmall
    }
  }

  component Chip: Rectangle {
    id: chip
    property string label: ""
    property bool struck: false
    property bool strong: false
    implicitWidth: chipText.implicitWidth + Style.space(16)
    implicitHeight: Style.space(24)
    radius: Style.cornerRadius
    color: chip.strong ? root.tint(root.accent, 0.16) : root.tint(root.foreground, chip.struck ? 0.04 : 0.08)
    PlainText {
      id: chipText
      anchors.centerIn: parent
      text: chip.label
      font.pixelSize: Style.font.bodySmall
      font.bold: chip.strong
      font.strikeout: chip.struck
      color: chip.strong ? root.accent : (chip.struck ? root.dim : root.foreground)
    }
  }

  component KeyCaps: Row {
    id: kc
    property string combo: ""
    spacing: Style.space(3)
    Repeater {
      model: Model.keyCaps(kc.combo)
      Rectangle {
        required property string modelData
        implicitWidth: Math.max(capText.implicitWidth + Style.space(10), implicitHeight)
        implicitHeight: capText.implicitHeight + Style.space(6)
        radius: Style.cornerRadius / 2
        color: root.tint(root.foreground, 0.08)
        border.width: 1
        border.color: root.tint(root.foreground, 0.22)
        PlainText { id: capText; anchors.centerIn: parent; text: modelData; font.pixelSize: Style.font.caption; font.bold: true }
      }
    }
  }

  component Pill: Rectangle {
    id: pill
    property string label: ""
    property color tone: root.dim
    implicitWidth: pillText.implicitWidth + Style.space(14)
    implicitHeight: pillText.implicitHeight + Style.space(4)
    radius: height / 2
    color: "transparent"
    border.width: 1
    border.color: root.tint(pill.tone, 0.5)
    PlainText { id: pillText; anchors.centerIn: parent; text: pill.label; color: pill.tone; font.pixelSize: Style.font.caption }
  }

  component StatTile: Rectangle {
    id: st
    property string glyphText: ""
    property color glyphColor: root.foreground
    property string value: ""
    property string label: ""
    Layout.fillWidth: true
    Layout.preferredWidth: 1
    implicitHeight: stRow.implicitHeight + Style.space(20)
    radius: Style.cornerRadius
    color: root.tint(root.foreground, 0.05)
    RowLayout {
      id: stRow
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      anchors.leftMargin: Style.space(12)
      anchors.rightMargin: Style.space(12)
      spacing: Style.space(10)
      PlainText { text: st.glyphText; color: st.glyphColor; font.pixelSize: Style.font.heading }
      ColumnLayout {
        Layout.fillWidth: true
        spacing: 0
        PlainText { Layout.fillWidth: true; text: st.value; font.bold: true }
        PlainText { Layout.fillWidth: true; text: st.label; color: root.dim; font.pixelSize: Style.font.bodySmall }
      }
    }
  }
}
