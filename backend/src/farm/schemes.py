"""Government scheme lookup, ranked by how well the question matches."""

from __future__ import annotations

from typing import Any

from ._data import load
from .text import score_keywords


def find_schemes(query: str, limit: int = 2) -> dict[str, Any]:
    """Find the scheme(s) a farmer's question is about."""
    data = load("schemes")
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
    return {key: value for key, value in scheme.items() if key != "keywords"}
