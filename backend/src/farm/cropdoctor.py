"""The crop doctor's judgement, separate from its voice.

`diagnose` ranks what a set of symptoms could be. That is a lookup, and it is
happy to return a one-keyword guess. A specialist has to do something a lookup
cannot: decide whether it knows enough to name a chemical, and if it does not,
work out which single question would settle it.

That decision lives here rather than in the agent, for the same reason the
fertiliser maths does — it must be provable without a microphone.

The rule the whole module exists to enforce: **a chemical name is only ever
released on a confident match.** One keyword is a coincidence. Handing a farmer
a pesticide and a dose off a coincidence is the worst thing this project could
do, so on a weak match the chemical is withheld and a question is asked instead.
"""

from __future__ import annotations

import re
from typing import Any

from farm._data import load
from farm.diagnose import diagnose
from farm.text import normalize, score_keywords

# Two independent symptom keywords is the bar. It is deliberately blunt: the
# cost of asking one more question is a few seconds, and the cost of getting it
# wrong is a farmer spraying the wrong thing on a standing crop.
CONFIDENT_KEYWORDS = 2

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

NEED_MORE_DETAIL_HI = "पक्की पहचान के बिना दवा का नाम बताना ठीक नहीं. एक बात और बता दीजिए."
NO_MATCH_HI = (
    "आपने जो बताया, उससे पक्की पहचान नहीं हो पा रही. "
    "पत्ते, तना और जड़ — तीनों पर क्या दिख रहा है, ज़रा बताइए."
)
BEFORE_HARVEST_HI = (
    "कटाई से कितने दिन पहले तक यह दवा चल सकती है, यह अपने कृषि विज्ञान केंद्र से ज़रूर पूछ लें."
)

# What a farmer says when something is wrong with a plant. Used to spot a
# question that belongs with the specialist rather than the generalist — and,
# just as importantly, to leave weather, price and scheme questions alone.
_PROBLEM_WORDS = (
    "धब्बे",
    "धारी",
    "धारियां",
    "पीला",
    "पीली",
    "पीले",
    "सूख",
    "मुरझा",
    "कीड़े",
    "कीड़ा",
    "इल्ली",
    "सुंडी",
    "माहू",
    "चेपा",
    "दीमक",
    "मक्खी",
    "छेद",
    "काट",
    "सड़",
    "गल",
    "झुलस",
    "मरोड़",
    "बीमारी",
    "रोग",
    "फफूंद",
    "चिपचिपा",
    "बुरादा",
    "जाला",
    "लट",
    "पत्ते खा",
    "फसल खराब",
    "पौधा खराब",
    "spot",
    "wilting",
    "insect",
    "pest",
    "disease",
    "fungus",
    "rot",
    "yellowing",
    "holes",
    "dying",
    "blight",
)


def looks_like_crop_problem(text: str) -> bool:
    """Does this sound like a sick plant?

    Not the router — the model decides that from the tool description. This is
    the second opinion: if the farmer plainly described a symptom and the model
    answered without consulting the specialist, that is worth a log line and,
    eventually, a prompt fix.
    """
    query = normalize(text)
    if not query:
        return False
    return any(normalize(word) in query for word in _PROBLEM_WORDS)


def _hindi_keywords(problem_keywords: list[str]) -> list[str]:
    """Only the Devanagari ones — the question gets read aloud in Hindi."""
    return [k for k in problem_keywords if _DEVANAGARI.search(k)]


# Hindi inflects the end of a word, so "धारी" and "धारियां" are the same thing
# said twice. Comparing whole words would let the specialist ask about a symptom
# the farmer has already described, which is the one thing more annoying than
# asking nothing — three characters is enough of a stem to catch it.
_STEM = 3


def _stems(text: str) -> set[str]:
    return {word[:_STEM] for word in normalize(text).split() if word}


def _novelty(keyword: str, said: set[str]) -> tuple[int, int]:
    """How much of this keyword the farmer has not already said.

    Sorts on "is it entirely new" before "how many new words", so a symptom
    that introduces a fresh idea — हल्दी — beats one that merely rephrases what
    was heard — पीले धब्बे against पीली धारियां.
    """
    words = [w for w in normalize(keyword).split() if w]
    if not words:
        return (0, 0)
    fresh = [w for w in words if w[:_STEM] not in said]
    return (int(len(fresh) == len(words)), len(fresh))


def followup_question_hi(
    symptoms: str, matches: list[dict[str, Any]], raw_keywords: list[list[str]]
) -> str | None:
    """The one question most likely to settle it.

    Prefers a symptom that belongs to the leading candidate and *not* to the
    runner-up, because that is the one whose answer separates them. Falls back
    to any unmentioned symptom of the leader when there is only one candidate.
    """
    if not matches or not raw_keywords:
        return None

    said = _stems(symptoms)
    leader = _hindi_keywords(raw_keywords[0])
    unmentioned = [k for k in leader if _novelty(k, said)[1] > 0]
    if not unmentioned:
        return None

    if len(raw_keywords) > 1:
        rival = {normalize(k) for k in raw_keywords[1]}
        discriminating = [k for k in unmentioned if normalize(k) not in rival]
        if discriminating:
            unmentioned = discriminating

    unmentioned.sort(key=lambda k: _novelty(k, said), reverse=True)

    return f"क्या फसल में {unmentioned[0]} जैसा कुछ दिख रहा है?"


def consult(symptoms: str, crop: str | None = None) -> dict[str, Any]:
    """A specialist's reading of the symptoms.

    Same ranking as `diagnose`, plus the two things a lookup will not do: hold
    back the chemical until the match is solid, and say what it still needs to
    know.
    """
    result = diagnose(symptoms, crop=crop)
    matches = result.get("matches") or []

    if not matches:
        return {
            **result,
            "confident": False,
            "ask_hi": NO_MATCH_HI,
            "needs_expert": True,
        }

    # Re-score against the source rows so the follow-up can reason about which
    # keywords were *not* said. `diagnose` returns the prose, not the keys.
    raw_keywords = _keywords_for(matches)
    top_score = score_keywords(symptoms, raw_keywords[0]) if raw_keywords else 0
    confident = top_score >= CONFIDENT_KEYWORDS

    gated = [dict(match) for match in matches]

    if confident:
        gated[0]["before_harvest_hi"] = BEFORE_HARVEST_HI
    else:
        # Organic advice and prevention stay — neither can poison anyone.
        for entry in gated:
            entry["chemical_hi"] = None
        gated[0]["why_no_chemical_hi"] = NEED_MORE_DETAIL_HI

    return {
        **result,
        "matches": gated,
        "confident": confident,
        "keywords_matched": top_score,
        "ask_hi": None
        if confident
        else followup_question_hi(symptoms, matches, raw_keywords),
        "needs_expert": False,
    }


def _keywords_for(matches: list[dict[str, Any]]) -> list[list[str]]:
    """The raw symptom keywords behind each match, in the same order.

    `diagnose` returns the prose a farmer hears, not the keys it matched on, so
    the follow-up question has to go back to the source rows to know which
    symptoms were never mentioned.
    """
    problems = load("pests")["problems"]
    by_name = {p["name_hi"]: p["symptom_keywords"] for p in problems}
    return [by_name.get(m["name_hi"], []) for m in matches]
