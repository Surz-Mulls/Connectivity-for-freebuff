#!/usr/bin/env python3
"""Black-box tests for the browser native-messaging host and handoff contract."""

from __future__ import annotations

import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
HOST = ROOT / "integrations/browser-extension/native-host/continuity_native.py"
FINGERPRINT = "a" * 64


def frame(payload: dict) -> bytes:
    body = json.dumps(payload).encode("utf-8")
    return struct.pack("<I", len(body)) + body


def parse_frame(raw: bytes) -> dict:
    if len(raw) < 4:
        raise AssertionError("native host returned a truncated header")
    (length,) = struct.unpack("<I", raw[:4])
    body = raw[4:]
    if len(body) != length:
        raise AssertionError(f"native host frame length {length} != actual {len(body)}")
    value = json.loads(body)
    if not isinstance(value, dict):
        raise AssertionError("native host response is not an object")
    return value


def run_host(payload: dict, fake_cli: pathlib.Path) -> tuple[int, dict]:
    env = dict(os.environ, CONTINUITYCTL=str(fake_cli))
    result = subprocess.run(
        [sys.executable, str(HOST)],
        input=frame(payload), capture_output=True, env=env, timeout=10, check=False,
    )
    return result.returncode, parse_frame(result.stdout)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="continuity native host ") as temp:
        root = pathlib.Path(temp)
        fake_cli = root / "continuityctl"
        fake_cli.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['status', '--json']:\n"
            " print(json.dumps({'devices':[{'state':'connected','fingerprint':'" + FINGERPRINT + "'}]}))\n"
            "elif len(sys.argv) >= 4 and sys.argv[1] == 'handoff':\n"
            " url = sys.argv[3]\n"
            " print(json.dumps({'accepted': url.endswith('/accept')}))\n"
            "else:\n"
            " print('unexpected command', file=sys.stderr); sys.exit(9)\n",
            encoding="utf-8",
        )
        fake_cli.chmod(0o755)

        code, reply = run_host({"url":"https://example.test/accept","title":"Example"}, fake_cli)
        assert code == 0 and reply == {"ok": True, "accepted": True}, (code, reply)

        code, reply = run_host({"url":"https://example.test/decline"}, fake_cli)
        assert code != 0 and reply["ok"] is False and reply["accepted"] is False, (code, reply)

        for url in (
            "file:///etc/passwd",
            "javascript:alert(1)",
            "https:///missing-host",
            "http://:80/path",
            "https://user:secret@example.test/",
            "https://example.test:bad/path",
            "https://example.test:99999/path",
            "https://example.test/line\nfeed",
        ):
            code, reply = run_host({"url": url}, fake_cli)
            assert code != 0 and reply["ok"] is False, (url, code, reply)

        # A generic ok flag is not accepted unless the receiving phone explicitly confirms.
        fake_cli.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "if sys.argv[1:] == ['status', '--json']:\n"
            " print(json.dumps({'devices':[{'state':'connected','fingerprint':'" + FINGERPRINT + "'}]}))\n"
            "else:\n"
            " print(json.dumps({'ok':True,'accepted':False}))\n",
            encoding="utf-8",
        )
        fake_cli.chmod(0o755)
        code, reply = run_host({"url":"https://example.test/accept"}, fake_cli)
        assert code != 0 and reply["ok"] is False and reply["accepted"] is False, (code, reply)

        # No connected peer is a real failure, not a successful empty reply.
        fake_cli.write_text(
            "#!/usr/bin/env python3\n"
            "import json\n"
            "print(json.dumps({'devices':[]}))\n",
            encoding="utf-8",
        )
        fake_cli.chmod(0o755)
        code, reply = run_host({"url":"https://example.test/accept"}, fake_cli)
        assert code != 0 and reply["ok"] is False and reply["accepted"] is False, (code, reply)

    print("ok: native messaging framing, URL validation, explicit phone acceptance and no-device failures")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
