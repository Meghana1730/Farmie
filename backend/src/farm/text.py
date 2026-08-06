"""Normalising farmer speech into lookup keys.

Speech-to-text gives us whatever the farmer said: Devanagari ("प्याज"),
romanised Hindi ("pyaaz"), or English ("onion"). Every lookup in this package
goes through `normalize` first so all three land on the same crop record.
"""

from __future__ import annotations

import re
import unicodedata

_PUNCT = re.compile(r"[^\w\s\u0900-\u097F]+", re.UNICODE)
_SPACES = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, strip punctuation and collapse whitespace."""
    if not text:
        return ""
    text = unicodedata.normalize("NFC", text).strip().lower()
    text = _PUNCT.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def match_aliases(query: str, aliases: list[str]) -> bool:
    """True when the query mentions any alias (word-boundary aware)."""
    q = normalize(query)
    if not q:
        return False
    for alias in aliases:
        a = normalize(alias)
        if not a:
            continue
        if a == q or re.search(rf"(?<!\w){re.escape(a)}(?!\w)", q):
            return True
    return False


def score_keywords(query: str, keywords: list[str]) -> int:
    """Count how many keywords appear in the query — used for ranking matches."""
    q = normalize(query)
    return sum(1 for k in keywords if k and normalize(k) in q)


# Spoken quantities, as a farmer actually says them. Hindi has dedicated words
# for the half steps (डेढ़ = 1.5, ढाई = 2.5) that get used far more than "1.5".
_NUMBER_WORDS = {
    "आधा": 0.5,
    "आधी": 0.5,
    "half": 0.5,
    "एक": 1,
    "one": 1,
    "सवा": 1.25,
    "डेढ़": 1.5,
    "डेढ": 1.5,
    "दो": 2,
    "two": 2,
    "ढाई": 2.5,
    "ढ़ाई": 2.5,
    "तीन": 3,
    "three": 3,
    "चार": 4,
    "four": 4,
    "पांच": 5,
    "पाँच": 5,
    "five": 5,
    "छह": 6,
    "छः": 6,
    "six": 6,
    "सात": 7,
    "seven": 7,
    "आठ": 8,
    "eight": 8,
    "नौ": 9,
    "nine": 9,
    "दस": 10,
    "ten": 10,
    "पंद्रह": 15,
    "बीस": 20,
    "पच्चीस": 25,
    "तीस": 30,
    "पचास": 50,
    "सौ": 100,
}

# Devanagari digits, which Deepgram sometimes returns instead of ASCII ones.
_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_DECIMAL = re.compile(r"\d+(?:\.\d+)?")


def parse_number(value: object) -> float | None:
    """Read a quantity out of whatever the model or the farmer produced.

    Numeric tool arguments cannot be trusted to arrive as numbers: the LLM
    routinely emits `"2"` as a string, and speech gives us "दो एकड़" or
    Devanagari digits. Groq rejects a string where the schema says number and
    kills the whole turn, so every numeric argument is taken as text and parsed
    here instead.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None

    digits = value.translate(_DEVANAGARI_DIGITS)

    # Match digits before normalising — normalising strips the decimal point,
    # which would silently turn "2.5" into 2.
    match = _DECIMAL.search(digits)
    if match:
        return float(match.group())

    text = normalize(digits)
    if not text:
        return None

    # "साढ़े तीन" is three-and-a-half; the modifier precedes the number.
    plus_half = "साढ़े" in text or "साढे" in text
    for word, number in _NUMBER_WORDS.items():
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text):
            return float(number) + (0.5 if plus_half else 0.0)
    return None
