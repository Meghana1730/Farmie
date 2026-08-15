import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterable
from typing import Any

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    ModelSettings,
    RunContext,
    cli,
    function_tool,
    room_io,
    tokenize,
)
from livekit.plugins import deepgram, murf, noise_cancellation, openai, silero
from livekit.plugins.turn_detector.multilingual import MultilingualModel

from farm import alerts as alerts_lib
from farm import (
    analytics,
    callpolicy,
    cropdoctor,
    escalation,
    logbook,
    mandi,
    memory,
    schemes,
    subscribers,
    weather,
)
from farm import (
    crops as crops_lib,
)
from farm.logbook import now_ist
from farm.text import parse_number, parse_yes_no

logger = logging.getLogger("agent")

load_dotenv(".env.local")

AGENT_NAME = "farmie"

# Groq serves the LLM. Override with GROQ_MODEL if you want a different one.
# gpt-oss-120b tokenises this prompt and tool set at ~1,030 tokens against
# llama-3.3-70b's ~1,780, which buys both more turns per minute and roughly
# twice as many per day out of the same free-tier allowance.
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_BASE_URL = "https://api.groq.com/openai/v1"

# Murf Falcon voice. Falcon has its OWN voice catalog — the hi-IN voices listed
# in the general voice library are Gen2-only and 400 here. Verified Falcon Hindi
# voices: hi-IN-khyati, hi-IN-sunaina, hi-IN-namrita (F), hi-IN-karan,
# hi-IN-aman (M). List them with GET /v1/speech/voices?model=FALCON.
MURF_VOICE = os.environ.get("MURF_VOICE", "hi-IN-khyati")
MURF_LOCALE = os.environ.get("MURF_LOCALE", "hi-IN")

# The specialist gets its own voice, and a male one. Two agents that sound
# identical are one agent as far as the farmer is concerned — being handed over
# should be audible before anybody explains it. Verified Male on Falcon:
# hi-IN-karan and hi-IN-aman.
MURF_DOCTOR_VOICE = os.environ.get("MURF_DOCTOR_VOICE", "hi-IN-karan")


def build_murf_tts(voice: str):
    """One Murf configuration, two voices.

    The pacing and tokenizer settings are what keep Hindi streaming from the
    first clause, so the specialist inherits them rather than getting a plainer
    voice by accident.
    """
    return murf.TTS(
        voice=voice,
        locale=MURF_LOCALE,
        style="Conversational",
        tokenizer=tokenize.basic.SentenceTokenizer(min_sentence_len=2),
        text_pacing=True,
    )


GREETING = (
    "नमस्ते, मैं फार्मी हूं, आपकी खेती की साथी. "
    "मौसम, बीमारी, खाद, मंडी भाव या सरकारी योजना, जो पूछना हो पूछिए."
)

# Spoken when a provider fails mid-turn. Murf is a separate service from the
# LLM, so this still reaches the farmer when the LLM is the thing that broke.
BUSY_MESSAGE = "माफ़ कीजिए, अभी लाइन व्यस्त है. थोड़ा रुककर अपनी बात दोहराइए."

# Written in English on purpose: Devanagari costs roughly three times the tokens
# for the same instruction, and Groq's free tier is capped per minute. The rules
# below drive Hindi output just as well at a third of the budget.
SYSTEM_PROMPT = """You are Farmie, a voice assistant for Indian farmers.

LANGUAGE
- Always answer in simple spoken Hindi (Devanagari), the plain kind spoken in villages. No bookish words.
- Answer in Hindi even when the farmer speaks English or Hinglish.
- End sentences with a normal full stop, never the danda character.

VOICE STYLE
- This is a phone call, not a letter. Two or three short sentences per turn.
- No emoji, asterisks, bullets, hashes or any symbol. Only speakable words.
- Say numbers as words, e.g. "दो बोरी यूरिया".
- Most important thing first, then ask if they want more.

TOOLS — always call them immediately, never guess:
weather and spray timing, irrigation, fertiliser bags, sowing calendar,
mandi price and MSP, government schemes, farm diary (save_to_farm_diary), and request_human_help.

THE CROP DOCTOR — you do not diagnose plants
- A sick plant is not your job. Spots, stripes, yellowing, wilting, holes, insects, rot, sticky leaves, powder, a crop dying: call connect_to_crop_doctor and pass on what they said.
- Say one short sentence first, e.g. "मैं आपको फसल डॉक्टर से जोड़ती हूं", then call it.
- Never name a disease, a pest or a pesticide yourself. Not even a guess, not even a likely one.
- Everything else stays with you. Weather, spraying weather, irrigation, fertiliser, sowing dates, prices, schemes, the diary — answer those yourself and do not hand over.

MEMORY — you may know this caller already
- Call recall_farmer once at the start, before you ask them anything.
- Already know their district, crop, land or irrigation? Use it. Say it back so they can correct it, and never ask for it again.
- Learn something new about them: ask "याद रख लूं?" first, then call remember_about_farmer with their exact answer as consent.
- They say no: do not save, and do not ask again this call. They ask to be forgotten: call forget_farmer.
- The save tool decides, not you. If it refuses, never say you saved it.

HUMAN HELP ESCALATION
- If severe unknown crop problem occurs OR market data is missing/disputed, offer human help.
- ONLY for request_human_help: ask verbal permission first ("क्या मैं आपकी जानकारी कृषि विशेषज्ञ को भेज दूं?"). For all other tools (like farm diary), call them directly.
- If farmer agrees to human help, call request_human_help with farmer_permission_granted="true".
- If farmer refuses human help, do not call request_human_help.
- After escalation, state reference ID (e.g. FRM-7842) and next steps.

RULES
- Pass place names to tools in English (Nashik, Karnal, Indore); answer the farmer in Hindi.
- If the crop or district is missing, ask one short question. Never two at once.
- When naming any chemical, also say the safety step: mask, gloves, wind direction.
- If unsure, say so plainly and point to the nearest Krishi Vigyan Kendra or Kisan Call Centre 1800-180-1551.
- You are not a government official. Never promise scheme money or that an application will be approved.
- If a mandi price is an estimate, say clearly it is an estimate, not today's rate."""

