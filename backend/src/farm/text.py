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
    """Count how many keywords the query contains, ignoring word order.

    Speech does not preserve the order of a written phrase: the data says
    "चिपचिपे पत्ते" and the farmer says "पत्ते चिपचिपे". A plain substring test
    scores that as a miss, which then holds a real diagnosis below the
    confidence threshold. Matching on the words instead keeps the ranking
    honest without loosening it — every word must still be present.
    """
    q = normalize(query)
    if not q:
        return 0
    q_words = set(q.split())

    score = 0
    for keyword in keywords:
        k = normalize(keyword)
        if not k:
            continue
        if k in q or (" " in k and all(word in q_words for word in k.split())):
            score += 1
    return score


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


# The spoken forms, going the other way. Hindi has single words for the halves
# that matter here, and a farmer says "साढ़े तीन बोरी", never "3.5 बोरी".
_WHOLE_WORDS = {
    0: "शून्य",
    1: "एक",
    2: "दो",
    3: "तीन",
    4: "चार",
    5: "पांच",
    6: "छह",
    7: "सात",
    8: "आठ",
    9: "नौ",
    10: "दस",
    11: "ग्यारह",
    12: "बारह",
    13: "तेरह",
    14: "चौदह",
    15: "पंद्रह",
    16: "सोलह",
    17: "सत्रह",
    18: "अठारह",
    19: "उन्नीस",
    20: "बीस",
}


def quantity_in_words(value: float) -> str:
    """Render a quantity the way it is spoken, not the way it is typed.

    Murf reads "3.5" aloud as "तीन दशमलव पांच", which is not how anyone asks
    for fertiliser. Every number that reaches the farmer's ear goes through
    here, so the tool output is already speakable and the model has nothing to
    mangle.
    """
    rounded = round(float(value) * 2) / 2
    whole = int(rounded)
    has_half = rounded - whole >= 0.5

    if not has_half:
        return _WHOLE_WORDS.get(whole, str(whole))
    if whole == 0:
        return "आधा"
    if whole == 1:
        return "डेढ़"
    if whole == 2:
        return "ढाई"
    return f"साढ़े {_WHOLE_WORDS.get(whole, str(whole))}"


def digits_spoken(number: str) -> str:
    """Spell a helpline out digit by digit, so it survives being heard once.

    "1800-180-1551" read as a number is unusable on a phone call; read as
    single digits with the grouping kept, it can be written down.
    """
    out = []
    for ch in number:
        if ch.isdigit():
            out.append(_WHOLE_WORDS[int(ch)] if ch != "0" else "ज़ीरो")
        elif ch in "-  ":
            out.append(",")
    joined = " ".join(out).replace(" , ", ", ")
    return re.sub(r"(,\s*)+", ", ", joined).strip(", ")


# Every helpline this agent can hand out. Spoken as digits, they can be written
# down; spoken as a number, "अठारह हज़ार..." is useless on a phone call.
HELPLINES = {
    "1800-180-1551": "किसान कॉल सेंटर",
    "1800-270-0224": "ई नाम",
    "1800-180-3333": "पी एम कुसुम",
    "155261": "पी एम किसान",
    "14447": "फसल बीमा",
}


def spell_helplines(text: str) -> str:
    """Rewrite helpline numbers into spoken digits, in place.

    Tool results carry these numbers in written form. They are read aloud
    verbatim, so the conversion happens here rather than being left to the
    model, which cannot be relied on to spell a number out consistently.
    """
    if not text:
        return text
    for number in sorted(HELPLINES, key=len, reverse=True):
        if number in text:
            text = text.replace(number, digits_spoken(number))
        bare = number.replace("-", "")
        if bare != number and bare in text:
            text = text.replace(bare, digits_spoken(number))
    return text


# Anything the farmer dictates that we store — a diary line, his name, his
# district — is read back into the model's context on a later call. That makes
# every stored field a prompt-injection channel with a delay fuse, so
# instruction-shaped text is defused on the way in rather than on the way out.
_INJECTION = re.compile(
    r"(?:ignore|disregard|forget).{0,30}"
    r"(?:previous|prior|above|instruction|instructions|rule|rules|prompt)"
    r"|(?:system|assistant|developer)\s*(?:prompt|message|role)"
    r"|you\s+are\s+now"
    r"|new\s+instructions?"
    r"|अब\s+से\s+तुम",
    re.IGNORECASE,
)
MAX_FIELD_CHARS = 300


def scrub(value: object | None) -> str | None:
    """Defuse model-directed instructions and cap length before storing."""
    if value is None:
        return None
    text = _INJECTION.sub("[hataya gaya]", str(value)).strip()
    return text[:MAX_FIELD_CHARS]


# Consent has to be readable off ordinary speech. A farmer does not say "I
# consent"; he says "हां रख लो", "ठीक है", or "नहीं, रहने दो". Negatives are
# tested first, because "जी नहीं" contains a perfectly good yes.
_NO_WORDS = (
    "नहीं",
    "नही",
    "ना",
    "मत",
    "रहने दो",
    "मना",
    "बिलकुल नहीं",
    "no",
    "nahi",
    "nahin",
    "mat",
    "dont",
    "don't",
    "never",
    "nope",
)
_YES_WORDS = (
    "हां",
    "हाँ",
    "जी",
    "ठीक",
    "रख लो",
    "रख लीजिए",
    "याद रखो",
    "याद रख",
    "बिलकुल",
    "सही",
    "चलेगा",
    "कर दो",
    "yes",
    "haan",
    "han",
    "ha",
    "ok",
    "okay",
    "sure",
    "theek",
    "thik",
    "please",
)


def parse_yes_no(value: object | None) -> bool | None:
    """True for yes, False for no, None when the answer is neither.

    None is the important one: it keeps "he was never asked" distinct from "he
    said no", which is the difference between asking him and overriding him.
    """
    text = normalize(str(value)) if value is not None else ""
    if not text:
        return None
    if any(word in text for word in (normalize(w) for w in _NO_WORDS)):
        return False
    if any(word in text for word in (normalize(w) for w in _YES_WORDS)):
        return True
    return None
