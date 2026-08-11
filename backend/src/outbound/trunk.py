"""Create and inspect the LiveKit outbound SIP trunk.

Run once per project. The trunk is what LiveKit sends its INVITE through, so
without one there is nothing to dial out of:

    uv run python -m outbound.trunk create
    uv run python -m outbound.trunk list

`create` prints the trunk id — copy it into backend/.env.local as
SIP_OUTBOUND_TRUNK_ID and everything else works from there.
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from dotenv import load_dotenv
from livekit import api
from livekit.protocol import sip as sip_proto

from .config import ConfigError, OutboundConfig, livekit_credentials, load_config

load_dotenv(".env.local")

TRUNK_NAME = "farmie-outbound"


async def create_trunk(config: OutboundConfig) -> sip_proto.SIPOutboundTrunkInfo:
    """Register the trunk Farmie dials through."""
    if not config.address:
        raise ConfigError(
            "SIP_OUTBOUND_ADDRESS is empty. Set it to your SIP host — "
            "'sip.linphone.org' for Linphone, or your Twilio termination URI "
            "such as 'farmie.pstn.twilio.com'."
        )

    trunk = sip_proto.SIPOutboundTrunkInfo(
        name=TRUNK_NAME,
        address=config.address,
        transport=config.transport,
        # The number the call appears to come from. Linphone accepts a bare
        # username here; Twilio wants a number you actually own, in E.164.
        numbers=[config.caller_number],
        # Softphones reject a plain-RTP offer with 488; PSTN gateways usually
        # cannot do SRTP at all. "allow" is the setting that answers both.
        media_encryption=config.media_encryption,
    )
    # Linphone's public service will route to a registered user without the
    # caller authenticating, so credentials stay optional — but sending empty
    # ones makes some proxies reject the INVITE outright.
    if config.username:
        trunk.auth_username = config.username
    if config.password:
        trunk.auth_password = config.password

    url, key, secret = livekit_credentials()
    async with api.LiveKitAPI(url, key, secret) as client:
        return await client.sip.create_outbound_trunk(
            sip_proto.CreateSIPOutboundTrunkRequest(trunk=trunk)
        )


async def list_trunks() -> list[sip_proto.SIPOutboundTrunkInfo]:
    url, key, secret = livekit_credentials()
    async with api.LiveKitAPI(url, key, secret) as client:
        response = await client.sip.list_outbound_trunk(
            sip_proto.ListSIPOutboundTrunkRequest()
        )
        return list(response.items)


async def delete_trunk(trunk_id: str) -> None:
    url, key, secret = livekit_credentials()
    async with api.LiveKitAPI(url, key, secret) as client:
        await client.sip.delete_trunk(
            sip_proto.DeleteSIPTrunkRequest(sip_trunk_id=trunk_id)
        )


def _describe(trunk: sip_proto.SIPOutboundTrunkInfo) -> str:
    numbers = ", ".join(trunk.numbers) or "(none)"
    auth = trunk.auth_username or "(no auth)"
    return (
        f"  {trunk.sip_trunk_id}\n"
        f"    name      {trunk.name}\n"
        f"    address   {trunk.address}\n"
        f"    numbers   {numbers}\n"
        f"    auth      {auth}"
    )


async def _main() -> int:
    parser = argparse.ArgumentParser(description="Manage the Farmie SIP trunk")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("create", help="create the outbound trunk")
    sub.add_parser("list", help="list existing outbound trunks")
    delete = sub.add_parser("delete", help="delete a trunk by id")
    delete.add_argument("trunk_id")
    args = parser.parse_args()

    try:
        if args.command == "create":
            config = load_config()
            existing = await list_trunks()
            match = next((t for t in existing if t.name == TRUNK_NAME), None)
            if match is not None:
                print(f"A trunk named {TRUNK_NAME!r} already exists:")
                print(_describe(match))
                print(
                    "\nReusing it. Put this in backend/.env.local:\n"
                    f"  SIP_OUTBOUND_TRUNK_ID={match.sip_trunk_id}"
                )
                return 0

            trunk = await create_trunk(config)
            print("Outbound trunk created:")
            print(_describe(trunk))
            print(
                "\nAdd this line to backend/.env.local:\n"
                f"  SIP_OUTBOUND_TRUNK_ID={trunk.sip_trunk_id}"
            )
            return 0

        if args.command == "list":
            trunks = await list_trunks()
            if not trunks:
                print(
                    "No outbound trunks. Create one with: python -m outbound.trunk create"
                )
                return 0
            print(f"{len(trunks)} outbound trunk(s):")
            for trunk in trunks:
                print(_describe(trunk))
            return 0

        await delete_trunk(args.trunk_id)
        print(f"Deleted {args.trunk_id}")
        return 0

    except ConfigError as err:
        print(f"Configuration problem:\n{err}", file=sys.stderr)
        return 2
    except api.TwirpError as err:
        print(
            f"LiveKit rejected the request: {err.code} — {err.message}", file=sys.stderr
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
