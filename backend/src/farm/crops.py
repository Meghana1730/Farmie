"""Crop calendar and fertiliser maths.

Farmers buy fertiliser in 50 kg bags of urea, DAP and MOP — not in kilograms of
N, P and K. `fertilizer_plan` does that conversion so the answer is something
that can be acted on at the shop.
"""

from __future__ import annotations

from typing import Any

from ._data import load
from .text import match_aliases, quantity_in_words

# Nutrient content of the three bags every Indian farm shop stocks.
UREA_N = 0.46
DAP_N = 0.18
DAP_P = 0.46
MOP_K = 0.60
BAG_KG = 50.0


def all_crops() -> list[dict[str, Any]]:
    return load("crops")["crops"]


def find_crop(query: str) -> dict[str, Any] | None:
    """Match a crop by Hindi, romanised or English name."""
    if not query:
        return None
    for crop in all_crops():
        if match_aliases(query, [*crop["aliases"], crop["key"], crop["name_hi"]]):
            return crop
    return None


def crop_names_hi() -> list[str]:
    return [c["name_hi"] for c in all_crops()]


def crop_calendar(query: str) -> dict[str, Any]:
    """Sowing window, seed rate, spacing and harvest timing for a crop."""
    crop = find_crop(query)
    if crop is None:
        return {"found": False, "asked_for": query, "known_crops_hi": crop_names_hi()}

    return {
        "found": True,
        "crop_hi": crop["name_hi"],
        "season": crop["season"],
        "sowing_window": crop["sowing_window"],
        "harvest_window": crop["harvest_window"],
        "duration_days": crop["duration_days"],
        "seed_rate": crop["seed_rate"],
        "spacing": crop["spacing"],
        "irrigation_stages": crop["irrigation_stages"],
    }


def _round_half(value: float) -> float:
    """Round to the nearest half bag — nobody buys 1.37 bags."""
    return round(value * 2) / 2


def fertilizer_plan(query: str, acres: float) -> dict[str, Any]:
    """Convert a crop's N-P-K requirement into bags of urea, DAP and MOP."""
    crop = find_crop(query)
    if crop is None:
        return {"found": False, "asked_for": query, "known_crops_hi": crop_names_hi()}
    if acres <= 0:
        return {"found": False, "error_hi": "खेत का रकबा एकड़ में बताइए।"}

    npk = crop["npk_per_acre"]
    n_kg = npk["n"] * acres
    p_kg = npk["p"] * acres
    k_kg = npk["k"] * acres

    # DAP first, because it is the only common source of phosphorus — then top up
    # the nitrogen it already supplied with urea.
    dap_kg = p_kg / DAP_P if p_kg > 0 else 0.0
    n_from_dap = dap_kg * DAP_N
    urea_kg = max(0.0, (n_kg - n_from_dap)) / UREA_N
    mop_kg = k_kg / MOP_K if k_kg > 0 else 0.0

    urea_bags = _round_half(urea_kg / BAG_KG)
    dap_bags = _round_half(dap_kg / BAG_KG)
    mop_bags = _round_half(mop_kg / BAG_KG)

    # Phosphorus and potash go in at sowing; nitrogen is split so it is not
    # leached away before the crop can use it.
    basal_urea_bags = _round_half(urea_bags / 2)
    topdress_urea_bags = round(urea_bags - basal_urea_bags, 1)

    return {
        "found": True,
        "crop_hi": crop["name_hi"],
        "acres": acres,
        "nutrient_need_kg": {
            "n": round(n_kg, 1),
            "p": round(p_kg, 1),
            "k": round(k_kg, 1),
        },
        "bags": {"urea": urea_bags, "dap": dap_bags, "mop": mop_bags},
        # Spelled out, because this text is read aloud: Murf says "तीन दशमलव
        # पांच" for 3.5, which is not how a farmer asks for fertiliser.
        "bags_spoken": {
            "urea": quantity_in_words(urea_bags),
            "dap": quantity_in_words(dap_bags),
            "mop": quantity_in_words(mop_bags),
        },
        "schedule_hi": [
            f"बुवाई के समय पूरी डी ए पी {quantity_in_words(dap_bags)} बोरी"
            f" और पूरी एम ओ पी {quantity_in_words(mop_bags)} बोरी डालें.",
            f"बुवाई के समय यूरिया {quantity_in_words(basal_urea_bags)} बोरी डालें.",
            f"पहली सिंचाई के बाद बाकी यूरिया"
            f" {quantity_in_words(topdress_urea_bags)} बोरी छिड़कें.",
        ],
        "note_hi": (
            "यह सामान्य सिफारिश है। मिट्टी जांच कराई हो तो उसी के हिसाब से मात्रा घटा बढ़ा लें, "
            "इससे खाद का खर्च काफी बचता है।"
        ),
    }


def msp_for(query: str) -> dict[str, Any]:
    """Government minimum support price for a crop, if one is declared."""
    data = load("crops")
    crop = find_crop(query)
    if crop is None:
        return {"found": False, "asked_for": query, "known_crops_hi": crop_names_hi()}
    return {
        "found": True,
        "crop_hi": crop["name_hi"],
        "msp_per_quintal": crop.get("msp"),
        "msp_note_hi": crop.get("msp_note"),
        "season": data["msp_season"],
    }
