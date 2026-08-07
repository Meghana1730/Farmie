"""Symptom-based pest, disease and deficiency lookup.

The farmer describes what they see ("पत्तों पर पीली धारियां"); we rank the
reference entries by how many of their symptom keywords appear in that
description, filtered to the crop when one was named.
"""

from __future__ import annotations

from typing import Any

from ._data import load
from .crops import find_crop
from .text import score_keywords, spell_helplines

# Said whenever a dose is given. There is no pre-harvest interval in the data,
# so the agent must route that question rather than invent a number.
BEFORE_HARVEST_HI = (
    "कटाई से कितने दिन पहले तक यह दवा डाल सकते हैं, यह कृषि विज्ञान केंद्र से पूछ लीजिए."
)

# Said instead of a chemical when the match is weak.
NEED_MORE_DETAIL_HI = (
    "पक्की पहचान के बिना दवा का नाम बताना ठीक नहीं. "
    "फसल का नाम और पत्तों पर क्या दिख रहा है, ज़रा और बताइए."
)


def diagnose(symptoms: str, crop: str | None = None, limit: int = 3) -> dict[str, Any]:
    """Rank likely causes for what the farmer is describing."""
    data = load("pests")
    problems = data["problems"]

    crop_record = find_crop(crop) if crop else None
    crop_key = crop_record["key"] if crop_record else None
    if crop_key:
        candidates = [p for p in problems if crop_key in p["crops"]]
    else:
        candidates = list(problems)

    scored = []
    for problem in candidates:
        score = score_keywords(symptoms, problem["symptom_keywords"])
        if score:
            scored.append((score, problem))
    scored.sort(key=lambda pair: pair[0], reverse=True)

    matches = []
    for score, p in scored[:limit]:
        confident = score >= 2 and crop_key is not None
        match = {
            "name_hi": p["name_hi"],
            "name_en": p["name_en"],
            "type_hi": p["type"],
            "urgency_hi": p["urgency"],
            "symptoms_hi": p["symptoms_hi"],
            "organic_hi": p["organic_hi"],
            "prevention_hi": p["prevention_hi"],
            "confidence": "high" if confident else "low",
        }
        # A chemical name is the one output that can poison a field, a person
        # or a buyer's residue test. It is withheld until the crop is known and
        # more than one symptom actually matched — a guess does not earn a dose.
        if confident:
            match["chemical_hi"] = p["chemical_hi"]
            match["before_harvest_hi"] = BEFORE_HARVEST_HI
        else:
            match["chemical_hi"] = None
            match["why_no_chemical_hi"] = NEED_MORE_DETAIL_HI
        matches.append(match)

    return {
        "found": bool(matches),
        "crop_hi": crop_record["name_hi"] if crop_record else crop,
        "matches": matches,
        "safety_note_hi": data["safety_note_hi"],
        "helpline_hi": spell_helplines(data["helpline_hi"]),
    }
