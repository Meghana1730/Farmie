"""Call analytics — did the farmer get what they rang for?

One row per call, browser or phone, written once when the session ends.

WHAT COUNTS AS A SUCCESSFUL CALL
--------------------------------
A Farmie call is successful when **the farmer leaves the call holding the
answer they came for**: at least one advisory tool returned real data — weather
and spray window, irrigation, pest diagnosis, fertiliser bags, sowing calendar,
mandi price, government scheme, farm diary — or a human-help ticket was raised
with their consent.

Everything else is a failure, and a failure is usually not a bug. A farmer who
rings off before asking, or who says "stop calling me", produced a call that
never reached that condition. That is worth counting honestly rather than
explaining away, because the failure mix is the only thing that says *why* the
number is what it is.

PRIVACY
-------
The dashboard reads this table, so nothing private may enter it. No transcript,
no phone number, no name, no free text the farmer spoke. The caller is a short
salted hash (``F-9C3A``) so repeat callers can be counted without being
identified, and the only record of what was discussed is the tool name — a
closed set defined in this file, never anything the farmer said.

Deliberately free of LiveKit imports, so the rules below are unit-testable with
no network and no SDK. `agent.py` counts events and hands them here.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from statistics import median
from typing import Any

from .logbook import log_dir, now_ist

# --- Outcomes ---------------------------------------------------------------

SUCCESS = "success"
FAILED = "failed"

# Why a call did not reach the success condition. Named for the farmer's
# experience, not ours — "no_answer" is a phone that rang out, not an exception.
FAIL_NO_ANSWER = "no_answer"
FAIL_NO_SPEECH = "no_speech"
FAIL_HANGUP_EARLY = "hangup_early"
FAIL_NO_REQUEST = "no_request"
FAIL_TOOL_FAILURE = "tool_failure"
FAIL_API_ERROR = "api_error"
FAIL_USER_DECLINED = "user_declined"

FAILURE_TYPES = (
    FAIL_NO_ANSWER,
    FAIL_NO_SPEECH,
    FAIL_HANGUP_EARLY,
    FAIL_NO_REQUEST,
    FAIL_TOOL_FAILURE,
    FAIL_API_ERROR,
    FAIL_USER_DECLINED,
)

# Shown on the dashboard. Kept here so the backend owns the vocabulary and the
# UI never invents a category the classifier cannot produce.
FAILURE_LABELS = {
    FAIL_NO_ANSWER: "Phone never answered",
    FAIL_NO_SPEECH: "Nobody spoke",
    FAIL_HANGUP_EARLY: "Hung up before asking",
    FAIL_NO_REQUEST: "No answerable question",
    FAIL_TOOL_FAILURE: "Data not available",
    FAIL_API_ERROR: "Provider or pipeline error",
    FAIL_USER_DECLINED: "Farmer declined",
}

CHANNEL_BROWSER = "browser"
CHANNEL_SIP = "sip"

# A call shorter than this that never got to a question is a hangup, not a
# conversation. Same threshold the retry rules use, for the same reason.
SHORT_CALL_SECONDS = 8.0


# --- What each tool means ---------------------------------------------------

# Tool name -> the topic shown on the dashboard. A closed set: if a new tool is
# added and not listed here it shows as "other", never as raw farmer speech.
TOPICS = {
    "get_weather_and_spray_advice": "weather",
    "get_irrigation_advice": "irrigation",
    "diagnose_crop_problem": "diagnosis",
    "identify_crop_problem": "diagnosis",
    "check_spray_window": "weather",
    "connect_to_crop_doctor": "handoff",
    "return_to_farmie": "handoff",
    "get_fertilizer_plan": "fertiliser",
    "get_crop_calendar": "crop calendar",
    "get_mandi_price": "mandi price",
    "find_government_scheme": "scheme",
    "save_to_farm_diary": "farm diary",
    "read_farm_diary": "farm diary",
    "request_human_help": "human help",
    "stop_alert_calls": "opt-out",
}

# How a single tool call turned out.
DELIVERED = "delivered"  # real data reached the farmer
EMPTY = "empty"  # the tool ran and had nothing to give
DECLINED = "declined"  # the farmer said no to what the tool would have done
ERROR = "error"  # the tool raised
CONTROL = "control"  # housekeeping, not an answer (opt-out, handoff)

# Tools that move the call around rather than answer anything. Passing a farmer
# to the specialist is not advice, and a call that only ever managed to do that
# has not succeeded — so these are never allowed to satisfy the success test.
HOUSEKEEPING_TOOLS = frozenset(
    {"stop_alert_calls", "connect_to_crop_doctor", "return_to_farmie"}
)

# `str(dict)` is what LiveKit puts in a tool's output, so the flags below come
# back as Python reprs (`'found': False`) rather than JSON (`"found": false`).
# Match either, and nothing else — this never looks at farmer-supplied text.
_FLAG_TEMPLATE = r"""['"]?{key}['"]?\s*[:=]\s*(true|false)"""


def _flag(output: str, key: str) -> bool | None:
    """Read a boolean flag out of a tool result, in JSON or Python-repr form."""
    match = re.search(_FLAG_TEMPLATE.format(key=re.escape(key)), output, re.IGNORECASE)
    if match is None:
        return None
    return match.group(1).lower() == "true"


def tool_outcome(name: str, output: str, is_error: bool = False) -> str:
    """Classify one tool call: did the farmer actually get something?

    The domain modules signal "nothing to give" with `found: False` (unknown
    crop, no mandi row, empty diary) and consent refusal with `success: False`,
    so those are the only two things worth reading out of the result.
    """
    if is_error:
        return ERROR
    if name in HOUSEKEEPING_TOOLS:
        return CONTROL
    if name == "request_human_help":
        if _flag(output, "success") is False:
            # The farmer was asked and said no. Their call, not our fault.
            return DECLINED if "consent" in output.lower() else EMPTY
        return DELIVERED
    if _flag(output, "found") is False:
        return EMPTY
    if _flag(output, "success") is False:
        return EMPTY
    return DELIVERED


def topic_for(tool_name: str) -> str:
    return TOPICS.get(tool_name, "other")


# --- The success rule -------------------------------------------------------


def classify(
    *,
    answered: bool = True,
    farmer_spoke: bool = False,
    delivered: int = 0,
    empty_results: int = 0,
    tool_errors: int = 0,
    pipeline_errors: int = 0,
    declined: int = 0,
    opted_out: bool = False,
    duration_seconds: float = 0.0,
) -> tuple[str, str | None]:
    """Decide whether a finished call succeeded, and if not, why.

    Success is checked first on purpose: a farmer who got their onion price and
    *then* asked not to be called again got what they rang for. The opt-out is
    a separate, honoured thing — it does not retrospectively undo the answer.
    """
    if delivered > 0:
        return SUCCESS, None
    if not answered:
        return FAILED, FAIL_NO_ANSWER
    if not farmer_spoke:
        return FAILED, FAIL_NO_SPEECH
    if declined > 0 or opted_out:
        return FAILED, FAIL_USER_DECLINED
    if tool_errors > 0:
        return FAILED, FAIL_TOOL_FAILURE
    if empty_results > 0:
        # A tool ran and had nothing — an unlisted crop, a mandi with no row
        # today. The farmer asked a fair question and went away empty.
        return FAILED, FAIL_TOOL_FAILURE
    if pipeline_errors > 0:
        return FAILED, FAIL_API_ERROR
    if duration_seconds < SHORT_CALL_SECONDS:
        return FAILED, FAIL_HANGUP_EARLY
    return FAILED, FAIL_NO_REQUEST


# --- Identity, without identifying anybody ----------------------------------

# Changing the salt renumbers every caller reference. That is deliberate: it is
# the kill switch if a dashboard screenshot ever goes further than intended.
_SALT = os.environ.get("FARMIE_ANALYTICS_SALT", "farmie-day8")


def caller_ref(farmer_id: str | None) -> str:
    """A stable, meaningless handle for one caller, e.g. `F-9C3A`.

    Enough to notice the same farmer ringing twice; not enough to tell anyone
    who they are. The raw id — which for a registered farmer is their name —
    never reaches the database.
    """
    if not farmer_id:
        return "F-0000"
    digest = hashlib.sha256(f"{_SALT}:{farmer_id}".encode()).hexdigest()
    return f"F-{digest[:4].upper()}"


# --- Storage ----------------------------------------------------------------


def db_path() -> Path:
    """The SQLite file. Same database the caller memory lives in."""
    raw = os.environ.get("FARMIE_DB")
    if raw:
        path = Path(raw)
    else:
        path = Path(os.environ.get("FARMIE_DATA_DIR", "farm_data")) / "farmie.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def snapshot_file() -> Path:
    """Where the dashboard reads from.

    The Next.js route has no SQLite driver and should not grow one for three
    numbers, so every write projects the aggregates into one small JSON file —
    the same shape the escalation board already reads.
    """
    return log_dir() / "call_analytics.json"


_SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
    call_id           TEXT PRIMARY KEY,
    caller_ref        TEXT    NOT NULL,
    channel           TEXT    NOT NULL,
    direction         TEXT    NOT NULL,
    started_at        TEXT    NOT NULL,
    ended_at          TEXT    NOT NULL,
    duration_seconds  REAL    NOT NULL DEFAULT 0,
    outcome           TEXT    NOT NULL,
    failure_type      TEXT,
    topics            TEXT    NOT NULL DEFAULT '[]',
    tool_calls        INTEGER NOT NULL DEFAULT 0,
    delivered         INTEGER NOT NULL DEFAULT 0,
    turns             INTEGER NOT NULL DEFAULT 0,
    escalated         INTEGER NOT NULL DEFAULT 0,
    opted_out         INTEGER NOT NULL DEFAULT 0,
    language          TEXT,
    response_ms       REAL,
    alert_kind        TEXT
);
CREATE INDEX IF NOT EXISTS calls_started_at ON calls (started_at);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    # The agent writes from a worker process while the dashboard refreshes every
    # few seconds; WAL is what stops one blocking the other.
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA)
    return conn