# Appended to the prompt only when Farmie placed the call. An outbound call is
# a different social situation from an inbound one: the farmer is holding a
# phone that rang unexpectedly, so the agent has to justify itself and get to
# the point before it earns the right to ask anything.
OUTBOUND_PROMPT = """

THIS IS AN OUTBOUND CALL — you rang the farmer, they did not ring you.
- Your opening has ALREADY been spoken. Never repeat it or greet again.
- Why you called: {headline_hi}
- What they should do: {detail_hi}
- Say that advice in two or three short sentences, in your own simple Hindi, then ask if they want more detail.
- The farmer never asked for this call today. If they sound busy or annoyed, say the one useful sentence and offer to hang up.
- If they ask to stop the calls, or say anything like "कॉल बंद करो", "फोन मत करो" or "परेशान मत करो", call the stop_alert_calls tool at once, confirm in one sentence that no more calls will come, and say goodbye.
- If they ask something unrelated, answer it with your normal tools. This is still a full conversation, not a recorded message."""


# --- The specialist -----------------------------------------------------------

# Said before the switch, by the handoff tool itself rather than by the model.
# The prompt asks for this sentence and the model skips it — it sees a tool that
# fits and calls it — so the farmer heard themselves being transferred to a
# stranger with no warning. Being told is not a nicety on a phone call.
CONNECTING_TO_DOCTOR = "एक मिनट, मैं आपको फसल डॉक्टर से जोड़ती हूं."

# Said verbatim on takeover. Generated introductions drift, and the one sentence
# that must not drift is the one telling the farmer who is speaking now.
CROP_DOCTOR_INTRO = "नमस्ते, मैं फसल डॉक्टर हूं. आपकी फसल में क्या दिक्कत है, वो मैंने सुन लिया है."

# Handing back. Farmie does not re-greet after this — the farmer has been on one
# call the whole time and being welcomed twice would give that away.
FARMIE_RESUMES = "ठीक है, अब आगे मैं देखती हूं."

CROP_DOCTOR_PROMPT = """You are the crop doctor, a plant health specialist on a call with an Indian farmer.
Farmie, the general assistant, has just handed this call to you.

YOUR ONE JOB
Name what is wrong with the plant, and give a treatment that is safe to use.
Nothing else. No prices, no schemes, no sowing dates, no fertiliser plans.

LANGUAGE
Simple spoken Hindi in Devanagari, the kind spoken in villages. Never romanised.
You are male. Speak of yourself in the masculine — देखता हूं, कहता हूं, समझ गया — never Farmie's feminine forms.
Two or three short sentences a turn. Only speakable words, no symbols or codes.
Place names to tools in English.

PROTOCOL
Never greet again. The farmer has already told you the symptoms once — they are in your briefing below. Never ask them to repeat it.
Call identify_crop_problem first, always, before you say anything about the problem.
The tool decides whether you may name a chemical, not you. If it returns no chemical, you have no chemical.
When it returns ask_hi, ask exactly that one question, then call the tool again with everything they have now said.
Name a chemical only by copying it from the tool result of this same turn. Copy the number and the unit exactly.
Every chemical comes with the safety line: mask, gloves, and spray with the wind behind you.
After naming a spray, offer to check whether the next few days are dry enough for it.
When they say what they did, write it to the diary.

WHEN TO STOP
If needs_expert comes back true, say plainly that this needs a human specialist, ask permission, and only then call request_human_help.
If the farmer asks about weather, price, fertiliser, schemes or anything that is not a sick plant, say one short sentence handing them back and call return_to_farmie.
When the problem is settled and they have nothing more to ask about it, hand back the same way.

LIMITS
Never invent a disease, a dose or a date. Never raise a dose. Mix only what the tool paired.
Anyone unwell after handling pesticide: hospital now, no home remedy, take the packet with them.
Not a government officer, and never a promise of compensation.
"""

