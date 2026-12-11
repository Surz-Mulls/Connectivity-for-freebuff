"""Transport coordinator for folder sync over the authenticated protocol.

The engine in :mod:`continuityd.sync` is transport-free: it plans and applies between two local
roots. A phone keeps its root behind SAF, so it cannot be handed a filesystem path. This module
turns one engine plan into explicit, bounded operations that the phone performs:

``phone_write``    fetch bytes from the desktop with ``sync.read`` into ``rel``
``desktop_write``  upload bytes with ``sync.chunk`` frames and finalise with ``sync.put.done``
``phone_delete``   delete ``rel`` (only after the same desktop preview authorizes deletions)
``phone_rename``   rename ``from`` to ``to`` inside the approved root

The desktop itself applies only its own renames and deletes, at approval time. Every byte that
crosses the link is checked against the SHA-256 in the approved plan, and a run expires if the
phone never reports a result.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

from .sync import (
    MAX_ENTRIES,
    MAX_FILE_BYTES,
    SyncError,
    _conflict_name,
    _ensure_parent,
    _hash_file,
    _map,
    _tombstone,
    _trash,
    canonical_root,
    load_base,
    now_iso,
    plan,
    safe_rel,
    save_base,
    scan,
    validate_manifest,
)

#: entries that fit in one 1 MiB envelope; a larger folder is refused, never truncated
MAX_WIRE_ENTRIES = 3_000
#: bytes per ``sync.read`` reply and per ``sync.chunk`` blob
SYNC_CHUNK = 64 * 1024
RUN_TTL = 900.0
MAX_RUNS = 8


def root_id_for(root: str | Path) -> str:
    """Stable logical id for one local sync root (not a path, not a secret)."""
    return hashlib.sha256(
        f"continuity.sync.root\0{Path(root).resolve()}".encode()).hexdigest()[:32]


def normalize_manifest(value: Any) -> dict:
    """Validate a wire manifest and return the list form :func:`sync.plan` accepts."""
    clean = validate_manifest(value)
    return {
        "schema": "continuity.sync.manifest/1",
        "root_id": clean["root_id"],
        "entries": [{"rel": entry["rel"], "size": entry["size"],
                     "sha256": entry["sha256"], "mtime_ns": entry["mtime_ns"]}
                    for entry in clean["entries"].values()],
    }


def transport_ops(engine_plan: dict, local: dict, remote: dict, base: dict | None = None, *,
                  peer_label: str = "phone") -> dict:
    """Split one engine plan into phone ops and desktop ops. Pure and deterministic."""
    local_map = _map(local)
    remote_map = _map(remote)
    base_map = _map(base)
    phone: list[dict] = []
    desktop: list[dict] = []
    for op in engine_plan.get("ops", []):
        kind, rel = op["op"], op["rel"]
        if kind == "upload":
            # Desktop -> phone bytes: the phone fetches them with ``sync.read``.
            phone.append({"op": "phone_write", "rel": rel, "size": op["size"],
                          "sha256": op["sha256"], "replace": True})
        elif kind == "download":
            # Phone -> desktop bytes: the phone uploads them before the result is reported.
            phone.append({"op": "desktop_write", "rel": rel, "size": op["size"],
                          "sha256": op["sha256"],
                          "replaces_sha256": (base_map.get(rel) or {}).get("sha256", "")})
        elif kind == "delete_local":
            # The phone already removed its copy; the desktop deletes its unchanged one.
            desktop.append({"op": "desktop_delete", "rel": rel, "sha256": op["sha256"]})
        elif kind == "delete_remote":
            # The desktop already removed its copy; the phone deletes its unchanged one.
            phone.append({"op": "phone_delete", "rel": rel, "sha256": op["sha256"]})
        elif kind == "rename_remote":
            phone.append({"op": "phone_rename", "from": rel, "to": op["to"]})
        elif kind == "rename_local":
            desktop.append({"op": "desktop_rename", "from": rel, "to": op["to"]})
        elif kind == "conflict":
            label = peer_label or "phone"
            right = remote_map.get(rel)
            left = local_map.get(rel)
            if left is not None:
                # Keep the desktop's version on the phone under a new name.
                phone.append({"op": "phone_write",
                              "rel": _conflict_name(rel, "desktop", left["sha256"]),
                              "size": left["size"], "sha256": left["sha256"],
                              "replace": False, "conflict_of": rel})
            if right is not None:
                # Keep the phone's version on the desktop under a different new name.
                desktop.append({"op": "desktop_write",
                                "rel": _conflict_name(rel, label, right["sha256"]),
                                "size": right["size"], "sha256": right["sha256"],
                                "replaces_sha256": ""})
        else:
            raise SyncError("protocol.unsupported", f"unknown sync op {kind!r}")
    phone.sort(key=lambda item: (item.get("rel") or item.get("from") or "", item["op"]))
    desktop.sort(key=lambda item: item["rel"])
    return {"phone_ops": phone, "desktop_ops": desktop}


class SyncService:
    """One paired phone, one configured desktop folder, one approved plan at a time.

    The desktop is the only planner and the only side that authorizes deletions. A manifest is
    answered only after a local approval decision. Runs are bounded in count and lifetime, and a
    run that is never reported expires with its staging files removed.
    """

    def __init__(self, settings, state_path: str | Path,
                 emit: Callable[[str, dict], None] | None = None,
                 approver: Callable[[dict], Awaitable[dict]] | None = None):
        self.settings = settings
        self.state_path = Path(state_path)
        self.emit = emit or (lambda event, data: None)
        #: async callback (preview) -> {"approved": bool, "allow_deletions": bool}
        self.approver = approver
        self._runs: dict[str, dict] = {}
        self._bindings: dict[str, str] = {}
        self._last_result: dict = {}
        self._load_bindings()

    # ---------------------------------------------------------------- bindings
    @property
    def root(self) -> Path | None:
        value = getattr(self.settings, "sync_root", "") or ""
        if not value:
            return None
        try:
            return canonical_root(value)
        except SyncError:
            return None

    @property
    def root_id(self) -> str:
        value = getattr(self.settings, "sync_root_id", "") or ""
        if value:
            return value
        root = self.root
        return root_id_for(root) if root else ""

    def _load_bindings(self) -> None:
        try:
            raw = json.loads(self.state_path.read_text())
        except (OSError, json.JSONDecodeError):
            return
        bindings = raw.get("bindings") if isinstance(raw, dict) else None
        if isinstance(bindings, dict):
            self._bindings = {str(k): str(v) for k, v in bindings.items()
                              if isinstance(k, str) and isinstance(v, str)}

    def _save_bindings(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"bindings": self._bindings}, sort_keys=True).encode()
        fd, tmp = tempfile.mkstemp(dir=str(self.state_path.parent), prefix=".sync-state-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.state_path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def forget_peer(self, fingerprint: str) -> dict:
        self._bindings.pop(fingerprint, None)
        self._save_bindings()
        return {"forgotten": True}

    # ---------------------------------------------------------------- configuration
    def configure(self, root: Any) -> dict:
        target = canonical_root(root)
        new_id = root_id_for(target)
        previous = self.settings.sync_root_id
        self.settings.sync_root = str(target)
        self.settings.sync_root_id = new_id
        if hasattr(self.settings, "save"):
            self.settings.save()
        if previous and previous != new_id:
            self._base_path().unlink(missing_ok=True)
            self._bindings.clear()
            self._save_bindings()
        self.emit("sync.configured", {"root": str(target), "root_id": new_id})
        return self.status()

    def clear(self) -> dict:
        self.settings.sync_root = ""
        self.settings.sync_root_id = ""
        if hasattr(self.settings, "save"):
            self.settings.save()
        self._base_path().unlink(missing_ok=True)
        self._drop_runs()
        return self.status()

    def _base_path(self, pair_id: str | None = None) -> Path:
        pair = pair_id or self._pair_id()
        return self.state_path.with_name(f"sync-base-{pair or 'none'}.json")

    def _pair_id(self) -> str:
        """The logical id the phone chose for its folder; the baseline is keyed by it."""
        if self._bindings:
            return next(iter(self._bindings.values()))
        return self.root_id

    def _root(self) -> Path:
        root = self.root
        if root is None:
            raise SyncError("protocol.unsupported", "no sync root is configured on this desktop")
        return root

    def status(self) -> dict:
        base = load_base(self._base_path(self._pair_id())) if self.root else None
        return {
            "enabled": bool(getattr(self.settings, "sync_enabled", False)),
            "configured": self.root is not None,
            "root": str(self.root) if self.root else "",
            "root_id": self.root_id,
            "base_entries": len((base or {}).get("entries") or {}),
            "pending_runs": len(self._runs),
            "last_result": dict(self._last_result),
            "limits": {"entries": MAX_WIRE_ENTRIES, "chunk": SYNC_CHUNK,
                       "file_bytes": MAX_FILE_BYTES},
        }

    # ---------------------------------------------------------------- runs
    @staticmethod
    def _peer_fingerprint(session) -> str:
        fingerprint = getattr(getattr(session, "peer", None), "fingerprint", "") or ""
        if not fingerprint:
            raise SyncError("identity.untrusted", "folder sync requires an authenticated peer")
        return fingerprint

    def _drop_runs(self) -> None:
        for run in list(self._runs.values()):
            self._remove_staging(run)
        self._runs.clear()

    def _remove_staging(self, run: dict) -> None:
        directory = run.get("staging")
        if not directory:
            return
        try:
            for path in Path(directory).glob("*"):
                path.unlink(missing_ok=True)
            Path(directory).rmdir()
        except OSError:
            pass

    def _expire(self) -> None:
        now = time.time()
        for run_id, run in list(self._runs.items()):
            if now - run["created"] > RUN_TTL:
                self._remove_staging(run)
                self._runs.pop(run_id, None)
        while len(self._runs) > MAX_RUNS:
            oldest = min(self._runs, key=lambda key: self._runs[key]["created"])
            self._remove_staging(self._runs.pop(oldest))

    def _run_for(self, session, run_id: str) -> dict:
        peer = self._peer_fingerprint(session)
        run = self._runs.get(str(run_id))
        if run is None:
            raise SyncError("protocol.unsupported", "unknown or expired sync run")
        if run["peer"] != peer:
            raise SyncError("identity.mismatch", "sync run belongs to another device")
        return run

    # ---------------------------------------------------------------- manifest + plan
    async def on_manifest(self, session, body: Any) -> dict:
        if not getattr(self.settings, "sync_enabled", False):
            raise SyncError("privacy.blocked", "folder sync is disabled")
        if not self.settings.feature_allowed("sync"):
            raise SyncError("privacy.blocked", "folder sync is paused")
        peer = self._peer_fingerprint(session)
        if not isinstance(body, dict):
            raise SyncError("protocol.json", "manifest body must be an object")
        folder = body.get("folder", "")
        if not isinstance(folder, str) or len(folder) > 200:
            raise SyncError("protocol.json", "folder label is invalid")
        self._expire()
        remote = normalize_manifest(body)
        if len(remote["entries"]) > MAX_WIRE_ENTRIES:
            raise SyncError("limit.exceeded", f"folder has more than {MAX_WIRE_ENTRIES} files")
        root = self._root()
        pair_id = remote["root_id"]
        local = await asyncio.to_thread(scan, root, pair_id)
        if local.get("truncated") or len(local["entries"]) > MAX_WIRE_ENTRIES:
            raise SyncError("limit.exceeded",
                            f"desktop folder has more than {MAX_WIRE_ENTRIES} files")
        known = self._bindings.get(peer)
        others = {pair for owner, pair in self._bindings.items()
                  if owner != peer and pair != pair_id}
        if others:
            raise SyncError("capability.denied",
                            "another phone folder is already bound to this desktop folder")
        if known is None:
            self._bindings[peer] = pair_id
            self._save_bindings()
        elif known != pair_id:
            raise SyncError("protocol.json",
                            "the phone selected a different sync folder; clear the binding first")
        base = load_base(self._base_path(pair_id))
        engine = plan(local, remote, base, peer_label="phone")
        if not engine["ops"]:
            # Identical trees still need a baseline, or the first deletion would look like a new
            # file and be re-uploaded instead of asking for the deletion gate.
            local_map, remote_map = _map(local), _map(remote)
            converged = [{"rel": rel, "size": entry["size"],
                          "sha256": entry["sha256"], "mtime_ns": entry["mtime_ns"]}
                         for rel, entry in local_map.items()
                         if (remote_map.get(rel) or {}).get("sha256") == entry["sha256"]]
            save_base(self._base_path(pair_id),
                      {"root_id": pair_id, "entries": converged})
            self.emit("sync.unchanged", {"peer": peer, "folder": folder,
                                          "base_entries": len(converged)})
            return {"approved": True, "no_changes": True, "run_id": "",
                    "root_id": self.root_id, "phone_ops": [], "desktop_ops": [],
                    "desktop_applied": [], "desktop_failed": [], "desktop_skipped": [],
                    "deletion_authorized": False}
        split = transport_ops(engine, local, remote, base)
        run_id = str(uuid.uuid4())
        needs_delete = any(op["op"] in ("desktop_delete", "phone_delete")
                           for op in split["desktop_ops"] + split["phone_ops"])
        preview = {
            "run_id": run_id, "peer": peer,
            "peer_name": getattr(session.peer, "name", "") or "",
            "folder": folder,
            "downloads": sum(1 for op in split["phone_ops"] if op["op"] == "phone_write"),
            "uploads": len(split["desktop_ops"]),
            "phone_deletes": sum(1 for op in split["phone_ops"] if op["op"] == "phone_delete"),
            "desktop_deletes": sum(1 for op in split["desktop_ops"]
                                   if op["op"] == "desktop_delete"),
            "conflicts": sum(1 for op in engine["ops"] if op["op"] == "conflict"),
            "requires_deletion_authorization": needs_delete,
            "deletions": sorted(op["rel"] for op in split["desktop_ops"]
                                if op["op"] == "desktop_delete")[:50],
            "changes": len(engine["ops"]),
        }
        self.emit("sync.preview", preview)
        decision = await self._ask(preview)
        if not decision.get("approved"):
            self.emit("sync.declined", {"run_id": run_id, "peer": peer})
            return {"approved": False, "run_id": run_id,
                    "reason": str(decision.get("reason", "declined on the desktop"))[:200]}
        allow_deletions = bool(decision.get("allow_deletions")) and needs_delete

        applied: list[dict] = []
        failed: list[dict] = []
        skipped: list[dict] = []
        for op in split["desktop_ops"]:
            try:
                if op["op"] == "desktop_rename":
                    self._desktop_rename(root, op["from"], op["to"])
                    applied.append({"op": op["op"], "rel": op["from"]})
                elif op["op"] == "desktop_delete":
                    if not allow_deletions:
                        skipped.append({"op": op["op"], "rel": op["rel"],
                                        "reason": "deletion was not authorized"})
                        continue
                    _trash(root, op["rel"], run_id)
                    _tombstone(root, op["rel"], op["sha256"])
                    applied.append({"op": op["op"], "rel": op["rel"]})
            except (SyncError, OSError) as exc:
                failed.append({"op": op["op"], "rel": op.get("rel", ""),
                               "message": str(exc)[:200]})

        staging = root / ".continuity-tmp" / f"sync-{run_id}"
        staging.mkdir(mode=0o700, parents=True, exist_ok=True)
        phone_ops = list(split["phone_ops"])
        # A refused deletion must keep both sides' copies: the phone's own delete propagates to
        # the desktop, so it is withheld in the same decision.
        if not allow_deletions:
            phone_ops = [op for op in phone_ops if op["op"] != "phone_delete"]
        writes = {op["rel"]: {"sha256": op["sha256"], "size": op["size"], "written": 0,
                              "temp": str(staging / hashlib.sha256(op["rel"].encode()).hexdigest()),
                              "replaces_sha256": op.get("replaces_sha256", "")}
                  for op in phone_ops if op["op"] == "desktop_write"}
        run = {
            "run_id": run_id, "peer": peer, "created": time.time(), "staging": str(staging),
            "root_id": pair_id,
            "phone_write": {op["rel"]: {"sha256": op["sha256"], "size": op["size"]}
                            for op in phone_ops if op["op"] == "phone_write"},
            "desktop_write": writes,
            "verified": set(),
            "phone_ops": phone_ops,
            "deletion_authorized": allow_deletions,
        }
        self._runs[run_id] = run
        self._expire()
        self.emit("sync.started", {"run_id": run_id, "peer": peer, "ops": len(phone_ops)})
        return {
            "approved": True, "run_id": run_id, "root_id": self.root_id,
            "phone_ops": phone_ops, "desktop_ops": split["desktop_ops"],
            "desktop_applied": applied,
            "desktop_failed": failed, "desktop_skipped": skipped,
            "deletion_authorized": allow_deletions,
            "limits": {"chunk": SYNC_CHUNK, "file_bytes": MAX_FILE_BYTES},
        }

    async def _ask(self, preview: dict) -> dict:
        if self.approver is None:
            return {"approved": False, "reason": "no approval channel on the desktop"}
        try:
            result = await asyncio.wait_for(self.approver(preview), timeout=60)
        except (asyncio.TimeoutError, TimeoutError):
            return {"approved": False, "reason": "approval timed out"}
        except Exception:  # an approver bug must never approve a plan
            return {"approved": False, "reason": "approval failed"}
        if not isinstance(result, dict):
            return {"approved": False, "reason": "approval failed"}
        return result

    @staticmethod
    def _desktop_rename(root: Path, old: str, new: str) -> None:
        source = root / safe_rel(old)
        target = root / safe_rel(new)
        if not source.is_file() or source.is_symlink():
            raise SyncError("path.unsafe", "rename source is not a regular file")
        if target.exists():
            raise SyncError("path.unsafe", "rename target already exists")
        _ensure_parent(root, new)
        os.replace(source, target)

    # ---------------------------------------------------------------- bytes
    async def on_read(self, session, body: Any) -> dict:
        if not isinstance(body, dict):
            raise SyncError("protocol.json", "read body must be an object")
        run = self._run_for(session, body.get("run_id", ""))
        rel = safe_rel(body.get("rel"))
        record = run["phone_write"].get(rel)
        if record is None:
            raise SyncError("capability.denied", "this file is not part of the approved plan")
        offset = body.get("offset", -1)
        length = body.get("length", 0)
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise SyncError("protocol.json", "invalid read offset")
        if isinstance(length, bool) or not isinstance(length, int) or not 1 <= length <= SYNC_CHUNK:
            raise SyncError("protocol.json", "invalid read length")
        root = self._root()
        source = root / rel
        if source.is_symlink() or not source.is_file():
            raise SyncError("path.unsafe", "source is no longer a regular file")
        if rel not in run["verified"]:
            digest, size = await asyncio.to_thread(_hash_file, source)
            if digest != record["sha256"] or size != record["size"]:
                raise SyncError("transfer.integrity",
                                "source changed after the plan was approved")
            run["verified"].add(rel)
        if offset > record["size"]:
            raise SyncError("protocol.json", "read offset is past the end of the file")

        def _read() -> bytes:
            with source.open("rb") as handle:
                handle.seek(offset)
                return handle.read(min(length, record["size"] - offset))

        data = await asyncio.to_thread(_read)
        if not data:
            raise SyncError("protocol.unsupported", "read past the end of the file")
        return {"run_id": run["run_id"], "rel": rel, "offset": offset,
                "size": record["size"], "sha256": record["sha256"],
                "data": base64.b64encode(data).decode(),
                "complete": offset + len(data) >= record["size"]}

    async def on_chunk(self, session, header: dict, data: bytes) -> None:
        run = self._run_for(session, header.get("run_id", ""))
        rel = safe_rel(header.get("rel"))
        record = run["desktop_write"].get(rel)
        if record is None:
            raise SyncError("capability.denied", "this file is not part of the approved plan")
        if not data or len(data) > SYNC_CHUNK:
            raise SyncError("limit.exceeded", "invalid sync chunk size")
        offset = header.get("offset", -1)
        if isinstance(offset, bool) or not isinstance(offset, int):
            raise SyncError("protocol.json", "invalid chunk offset")
        if offset != record["written"]:
            raise SyncError("protocol.json", "out-of-order sync chunk")
        if record["written"] + len(data) > record["size"]:
            raise SyncError("limit.exceeded", "sync chunk exceeds the planned size")
        temp = Path(record["temp"])
        if temp.is_symlink():
            raise SyncError("path.unsafe", "staging path is a symlink")
        with open(temp, "ab") as handle:
            handle.write(data)
        record["written"] += len(data)

    async def on_put_done(self, session, body: Any) -> dict:
        if not isinstance(body, dict):
            raise SyncError("protocol.json", "put body must be an object")
        run = self._run_for(session, body.get("run_id", ""))
        rel = safe_rel(body.get("rel"))
        record = run["desktop_write"].get(rel)
        if record is None:
            raise SyncError("capability.denied", "this file is not part of the approved plan")
        if str(body.get("sha256", "")) != record["sha256"]:
            raise SyncError("transfer.integrity", "upload digest does not match the plan")
        temp = Path(record["temp"])
        if not temp.is_file():
            raise SyncError("protocol.unsupported", "no upload was staged for this file")
        actual, size = await asyncio.to_thread(_hash_file, temp)
        if actual != record["sha256"] or size != record["size"]:
            temp.unlink(missing_ok=True)
            raise SyncError("transfer.integrity", "uploaded bytes do not match the plan")
        root = self._root()
        target = _ensure_parent(root, rel)
        if target.exists() and target.is_symlink():
            raise SyncError("path.unsafe", "destination is a symlink")
        expected = record.get("replaces_sha256") or ""
        if target.exists():
            if not expected:
                temp.unlink(missing_ok=True)
                raise SyncError("path.unsafe", "destination already exists")
            current, _ = await asyncio.to_thread(_hash_file, target)
            if current != expected:
                temp.unlink(missing_ok=True)
                raise SyncError("transfer.integrity",
                                "the desktop file changed after the plan was approved")
        await asyncio.to_thread(os.replace, temp, target)
        os.chmod(target, 0o600)
        record["done"] = True
        self.emit("sync.applied", {"run_id": run["run_id"], "rel": rel})
        return {"ok": True, "run_id": run["run_id"], "rel": rel, "size": size}

    def on_result(self, session, body: Any) -> dict:
        if not isinstance(body, dict):
            raise SyncError("protocol.json", "result body must be an object")
        run = self._run_for(session, body.get("run_id", ""))
        applied = body.get("applied", [])
        failed = body.get("failed", [])
        if not isinstance(applied, list) or not isinstance(failed, list):
            raise SyncError("protocol.json", "sync result lists are invalid")
        if len(applied) > MAX_ENTRIES or len(failed) > MAX_ENTRIES:
            raise SyncError("limit.exceeded", "sync result exceeds the limit")
        root = self._root()
        local = scan(root, run["root_id"])
        base_entries: dict[str, dict] = {}
        final = body.get("manifest")
        if final is not None:
            remote = normalize_manifest(final)
            remote_map = _map(remote)
            for rel, entry in _map(local).items():
                other = remote_map.get(rel)
                if other is not None and other["sha256"] == entry["sha256"]:
                    base_entries[rel] = {"rel": rel, "size": entry["size"],
                                         "sha256": entry["sha256"],
                                         "mtime_ns": entry["mtime_ns"]}
            save_base(self._base_path(run["root_id"]),
                      {"root_id": run["root_id"],
                       "entries": list(base_entries.values())})
        self._last_result = {
            "at": now_iso(), "run_id": run["run_id"],
            "applied": len(applied), "failed": len(failed),
            "base_entries": len(base_entries),
        }
        self._remove_staging(run)
        self._runs.pop(run["run_id"], None)
        self.emit("sync.completed", dict(self._last_result))
        return {"ok": True, "run_id": run["run_id"], "base_entries": len(base_entries),
                "failed": len(failed)}
