import QtQuick
import QtQuick.Controls
import QtQuick.Dialogs
import QtQuick.Layouts

Item {
    id: page
    property var status: ({})
    property var command

    // FileDialog exposes a URL, not a filesystem path. Sending `file:///home/...` to a
    // filesystem API fails (and is unsafe on paths with spaces or unicode), so decode it once
    // here and pass only a real local path to the daemon.
    function localPath(url) {
        var value = url.toString()
        if (value.indexOf("file://") === 0) value = value.substring(7)
        try {
            return decodeURIComponent(value)
        } catch (error) {
            return value
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 16

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: 620
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                Text {
                    text: "Devices"
                    color: Theme.text
                    font.pixelSize: Theme.fontheadline
                    Layout.fillWidth: true
                }
                Button {
                    text: "Discover"
                    onClicked: page.command("pair.discover", { timeout: 3 })
                }
                Button {
                    text: "Show pairing QR"
                    onClicked: page.command("pair.begin", null, function (result) {
                        qrDialog.uri = result.uri || ""
                        qrDialog.qrPath = result.qr_svg || ""
                        qrDialog.host = result.host || ""
                        qrDialog.port = result.port || 0
                        qrDialog.open()
                    })
                }
            }

            Text {
                visible: (page.status.devices || []).length === 0
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Theme.subtext
                text: "No devices connected. Run the Android app, pair with the code below, and "
                      + "both sides must show the same 6 digits and 4 symbols."
            }

            Repeater {
                model: page.status.devices || []
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    height: modelData.media ? 238 : 190
                    radius: Theme.radiusMd
                    color: Theme.surface0
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: modelData.name || modelData.id
                                color: Theme.text
                                font.pixelSize: Theme.fonttitle
                                Layout.fillWidth: true
                            }
                            Text {
                                text: modelData.state
                                color: modelData.state === "connected" ? Theme.stateConnected
                                     : modelData.state === "unpaired" ? Theme.statePermissionRequired
                                     : Theme.overlay0
                                font.pixelSize: Theme.fontcaption
                            }
                        }
                        Text {
                            text: modelData.platform + " · " + modelData.address
                                  + (modelData.battery && modelData.battery.level !== null
                                     ? " · battery " + modelData.battery.level + "%" : "")
                                  + (modelData.rtt_ms !== null ? " · " + modelData.rtt_ms + " ms" : "")
                            color: Theme.subtext
                            font.pixelSize: Theme.fontcaption
                        }
                        // Real metadata reported by the phone's active MediaSession; hidden when
                        // nothing is playing. Transport buttons send allowlisted commands only.
                        Text {
                            visible: !!modelData.media
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            color: Theme.subtext
                            font.pixelSize: Theme.fontcaption
                            text: modelData.media
                                  ? (modelData.media.playing ? "▶ " : "⏸ ")
                                    + (modelData.media.title || modelData.media.app)
                                    + (modelData.media.artist ? " — " + modelData.media.artist : "")
                                  : ""
                        }
                        RowLayout {
                            visible: !!modelData.media
                            spacing: 6
                            Button {
                                text: "⏮"
                                onClicked: page.command("media.command",
                                    { fingerprint: modelData.fingerprint, command: "previous" })
                            }
                            Button {
                                text: modelData.media && modelData.media.playing ? "⏸" : "▶"
                                onClicked: page.command("media.command",
                                    { fingerprint: modelData.fingerprint, command: "play_pause" })
                            }
                            Button {
                                text: "⏭"
                                onClicked: page.command("media.command",
                                    { fingerprint: modelData.fingerprint, command: "next" })
                            }
                        }
                        RowLayout {
                            spacing: 8
                            Button {
                                text: "Ping"
                                onClicked: page.command("find.ping", { fingerprint: modelData.fingerprint })
                            }
                            Button {
                                text: "Ring"
                                onClicked: page.command("find.ring", { fingerprint: modelData.fingerprint, duration_s: 10 })
                            }
                            Button {
                                text: "Push clipboard"
                                onClicked: page.command("clipboard.push", { fingerprint: modelData.fingerprint })
                            }
                            Button {
                                text: "Send file…"
                                onClicked: fileDialog.open()
                            }
                            Button {
                                text: "Revoke"
                                onClicked: page.command("trust.revoke", { fingerprint: modelData.fingerprint })
                            }
                        }
                        RowLayout {
                            spacing: 8
                            Button {
                                text: "Take photo…"
                                enabled: modelData.state === "connected"
                                onClicked: page.command("camera.request", {
                                    fingerprint: modelData.fingerprint, mode: "photo" })
                            }
                            Button {
                                text: "Scan page…"
                                enabled: modelData.state === "connected"
                                onClicked: page.command("camera.request", {
                                    fingerprint: modelData.fingerprint, mode: "scan" })
                            }
                            Button {
                                text: "Push image"
                                enabled: modelData.state === "connected"
                                onClicked: page.command("clipboard.push_image", {
                                    fingerprint: modelData.fingerprint })
                            }
                        }
                    }
                    FileDialog {
                        id: fileDialog
                        title: "Send to " + modelData.name
                        fileMode: FileDialog.OpenFiles
                        onAccepted: {
                            var files = fileDialog.selectedFiles
                            for (var i = 0; i < files.length; i++) {
                                page.command("file.send", {
                                    fingerprint: modelData.fingerprint,
                                    path: page.localPath(files[i])
                                })
                            }
                        }
                    }
                }
            }
            Item { Layout.fillHeight: true }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: 320
            spacing: 8
            Text {
                text: "Paired (trust store)"
                color: Theme.text
                font.pixelSize: Theme.fonttitle
            }
            Repeater {
                model: page.status.trusted || []
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    height: 54
                    radius: Theme.radiusSm
                    color: Theme.mantle
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        Text {
                            text: modelData.name + (modelData.platform ? " (" + modelData.platform + ")" : "")
                            color: Theme.text
                            font.pixelSize: Theme.fontbody
                        }
                        Text {
                            text: modelData.fingerprint.substring(0, 24) + "…"
                            color: Theme.overlay0
                            font.family: Theme.fontMono
                            font.pixelSize: Theme.fontcaption
                        }
                    }
                }
            }
            Item { Layout.fillHeight: true }
        }
    }

    Dialog {
        id: qrDialog
        property string uri: ""
        property string qrPath: ""
        property string host: ""
        property int port: 0
        title: "Pair a phone"
        modal: true
        anchors.centerIn: parent
        width: 420
        ColumnLayout {
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Theme.text
                text: qrDialog.host !== ""
                      ? "Scan this with your phone camera and open the link in Continuity, or type the host and "
                        + "port shown here into the app. Then confirm the matching code on both devices."
                      : "This computer has no address a phone can open, so this QR is hidden. Join the same "
                        + "network and show the code again. A pairing link without a host is rejected by the phone."
            }
            Text {
                visible: qrDialog.host !== ""
                Layout.fillWidth: true
                color: Theme.text
                font.family: Theme.fontMono
                font.pixelSize: Theme.fontbody
                text: "Host  " + qrDialog.host
            }
            Text {
                visible: qrDialog.host !== ""
                Layout.fillWidth: true
                color: Theme.text
                font.family: Theme.fontMono
                font.pixelSize: Theme.fontbody
                text: "Port  " + qrDialog.port
            }
            Image {
                visible: qrDialog.host !== "" && qrDialog.qrPath !== ""
                Layout.preferredWidth: 260
                Layout.preferredHeight: 260
                source: qrDialog.qrPath !== "" ? "file://" + qrDialog.qrPath : ""
                fillMode: Image.PreserveAspectFit
            }
            Text {
                visible: qrDialog.host !== "" && qrDialog.uri !== ""
                Layout.fillWidth: true
                wrapMode: Text.WrapAnywhere
                color: Theme.subtext
                font.family: Theme.fontMono
                font.pixelSize: Theme.fontcaption
                text: qrDialog.uri
            }
            Button {
                text: "Close"
                onClicked: qrDialog.close()
            }
        }
    }
}