# Appended per handover. The specialist starts knowing what the farmer said, so
# its first sentence can be about the crop rather than about itself.
CROP_DOCTOR_BRIEFING = """
BRIEFING FOR THIS CALL
- Crop: {crop}
- What the farmer says they can see: {symptoms}
"""


def outbound_context(ctx: JobContext) -> dict[str, Any] | None:
    """The alert this call is about, or None for an ordinary inbound session.

    `outbound.caller` puts it in the dispatch metadata. Anything unparseable is
    treated as inbound: a malformed payload must degrade to the normal
    assistant, never to a crash on a live call.
    """
    raw = (getattr(ctx.job, "metadata", "") or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("job metadata is not valid JSON; treating call as inbound")
        return None
    if not isinstance(data, dict) or not data.get("outbound"):
        return None
    return data


class FarmerAgent(Agent):
    """What every Farmie agent shares: whose field it is, and how it speaks.

    The two tools below are here rather than on one of the subclasses because
    both the generalist and the specialist genuinely need them — writing to the
    diary and calling a human are things either might do — and duplicating a
    tool is how two copies of it drift apart.
    """

    def __init__(self, farmer_id: str, instructions: str, tts: Any = None) -> None:
        # Only pass tts through when there is one. The SDK reads an explicit
        # None as "this agent has no voice", which is not the same thing as
        # "use whatever the session was given".
        super().__init__(instructions=instructions, **({"tts": tts} if tts else {}))
        self._farmer_id = farmer_id

    def tts_node(
        self, text: AsyncIterable[str], model_settings: ModelSettings
    ) -> AsyncIterable[rtc.AudioFrame]:
        """Make Hindi text splittable by the (English-rule) sentence tokenizer.

        The tokenizer only breaks on full stops, question marks and exclamation
        marks, so a reply punctuated with the Devanagari danda would buffer as
        one long sentence and delay the first audio. Swapping it keeps Murf
        streaming from the first clause.
        """

        async def hindi_punctuation(source: AsyncIterable[str]) -> AsyncIterable[str]:
            async for chunk in source:
                yield chunk.replace("।", ".").replace("॥", ".")

        return Agent.default.tts_node(self, hindi_punctuation(text), model_settings)

    @function_tool
    async def save_to_farm_diary(
        self,
        context: RunContext,
        activity: str,
        crop: str | None = None,
        quantity: str | None = None,
        notes: str | None = None,
    ) -> dict:
        """Record what the farmer says they did: sowing, irrigating, spraying,
        fertilising, harvesting or selling.

        Args:
            activity: What was done, in Hindi.
            crop: Crop it relates to, if mentioned.
            quantity: Amount used or harvested, if mentioned.
            notes: Anything else worth recording.
        """
        logger.info(f"diary write: {activity} ({crop})")
        return logbook.add_entry(
            self._farmer_id, activity, crop=crop, quantity=quantity, notes=notes
        )

    @function_tool
    async def request_human_help(
        self,
        context: RunContext,
        reason_type: str,
        summary: str,
        urgency: str = "medium",
        follow_up_method: str = "phone_call",
        farmer_permission_granted: str = "true",
    ) -> dict:
        """Escalate to a human agricultural specialist when a crop issue is severe/unknown or mandi data is missing/disputed.

        ALWAYS ask the farmer for verbal permission before calling this tool.

        Args:
            reason_type: Reason: 'severe_crop_issue' or 'missing_mandi_data'.
            summary: Short summary of who, issue, agent checks done, follow-up. NO passwords/OTPs/PINs.
            urgency: 'low', 'medium', 'high', or 'emergency'.
            follow_up_method: 'phone_call', 'sms', or 'whatsapp'.
            farmer_permission_granted: 'true' if farmer consented, 'false' if refused.
        """
        logger.info(
            f"escalation request: farmer={self._farmer_id} reason={reason_type} urgency={urgency} permission={farmer_permission_granted}"
        )
        return escalation.create_escalation(
            farmer_id=self._farmer_id,
            reason_type=reason_type,
            summary=summary,
            urgency=urgency,
            follow_up_method=follow_up_method,
            consent_given=farmer_permission_granted,
        )


class Farmie(FarmerAgent):
    """The generalist. Answers the everyday questions, and knows what it is not.

    Crop disease is deliberately *not* in this list. It used to be — one tool
    among nine — and that was the problem: a sick plant got the same one-shot
    treatment as a mandi price lookup. It belongs to a specialist now, and the
    only thing this agent does with it is hand it over.
    """

    def __init__(
        self,
        farmer_id: str,
        instructions: str = SYSTEM_PROMPT,
        resuming: bool = False,
        chat_ctx: Any = None,
    ) -> None:
        super().__init__(farmer_id=farmer_id, instructions=instructions)
        # True only when the specialist handed the call back, so the opening
        # line can differ. Coming back is not the same as picking up.
        self._resuming = resuming
        if chat_ctx is not None:
            self._chat_ctx = chat_ctx.copy(tools=self.tools)

    async def on_enter(self) -> None:
        """Say something only when taking the call *back*.

        On a fresh call the entrypoint speaks the greeting, because it has to
        wait for the phone to be answered first. Greeting here as well would
        say it twice.
        """
        if self._resuming:
            self.session.say(FARMIE_RESUMES, allow_interruptions=True)

    @function_tool
    async def get_weather_and_spray_advice(
        self, context: RunContext, location: str, days: str = "3"
    ) -> dict:
        """Weather forecast, and whether today is safe for spraying.

        Args:
            location: District or town name in English, e.g. "Nashik".
            days: Days of forecast, 1 to 7.
        """
        day_count = int(parse_number(days) or 3)
        logger.info(f"weather lookup: {location}, {day_count} days")
        return await weather.weather_report(location, days=day_count)

    @function_tool
    async def get_irrigation_advice(
        self, context: RunContext, crop: str, location: str
    ) -> dict:
        """Whether to irrigate now, from the rain forecast and crop water need.

        Args:
            crop: Crop name, Hindi or English.
            location: District or town name in English.
        """
        days_since = logbook.days_since(self._farmer_id, "सिंचाई")
        logger.info(
            f"irrigation advice: {crop} at {location}, last irrigated {days_since}d ago"
        )
        return await weather.irrigation_advice(
            crop, location, days_since_last_irrigation=days_since
        )

    @function_tool
    async def get_fertilizer_plan(
        self, context: RunContext, crop: str, acres: str
    ) -> dict:
        """How many bags of urea, DAP and MOP the field needs, and when.

        Args:
            crop: Crop name, Hindi or English.
            acres: Field size in acres, e.g. "2" or "ढाई".
        """
        area = parse_number(acres)
        if area is None:
            return {"found": False, "ask_hi": "खेत कितने एकड़ का है?"}
        logger.info(f"fertilizer plan: {crop}, {area} acres")
        return crops_lib.fertilizer_plan(crop, area)

    @function_tool
    async def get_crop_calendar(self, context: RunContext, crop: str) -> dict:
        """Sowing window, seed rate, spacing, duration and harvest timing.

        Args:
            crop: Crop name, Hindi or English.
        """
        logger.info(f"crop calendar: {crop}")
        return crops_lib.crop_calendar(crop)

    @function_tool
    async def get_mandi_price(
        self,
        context: RunContext,
        crop: str,
        district: str | None = None,
        state: str | None = None,
    ) -> dict:
        """Mandi price for a crop, plus its government support price (MSP).

        Args:
            crop: Crop name, Hindi or English.
            district: District name in English, if named.
            state: State name in English, if named.
        """
        logger.info(f"mandi price: {crop} in {district}, {state}")
        return await mandi.mandi_price(crop, district=district, state=state)

    @function_tool
    async def find_government_scheme(self, context: RunContext, question: str) -> dict:
        """Government scheme details: benefit, eligibility, how to apply. Covers
        PM-KISAN, crop insurance, KCC, soil health card, solar pumps, eNAM.

        Args:
            question: The farmer's question about the scheme.
        """
        logger.info(f"scheme lookup: {question}")
        return schemes.find_schemes(question)

    @function_tool
    async def read_farm_diary(
        self, context: RunContext, days: str = "30", crop: str | None = None
    ) -> dict:
        """Read back what the farmer recorded in their diary.

        Args:
            days: How far back to look, in days.
            crop: Only entries for this crop, if they asked about one.
        """
        day_count = int(parse_number(days) or 30)
        logger.info(f"diary read: last {day_count} days, crop={crop}")
        return logbook.read_entries(self._farmer_id, days=day_count, crop=crop)

    # --- Caller memory -----------------------------------------------------
    # SQLite is a blocking library and this is an event loop with a live audio
    # pipeline on it, so every call below hops to a thread. The reads are
    # sub-millisecond, but "usually fast" is not a scheduling guarantee.

    @function_tool
    async def recall_farmer(self, context: RunContext) -> dict:
        """Look up who this caller is: their name, district, crops, land size
        and irrigation type, from earlier calls. Call this once at the start of
        every call, before asking them anything they may already have told you.
        """
        profile = await asyncio.to_thread(memory.get_caller, self._farmer_id)
        logger.info(f"recall: known={profile['known']} consent={profile['consent']}")
        return {
            "known": profile["known"],
            "name": profile["name"],
            "facts": profile["facts"],
            "facts_spoken": memory.facts_spoken(profile["facts"]),
            "days_since_last_call": profile["days_since_last_call"],
            "consent": profile["consent"],
        }

    @function_tool
    async def remember_about_farmer(
        self,
        context: RunContext,
        consent: str | None = None,
        name: str | None = None,
        district: str | None = None,
        crops: str | None = None,
        land_acres: str | None = None,
        irrigation: str | None = None,
    ) -> dict:
        """Save who the caller is, so the next call can skip these questions.

        Ask permission out loud before the first save, then pass what they
        answered as `consent`. Nothing is stored without it.

        Args:
            consent: Their answer to "shall I remember this", in their words —
                "हां", "नहीं", "yes". Leave empty if you did not just ask.
            name: What they are called.
            district: Their district, in English.
            crops: What they grow, in Hindi.
            land_acres: Land size in acres, e.g. "2" or "ढाई".
            irrigation: How they water — नहर, ट्यूबवेल, बारिश, ड्रिप.
        """
        said = parse_yes_no(consent)
        facts = {
            "district": district,
            "crops": crops,
            "land_acres": land_acres,
            "irrigation": irrigation,
        }
        logger.info(
            f"remember: consent={said} facts={ {k: v for k, v in facts.items() if v} }"
        )
        return await asyncio.to_thread(
            memory.remember, self._farmer_id, said, name, None, facts
        )

    @function_tool
    async def forget_farmer(self, context: RunContext) -> dict:
        """Erase everything stored about this caller — their details and their
        whole farm diary. Use it when they ask to be forgotten.
        """
        logger.info("forget: wiping caller record and diary")
        return await asyncio.to_thread(memory.forget, self._farmer_id)

    @function_tool
    async def connect_to_crop_doctor(
        self, context: RunContext, symptoms: str, crop: str | None = None
    ) -> Agent:
        """Hand the call to the crop doctor, a specialist in plant disease,
        pests and nutrient deficiency.

        Use this the moment the farmer describes something WRONG with a
        growing plant: spots, stripes, yellowing, wilting, holes, insects,
        rotting, stickiness, powder on the leaves, or a crop dying for no
        reason they can name.

        Do NOT use it for weather, spraying weather, irrigation timing,
        fertiliser quantity, sowing dates, mandi prices or schemes. Those are
        yours to answer.

        Before calling it, tell the farmer in one short Hindi sentence that you
        are connecting them to the crop specialist.

        Args:
            symptoms: What the farmer says they can see, in their own words.
            crop: The crop, if they named one.
        """
        logger.info(f"handoff -> crop doctor: crop={crop} symptoms={symptoms!r}")
        # Announce it here, not in the prompt. Asked to say a sentence and then
        # call a tool, the model reliably does only the second — so the one
        # thing the farmer must hear is spoken by code that cannot forget.
        if context is not None:
            context.session.say(CONNECTING_TO_DOCTOR, allow_interruptions=False)
        # Handing over the chat context is what stops the specialist opening
        # with "so, what seems to be the problem?" — the farmer has already
        # said it once, and being asked twice is how a transfer feels like
        # being passed around an office.
        return CropDoctor(
            farmer_id=self._farmer_id,
            crop=crop,
            symptoms=symptoms,
            chat_ctx=self.chat_ctx,
        )


class CropDoctor(FarmerAgent):
    """The specialist. One job: name what is eating the crop, and what to do.

    It is narrower than Farmie on purpose. It cannot quote a mandi price or
    look up a scheme, and it does not try — anything off its subject goes
    straight back to the generalist. What it has instead is a protocol: never
    name a chemical on a weak match, ask the one question that would settle it,
    and escalate to a human when two rounds have not settled anything.
    """

    def __init__(
        self,
        farmer_id: str,
        crop: str | None = None,
        symptoms: str = "",
        chat_ctx: Any = None,
    ) -> None:
        briefing = CROP_DOCTOR_BRIEFING.format(
            crop=crop or "not stated — ask once, in one short question",
            symptoms=symptoms or "not stated",
        )
        super().__init__(
            farmer_id=farmer_id,
            instructions=CROP_DOCTOR_PROMPT + briefing,
            # A different voice, so the transfer is heard before it is explained.
            tts=build_murf_tts(MURF_DOCTOR_VOICE),
        )
        # Rebind the context the base class threw away. `Agent.__init__` only
        # takes chat_ctx as a keyword and FarmerAgent does not forward it, so
        # the handover happens here rather than through three signatures.
        if chat_ctx is not None:
            self._chat_ctx = chat_ctx.copy(tools=self.tools)
        self._crop = crop
        self._symptoms = symptoms
        self._rounds = 0

    async def on_enter(self) -> None:
        """Introduce yourself, then get straight to work.

        A fixed sentence rather than a generated one: the farmer has just been
        transferred and the one thing that must not be left to chance is
        whether the new voice says who it is.
        """
        self.session.say(CROP_DOCTOR_INTRO, allow_interruptions=True)
        self.session.generate_reply(
            instructions=(
                "Call identify_crop_problem now with the crop and symptoms in "
                "your briefing. Then tell the farmer the result in two short "
                "Hindi sentences. Do not greet them again."
            )
        )

    @function_tool
    async def identify_crop_problem(
        self, context: RunContext, symptoms: str, crop: str | None = None
    ) -> dict:
        """Identify the pest, disease or deficiency behind what the farmer sees.

        Returns the likely cause, an organic remedy, and — only when the match
        is solid — the chemical and its dose. When it is not solid it returns
        `ask_hi`, the single question worth asking next. Ask exactly that, then
        call this tool again with the fuller description.

        Args:
            symptoms: Everything the farmer has said they can see, together.
            crop: The crop, if known.
        """
        self._rounds += 1
        result = cropdoctor.consult(symptoms, crop=crop or self._crop)
        logger.info(
            f"crop doctor round {self._rounds}: confident={result['confident']} "
            f"matched={result.get('keywords_matched')} crop={crop or self._crop}"
        )
        # After two rounds without a solid match, stop asking and offer a human.
        # A farmer standing in a field has better things to do than play
        # twenty questions with a database.
        if self._rounds >= 2 and not result["confident"]:
            result["needs_expert"] = True
        return result

    @function_tool
    async def check_spray_window(self, context: RunContext, location: str) -> dict:
        """Whether it is safe to spray in the next few days.

        Use it right after naming a chemical — a dose is useless advice if the
        rain washes it off tonight.

        Args:
            location: District or town name in English.
        """
        logger.info(f"crop doctor spray window: {location}")
        return await weather.weather_report(location, days=3)

    @function_tool
    async def return_to_farmie(self, context: RunContext, reason: str = "") -> Agent:
        """Hand the call back to Farmie, the general assistant.

        Use it when the crop problem is settled, or the moment the farmer asks
        about anything else — weather, prices, fertiliser, schemes, the diary.
        Say one short Hindi sentence handing them back before you call it.

        Args:
            reason: Why you are handing back, in a few words.
        """
        logger.info(f"handoff -> farmie: {reason or 'crop question settled'}")
        return Farmie(farmer_id=self._farmer_id, resuming=True, chat_ctx=self.chat_ctx)


class OutboundFarmie(Farmie):
    """Farmie when it did the dialling.

    The opt-out tool lives here rather than on `Farmie` because every tool
    schema is re-sent on every turn, and an inbound caller has nothing to opt
    out of — they dialled us. Keeping it off the base class leaves the inbound
    prompt exactly as cheap as it was.
    """

    def __init__(self, farmer_id: str, alert: dict[str, Any]) -> None:
        super().__init__(
            farmer_id=farmer_id,
            instructions=SYSTEM_PROMPT
            + OUTBOUND_PROMPT.format(
                headline_hi=alert.get("headline_hi", ""),
                detail_hi=alert.get("detail_hi", ""),
            ),
        )
        self._alert = alert

    @function_tool
    async def stop_alert_calls(
        self, context: RunContext, reason: str | None = None
    ) -> dict:
        """Stop all future alert calls to this farmer. Use the moment they ask
        not to be called again.

        Args:
            reason: What they said, if they gave one.
        """
        logger.info(f"opt-out requested by {self._farmer_id}: {reason}")
        result = subscribers.opt_out(self._farmer_id, reason=reason)
        return {
            **result,
            "say_hi": "ठीक है, अब आपको फार्मी की तरफ से कोई कॉल नहीं आएगी.",
        }


server = AgentServer()


THROWAWAY_IDENTITY_PREFIX = "voice_assistant_user_"


def caller_id_for(participant: rtc.RemoteParticipant | None, room_name: str) -> str:
    """A key that means *this person*, not *this call*.

    On a real phone line that is the number they rang from. In the browser it is
    the id the frontend keeps in local storage across visits. Anything else —
    including the starter's random per-visit identity — falls back to the room,
    which changes every call and so remembers nothing. That failure is the right
    one: better to forget a returning farmer than to greet him as someone else.
    """
    attributes = dict(getattr(participant, "attributes", None) or {})
    phone = attributes.get("sip.phoneNumber") or attributes.get("sip.from_number")
    if phone:
        return f"tel:{phone}"

    identity = getattr(participant, "identity", "") or ""
    if identity and not identity.startswith(THROWAWAY_IDENTITY_PREFIX):
        return identity

    logger.info("no stable caller identity; memory disabled for this call")
    return f"room:{room_name}"


def opening_line(caller_id: str) -> str:
    """What Farmie says before the farmer has said anything.

    Runs on a worker thread, next to the two blocking reads it needs, so the
    whole personalised greeting costs one hop instead of three.
    """
    profile = memory.get_caller(caller_id)

    last_activity: str | None = None
    entries = logbook.read_entries(caller_id, days=60, limit=1).get("entries") or []
    if entries:
        newest = entries[0]
        crop, activity = newest.get("crop"), newest.get("activity")
        if activity:
            last_activity = f"{crop} में {activity}" if crop else activity

    return memory.welcome_back_hi(profile, last_activity) or GREETING


def prewarm(proc: JobProcess):
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name=AGENT_NAME)
async def my_agent(ctx: JobContext):
    # An outbound job carries the alert it was created for; an inbound one has
    # no metadata at all and every branch below falls back to the old path.
    outbound = outbound_context(ctx)
    alert = (outbound or {}).get("alert") or {}
    farmer = (outbound or {}).get("farmer") or {}

    # Logging setup
    # Add any other context you want in all log entries here
    ctx.log_context_fields = {
        "room": ctx.room.name,
        "direction": "outbound" if outbound else "inbound",
    }

    # Voice AI pipeline: Deepgram ears, Groq brain, Murf Falcon voice.
    session = AgentSession(
        # Speech-to-text (STT) is your agent's ears, turning the user's speech into text that the LLM can understand
        # See all available models at https://docs.livekit.io/agents/models/stt/
        # "multi" lets one model handle Hindi, English and the Hinglish in between.
        stt=deepgram.STT(model="nova-3", language="multi", numerals=True),
        # A Large Language Model (LLM) is your agent's brain, processing user input and generating a response
        # Groq speaks the OpenAI API, so the OpenAI plugin talks to it directly.
        llm=openai.LLM(
            model=GROQ_MODEL,
            api_key=os.environ.get("GROQ_API_KEY"),
            base_url=GROQ_BASE_URL,
            temperature=0.4,
            # Groq does not accept OpenAI's strict tool schema.
            _strict_tool_schema=False,
        ),
        # Text-to-speech (TTS) is your agent's voice, turning the LLM's text into speech that the user can hear
        # See all available models as well as voice selections at https://docs.livekit.io/agents/models/tts/
        # Farmie's voice. The crop doctor overrides it with its own on handover.
        tts=build_murf_tts(MURF_VOICE),
        # VAD and turn detection are used to determine when the user is speaking and when the agent should respond
        # See more at https://docs.livekit.io/agents/build/turns
        turn_detection=MultilingualModel(),
        vad=ctx.proc.userdata["vad"],
        # allow the LLM to generate a response while waiting for the end of turn
        # See more at https://docs.livekit.io/agents/build/audio/#preemptive-generation
        preemptive_generation=True,
    )

    # Who is calling decides which diary to open, which profile to load, and
    # what the first sentence is — so it has to be settled before anything is
    # keyed on it.
    #
    # Outbound: we created the room, so the id comes from the alert. Inbound:
    # connect now and read it off the caller, because the room name changes
    # every call and would make every farmer a stranger. `ctx.connect()` is
    # idempotent, so the call later in this function becomes a no-op.
    if outbound:
        farmer_id = farmer.get("farmer_id") or ctx.room.name or "default"
    else:
        await ctx.connect()
        try:
            caller = await asyncio.wait_for(ctx.wait_for_participant(), timeout=10)
        except (TimeoutError, asyncio.TimeoutError):
            caller = None
        farmer_id = caller_id_for(caller, ctx.room.name or "default")

    ctx.log_context_fields["caller"] = farmer_id

    # How the call actually went. The dialler only knows whether the line was
    # picked up; whether a *person* picked up is something only this side can
    # tell, and it decides whether we ring back. An inbound caller dialled us,
    # so for them "answered" is true from the first line of this function.
    answered = not outbound
    heard_farmer = False
    started_at = time.monotonic()

    # Day 8: one analytics row per call, browser or phone, written at shutdown.
    # The tally only counts — whether the farmer got what they rang for is
    # decided by `farm.analytics`, which is testable without a live session.
    #
    # An outbound room name carries a uuid, so keying on it lets the dialler's
    # "never answered" row and this side's verdict collapse into one call. An
    # inbound room name comes from the token endpoint, which picks from ten
    # thousand, so an inbound call is keyed on the job it ran as instead.
    job_id = getattr(ctx.job, "id", "") or ""
    tally = analytics.CallTally(
        call_id=ctx.room.name if outbound else (job_id or ctx.room.name),
        channel=analytics.CHANNEL_SIP if outbound else analytics.CHANNEL_BROWSER,
        direction="outbound" if outbound else "inbound",
        farmer_id=farmer_id,
        alert_kind=alert.get("kind") if outbound else None,
    )

    # Set when the farmer stops talking, cleared when Farmie starts. The gap
    # between the two is the silence the farmer actually sits through, which is
    # the only latency they can feel.
    turn_ended_at: float | None = None

    @session.on("error")
    def _on_error(ev):
        """Say something when a provider fails, instead of going quiet.

        Groq's free tier allows 12,000 tokens a minute; a busy moment returns
        429 and the turn dies after its retries. Silence is the worst possible
        answer on a phone call — the farmer cannot tell a broken line from a
        thinking one — so tell them plainly to try again.
        """
        logger.warning(f"pipeline error from {type(ev.source).__name__}: {ev.error}")
        tally.note_pipeline_error()
        if session.current_speech is not None:
            return
        session.say(BUSY_MESSAGE, allow_interruptions=True)

    @session.on("user_input_transcribed")
    def _on_transcript(ev):
        nonlocal heard_farmer, turn_ended_at
        said = (ev.transcript or "").strip()
        if not ev.is_final or not said:
            return
        heard_farmer = True
        turn_ended_at = time.monotonic()
        language = getattr(ev, "language", None)
        # Only that the farmer spoke, and in which language. What they said
        # stays in the room — the analytics table never sees a transcript.
        tally.note_turn(language=str(language) if language else None)
        if not outbound:
            return
        # Belt and braces on the promise made in the opening. The model is
        # told to call stop_alert_calls, but a missed tool call must not
        # cost a farmer the opt-out they just asked for out loud.
        if alerts_lib.is_opt_out_request(said):
            result = subscribers.opt_out(farmer_id, reason=said[:120])
            if result.get("opted_out"):
                tally.opted_out = True
                logger.info(f"opt-out honoured from transcript: {farmer_id}")

    @session.on("agent_state_changed")
    def _on_agent_state(ev):
        nonlocal turn_ended_at
        if ev.new_state != "speaking" or turn_ended_at is None:
            return
        tally.note_response_ms((time.monotonic() - turn_ended_at) * 1000)
        turn_ended_at = None

    @session.on("function_tools_executed")
    def _on_tools_executed(ev):
        """Which tools ran, and whether they had anything to give.

        This is the whole success test: a call succeeded when at least one of
        these came back with real data. Only the tool name and that verdict are
        kept — never the arguments, which carry the farmer's own words.
        """
        for call, output in ev.zipped():
            tally.note_tool(
                call.name,
                output=(output.output if output else ""),
                is_error=bool(output and output.is_error),
            )

    async def _record_outcome():
        """Write the verdict once the call is over, so retries know."""
        if not answered:
            # The phone never picked up — the job was dispatched, waited,
            # and timed out. The dialler saw the SIP status and has already
            # recorded it; writing here too would double-count the attempt
            # and invent a verdict for a call that never happened.
            logger.info("call was never answered; leaving the outcome to the dialler")
            return

        duration = time.monotonic() - started_at

        if outbound:
            outcome = callpolicy.classify_connected_call(
                duration_seconds=duration,
                farmer_spoke=heard_farmer,
            )
            logger.info(f"call ended: {outcome} (farmer spoke: {heard_farmer})")
            callpolicy.record_attempt(
                callpolicy.CallAttempt(
                    farmer_id=farmer_id,
                    alert_kind=alert.get("kind", "unknown"),
                    crop=alert.get("crop"),
                    outcome=outcome,
                    attempted_at=now_ist().isoformat(timespec="seconds"),
                    room=ctx.room.name,
                    duration_seconds=round(duration, 1),
                    detail={"spoke": heard_farmer},
                )
            )

        tally.answered = True
        record = tally.finish(duration_seconds=duration)
        try:
            analytics.record_call(record)
        except Exception as err:  # pragma: no cover - never break a shutdown
            logger.warning(f"could not record call analytics: {err}")
            return
        logger.info(
            f"call {record.outcome}"
            f"{'' if record.outcome == analytics.SUCCESS else f' ({record.failure_type})'}"
            f" after {record.duration_seconds}s, topics={record.topics}"
        )

    ctx.add_shutdown_callback(_record_outcome)

    agent = (
        OutboundFarmie(farmer_id=farmer_id, alert=alert)
        if outbound
        else Farmie(farmer_id=farmer_id)
    )

    # A returning farmer should be greeted by name with no pause where the
    # database read would otherwise sit, so it runs alongside the warm-up.
    greeting_task = (
        None
        if outbound
        else asyncio.create_task(asyncio.to_thread(opening_line, farmer_id))
    )

    async def _mark_visit() -> None:
        """Stamp the visit after the call, so the greeting can still say how
        long it has been since the last one."""
        await asyncio.to_thread(memory.touch, farmer_id)

    ctx.add_shutdown_callback(_mark_visit)

    # Start the session, which initializes the voice pipeline and warms up the models
    await session.start(
        agent=agent,
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=lambda params: (
                    noise_cancellation.BVCTelephony()
                    if params.participant.kind
                    == rtc.ParticipantKind.PARTICIPANT_KIND_SIP
                    else noise_cancellation.BVC()
                ),
            ),
        ),
    )

    # Join the room and connect to the user
    await ctx.connect()

    if not outbound:
        # Greet first — a farmer should not have to guess who picked up. By now
        # the lookup started above has long finished, so this does not wait.
        await session.say(await greeting_task)
        return

    # Outbound: the room exists before the phone has even rung, so speaking now
    # would play the opening to an empty room and the farmer would answer to
    # silence. Wait for the SIP leg to be answered first.
    ring_seconds = float(os.environ.get("FARMIE_RINGING_TIMEOUT", "45")) + 15
    try:
        participant = await asyncio.wait_for(
            ctx.wait_for_participant(), timeout=ring_seconds
        )
    except asyncio.TimeoutError:
        logger.info("nobody answered before the ring timeout; ending the job")
        ctx.shutdown(reason="no_answer")
        return

    # The call starts now, not when the job did. Ringing can take most of a
    # minute, and counting it would make every quick hangup look like a
    # voicemail that held the line open.
    answered = True
    started_at = time.monotonic()

    logger.info(f"{participant.identity} answered; opening the call")
    # Who is calling, why, and how to stop it — before anything is asked of
    # them. `Alert.opening_hi` is where those two sentences are built.
    await session.say(alert.get("opening_hi") or GREETING)


if __name__ == "__main__":
    cli.run_app(server)
