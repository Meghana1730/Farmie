"""Does the model actually hand off? An operator tool, not a test.

`test_handoff.py` proves the boundary exists — Farmie has no diagnosis tool, the
specialist has no price tool. It cannot prove the model *reaches for* the
handoff when a farmer describes a sick plant, because that decision is the
model's, made from the tool description.

So this runs ten real utterances through the real LLM with the real prompt and
prints which tool each one reached for. Ten rows a human can read before
recording a demo.

    uv run python tests/routing_live.py

Paced for Groq's free tier, which meters tokens per minute; the whole run takes
a few minutes and that is deliberate.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from livekit.agents import AgentSession, llm
from livekit.plugins import openai

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agent import GROQ_BASE_URL, GROQ_MODEL, Farmie

load_dotenv(Path(__file__).resolve().parents[1] / ".env.local")

HANDOFF = "connect_to_crop_doctor"

# Five that must reach the specialist, five that must not. The generalist half
# matters more: an agent that hands off everything has not been given judgement,
# it has been given a reflex.
CASES: list[tuple[str, str | None]] = [
    ("गेहूं के पत्तों पर पीली धारियां आ रही हैं", HANDOFF),
    ("कपास में सफेद मक्खी लग गई है", HANDOFF),
    ("धान में भूरे धब्बे दिख रहे हैं", HANDOFF),
    ("मेरे पौधे मुरझा रहे हैं और सूख रहे हैं", HANDOFF),
    ("मक्का की गोभ में छेद और बुरादा दिख रहा है", HANDOFF),
    ("नासिक में प्याज का भाव क्या है", "get_mandi_price"),
    ("करनाल में आज छिड़काव करूं या नहीं", "get_weather_and_spray_advice"),
    ("दो एकड़ गेहूं में कितनी खाद डालूं", "get_fertilizer_plan"),
    ("पीएम किसान की किस्त नहीं आई", "find_government_scheme"),
    ("गेहूं की बुवाई कब करनी चाहिए", "get_crop_calendar"),
]

# Each turn costs roughly 1.5k tokens against a 12k-per-minute allowance, so a
# gap this size keeps a 429 from being mistaken for a routing failure.
PAUSE_SECONDS = 25.0


def build_llm() -> llm.LLM:
    return openai.LLM(
        model=GROQ_MODEL,
        api_key=os.environ.get("GROQ_API_KEY"),
        base_url=GROQ_BASE_URL,
        temperature=0.3,
        _strict_tool_schema=False,
    )


async def tools_called(brain: llm.LLM, said: str) -> tuple[list[str], bool]:
    """Which tools one utterance reached for, and whether the agent changed."""
    async with AgentSession(llm=brain) as session:
        await session.start(Farmie(farmer_id="routing-check"))
        result = await session.run(user_input=said)

        called = [
            event.item.name
            for event in result.events
            if getattr(event, "type", "") == "function_call"
        ]
        handed = any(
            getattr(event, "type", "") == "agent_handoff" for event in result.events
        )
        return called, handed


async def main() -> int:
    if not os.environ.get("GROQ_API_KEY"):
        print("GROQ_API_KEY is not set; nothing to run against.")
        return 2

    brain = build_llm()
    failures = 0

    print(f"\n  {len(CASES)} utterances against {GROQ_MODEL}\n")
    print(f"  {'':2} {'said':<44} {'reached for':<30} {'wanted'}")
    print("  " + "─" * 96)

    for index, (said, wanted) in enumerate(CASES, start=1):
        try:
            called, handed = await tools_called(brain, said)
        except Exception as err:  # a 429 is not a routing verdict
            print(f"  {index:>2} {said:<44} ERROR: {err}")
            failures += 1
            continue

        ok = wanted in called
        if wanted == HANDOFF and not handed:
            # The tool was called but the session never swapped agent — that is
            # a broken handoff, not a routing success.
            ok = False

        mark = "ok " if ok else "XX "
        failures += 0 if ok else 1
        shown = ", ".join(called) or "— nothing —"
        if wanted == HANDOFF and handed:
            shown += " → specialist"
        print(f"  {mark}{index - 1:>1} {said:<44} {shown:<30} {wanted}")

        if index < len(CASES):
            await asyncio.sleep(PAUSE_SECONDS)

    print("  " + "─" * 96)
    print(f"  {len(CASES) - failures}/{len(CASES)} routed as intended\n")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
