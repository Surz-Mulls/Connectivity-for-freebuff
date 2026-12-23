import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: page
    property var status: ({})
    signal command(string name, var payload, var done)
    property var privacy: status.privacy || ({})
    property var dnd: status.dnd || ({})
    property var devices: status.devices || []
    property string dndFingerprint: ""
    property string dndResult: ""

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        Text {
            text: "Privacy"
            color: Theme.text
            font.pixelSize: Theme.fontheadline
        }
        CheckBox {
            text: "Privacy mode (pauses clipboard, notifications and file prompts)"
            checked: !!page.privacy.privacy_mode
            onToggled: page.command("privacy.set", { privacy_mode: checked })
        }
        RowLayout {
            Text { text: "Clipboard direction"; color: Theme.text }
            ComboBox {
                model: ["off", "to_phone", "to_desktop", "both"]
                currentIndex: Math.max(0, ["off", "to_phone", "to_desktop", "both"]
                                              .indexOf(page.privacy.clipboard_direction))
                onActivated: page.command("privacy.set", { clipboard_direction: currentText })
            }
        }
        CheckBox {
            text: "Allow sensitive clipboard content (verification codes, passwords)"
            checked: !!page.privacy.clipboard_allow_sensitive
            onToggled: page.command("settings.set",
                { settings: { clipboard_allow_sensitive: checked } })
        }
        CheckBox {
            text: "Include sensitive notification content"
            checked: !!page.privacy.notifications_include_sensitive
            onToggled: page.command("settings.set",
                { settings: { notifications_include_sensitive: checked } })
        }
        CheckBox {
            text: "Auto-accept incoming files (not recommended)"
            checked: !!page.privacy.files_auto_accept
            onToggled: page.command("settings.set", { settings: { files_auto_accept: checked } })
        }
        CheckBox {
            text: "Enable ADB integration for DeX Workspace (privileged, off by default)"
            checked: !!page.privacy.adb_enabled
            onToggled: page.command("settings.set", { settings: { adb_enabled: checked } })
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "Sensitive notifications on Android 15 are redacted unless you explicitly grant "
                  + "RECEIVE_SENSITIVE_NOTIFICATIONS. This app never runs that command for you."
        }

        Text {
            text: "Do Not Disturb"
            color: Theme.text
            font.pixelSize: Theme.fontbody
        }
        CheckBox {
            text: "Local desktop DND (dunst adapter)"
            enabled: !!page.dnd.available
            checked: !!page.dnd.available && !!page.dnd.active
            onToggled: page.command("dnd.local", { enabled: checked }, function (result) {
                page.dndResult = "Local DND is now " + (result.active ? "on" : "off") + "."
            })
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: page.dnd.available ? Theme.overlay0 : Theme.warn
            font.pixelSize: Theme.fontcaption
            text: page.dnd.available
                ? "Backend: " + page.dnd.backend
                : (page.dnd.manual_hint || "No supported local notification daemon detected.")
        }
        RowLayout {
            Layout.fillWidth: true
            Text { text: "Phone"; color: Theme.text }
            ComboBox {
                Layout.fillWidth: true
                model: page.devices
                textRole: "name"
                onActivated: page.dndFingerprint =
                    (page.devices[index] || {}).fingerprint || ""
            }
            Button {
                text: "DND on 30 min"
                enabled: page.dndFingerprint !== ""
                onClicked: page.command("dnd.phone",
                    { fingerprint: page.dndFingerprint, enabled: true, duration_s: 1800 },
                    function (result) {
                        page.dndResult = result.ok
                            ? "The phone applied its own DND for 30 minutes."
                            : "The phone refused the DND request."
                    })
            }
            Button {
                text: "DND off"
                enabled: page.dndFingerprint !== ""
                onClicked: page.command("dnd.phone",
                    { fingerprint: page.dndFingerprint, enabled: false, duration_s: 0 },
                    function (result) {
                        page.dndResult = result.ok
                            ? "The phone turned its DND off."
                            : "The phone refused the DND request."
                    })
            }
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.overlay0
            font.pixelSize: Theme.fontcaption
            text: "The phone must allow remote DND and grant notification-policy access. The phone "
                  + "owns the restore timer; the desktop cannot override it."
        }
        Text {
            visible: page.dndResult !== ""
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            color: Theme.subtext
            font.pixelSize: Theme.fontcaption
            text: page.dndResult
        }
        Item { Layout.fillHeight: true }
    }
}
