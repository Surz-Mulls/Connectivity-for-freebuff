import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: page
    property var status: ({})
    signal command(string name, var payload, var done)
    property var probe: ({})
    property var devices: []
    property var packages: []
    property string packageFilter: ""

    function refreshProbe(result) {
        page.probe = result || {}
        page.devices = (page.probe.devices || []).map(function (d) {
            return { label: d.serial + " · " + (d.state || "unknown")
                        + (d.model ? " · " + d.model : ""), serial: d.serial }
        })
        page.packages = (page.probe.packages || []).slice()
    }

    function filteredPackages() {
        var needle = page.packageFilter.toLowerCase()
        if (needle === "") return page.packages
        return page.packages.filter(function (name) {
            return name.toLowerCase().indexOf(needle) >= 0
        })
    }

    function startSession() {
        var device = deviceBox.currentIndex >= 0 ? page.devices[deviceBox.currentIndex] : null
        var pkg = packageBox.currentIndex >= 0
            ? filteredPackages()[packageBox.currentIndex] : null
        page.command("dex.start", {
            mode: modeBox.currentText,
            serial: device ? device.serial : null,
            package: pkg,
            audio: audioBox.checked
        })
    }

    Component.onCompleted: page.command("dex.probe", null, page.refreshProbe)

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        Text {
            text: "DeX Workspace"
            color: Theme.text
            font.pixelSize: Theme.fontheadline
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext
            font.pixelSize: Theme.fontbody
            text: "A supervised scrcpy/ADB workspace. Each card owns one process and UUID. "
                  + "Independent app windows are reported as unverified until an actual device "
                  + "session proves them; native Android desktop mode is never assumed on "
                  + "Android 15/HyperOS. Enabling ADB integration is an explicit, revocable choice."
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 172
            radius: Theme.radiusMd
            color: Theme.mantle
            GridLayout {
                anchors.fill: parent
                anchors.margins: 12
                columns: 4
                rowSpacing: 8
                columnSpacing: 8

                Text { text: "Device"; color: Theme.subtext }
                ComboBox {
                    id: deviceBox
                    Layout.fillWidth: true
                    model: page.devices
                    textRole: "label"
                }
                Text { text: "Mode"; color: Theme.subtext }
                ComboBox {
                    id: modeBox
                    Layout.fillWidth: true
                    model: ["virtual_display", "mirror", "wireless"]
                }

                Text { text: "App"; color: Theme.subtext }
                TextField {
                    id: packageFilterBox
                    Layout.fillWidth: true
                    placeholderText: "Filter packages (read-only adb package list)"
                    onTextChanged: {
                        page.packageFilter = text
                        packageBox.currentIndex = -1
                    }
                }
                ComboBox {
                    id: packageBox
                    Layout.fillWidth: true
                    model: page.packageFilter === ""
                        ? page.packages
                        : page.packages.filter(function (name) {
                            return name.toLowerCase().indexOf(page.packageFilter.toLowerCase()) >= 0
                        })
                }
                CheckBox {
                    id: audioBox
                    text: "Request output audio"
                    enabled: !!(page.probe.scrcpy && page.probe.scrcpy.supports_audio_source === true)
                }

                RowLayout {
                    Layout.columnSpan: 4
                    spacing: 8
                    Button {
                        text: "Probe capabilities"
                        onClicked: page.command("dex.probe", null, page.refreshProbe)
                    }
                    Button {
                        text: "Start window"
                        enabled: !!(page.status.privacy && page.status.privacy.adb_enabled)
                        onClicked: page.startSession()
                    }
                    Button {
                        text: "Start mirror"
                        enabled: !!(page.status.privacy && page.status.privacy.adb_enabled)
                        onClicked: page.command("dex.start", {
                            mode: "mirror",
                            serial: deviceBox.currentIndex >= 0
                                ? page.devices[deviceBox.currentIndex].serial : null
                        })
                    }
                    Button {
                        text: "Stop selected"
                        enabled: sessionList.currentIndex >= 0
                        onClicked: {
                            var sessions = page.status.dex ? page.status.dex.sessions || [] : []
                            if (sessionList.currentIndex >= 0 && sessions[sessionList.currentIndex])
                                page.command("dex.stop", {
                                    session_id: sessions[sessionList.currentIndex].session_id
                                })
                        }
                    }
                    Button {
                        text: "Stop all"
                        onClicked: page.command("dex.stop-all")
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext
            font.pixelSize: Theme.fontcaption
            text: page.probe.capabilities
                ? "virtual display: " + page.probe.capabilities.virtual_display
                  + " · app window: " + page.probe.capabilities.single_app_window
                  + " · independent windows: " + page.probe.capabilities.independent_app_windows
                  + " · audio: " + page.probe.capabilities.audio_forwarding
                  + " (live audio unverified) · wireless ADB: "
                  + page.probe.capabilities.wireless_adb
                : "Probe has not run."
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: Theme.radiusMd
            color: Theme.mantle
            ListView {
                id: sessionList
                anchors.fill: parent
                anchors.margins: 8
                clip: true
                spacing: 8
                model: page.status.dex && page.status.dex.sessions ? page.status.dex.sessions : []
                delegate: Rectangle {
                    width: sessionList.width
                    height: 92
                    radius: Theme.radiusSm
                    color: Theme.surface0
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 10
                        spacing: 4
                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                Layout.fillWidth: true
                                text: (modelData.package || "screen mirror")
                                      + " · " + modelData.mode + " · " + modelData.state
                                color: Theme.text
                                font.bold: true
                            }
                            Button {
                                text: "Stop"
                                onClicked: page.command("dex.stop", {
                                    session_id: modelData.session_id
                                })
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            wrapMode: Text.WrapAnywhere
                            color: Theme.subtext
                            font.family: Theme.fontMono
                            font.pixelSize: Theme.fontcaption
                            text: "id " + modelData.session_id + " · pid " + modelData.pid
                                  + " · audio " + modelData.audio
                                  + (modelData.error ? " · " + modelData.error : "")
                        }
                    }
                }
                Text {
                    anchors.centerIn: parent
                    visible: sessionList.count === 0
                    color: Theme.subtext
                    text: "No supervised windows. Probe a device, choose an app, then start."
                }
            }
        }
    }
}
