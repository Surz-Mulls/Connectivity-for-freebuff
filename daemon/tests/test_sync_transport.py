"""Folder sync transport: SAF-style ops, chunked bytes, deletion gate, run ownership."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from continuityd.config import Settings
from continuityd.sync import SyncError, plan, scan
from continuityd.sync_transport import (
    SYNC_CHUNK,
    SyncService,
    normalize_manifest,
    root_id_for,
    transport_ops,
)


class FakePeer:
    def __init__(self, fingerprint: str = "a" * 64, name: str = "Pixel"):
        self.fingerprint = fingerprint
        self.name = name


class FakeSession:
    def __init__(self, fingerprint: str = "a" * 64):
        self.peer = FakePeer(fingerprint)


def make_service(tmp_path: Path, desktop: Path, *, allow: bool = True,
                 allowed_deletions: bool = True, enabled: bool = True) -> SyncService:
    settings = Settings.load(tmp_path / "settings.json")
    settings.sync_enabled = enabled
    settings.receive_dir = str(tmp_path / "received")
    service = SyncService(settings, tmp_path / "sync-state.json",
                          approver=lambda preview: _decision(preview, allow, allowed_deletions))
    service.configure(desktop)
    return service


async def _decision(preview: dict, allow: bool, deletions: bool) -> dict:
    return {"approved": allow, "allow_deletions": deletions}


def phone_manifest(files: dict[str, bytes], root_id: str) -> dict:
    import hashlib

    return {
        "folder": "Phone folder",
        "root_id": root_id,
        "entries": [
            {"rel": rel, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
             "mtime_ns": 0}
            for rel, data in sorted(files.items())
        ],
    }


async def test_manifest_normalisation_rejects_duplicates_and_traversal():
    with pytest.raises(SyncError):
        normalize_manifest({"root_id": "x" * 12, "entries": [
            {"rel": "../escape", "size": 0, "sha256": "0" * 64}]})
    with pytest.raises(SyncError):
        normalize_manifest({"root_id": "x" * 12, "entries": [
            {"rel": "a", "size": 0, "sha256": "0" * 64},
            {"rel": "a", "size": 0, "sha256": "0" * 64}]})


def test_transport_split_is_deterministic(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "desktop.txt").write_text("desk")
    (remote / "phone.txt").write_text("phone")
    left, right = scan(local, "root-12345678"), scan(remote, "root-12345678")
    split = transport_ops(plan(left, right, None), left, right)
    assert {(op["op"], op["rel"]) for op in split["phone_ops"]} == {
        ("phone_write", "desktop.txt"), ("desktop_write", "phone.txt")}
    assert split["desktop_ops"] == []
    upload = next(op for op in split["phone_ops"] if op["op"] == "desktop_write")
    assert upload["replaces_sha256"] == ""


async def test_two_way_transfer_and_base_converges(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "from-desktop.txt").write_bytes(b"desktop bytes")
    (desktop / "nested").mkdir()
    (desktop / "nested" / "deep.bin").write_bytes(b"\x00\x01" * 5000)
    service = make_service(tmp_path, desktop)
    phone = {"from-phone.txt": b"phone bytes"}
    body = await service.on_manifest(FakeSession(), phone_manifest(phone, service.root_id))
    assert body["approved"] is True
    run_id = body["run_id"]
    ops = body["phone_ops"]

    downloaded: dict[str, bytearray] = {}
    for op in ops:
        if op["op"] != "phone_write":
            continue
        buffer = downloaded.setdefault(op["rel"], bytearray())
        while len(buffer) < op["size"]:
            reply = await service.on_read(FakeSession(), {
                "run_id": run_id, "rel": op["rel"], "offset": len(buffer),
                "length": min(SYNC_CHUNK, op["size"] - len(buffer))})
            buffer.extend(base64.b64decode(reply["data"]))
        assert len(buffer) == op["size"]

    assert downloaded["from-desktop.txt"] == b"desktop bytes"
    assert downloaded["nested/deep.bin"] == b"\x00\x01" * 5000

    upload = next(op for op in ops if op["op"] == "desktop_write")
    data = phone["from-phone.txt"]
    first = data[:4]
    await service.on_chunk(FakeSession(), {"run_id": run_id, "rel": upload["rel"],
                                           "offset": 0}, first)
    await service.on_chunk(FakeSession(), {"run_id": run_id, "rel": upload["rel"],
                                           "offset": len(first)}, data[len(first):])
    done = await service.on_put_done(FakeSession(), {
        "run_id": run_id, "rel": upload["rel"], "size": len(data),
        "sha256": upload["sha256"]})
    assert done["ok"] is True
    assert (desktop / "from-phone.txt").read_bytes() == data

    everything = {
        "from-phone.txt": data,
        "from-desktop.txt": b"desktop bytes",
        "nested/deep.bin": b"\x00\x01" * 5000,
    }
    final = phone_manifest(everything, service.root_id)
    result = service.on_result(FakeSession(), {"run_id": run_id, "applied": [
        {"op": "phone_write", "rel": op["rel"]} for op in ops if op["op"] == "phone_write"
    ] + [{"op": "desktop_write", "rel": upload["rel"]}], "failed": [], "manifest": final})
    assert result["base_entries"] == 3

    # Nothing to do on the next manifest: the baseline names both sides' content.
    second = await service.on_manifest(FakeSession(), phone_manifest(everything, service.root_id))
    assert second["approved"] is True
    assert second["phone_ops"] == []


async def _converged(service: SyncService, files: dict[str, bytes]) -> None:
    """Run one approved pass so both sides and the baseline hold the same content."""
    manifest = phone_manifest(files, service.root_id)
    body = await service.on_manifest(FakeSession(), manifest)
    assert body["approved"] is True
    if body.get("no_changes"):
        return
    service.on_result(FakeSession(), {"run_id": body["run_id"], "applied": [],
                                     "failed": [], "manifest": manifest})


async def test_desktop_deletion_requires_explicit_authorization(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "old.txt").write_text("old")
    service = make_service(tmp_path, desktop, allowed_deletions=False)
    await _converged(service, {"old.txt": b"old"})
    empty = phone_manifest({}, service.root_id)
    body = await service.on_manifest(FakeSession(), empty)
    assert body["approved"] is True
    assert body["deletion_authorized"] is False
    assert [op for op in body["phone_ops"] if op["op"] == "phone_delete"] == []
    assert (desktop / "old.txt").exists()
    assert any(item["op"] == "desktop_delete" for item in body["desktop_skipped"])


async def test_authorized_deletion_moves_to_trash_and_writes_tombstone(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "old.txt").write_text("old")
    service = make_service(tmp_path, desktop)
    await _converged(service, {"old.txt": b"old"})
    empty = phone_manifest({}, service.root_id)
    first = await service.on_manifest(FakeSession(), empty)
    assert first["deletion_authorized"] is True
    assert not (desktop / "old.txt").exists()
    trashed = list((desktop / ".continuity-trash").rglob("old.txt"))
    assert trashed and trashed[0].read_text() == "old"
    tombstones = json.loads((desktop / ".continuity" / "tombstones.json").read_text())
    assert tombstones[0]["rel"] == "old.txt"
    service.on_result(FakeSession(), {"run_id": first["run_id"],
                                      "applied": [], "failed": [], "manifest": empty})


async def test_empty_plan_still_records_a_baseline(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "same.txt").write_text("same")
    service = make_service(tmp_path, desktop)
    same = phone_manifest({"same.txt": b"same"}, service.root_id)
    first = await service.on_manifest(FakeSession(), same)
    assert first["no_changes"] is True
    assert first["phone_ops"] == []
    # With a baseline, a phone deletion now reaches the deletion gate instead of re-uploading.
    second = await service.on_manifest(FakeSession(), phone_manifest({}, service.root_id))
    assert [op["op"] for op in second["phone_ops"]] == []
    assert second["deletion_authorized"] is True
    assert not (desktop / "same.txt").exists()


async def test_desktop_deletion_propagates_to_the_phone(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "shared.txt").write_text("shared")
    service = make_service(tmp_path, desktop)
    await _converged(service, {"shared.txt": b"shared"})
    (desktop / "shared.txt").unlink()
    body = await service.on_manifest(FakeSession(), phone_manifest(
        {"shared.txt": b"shared"}, service.root_id))
    assert body["deletion_authorized"] is True
    assert [op["op"] for op in body["phone_ops"]] == ["phone_delete"]
    assert body["phone_ops"][0]["rel"] == "shared.txt"


async def test_refused_plan_moves_no_bytes(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "keep.txt").write_text("keep")
    service = make_service(tmp_path, desktop, allow=False)
    body = await service.on_manifest(FakeSession(), phone_manifest({}, service.root_id))
    assert body["approved"] is False
    assert "reason" in body
    assert (desktop / "keep.txt").exists()


async def test_read_rejects_unknown_path_and_foreign_peer(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "a.txt").write_text("a")
    service = make_service(tmp_path, desktop)
    body = await service.on_manifest(FakeSession(), phone_manifest({}, service.root_id))
    run_id = body["run_id"]
    with pytest.raises(SyncError) as exc:
        await service.on_read(FakeSession(), {"run_id": run_id, "rel": "../etc/passwd",
                                              "offset": 0, "length": 10})
    assert exc.value.code == "path.unsafe"
    with pytest.raises(SyncError) as exc:
        await service.on_read(FakeSession("b" * 64), {
            "run_id": run_id, "rel": "a.txt", "offset": 0, "length": 10})
    assert exc.value.code == "identity.mismatch"


async def test_read_detects_a_source_change_after_approval(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "a.txt").write_text("before")
    service = make_service(tmp_path, desktop)
    body = await service.on_manifest(FakeSession(), phone_manifest({}, service.root_id))
    (desktop / "a.txt").write_text("after!")
    with pytest.raises(SyncError) as exc:
        await service.on_read(FakeSession(), {"run_id": body["run_id"], "rel": "a.txt",
                                              "offset": 0, "length": 10})
    assert exc.value.code == "transfer.integrity"


async def test_upload_digest_mismatch_leaves_no_file(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    service = make_service(tmp_path, desktop)
    phone = {"new.txt": b"phone content"}
    body = await service.on_manifest(FakeSession(), phone_manifest(phone, service.root_id))
    run_id, op = body["run_id"], body["phone_ops"][0]
    await service.on_chunk(FakeSession(), {"run_id": run_id, "rel": op["rel"],
                                           "offset": 0}, b"tampered")
    with pytest.raises(SyncError) as exc:
        await service.on_put_done(FakeSession(), {"run_id": run_id, "rel": op["rel"],
                                                  "size": op["size"],
                                                  "sha256": op["sha256"]})
    assert exc.value.code == "transfer.integrity"
    assert not (desktop / "new.txt").exists()


async def test_out_of_order_chunk_is_refused(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    service = make_service(tmp_path, desktop)
    body = await service.on_manifest(FakeSession(), phone_manifest({"a.bin": b"abc"},
                                                                   service.root_id))
    op = body["phone_ops"][0]
    with pytest.raises(SyncError) as exc:
        await service.on_chunk(FakeSession(), {"run_id": body["run_id"], "rel": op["rel"],
                                               "offset": 1}, b"x")
    assert exc.value.code == "protocol.json"


async def test_conflict_keeps_both_sides_without_overwriting(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "note.txt").write_text("desktop version")
    service = make_service(tmp_path, desktop)
    await _converged(service, {"note.txt": b"desktop version"})
    # Now both sides edit differently.
    (desktop / "note.txt").write_text("desktop edit")
    second = await service.on_manifest(FakeSession(), phone_manifest(
        {"note.txt": b"phone edit"}, service.root_id))
    phone_names = [op["rel"] for op in second["phone_ops"] if op["op"] == "phone_write"]
    desktop_names = [op["rel"] for op in second["desktop_ops"]
                     if op["op"] == "desktop_write"]
    assert phone_names and phone_names[0].startswith("note (conflict desktop ")
    assert desktop_names and desktop_names[0].startswith("note (conflict phone ")
    assert "note.txt" not in phone_names
    assert (desktop / "note.txt").read_text() == "desktop edit"


async def test_disabled_sync_and_unconfigured_root_refuse(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    disabled = make_service(tmp_path, desktop, enabled=False)
    with pytest.raises(SyncError) as exc:
        await disabled.on_manifest(FakeSession(), phone_manifest({}, disabled.root_id))
    assert exc.value.code == "privacy.blocked"

    settings = Settings.load(tmp_path / "empty.json")
    settings.receive_dir = str(tmp_path / "received2")
    settings.sync_enabled = True
    bare = SyncService(settings, tmp_path / "bare-state.json",
                       approver=lambda preview: _decision(preview, True, True))
    with pytest.raises(SyncError) as exc:
        await bare.on_manifest(FakeSession(), phone_manifest({}, "root-12345678"))
    assert exc.value.code == "protocol.unsupported"


async def test_binding_rejects_a_different_phone_folder(tmp_path):
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    service = make_service(tmp_path, desktop)
    first = await service.on_manifest(FakeSession(), phone_manifest({}, service.root_id))
    assert first["approved"] is True
    with pytest.raises(SyncError) as exc:
        await service.on_manifest(FakeSession(), phone_manifest({}, "other-root-99"))
    assert exc.value.code == "protocol.json"
    service.forget_peer("a" * 64)
    again = await service.on_manifest(FakeSession(), phone_manifest({}, "other-root-99"))
    assert again["approved"] is True


def test_root_id_is_stable_and_not_a_path(tmp_path):
    root = tmp_path / "folder"
    root.mkdir()
    first = root_id_for(root)
    assert first == root_id_for(root)
    assert len(first) == 32 and str(root) not in first
