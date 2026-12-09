import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Network assistant: saved NetworkManager profile metadata, one explicit activation and
// read-only USB-tether evidence. It never shows or requests stored Wi-Fi secrets, and it never
// enables tethering on the phone.
Item {
    id: page
    property var status: ({})
    signal command(string name, var payload, var done)
    property var network: status.network || ({})
    property var manager: network.manager || ({})
    property var profiles: network.profiles || []
    property var tether: network.usb_tether || []
    property var audio: status.audio || ({})
    property string audioSink: ""
    property string selectedUuid: ""
    property string hint: ""

    function refreshProfiles() {
        page.command("network.status", null, function (result) {
            page.selectedUuid = ""
        })
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            Text {
                text: "Network & tethering"
                color: Theme.text
                font.pixelSize: Theme.fontheadline
            }
            Item { Layout.fillWidth: true }
            Button {
                text: "Refresh"
                onClicked: page.refreshProfiles()
            }
        }

        Rectangle {
            Layout.fillWidth: true
            height: 52
            radius: Theme.radiusSm
            color: Theme.surface0
            Text {
                anchors.fill: parent
                anchors.margins: 10
                wrapMode: Text.WordWrap
                color: page.manager.available ? Theme.text : Theme.warn
                font.pixelSize: Theme.fontcaption
                text: page.manager.available
                    ? "NetworkManager is available through nmcli. Only profile names and UUIDs "
                      + "are read; stored secrets are never requested."
                    : "NetworkManager assistance unavailable: "
                      + (page.manager.reason || "not refreshed yet")
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: "Saved profile"; color: Theme.text }
            ComboBox {
                id: profileBox
                Layout.fillWidth: true
                model: page.profiles
                textRole: "name"
                onActivated: page.selectedUuid = (page.profiles[index] || {}).uuid || ""
            }
            Button {
                text: "Activate"
                enabled: page.selectedUuid !== ""
                onClicked: page.command("network.activate",
                    { uuid: page.selectedUuid },
                    function (result) {
                        page.selectedUuid = ""
                        page.refreshProfiles()
                    })
            }
        }

        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: page.profiles.length === 0
                ? "No saved Wi-Fi or wired profile was reported. Enable the phone hotspot on the "
                  + "phone, then refresh this page."
                : "Activate only a profile that you saved yourself. A local-only phone hotspot "
                  + "does not provide internet access."
        }

        Text {
            text: "USB network functions"
            color: Theme.text
            font.pixelSize: Theme.fontbody
        }
        Repeater {
            model: page.tether
            delegate: Rectangle {
                Layout.fillWidth: true
                height: 42
                radius: Theme.radiusSm
                color: Theme.surface0
                Text {
                    anchors.fill: parent
                    anchors.margins: 10
                    color: Theme.text
                    font.pixelSize: Theme.fontcaption
                    text: modelData.interface + " · " + modelData.driver + " · "
                          + modelData.state + " — " + modelData.detail
                }
            }
        }
        Text {
            visible: page.tether.length === 0
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "No USB tether interface was detected. Attach the phone and enable USB tethering "
                  + "in its network settings; the interface name is detected, never assumed."
        }

        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "Default route: " + (page.network.default_route ? "present" : "not present")
                  + ". Continuity's pairing and file transfer work without internet access; "
                  + "discovery stays local to the LAN or USB link. The app never opens a firewall "
                  + "port."
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: page.network.phone_guidance || ""
        }
        Text {
            text: "Bluetooth output audio"
            color: Theme.text
            font.pixelSize: Theme.fontbody
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: (page.audio.bluetooth && page.audio.bluetooth.available)
                ? "Paired/connected devices: " + (page.audio.devices || []).length
                  + ". Output route only; Continuity never pairs or records audio."
                : ((page.audio.bluetooth && page.audio.bluetooth.reason) ||
                   "Bluetooth audio status not available.")
        }
        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                Layout.fillWidth: true
                model: page.audio.sinks || []
                textRole: "name"
                onActivated: page.audioSink = (page.audio.sinks[index] || {}).name || ""
            }
            Button {
                text: "Use for output"
                enabled: page.audioSink !== ""
                onClicked: page.command("audio.route", { sink: page.audioSink },
                    function (result) {
                        page.hint = "Default output is now " + result.sink + "."
                        page.audioSink = ""
                    })
            }
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "Phone-as-microphone is a separate feature and is not implemented. "
                  + "Bluetooth route switching uses only sinks that PipeWire/PulseAudio reports."
        }

        Button {
            text: "Show native NetworkManager editor command"
            onClicked: page.command("network.ui", null, function (result) {
                page.hint = result.available ? "Run: " + result.command : result.message
            })
        }
        Text {
            visible: page.hint !== ""
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext
            font.pixelSize: Theme.fontcaption
            text: page.hint
        }

        Item { Layout.fillHeight: true }
    }
}
