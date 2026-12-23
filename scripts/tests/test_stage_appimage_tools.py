#!/usr/bin/env python3
"""Regression test for AppImage helper staging: only ELF tools become bundled wrappers."""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCE = (ROOT / "scripts" / "stage-appimage-tools.sh").read_text(encoding="utf-8")


def main() -> int:
    loop = SOURCE.find('for tool in "${tools[@]}"; do')
    if loop < 0:
        raise AssertionError("helper staging loop is missing")
    install = SOURCE.find('install -m0755 "$real" "$BIN_DIR/$tool"', loop)
    guard = SOURCE.find('if [ "$magic" != "7f454c46" ]; then', loop)
    skip = SOURCE.find("continue", guard)
    if guard < 0 or skip < 0 or install < 0 or not guard < skip < install:
        raise AssertionError("helper binaries are not checked for ELF magic before installation")
    if 'magic="$(head -c4 "$real" | od -An -tx1 | tr -d' not in SOURCE:
        raise AssertionError("ELF magic is not read from the resolved helper executable")

    required = re.search(r"for required in ([^;]+); do", SOURCE)
    if not required:
        raise AssertionError("required helper list is missing")
    required_names = set(required.group(1).split())
    if "dunstctl" in required_names:
        raise AssertionError("dunstctl is not a required helper: Jammy provides it as a script")

    if 'REVISION="2"' not in SOURCE:
        raise AssertionError("helper staging cache revision was not bumped after the ELF policy change")
    appimage_builder = (ROOT / "scripts" / "build-appimage.sh").read_text(encoding="utf-8")
    self_test_start = appimage_builder.find("required = (")
    if self_test_start < 0:
        raise AssertionError("AppImage self-test helper allowlist was not found")
    self_test_end = appimage_builder.find(")", self_test_start)
    if self_test_end < 0:
        raise AssertionError("AppImage self-test helper allowlist is unterminated")
    self_test = appimage_builder[self_test_start:self_test_end]
    if "dunstctl" in self_test:
        raise AssertionError("AppImage self-test still requires optional dunstctl")

    tools = re.search(r"tools=\(\s*(.*?)\s*\)", SOURCE, re.S)
    if not tools or "dunstctl" not in tools.group(1).split():
        raise AssertionError("dunstctl should remain a candidate helper when an ELF build exists")

    print("PASS: non-ELF helper scripts are skipped before bundling")
    print("PASS: non-critical dunstctl remains optional and cannot block an AppImage build")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        raise SystemExit(1)
