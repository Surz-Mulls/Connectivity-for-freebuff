#!/usr/bin/env python3
"""Static regression checks for the generated QML theme and private API handoff."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
GENERATOR_PATH = ROOT / "scripts" / "generate-theme.py"
SPEC = importlib.util.spec_from_file_location("generate_theme", GENERATOR_PATH)
assert SPEC and SPEC.loader
GENERATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GENERATOR)


def main() -> int:
    tokens = json.loads((ROOT / "design" / "tokens.json").read_text(encoding="utf-8"))
    generated_theme = GENERATOR.qml(tokens)
    theme_path = ROOT / "desktop" / "qml" / "Theme.qml"
    actual_theme = theme_path.read_text(encoding="utf-8")
    if actual_theme != generated_theme:
        raise AssertionError(
            "desktop/qml/Theme.qml is not generated from design/tokens.json; "
            "run scripts/generate-theme.py"
        )
    print("PASS: Theme.qml matches the canonical design tokens")

    declared = set(re.findall(
        r"(?:readonly\s+)?property\s+[A-Za-z_][A-Za-z0-9_]*\s+([A-Za-z_][A-Za-z0-9_]*)",
        generated_theme,
    ))
    aliases = {
        "fontheadline": "fontHeadline",
        "fontcaption": "fontCaption",
        "fontbody": "fontBody",
        "fonttitle": "fontTitle",
    }
    for alias, target in aliases.items():
        if alias not in declared or target not in declared:
            raise AssertionError(f"required QML theme alias is missing: {alias} -> {target}")

    qml_files = sorted((ROOT / "desktop" / "qml").rglob("*.qml"))
    if not qml_files:
        raise AssertionError("no desktop QML files found")
    missing: list[str] = []
    for path in qml_files:
        source = path.read_text(encoding="utf-8")
        for name in sorted(set(re.findall(r"\bTheme\.([A-Za-z_][A-Za-z0-9_]*)", source))):
            if name not in declared:
                missing.append(f"{path.relative_to(ROOT)}: Theme.{name}")
    if missing:
        raise AssertionError("undefined Theme properties:\n" + "\n".join(missing))
    print(f"PASS: all {len(qml_files)} QML files reference declared Theme properties")

    main_qml = (ROOT / "desktop" / "qml" / "Main.qml").read_text(encoding="utf-8")
    launcher = (ROOT / "desktop" / "qml_launcher.py").read_text(encoding="utf-8")
    if "continuityApiConfig" not in main_qml or 'setContextProperty("continuityApiConfig"' not in launcher:
        raise AssertionError("private daemon API config is not handed to QML through context")
    if "file://" in main_qml or "QML_XHR_ALLOW_FILE_READ" in launcher:
        raise AssertionError("QML must not read private token files through local-file XHR")
    if "engine.warnings.connect(collect_qml_warnings)" not in launcher:
        raise AssertionError("QML engine warnings are not captured")
    if "if qml_warnings:" not in launcher:
        raise AssertionError("QML smoke tests do not fail on runtime warnings")
    print("PASS: private API handoff is in-process and QML warnings are fatal in smoke tests")

    devices = (ROOT / "desktop" / "qml" / "DevicesPage.qml").read_text(encoding="utf-8")
    required = (
        'qrDialog.host = result.host || ""',
        "qrDialog.port = result.port || 0",
        'text: "Host  " + qrDialog.host',
        'text: "Port  " + qrDialog.port',
        'visible: qrDialog.host !== "" && qrDialog.qrPath !== ""',
        "A pairing link without a host is rejected by the phone.",
    )
    missing = [item for item in required if item not in devices]
    if missing:
        raise AssertionError("pairing dialog does not show the address it asks for:\n" + "\n".join(missing))
    if "type the host and port below" in devices:
        raise AssertionError("pairing dialog still points at a host and port it does not show")
    print("PASS: pairing dialog shows host and port and hides a host-less QR")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
