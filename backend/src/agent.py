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
    escalation,
    logbook,
    mandi,
    schemes,
    subscribers,
    weather,
)
from farm import (
    crops as crops_lib,
)
from farm import (
    diagnose as diagnose_lib,
)
from farm.logbook import now_ist
from farm.text import parse_number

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
weather and spray timing, irrigation, pest/disease diagnosis, fertiliser bags,
sowing calendar, mandi price and MSP, government schemes, farm diary (save_to_farm_diary), and request_human_help.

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


class Farmie(Agent):
    """The farm & field advisor. Every tool below returns real data, not guesses."""

    def __init__(self, farmer_id: str, instructions: str = SYSTEM_PROMPT) -> None:
        super().__init__(instructions=instructions)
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
    async def diagnose_crop_problem(
        self, context: RunContext, symptoms: str, crop: str | None = None
    ) -> dict:
        """Identify a pest, disease or deficiency from symptoms the farmer describes
        (spots, yellowing, insects, wilting, holes, poor growth).

        Args:
            symptoms: What the farmer sees, in their own words.
            crop: Crop name, if they said one.
        """
        logger.info(f"diagnosis: crop={crop} symptoms={symptoms}")
        return diagnose_lib.diagnose(symptoms, crop=crop)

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
        tts=murf.TTS(
            voice=MURF_VOICE,
            locale=MURF_LOCALE,
            style="Conversational",
            tokenizer=tokenize.basic.SentenceTokenizer(min_sentence_len=2),
            text_pacing=True,
        ),
        # VAD and turn detection are used to determine when the user is speaking and when the agent should respond
        # See more at https://docs.livekit.io/agents/build/turns
        turn_detection=MultilingualModel(),
        vad=ctx.proc.userdata["vad"],
        # allow the LLM to generate a response while waiting for the end of turn
        # See more at https://docs.livekit.io/agents/build/audio/#preemptive-generation
        preemptive_generation=True,
    )

    # Inbound: the room name keeps one farmer's diary separate from another's.
    # Outbound: we created the room, so the id comes from the alert instead —
    # otherwise every outbound call would write to a brand new diary.
    farmer_id = farmer.get("farmer_id") or ctx.room.name or "default"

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
        # Greet first — a farmer should not have to guess who picked up.
        await session.say(GREETING)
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