@contextmanager
def _db():
    """Open, commit, close. `sqlite3.Connection.__exit__` commits but does not
    close, and a voice worker that leaks a handle per call eventually runs out."""
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


@dataclass
class CallRecord:
    """One finished call, as the dashboard will see it.

    Every field here is either a number, a timestamp, or a value from a closed
    set defined in this module. Nothing the farmer said can reach it.
    """

    call_id: str
    channel: str = CHANNEL_BROWSER
    direction: str = "inbound"
    started_at: str = ""
    ended_at: str = ""
    duration_seconds: float = 0.0
    outcome: str = FAILED
    failure_type: str | None = None
    topics: list[str] = field(default_factory=list)
    tool_calls: int = 0
    delivered: int = 0
    turns: int = 0
    escalated: bool = False
    opted_out: bool = False
    language: str | None = None
    response_ms: float | None = None
    alert_kind: str | None = None
    farmer_id: str | None = None

    def to_row(self) -> dict[str, Any]:
        stamp = self.ended_at or now_ist().isoformat(timespec="seconds")
        # Dedupe and cap: a farmer who asks about the weather four times has one
        # weather topic, and the list is a fixed vocabulary anyway.
        topics = sorted({topic_for(t) if t in TOPICS else t for t in self.topics})
        return {
            "call_id": self.call_id,
            "caller_ref": caller_ref(self.farmer_id),
            "channel": self.channel,
            "direction": self.direction,
            "started_at": self.started_at or stamp,
            "ended_at": stamp,
            "duration_seconds": round(float(self.duration_seconds or 0.0), 1),
            "outcome": self.outcome,
            "failure_type": self.failure_type,
            "topics": json.dumps(topics, ensure_ascii=False),
            "tool_calls": int(self.tool_calls),
            "delivered": int(self.delivered),
            "turns": int(self.turns),
            "escalated": int(bool(self.escalated)),
            "opted_out": int(bool(self.opted_out)),
            "language": self.language,
            "response_ms": self.response_ms,
            "alert_kind": self.alert_kind,
        }


