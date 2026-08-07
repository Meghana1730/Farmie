"""Mandi prices, live where possible.

With `DATA_GOV_API_KEY` set we query the government's daily mandi price feed.
Without it we fall back to indicative bands from bundled data — and say so, so
the agent never passes off a ballpark figure as today's rate.
"""

from __future__ import annotations

import os
from typing import Any

import aiohttp

from ._data import load
from .crops import find_crop, msp_for
from .text import spell_helplines

# "Current Daily Price of Various Commodities from Various Markets (Mandi)"
DATA_GOV_RESOURCE = "9ef84268-d588-465a-a308-a864a43d0070"
DATA_GOV_URL = f"https://api.data.gov.in/resource/{DATA_GOV_RESOURCE}"

_TIMEOUT = aiohttp.ClientTimeout(total=12)


def _field(record: dict[str, Any], *names: str) -> Any:
    """data.gov.in has shipped both `modal_price` and `Modal_Price` spellings."""
    for name in names:
        for key in (name, name.title(), name.upper(), name.lower()):
            if key in record:
                return record[key]
    return None


async def _live_prices(
    commodity_en: str, state: str | None, district: str | None, api_key: str
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "api-key": api_key,
        "format": "json",
        "limit": 20,
        "filters[commodity]": commodity_en,
    }
    if state:
        params["filters[state]"] = state
    if district:
        params["filters[district]"] = district

    async with (
        aiohttp.ClientSession(timeout=_TIMEOUT) as session,
        session.get(DATA_GOV_URL, params=params) as resp,
    ):
        resp.raise_for_status()
        data = await resp.json()

    records = data.get("records") or []
    prices = []
    for record in records:
        modal = _field(record, "modal_price")
        if modal in (None, "", "NA"):
            continue
        prices.append(
            {
                "market": _field(record, "market"),
                "district": _field(record, "district"),
                "state": _field(record, "state"),
                "variety": _field(record, "variety"),
                "min_price": _to_float(_field(record, "min_price")),
                "max_price": _to_float(_field(record, "max_price")),
                "modal_price": _to_float(modal),
                "arrival_date": _field(record, "arrival_date"),
            }
        )
    return prices


def _to_float(value: Any) -> float | None:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None


async def mandi_price(
    crop: str, district: str | None = None, state: str | None = None
) -> dict[str, Any]:
    """Today's mandi rate for a crop, live when a data.gov.in key is available."""
    crop_record = find_crop(crop)
    if crop_record is None:
        from .crops import crop_names_hi

        return {"found": False, "asked_for": crop, "known_crops_hi": crop_names_hi()}

    msp = msp_for(crop)
    api_key = os.environ.get("DATA_GOV_API_KEY")

    if api_key:
        try:
            commodity = crop_record["name_en"].split(" (")[0]
            prices = await _live_prices(commodity, state, district, api_key)
        # A price-feed outage must not take down the call.
        except Exception:
            prices = []
        if prices:
            modal_values = [p["modal_price"] for p in prices if p["modal_price"]]
            average = sum(modal_values) / len(modal_values) if modal_values else None
            return {
                "found": True,
                "source": "live",
                "crop_hi": crop_record["name_hi"],
                "markets": prices[:5],
                "average_modal_price": round(average) if average else None,
                "msp_per_quintal": msp.get("msp_per_quintal"),
                "msp_note_hi": msp.get("msp_note_hi"),
                "selling_advice_hi": _selling_advice(
                    average, msp.get("msp_per_quintal")
                ),
            }

    band = load("mandi_reference")["bands"].get(crop_record["key"])
    return {
        "found": True,
        "source": "reference",
        "crop_hi": crop_record["name_hi"],
        "price_band": band,
        "msp_per_quintal": msp.get("msp_per_quintal"),
        "msp_note_hi": msp.get("msp_note_hi"),
        "disclaimer_hi": spell_helplines(
            "यह आज का पक्का भाव नहीं, सिर्फ एक अंदाज़ा है. "
            "आज का सही रेट ई नाम ऐप, अपनी मंडी समिति, "
            "या किसान कॉल सेंटर 1800-180-1551 से पता करें."
        ),
        "selling_advice_hi": _selling_advice(
            (band["low"] + band["high"]) / 2 if band else None,
            msp.get("msp_per_quintal"),
        ),
    }


def _selling_advice(price: float | None, msp: float | None) -> str:
    """Compare the going rate with MSP — the one comparison that changes decisions."""
    if price is None or msp is None:
        return "बेचने से पहले दो तीन मंडियों का भाव पूछ लें, और तुलाई तथा भुगतान की पर्ची ज़रूर लें।"
    if price < msp * 0.95:
        return (
            f"मंडी का भाव समर्थन मूल्य {int(msp)} रुपये प्रति क्विंटल से नीचे चल रहा है। "
            "सरकारी खरीद केंद्र पर बेचने से आपको ज़्यादा दाम मिलेगा, वहां पंजीकरण करा लें।"
        )
    if price > msp * 1.1:
        return (
            f"मंडी का भाव समर्थन मूल्य {int(msp)} रुपये से अच्छा ऊपर है, "
            "अगर उपज सूखी और साफ है तो बेचने का सही समय है।"
        )
    return (
        f"भाव समर्थन मूल्य {int(msp)} रुपये के आसपास है। "
        "थोड़ा रुक सकते हैं तो भाव सुधरने का इंतज़ार कर सकते हैं, वरना अभी बेच दें।"
    )
