"""Trunk and dialling configuration, read once from the environment.

Provider-agnostic: LiveKit does not care whether the far end is Twilio's PSTN
gateway or a Linphone SIP domain, so neither does this. The provider preset
only supplies a sensible default address.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from livekit.protocol import sip as sip_proto

AGENT_NAME = "farmie"

# Address defaults per provider. Twilio has no default — the termination URI is
# unique to your trunk and must be set explicitly.
_PROVIDER_ADDRESS = {
    "linphone": "sip.linphone.org",
    "twilio": "",
    "generic": "",
}

_TRANSPORTS = {
    "auto": sip_proto.SIP_TRANSPORT_AUTO,
    "udp": sip_proto.SIP_TRANSPORT_UDP,
    "tcp": sip_proto.SIP_TRANSPORT_TCP,
    "tls": sip_proto.SIP_TRANSPORT_TLS,
}

# Softphones tend to want encrypted media and reject a plain-RTP offer with
# "488 Not Acceptable Here" — Linphone does exactly this. "allow" offers
# encryption without demanding it, so both a softphone and a PSTN gateway (which
# usually cannot do SRTP) can answer the same trunk.
_MEDIA_ENCRYPTION = {
    "disable": sip_proto.SIP_MEDIA_ENCRYPT_DISABLE,
    "allow": sip_proto.SIP_MEDIA_ENCRYPT_ALLOW,
    "require": sip_proto.SIP_MEDIA_ENCRYPT_REQUIRE,
}


class ConfigError(RuntimeError):
    """Raised with an actionable message when the environment is incomplete."""


@dataclass(frozen=True)
class OutboundConfig:
    provider: str
    address: str
    username: str
    password: str
    caller_number: str
    transport: int
    media_encryption: int
    trunk_id: str
    call_to: str
    ringing_timeout_seconds: int
    max_call_seconds: int

    @property
    def is_sip_uri(self) -> bool:
        """A Linphone address is a SIP URI; a Twilio destination is a number."""
        return self.call_to.startswith("sip:")


def _env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value.strip()
    return default


def load_config() -> OutboundConfig:
    provider = _env("FARMIE_SIP_PROVIDER", default="linphone").lower()
    if provider not in _PROVIDER_ADDRESS:
        provider = "generic"

    address = _env(
        "SIP_OUTBOUND_ADDRESS",
        "TWILIO_TERMINATION_URI",
        default=_PROVIDER_ADDRESS[provider],
    )
    transport_name = _env("SIP_OUTBOUND_TRANSPORT", default="auto").lower()
    encryption_name = _env("SIP_OUTBOUND_MEDIA_ENCRYPTION", default="allow").lower()

    return OutboundConfig(
        provider=provider,
        address=address,
        username=_env("SIP_OUTBOUND_USERNAME", "TWILIO_SIP_USERNAME"),
        password=_env("SIP_OUTBOUND_PASSWORD", "TWILIO_SIP_PASSWORD"),
        caller_number=_env(
            "SIP_OUTBOUND_NUMBER", "TWILIO_PHONE_NUMBER", default="farmie"
        ),
        transport=_TRANSPORTS.get(transport_name, sip_proto.SIP_TRANSPORT_AUTO),
        media_encryption=_MEDIA_ENCRYPTION.get(
            encryption_name, sip_proto.SIP_MEDIA_ENCRYPT_ALLOW
        ),
        trunk_id=_env("SIP_OUTBOUND_TRUNK_ID"),
        call_to=_env("FARMIE_CALL_TO", "LINPHONE_SIP_ADDRESS", "FARMER_PHONE"),
        ringing_timeout_seconds=int(_env("FARMIE_RINGING_TIMEOUT", default="45")),
        max_call_seconds=int(_env("FARMIE_MAX_CALL_SECONDS", default="600")),
    )


def dial_target(destination: str) -> str:
    """Turn a stored destination into what `sip_call_to` will accept.

    LiveKit rejects a full SIP URI outright ("SipCallTo should be a phone
    number or SIP user, not a full SIP URI") because the domain comes from the
    trunk address, not the request. The call list stores the friendly form a
    person would recognise — `sip:meghana@sip.linphone.org` — so the two are
    reconciled here rather than by asking anyone to write half an address.
    """
    text = (destination or "").strip()
    for prefix in ("sip:", "sips:"):
        if text.lower().startswith(prefix):
            text = text[len(prefix) :]
            break
    # Phone numbers have no host part and must survive untouched.
    return text.split("@", 1)[0] if "@" in text else text


def livekit_credentials() -> tuple[str, str, str]:
    url = _env("LIVEKIT_URL")
    key = _env("LIVEKIT_API_KEY")
    secret = _env("LIVEKIT_API_SECRET")
    if not (url and key and secret):
        raise ConfigError(
            "LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET must all be set "
            "in backend/.env.local before placing a call."
        )
    return url, key, secret


def require_trunk(config: OutboundConfig) -> str:
    if not config.trunk_id:
        raise ConfigError(
            "SIP_OUTBOUND_TRUNK_ID is not set. Create the trunk first:\n"
            "    uv run python -m outbound.trunk create\n"
            "then copy the printed ST_... id into backend/.env.local."
        )
    return config.trunk_id
