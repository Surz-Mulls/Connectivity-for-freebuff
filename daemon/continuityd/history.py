"""Local-only activity shelf for sent/received items, links and transfer results.

The shelf exists because §5.O of the handoff prompt asks for a small, privacy-conscious record of
what moved between the devices, with configurable retention and a clear-history action. It is
deliberately *metadata only*:

* clipboard entries record that text moved and how long it was — never the text (the daemon already
  keeps at most the current digest for loop suppression);
* notification bodies are never recorded;
* file entries keep the name/size/peer/direction/result, not the file contents;
* links are recorded because a handoff URL is the item itself.

Storage is a 0600 JSON file under the XDG data directory. Writes are atomic (mkstemp + replace).
Retention is enforced on every write and read, so a long-idle daemon cannot resurrect expired
entries. ``history_enabled`` off means nothing is written and ``snapshot`` is empty.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import time
import uuid
from pathlib import Path

from .config import Settings, config_dir, data_dir

log = logging.getLogger("continuityd.history")

SCHEMA = "continuity.activity/1"
MAX_ITEMS = 200
MAX_TITLE = 240
MAX_DETAIL = 500

#: events that update an existing shelf row instead of adding a new one, keyed by transfer id
_TRANSFER_FINALS = {"transfer.done": "done", "transfer.failed": "failed",
                    "transfer.cancelled": "cancelled"}


class ActivityStore:
    def __init__(self, settings: Settings, path: Path | None = None):
        self.settings = settings
        if path is not None:
            self.path = Path(path)
        elif Path(settings.path) != config_dir() / "settings.json":
            # Tests and portable profiles use an explicit settings file; keep their shelf beside
            # it so a test run cannot write into the real user's data directory.
            self.path = Path(settings.path).parent / "activity.json"
        else:
            self.path = data_dir() / "activity.json"
        self.items: list[dict] = []
        self._load()

    # ---------------------------------------------------------------- policy
    @property
    def enabled(self) -> bool:
        return bool(self.settings.history_enabled)

    def _retention_days(self) -> int:
        try:
            days = int(self.settings.history_retention_days)
        except (TypeError, ValueError):
            days = 7
        return max(1, min(days, 365))

    # ---------------------------------------------------------------- public API
    def record(self, kind: str, title: str, *, direction: str = "system",
               detail: str = "", peer: str = "", status: str = "", ref: str = "",
               size: int | None = None) -> dict | None:
        """Add or update one shelf entry. Returns the stored row, or ``None`` when disabled.

        ``ref`` is an optional stable identifier (a transfer id). Re-recording the same ref updates
        the existing row in place, which is how a started transfer becomes ``done``/``failed``
        without duplicate rows.
        """
        if not self.enabled:
            return None
        title = _clean(title, MAX_TITLE)
        if not title:
            return None
        now = time.time()
        if ref:
            for existing in self.items:
                if existing.get("ref") == ref:
                    existing.update({
                        "kind": _clean(kind, 24) or existing.get("kind", "item"),
                        "direction": _clean(direction, 16) or existing.get("direction", "system"),
                        "title": title,
                        "detail": _clean(detail, MAX_DETAIL),
                        "peer": _clean(peer, 64),
                        "status": _clean(status, 24),
                        "size": _size_or_none(size),
                        "ts": now,
                    })
                    self._trim()
                    self._save()
                    return dict(existing)
        item = {
            "id": str(uuid.uuid4()),
            "ref": _clean(ref, 64),
            "kind": _clean(kind, 24) or "item",
            "direction": _clean(direction, 16) or "system",
            "title": title,
            "detail": _clean(detail, MAX_DETAIL),
            "peer": _clean(peer, 64),
            "status": _clean(status, 24),
            "size": _size_or_none(size),
            "ts": now,
        }
        self.items.insert(0, item)
        self._trim()
        self._save()
        return dict(item)

    def observe(self, event: str, data: dict | None) -> None:
        """Translate daemon bus events into shelf rows. Never raises into the emitter."""
        payload = data if isinstance(data, dict) else {}
        try:
            if event == "transfer.started":
                direction = payload.get("direction")
                self.record(
                    "file", str(payload.get("name", "")),
                    direction={"send": "out", "receive": "in"}.get(str(direction), "system"),
                    detail=_transfer_detail(payload),
                    peer=str(payload.get("peer", "")),
                    status=str(payload.get("state", "")),
                    ref=str(payload.get("id", "")),
                    size=payload.get("size"),
                )
            elif event in _TRANSFER_FINALS:
                transfer_id = str(payload.get("id", ""))
                if transfer_id:
                    self.record(
                        "file", str(payload.get("name", "")) or "File transfer",
                        direction={"send": "out", "receive": "in"}.get(
                            str(payload.get("direction")), "system"),
                        detail=_transfer_detail(payload),
                        peer=str(payload.get("peer", "")),
                        status=_TRANSFER_FINALS[event],
                        ref=transfer_id,
                        size=payload.get("size"),
                    )
            elif event == "handoff.received":
                self.record("link", str(payload.get("url", "")), direction="in",
                            peer=str(payload.get("from", "")), status="received")
            elif event == "handoff.sent":
                self.record("link", str(payload.get("url", "")), direction="out",
                            peer=str(payload.get("to", "")), status="sent")
            elif event == "clipboard.sent":
                length = payload.get("length")
                self.record("clipboard", "Clipboard sent", direction="out",
                            detail=_count_detail(length), status="sent")
            elif event == "clipboard.updated":
                # The event carries a preview; it is deliberately NOT persisted or copied.
                length = payload.get("length")
                self.record("clipboard", "Clipboard received", direction="in",
                            detail=_count_detail(length), status="received")
        except Exception:  # noqa: BLE001 - a shelf write must never break a live session
            log.debug("activity observation failed for %s", event, exc_info=True)

    def snapshot(self) -> list[dict]:
        if not self.enabled:
            return []
        self._trim()
        return [dict(item) for item in self.items]

    def clear(self) -> int:
        removed = len(self.items)
        self.items = []
        self._save()
        return removed

    # ---------------------------------------------------------------- persistence
    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            log.warning("ignoring unreadable activity shelf %s: %s", self.path, exc)
            return
        rows = raw.get("items") if isinstance(raw, dict) else None
        if not isinstance(rows, list):
            return
        cleaned: list[dict] = []
        for row in rows[:MAX_ITEMS]:
            if not isinstance(row, dict):
                continue
            title = _clean(row.get("title"), MAX_TITLE)
            if not title:
                continue
            cleaned.append({
                "id": _clean(row.get("id"), 64) or str(uuid.uuid4()),
                "ref": _clean(row.get("ref"), 64),
                "kind": _clean(row.get("kind"), 24) or "item",
                "direction": _clean(row.get("direction"), 16) or "system",
                "title": title,
                "detail": _clean(row.get("detail"), MAX_DETAIL),
                "peer": _clean(row.get("peer"), 64),
                "status": _clean(row.get("status"), 24),
                "size": _size_or_none(row.get("size")),
                "ts": _timestamp(row.get("ts")),
            })
        cleaned.sort(key=lambda item: item["ts"], reverse=True)
        self.items = cleaned[:MAX_ITEMS]
        self._trim()

    def _trim(self) -> int:
        cutoff = time.time() - self._retention_days() * 86400
        before = len(self.items)
        self.items = [item for item in self.items if item["ts"] >= cutoff]
        if len(self.items) > MAX_ITEMS:
            self.items = self.items[:MAX_ITEMS]
        return before - len(self.items)

    def _save(self) -> None:
        target = self.path
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".activity-")
            try:
                with os.fdopen(fd, "w") as handle:
                    json.dump({"schema": SCHEMA, "items": self.items}, handle, indent=2)
                os.chmod(tmp, 0o600)
                os.replace(tmp, target)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        except OSError as exc:
            # A read-only or full disk must not break clipboard/file handling.
            log.warning("could not persist activity shelf: %s", exc)


def _clean(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    return value.replace("\x00", "").strip()[:limit]


def _size_or_none(value) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None


def _timestamp(value) -> float:
    if isinstance(value, bool):
        return time.time()
    if isinstance(value, (int, float)) and value >= 0:
        return float(value)
    return time.time()


def _transfer_detail(payload: dict) -> str:
    size = _size_or_none(payload.get("size"))
    if size is None:
        return ""
    return f"{size} bytes"


def _count_detail(value) -> str:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return ""
    return f"{value} characters"
