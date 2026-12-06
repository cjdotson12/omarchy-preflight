import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

Panel {
  id: root
  moduleName: "io.github.cjdotson12.preflight"
  ipcTarget: "preflight"
  manageIpc: false

  readonly property color foreground: bar ? bar.foreground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  readonly property color accent: Commons.Color.accent
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  function glyph(cp) { return String.fromCodePoint(cp) }
  readonly property string planeGlyph: glyph(0xF05D5)
  readonly property string okGlyph: glyph(0xF05E0)
  readonly property string warnGlyph: glyph(0xF0026)
  readonly property string highGlyph: glyph(0xF0028)
  readonly property string infoGlyph: glyph(0xF02FC)
  readonly property string openGlyph: glyph(0xF0140)
  readonly property string closedGlyph: glyph(0xF0142)
  readonly property string linkGlyph: glyph(0xF03CC)
  readonly property string closeGlyph: glyph(0xF0156)

  function sevGlyph(sev) { return sev === "high" ? highGlyph : (sev === "warn" ? warnGlyph : (sev === "ok" ? okGlyph : infoGlyph)) }
  function sevColor(sev) { return sev === "high" ? urgent : (sev === "warn" ? accent : (sev === "ok" ? foreground : dim)) }

  property alias service: svc
  Service {
    id: svc
    checkHours: root.setting("checkHours", 6)
    githubLookups: root.setting("githubLookups", true)
    autoAnalyze: root.setting("autoAnalyze", true)
  }

  readonly property var status: svc.status
  readonly property bool hasTarget: status.ok && status.target !== ""
  readonly property bool reportCurrent: svc.report.ok && hasTarget && svc.report.target === status.target
  readonly property var sections: reportCurrent ? Model.orderedSections(svc.report.sections) : []
  readonly property var barInfo: Model.barState(status, svc.analyzing)

  // Which section is expanded (by id) and which row has the keyboard cursor.
  property string expanded: ""
  property int cursor: -1
  property bool centredOnBar: false
  property double now: Date.now()

  visible: barInfo.visible || root.setting("showWhenUpToDate", false)
  implicitWidth: visible ? button.implicitWidth : 0
  implicitHeight: visible ? button.implicitHeight : 0

  function inMiddleOfBar() {
    var window = root.QsWindow.window
    if (!window) return false
    var vertical = root.bar && root.bar.vertical
    var at = root.mapToItem(null, root.width / 2, root.height / 2)
    var span = vertical ? window.height : window.width
    var middle = vertical ? at.y : at.x
    return span > 0 && middle > span / 3 && middle < span * 2 / 3
  }

  function openPanel() {
    root.centredOnBar = root.inMiddleOfBar()
    root.now = Date.now()
    root.open()
    if (root.centredOnBar) Qt.callLater(function() {
      if (root.opened && root.bar) root.bar.setCenterHoverRevealSuppressed(true)
    })
  }

  function togglePanel() { if (root.opened) root.close(); else root.openPanel() }

  onOpenedChanged: if (!opened && centredOnBar && bar) {
    bar.setCenterHoverRevealSuppressed(false)
  } else if (opened) {
    cursor = -1
    autoExpand()
    Qt.callLater(function() { keys.forceActiveFocus() })
  }

  // The worst section starts open, so the first thing you see is what matters. It also runs
  // when a report lands while the panel is open.
  function autoExpand() {
    for (var i = 0; i < sections.length; i++) if (sections[i].id === expanded) return
    expanded = sections.length > 0 && (sections[0].severity === "high" || sections[0].severity === "warn") ? sections[0].id : ""
  }
  onSectionsChanged: if (opened) autoExpand()

  function toggleSection(id) { expanded = expanded === id ? "" : id }

  function runUpdate() {
    if (!root.bar) return
    svc.beginUpdate(function() {
      root.bar.run("omarchy-launch-floating-terminal-with-presentation omarchy-update")
    })
    root.close()
  }

  function openUrl(u) {
    var safe = Model.safeUrl(u)
    if (safe !== "") Qt.openUrlExternally(safe)
  }

  IpcHandler {
    target: root.ipcTarget
    function open(): void { root.openPanel() }
    function close(): void { root.close() }
    function toggle(): void { root.togglePanel() }
    function refresh(): void { svc.refresh(true) }
    function analyze(): void { svc.analyze() }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.planeGlyph
    slotSize: Style.bar.statusSlot
    tooltipText: Model.tooltip(root.status, svc.analyzing)
    onPressed: function(buttonCode) {
      if (buttonCode === Qt.MiddleButton) svc.refresh(true)
      else root.togglePanel()
    }

    // Risk dot: red when the update would break something here, accent when worth a look.
    Rectangle {
      visible: ["high", "warn", "pending", "busy"].indexOf(root.barInfo.tone) >= 0
      width: Style.space(6)
      height: width
      radius: width / 2
      anchors.right: parent.right
      anchors.top: parent.top
      anchors.rightMargin: Math.max(0, (parent.width - Style.bar.iconSize) / 2 - Style.space(2))
      anchors.topMargin: Math.max(0, (parent.height - Style.bar.iconSize) / 2 - Style.space(1))
      color: root.barInfo.tone === "high" ? root.urgent : (root.barInfo.tone === "warn" ? root.accent : root.foreground)
      opacity: root.barInfo.tone === "busy" ? busyPulse.value : 1
      QtObject { id: busyPulse; property real value: 1 }
      SequentialAnimation {
        running: root.barInfo.tone === "busy" && Style.duration(1000) > 0
        loops: Animation.Infinite
        NumberAnimation { target: busyPulse; property: "value"; to: 0.3; duration: 700; easing.type: Easing.InOutSine }
        NumberAnimation { target: busyPulse; property: "value"; to: 1; duration: 700; easing.type: Easing.InOutSine }
        onStopped: busyPulse.value = 1
      }
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    centerOnBar: root.centredOnBar
    focusTarget: keys
    contentWidth: panel.fittedContentWidth(Style.space(420))
    contentHeight: panel.fittedContentHeight(column.implicitHeight, Style.space(640))

    Item {
      id: keys
      focus: true
      Keys.onPressed: function(event) {
        var n = root.sections.length
        if (event.key === Qt.Key_Escape) { root.close(); event.accepted = true }
        else if (event.key === Qt.Key_Down || event.key === Qt.Key_J) {
          root.cursor = n === 0 ? -1 : Math.min(n - 1, root.cursor + 1); event.accepted = true
        } else if (event.key === Qt.Key_Up || event.key === Qt.Key_K) {
          root.cursor = n === 0 ? -1 : Math.max(0, root.cursor - 1); event.accepted = true
        } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
          if (root.cursor >= 0 && root.cursor < n) root.toggleSection(root.sections[root.cursor].id)
          event.accepted = true
        } else if (event.key === Qt.Key_R) { svc.analyze(); event.accepted = true }
        else if (event.key === Qt.Key_U && root.hasTarget) { root.runUpdate(); event.accepted = true }
      }
    }

    Flickable {
      id: flick
      anchors.fill: parent
      contentWidth: width
      contentHeight: column.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      flickableDirection: Flickable.VerticalFlick
      interactive: contentHeight > height

      Column {
        id: column
        x: Style.space(2)
        width: flick.width - Style.space(4)
        spacing: Style.space(10)

        // ---- Header ----------------------------------------------------------
        RowLayout {
          width: parent.width
          spacing: Style.space(10)

          ColumnLayout {
            Layout.fillWidth: true
            spacing: Style.space(2)
            PlainText {
              Layout.fillWidth: true
              text: root.hasTarget ? "Omarchy " + Model.shortVersion(root.status.target)
                                   : (root.status.ok ? "Omarchy is up to date" : "Preflight")
              font.pixelSize: Style.font.title
              font.bold: true
            }
            PlainText {
              Layout.fillWidth: true
              color: root.dim
              font.pixelSize: Style.font.bodySmall
              wrapMode: Text.Wrap
              maximumLineCount: 2
              text: {
                var s = root.status
                if (!s.ok) return svc.checking ? "Checking for updates…" : (s.error || "Not checked yet")
                var parts = []
                if (s.current !== "") parts.push((root.hasTarget ? "You have " : "Version ") + Model.shortVersion(s.current))
                if (s.pending > 0) parts.push(s.pending === 1 ? "1 package update" : s.pending + " package updates")
                var when = Model.ago(s.checkedAt, root.now)
                if (when !== "") parts.push("checked " + when)
                return parts.join(" · ")
              }
            }
          }

          Rectangle {
            visible: root.reportCurrent && !svc.analyzing
            Layout.alignment: Qt.AlignTop
            implicitWidth: riskText.implicitWidth + Style.space(16)
            implicitHeight: riskText.implicitHeight + Style.space(8)
            radius: height / 2
            color: "transparent"
            border.width: 1
            border.color: root.sevColor(svc.report.risk === "high" ? "high" : (svc.report.risk === "medium" ? "warn" : "ok"))
            PlainText {
              id: riskText
              anchors.centerIn: parent
              text: Model.riskLabel(svc.report.risk)
              color: parent.border.color
              font.pixelSize: Style.font.caption
              font.bold: true
            }
          }
        }

        // ---- After an update: did everything survive? ---------------------------
        BorderSurface {
          visible: root.status.ok && root.status.verify !== null
          width: parent.width
          height: visible ? verifyCol.implicitHeight + Style.space(20) : 0
          radius: Style.cornerRadius
          color: Style.normalFill
          borderSpec: Border.controlSpec("normal", root.foreground, root.accent)

          ColumnLayout {
            id: verifyCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: Style.space(10)
            spacing: Style.space(6)
            RowLayout {
              Layout.fillWidth: true
              PlainText {
                Layout.fillWidth: true
                font.bold: true
                text: root.status.verify ? "Updated " + Model.shortVersion(root.status.verify.from) + " → " + Model.shortVersion(root.status.verify.to) : ""
              }
              PanelActionButton {
                iconText: root.closeGlyph
                tooltipText: "Dismiss"
                foreground: root.dim
                onClicked: svc.dismissVerify()
              }
            }
            Repeater {
              model: root.status.verify ? root.status.verify.items : []
              ItemRow { required property var modelData; Layout.fillWidth: true; entry: modelData }
            }
          }
        }

        // ---- Up to date --------------------------------------------------------
        Column {
          visible: root.status.ok && !root.hasTarget
          width: parent.width
          spacing: Style.space(6)
          PlainText {
            width: parent.width
            color: root.dim
            wrapMode: Text.Wrap
            text: "When a new Omarchy release shows up, Preflight downloads it, compares it with this machine, and tells you what it will change before you update."
          }
          Repeater {
            model: root.status.ok ? root.status.plugins : []
            PlainText {
              required property var modelData
              width: parent.width
              text: "Plugin " + modelData.id + ": " + (modelData.commits === 1 ? "1 new commit" : modelData.commits + " new commits")
            }
          }
        }

        // ---- Working / errors --------------------------------------------------
        PlainText {
          visible: svc.analyzing
          width: parent.width
          wrapMode: Text.Wrap
          color: root.dim
          text: "Downloading Omarchy " + Model.shortVersion(root.status.target) + " and comparing it with this machine…"
        }
        PlainText {
          visible: !svc.analyzing && svc.analyzeError !== ""
          width: parent.width
          wrapMode: Text.Wrap
          color: root.urgent
          text: "The check failed: " + svc.analyzeError
        }
        PlainText {
          visible: root.hasTarget && !root.reportCurrent && !svc.analyzing && svc.analyzeError === ""
          width: parent.width
          wrapMode: Text.Wrap
          color: root.dim
          text: "Not checked yet. Press Check to see what this update changes here."
        }

        // ---- Report ------------------------------------------------------------
        Column {
          visible: root.reportCurrent
          width: parent.width
          spacing: Style.space(2)
          Repeater {
            model: root.sections
            SectionBlock {
              required property var modelData
              required property int index
              width: parent.width
              block: modelData
              rowIndex: index
            }
          }
        }

        PanelSeparator { foreground: root.foreground }

        // ---- Actions -----------------------------------------------------------
        RowLayout {
          width: parent.width
          spacing: Style.space(8)

          Button {
            visible: root.hasTarget
            text: root.reportCurrent && svc.report.risk === "high" ? "Update anyway" : "Update now"
            bordered: true
            foreground: root.foreground
            accent: root.accent
            tooltipText: "Records what is installed, then runs omarchy update in a terminal (U)"
            onClicked: root.runUpdate()
          }
          Button {
            visible: root.hasTarget
            enabled: !svc.analyzing
            text: svc.analyzing ? "Checking…" : (root.reportCurrent ? "Check again" : "Check")
            foreground: root.foreground
            accent: root.accent
            tooltipText: "Compare the pending release with this machine (R)"
            onClicked: svc.analyze()
          }
          Button {
            visible: !root.hasTarget
            enabled: !svc.checking
            text: svc.checking ? "Checking…" : "Check for updates"
            foreground: root.foreground
            accent: root.accent
            onClicked: svc.refresh(true)
          }
          Item { Layout.fillWidth: true }
          PanelActionButton {
            readonly property string notesUrl: {
              for (var i = 0; i < root.sections.length; i++) if (root.sections[i].id === "notes") return root.sections[i].url
              return ""
            }
            visible: notesUrl !== ""
            iconText: root.linkGlyph
            tooltipText: "Release notes"
            foreground: root.dim
            onClicked: root.openUrl(notesUrl)
          }
        }
      }
    }
  }

  // ---- Components --------------------------------------------------------------

  component PlainText: Text {
    textFormat: Text.PlainText
    color: root.foreground
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
    elide: wrapMode === Text.NoWrap ? Text.ElideRight : Text.ElideNone
  }

  component SectionBlock: Column {
    id: sb
    property var block: ({ id: "", items: [] })
    property int rowIndex: 0
    readonly property bool isOpen: root.expanded === block.id
    spacing: Style.space(2)

    CursorSurface {
      width: parent.width
      height: Style.space(44)
      foreground: root.foreground
      hasCursor: root.cursor === sb.rowIndex || headMouse.containsMouse
      radius: Style.cornerRadius

      MouseArea {
        id: headMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: sb.block.items.length > 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: { root.cursor = sb.rowIndex; if (sb.block.items.length > 0) root.toggleSection(sb.block.id) }
      }

      RowLayout {
        anchors.fill: parent
        anchors.leftMargin: Style.space(8)
        anchors.rightMargin: Style.space(8)
        spacing: Style.space(10)

        PlainText {
          text: root.sevGlyph(sb.block.severity)
          color: root.sevColor(sb.block.severity)
          font.pixelSize: Style.font.heading
        }
        ColumnLayout {
          Layout.fillWidth: true
          spacing: 0
          PlainText { Layout.fillWidth: true; text: sb.block.title; font.bold: sb.block.severity === "high" }
          PlainText { Layout.fillWidth: true; text: sb.block.headline; color: root.dim; font.pixelSize: Style.font.bodySmall }
        }
        PlainText {
          visible: sb.block.items.length > 0
          text: sb.isOpen ? root.openGlyph : root.closedGlyph
          color: root.dim
        }
      }
    }

    Column {
      visible: sb.isOpen
      width: parent.width
      leftPadding: Style.space(30)
      spacing: Style.space(6)
      bottomPadding: Style.space(8)
      Repeater {
        model: sb.isOpen ? sb.block.items : []
        ItemRow { required property var modelData; width: sb.width - Style.space(30); entry: modelData }
      }
    }
  }

  component ItemRow: ColumnLayout {
    id: ir
    property var entry: ({})
    spacing: Style.space(1)

    RowLayout {
      Layout.fillWidth: true
      spacing: Style.space(6)
      PlainText {
        Layout.alignment: Qt.AlignTop
        text: root.sevGlyph(ir.entry.severity)
        color: root.sevColor(ir.entry.severity)
        font.pixelSize: Style.font.bodySmall
      }
      PlainText {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        text: ir.entry.title || ""
        font.pixelSize: Style.font.bodySmall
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
      Layout.leftMargin: Style.space(18)
      wrapMode: Text.Wrap
      text: ir.entry.detail || ""
      color: root.dim
      font.pixelSize: Style.font.caption
    }
    PlainText {
      visible: (ir.entry.action || "") !== ""
      Layout.fillWidth: true
      Layout.leftMargin: Style.space(18)
      wrapMode: Text.Wrap
      text: "→ " + (ir.entry.action || "")
      color: root.accent
      font.pixelSize: Style.font.caption
    }
  }
}
