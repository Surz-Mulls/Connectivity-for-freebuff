// Continuity desktop client. Pure QML: it is a client of the daemon's local HTTP bridge
// (token-guarded, loopback only) and holds no connection state of its own.
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: root
    width: 1020
    height: 700
    minimumWidth: 820
    minimumHeight: 560
    visible: true
    title: "Continuity"
    color: Theme.base
    palette.window: Theme.base
    palette.windowText: Theme.text
    palette.base: Theme.surface0
    palette.alternateBase: Theme.mantle
    palette.text: Theme.text
    palette.button: Theme.surface0
    palette.buttonText: Theme.text
    palette.highlight: Theme.accent
    palette.highlightedText: Theme.accentOn
    palette.placeholderText: Theme.overlay0

    property var status: ({})
    property var pendingPairing: null
    property var pendingTransfer: null
    property string apiToken: ""
    property int apiPort: 0
    property string lastError: ""
    property bool apiStatusReceived: false
    property string toast: ""

    function argValue(prefix) {
        var args = Qt.application.arguments
        for (var i = 0; i < args.length; i++) {
            if (args[i].indexOf(prefix) === 0)
                return args[i].substring(prefix.length)
        }
        return ""
    }

    function refresh() {
        if (apiPort === 0)
            return
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "http://127.0.0.1:" + apiPort + "/api/status")
        xhr.setRequestHeader("Authorization", "Bearer " + apiToken)
        xhr.onreadystatechange = function () {
            if (xhr.readyState !== 4)
                return
            if (xhr.status === 200) {
                try {
                    root.status = JSON.parse(xhr.responseText)
                    root.apiStatusReceived = true
                    root.lastError = ""
                    root.checkPrompts()
                } catch (e) {
                    root.lastError = "bad response: " + e
                }
            } else if (xhr.status !== 0) {
                root.lastError = "daemon refused the request (" + xhr.status + ")"
            } else {
                root.lastError = "daemon API connection failed (no HTTP response)"
            }
        }
        xhr.send()
    }

    function command(name, payload, done) {
        var body = { cmd: name }
        if (payload)
            for (var key in payload) body[key] = payload[key]
        var xhr = new XMLHttpRequest()
        xhr.open("POST", "http://127.0.0.1:" + apiPort + "/api/command")
        xhr.setRequestHeader("Authorization", "Bearer " + apiToken)
        xhr.setRequestHeader("Content-Type", "application/json")
        xhr.onreadystatechange = function () {
            if (xhr.readyState !== 4)
                return
            var parsed = null
            try { parsed = JSON.parse(xhr.responseText) } catch (e) { parsed = null }
            if (parsed && parsed.ok === false) {
                root.toast = name + ": " + parsed.code + " — " + parsed.message
            } else if (parsed && done) {
                done(parsed.result)
            }
            root.refresh()
        }
        xhr.send(JSON.stringify(body))
    }

    function checkPrompts() {
        root.pendingPairing = (status.pairing && status.pairing.pending && status.pairing.pending.length > 0)
            ? status.pairing.pending[0] : null
        // Pending approval offers live in status.pending_transfers — the daemon exposes them there
        // because the snapshot is the authoritative surface (they are not yet in state.transfers).
        var offers = status.pending_transfers || []
        root.pendingTransfer = offers.length > 0 ? offers[0] : null
    }

    // qml_launcher reads the daemon's private 0600 token file and injects its contents as
    // an in-process context property. The bearer token is never passed on the command line and
    // QML does not need permission to read arbitrary local files.
    Component.onCompleted: {
        var config = continuityApiConfig || ({})
        apiPort = Number(config.port || 0)
        apiToken = String(config.token || "")
        if (!apiPort || apiToken === "")
            lastError = "No daemon token. Start the daemon, then launch with desktop/run-continuity.sh."
        refresh()
    }

    Timer { interval: 1500; running: true; repeat: true; onTriggered: root.refresh() }
    Timer {
        id: toastTimer
        interval: 4000
        onTriggered: root.toast = ""
    }
    onToastChanged: if (toast !== "") toastTimer.restart()

    header: Rectangle {
        color: Theme.mantle
        height: 64
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            spacing: 16
            Rectangle {
                width: 34; height: 34; radius: 17
                color: (root.status.daemon ? Theme.ok : Theme.overlay0)
                Text {
                    anchors.centerIn: parent
                    text: "C"
                    color: Theme.base
                    font.bold: true
                    font.pixelSize: 18
                }
            }
            Column {
                Layout.fillWidth: true
                Text {
                    text: root.status.daemon ? root.status.daemon.device.name : "Continuity"
                    color: Theme.text
                    font.pixelSize: Theme.fonttitle
                    font.family: Theme.fontUi
                }
                Text {
                    text: root.status.daemon
                        ? "protocol v2 · port " + root.status.daemon.port + " · "
                          + root.status.daemon.capabilities.length + " capabilities"
                        : "daemon not reachable"
                    color: root.status.daemon ? Theme.subtext : Theme.error
                    font.pixelSize: Theme.fontcaption
                }
            }
            Button {
                text: (root.status.privacy && root.status.privacy.privacy_mode)
                      ? "Privacy mode: on" : "Privacy mode: off"
                onClicked: root.command("privacy.set",
                    { privacy_mode: !(root.status.privacy && root.status.privacy.privacy_mode) })
            }
            Button {
                text: "Run diagnostics"
                onClicked: root.command("diagnostics.run", null, function (result) {
                    root.toast = "Report: " + result.paths.markdown
                })
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        Rectangle {
            visible: root.lastError !== ""
            Layout.fillWidth: true
            height: visible ? 44 : 0
            radius: Theme.radiusSm
            color: Theme.surface0
            Text {
                anchors.centerIn: parent
                text: root.lastError
                color: Theme.error
                font.pixelSize: Theme.fontbody
            }
        }

        Rectangle {
            visible: root.pendingPairing !== null
            Layout.fillWidth: true
            height: visible ? 68 : 0
            radius: Theme.radiusMd
            color: Theme.surface0
            RowLayout {
                anchors.fill: parent
                anchors.margins: 12
                Text {
                    Layout.fillWidth: true
                    color: Theme.text
                    text: root.pendingPairing
                        ? "Pairing request from "
                          + (root.pendingPairing.device && root.pendingPairing.device.name
                             ? root.pendingPairing.device.name : root.pendingPairing.fingerprint.substring(0, 12) + "…")
                          + (root.pendingPairing.sas && root.pendingPairing.sas.digits
                             ? " — compare this code with the phone: " + root.pendingPairing.sas.digits
                             : " — confirm the code shown on the phone, then approve.")
                        : ""
                }
                Button {
                    text: "Approve"
                    onClicked: root.command("pair.approve",
                        { fingerprint: root.pendingPairing.fingerprint, accept: true })
                }
                Button {
                    text: "Deny"
                    onClicked: root.command("pair.approve",
                        { fingerprint: root.pendingPairing.fingerprint, accept: false })
                }
            }
        }

        Rectangle {
            visible: root.pendingTransfer !== null
            Layout.fillWidth: true
            height: visible ? 68 : 0
            radius: Theme.radiusMd
            color: Theme.surface0
            RowLayout {
                anchors.fill: parent
                anchors.margins: 12
                Text {
                    Layout.fillWidth: true
                    color: Theme.text
                    text: root.pendingTransfer
                        ? "Incoming file from " + root.pendingTransfer.peer + ": "
                          + root.pendingTransfer.name + " ("
                          + Math.round(root.pendingTransfer.size / 1024) + " KiB)"
                        : ""
                }
                Button {
                    text: "Accept"
                    onClicked: root.command("file.accept",
                        { transfer_id: root.pendingTransfer.transfer_id, accept: true })
                }
                Button {
                    text: "Decline"
                    onClicked: root.command("file.accept",
                        { transfer_id: root.pendingTransfer.transfer_id, accept: false })
                }
            }
        }

        TabBar {
            id: tabs
            Layout.fillWidth: true
            TabButton { text: "Devices" }
            TabButton { text: "Transfers" }
            TabButton { text: "Activity" }
            TabButton { text: "DeX Workspace" }
            TabButton { text: "Phone" }
            TabButton { text: "Network" }
            TabButton { text: "Tools" }
            TabButton { text: "Privacy" }
            TabButton { text: "Diagnostics" }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: tabs.currentIndex

            // ---------------------------------------------------------------- Devices
            DevicesPage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- Transfers
            TransfersPage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- Activity
            ActivityPage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- DeX
            DexPage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- Phone
            PhonePage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- Network
            NetworkPage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- Tools
            ToolsPage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- Privacy
            PrivacyPage { status: root.status; command: root.command }
            // ---------------------------------------------------------------- Diagnostics
            DiagnosticsPage { status: root.status; command: root.command }
        }
    }

    Rectangle {
        visible: root.toast !== ""
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottomMargin: 24
        width: Math.min(parent.width - 80, toastText.implicitWidth + 40)
        height: 44
        radius: Theme.radiusMd
        color: Theme.surface1
        Text {
            id: toastText
            anchors.centerIn: parent
            text: root.toast
            color: Theme.text
            font.pixelSize: Theme.fontbody
        }
    }
}
