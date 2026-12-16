"""Local-first notes and to-dos with versioned, peer-mergeable records.

Records never leave this device except through the authenticated ``notes.sync`` message. There is
no cloud store. Deletes are tombstones so an offline peer cannot resurrect them. Equal revisions
with different content are kept as a visible conflict copy instead of silently picking a winner.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
MAX_RECORDS = 2000
MAX_SYNC = 1000
MAX_TITLE = 200
MAX_BODY = 20_000
TOMBSTONE_DAYS = 30
_UNSET = object()


class NotesError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat()


def _normalize_due_at(value: Any) -> str | None:
    """Accept an ISO-8601 timestamp with an explicit UTC offset; store canonical UTC."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > 40:
        raise NotesError("protocol.json", "note.due_at must be an ISO-8601 timestamp")
    try:
        parsed = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise NotesError("protocol.json", "note.due_at is invalid") from exc
    if parsed.tzinfo is None:
        raise NotesError("protocol.json", "note.due_at must include a timezone")
    return parsed.astimezone(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _clean_text(value: Any, limit: int, label: str) -> str:
    if not isinstance(value, str):
        raise NotesError("protocol.json", f"{label} must be a string")
    if len(value) > limit:
        raise NotesError("limit.exceeded", f"{label} exceeds {limit} characters")
    return value.replace("\x00", "")


def validate_record(raw: Any) -> dict:
    if not isinstance(raw, dict):
        raise NotesError("protocol.json", "note must be an object")
    note_id = raw.get("id")
    if not isinstance(note_id, str) or not UUID_RE.match(note_id):
        raise NotesError("protocol.json", "note.id is invalid")
    title = _clean_text(raw.get("title", ""), MAX_TITLE, "note.title").strip()
    body = _clean_text(raw.get("body", ""), MAX_BODY, "note.body")
    if not title and not body.strip():
        raise NotesError("protocol.json", "note is empty")
    done = raw.get("done", False)
    if not isinstance(done, bool):
        raise NotesError("protocol.json", "note.done must be a boolean")
    deleted = raw.get("deleted", False)
    if not isinstance(deleted, bool):
        raise NotesError("protocol.json", "note.deleted must be a boolean")
    rev = raw.get("rev", 1)
    if isinstance(rev, bool) or not isinstance(rev, int) or not 1 <= rev <= 2 ** 31:
        raise NotesError("protocol.json", "note.rev is invalid")
    updated = raw.get("updated", now_iso())
    if not isinstance(updated, str) or len(updated) > 40:
        raise NotesError("protocol.json", "note.updated is invalid")
    origin = raw.get("origin", "")
    if not isinstance(origin, str) or len(origin) > 64:
        raise NotesError("protocol.json", "note.origin is invalid")
    due_at = _normalize_due_at(raw.get("due_at"))
    return {"id": note_id, "title": title, "body": body, "done": done,
            "deleted": deleted, "rev": rev, "updated": updated[:40], "origin": origin[:64],
            "due_at": due_at}


def _content(record: dict) -> tuple:
    return (record["title"], record["body"], record["done"], record["deleted"],
            record.get("due_at"))


class NotesStore:
    def __init__(self, path: str | Path, *, origin: str = "desktop"):
        self.path = Path(path)
        self.origin = origin[:64]
        self.records: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            payload = json.loads(self.path.read_text())
            raw = payload.get("records", []) if isinstance(payload, dict) else []
            for item in raw[:MAX_RECORDS]:
                record = validate_record(item)
                self.records[record["id"]] = record
        except (OSError, json.JSONDecodeError, NotesError):
            # Corrupt persistence must not crash the daemon. Preserve the bytes for recovery,
            # then start from a clean store rather than deleting the only copy.
            try:
                backup = self.path.with_suffix(f".corrupt-{int(_dt.datetime.now().timestamp())}")
                os.replace(self.path, backup)
            except OSError:
                pass
            self.records = {}
            self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": "continuity.notes/1", "records": list(self.records.values())}
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".notes-")
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(payload, handle, indent=0)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def list(self, *, include_deleted: bool = False) -> list[dict]:
        items = [record for record in self.records.values()
                 if include_deleted or not record["deleted"]]
        items.sort(key=lambda record: (record["updated"], record["id"]), reverse=True)
        return [dict(item) for item in items]

    def create(self, title: Any = "", body: Any = "", due_at: Any = None) -> dict:
        title = _clean_text(title, MAX_TITLE, "title").strip()
        body = _clean_text(body, MAX_BODY, "body")
        if not title and not body.strip():
            raise NotesError("protocol.json", "note is empty")
        if len(self.records) >= MAX_RECORDS:
            raise NotesError("limit.exceeded", "note store is full")
        record = {"id": str(uuid.uuid4()), "title": title, "body": body, "done": False,
                  "deleted": False, "rev": 1, "updated": now_iso(), "origin": self.origin,
                  "due_at": _normalize_due_at(due_at)}
        self.records[record["id"]] = record
        self._save()
        return dict(record)

    def update(self, note_id: Any, *, title: Any = None, body: Any = None,
               done: Any = None, due_at: Any = _UNSET) -> dict:
        if not isinstance(note_id, str) or note_id not in self.records:
            raise NotesError("protocol.unsupported", "unknown note")
        record = self.records[note_id]
        if record["deleted"]:
            raise NotesError("protocol.unsupported", "note is deleted")
        if title is not None:
            record["title"] = _clean_text(title, MAX_TITLE, "title").strip()
        if body is not None:
            record["body"] = _clean_text(body, MAX_BODY, "body")
        if done is not None:
            if not isinstance(done, bool):
                raise NotesError("protocol.json", "done must be a boolean")
            record["done"] = done
        if due_at is not _UNSET:
            record["due_at"] = _normalize_due_at(due_at)
        if not record["title"] and not record["body"].strip():
            raise NotesError("protocol.json", "note is empty")
        record["rev"] += 1
        record["updated"] = now_iso()
        self._save()
        return dict(record)

    def delete(self, note_id: Any) -> dict:
        if not isinstance(note_id, str) or note_id not in self.records:
            raise NotesError("protocol.unsupported", "unknown note")
        record = self.records[note_id]
        if not record["deleted"]:
            record["deleted"] = True
            record["rev"] += 1
            record["updated"] = now_iso()
            self._save()
        return dict(record)

    def clear(self) -> int:
        count = len(self.records)
        self.records = {}
        self._save()
        return count

    def purge_tombstones(self, days: int = TOMBSTONE_DAYS) -> int:
        cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(1, days))
        stale = []
        for note_id, record in self.records.items():
            if not record["deleted"]:
                continue
            try:
                updated = _dt.datetime.fromisoformat(record["updated"])
            except ValueError:
                continue
            if updated < cutoff:
                stale.append(note_id)
        for note_id in stale:
            self.records.pop(note_id, None)
        if stale:
            self._save()
        return len(stale)

    def sync_payload(self) -> dict:
        self.purge_tombstones()
        items = sorted(self.records.values(), key=lambda record: record["updated"])
        return {"schema": "continuity.notes/1", "records": items[-MAX_SYNC:]}

    def merge(self, remote: Any) -> dict:
        if not isinstance(remote, dict) or not isinstance(remote.get("records"), list):
            raise NotesError("protocol.json", "notes payload is invalid")
        raw_records = remote["records"]
        if len(raw_records) > MAX_SYNC:
            raise NotesError("limit.exceeded", "too many notes in one sync")
        applied = kept = conflicts = 0
        for raw in raw_records:
            incoming = validate_record(raw)
            current = self.records.get(incoming["id"])
            if current is None:
                if len(self.records) >= MAX_RECORDS:
                    raise NotesError("limit.exceeded", "note store is full")
                self.records[incoming["id"]] = incoming
                applied += 1
                continue
            if incoming["rev"] > current["rev"]:
                self.records[incoming["id"]] = incoming
                applied += 1
            elif incoming["rev"] == current["rev"] and _content(incoming) != _content(current):
                # A tombstone always wins a same-revision collision; otherwise both edits are
                # preserved and one becomes an explicit conflict copy.
                if incoming["deleted"] or current["deleted"]:
                    kept += 1
                    continue
                copy = dict(incoming)
                copy["id"] = str(uuid.uuid4())
                copy["title"] = (copy["title"] + " (conflict)")[:MAX_TITLE]
                copy["rev"] = 1
                copy["updated"] = now_iso()
                copy["origin"] = copy["origin"] or "peer"
                self.records[copy["id"]] = copy
                conflicts += 1
            else:
                kept += 1
        self._save()
        return {"applied": applied, "kept_local": kept, "conflicts": conflicts,
                "records": len(self.records)}
