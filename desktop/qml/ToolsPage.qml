import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Webcam, notes, photo shelf and honest peripheral probes. Every action is explicit and the
// displayed state comes from the daemon snapshot; this page keeps no connection state.
Item {
    id: page
    property var status: ({})
    property var devices: status.devices || []
    signal command(string name, var payload, var done)
    property string fingerprint: ""
    property string noteTitle: ""
    property string noteBody: ""
    property string noteDueAt: ""
    property string statusLine: ""
    property var photos: []
    property var probeResult: ({})

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        Text {
            text: "Tools and local-first features"
            color: Theme.text
            font.pixelSize: Theme.fontheadline
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "Webcam and advanced hardware paths report exactly what is installed. They never "
                  + "load modules, change permissions or start a camera silently."
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: "Device"; color: Theme.text }
            ComboBox {
                Layout.fillWidth: true
                model: page.devices
                textRole: "name"
                onActivated: page.fingerprint = (page.devices[index] || {}).fingerprint || ""
            }
        }

        // ------------------------------------------------------------ webcam
        GroupBox {
            Layout.fillWidth: true
            title: "Phone as webcam"
            ColumnLayout {
                anchors.fill: parent
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: Theme.subtext
                    text: "scrcpy: " + ((page.status.webcam || {}).scrcpy || {}).version
                          + " · camera source: "
                          + (((page.status.webcam || {}).scrcpy || {}).camera_source ? "yes" : "no")
                          + " · v4l2loopback: "
                          + ((page.status.webcam || {}).v4l2loopback ? "loaded" : "not loaded")
                          + " · ADB authorized: "
                          + (((page.status.webcam || {}).adb || {}).authorized ? "yes" : "no")
                }
                Repeater {
                    model: (page.status.webcam || {}).video_devices || []
                    Text { text: modelData.device + " — " + modelData.name; color: Theme.subtext }
                }
                RowLayout {
                    TextField {
                        id: webcamDevice
                        Layout.fillWidth: true
                        placeholderText: "/dev/video10"
                        text: "/dev/video10"
                    }
                    Button {
                        text: "Refresh"
                        onClicked: page.command("webcam.status", null, function (result) {
                            page.statusLine = result.running ? "Camera session is running" : "Camera stopped"
                        })
                    }
                    Button {
                        text: "Start camera"
                        enabled: webcamDevice.text.length > 0
                        onClicked: page.command("webcam.start",
                            { device: webcamDevice.text }, function (result) {
                                page.statusLine = result.message || "Camera started"
                            })
                    }
                    Button {
                        text: "Stop"
                        onClicked: page.command("webcam.stop", null, function (result) {
                            page.statusLine = "Camera session stopped"
                        })
                    }
                }
                Text {
                    visible: ((page.status.webcam || {}).last_error || "") !== ""
                    text: (page.status.webcam || {}).last_error || ""
                    color: Theme.error
                }
            }
        }

        // ------------------------------------------------------------ peripherals
        GroupBox {
            Layout.fillWidth: true
            title: "Capability probes"
            ColumnLayout {
                anchors.fill: parent
                RowLayout {
                    Button {
                        text: "Second screen"
                        onClicked: page.command("peripherals.probe", { kind: "second_screen" },
                            function (result) { page.probeResult = result })
                    }
                    Button {
                        text: "Quick Share"
                        onClicked: page.command("peripherals.probe", { kind: "quick_share" },
                            function (result) { page.probeResult = result })
                    }
                    Button {
                        text: "Wi-Fi Direct"
                        onClicked: page.command("peripherals.probe", { kind: "wifi_direct" },
                            function (result) { page.probeResult = result })
                    }
                    Button {
                        text: "Microphone"
                        onClicked: page.command("peripherals.probe", { kind: "microphone" },
                            function (result) { page.probeResult = result })
                    }
                }
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    color: (page.probeResult.status === "blocked") ? Theme.warn : Theme.subtext
                    text: page.probeResult.reason || "Choose a probe to see its real state."
                }
            }
        }

        // ------------------------------------------------------------ notes
        GroupBox {
            Layout.fillWidth: true
            title: "Local notes and to-dos"
            ColumnLayout {
                anchors.fill: parent
                RowLayout {
                    TextField {
                        Layout.fillWidth: true
                        placeholderText: "Title"
                        text: page.noteTitle
                        onTextChanged: page.noteTitle = text
                    }
                    TextField {
                        Layout.fillWidth: true
                        placeholderText: "Note / task"
                        text: page.noteBody
                        onTextChanged: page.noteBody = text
                    }
                    TextField {
                        Layout.fillWidth: true
                        placeholderText: "Due date/time ISO-8601 (optional)"
                        text: page.noteDueAt
                        onTextChanged: page.noteDueAt = text
                    }
                    Button {
                        text: "Add"
                        enabled: page.noteTitle !== "" || page.noteBody !== ""
                        onClicked: page.command("notes.create",
                            { title: page.noteTitle, body: page.noteBody,
                              due_at: page.noteDueAt || null }, function () {
                                page.noteTitle = ""
                                page.noteBody = ""
                                page.noteDueAt = ""
                            })
                    }
                    Button {
                        text: "Sync phone"
                        enabled: page.fingerprint !== ""
                        onClicked: page.command("notes.sync", { fingerprint: page.fingerprint },
                            function (result) {
                                page.statusLine = "Notes: " + result.applied + " applied, "
                                    + result.conflicts + " conflict(s)"
                            })
                    }
                }
                Repeater {
                    model: (page.status.notes || {}).items || []
                    RowLayout {
                        Layout.fillWidth: true
                        CheckBox {
                            checked: modelData.done
                            onToggled: page.command("notes.update",
                                { id: modelData.id, done: checked })
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Text {
                                text: modelData.title || "Untitled"
                                color: Theme.text
                                font.bold: true
                            }
                            Text {
                                Layout.fillWidth: true
                                wrapMode: Text.WordWrap
                                text: modelData.body
                                color: Theme.subtext
                            }
                            Text {
                                visible: !!modelData.due_at
                                text: modelData.due_at ? "Due: " + modelData.due_at : ""
                                color: Theme.subtext
                            }
                        }
                        Button {
                            text: "Delete"
                            onClicked: page.command("notes.delete", { id: modelData.id })
                        }
                    }
                }
                Text {
                    visible: ((page.status.notes || {}).items || []).length === 0
                    text: "No local notes yet."
                    color: Theme.subtext
                }
            }
        }

        // ------------------------------------------------------------ photos
        GroupBox {
            Layout.fillWidth: true
            title: "Phone photo shelf"
            ColumnLayout {
                anchors.fill: parent
                RowLayout {
                    Button {
                        text: "Request recent metadata"
                        enabled: page.fingerprint !== ""
                        onClicked: page.command("photos.list",
                            { fingerprint: page.fingerprint, limit: 20 },
                            function (result) { page.photos = result })
                    }
                    Text {
                        text: page.photos.length + " photo(s) listed; no full gallery is transferred."
                        color: Theme.subtext
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    Repeater {
                        model: page.photos
                        ColumnLayout {
                            Image {
                                width: 96; height: 96
                                fillMode: Image.PreserveAspectCrop
                                source: modelData.thumbnail
                                    ? "data:image/jpeg;base64," + modelData.thumbnail : ""
                            }
                            Text {
                                width: 96
                                elide: Text.ElideMiddle
                                text: modelData.name
                                color: Theme.subtext
                            }
                        }
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            text: page.statusLine
        }
    }
}
