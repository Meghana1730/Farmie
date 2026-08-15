"""Caller memory — who phoned before, and the few facts worth keeping.

The farm diary in `logbook` records *what the farmer did*. This records *who he
is*: his name, the language he prefers, and four facts that change every other
answer — his district, his crops, his land size and how he irrigates. Without
them, every call opens by asking the same four questions.

SQLite on purpose. One file, no server, and it outlives the process — which is
the whole point. A memory that dies with the worker is not a memory.

Two rules live here rather than in the system prompt, because a prompt is a
request and these need to be guarantees:

1. **Nothing is written until the farmer says yes.** A caller who has not
   consented leaves no row at all — not an empty one, not even a timestamp. If
   he says no, any row he had is deleted and later writes keep failing until he
   changes his mind.
2. **Only the four fact keys below can be stored.** An allowlist, not a filter,
   so the model cannot invent a field and put something sensitive in it.

Everything stored is also scrubbed, because these strings are read back into the
model's context on a later call — the same stored-injection channel the diary
has, and it gets the same treatment.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from farm import logbook
from farm.logbook import now_ist
from farm.text import quantity_in_words, scrub

# The only facts Farmie may keep about a person. Each one earns its place by
# changing an answer: district drives the weather, crops and land size drive the
# fertiliser maths, irrigation type drives the watering advice.
FACT_KEYS = ("district", "crops", "land_acres", "irrigation")

FACT_LABELS_HI = {
    "district": "ज़िला",
    "crops": "फसल",
    "land_acres": "ज़मीन",
    "irrigation": "सिंचाई",
}

# Tri-state, because "not asked yet" and "said no" must not behave the same way.
CONSENT_UNASKED = 0
CONSENT_GRANTED = 1
CONSENT_REFUSED = -1

_CONSENT_NAMES = {
    CONSENT_UNASKED: "unasked",
    CONSENT_GRANTED: "granted",
    CONSENT_REFUSED: "refused",
}

# Spoken lines. Consent has to be asked in words a farmer actually uses — "data
# retention" means nothing; "shall I keep this so you needn't repeat it" does.
ASK_CONSENT_HI = (
    "आपकी ज़मीन और फसल की बात मैं याद रख लूं? अगली बार दोबारा बताना नहीं पड़ेगा. रखूं या नहीं?"
)
SAVED_HI = "ठीक है, याद रख लिया."
DECLINED_HI = "ठीक है, कुछ याद नहीं रखूंगी."
FORGOTTEN_HI = "आपकी सारी बात मिटा दी. अब मुझे कुछ याद नहीं."

MAX_NAME_CHARS = 40
MAX_FACT_CHARS = 80

_SCHEMA = """
CREATE TABLE IF NOT EXISTS callers (
    user_id             TEXT PRIMARY KEY,
    name                TEXT,
    language_preference TEXT    NOT NULL DEFAULT 'hi',
    facts               TEXT    NOT NULL DEFAULT '{}',
    consent             INTEGER NOT NULL DEFAULT 0,
    created_at          TEXT    NOT NULL,
    last_interaction    TEXT    NOT NULL
);
"""


def db_path() -> Path:
    path = Path(os.environ.get("FARMIE_DB", "farm_data/farmie.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def _db():
    """One short-lived connection per operation.

    Every call here is a single-row read or write on a table with one index, so
    holding a pooled connection open across an await would buy microseconds and
    cost us thread-safety.
    """
    conn = sqlite3.connect(db_path())
    conn.row_factory = sqlite3.Row
    try:
        with closing(conn):
            conn.execute(_SCHEMA)
            yield conn
            conn.commit()
    finally:
        pass


def _clean_name(value: str | None) -> str | None:
    name = scrub(value)
    if not name:
        return None
    return name[:MAX_NAME_CHARS]


def _clean_facts(facts: dict[str, Any] | None) -> dict[str, str]:
    """Keep only the allowlisted keys, scrubbed and capped."""
    if not facts:
        return {}
    kept: dict[str, str] = {}
    for key in FACT_KEYS:
        raw = facts.get(key)
        if raw is None or raw == "":
            continue
        value = scrub(str(raw))
        if value:
            kept[key] = value[:MAX_FACT_CHARS]
    return kept


def _row_to_profile(row: sqlite3.Row | None, user_id: str) -> dict[str, Any]:
    if row is None:
        return {
            "known": False,
            "user_id": user_id,
            "name": None,
            "language_preference": "hi",
            "facts": {},
            "last_interaction": None,
            "days_since_last_call": None,
            "consent": _CONSENT_NAMES[CONSENT_UNASKED],
        }

    try:
        facts = json.loads(row["facts"])
    except (TypeError, ValueError):
        facts = {}

    days: int | None = None
    try:
        days = (now_ist() - datetime.fromisoformat(row["last_interaction"])).days
    except (TypeError, ValueError):
        days = None

    return {
        "known": True,
        "user_id": row["user_id"],
        "name": row["name"],
        "language_preference": row["language_preference"],
        "facts": facts,
        "last_interaction": row["last_interaction"],
        "days_since_last_call": days,
        "consent": _CONSENT_NAMES.get(row["consent"], "unasked"),
    }


def get_caller(user_id: str) -> dict[str, Any]:
    """Everything known about this caller. Never raises, never creates a row."""
    if not user_id:
        return _row_to_profile(None, user_id)
    with _db() as conn:
        row = conn.execute(
            "SELECT * FROM callers WHERE user_id = ?", (user_id,)
        ).fetchone()
    return _row_to_profile(row, user_id)


def remember(
    user_id: str,
    consent: bool | None = None,
    name: str | None = None,
    language_preference: str | None = None,
    facts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save what we just learned — but only with permission.

    `consent` is what the farmer said *this turn*: True for yes, False for no,
    None when he was not asked. Permission granted once is remembered, so he is
    not interrogated before every single fact; permission refused is remembered
    just as hard, and wipes whatever was there.
    """
    if not user_id:
        return {"saved": False, "reason": "no_caller_id"}

    stored = get_caller(user_id)

    if consent is False:
        forget(user_id, include_diary=False)
        _mark_refused(user_id)
        return {"saved": False, "reason": "declined", "say_hi": DECLINED_HI}

    allowed = consent is True or (consent is None and stored["consent"] == "granted")
    if not allowed:
        # Refused earlier, or never asked. Either way nothing is written and the
        # agent is told exactly which of the two it is.
        return {
            "saved": False,
            "need_consent": True,
            "previously_declined": stored["consent"] == "refused",
            "ask_hi": ASK_CONSENT_HI,
        }

    merged_facts = {**stored["facts"], **_clean_facts(facts)}
    new_name = _clean_name(name) or stored["name"]
    language = scrub(language_preference) or stored["language_preference"] or "hi"
    stamp = now_ist().isoformat(timespec="seconds")

    with _db() as conn:
        conn.execute(
            """
            INSERT INTO callers
                (user_id, name, language_preference, facts, consent,
                 created_at, last_interaction)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                name                = excluded.name,
                language_preference = excluded.language_preference,
                facts               = excluded.facts,
                consent             = excluded.consent,
                last_interaction    = excluded.last_interaction
            """,
            (
                user_id,
                new_name,
                language,
                json.dumps(merged_facts, ensure_ascii=False),
                CONSENT_GRANTED,
                stored["last_interaction"] or stamp,
                stamp,
            ),
        )

    return {
        "saved": True,
        "name": new_name,
        "facts": merged_facts,
        "say_hi": SAVED_HI,
    }


