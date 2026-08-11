"""Register a farmer for alert calls, or take them off the list.

Consent is the whole basis for ringing someone, so it gets its own command
rather than being a side effect of the first call.

    uv run python -m outbound.register add --farmer ramesh \\
        --phone sip:ramesh@sip.linphone.org --name रमेश \\
        --district Nashik --crops onion,wheat --price onion=2000

    uv run python -m outbound.register list
    uv run python -m outbound.register stop --farmer ramesh
"""

from __future__ import annotations

import argparse
import sys

from dotenv import load_dotenv

from farm import subscribers

load_dotenv(".env.local")


def _parse_prices(values: list[str] | None) -> dict[str, float]:
    """--price onion=2000 --price wheat=2600"""
    prices: dict[str, float] = {}
    for item in values or []:
        crop, _, amount = item.partition("=")
        if not amount:
            raise SystemExit(f"--price expects crop=amount, got {item!r}")
        prices[crop.strip()] = float(amount)
    return prices


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage Farmie's call list")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="register or update a farmer")
    add.add_argument("--farmer", required=True, help="short id, e.g. ramesh")
    add.add_argument("--phone", required=True, help="+91... or sip:user@host")
    add.add_argument("--name", help="name in Hindi, used in the greeting")
    add.add_argument("--district", help="in English — the weather/mandi APIs need it")
    add.add_argument(
        "--district-hi",
        dest="district_hi",
        help="the same district in Devanagari, for the spoken opening",
    )
    add.add_argument("--state")
    add.add_argument("--crops", help="comma separated, Hindi or English")
    add.add_argument(
        "--alerts",
        default=",".join(subscribers.ALERT_KINDS),
        help=f"comma separated from: {', '.join(subscribers.ALERT_KINDS)}",
    )
    add.add_argument(
        "--price",
        action="append",
        help="sell target, crop=rupees per quintal. Repeatable.",
    )

    sub.add_parser("list", help="show everyone on the call list")

    stop = sub.add_parser("stop", help="opt a farmer out of all calls")
    stop.add_argument("--farmer", required=True)
    stop.add_argument("--reason", default="requested_on_cli")

    resume = sub.add_parser("resume", help="undo an opt-out")
    resume.add_argument("--farmer", required=True)

    args = parser.parse_args()

    if args.command == "add":
        record = subscribers.upsert(
            farmer_id=args.farmer,
            phone=args.phone,
            name_hi=args.name,
            district=args.district,
            district_hi=args.district_hi,
            state=args.state,
            crops=[c.strip() for c in (args.crops or "").split(",") if c.strip()]
            or None,
            alerts=[a.strip() for a in args.alerts.split(",") if a.strip()],
            price_thresholds=_parse_prices(args.price) or None,
        )
        print(f"Registered {record['farmer_id']} -> {record['phone']}")
        print(f"  crops      {', '.join(record.get('crops') or []) or '(none)'}")
        print(f"  alerts     {', '.join(record.get('alerts') or [])}")
        print(f"  thresholds {record.get('price_thresholds') or '(none)'}")
        print(f"\nStored in {subscribers.subscribers_file()}")
        return 0

    if args.command == "list":
        records = subscribers.load_all()
        if not records:
            print("Nobody registered yet. Add one with: register add --help")
            return 0
        for record in records:
            state = "OPTED OUT" if record.get("opted_out") else "active"
            print(
                f"{record['farmer_id']:14s} {record.get('phone', ''):34s} "
                f"{state:10s} crops={','.join(record.get('crops') or []) or '-'}"
            )
        return 0

    if args.command == "stop":
        result = subscribers.opt_out(args.farmer, reason=args.reason)
        if not result["opted_out"]:
            print(f"No farmer {args.farmer!r} registered.", file=sys.stderr)
            return 1
        print(f"{args.farmer} will not be called again.")
        return 0

    result = subscribers.opt_in(args.farmer)
    if not result["opted_in"]:
        print(f"No farmer {args.farmer!r} registered.", file=sys.stderr)
        return 1
    print(f"{args.farmer} is back on the call list.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
