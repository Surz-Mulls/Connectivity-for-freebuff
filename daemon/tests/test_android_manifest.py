"""Android manifest regressions for permissions requested by the Compose UI."""

from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


def test_contacts_permission_requested_by_ui_is_declared():
    manifest = ElementTree.parse(ROOT / "android/app/src/main/AndroidManifest.xml").getroot()
    declared = {
        element.get(f"{ANDROID_NS}name")
        for element in manifest.findall("uses-permission")
    }
    assert "android.permission.READ_CONTACTS" in declared