def _mark_refused(user_id: str) -> None:
    """Record the refusal itself, so we do not ask again on every call.

    This is the one row we keep for someone who said no, and it holds nothing
    but the fact that they said no.
    """
    stamp = now_ist().isoformat(timespec="seconds")
    with _db() as conn:
        conn.execute(
            """
            INSERT INTO callers
                (user_id, name, language_preference, facts, consent,
                 created_at, last_interaction)
            VALUES (?, NULL, 'hi', '{}', ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                name             = NULL,
                facts            = '{}',
                consent          = excluded.consent,
                last_interaction = excluded.last_interaction
            """,
            (user_id, CONSENT_REFUSED, stamp, stamp),
        )


def touch(user_id: str) -> None:
    """Bump the last-seen time — for callers we already store, and no one else."""
    if not user_id:
        return
    with _db() as conn:
        conn.execute(
            "UPDATE callers SET last_interaction = ? WHERE user_id = ? AND consent = ?",
            (now_ist().isoformat(timespec="seconds"), user_id, CONSENT_GRANTED),
        )


def forget(user_id: str, include_diary: bool = True) -> dict[str, Any]:
    """Delete everything held about this caller — profile and diary both.

    `include_diary=False` exists only for the internal wipe that follows a
    refusal to consent, where the farmer declined to be *profiled* but has not
    asked for the activities he dictated to be thrown away.
    """
    if not user_id:
        return {"forgotten": False}

    with _db() as conn:
        cursor = conn.execute("DELETE FROM callers WHERE user_id = ?", (user_id,))
        removed = cursor.rowcount

    diary = logbook.erase(user_id) if include_diary else {"entries_removed": 0}

    return {
        "forgotten": True,
        "rows_removed": max(0, removed),
        "diary_entries_removed": diary["entries_removed"],
        "say_hi": FORGOTTEN_HI,
    }


def facts_spoken(facts: dict[str, Any]) -> str:
    """The stored facts as one speakable Hindi clause, digits written as words."""
    parts: list[str] = []
    if facts.get("district"):
        parts.append(str(facts["district"]))
    if facts.get("crops"):
        parts.append(str(facts["crops"]))
    if facts.get("land_acres"):
        acres = facts["land_acres"]
        try:
            acres = quantity_in_words(float(acres))
        except (TypeError, ValueError):
            acres = str(acres)
        parts.append(f"{acres} एकड़")
    if facts.get("irrigation"):
        parts.append(str(facts["irrigation"]))
    return ", ".join(parts)


def welcome_back_hi(
    profile: dict[str, Any], last_activity: str | None = None
) -> str | None:
    """The opening line for someone we have met before.

    Returns None for a stranger, so the caller falls back to the generic
    greeting. Names a specific thing from last time when there is one — a
    "welcome back" that recalls nothing concrete sounds like a form letter.
    """
    if not profile.get("known") or profile.get("consent") != "granted":
        return None

    name = profile.get("name")
    opener = (
        f"नमस्ते {name} जी, फिर से बात करके अच्छा लगा."
        if name
        else "नमस्ते, फिर से आपका स्वागत है."
    )

    # The activity arrives as a finished past-tense clause — "छिड़काव किया",
    # "सिंचाई की", "खाद डाली" — so it is dropped in whole. Wrapping it in
    # "...की बात कही थी" would need the verb to agree and it never does.
    if last_activity:
        return f"{opener} पिछली बार आपने {last_activity}. उसका क्या हुआ?"

    facts = profile.get("facts") or {}
    if facts.get("crops"):
        return f"{opener} आपकी {facts['crops']} की फसल कैसी है?"

    return f"{opener} आज किस बारे में पूछना है?"
