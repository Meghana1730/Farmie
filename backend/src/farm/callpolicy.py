"""When Farmie may ring, and what to do when nobody useful picks up.

Inbound has exactly one outcome: the farmer is there. Outbound has six, and
five of them are failures that look identical from inside the agent — the call
"connected" either way. This module owns the difference: it classifies the
outcome, decides whether and when to try again, and refuses to dial outside
hours a farmer would want the phone to ring.

Deliberately free of LiveKit imports. The SIP status codes below are plain
integers from RFC 3261, so the retry rules stay unit-testable with no network
and no SDK.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from .logbook import log_dir, now_ist

# --- Outcomes ---------------------------------------------------------------

ANSWERED = "answered"
NO_ANSWER = "no_answer"
BUSY = "busy"
DECLINED = "declined"
VOICEMAIL = "voicemail"
HANGUP_IMMEDIATE = "hangup_immediate"
FAILED = "failed"

OUTCOMES = (
    ANSWERED,
    NO_ANSWER,
    BUSY,
    DECLINED,
    VOICEMAIL,
    HANGUP_IMMEDIATE,
    FAILED,
)

# A call that connected but ended before this many seconds never got as far as
# the opening sentence — the farmer hung up on a stranger, which is a softer
# "no" than a decline but still a no.
IMMEDIATE_HANGUP_SECONDS = 8.0

# If the farmer never speaks and the far end talks straight past our greeting,
# we are talking to an answering machine, not a person.
VOICEMAIL_SILENCE_SECONDS = 20.0


# --- SIP status → outcome ---------------------------------------------------

# RFC 3261 response codes, as returned by the SIP trunk when a call fails to
# connect. Anything not listed is treated as a transient failure and retried.
_SIP_OUTCOMES = {
    486: BUSY,  # Busy Here
    600: BUSY,  # Busy Everywhere
    408: NO_ANSWER,  # Request Timeout — rang out
    480: NO_ANSWER,  # Temporarily Unavailable — phone off / out of coverage
    487: NO_ANSWER,  # Request Terminated — we gave up ringing
    603: DECLINED,  # Decline — the farmer actively rejected the call
    607: DECLINED,  # Unwanted — reported as spam. Never call again.
    403: DECLINED,  # Forbidden — carrier blocked us
    404: DECLINED,  # Not Found — the number does not exist
}


def classify_sip_status(code: int | None) -> str:
    """Map a SIP response code to one of our outcomes."""
    if code is None:
        return FAILED
    return _SIP_OUTCOMES.get(int(code), FAILED)


def classify_connected_call(
    duration_seconds: float,
    farmer_spoke: bool,
    heard_speech: bool = True,
) -> str:
    """Classify a call that actually connected.

    A connected call is not a successful call. Three things go wrong after the
    far end picks up: the farmer hangs up on hearing a stranger, an answering
    machine picks up, or the line is dead air.
    """
    if duration_seconds < IMMEDIATE_HANGUP_SECONDS and not farmer_spoke:
        return HANGUP_IMMEDIATE
    if not farmer_spoke and duration_seconds >= VOICEMAIL_SILENCE_SECONDS:
        # Something answered and kept the line open, but no human ever took a
        # turn. That is a voicemail greeting.
        return VOICEMAIL if heard_speech else NO_ANSWER
    if farmer_spoke:
        return ANSWERED
    return NO_ANSWER


# --- Retry rules ------------------------------------------------------------


@dataclass(frozen=True)
class RetryRule:
    """How hard to chase one outcome."""

    max_attempts: int
    backoff_minutes: int


# Tuned for a farmer, not a call centre. Busy means they are on another call
# and will be free shortly; no answer means they are in the field and the phone
# is in the house. Declined means they said no, and no means no.
RETRY_RULES = {
    BUSY: RetryRule(max_attempts=3, backoff_minutes=15),
    NO_ANSWER: RetryRule(max_attempts=3, backoff_minutes=120),
    VOICEMAIL: RetryRule(max_attempts=2, backoff_minutes=240),
    HANGUP_IMMEDIATE: RetryRule(max_attempts=2, backoff_minutes=1440),
    FAILED: RetryRule(max_attempts=3, backoff_minutes=10),
    DECLINED: RetryRule(max_attempts=0, backoff_minutes=0),
    ANSWERED: RetryRule(max_attempts=0, backoff_minutes=0),
}

# No farmer should get more than this many rings in a day, however many
# separate alerts fire.
MAX_CALLS_PER_DAY = 3

# Having just told someone about their onion price, do not tell them again
# today.
ALERT_COOLDOWN_HOURS = 20


# --- Calling hours ----------------------------------------------------------

# TRAI restricts commercial calls to 09:00-21:00. Farmers are up well before
# nine and asleep well before nine at night, so the default is narrower on both
# ends: useful hours, not merely legal ones.
DEFAULT_WINDOW = "08:00-20:00"


def call_window() -> tuple[time, time]:
    """Allowed calling hours, IST. Override with FARMIE_CALL_WINDOW=HH:MM-HH:MM."""
    raw = os.environ.get("FARMIE_CALL_WINDOW", DEFAULT_WINDOW)
    try:
        start_text, end_text = raw.split("-", 1)
        return _parse_time(start_text), _parse_time(end_text)
    except (ValueError, IndexError):
        start_text, end_text = DEFAULT_WINDOW.split("-")
        return _parse_time(start_text), _parse_time(end_text)


def _parse_time(text: str) -> time:
    hour, _, minute = text.strip().partition(":")
    return time(hour=int(hour), minute=int(minute or 0))


def may_call_now(now: datetime | None = None) -> tuple[bool, str]:
    """Is it a decent hour to ring a farmer? Returns (allowed, reason)."""
    now = now or now_ist()
    start, end = call_window()
    if start <= now.time() <= end:
        return True, "within_window"
    return False, f"outside_window_{start:%H:%M}_{end:%H:%M}"


def next_window_start(now: datetime | None = None) -> datetime:
    """The next moment it becomes acceptable to dial."""
    now = now or now_ist()
    start, _ = call_window()
    today = now.replace(hour=start.hour, minute=start.minute, second=0, microsecond=0)
    if now < today:
        return today
    return today + timedelta(days=1)


def clamp_to_window(when: datetime) -> datetime:
    """Push a retry time forward into the next acceptable calling window."""
    start, end = call_window()
    if when.time() < start:
        return when.replace(
            hour=start.hour, minute=start.minute, second=0, microsecond=0
        )
    if when.time() > end:
        nxt = when + timedelta(days=1)
        return nxt.replace(
            hour=start.hour, minute=start.minute, second=0, microsecond=0
        )
    return when


@dataclass
class RetryDecision:
    should_retry: bool
    next_attempt_at: datetime | None = None
    reason: str = ""


def decide_retry(
    outcome: str,
    attempts_made: int,
    now: datetime | None = None,
) -> RetryDecision:
    """Whether to ring again after `outcome`, and when.

    `attempts_made` counts the call that just produced this outcome.
    """
    now = now or now_ist()
    rule = RETRY_RULES.get(outcome, RETRY_RULES[FAILED])

    if outcome == ANSWERED:
        return RetryDecision(False, reason="delivered")
    if outcome == DECLINED:
        return RetryDecision(False, reason="farmer_declined")
    if attempts_made >= rule.max_attempts:
        return RetryDecision(False, reason=f"max_attempts_{rule.max_attempts}")

    when = clamp_to_window(now + timedelta(minutes=rule.backoff_minutes))
    return RetryDecision(True, next_attempt_at=when, reason=f"retry_after_{outcome}")


# --- Attempt history --------------------------------------------------------

# One line per dial attempt, so retry counts survive a restart of the watcher.


def history_file() -> Path:
    return log_dir() / "call_history.jsonl"


@dataclass
class CallAttempt:
    farmer_id: str
    alert_kind: str
    outcome: str
    attempted_at: str
    crop: str | None = None
    room: str | None = None
    sip_status: int | None = None
    duration_seconds: float | None = None
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "farmer_id": self.farmer_id,
            "alert_kind": self.alert_kind,
            "crop": self.crop,
            "outcome": self.outcome,
            "attempted_at": self.attempted_at,
            "room": self.room,
            "sip_status": self.sip_status,
            "duration_seconds": self.duration_seconds,
            "detail": self.detail,
        }


def record_attempt(attempt: CallAttempt) -> None:
    with history_file().open("a", encoding="utf-8") as f:
        f.write(json.dumps(attempt.to_dict(), ensure_ascii=False) + "\n")


def read_history(farmer_id: str | None = None, days: int = 7) -> list[dict[str, Any]]:
    """Recent dial attempts, oldest first."""
    path = history_file()
    if not path.exists():
        return []
    cutoff = now_ist() - timedelta(days=max(1, days))
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
                stamped = datetime.fromisoformat(row["attempted_at"])
            except (ValueError, KeyError):
                continue
            if stamped < cutoff:
                continue
            if farmer_id and row.get("farmer_id") != farmer_id:
                continue
            rows.append(row)
    return rows


def attempts_for_alert(
    farmer_id: str, alert_kind: str, crop: str | None = None, days: int = 2
) -> int:
    """How many times we have already chased this specific alert."""
    return sum(
        1
        for row in read_history(farmer_id, days=days)
        if row.get("alert_kind") == alert_kind
        and (crop is None or row.get("crop") == crop)
    )


def calls_today(farmer_id: str, now: datetime | None = None) -> int:
    now = now or now_ist()
    today = now.date()
    count = 0
    for row in read_history(farmer_id, days=2):
        try:
            stamped = datetime.fromisoformat(row["attempted_at"])
        except (ValueError, KeyError):
            continue
        if stamped.date() == today:
            count += 1
    return count


def in_cooldown(
    farmer_id: str,
    alert_kind: str,
    crop: str | None = None,
    now: datetime | None = None,
) -> bool:
    """True when this farmer already heard about this exact thing recently."""
    now = now or now_ist()
    horizon = now - timedelta(hours=ALERT_COOLDOWN_HOURS)
    for row in read_history(farmer_id, days=2):
        if row.get("alert_kind") != alert_kind:
            continue
        if crop is not None and row.get("crop") != crop:
            continue
        if row.get("outcome") != ANSWERED:
            continue
        try:
            stamped = datetime.fromisoformat(row["attempted_at"])
        except (ValueError, KeyError):
            continue
        if stamped >= horizon:
            return True
    return False


def may_place_call(
    farmer_id: str,
    alert_kind: str,
    crop: str | None = None,
    now: datetime | None = None,
) -> tuple[bool, str]:
    """The full gate, applied immediately before dialling."""
    now = now or now_ist()

    allowed, reason = may_call_now(now)
    if not allowed:
        return False, reason
    if calls_today(farmer_id, now) >= MAX_CALLS_PER_DAY:
        return False, "daily_cap_reached"
    if in_cooldown(farmer_id, alert_kind, crop, now):
        return False, "already_told_recently"

    attempts = attempts_for_alert(farmer_id, alert_kind, crop)
    rule_max = max(r.max_attempts for r in RETRY_RULES.values())
    if attempts >= rule_max:
        return False, "attempts_exhausted"
    return True, "ok"
