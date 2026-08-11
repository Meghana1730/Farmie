"""What is worth interrupting a farmer's day for, and how to open that call.

An outbound call starts from a standing position no inbound call ever does:
the farmer did not ask for this, is probably holding the phone in a field, and
has no idea who we are. So an alert is not just a trigger — it carries the
exact opening sentences that make the intrusion legible in the first five
seconds: who is calling, why, and how to stop it.

Pure logic. Callers fetch the weather and price data and hand it in, which
keeps every rule here testable with no network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ._data import load
from .crops import find_crop
from .subscribers import PEST_ALERT, PRICE_ALERT, RAIN_ALERT

# What the farmer says to make the calls stop. Kept short and unambiguous — it
# has to survive a noisy field and a speech-to-text pass.
OPT_OUT_PHRASE_HI = "कॉल बंद करो"


def rules() -> dict[str, Any]:
    return load("alert_rules")


@dataclass
class Alert:
    """One reason to ring one farmer, with the words to open the call."""

    kind: str
    farmer_id: str
    headline_hi: str
    detail_hi: str
    urgency: str = "सामान्य"
    crop: str | None = None
    crop_hi: str | None = None
    context: dict[str, Any] = field(default_factory=dict)

    @property
    def opening_hi(self) -> str:
        """The first two sentences of the call.

        Sentence one: who is calling and why, with the news itself as the
        reason — a farmer should never have to wait through a preamble to
        learn whether this matters. Sentence two: the consent basis and the
        way out, before anything is asked of them.
        """
        return (
            f"नमस्ते, मैं फार्मी हूं, आपकी खेती की साथी. "
            f"{self.headline_hi}, इसलिए फोन किया है. "
            f"ये सूचना आपने खुद मांगी थी, और आगे न चाहिए तो कहिए "
            f"'{OPT_OUT_PHRASE_HI}', फिर फोन नहीं आएगा."
        )

    def to_metadata(self) -> dict[str, Any]:
        """What the agent job needs to know about why it is on this call."""
        return {
            "kind": self.kind,
            "farmer_id": self.farmer_id,
            "crop": self.crop,
            "crop_hi": self.crop_hi,
            "urgency": self.urgency,
            "headline_hi": self.headline_hi,
            "detail_hi": self.detail_hi,
            "opening_hi": self.opening_hi,
            "context": self.context,
        }


def _crop_hi(crop_key: str | None) -> str | None:
    if not crop_key:
        return None
    crop = find_crop(crop_key)
    return crop["name_hi"] if crop else crop_key


# --- Price ------------------------------------------------------------------


def price_alert(
    subscriber: dict[str, Any],
    crop_key: str,
    price_per_quintal: float | None,
    market_hi: str | None = None,
    msp: float | None = None,
    is_estimate: bool = False,
) -> Alert | None:
    """Fire when the mandi rate clears the price the farmer said they'd sell at.

    The margin guard exists because a threshold is a decision point, not a
    tripwire: a rate that wobbles ten rupees over the target and back is not
    worth a phone call, and calling on it teaches the farmer to ignore us.
    """
    if price_per_quintal is None:
        return None
    thresholds = subscriber.get("price_thresholds") or {}
    threshold = thresholds.get(crop_key)
    if threshold is None:
        return None

    margin_pct = rules()["price"]["min_margin_pct"]
    trigger_at = float(threshold) * (1 + margin_pct / 100)
    if price_per_quintal < trigger_at:
        return None

    crop_hi = _crop_hi(crop_key)
    where = f"{market_hi} मंडी में " if market_hi else "मंडी में "
    headline = (
        f"आज {where}{crop_hi} का भाव {int(price_per_quintal)} रुपये क्विंटल चल रहा है, "
        f"जो आपके {int(threshold)} रुपये के लक्ष्य से ऊपर है"
    )

    detail_parts = [
        "अगर उपज सूखी और साफ है तो बेचने का अच्छा मौका है.",
        "बेचने से पहले दो तीन मंडियों का भाव और पूछ लें, और तुलाई तथा भुगतान की पर्ची ज़रूर लें.",
    ]
    if is_estimate:
        detail_parts.insert(
            0,
            "ध्यान रहे, ये भाव एक अंदाज़ा है, आज का पक्का रेट अपनी मंडी समिति से पूछ लें.",
        )
    if msp:
        detail_parts.append(
            f"समर्थन मूल्य {int(msp)} रुपये क्विंटल है, उससे नीचे बेचने की ज़रूरत नहीं."
        )

    return Alert(
        kind=PRICE_ALERT,
        farmer_id=subscriber["farmer_id"],
        headline_hi=headline,
        detail_hi=" ".join(detail_parts),
        urgency="जल्दी",
        crop=crop_key,
        crop_hi=crop_hi,
        context={
            "price_per_quintal": price_per_quintal,
            "threshold": float(threshold),
            "market_hi": market_hi,
            "msp_per_quintal": msp,
            "is_estimate": is_estimate,
        },
    )


# --- Pest -------------------------------------------------------------------


def _day_matches(day: dict[str, Any], rule: dict[str, Any]) -> bool:
    """Does one forecast day sit inside a disease's favourable window?"""
    temp = day.get("temp_max_c")
    humidity = day.get("humidity_pct")
    rain = day.get("rain_mm") or 0.0

    if temp is None:
        return False
    if not (rule["temp_min_c"] <= temp <= rule["temp_max_c"]):
        return False

    # Humidity drives every rule here, so an absent reading means we cannot
    # confirm the risk — and a warning call we cannot justify is worse than no
    # call at all.
    if "humidity_min_pct" in rule and (
        humidity is None or humidity < rule["humidity_min_pct"]
    ):
        return False
    if "humidity_max_pct" in rule and (
        humidity is None or humidity > rule["humidity_max_pct"]
    ):
        return False
    return not ("rain_mm_min" in rule and rain < rule["rain_mm_min"])