@dataclass
class CallTally:
    """A call in progress, counted as it happens.

    `agent.py` feeds this raw events and nothing else — it holds no opinion
    about whether the call went well until `finish()` is called at shutdown.
    Keeping the arithmetic here rather than in the agent is what lets every
    rule below be tested without starting a session.
    """

    call_id: str
    channel: str = CHANNEL_BROWSER
    direction: str = "inbound"
    farmer_id: str | None = None
    alert_kind: str | None = None
    started_at: str = field(
        default_factory=lambda: now_ist().isoformat(timespec="seconds")
    )
    answered: bool = True
    farmer_spoke: bool = False
    turns: int = 0
    delivered: int = 0
    empty_results: int = 0
    tool_errors: int = 0
    declined: int = 0
    pipeline_errors: int = 0
    opted_out: bool = False
    escalated: bool = False
    topics: list[str] = field(default_factory=list)
    language: str | None = None
    response_samples: list[float] = field(default_factory=list)

    @property
    def tool_calls(self) -> int:
        return self.delivered + self.empty_results + self.tool_errors + self.declined

    def note_turn(self, language: str | None = None) -> None:
        """The farmer said something the STT was confident about."""
        self.farmer_spoke = True
        self.turns += 1
        # First language wins. A farmer switching mid-call is normal Hinglish,
        # not a change of preference worth chasing.
        if language and not self.language:
            self.language = language

    def note_tool(self, name: str, output: str, is_error: bool = False) -> None:
        """One tool call finished. Only its name and verdict are kept."""
        self.topics.append(topic_for(name))
        verdict = tool_outcome(name, output, is_error=is_error)
        if verdict == DELIVERED:
            self.delivered += 1
            if name == "request_human_help":
                self.escalated = True
        elif verdict == EMPTY:
            self.empty_results += 1
        elif verdict == DECLINED:
            self.declined += 1
        elif verdict == ERROR:
            self.tool_errors += 1
        if name == "stop_alert_calls":
            self.opted_out = True

    def note_pipeline_error(self) -> None:
        """STT, LLM or TTS failed mid-turn."""
        self.pipeline_errors += 1

    def note_response_ms(self, milliseconds: float) -> None:
        """How long the farmer waited for Farmie to start speaking."""
        if milliseconds > 0:
            self.response_samples.append(float(milliseconds))

    def finish(self, duration_seconds: float) -> CallRecord:
        """Close the call and decide how it went."""
        outcome, failure_type = classify(
            answered=self.answered,
            farmer_spoke=self.farmer_spoke,
            delivered=self.delivered,
            empty_results=self.empty_results,
            tool_errors=self.tool_errors,
            pipeline_errors=self.pipeline_errors,
            declined=self.declined,
            opted_out=self.opted_out,
            duration_seconds=duration_seconds,
        )
        return CallRecord(
            call_id=self.call_id,
            channel=self.channel,
            direction=self.direction,
            started_at=self.started_at,
            ended_at=now_ist().isoformat(timespec="seconds"),
            duration_seconds=duration_seconds,
            outcome=outcome,
            failure_type=failure_type,
            topics=list(self.topics),
            tool_calls=self.tool_calls,
            delivered=self.delivered,
            turns=self.turns,
            escalated=self.escalated,
            opted_out=self.opted_out,
            language=self.language,
            # The median, not the mean: one cold start or one rate-limited turn
            # should not become the number the dashboard reports.
            response_ms=(
                round(median(self.response_samples), 0)
                if self.response_samples
                else None
            ),
            alert_kind=self.alert_kind,
            farmer_id=self.farmer_id,
        )


