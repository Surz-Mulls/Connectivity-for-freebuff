"""Notes: persistence, offline merge, tombstones, conflict copies and corruption recovery."""

from __future__ import annotations

import json

import pytest

from continuityd.notes import NotesError, NotesStore


def test_create_edit_complete_persist_and_clear(tmp_path):
    path = tmp_path / "notes.json"
    store = NotesStore(path, origin="desktop")
    note = store.create("Shopping", "milk")
    assert note["rev"] == 1 and note["origin"] == "desktop"
    edited = store.update(note["id"], body="milk and bread")
    assert edited["rev"] == 2
    done = store.update(note["id"], done=True)
    assert done["done"] is True
    assert NotesStore(path).list()[0]["body"] == "milk and bread"
    assert store.delete(note["id"])["deleted"] is True
    assert store.list() == []
    assert store.list(include_deleted=True)[0]["deleted"] is True
    assert store.clear() == 1
    assert NotesStore(path).list() == []


def test_input_bounds_and_unknown_ids(tmp_path):
    store = NotesStore(tmp_path / "n.json")
    with pytest.raises(NotesError):
        store.create("")
    with pytest.raises(NotesError):
        store.create("x" * 201)
    with pytest.raises(NotesError):
        store.create("ok", "x" * 20_001)
    with pytest.raises(NotesError):
        store.update("not-a-uuid", title="x")
    with pytest.raises(NotesError):
        store.merge({"records": [{"id": "bad"}]})


def test_offline_merge_keeps_both_equal_revision_edits(tmp_path):
    desktop = NotesStore(tmp_path / "d.json", origin="desktop")
    phone = NotesStore(tmp_path / "p.json", origin="phone")
    note = desktop.create("Trip", "pack")
    phone.merge(desktop.sync_payload())
    phone.update(note["id"], body="pack and charge")
    desktop.update(note["id"], body="later desktop edit")
    result = desktop.merge(phone.sync_payload())
    assert result["conflicts"] == 1
    bodies = {item["body"] for item in desktop.list()}
    assert bodies == {"later desktop edit", "pack and charge"}

    stale = desktop.sync_payload()
    phone.merge(stale)
    phone_bodies = {item["body"] for item in phone.list()}
    assert phone_bodies == {"later desktop edit", "pack and charge"}


def test_delete_tombstone_wins_and_prevents_resurrection(tmp_path):
    desktop = NotesStore(tmp_path / "d.json")
    phone = NotesStore(tmp_path / "p.json")
    note = desktop.create("Temp")
    phone.merge(desktop.sync_payload())
    phone.delete(note["id"])
    desktop.merge(phone.sync_payload())
    assert desktop.list() == []
    # A stale payload from before the delete cannot bring it back.
    desktop.merge({"records": [note]})
    assert desktop.list() == []


def test_same_revision_different_content_creates_conflict_copy(tmp_path):
    desktop = NotesStore(tmp_path / "d.json")
    phone = NotesStore(tmp_path / "p.json")
    note = desktop.create("Plan", "left")
    phone.merge(desktop.sync_payload())
    desktop.update(note["id"], body="left edited")
    edited = phone.update(note["id"], body="right edited")
    # Force the equal-revision collision the wire can produce after independent edits.
    payload = {"records": [dict(edited, rev=2, updated=edited["updated"])]}
    result = desktop.merge(payload)
    assert result["conflicts"] == 1
    titles = [item["title"] for item in desktop.list()]
    assert any("(conflict)" in title for title in titles)
    assert len(titles) == 2


def test_corrupt_file_is_preserved_and_does_not_crash(tmp_path):
    path = tmp_path / "notes.json"
    path.write_text("{not json")
    store = NotesStore(path)
    assert store.list() == []
    backups = list(tmp_path.glob("notes.corrupt-*"))
    assert len(backups) == 1 and backups[0].read_text() == "{not json"
    assert json.loads(path.read_text())["schema"] == "continuity.notes/1"


def test_due_dates_are_timezone_aware_and_normalized(tmp_path):
    store = NotesStore(tmp_path / "notes.json")
    note = store.create("Pay bill", due_at="2026-12-17T09:00:00+05:30")
    assert note["due_at"] == "2026-12-17T03:30:00Z"
    loaded = NotesStore(tmp_path / "notes.json").list()[0]
    assert loaded["due_at"] == "2026-12-17T03:30:00Z"
    edited = store.update(note["id"], due_at=None)
    assert edited["due_at"] is None


def test_due_date_requires_timezone_and_is_merged(tmp_path):
    store = NotesStore(tmp_path / "desktop.json")
    with pytest.raises(NotesError):
        store.create("Bad date", due_at="2026-12-17T09:00:00")
    with pytest.raises(NotesError):
        store.create("Bad date", due_at="not-a-date")
    phone = NotesStore(tmp_path / "phone.json", origin="phone")
    note = store.create("Appointment", due_at="2026-12-18T12:00:00Z")
    phone.merge(store.sync_payload())
    assert phone.list()[0]["due_at"] == "2026-12-18T12:00:00Z"
    phone.update(note["id"], due_at="2026-12-19T08:00:00-05:00")
    store.merge(phone.sync_payload())
    assert store.list()[0]["due_at"] == "2026-12-19T13:00:00Z"
