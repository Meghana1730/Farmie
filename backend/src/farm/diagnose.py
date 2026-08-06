"""Symptom-based pest, disease and deficiency lookup.

The farmer describes what they see ("पत्तों पर पीली धारियां"); we rank the
reference entries by how many of their symptom keywords appear in that
description, filtered to the crop when one was named.
"""

from __future__ import annotations

from typing import Any

from ._data import load
from .crops import find_crop
from .text import score_keywords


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

    matches = [
        {
            "name_hi": p["name_hi"],
            "name_en": p["name_en"],
            "type_hi": p["type"],
            "urgency_hi": p["urgency"],
            "symptoms_hi": p["symptoms_hi"],
            "organic_hi": p["organic_hi"],
            "chemical_hi": p["chemical_hi"],
            "prevention_hi": p["prevention_hi"],
            "confidence": "high" if score >= 2 else "low",
        }
        for score, p in scored[:limit]
    ]

    return {
        "found": bool(matches),
        "crop_hi": crop_record["name_hi"] if crop_record else crop,
        "matches": matches,
        "safety_note_hi": data["safety_note_hi"],
        "helpline_hi": data["helpline_hi"],
    }
