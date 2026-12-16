import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// User-mediated call/SMS handoff. The desktop never places a call and never sends a message.
Item {
    id: page
    property var status: ({})
    signal command(string name, var payload, var done)
    property var devices: status.devices || []
    property var activity: status.activity || []
    property string fingerprint: ""
    property string number: ""
    property string text: ""
    property string contactQuery: ""
    property string statusLine: ""
    property var contacts: []

    function selected() {
        for (var i = 0; i < page.devices.length; i++)
            if (page.devices[i].fingerprint === page.fingerprint)
                return page.devices[i]
        return null
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10

        Text {
            text: "Phone calls and messages"
            color: Theme.text
            font.pixelSize: Theme.fontheadline
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "The phone opens its own dialer or SMS composer. Nothing is called or sent "
                  + "until you confirm in that app. No CALL_PHONE, SEND_SMS or default-role "
                  + "permission is requested."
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

        Rectangle {
            Layout.fillWidth: true
            radius: Theme.radiusSm
            color: Theme.surface0
            implicitHeight: callStateColumn.implicitHeight + 20
            ColumnLayout {
                id: callStateColumn
                anchors.fill: parent
                anchors.margins: 10
                Text {
                    text: page.selected()
                        ? "Mobile call state: " + (page.selected().call_state || "unknown")
                        : "Select a paired phone to view call state"
                    color: Theme.text
                }
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: "State-only relay: idle, ringing or off-hook. No caller ID or call-log access."
                    color: Theme.subtext
                    font.pixelSize: Theme.fontcaption
                }
            }
        }

        Text {
            text: "Recent call-state events"
            color: Theme.text
            font.pixelSize: Theme.fontbody
        }
        Repeater {
            model: page.activity.filter(function(item) {
                return item.kind === "call"
            }).slice(0, 12)
            delegate: Rectangle {
                Layout.fillWidth: true
                height: 36
                radius: Theme.radiusSm
                color: Theme.surface0
                Text {
                    anchors.fill: parent
                    anchors.margins: 8
                    color: Theme.subtext
                    font.pixelSize: Theme.fontcaption
                    text: modelData.detail + " · " + modelData.ts
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: "Number"; color: Theme.text }
            TextField {
                Layout.fillWidth: true
                placeholderText: "+49 170 1234567"
                text: page.number
                onTextChanged: page.number = text
            }
            Button {
                text: "Dial"
                enabled: page.fingerprint !== "" && page.number !== ""
                onClicked: page.command("comms.dial",
                    { fingerprint: page.fingerprint, number: page.number },
                    function (result) {
                        page.statusLine = result.delivered === "notification"
                            ? "The phone posted a notification; unlock it and tap to open the dialer."
                            : "The phone opened its dialer with the number."
                    })
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: "Message"; color: Theme.text }
            TextField {
                Layout.fillWidth: true
                placeholderText: "Short message (up to 1000 characters)"
                text: page.text
                onTextChanged: page.text = text
            }
            Button {
                text: "Compose SMS"
                enabled: page.fingerprint !== "" && page.number !== "" && page.text !== ""
                onClicked: page.command("comms.sms",
                    { fingerprint: page.fingerprint, number: page.number, text: page.text },
                    function (result) {
                        page.statusLine = result.delivered === "notification"
                            ? "The phone posted a notification; unlock it and tap to open the composer."
                            : "The phone opened its SMS composer."
                    })
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: "Contacts"; color: Theme.text }
            TextField {
                Layout.fillWidth: true
                placeholderText: "Name to look up on the phone"
                text: page.contactQuery
                onTextChanged: page.contactQuery = text
            }
            Button {
                text: "Look up"
                enabled: page.fingerprint !== "" && page.contactQuery !== ""
                onClicked: page.command("comms.contacts",
                    { fingerprint: page.fingerprint, query: page.contactQuery },
                    function (result) {
                        page.contacts = result.results || []
                        page.statusLine = page.contacts.length === 0
                            ? "No contacts matched, or the phone has not granted contact access."
                            : page.contacts.length + " contact result(s)."
                    })
            }
        }

        Repeater {
            model: page.contacts
            delegate: Rectangle {
                Layout.fillWidth: true
                height: 40
                radius: Theme.radiusSm
                color: Theme.surface0
                Text {
                    anchors.fill: parent
                    anchors.margins: 10
                    color: Theme.text
                    font.pixelSize: Theme.fontcaption
                    text: modelData.name + " · " + modelData.number
                }
            }
        }

        Text {
            visible: page.statusLine !== ""
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext
            font.pixelSize: Theme.fontcaption
            text: page.statusLine
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "Contact lookup requires READ_CONTACTS on the phone and returns at most ten "
                  + "name/number pairs for this query. The address book is never uploaded."
        }
        Item { Layout.fillHeight: true }
    }
}
