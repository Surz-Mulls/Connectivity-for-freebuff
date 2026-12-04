import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Local-only activity shelf (§5.O). The daemon stores metadata only: file names, links, and the
// direction/length of clipboard moves. Clipboard text and notification bodies are never here.
Item {
    id: page
    property var status: ({})
    signal command(string name, var payload, var done)

    ColumnLayout {
        anchors.fill: parent
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            Text {
                text: "Recent activity"
                color: Theme.text
                font.pixelSize: Theme.fontheadline
                Layout.fillWidth: true
            }
            Button {
                text: "Clear history"
                enabled: (page.status.activity || []).length > 0
                onClicked: page.command("history.clear")
            }
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext
            font.pixelSize: Theme.fontcaption
            text: "Stored only on this computer, metadata only — the text of clipboard items and "
                  + "notification bodies is never recorded. Retention is "
                  + ((page.status.privacy && page.status.privacy.history_retention_days)
                     ? page.status.privacy.history_retention_days + " day(s)" : "configurable")
                  + "; turning history off in settings stops new entries."
        }

        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 6
            model: page.status.activity || []
            delegate: Rectangle {
                required property var modelData
                width: ListView.view.width
                height: 62
                radius: Theme.radiusSm
                color: Theme.surface0
                RowLayout {
                    anchors.fill: parent
                    anchors.margins: 10
                    Text {
                        text: modelData.direction === "out" ? "↑"
                             : modelData.direction === "in" ? "↓" : "·"
                        color: modelData.status === "failed" ? Theme.error
                             : modelData.status === "done" || modelData.status === "sent"
                               ? Theme.ok : Theme.subtext
                        font.pixelSize: Theme.fonttitle
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text {
                            Layout.fillWidth: true
                            elide: Text.ElideMiddle
                            text: modelData.title
                            color: Theme.text
                            font.pixelSize: Theme.fontbody
                        }
                        Text {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            color: Theme.overlay0
                            font.pixelSize: Theme.fontcaption
                            text: [modelData.kind, modelData.detail, modelData.peer,
                                   modelData.status].filter(function (part) { return !!part }).join(" · ")
                        }
                    }
                    Text {
                        color: Theme.overlay0
                        font.pixelSize: Theme.fontcaption
                        text: modelData.ts
                              ? new Date(modelData.ts * 1000).toLocaleString()
                              : ""
                    }
                }
            }
        }
        Text {
            visible: (page.status.activity || []).length === 0
            color: Theme.overlay0
            text: "No activity yet. Transfers, links and clipboard moves appear here."
        }
    }
}
