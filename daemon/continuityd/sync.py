"""Two-way folder-sync engine.

The engine is deliberately transport-free: it produces a deterministic plan from three manifests
(base, local, remote) and applies that plan to two approved roots. The protocol/SAF adapters are
responsible only for moving bytes between those roots. This keeps destructive logic testable and
keeps every path check in one place.

Safety boundaries:

* only regular files are synced; symlinks are never followed or transferred;
* every relative path is validated and every destination is re-resolved inside its approved root;
* hashes are computed from content, never inferred from mtime;
* writes stage and fsync before ``os.replace``; an interrupted copy never overwrites the target;
* conflicts keep both versions under a deterministic conflict name;
* deletions are previewed and refused unless the caller passes explicit authorization; applied
  deletions move to a recoverable trash and leave a tombstone;
* no shell is used and no path from a peer is opened directly.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

MAX_ENTRIES = 20_000
MAX_REL_BYTES = 1024
MAX_FILE_BYTES = 2 * 1024 ** 3
HASH_CHUNK = 1024 * 1024
PRIVATE_DIRS = {".continuity", ".continuity-tmp", ".continuity-trash"}
MANIFEST_VERSION = 1


class SyncError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def safe_rel(value: Any) -> str:
    """Validate one peer-supplied relative path. Reject rather than repair."""
    if not isinstance(value, str) or not value:
        raise SyncError("path.unsafe", "empty relative path")
    if len(value.encode()) > MAX_REL_BYTES or value.startswith("/") or "\\" in value:
        raise SyncError("path.unsafe", "absolute, backslash or oversized path")
    if "\x00" in value or any(ord(ch) < 32 for ch in value):
        raise SyncError("path.unsafe", "control character in path")
    pure = PurePosixPath(value)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise SyncError("path.unsafe", "path traversal")
    for part in pure.parts:
        if len(part.encode()) > 255:
            raise SyncError("path.unsafe", "path component too long")
        if part.startswith(".continuity"):
            raise SyncError("path.unsafe", "reserved sync metadata directory")
    return pure.as_posix()


def canonical_root(value: Any) -> Path:
    """Resolve a user-selected root and refuse non-directories and the filesystem root."""
    if not isinstance(value, (str, os.PathLike)):
        raise SyncError("protocol.json", "root must be a path")
    try:
        root = Path(value).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise SyncError("protocol.unsupported", f"root is not accessible: {exc}") from exc
    if not root.is_dir():
        raise SyncError("protocol.unsupported", "sync root is not a directory")
    if root == Path("/"):
        raise SyncError("protocol.unsupported", "the filesystem root cannot be a sync root")
    return root


def _hash_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while True:
            block = handle.read(HASH_CHUNK)
            if not block:
                break
            size += len(block)
            if size > MAX_FILE_BYTES:
                raise SyncError("limit.exceeded", "file exceeds the 2 GiB sync limit")
            digest.update(block)
    return digest.hexdigest(), size


def scan(root: str | Path, root_id: str) -> dict:
    """Build a content-addressed manifest for one approved root."""
    base = canonical_root(root)
    if not isinstance(root_id, str) or not 8 <= len(root_id) <= 128:
        raise SyncError("protocol.json", "root_id is invalid")
    entries: list[dict] = []
    errors: list[dict] = []
    truncated = False
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = sorted(name for name in dirnames
                             if not name.startswith(".continuity")
                             and not (Path(dirpath) / name).is_symlink())
        for name in sorted(filenames):
            if name.startswith(".continuity"):
                continue
            path = Path(dirpath) / name
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                rel = safe_rel(path.relative_to(base).as_posix())
                digest, size = _hash_file(path)
                stat = path.stat()
            except SyncError as exc:
                errors.append({"rel": name[:200], "code": exc.code, "message": exc.message})
                continue
            except OSError as exc:
                errors.append({"rel": name[:200], "code": "internal", "message": str(exc)[:200]})
                continue
            if len(entries) >= MAX_ENTRIES:
                truncated = True
                break
            entries.append({
                "rel": rel,
                "size": size,
                "mtime_ns": stat.st_mtime_ns,
                "sha256": digest,
                "file_id": hashlib.sha256(f"{root_id}\0{rel}".encode()).hexdigest(),
            })
        if truncated:
            break
    entries.sort(key=lambda item: item["rel"])
    return {
        "schema": "continuity.sync.manifest/1",
        "root_id": root_id,
        "version": MANIFEST_VERSION,
        "generated": now_iso(),
        "entries": entries,
        "errors": errors[:20],
        "truncated": truncated,
    }


def validate_manifest(value: Any) -> dict:
    if not isinstance(value, dict):
        raise SyncError("protocol.json", "manifest must be an object")
    root_id = value.get("root_id")
    if not isinstance(root_id, str) or not 8 <= len(root_id) <= 128:
        raise SyncError("protocol.json", "manifest root_id is invalid")
    entries = value.get("entries")
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise SyncError("limit.exceeded", "manifest entries exceed the limit")
    clean: dict[str, dict] = {}
    for raw in entries:
        if not isinstance(raw, dict):
            raise SyncError("protocol.json", "manifest entry must be an object")
        rel = safe_rel(raw.get("rel"))
        size = raw.get("size")
        digest = raw.get("sha256")
        if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_FILE_BYTES:
            raise SyncError("protocol.json", f"invalid size for {rel}")
        if not isinstance(digest, str) or len(digest) != 64 or any(
                ch not in "0123456789abcdef" for ch in digest):
            raise SyncError("protocol.json", f"invalid sha256 for {rel}")
        if rel in clean:
            raise SyncError("protocol.json", f"duplicate manifest path {rel}")
        clean[rel] = {"rel": rel, "size": size, "sha256": digest,
                      "mtime_ns": int(raw.get("mtime_ns") or 0)}
    return {"root_id": root_id, "entries": clean}


def save_base(path: str | Path, manifest: dict) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(manifest, sort_keys=True).encode()
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".base-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_base(path: str | Path) -> dict | None:
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return None
    try:
        return validate_manifest(raw)
    except SyncError:
        return None


def _map(manifest: dict | None) -> dict[str, dict]:
    if manifest is None:
        return {}
    entries = manifest.get("entries")
    if isinstance(entries, dict):
        # ``load_base`` returns the validated map form; accept it here as well as the wire list.
        manifest = {"root_id": manifest.get("root_id"),
                    "entries": list(entries.values())}
    validated = validate_manifest(manifest)
    return validated["entries"]


def _conflict_name(rel: str, peer: str, digest: str) -> str:
    pure = PurePosixPath(rel)
    name = pure.name
    parent = pure.parent.as_posix()
    stem, dot, suffix = name.rpartition(".")
    if not dot or len(suffix) > 12:
        stem, suffix = name, ""
    label = "".join(ch for ch in peer if ch.isalnum() or ch in "-_")[:24] or "peer"
    out = f"{stem} (conflict {label} {digest[:8]})" + (f".{suffix}" if suffix else "")
    return out if parent in ("", ".") else f"{parent}/{out}"


def plan(local: dict, remote: dict, base: dict | None, *, include_deletions: bool = True,
         peer_label: str = "peer") -> dict:
    """Compute a deterministic plan. The *local* side is the applying device."""
    local_map = _map(local)
    remote_map = _map(remote)
    base_map = _map(base)
    if local.get("root_id") != remote.get("root_id"):
        raise SyncError("protocol.json", "local and remote manifests name different roots")
    ops: list[dict] = []
    handled: set[str] = set()

    local_added = {rel for rel in local_map if rel not in base_map}
    remote_added = {rel for rel in remote_map if rel not in base_map}
    local_deleted = {rel for rel in base_map if rel not in local_map}
    remote_deleted = {rel for rel in base_map if rel not in remote_map}

    # One-side rename: old name is gone here, the other side still has the unchanged old file,
    # and a new name with the same content appeared here. No bytes need to move.
    for old in sorted(local_deleted):
        old_entry = base_map[old]
        source = remote_map.get(old)
        if not source or source["sha256"] != old_entry["sha256"]:
            continue
        candidates = sorted(rel for rel in local_added
                            if local_map[rel]["sha256"] == old_entry["sha256"])
        if len(candidates) != 1:
            continue
        new = candidates[0]
        ops.append({"op": "rename_remote", "rel": old, "to": new, "sha256": old_entry["sha256"],
                    "reason": "local rename; remote still has the old name"})
        handled.update({old, new})

    for old in sorted(remote_deleted - handled):
        old_entry = base_map[old]
        source = local_map.get(old)
        if not source or source["sha256"] != old_entry["sha256"]:
            continue
        candidates = sorted(rel for rel in remote_added - handled
                            if remote_map[rel]["sha256"] == old_entry["sha256"])
        if len(candidates) != 1:
            continue
        new = candidates[0]
        ops.append({"op": "rename_local", "rel": old, "to": new, "sha256": old_entry["sha256"],
                    "reason": "remote rename; local still has the old name"})
        handled.update({old, new})

    # Both sides renamed the same content. Same new name is already converged; different new
    # names are two independent copies and neither is deleted.
    for old in sorted(local_deleted & remote_deleted):
        if old in handled:
            continue
        entry = base_map[old]
        local_new = sorted(rel for rel in local_added if rel not in handled
                           and local_map[rel]["sha256"] == entry["sha256"])
        remote_new = sorted(rel for rel in remote_added if rel not in handled
                            if remote_map[rel]["sha256"] == entry["sha256"])
        if len(local_new) == 1 and len(remote_new) == 1:
            handled.update({old, local_new[0], remote_new[0]})

    for rel in sorted(set(local_map) | set(remote_map)):
        if rel in handled:
            continue
        left = local_map.get(rel)
        right = remote_map.get(rel)
        baseline = base_map.get(rel)
        if left and not right:
            if baseline is None:
                ops.append({"op": "upload", "rel": rel, "size": left["size"],
                            "sha256": left["sha256"], "reason": "new local file"})
            elif left["sha256"] == baseline["sha256"]:
                if include_deletions:
                    ops.append({"op": "delete_local", "rel": rel, "sha256": left["sha256"],
                                "reason": "remote deleted an unchanged local file"})
            else:
                ops.append({"op": "conflict", "rel": rel, "sha256": left["sha256"],
                            "local_sha256": left["sha256"],
                            "reason": "remote deleted, local edited; keep both"})
        elif right and not left:
            if baseline is None:
                ops.append({"op": "download", "rel": rel, "size": right["size"],
                            "sha256": right["sha256"], "reason": "new remote file"})
            elif right["sha256"] == baseline["sha256"]:
                if include_deletions:
                    ops.append({"op": "delete_remote", "rel": rel, "sha256": right["sha256"],
                                "reason": "local deleted an unchanged remote file"})
            else:
                ops.append({"op": "conflict", "rel": rel, "sha256": right["sha256"],
                            "remote_sha256": right["sha256"],
                            "reason": "local deleted, remote edited; keep both"})
        elif left and right:
            if left["sha256"] == right["sha256"]:
                continue
            if baseline is None:
                ops.append({"op": "conflict", "rel": rel, "sha256": left["sha256"],
                            "reason": "both sides created a different file at the same name"})
            elif left["sha256"] == baseline["sha256"]:
                ops.append({"op": "download", "rel": rel, "size": right["size"],
                            "sha256": right["sha256"], "reason": "remote edit"})
            elif right["sha256"] == baseline["sha256"]:
                ops.append({"op": "upload", "rel": rel, "size": left["size"],
                            "sha256": left["sha256"], "reason": "local edit"})
            else:
                ops.append({"op": "conflict", "rel": rel, "sha256": left["sha256"],
                            "local_sha256": left["sha256"],
                            "remote_sha256": right["sha256"],
                            "reason": "both sides edited differently; keep both"})

    ops.sort(key=lambda item: (item["rel"], item["op"]))
    return {
        "schema": "continuity.sync.plan/1",
        "generated": now_iso(),
        "peer": peer_label[:32],
        "ops": ops,
        "requires_deletion_authorization": any(op["op"].startswith("delete") for op in ops),
        "deletion_authorized": False,
    }


def _ensure_parent(root: Path, rel: str) -> Path:
    """Create destination parents without ever traversing a symlink."""
    target = root
    for part in PurePosixPath(rel).parts[:-1]:
        target = target / part
        if target.exists():
            if target.is_symlink() or not target.is_dir():
                raise SyncError("path.unsafe", "destination parent is not a real directory")
        else:
            target.mkdir(mode=0o755)
    resolved = target.resolve()
    if resolved != root and root not in resolved.parents:
        raise SyncError("path.unsafe", "destination escaped the approved root")
    return root / rel


def _copy_verified(source: Path, dest: Path, expected: str, root: Path,
                   source_root: Path | None = None) -> int:
    if source.is_symlink() or not source.is_file():
        raise SyncError("path.unsafe", "source is not a regular file")
    if source_root is not None:
        resolved = source.resolve()
        if resolved != source_root and source_root not in resolved.parents:
            raise SyncError("path.unsafe", "source escaped the approved root")
    actual, size = _hash_file(source)
    if actual != expected:
        raise SyncError("transfer.integrity", "source hash changed before copy")
    dest = _ensure_parent(root, dest.relative_to(root).as_posix())
    if dest.exists() and dest.is_symlink():
        raise SyncError("path.unsafe", "destination is a symlink")
    staging = root / ".continuity-tmp"
    staging.mkdir(mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(staging), prefix="part-")
    try:
        copied = hashlib.sha256()
        with source.open("rb") as reader, os.fdopen(fd, "wb") as writer:
            while True:
                block = reader.read(HASH_CHUNK)
                if not block:
                    break
                copied.update(block)
                writer.write(block)
            writer.flush()
            os.fsync(writer.fileno())
        if copied.hexdigest() != expected:
            raise SyncError("transfer.integrity", "copy hash mismatch")
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, dest)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return size


def _trash(root: Path, rel: str, run_id: str) -> Path:
    source = root / rel
    if source.is_symlink() or not source.is_file():
        raise SyncError("path.unsafe", "refusing to delete a non-regular file")
    target = root / ".continuity-trash" / run_id / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target = target.with_name(f"{target.name}.{uuid.uuid4().hex[:6]}")
    os.replace(source, target)
    return target


def _tombstone(root: Path, rel: str, digest: str) -> None:
    path = root / ".continuity" / "tombstones.json"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        records = json.loads(path.read_text()) if path.exists() else []
        if not isinstance(records, list):
            records = []
    except (OSError, json.JSONDecodeError):
        records = []
    records.append({"rel": rel, "sha256": digest, "deleted": now_iso()})
    path.write_text(json.dumps(records[-5000:], indent=0))
    os.chmod(path, 0o600)


def apply(plan_obj: dict, local: str | Path, remote: str | Path, *,
          allow_deletions: bool = False, peer_label: str = "peer",
          run_id: str | None = None) -> dict:
    """Apply a previewed plan. Deletions require ``allow_deletions=True`` explicitly."""
    local_root = canonical_root(local)
    remote_root = canonical_root(remote)
    ops = plan_obj.get("ops") if isinstance(plan_obj, dict) else None
    if not isinstance(ops, list) or len(ops) > MAX_ENTRIES:
        raise SyncError("protocol.json", "plan.ops is invalid")
    run = run_id or _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    applied: list[dict] = []
    failed: list[dict] = []
    conflicts: list[str] = []
    deletions: list[str] = []

    for raw in ops:
        if not isinstance(raw, dict):
            failed.append({"code": "protocol.json", "message": "op is not an object"})
            continue
        op = raw.get("op")
        try:
            rel = safe_rel(raw.get("rel"))
            digest = raw.get("sha256")
            if not isinstance(digest, str) or len(digest) != 64:
                raise SyncError("protocol.json", "op.sha256 is invalid")
            if op in ("delete_local", "delete_remote"):
                if not allow_deletions:
                    raise SyncError("privacy.blocked",
                                    "deletion requires explicit preview authorization")
                target_root = local_root if op == "delete_local" else remote_root
                _trash(target_root, rel, run)
                _tombstone(target_root, rel, digest)
                deletions.append(rel)
            elif op == "upload":
                _copy_verified(local_root / rel, remote_root / rel, digest, remote_root,
                               local_root)
            elif op == "download":
                _copy_verified(remote_root / rel, local_root / rel, digest, local_root,
                               remote_root)
            elif op in ("rename_local", "rename_remote"):
                new_rel = safe_rel(raw.get("to"))
                root = local_root if op == "rename_local" else remote_root
                source = root / rel
                target = root / new_rel
                if target.exists():
                    raise SyncError("path.unsafe", "rename target already exists")
                _ensure_parent(root, new_rel)
                os.replace(source, target)
            elif op == "conflict":
                left = local_root / rel
                right = remote_root / rel
                label = "".join(ch for ch in peer_label if ch.isalnum() or ch in "-_")[:24]
                if left.is_file() and right.is_file():
                    lhash = str(raw.get("local_sha256") or digest)
                    rhash = str(raw.get("remote_sha256") or digest)
                    lname = _conflict_name(rel, label or "peer", rhash)
                    rname = _conflict_name(rel, "local", lhash)
                    _copy_verified(right, local_root / lname, rhash, local_root, remote_root)
                    _copy_verified(left, remote_root / rname, lhash, remote_root, local_root)
                    conflicts.extend([lname, rname])
                elif left.is_file():
                    lname = _conflict_name(rel, label or "peer", digest)
                    _copy_verified(left, local_root / lname, digest, local_root, local_root)
                    conflicts.append(lname)
                elif right.is_file():
                    rname = _conflict_name(rel, "local", digest)
                    _copy_verified(right, remote_root / rname, digest, remote_root, remote_root)
                    conflicts.append(rname)
                else:
                    raise SyncError("internal", "conflict has no surviving side")
            else:
                raise SyncError("protocol.unsupported", f"unknown sync op {op!r}")
            applied.append({"op": op, "rel": rel})
        except SyncError as exc:
            failed.append({"op": op, "rel": str(raw.get("rel", ""))[:1024],
                           "code": exc.code, "message": exc.message})
        except OSError as exc:
            failed.append({"op": op, "rel": str(raw.get("rel", ""))[:1024],
                           "code": "internal", "message": str(exc)[:200]})
    return {
        "schema": "continuity.sync.result/1",
        "run_id": run,
        "applied": applied,
        "failed": failed,
        "conflicts": conflicts,
        "deletions": deletions,
        "deletion_authorized": bool(allow_deletions),
        "trash": f".continuity-trash/{run}" if deletions else "",
    }