def record_call(record: CallRecord, refresh_snapshot: bool = True) -> dict[str, Any]:
    """Write one finished call, then refresh what the dashboard reads.

    `INSERT OR REPLACE` because a job can be shut down more than once in
    development; a call must count exactly once however many times we are told
    it ended.
    """
    row = record.to_row()
    columns = ", ".join(row)
    placeholders = ", ".join(f":{name}" for name in row)
    with _db() as conn:
        conn.execute(
            f"INSERT OR REPLACE INTO calls ({columns}) VALUES ({placeholders})", row
        )
    if refresh_snapshot:
        write_snapshot()
    return row


def record_dial_failure(
    *,
    call_id: str,
    farmer_id: str,
    failure_type: str,
    alert_kind: str | None = None,
    started_at: str | None = None,
) -> dict[str, Any]:
    """A call that never became a conversation, logged by the dialler.

    The agent cannot record these: for a phone that rings out there is no
    session to end. Without them the dashboard would only ever count the calls
    that went well enough to be counted.
    """
    stamp = started_at or now_ist().isoformat(timespec="seconds")
    return record_call(
        CallRecord(
            call_id=call_id,
            channel=CHANNEL_SIP,
            direction="outbound",
            started_at=stamp,
            ended_at=stamp,
            outcome=FAILED,
            failure_type=(
                failure_type if failure_type in FAILURE_TYPES else FAIL_NO_ANSWER
            ),
            alert_kind=alert_kind,
            farmer_id=farmer_id,
        )
    )


