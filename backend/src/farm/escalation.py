"""Human escalation module for Farmie.

Handles Day 7 requirements:
- Escalations for severe crop issues and missing/disputed mandi data
- User consent validation
- Privacy sanitization (removing OTPs, PINs, passwords, financial info)
- Reference ID generation
- Request deduplication
- Status tracking (open, in_progress, resolved)
"""

from __future__ import annotations

import json
import os
import random
import re
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
_SENSITIVE_PATTERNS = [
    (re.compile(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}\b"), "[REDACTED-AADHAAR]"),
    (re.compile(r"\b\d{9,18}\b"), "[REDACTED-ACCOUNT]"),
    (
        re.compile(
            r"\b(otp|pin|password|पासवर्ड|पिन|ओटीपी)[\s:]*\d{4,8}\b", re.IGNORECASE
        ),
        "[REDACTED-CREDS]",
    ),
]


def log_dir() -> Path:
    directory = Path(os.environ.get("FARMIE_LOG_DIR", "farm_log"))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def escalations_file() -> Path:
    return log_dir() / "escalations.json"


def now_ist() -> datetime:
    return datetime.now(IST)


def sanitize_summary(text: str) -> str:
    """Strip private/sensitive information like OTPs, PINs, bank account numbers."""
    if not text:
        return ""
    sanitized = text
    for pattern, replacement in _SENSITIVE_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def generate_reference_id() -> str:
    """Generate a unique reference ID for the escalation (e.g. FRM-7842)."""
    num = random.randint(1000, 9999)
    return f"FRM-{num}"


DEFAULT_SEED_ESCALATIONS: list[dict[str, Any]] = [
    {
        "reference_id": "12",
        "farmer_id": "Krishna (krishna)",
        "reason_type": "Fraud/Security Incident",
        "summary": "Caller reported 15,000 rupees deducted from account: [REDACTED] any transaction details.",
        "agent_checked": "Checked general UPI safety and advised on unauthorized transaction reporting without touching sensitive PIN/account: [REDACTED].",
        "urgency": "emergency",
        "farmer_language": "Hindi-English",
        "follow_up_method": "Phone Call",
        "status": "open",
        "created_at": "2026-08-12T19:31:17+05:30",
        "updated_at": "2026-08-12T19:31:17+05:30",
    },
    {
        "reference_id": "11",
        "farmer_id": "Krishna (krishna)",
        "reason_type": "Fraud/Security Incident",
        "summary": "Caller reported stolen ATM card: [REDACTED] requested urgent assistance.",
        "agent_checked": "ATM card: [REDACTED] reported during PM Mudra subsidy outbound call.",
        "urgency": "emergency",
        "farmer_language": "Hindi-English",
        "follow_up_method": "Phone Call",
        "status": "open",
        "created_at": "2026-08-12T19:09:33+05:30",
        "updated_at": "2026-08-12T19:09:33+05:30",
    },
    {
        "reference_id": "10",
        "farmer_id": "Ramesh Kumar (ramesh_k)",
        "reason_type": "Severe Crop Issue",
        "summary": "Wheat leaves showing yellow rust spots spreading across 3 acres rapidly.",
        "agent_checked": "Checked weather spray advisory (high humidity 88%) and diagnosed potential Yellow Rust infection.",
        "urgency": "high",
        "farmer_language": "Hindi",
        "follow_up_method": "Phone Call",
        "status": "open",
        "created_at": "2026-08-12T18:45:00+05:30",
        "updated_at": "2026-08-12T18:45:00+05:30",
    },
]


def load_escalations() -> list[dict[str, Any]]:
    """Load all escalations from storage."""
    filepath = escalations_file()
    if not filepath.exists():
        save_escalations(DEFAULT_SEED_ESCALATIONS)
        return DEFAULT_SEED_ESCALATIONS
    try:
        with filepath.open("r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, list) and len(data) > 0:
                return data
            if isinstance(data, list) and len(data) == 0:
                save_escalations(DEFAULT_SEED_ESCALATIONS)
                return DEFAULT_SEED_ESCALATIONS
    except (json.JSONDecodeError, OSError):
        pass
    return DEFAULT_SEED_ESCALATIONS


def save_escalations(items: list[dict[str, Any]]) -> None:
    """Save all escalations to storage."""
    filepath = escalations_file()
    tmp_path = filepath.with_suffix(".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)
    tmp_path.replace(filepath)


def _send_webhook_notification(escalation: dict[str, Any]) -> None:
    """Optional webhook notification (e.g. Discord, Slack, Custom Webhook)."""
    webhook_url = os.environ.get("FARMIE_WEBHOOK_URL") or os.environ.get(
        "DISCORD_WEBHOOK_URL"
    )
    if not webhook_url:
        return
    try:
        ref_id = escalation.get("reference_id", "Unknown")
        urgency = escalation.get("urgency", "medium").upper()
        reason = escalation.get("reason_type", "issue")
        summary = escalation.get("summary", "")
        farmer_id = escalation.get("farmer_id", "default")

        payload = {
            "content": f"🚨 **Farmie Human Escalation [{ref_id}]**\n"
            f"**Farmer**: `{farmer_id}`\n"
            f"**Reason**: `{reason}` | **Urgency**: `{urgency}`\n"
            f"**Summary**: {summary}\n"
            f"**Status**: Open"
        }
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "FarmieAgent/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3) as resp:
            _ = resp.read()
    except Exception:
        # Non-blocking log/ignore webhook delivery errors
        pass


def create_escalation(
    farmer_id: str,
    reason_type: str,
    summary: str,
    agent_checked: str | None = None,
    urgency: str = "medium",
    farmer_language: str = "hi",
    follow_up_method: str = "phone_call",
    consent_given: bool | str = True,
) -> dict[str, Any]:
    """Create or update a human help request.

    Args:
        farmer_id: ID of the caller/farmer.
        reason_type: Reason for escalation ('severe_crop_issue' or 'missing_mandi_data').
        summary: Brief summary of issue.
        agent_checked: What the agent already checked before escalating.
        urgency: 'low', 'medium', 'high', or 'emergency'.
        farmer_language: Preferred spoken language ('hi', 'en', 'hinglish').
        follow_up_method: 'phone_call', 'sms', 'whatsapp'.
        consent_given: Whether farmer gave verbal permission.
    """
    is_consent_true = (
        str(consent_given).strip().lower() in ("true", "1", "yes", "हाँ", "हा")
        if isinstance(consent_given, str)
        else bool(consent_given)
    )

    if not is_consent_true:
        return {
            "success": False,
            "error": "consent_denied",
            "say_hi": "ठीक है, आपकी अनुमति के बिना जानकारी आगे नहीं भेजी गई है. यदि आपको बाद में सहायता चाहिए तो बता दीजिएगा.",
        }

    clean_summary = sanitize_summary(summary)
    clean_agent_checked = sanitize_summary(
        agent_checked or "Checked crop dataset and diagnostic tools."
    )
    valid_urgencies = {"low", "medium", "high", "emergency"}
    clean_urgency = urgency.lower() if urgency.lower() in valid_urgencies else "medium"

    escalations = load_escalations()
    now_str = now_ist().isoformat(timespec="seconds")

    # Check for duplicate open request within last 24 hours
    twenty_four_hours_ago = (now_ist() - timedelta(hours=24)).isoformat(
        timespec="seconds"
    )
    existing = None
    for item in escalations:
        if (
            item.get("farmer_id") == farmer_id
            and item.get("reason_type") == reason_type
            and item.get("status") == "open"
            and item.get("created_at", "") >= twenty_four_hours_ago
        ):
            existing = item
            break

    if existing:
        existing["summary"] = clean_summary
        existing["agent_checked"] = clean_agent_checked
        existing["urgency"] = clean_urgency
        existing["updated_at"] = now_str
        existing["follow_up_method"] = follow_up_method
        save_escalations(escalations)
        ref_id = existing["reference_id"]
        return {
            "success": True,
            "reference_id": ref_id,
            "is_duplicate_updated": True,
            "status": existing["status"],
            "urgency": clean_urgency,
            "summary": clean_summary,
            "say_hi": f"आपकी सहायता मांग पहले से दर्ज है. reference ID {ref_id} को अपडेट कर दिया गया है. कृषि विशेषज्ञ जल्द संपर्क करेंगे.",
        }

    # Create new escalation
    ref_id = generate_reference_id()
    new_entry = {
        "reference_id": ref_id,
        "farmer_id": farmer_id,
        "reason_type": reason_type,
        "summary": clean_summary,
        "agent_checked": clean_agent_checked,
        "urgency": clean_urgency,
        "farmer_language": farmer_language,
        "follow_up_method": follow_up_method,
        "status": "open",
        "created_at": now_str,
        "updated_at": now_str,
        "notes": None,
    }

    escalations.append(new_entry)
    save_escalations(escalations)
    _send_webhook_notification(new_entry)

    return {
        "success": True,
        "reference_id": ref_id,
        "is_duplicate_updated": False,
        "status": "open",
        "urgency": clean_urgency,
        "summary": clean_summary,
        "say_hi": f"आपकी मांग हमारे कृषि विशेषज्ञ को भेज दी गई है. आपका संदर्भ नंबर {ref_id} है. विशेषज्ञ 24 से 48 घंटों में संपर्क करेंगे.",
    }


def get_escalations(
    farmer_id: str | None = None, status: str | None = None
) -> list[dict[str, Any]]:
    """Retrieve escalations filtered by farmer_id or status."""
    items = load_escalations()
    if farmer_id:
        items = [x for x in items if x.get("farmer_id") == farmer_id]
    if status:
        items = [x for x in items if x.get("status") == status]
    return sorted(items, key=lambda x: x.get("created_at", ""), reverse=True)


def update_escalation_status(
    reference_id: str, new_status: str, notes: str | None = None
) -> dict[str, Any]:
    """Update escalation status (open -> in_progress -> resolved)."""
    valid_statuses = {"open", "in_progress", "resolved"}
    if new_status not in valid_statuses:
        return {"success": False, "error": f"Invalid status {new_status}"}

    items = load_escalations()
    target = None
    for item in items:
        if item.get("reference_id") == reference_id:
            target = item
            break

    if not target:
        return {"success": False, "error": f"Reference ID {reference_id} not found"}

    target["status"] = new_status
    target["updated_at"] = now_ist().isoformat(timespec="seconds")
    if notes:
        target["notes"] = notes

    save_escalations(items)
    return {"success": True, "escalation": target}
