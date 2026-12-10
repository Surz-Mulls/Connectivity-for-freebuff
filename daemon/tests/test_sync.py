"""Folder sync: both directions, conflicts, deletion gate, renames and path attacks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from continuityd.sync import (SyncError, apply, canonical_root, load_base, plan, safe_rel,
                              save_base, scan)


def manifest(root: Path, root_id: str = "root-12345678") -> dict:
    return scan(root, root_id)


def test_additions_sync_in_both_directions(tmp_path):
    local, remote = tmp_path / "local", tmp_path / "remote"
    local.mkdir(); remote.mkdir()
    (local / "from-desktop.txt").write_text("desktop")
    (remote / "from-phone.txt").write_text("phone")
    left = manifest(local)
    right = manifest(remote)

    first = plan(left, right, None)
    assert {(op["op"], op["rel"]) for op in first["ops"]} == {
        ("upload", "from-desktop.txt"), ("download", "from-phone.txt")}
    result = apply(first, local, remote)
    assert result["failed"] == []
    assert (remote / "from-desktop.txt").read_text() == "desktop"
    assert (local / "from-phone.txt").read_text() == "phone"

    # The merged state is a no-op against the new base.
    base = {"root_id": "root-12345678", "entries": list(manifest(local)["entries"])}
    assert plan(manifest(local), manifest(remote), base)["ops"] == []


def test_edits_download_and_upload_without_timestamp_trust(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "a.txt").write_text("old")
    (remote / "a.txt").write_text("old")
    base = manifest(local)
    (remote / "a.txt").write_text("remote newer")
    # Same size and mtime must not matter: content hash decides.
    import os
    os.utime(remote / "a.txt", (base["entries"][0]["mtime_ns"] / 1e9,) * 2)
    result = apply(plan(manifest(local), manifest(remote), base), local, remote)
    assert result["failed"] == []
    assert (local / "a.txt").read_text() == "remote newer"

    base = manifest(local)
    (local / "a.txt").write_text("local newer")
    result = apply(plan(manifest(local), manifest(remote), base), local, remote)
    assert result["failed"] == []
    assert (remote / "a.txt").read_text() == "local newer"


def test_both_edited_keeps_both_conflict_copies(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "note.md").write_text("base")
    (remote / "note.md").write_text("base")
    base = manifest(local)
    (local / "note.md").write_text("left edit")
    (remote / "note.md").write_text("right edit")
    result = apply(plan(manifest(local), manifest(remote), base), local, remote, peer_label="Mi12")
    assert result["failed"] == []
    assert (local / "note.md").read_text() == "left edit"
    assert (remote / "note.md").read_text() == "right edit"
    local_conflicts = list(local.glob("note (conflict*).md"))
    remote_conflicts = list(remote.glob("note (conflict*).md"))
    assert len(local_conflicts) == 1 and "right edit" in local_conflicts[0].read_text()
    assert len(remote_conflicts) == 1 and "left edit" in remote_conflicts[0].read_text()


def test_delete_preview_refusal_and_authorized_recoverable_trash(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "gone.txt").write_text("keep me recoverable")
    (remote / "gone.txt").write_text("keep me recoverable")
    base = manifest(local)
    (local / "gone.txt").unlink()
    planned = plan(manifest(local), manifest(remote), base)
    assert planned["requires_deletion_authorization"] is True
    assert planned["ops"][0]["op"] == "delete_remote"

    refused = apply(planned, local, remote)
    assert refused["failed"][0]["code"] == "privacy.blocked"
    assert (remote / "gone.txt").exists()

    done = apply(planned, local, remote, allow_deletions=True, run_id="run1")
    assert done["failed"] == []
    assert not (remote / "gone.txt").exists()
    assert (remote / ".continuity-trash" / "run1" / "gone.txt").read_text() == \
        "keep me recoverable"
    tombstones = json.loads((remote / ".continuity" / "tombstones.json").read_text())
    assert tombstones[-1]["rel"] == "gone.txt"


def test_remote_delete_of_edited_file_keeps_edited_local_copy(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "x.txt").write_text("base")
    (remote / "x.txt").write_text("base")
    base = manifest(local)
    (local / "x.txt").write_text("edited here")
    (remote / "x.txt").unlink()
    result = apply(plan(manifest(local), manifest(remote), base), local, remote)
    assert result["failed"] == []
    conflicts = list(local.glob("x (conflict*).txt"))
    assert len(conflicts) == 1 and conflicts[0].read_text() == "edited here"


def test_one_sided_rename_is_propagated_without_copying(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "old.txt").write_text("same")
    (remote / "old.txt").write_text("same")
    base = manifest(local)
    (local / "old.txt").rename(local / "new.txt")
    planned = plan(manifest(local), manifest(remote), base)
    assert planned["ops"] == [{"op": "rename_remote", "rel": "old.txt", "to": "new.txt",
                               "sha256": base["entries"][0]["sha256"],
                               "reason": "local rename; remote still has the old name"}]
    result = apply(planned, local, remote)
    assert result["failed"] == []
    assert not (remote / "old.txt").exists()
    assert (remote / "new.txt").read_text() == "same"


def test_path_and_symlink_attacks_fail_closed(tmp_path):
    local, remote, outside = tmp_path / "l", tmp_path / "r", tmp_path / "outside"
    local.mkdir(); remote.mkdir(); outside.mkdir()
    (outside / "secret.txt").write_text("secret")
    (local / "link.txt").symlink_to(outside / "secret.txt")
    (local / "dir-link").symlink_to(outside, target_is_directory=True)
    entries = scan(local, "root-12345678")["entries"]
    assert entries == []  # symlinks are never followed or reported

    for bad in ("../secret", "/etc/passwd", "a/../../b", ".continuity/x", "a\\b", ""):
        with pytest.raises(SyncError):
            safe_rel(bad)

    payload = {"root_id": "root-12345678", "entries": [
        {"rel": "link.txt", "size": 6, "sha256": "0" * 64}]}
    planned = {"ops": [{"op": "upload", "rel": "link.txt", "sha256": "0" * 64}]}
    result = apply(planned, local, remote)
    assert result["failed"][0]["code"] == "path.unsafe"

    escape = {"root_id": "root-12345678", "entries": [
        {"rel": "dir-link/secret.txt", "size": 6,
         "sha256": __import__("hashlib").sha256(b"secret").hexdigest()}]}
    planned = {"ops": [{"op": "upload", "rel": "dir-link/secret.txt",
                        "sha256": escape["entries"][0]["sha256"]}]}
    result = apply(planned, local, remote)
    assert result["failed"][0]["code"] == "path.unsafe"
    assert not (remote / "dir-link").exists()


def test_interrupted_staging_is_ignored_and_does_not_replace(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "a.txt").write_text("new")
    (remote / "a.txt").write_text("old")
    (remote / ".continuity-tmp").mkdir()
    (remote / ".continuity-tmp" / "part-123").write_text("partial")
    digest = __import__("hashlib").sha256(b"new").hexdigest()
    result = apply({"ops": [{"op": "upload", "rel": "a.txt", "sha256": digest}]},
                   local, remote)
    assert result["failed"] == []
    assert (remote / "a.txt").read_text() == "new"
    assert [entry["rel"] for entry in scan(remote, "root-12345678")["entries"]] == ["a.txt"]
    assert (remote / ".continuity-tmp" / "part-123").read_text() == "partial"


def test_integrity_failure_leaves_existing_target_untouched(tmp_path):
    local, remote = tmp_path / "l", tmp_path / "r"
    local.mkdir(); remote.mkdir()
    (local / "a.txt").write_text("actual")
    (remote / "a.txt").write_text("must survive")
    result = apply({"ops": [{"op": "upload", "rel": "a.txt", "sha256": "0" * 64}]},
                   local, remote)
    assert result["failed"][0]["code"] == "transfer.integrity"
    assert (remote / "a.txt").read_text() == "must survive"


def test_base_persistence_and_corruption_are_safe(tmp_path):
    local = tmp_path / "l"; local.mkdir()
    (local / "a").write_text("x")
    base = manifest(local)
    path = tmp_path / "base.json"
    save_base(path, base)
    assert load_base(path)["root_id"] == "root-12345678"
    path.write_text("{broken")
    assert load_base(path) is None
    with pytest.raises(SyncError):
        canonical_root(tmp_path / "missing")
