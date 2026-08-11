"""Is outbound calling actually ready, and did Day 6 actually happen?

Answers two different questions that are easy to confuse:

  *Readiness* — is every piece configured so a call could be placed right now.
  *Evidence*  — has a call in fact been placed and answered.

The second is the one that matters, and it is checked against the call history
rather than the config, because a trunk that exists proves nothing about a
phone that rang.

    uv run python -m outbound.doctor
"""

from __future__ import annotations

import argparse
import asyncio
import os

from dotenv import load_dotenv
from livekit import api
from livekit.protocol import sip as sip_proto

from farm import alerts as alerts_lib
from farm import callpolicy, subscribers

from .config import load_config

load_dotenv(".env.local")

OK = "OK  "
MISS = "MISS"
WARN = "WARN"


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def add(self, status: str, label: str, detail: str) -> None:
        self.rows.append((status, label, detail))

    def show(self, title: str) -> None:
        print(f"\n{title}")
        print("-" * len(title))
        for status, label, detail in self.rows:
            print(f"  [{status}] {label:24s} {detail}")

    @property
    def blocking(self) -> list[str]:
        return [label for status, label, _ in self.rows if status == MISS]


async def check_readiness() -> Report:
    report = Report()
    config = load_config()

    # --- Credentials --------------------------------------------------------
    missing_keys = [
        name
        for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
        if not os.environ.get(name)
    ]
    if missing_keys:
        report.add(MISS, "LiveKit credentials", f"missing {', '.join(missing_keys)}")
    else:
        report.add(OK, "LiveKit credentials", os.environ["LIVEKIT_URL"])

    for label, name in (
        ("Murf (voice)", "MURF_API_KEY"),
        ("Deepgram (ears)", "DEEPGRAM_API_KEY"),
        ("Groq (brain)", "GROQ_API_KEY"),
    ):
        if os.environ.get(name):
            report.add(OK, label, f"{name} set")
        else:
            report.add(MISS, label, f"{name} is empty — the call would be silent")

    # --- Trunk --------------------------------------------------------------
    if not config.trunk_id:
        report.add(
            MISS,
            "SIP trunk",
            "SIP_OUTBOUND_TRUNK_ID empty — run: python -m outbound.trunk create",
        )
    elif missing_keys:
        report.add(WARN, "SIP trunk", f"{config.trunk_id} (cannot verify, no creds)")
    else:
        try:
            async with api.LiveKitAPI() as client:
                found = await client.sip.list_outbound_trunk(
                    sip_proto.ListSIPOutboundTrunkRequest()
                )
            match = next(
                (t for t in found.items if t.sip_trunk_id == config.trunk_id), None
            )
            if match is None:
                report.add(
                    MISS,
                    "SIP trunk",
                    f"{config.trunk_id} is not on this LiveKit project",
                )
            else:
                report.add(OK, "SIP trunk", f"{match.sip_trunk_id} -> {match.address}")
        except Exception as err:  # network or auth trouble
            report.add(WARN, "SIP trunk", f"could not reach LiveKit: {err}")

    # --- Who to call --------------------------------------------------------
    roster = subscribers.callable_subscribers()
    if roster:
        names = ", ".join(r["farmer_id"] for r in roster[:3])
        report.add(OK, "Call list", f"{len(roster)} registered ({names})")
    elif config.call_to:
        report.add(
            WARN,
            "Call list",
            "nobody registered, but FARMIE_CALL_TO is set for --to demos",
        )
    else:
        report.add(
            MISS,
            "Call list",
            "nobody registered and FARMIE_CALL_TO empty — nothing to dial",
        )

    if config.call_to:
        kind = "SIP address" if config.is_sip_uri else "phone number"
        report.add(OK, "Destination", f"{config.call_to} ({kind})")
    else:
        report.add(
            MISS,
            "Destination",
            "FARMIE_CALL_TO empty — set your sip: address or a phone number",
        )

    # --- The opening --------------------------------------------------------
    sample = alerts_lib.price_alert(
        subscriber={
            "farmer_id": "check",
            "crops": ["onion"],
            "price_thresholds": {"onion": 2000},
        },
        crop_key="onion",
        price_per_quintal=2400.0,
        market_hi="नासिक",
    )
    opening = sample.opening_hi if sample else ""
    says_who = "फार्मी" in opening
    says_why = "2400" in opening
    says_stop = alerts_lib.OPT_OUT_PHRASE_HI in opening
    if says_who and says_why and says_stop:
        report.add(OK, "Call opening", "says who, why, and how to stop")
    else:
        parts = []
        if not says_who:
            parts.append("who")
        if not says_why:
            parts.append("why")
        if not says_stop:
            parts.append("how to stop")
        report.add(MISS, "Call opening", f"missing: {', '.join(parts)}")

    return report


def check_evidence() -> Report:
    """Did a call actually happen? Read the history, not the config."""
    report = Report()
    history = callpolicy.read_history(days=30)

    if not history:
        report.add(
            MISS,
            "A call was placed",
            "call_history.jsonl is empty — no call has been attempted",
        )
        report.add(MISS, "A call was answered", "nothing to show yet")
        return report

    report.add(
        OK, "A call was placed", f"{len(history)} attempt(s) in the last 30 days"
    )

    answered = [r for r in history if r.get("outcome") == callpolicy.ANSWERED]
    if answered:
        last = answered[-1]
        secs = last.get("duration_seconds")
        length = f", {secs:.0f}s long" if isinstance(secs, (int, float)) else ""
        report.add(
            OK,
            "A call was answered",
            f"{last.get('farmer_id')} on {last.get('attempted_at', '')[:16]}{length}",
        )
    else:
        outcomes = ", ".join(sorted({str(r.get("outcome")) for r in history}))
        report.add(
            MISS,
            "A call was answered",
            f"attempts so far ended: {outcomes}",
        )

    opted_out = [r for r in subscribers.load_all() if r.get("opted_out")]
    if opted_out:
        report.add(
            OK,
            "Opt-out works",
            f"{len(opted_out)} farmer(s) opted out — the promise was kept",
        )

    return report


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Check outbound calling readiness")
    parser.add_argument(
        "--evidence-only",
        action="store_true",
        help="skip config checks, just say whether a call really happened",
    )
    args = parser.parse_args()

    evidence = check_evidence()
    readiness = Report()
    if not args.evidence_only:
        readiness = await check_readiness()
        readiness.show("Readiness — could a call be placed right now?")

    evidence.show("Day 6 — did it actually happen?")

    print()
    if readiness.blocking:
        print(f"Not ready to dial. Blocking: {', '.join(readiness.blocking)}")
        print("Setup guide: backend/OUTBOUND.md")
    elif evidence.blocking:
        print("Configured and ready, but no answered call on record yet. Run:")
        print("  1. uv run python src/agent.py dev")
        print("  2. uv run python -m outbound.caller --farmer <id> --demo --force")
    else:
        print("Day 6 complete: a call was placed, answered, and logged.")
    return 1 if (readiness.blocking or evidence.blocking) else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
