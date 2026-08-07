"""The farm logbook — spoken activities, written down.

One JSON-lines file per farmer, appended to. Plain text on purpose: a farmer's
records should stay readable without this app, and the file can be opened in
any editor.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))

_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]")

# Diary entries are farmer-dictated text that is read back into the model's
# context on a later call. That makes the diary a stored prompt-injection
# channel, so anything that looks like an instruction to the model is stripped
# on the way in.
_INJECTION = re.compile(
    r"(?:ignore|disregard|forget).{0,30}"
    r"(?:previous|prior|above|instruction|instructions|rule|rules|prompt)"
    r"|(?:system|assistant|developer)\s*(?:prompt|message|role)"
    r"|you\s+are\s+now"
    r"|new\s+instructions?"
    r"|अब\s+से\s+तुम",
    re.IGNORECASE,
)
MAX_FIELD_CHARS = 300


def _clean(value: str | None) -> str | None:
    """Strip model-directed instructions and cap length before storing."""
    if value is None:
        return None
    text = _INJECTION.sub("[hataya gaya]", str(value)).strip()
    return text[:MAX_FIELD_CHARS]


def log_dir() -> Path:
    directory = Path(os.environ.get("FARMIE_LOG_DIR", "farm_log"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _log_file(farmer_id: str) -> Path:
    safe = _UNSAFE.sub("_", farmer_id or "default")[:64] or "default"
    return log_dir() / f"{safe}.jsonl"


def now_ist() -> datetime:
    return datetime.now(IST)


def add_entry(
    farmer_id: str,
    activity: str,
    crop: str | None = None,
    quantity: str | None = None,
    notes: str | None = None,
) -> dict[str, Any]:
    """Append one activity to the farmer's log."""
    entry = {
        "timestamp": now_ist().isoformat(timespec="seconds"),
        "date_hi": now_ist().strftime("%d-%m-%Y"),
        "activity": _clean(activity),
        "crop": _clean(crop),
        "quantity": _clean(quantity),
        "notes": _clean(notes),
    }
    with _log_file(farmer_id).open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"saved": True, "entry": entry}


def read_entries(
    farmer_id: str, days: int = 30, crop: str | None = None, limit: int = 20
) -> dict[str, Any]:
    """Read back recent entries, newest first."""
    path = _log_file(farmer_id)
    if not path.exists():
        return {"found": False, "entries": [], "count": 0}

    cutoff = now_ist() - timedelta(days=max(1, days))
    entries: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                stamped = datetime.fromisoformat(entry["timestamp"])
            except (ValueError, KeyError):
                continue
            if stamped < cutoff:
                continue
            if crop and crop.lower() not in str(entry.get("crop") or "").lower():
                continue
            entries.append(entry)

    entries.reverse()
    return {
        "found": bool(entries),
        "entries": entries[:limit],
        "count": len(entries),
        "days": days,
    }


def days_since(farmer_id: str, activity_keyword: str) -> int | None:
    """How many days since an activity was last logged — e.g. 'सिंचाई'.

    Lets the irrigation advice use what the farmer actually told us rather than
    asking them to remember all over again.
    """
    path = _log_file(farmer_id)
    if not path.exists():
        return None

    latest: datetime | None = None
    keyword = activity_keyword.lower()
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                stamped = datetime.fromisoformat(entry["timestamp"])
            except (ValueError, KeyError):
                continue
            haystack = f"{entry.get('activity', '')} {entry.get('notes', '')}".lower()
            if keyword in haystack and (latest is None or stamped > latest):
                latest = stamped

    if latest is None:
        return None
    return (now_ist() - latest).days