# --- Aggregates -------------------------------------------------------------

SUCCESS_DEFINITION = (
    "A call succeeds when the farmer gets the answer they rang for — a tool "
    "returned real advice (weather, spray window, irrigation, diagnosis, "
    "fertiliser, sowing calendar, mandi price, scheme or farm diary), or a "
    "human-help ticket was raised with their consent."
)

# How many calls the dashboard gets to filter and chart client-side. The
# headline totals are always computed over the whole table, so a busier
# deployment shows correct numbers with a shorter history.
RECENT_LIMIT = 500
TREND_DAYS = 14


def _row_to_call(row: sqlite3.Row) -> dict[str, Any]:
    call = dict(row)
    try:
        call["topics"] = json.loads(call.get("topics") or "[]")
    except (TypeError, ValueError):
        call["topics"] = []
    call["escalated"] = bool(call.get("escalated"))
    call["opted_out"] = bool(call.get("opted_out"))
    return call


def recent(limit: int = RECENT_LIMIT) -> list[dict[str, Any]]:
    """Most recent calls, newest first."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM calls ORDER BY started_at DESC, rowid DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    return [_row_to_call(row) for row in rows]


def totals() -> dict[str, Any]:
    """The three required numbers, plus what the dashboard puts around them."""
    with _db() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*)                                          AS total,
                   SUM(outcome = 'success')                          AS successful,
                   SUM(outcome != 'success')                         AS failed,
                   SUM(channel = 'browser')                          AS browser,
                   SUM(channel = 'sip')                              AS sip,
                   SUM(escalated)                                    AS escalations,
                   AVG(NULLIF(duration_seconds, 0))                  AS avg_duration,
                   AVG(response_ms)                                  AS avg_response_ms,
                   COUNT(DISTINCT caller_ref)                        AS callers
            FROM calls
            """
        ).fetchone()

    total = int(row["total"] or 0)
    successful = int(row["successful"] or 0)
    failed = int(row["failed"] or 0)
    return {
        "total_calls": total,
        "successful_calls": successful,
        "failed_calls": failed,
        "success_rate": round(100.0 * successful / total, 1) if total else 0.0,
        "browser_calls": int(row["browser"] or 0),
        "sip_calls": int(row["sip"] or 0),
        "escalations": int(row["escalations"] or 0),
        "unique_callers": int(row["callers"] or 0),
        "avg_duration_seconds": round(float(row["avg_duration"] or 0.0), 1),
        "avg_response_ms": (
            round(float(row["avg_response_ms"]), 0)
            if row["avg_response_ms"] is not None
            else None
        ),
    }


