"""Activity shelf: metadata-only records, retention, persistence and clear-history.

The shelf used to be two settings with nothing behind them (``history_enabled`` and
``history_retention_days`` were read by no code). These tests pin the behaviour that makes them
real: nothing is stored when disabled, clipboard/notification content never appears, transfer rows
are updated rather than duplicated, retention and the size cap are enforced, and the data survives a
restart only as long as the configured window allows.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from continuityd.config import Settings
from continuityd.history import ActivityStore, MAX_ITEMS
from continuityd.ipc import IPCServer


def make_settings(tmp_path: Path, **overrides) -> Settings:
    settings = Settings.load(tmp_path / "settings.json")
    settings.receive_dir = str(tmp_path / "received")
    for key, value in overrides.items():
        setattr(settings, key, value)
    Path(settings.receive_dir).mkdir(parents=True, exist_ok=True)
    return settings


def store(tmp_path: Path, **overrides) -> ActivityStore:
    return ActivityStore(make_settings(tmp_path, **overrides), path=tmp_path / "activity.json")


def test_disabled_history_writes_nothing(tmp_path):
    activity = store(tmp_path, history_enabled=False)
    assert activity.record("file", "report.pdf", direction="in") is None
    assert activity.snapshot() == []
    assert not (tmp_path / "activity.json").exists()


def test_transfer_started_and_done_update_one_row(tmp_path):
    activity = store(tmp_path)
    transfer = {
        "id": "3f1a1f7e-6e37-4a64-9d1a-3f9e4d1a2b3c", "direction": "receive",
        "name": "photo.jpg", "size": 2048, "peer": "phone", "state": "active",
    }
    activity.observe("transfer.started", transfer)
    activity.observe("transfer.done", {**transfer, "state": "done"})
    rows = activity.snapshot()
    assert len(rows) == 1
    assert rows[0]["kind"] == "file" and rows[0]["direction"] == "in"
    assert rows[0]["title"] == "photo.jpg" and rows[0]["status"] == "done"
    assert rows[0]["size"] == 2048 and rows[0]["peer"] == "phone"
    # The transfer id is retained as the deduplication reference, not exposed as a path.
    assert rows[0]["ref"] == transfer["id"]


def test_clipboard_records_length_never_content(tmp_path):
    activity = store(tmp_path)
    secret = "correct horse battery staple"
    activity.observe("clipboard.sent", {"length": len(secret), "sensitive": True})
    activity.observe("clipboard.updated", {"length": 4, "preview": "do not persist me"})
    rows = activity.snapshot()
    assert [row["direction"] for row in rows] == ["in", "out"]
    assert rows[0]["title"] == "Clipboard received" and rows[0]["detail"] == "4 characters"
    encoded = json.dumps(rows)
    assert secret not in encoded and "do not persist me" not in encoded
    assert "preview" not in encoded


def test_handoff_records_the_link_and_direction(tmp_path):
    activity = store(tmp_path)
    activity.observe("handoff.received", {"url": "https://example.test/a", "from": "phone"})
    activity.observe("handoff.sent", {"url": "https://example.test/b", "to": "phone"})
    rows = activity.snapshot()
    assert rows[0]["title"] == "https://example.test/b" and rows[0]["direction"] == "out"
    assert rows[1]["title"] == "https://example.test/a" and rows[1]["direction"] == "in"


def test_retention_and_size_cap_are_enforced(tmp_path):
    activity = store(tmp_path, history_retention_days=1)
    activity.record("file", "old.bin")
    activity.items[0]["ts"] = time.time() - 3 * 86400
    activity.record("file", "new.bin")
    assert [row["title"] for row in activity.snapshot()] == ["new.bin"]

    for index in range(MAX_ITEMS + 10):
        activity.record("file", f"f{index}.bin")
    assert len(activity.items) == MAX_ITEMS
    assert activity.items[0]["title"] == f"f{MAX_ITEMS + 9}.bin"


def test_shelf_persists_across_restart_and_clear_is_durable(tmp_path):
    settings = make_settings(tmp_path)
    path = tmp_path / "activity.json"
    first = ActivityStore(settings, path=path)
    first.record("file", "kept.txt", direction="out", peer="phone")
    assert path.exists() and oct(path.stat().st_mode & 0o777) == "0o600"

    second = ActivityStore(settings, path=path)
    assert [row["title"] for row in second.snapshot()] == ["kept.txt"]

    assert second.clear() == 1
    assert ActivityStore(settings, path=path).snapshot() == []


def test_malformed_shelf_file_is_ignored(tmp_path):
    path = tmp_path / "activity.json"
    path.write_text("{not json")
    activity = ActivityStore(make_settings(tmp_path), path=path)
    assert activity.snapshot() == []


async def test_ipc_history_list_and_clear(tmp_path):
    activity = store(tmp_path)
    activity.record("file", "one.txt")
    ipc = IPCServer(SimpleNamespace(activity=activity))
    listed = await ipc.handle_command({"cmd": "history.list"})
    assert listed["ok"] is True and listed["result"][0]["title"] == "one.txt"
    cleared = await ipc.handle_command({"cmd": "history.clear"})
    assert cleared["ok"] is True and cleared["result"] == {"cleared": 1}
    assert activity.snapshot() == []


@pytest.mark.parametrize("title", ["", "   ", None])
def test_empty_titles_are_not_stored(tmp_path, title):
    activity = store(tmp_path)
    assert activity.record("file", title) is None
