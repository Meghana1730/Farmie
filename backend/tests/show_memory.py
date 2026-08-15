"""Show what Farmie actually remembers. An operator tool, not a test.

Answers the question you have right after a call: did that get saved, and what
exactly is sitting on disk? Reads the same files the agent writes, so what it
prints is the truth rather than a summary of it.

    uv run python tests/show_memory.py            # everyone
    uv run python tests/show_memory.py farmer_9f  # one caller, and their diary
    uv run python tests/show_memory.py --watch    # reprint whenever it changes
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from farm import logbook, memory

RULE = "─" * 68


def _rows(needle: str | None) -> list[sqlite3.Row]:
    path = memory.db_path()
    if not path.exists():
        return []
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    with conn:
        rows = conn.execute(
            "SELECT * FROM callers ORDER BY last_interaction DESC"
        ).fetchall()
    conn.close()
    if needle:
        rows = [r for r in rows if needle.lower() in r["user_id"].lower()]
    return rows


def _print_caller(row: sqlite3.Row, show_diary: bool) -> None:
    facts = json.loads(row["facts"] or "{}")
    consent = memory._CONSENT_NAMES.get(row["consent"], "?")

    print(RULE)
    print(f"  caller     {row['user_id']}")
    print(f"  name       {row['name'] or '—'}")
    print(f"  consent    {consent}")
    print(f"  language   {row['language_preference']}")
    print(f"  first seen {row['created_at']}")
    print(f"  last seen  {row['last_interaction']}")

    if facts:
        print("  facts")
        for key in memory.FACT_KEYS:
            if key in facts:
                label = memory.FACT_LABELS_HI.get(key, key)
                print(f"    {key:<12} {facts[key]}   ({label})")
        print(f"  spoken as  {memory.facts_spoken(facts)}")
    else:
        print("  facts      — none —")

    print(f"  greeting   {memory.welcome_back_hi(memory.get_caller(row['user_id']))}")

    if show_diary:
        entries = logbook.read_entries(row["user_id"], days=3650, limit=10)["entries"]
        print(
            f"  diary      {len(entries)} recent entr{'y' if len(entries) == 1 else 'ies'}"
        )
        for entry in entries:
            bits = [entry.get("crop"), entry.get("activity"), entry.get("quantity")]
            print(f"    {entry['date_hi']}  " + " · ".join(b for b in bits if b))


def fingerprint(needle: str | None) -> str:
    """Cheap snapshot of the store, so --watch can tell when it moved."""
    return json.dumps([dict(row) for row in _rows(needle)], sort_keys=True)


def report(needle: str | None) -> None:
    rows = _rows(needle)

    print(f"\n  {memory.db_path()}")
    print(f"  {len(rows)} caller(s) stored\n")

    if not rows:
        print("  Nothing here. That is the correct state until someone says yes —")
        print("  a caller who was never asked leaves no row at all.\n")
        return

    for row in rows:
        _print_caller(row, show_diary=bool(needle))
    print(RULE)


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--watch"]
    watching = "--watch" in sys.argv
    needle = args[0] if args else None

    report(needle)
    if not watching:
        return

    print("\n  Watching. Make a call, then look back here. Ctrl-C to stop.")
    seen = fingerprint(needle)
    while True:
        time.sleep(2)
        current = fingerprint(needle)
        if current != seen:
            seen = current
            report(needle)


if __name__ == "__main__":
    main()