def failure_breakdown() -> list[dict[str, Any]]:
    """Failures grouped by cause, biggest first."""
    with _db() as conn:
        rows = conn.execute(
            """
            SELECT COALESCE(failure_type, 'no_request') AS failure_type,
                   COUNT(*) AS count
            FROM calls WHERE outcome != 'success'
            GROUP BY failure_type ORDER BY count DESC
            """
        ).fetchall()
    return [
        {
            "failure_type": row["failure_type"],
            "label": FAILURE_LABELS.get(row["failure_type"], row["failure_type"]),
            "count": int(row["count"]),
        }
        for row in rows
    ]


def topic_breakdown(limit: int = 8) -> list[dict[str, Any]]:
    """What farmers actually rang about — tool names only, never their words."""
    counts: Counter[str] = Counter()
    for call in recent(RECENT_LIMIT):
        counts.update(call["topics"])
    return [
        {"topic": topic, "count": count} for topic, count in counts.most_common(limit)
    ]


def daily_series(days: int = TREND_DAYS) -> list[dict[str, Any]]:
    """One point per day, oldest first, with empty days filled in.

    Gaps matter here — a day with no calls is a fact about the agent, and a
    chart that silently closes the gap tells a nicer story than the truth.
    """
    with _db() as conn:
        rows = conn.execute(
            """
            SELECT substr(started_at, 1, 10) AS day,
                   COUNT(*)                  AS total,
                   SUM(outcome = 'success')  AS successful
            FROM calls GROUP BY day
            """
        ).fetchall()

    by_day = {
        row["day"]: (int(row["total"]), int(row["successful"] or 0)) for row in rows
    }
    today = now_ist().date()
    series: list[dict[str, Any]] = []
    for offset in range(days - 1, -1, -1):
        day = (today - timedelta(days=offset)).isoformat()
        total, successful = by_day.get(day, (0, 0))
        series.append(
            {
                "day": day,
                "total": total,
                "successful": successful,
                "failed": total - successful,
            }
        )
    return series


def snapshot() -> dict[str, Any]:
    """Everything the dashboard needs, in one read."""
    return {
        "generated_at": now_ist().isoformat(timespec="seconds"),
        "success_definition": SUCCESS_DEFINITION,
        "failure_labels": FAILURE_LABELS,
        "totals": totals(),
        "failures": failure_breakdown(),
        "topics": topic_breakdown(),
        "daily": daily_series(),
        "calls": recent(RECENT_LIMIT),
    }


def write_snapshot() -> Path:
    """Project the aggregates to JSON, atomically."""
    path = snapshot_file()
    tmp_path = path.with_suffix(".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(snapshot(), f, ensure_ascii=False, indent=2)
    tmp_path.replace(path)
    return path


# --- CLI --------------------------------------------------------------------


def _main() -> int:
    """`uv run python -m farm.analytics` — the dashboard, in a terminal."""
    figures = totals()
    print(f"Success means: {SUCCESS_DEFINITION}\n")
    print(f"  Total calls       {figures['total_calls']}")
    print(f"  Successful calls  {figures['successful_calls']}")
    print(f"  Failed calls      {figures['failed_calls']}")
    print(f"  Success rate      {figures['success_rate']}%")
    print(f"  Browser / SIP     {figures['browser_calls']} / {figures['sip_calls']}")
    if figures["avg_response_ms"] is not None:
        print(f"  Avg reply latency {figures['avg_response_ms']:.0f} ms")

    breakdown = failure_breakdown()
    if breakdown:
        print("\n  Failures")
        for item in breakdown:
            print(f"    {item['count']:>4}  {item['label']}")

    print(f"\nSnapshot written to {write_snapshot()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
