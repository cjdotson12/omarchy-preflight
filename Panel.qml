import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

// Preflight's report window. Summoned, never in the bar:
//   omarchy-shell shell summon io.github.cjdotson12.preflight '{}'
//   omarchy-shell shell summon io.github.cjdotson12.preflight '{"view":"after"}'
// It reads everything from the service half (`service`), which the shell hands over on load.
Item {
  id: root

  // Set by the shell.
  property var shell: null
  property var manifest: null
  property var service: null

  property bool opened: false
  property string view: "report"       // "report" | "after"
  property int selected: 0
  property double now: Date.now()

  readonly property var svc: service
  readonly property var status: svc ? svc.status : Model.parseStatus(null)
  readonly property bool hasTarget: status.ok && status.target !== ""
  readonly property bool reportCurrent: !!svc && svc.report.ok && hasTarget && svc.report.target === status.target
  readonly property var sections: reportCurrent ? Model.orderedSections(svc.report.sections) : []
  readonly property var current: selected >= 0 && selected < sections.length ? sections[selected] : null
  readonly property var verify: status.ok ? status.verify : null

  readonly property color foreground: Commons.Color.popups.text
  readonly property color urgent: Commons.Color.urgent
  readonly property color accent: Commons.Color.accent
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property string fontFamily: Style.font.family

  function glyph(cp) { return String.fromCodePoint(cp) }
  readonly property string planeGlyph: glyph(0xF05D5)
  readonly property string okGlyph: glyph(0xF05E0)
  readonly property string warnGlyph: glyph(0xF0026)
  readonly property string highGlyph: glyph(0xF0028)
  readonly property string infoGlyph: glyph(0xF02FC)
  readonly property string linkGlyph: glyph(0xF03CC)
  readonly property string closeGlyph: glyph(0xF0156)

  function sevGlyph(sev) { return sev === "high" ? highGlyph : (sev === "warn" ? warnGlyph : (sev === "ok" ? okGlyph : infoGlyph)) }
  function sevColor(sev) { return sev === "high" ? urgent : (sev === "warn" ? accent : (sev === "ok" ? foreground : dim)) }
  function riskSev(risk) { return risk === "high" ? "high" : (risk === "medium" ? "warn" : "ok") }

  // ---- panel contract -----------------------------------------------------------

  function open(payloadJson) {
    root.now = Date.now()
    root.view = Model.initialView(payloadJson, root.status)
    root.selected = 0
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

  function openUrl(u) {
    var safe = Model.safeUrl(u)
    if (safe !== "") Qt.openUrlExternally(safe)
  }

  function notesUrl() {
    for (var i = 0; i < sections.length; i++) if (sections[i].id === "notes") return sections[i].url
    return ""
  }

  function move(delta) {
    if (sections.length === 0) return
    selected = Math.max(0, Math.min(sections.length - 1, selected + delta))
    detail.contentY = 0
  }

  onSectionsChanged: if (selected >= sections.length) selected = 0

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
        else if (event.key === Qt.Key_PageDown) { detail.flick(0, -1600); event.accepted = true }
        else if (event.key === Qt.Key_PageUp) { detail.flick(0, 1600); event.accepted = true }
        else if (event.key === Qt.Key_Tab && root.verify) { root.view = root.view === "after" ? "report" : "after"; event.accepted = true }
        else if (event.key === Qt.Key_R && root.view === "report" && root.svc) { root.svc.analyze(); event.accepted = true }
        else if (event.key === Qt.Key_U && root.view === "report" && root.hasTarget) { root.runUpdate(); event.accepted = true }
      }

      Rectangle {
        id: card
        anchors.centerIn: parent
        width: Math.min(parent.width - Style.space(64), Style.space(960))
        height: Math.min(parent.height - Style.space(64), Style.space(720))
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
                  : (root.hasTarget ? "Omarchy " + Model.shortVersion(root.status.target) + " is ready"
                                    : (root.status.ok ? "Omarchy is up to date" : "Preflight"))
              }
              PlainText {
                Layout.fillWidth: true
                color: root.dim
                font.pixelSize: Style.font.bodySmall
                text: {
                  var s = root.status
                  if (!root.svc) return "The Preflight service isn't running. Re-enable the plugin."
                  if (!s.ok) return root.svc.checking ? "Checking for updates…" : (s.error || "Not checked yet")
                  if (root.view === "after" && root.verify) return "Updated from " + Model.shortVersion(root.verify.from) + ". Here's what survived."
                  var parts = []
                  if (s.current !== "") parts.push((root.hasTarget ? "You have " : "Version ") + Model.shortVersion(s.current))
                  if (s.pending > 0) parts.push(s.pending === 1 ? "1 package update" : s.pending + " package updates")
                  var when = Model.ago(s.checkedAt, root.now)
                  if (when !== "") parts.push("checked " + when)
                  return parts.join(" · ")
                }
              }
            }

            // Before / after switch, only once there is an "after".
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

          // ---- Body: report ----------------------------------------------------
          RowLayout {
            visible: root.view === "report"
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Style.space(16)

            // Left: one row per section, worst first.
            Flickable {
              Layout.preferredWidth: Math.min(Style.space(320), card.width * 0.38)
              Layout.fillHeight: true
              contentHeight: sectionList.implicitHeight
              clip: true
              boundsBehavior: Flickable.StopAtBounds
              interactive: contentHeight > height

              Column {
                id: sectionList
                width: parent.width
                spacing: Style.space(2)
                Repeater {
                  model: root.sections
                  CursorSurface {
                    required property var modelData
                    required property int index
                    width: sectionList.width
                    height: Style.space(50)
                    radius: Style.cornerRadius
                    foreground: root.foreground
                    current: root.selected === index
                    hasCursor: rowMouse.containsMouse
                    MouseArea {
                      id: rowMouse
                      anchors.fill: parent
                      hoverEnabled: true
                      cursorShape: Qt.PointingHandCursor
                      onClicked: { root.selected = index; detail.contentY = 0 }
                    }
                    RowLayout {
                      anchors.fill: parent
                      anchors.leftMargin: Style.space(10)
                      anchors.rightMargin: Style.space(10)
                      spacing: Style.space(10)
                      PlainText { text: root.sevGlyph(modelData.severity); color: root.sevColor(modelData.severity); font.pixelSize: Style.font.heading }
                      ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 0
                        PlainText { Layout.fillWidth: true; text: modelData.title; font.bold: root.selected === index }
                        PlainText { Layout.fillWidth: true; text: modelData.headline; color: root.dim; font.pixelSize: Style.font.bodySmall }
                      }
                    }
                  }
                }
              }
            }

            Rectangle { Layout.fillHeight: true; width: 1; color: root.foreground; opacity: 0.12 }

            // Right: the selected section in full, or the state when there's nothing to show yet.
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
                width: detail.width
                spacing: Style.space(12)

                PlainText {
                  visible: root.current !== null
                  width: parent.width
                  text: root.current ? root.current.title : ""
                  font.pixelSize: Style.font.heading
                  font.bold: true
                }
                Repeater {
                  model: root.current ? root.current.items : []
                  ItemRow { required property var modelData; width: detailCol.width; entry: modelData }
                }
                PlainText {
                  visible: root.current !== null && root.current.items.length === 0
                  width: parent.width
                  color: root.dim
                  wrapMode: Text.Wrap
                  text: root.current ? root.current.headline + "." : ""
                }

                PlainText {
                  visible: root.sections.length === 0
                  width: parent.width
                  wrapMode: Text.Wrap
                  color: root.svc && root.svc.analyzeError !== "" && !root.svc.analyzing ? root.urgent : root.dim
                  text: {
                    if (!root.svc) return ""
                    if (root.svc.analyzing) return "Downloading Omarchy " + Model.shortVersion(root.status.target) + " and comparing it with this machine…"
                    if (root.svc.analyzeError !== "") return "The check failed: " + root.svc.analyzeError
                    if (root.hasTarget) return "Not checked yet. Press Check to see what this update changes here."
                    if (root.status.ok) return "When a new Omarchy release shows up, Preflight downloads it, compares it with this machine, and tells you what it will change before you update. You'll get a notification."
                    return ""
                  }
                }
                Repeater {
                  model: !root.hasTarget && root.status.ok ? root.status.plugins : []
                  PlainText {
                    required property var modelData
                    width: detailCol.width
                    text: "Plugin " + modelData.id + ": " + (modelData.commits === 1 ? "1 new commit" : modelData.commits + " new commits")
                  }
                }
              }
            }
          }

          // ---- Body: after the last update ---------------------------------------
          Flickable {
            visible: root.view === "after"
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentHeight: afterCol.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height
            Column {
              id: afterCol
              width: parent.width
              spacing: Style.space(12)
              Repeater {
                model: root.verify ? root.verify.items : []
                ItemRow { required property var modelData; width: afterCol.width; entry: modelData }
              }
              PlainText {
                visible: root.verify !== null && root.verify.canRestore
                width: parent.width
                wrapMode: Text.Wrap
                color: root.dim
                text: "Omarchy took a snapshot before this update. Restoring it puts the whole system back the way it was; you choose the snapshot and confirm in a terminal."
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
              text: root.reportCurrent && root.svc.report.risk === "high" ? "Update anyway" : "Update now"
              bordered: true
              foreground: root.foreground
              accent: root.accent
              tooltipText: "Runs omarchy update in a terminal, which asks before it starts (U)"
              onClicked: root.runUpdate()
            }
            Button {
              visible: root.view === "report" && root.hasTarget
              enabled: !!root.svc && !root.svc.analyzing
              text: root.svc && root.svc.analyzing ? "Checking…" : (root.reportCurrent ? "Check again" : "Check")
              foreground: root.foreground
              accent: root.accent
              tooltipText: "Compare the pending release with this machine (R)"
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
              tooltipText: "Opens the snapshot picker in a terminal"
              onClicked: root.restoreSnapshot()
            }
            Button {
              visible: root.view === "after" && root.verify !== null
              text: "Dismiss"
              foreground: root.foreground
              accent: root.accent
              onClicked: { root.svc.dismissVerify(); root.view = "report" }
            }
            Item { Layout.fillWidth: true }
            PlainText {
              text: (root.view === "report" ? "↑↓ sections · " : "") + "PgUp/PgDn scroll" + (root.verify ? " · Tab next/last update" : "") + " · Esc close"
              color: root.dim
              font.pixelSize: Style.font.caption
            }
            PanelActionButton {
              visible: root.view === "report" && root.notesUrl() !== ""
              iconText: root.linkGlyph
              tooltipText: "Release notes"
              foreground: root.dim
              onClicked: root.openUrl(root.notesUrl())
            }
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

  component ItemRow: ColumnLayout {
    id: ir
    property var entry: ({})
    spacing: Style.space(2)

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
        font.bold: ir.entry.severity === "high"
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
      color: root.dim
      font.pixelSize: Style.font.bodySmall
    }
    PlainText {
      visible: (ir.entry.action || "") !== ""
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(24)
      wrapMode: Text.Wrap
      text: "→ " + (ir.entry.action || "")
      color: root.accent
      font.pixelSize: Style.font.bodySmall
    }
  }
}
