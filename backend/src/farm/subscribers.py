"""Who Farmie is allowed to ring, and what they asked to be rung about.

Outbound is consent-shaped in a way inbound never is: the farmer did not dial
us, so the only thing that makes the call legitimate is a record that they
asked for it and a way to make it stop. That record is this file.

Stored as one JSON file rather than a database for the same reason the farm
diary is JSON lines — a farmer's own data should stay readable, and a co-op
clerk should be able to add a member in any text editor.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .crops import find_crop
from .logbook import log_dir, now_ist

# Alert kinds a farmer can subscribe to. Kept as plain strings so the JSON file
# stays hand-editable.
PRICE_ALERT = "price"
PEST_ALERT = "pest"
RAIN_ALERT = "rain"
ALERT_KINDS = (PRICE_ALERT, PEST_ALERT, RAIN_ALERT)


def subscribers_file() -> Path:
    """Where the registry lives. Override with FARMIE_SUBSCRIBERS_FILE."""
    override = os.environ.get("FARMIE_SUBSCRIBERS_FILE")
    if override:
        path = Path(override)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    return log_dir() / "subscribers.json"


def load_all() -> list[dict[str, Any]]:
    """Every registered farmer, opted out or not."""
    path = subscribers_file()
    if not path.exists():
        return []
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    records = data.get("subscribers") if isinstance(data, dict) else data
    return records if isinstance(records, list) else []


def save_all(records: list[dict[str, Any]]) -> None:
    path = subscribers_file()
    payload = {
        "_note": "Farmie outbound call registry. Farmers who asked to be called.",
        "updated_at": now_ist().isoformat(timespec="seconds"),
        "subscribers": records,
    }
    # Write-then-rename so an interrupted write cannot leave a truncated
    # registry — losing this file means either calling nobody or, worse,
    # calling someone who opted out.
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def get(farmer_id: str) -> dict[str, Any] | None:
    for record in load_all():
        if record.get("farmer_id") == farmer_id:
            return record
    return None


def find_by_phone(phone: str) -> dict[str, Any] | None:
    """Look a farmer up by the number or SIP address on the call.

    The same farmer reaches us as "+91 98765 43210", "919876543210" and plain
    "9876543210" depending on which leg of the network wrote the header, so
    matching has to survive all three — see `_same_number`.
    """
    if not phone:
        return None
    for record in load_all():
        stored = str(record.get("phone", ""))
        if not stored:
            continue
        if _same_number(stored, phone) or _same_uri(stored, phone):
            return record
    return None


def _digits(value: str) -> str:
    return "".join(c for c in value if c.isdigit())


# Indian mobile numbers are ten digits. Everything in front is a country or
# trunk prefix that different carriers add and drop at will, so the last ten
# are the part that actually identifies the subscriber.
_SUBSCRIBER_DIGITS = 10


def _same_number(a: str, b: str) -> bool:
    left, right = _digits(a), _digits(b)
    if not left or not right:
        return False
    if left == right:
        return True
    if min(len(left), len(right)) < _SUBSCRIBER_DIGITS:
        return False
    return left[-_SUBSCRIBER_DIGITS:] == right[-_SUBSCRIBER_DIGITS:]


def _same_uri(a: str, b: str) -> bool:
    """SIP addresses carry no digits, so they are compared as text."""
    return _normalise_uri(a) == _normalise_uri(b) if "@" in a or "@" in b else False


def _normalise_uri(value: str) -> str:
    text = value.strip().lower()
    for prefix in ("sip:", "sips:"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    return text


def upsert(
    farmer_id: str,
    phone: str,
    name_hi: str | None = None,
    district: str | None = None,
    district_hi: str | None = None,
    state: str | None = None,
    crops: list[str] | None = None,
    alerts: list[str] | None = None,
    price_thresholds: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Add a farmer, or update the one already registered under this id.

    `district` is English because that is what the weather and mandi APIs
    expect; `district_hi` is the same place in Devanagari, for the half of the
    call that gets spoken rather than looked up.
    """
    records = load_all()
    existing = next((r for r in records if r.get("farmer_id") == farmer_id), None)

    record = existing or {"farmer_id": farmer_id, "registered_at": _stamp()}
    record["phone"] = phone
    if name_hi is not None:
        record["name_hi"] = name_hi
    if district is not None:
        record["district"] = district
    if district_hi is not None:
        record["district_hi"] = district_hi
    if state is not None:
        record["state"] = state
    if crops is not None:
        record["crops"] = [_crop_key(c) for c in crops]
    if alerts is not None:
        record["alerts"] = [a for a in alerts if a in ALERT_KINDS]
    if price_thresholds is not None:
        record["price_thresholds"] = {
            _crop_key(k): float(v) for k, v in price_thresholds.items()
        }
    record.setdefault("district_hi", None)
    record.setdefault("crops", [])
    record.setdefault("alerts", list(ALERT_KINDS))
    record.setdefault("price_thresholds", {})
    record.setdefault("opted_out", False)

    if existing is None:
        records.append(record)
    save_all(records)
    return record


def _crop_key(name: str) -> str:
    """Store crops by canonical key so 'प्याज', 'pyaaz' and 'onion' all match."""
    crop = find_crop(name)
    return crop["key"] if crop else name


def _stamp() -> str:
    return now_ist().isoformat(timespec="seconds")


def opt_out(farmer_id: str, reason: str | None = None) -> dict[str, Any]:
    """Stop calling this farmer. The promise made in the call opening.

    Never deletes the record: a deleted farmer would be re-added by the next
    import and start getting calls again. The tombstone is the point.
    """
    records = load_all()
    for record in records:
        if record.get("farmer_id") == farmer_id:
            record["opted_out"] = True
            record["opted_out_at"] = _stamp()
            if reason:
                record["opted_out_reason"] = reason
            save_all(records)
            return {"opted_out": True, "farmer_id": farmer_id}
    return {"opted_out": False, "farmer_id": farmer_id, "reason": "not_registered"}


def opt_in(farmer_id: str) -> dict[str, Any]:
    """Undo an opt-out, if the farmer changes their mind."""
    records = load_all()
    for record in records:
        if record.get("farmer_id") == farmer_id:
            record["opted_out"] = False
            record.pop("opted_out_at", None)
            record.pop("opted_out_reason", None)
            save_all(records)
            return {"opted_in": True, "farmer_id": farmer_id}
    return {"opted_in": False, "farmer_id": farmer_id, "reason": "not_registered"}


def callable_subscribers(kind: str | None = None) -> list[dict[str, Any]]:
    """Farmers we may ring: registered, not opted out, and wanting this alert."""
    result = []
    for record in load_all():
        if record.get("opted_out"):
            continue
        if not record.get("phone"):
            continue
        if kind and kind not in record.get("alerts", list(ALERT_KINDS)):
            continue
        result.append(record)
    return result


def wants(record: dict[str, Any], kind: str) -> bool:
    return not record.get("opted_out") and kind in record.get(
        "alerts", list(ALERT_KINDS)
    )
