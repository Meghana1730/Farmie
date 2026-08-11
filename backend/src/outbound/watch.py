"""Scan the call list, decide who is worth ringing, and ring them.

This is the thing that turns Farmie from a service that waits into one that
reaches out. Run it on a schedule — a cron entry every few hours through the
day is plenty, because `farm.callpolicy` refuses to dial outside decent hours
anyway.

    uv run python -m outbound.watch --dry-run     # see what would be called
    uv run python -m outbound.watch               # actually place the calls
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import Any

from dotenv import load_dotenv

from farm import alerts as alerts_lib
from farm import callpolicy, mandi, subscribers, weather
from farm.alerts import Alert
from farm.subscribers import PEST_ALERT, PRICE_ALERT, RAIN_ALERT

from .caller import place_call
from .config import ConfigError, load_config

load_dotenv(".env.local")

logger = logging.getLogger("watch")

# Most urgent first. A farmer gets one call, so when several alerts fire the
# ranking decides which one is worth the interruption.
_URGENCY_ORDER = {"तुरंत": 0, "जल्दी": 1, "सामान्य": 2}
_KIND_ORDER = {RAIN_ALERT: 0, PEST_ALERT: 1, PRICE_ALERT: 2}


def _rank(alert: Alert) -> tuple[int, int]:
    return (
        _URGENCY_ORDER.get(alert.urgency, 3),
        _KIND_ORDER.get(alert.kind, 3),
    )


def _price_from_report(report: dict[str, Any]) -> tuple[float | None, bool]:
    """Pull one comparable number out of a mandi report.

    Returns (price_per_quintal, is_estimate). The reference bands are a range,
    so the midpoint stands in — flagged as an estimate so the call says so.
    """
    if not report.get("found"):
        return None, True
    if report.get("source") == "live":
        return report.get("average_modal_price"), False
    band = report.get("price_band")
    if not band:
        return None, True
    return (band["low"] + band["high"]) / 2, True


async def alerts_for(subscriber: dict[str, Any]) -> list[Alert]:
    """Every alert that currently fires for one farmer."""
    found: list[Alert] = []
    farmer_id = subscriber.get("farmer_id", "?")

    place = subscriber.get("district") or subscriber.get("state")
    daily: list[dict[str, Any]] = []
    if place and (
        subscribers.wants(subscriber, PEST_ALERT)
        or subscribers.wants(subscriber, RAIN_ALERT)
    ):
        try:
            report = await weather.weather_report(place, days=5)
            daily = report.get("daily", []) if report.get("found") else []
        except Exception as err:
            # A weather outage must not stop the price alerts from going out.
            logger.warning(f"{farmer_id}: weather lookup failed: {err}")

    if daily and subscribers.wants(subscriber, RAIN_ALERT):
        rain = alerts_lib.rain_alert(subscriber, daily)
        if rain:
            found.append(rain)

    if daily and subscribers.wants(subscriber, PEST_ALERT):
        found.extend(alerts_lib.pest_alerts(subscriber, daily))

    if subscribers.wants(subscriber, PRICE_ALERT):
        for crop_key in subscriber.get("price_thresholds") or {}:
            try:
                report = await mandi.mandi_price(
                    crop_key,
                    district=subscriber.get("district"),
                    state=subscriber.get("state"),
                )
            except Exception as err:
                logger.warning(
                    f"{farmer_id}: mandi lookup failed for {crop_key}: {err}"
                )
                continue
            price, is_estimate = _price_from_report(report)
            alert = alerts_lib.price_alert(
                subscriber,
                crop_key=crop_key,
                price_per_quintal=price,
                # The opening is spoken verbatim, so prefer the Devanagari
                # spelling — an English place name mid-sentence is read by a
                # Hindi voice as a foreign word.
                market_hi=subscriber.get("district_hi") or subscriber.get("district"),
                msp=report.get("msp_per_quintal"),
                is_estimate=is_estimate,
            )
            if alert:
                found.append(alert)

    found.sort(key=_rank)
    return found


async def run_once(dry_run: bool = False, force: bool = False) -> dict[str, Any]:
    """One pass over the call list."""
    roster = subscribers.callable_subscribers()
    summary: dict[str, Any] = {
        "considered": len(roster),
        "called": 0,
        "skipped": [],
        "results": [],
    }

    if not roster:
        logger.info("nobody on the call list")
        return summary

    allowed, reason = callpolicy.may_call_now()
    if not allowed and not force:
        logger.info(f"not calling anyone: {reason}")
        summary["skipped"].append({"farmer_id": "*", "reason": reason})
        return summary

    for subscriber in roster:
        farmer_id = subscriber["farmer_id"]
        found = await alerts_for(subscriber)
        if not found:
            logger.info(f"{farmer_id}: nothing to report")
            continue

        alert = found[0]
        if not force:
            may, why = callpolicy.may_place_call(farmer_id, alert.kind, alert.crop)
            if not may:
                logger.info(f"{farmer_id}: holding off ({why})")
                summary["skipped"].append({"farmer_id": farmer_id, "reason": why})
                continue

        if dry_run:
            print(f"\nWould call {farmer_id} at {subscriber.get('phone')}")
            print(f"  alert    {alert.kind} / {alert.urgency} / {alert.crop_hi or '-'}")
            print(f"  opening  {alert.opening_hi}")
            summary["results"].append({"farmer_id": farmer_id, "outcome": "dry_run"})
            continue

        logger.info(f"{farmer_id}: calling about {alert.kind}")
        result = await place_call(alert, subscriber)
        summary["called"] += 1
        summary["results"].append(
            {
                "farmer_id": farmer_id,
                "outcome": result.outcome,
                "room": result.room,
                "sip_status": result.sip_status,
            }
        )

        decision = callpolicy.decide_retry(
            result.outcome,
            attempts_made=callpolicy.attempts_for_alert(
                farmer_id, alert.kind, alert.crop
            ),
        )
        if decision.should_retry:
            logger.info(
                f"{farmer_id}: {result.outcome}, will retry at "
                f"{decision.next_attempt_at:%d-%m %H:%M}"
            )
        else:
            logger.info(f"{farmer_id}: {result.outcome}, no retry ({decision.reason})")

    return summary


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Farmie outbound alert watcher")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="show who would be called and what would be said, without dialling",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="ignore calling hours and retry caps (demo recordings only)",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        if not args.dry_run:
            # Fail fast on a missing trunk rather than after the weather calls.
            from .config import require_trunk

            require_trunk(load_config())
        summary = await run_once(dry_run=args.dry_run, force=args.force)
    except ConfigError as err:
        print(f"Configuration problem:\n{err}", file=sys.stderr)
        return 2

    print(
        f"\nConsidered {summary['considered']}, called {summary['called']}, "
        f"skipped {len(summary['skipped'])}"
    )
    for row in summary["results"]:
        print(f"  {row['farmer_id']:14s} {row['outcome']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
