"""Government scheme lookup, ranked by how well the question matches."""

from __future__ import annotations

from typing import Any

from ._data import load
from .text import match_aliases, score_keywords, spell_helplines

# A sick animal is not a crop-insurance question. Without this, "मेरी भैंस
# बीमार है" scores on बीमा through the word बीमार and returns PMFBY — sending
# a farmer with a dying buffalo to a crop insurer.
LIVESTOCK_WORDS = [
    "भैंस",
    "गाय",
    "बैल",
    "बकरी",
    "बकरा",
    "मुर्गी",
    "मुर्गा",
    "पशु",
    "जानवर",
    "मवेशी",
    "पशुओं",
    "दुधारू",
    "बछड़ा",
    "भेड़",
    "सुअर",
    "कुत्ता",
    "buffalo",
    "cow",
    "goat",
    "cattle",
    "hen",
    "chicken",
    "livestock",
    "animal",
    "sheep",
    "ox",
    "bullock",
]

VET_REFERRAL_HI = (
    "मेरे पास सिर्फ फसल की जानकारी है. जानवर को पशु चिकित्सालय दिखाइए, "
    "खेत वाली दवा कभी मत दीजिए."
)


def find_schemes(query: str, limit: int = 2) -> dict[str, Any]:
    """Find the scheme(s) a farmer's question is about."""
    data = load("schemes")

    if match_aliases(query, LIVESTOCK_WORDS):
        return {
            "found": False,
            "out_of_scope": "livestock",
            "matches": [],
            "say_hi": VET_REFERRAL_HI,
        }

    scored = []
    for scheme in data["schemes"]:
        score = score_keywords(query, [*scheme["keywords"], scheme["name_hi"]])
        if score:
            scored.append((score, scheme))
    scored.sort(key=lambda pair: pair[0], reverse=True)

    matches = [_public_fields(scheme) for _, scheme in scored[:limit]]
    return {
        "found": bool(matches),
        "matches": matches,
        "all_scheme_names_hi": [s["name_hi"] for s in data["schemes"]],
        "disclaimer_hi": data["disclaimer_hi"],
    }


def _public_fields(scheme: dict[str, Any]) -> dict[str, Any]:
    """Drop the matching keywords and make every number speakable."""
    return {
        key: spell_helplines(value) if isinstance(value, str) else value
        for key, value in scheme.items()
        if key != "keywords"
    }