def _longest_run(days: list[dict[str, Any]], rule: dict[str, Any]) -> int:
    best = run = 0
    for day in days:
        run = run + 1 if _day_matches(day, rule) else 0
        best = max(best, run)
    return best


def _pest_record(pest_key: str) -> dict[str, Any] | None:
    for problem in load("pests")["problems"]:
        if problem["key"] == pest_key:
            return problem
    return None


def pest_alerts(subscriber: dict[str, Any], daily: list[dict[str, Any]]) -> list[Alert]:
    """Weather-driven disease and pest warnings for the crops this farmer grows.

    Returns every rule that fires, most urgent first; the caller picks one. A
    farmer gets one call, not one call per fungus.
    """
    grown = set(subscriber.get("crops") or [])
    if not grown or not daily:
        return []

    found: list[Alert] = []
    for rule in rules()["pest_risk"]:
        crops = grown.intersection(rule["crops"])
        if not crops:
            continue
        run = _longest_run(daily, rule)
        if run < rule["consecutive_days"]:
            continue

        pest = _pest_record(rule["pest_key"])
        if pest is None:
            continue

        crop_key = sorted(crops)[0]
        crop_hi = _crop_hi(crop_key)
        headline = (
            f"अगले कुछ दिन का मौसम आपके {crop_hi} में {pest['name_hi']} के लिए "
            f"ख़तरे वाला है, {rule['reason_hi']}"
        )
        detail = (
            f"पहचान ये है: {pest['symptoms_hi']} "
            f"बचाव के लिए {pest['prevention_hi']} "
            f"अगर रोग दिख जाए तो {pest['chemical_hi']} "
            "दवा छिड़कते समय मुंह पर कपड़ा या मास्क, हाथ में दस्ताने ज़रूर पहनें, "
            "और हवा की उल्टी दिशा में कभी न छिड़कें."
        )
        found.append(
            Alert(
                kind=PEST_ALERT,
                farmer_id=subscriber["farmer_id"],
                headline_hi=headline,
                detail_hi=detail,
                urgency=pest["urgency"],
                crop=crop_key,
                crop_hi=crop_hi,
                context={
                    "pest_key": pest["key"],
                    "pest_hi": pest["name_hi"],
                    "pest_type_hi": pest["type"],
                    "favourable_days": run,
                    "organic_hi": pest["organic_hi"],
                },
            )
        )

    # "तुरंत" (act now) outranks "जल्दी" (act soon) outranks the rest.
    order = {"तुरंत": 0, "जल्दी": 1}
    found.sort(key=lambda a: order.get(a.urgency, 2))
    return found


# --- Rain -------------------------------------------------------------------


def rain_alert(subscriber: dict[str, Any], daily: list[dict[str, Any]]) -> Alert | None:
    """Warn about rain heavy enough to change what the farmer does this week."""
    config = rules()["rain"]
    days_ahead = int(config["days_ahead"])
    window = daily[:days_ahead]
    if not window:
        return None

    total_mm = sum(d.get("rain_mm") or 0.0 for d in window)
    max_wind = max((d.get("wind_kmh") or 0.0) for d in window)

    if total_mm < config["heavy_mm"] and max_wind < config["storm_wind_kmh"]:
        return None

    very_heavy = total_mm >= config["very_heavy_mm"]
    headline = config["headline_hi"].format(days=len(window), mm=int(total_mm))
    if max_wind >= config["storm_wind_kmh"]:
        headline += f", और हवा {int(max_wind)} किलोमीटर प्रति घंटे तक चल सकती है"

    detail_parts = [config["harvest_warning_hi"], config["spray_warning_hi"]]
    if very_heavy:
        detail_parts.insert(0, "ये बहुत भारी बारिश है, खेत में पानी भर सकता है.")
    grown = subscriber.get("crops") or []
    crop_key = grown[0] if grown else None
    if crop_key:
        detail_parts.append(
            f"{_crop_hi(crop_key)} की सिंचाई अभी रोक दें, बारिश का पानी काफी रहेगा."
        )

    return Alert(
        kind=RAIN_ALERT,
        farmer_id=subscriber["farmer_id"],
        headline_hi=headline,
        detail_hi=" ".join(detail_parts),
        urgency="तुरंत" if very_heavy else "जल्दी",
        crop=crop_key,
        crop_hi=_crop_hi(crop_key),
        context={
            "rain_mm": round(total_mm, 1),
            "max_wind_kmh": round(max_wind, 1),
            "days": len(window),
            "very_heavy": very_heavy,
        },
    )


# --- Opt-out detection ------------------------------------------------------

# What a farmer actually says when they want the calls to stop. Matched
# loosely, because speech-to-text will not hand back the exact phrase we
# suggested — and getting this wrong means calling someone who told us not to.
_OPT_OUT_HINTS = (
    "कॉल बंद",
    "कॉल मत",
    "फोन बंद",
    "फोन मत",
    "बंद करो",
    "बंद कर दो",
    "मत करो",
    "मत कीजिए",
    "नाम हटा",
    "परेशान मत",
    "दोबारा मत",
    "stop calling",
    "do not call",
    "dont call",
    "unsubscribe",
    "remove me",
)


def is_opt_out_request(said: str) -> bool:
    """True when the farmer is asking us to stop calling."""
    if not said:
        return False
    text = said.strip().lower()
    return any(hint.lower() in text for hint in _OPT_OUT_HINTS)
