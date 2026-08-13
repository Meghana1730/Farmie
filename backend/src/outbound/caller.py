"""Place one outbound call.

The ordering matters. The agent is dispatched into the room *before* the phone
starts ringing, so that the moment the farmer says "हैलो" there is already a
warmed-up pipeline listening — dispatching afterwards costs three or four
seconds of silence, which on a call from an unknown number is long enough to
be hung up on.

    uv run python -m outbound.caller --to sip:you@sip.linphone.org --demo
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import re
import sys
import uuid
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv
from google.protobuf.duration_pb2 import Duration
from livekit import api
from livekit.protocol import sip as sip_proto

from farm import analytics, callpolicy, subscribers
from farm.alerts import Alert
from farm.logbook import now_ist

from .config import (
    AGENT_NAME,
    ConfigError,
    OutboundConfig,
    dial_target,
    livekit_credentials,
    load_config,
    require_trunk,
)

load_dotenv(".env.local")

logger = logging.getLogger("outbound")

_STATUS_IN_MESSAGE = re.compile(r"\b([45]\d{2}|6\d{2})\b")

# Retry outcomes carry more detail than a dashboard needs. A busy line and a
# phone left in the house are the same story to whoever is reading the numbers:
# nobody picked up. A decline is the one worth keeping separate — that is a
# farmer saying no, not a call that failed.
_ANALYTICS_FAILURE = {
    callpolicy.BUSY: analytics.FAIL_NO_ANSWER,
    callpolicy.NO_ANSWER: analytics.FAIL_NO_ANSWER,
    callpolicy.VOICEMAIL: analytics.FAIL_NO_SPEECH,
    callpolicy.HANGUP_IMMEDIATE: analytics.FAIL_HANGUP_EARLY,
    callpolicy.DECLINED: analytics.FAIL_USER_DECLINED,
    callpolicy.FAILED: analytics.FAIL_API_ERROR,
}


@dataclass
class CallResult:
    outcome: str
    room: str
    sip_status: int | None = None
    sip_status_text: str = ""
    participant_identity: str | None = None
    detail: str = ""

    @property
    def connected(self) -> bool:
        return self.outcome == callpolicy.ANSWERED


def room_name_for(farmer_id: str) -> str:
    """Unique per call. The room name is also the farmer's diary key, so the
    farmer id has to survive into it — see `farmer_id_from_room`."""
    return f"farmie-out-{farmer_id}-{uuid.uuid4().hex[:8]}"


def farmer_id_from_room(room: str) -> str | None:
    """Recover the farmer id the agent should log against.

    Inbound rooms are opaque browser ids and return None, which is what keeps
    the existing behaviour (room name *is* the diary key) untouched.
    """
    if not room.startswith("farmie-out-"):
        return None
    rest = room[len("farmie-out-") :]
    return rest.rsplit("-", 1)[0] or None


def sip_status_of(err: Exception) -> tuple[int | None, str]:
    """Dig the SIP response code out of a LiveKit error.

    LiveKit surfaces it in the Twirp error metadata, but the exact keys have
    moved between versions and it is only ever in the message on some paths —
    so try both rather than trust one.
    """
    metadata: dict[str, Any] = getattr(err, "metadata", None) or {}
    for key in ("sip_status_code", "sipStatusCode", "status_code", "sip_status"):
        value = metadata.get(key)
        if value is None:
            continue
        try:
            return int(value), str(metadata.get("sip_status") or value)
        except (TypeError, ValueError):
            continue

    message = getattr(err, "message", "") or str(err)
    match = _STATUS_IN_MESSAGE.search(message)
    if match:
        return int(match.group(1)), message
    return None, message


async def dispatch_agent(
    client: api.LiveKitAPI, room: str, metadata: dict[str, Any]
) -> str:
    """Put the Farmie agent in the room, carrying why it is calling.

    Explicit dispatch is not optional here: the backend registers
    agent_name="farmie", and a named agent is never dispatched automatically.
    """
    dispatch = await client.agent_dispatch.create_dispatch(
        api.CreateAgentDispatchRequest(
            agent_name=AGENT_NAME,
            room=room,
            metadata=json.dumps(metadata, ensure_ascii=False),
        )
    )
    return dispatch.id


async def place_call(
    alert: Alert,
    subscriber: dict[str, Any],
    config: OutboundConfig | None = None,
    record: bool = True,
) -> CallResult:
    """Ring one farmer about one alert, and classify what came back."""
    config = config or load_config()
    trunk_id = require_trunk(config)
    url, key, secret = livekit_credentials()

    call_to = subscriber.get("phone") or config.call_to
    if not call_to:
        raise ConfigError(
            f"No phone or SIP address for farmer {alert.farmer_id!r}. Set one in "
            "the subscriber registry, or pass --to."
        )

    room = room_name_for(alert.farmer_id)
    metadata = {
        "outbound": True,
        "alert": alert.to_metadata(),
        "farmer": {
            "farmer_id": subscriber.get("farmer_id"),
            "name_hi": subscriber.get("name_hi"),
            "district": subscriber.get("district"),
            "state": subscriber.get("state"),
            "crops": subscriber.get("crops", []),
        },
    }

    outcome = callpolicy.FAILED
    result = CallResult(outcome=outcome, room=room)

    async with api.LiveKitAPI(url, key, secret) as client:
        await dispatch_agent(client, room, metadata)
        logger.info(f"dispatched {AGENT_NAME} into {room}, dialling {call_to}")

        request = sip_proto.CreateSIPParticipantRequest(
            sip_trunk_id=trunk_id,
            sip_call_to=dial_target(call_to),
            room_name=room,
            participant_identity=f"farmer-{alert.farmer_id}",
            participant_name=subscriber.get("name_hi") or alert.farmer_id,
            participant_metadata=json.dumps(metadata, ensure_ascii=False),
            participant_attributes={
                "farmie.farmer_id": str(alert.farmer_id),
                "farmie.alert_kind": alert.kind,
                "farmie.crop": alert.crop or "",
            },
            # Block until the far end actually picks up, so a failure to
            # connect raises here instead of looking like a silent call.
            wait_until_answered=True,
            play_ringtone=True,
            krisp_enabled=True,
            # Set per call as well as on the trunk: a trunk created before this
            # setting existed would otherwise still offer plain RTP and get a
            # 488 back from any softphone.
            media_encryption=config.media_encryption,
            ringing_timeout=Duration(seconds=config.ringing_timeout_seconds),
            max_call_duration=Duration(seconds=config.max_call_seconds),
        )

        try:
            participant = await client.sip.create_sip_participant(
                request,
                # The SDK's default timeout is shorter than a full ring; without
                # this a slow answer aborts the call we just placed.
                timeout=config.ringing_timeout_seconds + 30,
            )
        except api.TwirpError as err:
            code, text = sip_status_of(err)
            outcome = callpolicy.classify_sip_status(code)
            logger.warning(f"call to {call_to} failed: {outcome} (sip {code}) {text}")
            result = CallResult(
                outcome=outcome,
                room=room,
                sip_status=code,
                sip_status_text=text,
                detail=err.message,
            )
        except asyncio.TimeoutError:
            outcome = callpolicy.NO_ANSWER
            logger.warning(f"call to {call_to} timed out while ringing")
            result = CallResult(
                outcome=outcome, room=room, detail="ringing timeout elapsed"
            )
        else:
            # Answered. Whether it was a person or an answering machine is
            # something only the agent can tell, and it writes that verdict to
            # the call history itself when the session ends.
            outcome = callpolicy.ANSWERED
            logger.info(f"answered by {participant.participant_identity} in {room}")
            result = CallResult(
                outcome=outcome,
                room=room,
                participant_identity=participant.participant_identity,
                detail="answered",
            )

    # Only the outcomes the agent will never see are recorded here. Once the
    # line is answered the agent owns the verdict — it is the only side that
    # can tell a farmer from an answering machine — and it writes its own row
    # on shutdown. Recording here too would double-count the attempt and burn
    # a retry the farmer never got.
    if record and result.outcome != callpolicy.ANSWERED:
        callpolicy.record_attempt(
            callpolicy.CallAttempt(
                farmer_id=alert.farmer_id,
                alert_kind=alert.kind,
                crop=alert.crop,
                outcome=result.outcome,
                attempted_at=now_ist().isoformat(timespec="seconds"),
                room=room,
                sip_status=result.sip_status,
                detail={"sip_status_text": result.sip_status_text[:300]},
            )
        )
        # A call that never became a conversation still happened, and a
        # dashboard that only counts the ones that connected flatters itself.
        # Keyed on the room, so if the agent does end up with a verdict for
        # this call it replaces this row rather than adding a second one.
        try:
            analytics.record_dial_failure(
                call_id=room,
                farmer_id=alert.farmer_id,
                failure_type=_ANALYTICS_FAILURE.get(
                    result.outcome, analytics.FAIL_API_ERROR
                ),
                alert_kind=alert.kind,
            )
        except Exception as err:  # pragma: no cover - analytics never blocks a call
            logger.warning(f"could not record dial analytics: {err}")
    return result


# --- CLI --------------------------------------------------------------------


def _demo_alert(subscriber: dict[str, Any]) -> Alert:
    """A hand-made alert, so a call can be demonstrated without waiting for the
    weather to turn or a mandi rate to move."""
    from farm.alerts import price_alert

    crop = (subscriber.get("crops") or ["onion"])[0]
    thresholds = subscriber.get("price_thresholds") or {}
    threshold = thresholds.get(crop, 2000)
    alert = price_alert(
        subscriber={**subscriber, "price_thresholds": {crop: threshold}},
        crop_key=crop,
        price_per_quintal=float(threshold) * 1.18,
        market_hi=subscriber.get("district_hi")
        or subscriber.get("district")
        or "नासिक",
        msp=None,
        is_estimate=True,
    )
    if alert is None:  # pragma: no cover - only if the margin rule changes
        raise RuntimeError("demo alert failed to build")
    return alert


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Place one Farmie outbound call")
    parser.add_argument("--farmer", default="demo", help="farmer id in the registry")
    parser.add_argument("--to", help="phone number or sip: address, overrides registry")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="call with a made-up price alert instead of waiting for a real trigger",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="skip calling-hours and retry-cap checks (for a demo recording)",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    subscriber = subscribers.get(args.farmer)
    if subscriber is None:
        if not args.to:
            print(
                f"No farmer {args.farmer!r} in the registry and no --to given.\n"
                "Register one with:  uv run python -m outbound.register --help",
                file=sys.stderr,
            )
            return 2
        subscriber = {
            "farmer_id": args.farmer,
            "phone": args.to,
            "crops": ["onion"],
            "price_thresholds": {"onion": 2000},
        }
    if args.to:
        subscriber = {**subscriber, "phone": args.to}

    if subscriber.get("opted_out") and not args.force:
        print(
            f"{args.farmer} has opted out of calls. Refusing to dial.", file=sys.stderr
        )
        return 3

    alert = _demo_alert(subscriber)

    if not args.force:
        allowed, reason = callpolicy.may_place_call(
            alert.farmer_id, alert.kind, alert.crop
        )
        if not allowed:
            print(f"Not calling: {reason}. Use --force to override.", file=sys.stderr)
            return 4

    print(f"Opening line:\n  {alert.opening_hi}\n")
    try:
        result = await place_call(alert, subscriber)
    except ConfigError as err:
        print(f"Configuration problem:\n{err}", file=sys.stderr)
        return 2

    print(f"Outcome: {result.outcome}  (room {result.room})")
    if result.sip_status:
        print(f"SIP status: {result.sip_status} {result.sip_status_text}")

    decision = callpolicy.decide_retry(
        result.outcome,
        attempts_made=callpolicy.attempts_for_alert(
            alert.farmer_id, alert.kind, alert.crop
        ),
    )
    if decision.should_retry:
        print(
            f"Will retry at {decision.next_attempt_at:%d-%m-%Y %H:%M} ({decision.reason})"
        )
    else:
        print(f"No retry: {decision.reason}")
    return 0 if result.connected else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
