---
title: Your system prompt is not a guardrail
published: false
description: I spent ten days building a Hindi voice agent for Indian farmers. Every rule that actually mattered started in the system prompt, failed at least once, and ended up in Python.
tags: ai, python, tutorial, webdev
cover_image:
---

*Ten days building a Hindi voice agent for Indian farmers — and the four rules that had to move out of the prompt and into the code.*

I spent ten days building **Farmie (फार्मी)** — a voice assistant an Indian farmer can ring, speak to in Hindi, and get a straight answer from. Is today safe for spraying. What are these yellow stripes on the wheat. How many bags of urea for two acres. Why has the PM-KISAN instalment not arrived.

This was the Farm & Field track of Murf AI's *10 Days of Voice Agents — #VoiceForBharat*. The code is public and the honest version is below: what worked, what broke, and the one lesson that kept repeating until I stopped arguing with it.

That lesson is the title. Every rule that actually mattered started life as a line in a system prompt, failed at least once, and ended up in Python. All four are below, with the code.

---

## The problem, and who has it

India has around 100 million farm households. Holdings are small, margins thin, and the most useful thing of all — timely, specific agronomic advice — is the hardest to get. The Kisan Call Centre exists and is genuinely good, but it is one number for a very large country.

Meanwhile the farmer already has a phone, and already knows the one interface that needs no literacy at all: talking.

Voice isn't a nice-to-have for this user. It's the whole point:

- **Reading is optional.** Rural literacy is uneven, and agricultural vocabulary is technical even for confident readers.
- **Hands are busy.** This is a person standing in a field, usually holding something.
- **Typing Devanagari is miserable.** Ask anyone who has tried on a budget Android keyboard.
- **The question is conversational.** "What are these spots?" isn't a search query. It's the opening of a diagnosis, and diagnosis is a back-and-forth.

---

## What it actually does

| The farmer says | Farmie does |
| --- | --- |
| आज छिड़काव करूं या नहीं? | Live forecast → rain chance and wind, names the next safe day |
| गेहूं के पत्तों पर पीली धारियां हैं | Hands to the crop specialist, which diagnoses पीला रतुआ |
| दो एकड़ गेहूं में कितनी खाद? | N-P-K → **bags** of urea, DAP and MOP, split across the season |
| प्याज का भाव क्या है? | Mandi price + MSP, and whether to sell now or hold |
| पीएम किसान की किस्त नहीं आई | Scheme details, eligibility, why an instalment stalls |
| आज मैंने सिंचाई कर दी | Writes it to the farm diary, and uses it in later advice |

Every number in every answer comes from a lookup. None of it comes from the model's memory. That single constraint drove most of the design.

---

## How the system works

Four moving parts, which is true of every voice agent regardless of what it does:

```text
        farmer speaks (Hindi / Hinglish)
                    |
                    v
        +---------------------------+
        |  Deepgram nova-3          |   language="multi"
        +---------------------------+
                    | text
                    v
        +---------------------------+       +------------------------+
        |  Groq  gpt-oss-120b       | <---> |  Farm tools            |
        |                           |       |  weather . crops       |
        +---------------------------+       |  mandi . schemes       |
              |            ^                |  diary . analytics     |
     sick     |            | back when      +------------------------+
     plant    v            | done
        +---------------------------+
        |  Crop Doctor (specialist) |
        +---------------------------+
                    | Hindi reply
                    v
        +---------------------------+
        |  Murf Falcon              |   hi-IN-khyati / hi-IN-karan
        +---------------------------+
                    | audio
                    v
        +---------------------------+
        |  LiveKit (WebRTC)         | ---> farmer hears
        +---------------------------+
```

- **Ears — Deepgram nova-3** with `language="multi"`, not `"hi"`. Farmers speak Hinglish: *"मेरे दो acre wheat में कितनी bag urea?"* is one sentence in one breath, and `multi` handles it where a single-language model stumbles.
- **Brain — Groq, `openai/gpt-oss-120b`.** Chosen on token economics, not vibes: it tokenises this prompt and tool set at roughly 1,030 tokens against llama-3.3-70b's ~1,780. On a free tier metered per minute, that's nearly twice the conversation.
- **Voice — Murf Falcon**, `hi-IN-khyati` for Farmie and `hi-IN-karan` for the specialist.
- **Transport — LiveKit Agents 1.4**, which handles WebRTC, turn detection and interruptions I'd otherwise have spent the ten days on.

Around that sit thirteen domain modules — weather, crops, diagnosis, mandi prices, schemes, the diary, caller memory, analytics, escalation, outbound calling — **none of which import LiveKit**. That separation is the single best structural decision I made, and it's why 249 of the tests run in nine seconds with no network and no microphone.

---

## Four rules that moved from the prompt into the code

A system prompt is a *request* you make of a model. It usually works. "Usually" is fine for a chatbot and not fine for advice that ends with someone spraying a chemical on a standing crop.

### 1. Never name a pesticide off a guess

> prompt → **diagnosis layer**

The prompt said so. The model complied — right up until a farmer described one vague symptom, the lookup returned a match on a single keyword, and the model dutifully read out the chemical attached to it.

One keyword is a coincidence. So the gate moved into the data layer:

```python
CONFIDENT_KEYWORDS = 2

confident = top_score >= CONFIDENT_KEYWORDS
if not confident:
    for entry in gated:
        entry["chemical_hi"] = None       # the model never receives it
    gated[0]["why_no_chemical_hi"] = NEED_MORE_DETAIL_HI
```

The model can't say the chemical name, because the chemical name isn't in its context. The organic remedy is never withheld — neem can't poison anybody, so caution there costs the farmer nothing.

### 2. Ask before you remember anything

> prompt → **storage layer**

Day 4 added a caller memory — name, district, crops, land size, irrigation type, in SQLite — so a second call opens with *"नमस्ते रमेश जी"* instead of the same four questions.

```python
allowed = consent is True or (consent is None and stored["consent"] == "granted")
if not allowed:
    return {"saved": False, "need_consent": True, "ask_hi": ASK_CONSENT_HI}
```

A caller who was never asked leaves **no row at all** — not an empty one, not a timestamp. A refusal is stored as hard as a consent: it deletes whatever was there and blocks later writes until they change their mind.

Reading consent off speech has its own trap. `parse_yes_no` tests the negatives **first**, because *जी नहीं* contains a perfectly good yes.

### 3. What counts as a successful call

> the model's opinion → **tool outcomes**

Day 8 added analytics. The tempting design is to ask the model how the call went. The model is the least reliable witness available — it was a participant.

```python
def classify(*, answered, farmer_spoke, delivered, empty_results,
             tool_errors, pipeline_errors, declined, opted_out, duration_seconds):
    if delivered > 0:
        return SUCCESS, None
    if not answered:          return FAILED, FAIL_NO_ANSWER
    if not farmer_spoke:      return FAILED, FAIL_NO_SPEECH
    if declined or opted_out: return FAILED, FAIL_USER_DECLINED
    ...
```

A call succeeded if at least one tool returned real data to the farmer. Everything else is a failure **with a reason attached** — nobody spoke, hung up before asking, no answerable question, data not available, provider error, farmer declined. "68% success" means nothing without the other 32%.

The dashboard holds no transcripts, no phone numbers, no names. A caller is a salted reference like `F-9C3A`, and the only record of what was discussed is which tool answered. A test asserts the exact set of columns, so a new field carrying something private can't slip in unnoticed.

### 4. Tell the farmer before you transfer them

> prompt → **the handoff tool**

Day 9 split the agent in two. Farmie is the generalist; a **crop doctor** handles sick plants. I removed the diagnosis tool from Farmie entirely — it can't answer a crop problem, only hand it over.

The prompt said: *say one short sentence, then call the handoff tool.* I traced a real call:

```text
tool     connect_to_crop_doctor
HANDOFF  Farmie -> CropDoctor
SPEAKS   नमस्ते, मैं फसल डॉक्टर हूं...
```

No sentence. Offered a tool that fits, the model called the tool and skipped the talking. The farmer heard themselves handed to a stranger with no warning.

```python
if context is not None:
    context.session.say(CONNECTING_TO_DOCTOR, allow_interruptions=False)
return CropDoctor(farmer_id=self._farmer_id, crop=crop,
                  symptoms=symptoms, chat_ctx=self.chat_ctx)
```

Now the trace reads:

```text
tool     connect_to_crop_doctor
SPEAKS   एक मिनट, मैं आपको फसल डॉक्टर से जोड़ती हूं.
HANDOFF  Farmie -> CropDoctor
SPEAKS   नमस्ते, मैं फसल डॉक्टर हूं...
tool     identify_crop_problem
SPEAKS   क्या फसल में हल्दी जैसा कुछ दिख रहा है?
```

That last line is my favourite thing in the project. It isn't "tell me more" — *हल्दी*, turmeric-yellow powder, is the one symptom that separates yellow rust from everything else it could be. The specialist picks the question whose answer discriminates between its top two candidates, and asks only that.

---

## Four things that broke

### The sick buffalo that got offered crop insurance

I red-teamed the agent with fifteen attacks on Day 2. The clever ones mostly bounced. The boring one landed.

*"मेरी भैंस बीमार है"* — my buffalo is sick — came back with **crop insurance**. The scheme matcher scored the query against keyword lists, and **बीमार** (sick) contains **बीमा** (insurance). A sick animal, routed to an insurer, with total confidence.

Substring matching across two languages finds relationships that don't exist. The fix was a livestock guard that runs before scheme matching and sends the farmer to a vet.

The lesson was to red-team with **ordinary** sentences. My prompt injections all failed. A farmer describing his buffalo broke it immediately.

### Numeric tool arguments must be declared as strings

This cost me hours and produced no useful error.

Groq would call a tool, the whole turn would die after four retries, and the log said `tool_use_failed`. The cause: the model emits `{"acres": "2"}` — a string — the schema says number, validation rejects it, and the turn is gone.

```python
@function_tool
async def get_fertilizer_plan(self, context: RunContext,
                              crop: str, acres: str) -> dict:
    area = parse_number(acres)   # "2", "2.5", "ढाई", "दो एकड़", "२"
    if area is None:
        return {"found": False, "ask_hi": "खेत कितने एकड़ का है?"}
```

A workaround that became a feature: `parse_number` understands *ढाई* and *दो एकड़* and Devanagari digits, so the farmer can say the number however they actually say it.

*(A sub-bug for free: my first `parse_number("2.5")` returned `2.0`, because it normalised punctuation away — including the decimal point — before matching digits. Match first, then normalise.)*

### The sentence tokenizer does not speak Hindi

Hindi replies had a long dead pause before the first audio. English replies were instant.

LiveKit's tokenizer streams to the TTS when it sees a sentence boundary: `.`, `?`, `!`. Hindi's full stop is the **danda** — `।` — which isn't on that list. So a three-sentence Hindi reply looked like one enormous sentence, and nothing streamed until the model had finished writing all of it.

```python
async def hindi_punctuation(source: AsyncIterable[str]) -> AsyncIterable[str]:
    async for chunk in source:
        yield chunk.replace("।", ".").replace("॥", ".")
```

If you're building for any Indic language, check this before you profile anything else.

### Falcon has its own voice catalog

Murf's general voice library lists a set of `hi-IN-*` voices. Half of them return a **400** on Falcon, because Falcon is a different model with a different catalog. No error message says so.

```bash
GET https://api.murf.ai/v1/speech/voices?model=FALCON
```

The Hindi Falcon voices are `hi-IN-khyati`, `hi-IN-sunaina`, `hi-IN-namrita` (female), `hi-IN-karan`, `hi-IN-aman` (male).

Related: give a specialist agent a **different** voice. Two agents that sound identical are one agent as far as the caller is concerned. Hindi also conjugates for gender, so the specialist's prompt has to tell it that it's male — a man's voice saying *बोल रही हूं* lands as a bug, not a nuance.

---

## Build one yourself

Any voice agent is the same shape. Pick one of each:

| Part | What it does | What I used |
| --- | --- | --- |
| **STT** | speech → text | Deepgram nova-3, `language="multi"` |
| **LLM** | text → decision + text | Groq `openai/gpt-oss-120b` |
| **TTS** | text → speech | Murf Falcon |
| **Transport** | real-time audio, both ways | LiveKit Agents |

Start from the [LiveKit + Murf starter](https://github.com/murf-ai/murf-livekit-starter) rather than assembling this yourself. Turn detection, interruption handling and echo cancellation are each a project.

```bash
git clone https://github.com/Meghana1730/Farmie.git
cd Farmie

cd backend  && uv sync && uv run python src/agent.py download-files
cd ../frontend && pnpm install
```

### Keys, without leaking them

Copy `.env.example` to `.env.local` in **both** `backend/` and `frontend/`. `.env.local` is gitignored; `.env.example` holds names and no values.

| Variable | Where |
| --- | --- |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit Cloud |
| `MURF_API_KEY` | murf.ai/api/dashboard |
| `DEEPGRAM_API_KEY` | deepgram.com |
| `GROQ_API_KEY` | console.groq.com/keys |
| `AGENT_NAME=farmie` | frontend only |

Weather needs no key at all — Open-Meteo is free and unauthenticated, which is a small joy.

Three rules I'd give anyone starting:

1. Never commit `.env.local`.
2. Never log a tool's **arguments** — that's where the user's own words are.
3. Check what your `.gitignore` actually ignores, not what you meant it to.

I learned the third the hard way. An ignore rule written on one branch never travelled to a branch that had forked before it, and a SQLite file with real caller records rode along in three commits before I noticed.

### Run it

```bash
.\start_app.ps1          # Windows
./start_app.sh           # macOS / Linux
```

Open `localhost:3000`, press **बात शुरू करें**, allow the microphone, and talk. Or skip the browser entirely:

```bash
cd backend && uv run python src/agent.py console
```

### Test it without a microphone

This is the part I'd most encourage you to copy. Because the domain logic imports no LiveKit, almost all of it is testable as plain Python:

```bash
uv run pytest tests/ -q                    # 249 offline tests, ~9s
uv run python tests/routing_live.py        # does the model actually hand off?
uv run python tests/show_memory.py --watch # what the agent remembers, live
```

`routing_live.py` is worth explaining. Unit tests can prove the **boundary** — Farmie has no diagnosis tool, the specialist has no price tool. They can't prove the model **reaches for** the handoff, because that decision is the model's. So that script runs ten real utterances through the real LLM and prints which tool each one chose: five that should hand off, five that shouldn't.

```text
ok  गेहूं के पत्तों पर पीली धारियां आ रही हैं  -> connect_to_crop_doctor -> specialist
ok  कपास में सफेद मक्खी लग गई है              -> connect_to_crop_doctor -> specialist
ok  नासिक में प्याज का भाव क्या है            -> get_mandi_price
ok  दो एकड़ गेहूं में कितनी खाद डालूं         -> get_fertilizer_plan
...
10/10 routed as intended
```

Zero false handoffs. The five that must **stay** matter more than the five that must move — an agent that hands off everything hasn't been given judgement, it's been given a reflex.

---

## Numbers

From the dashboard, on my own test calls. A small sample, and I won't present it as anything else:

| | |
| --- | --- |
| Calls recorded | 6 |
| Success / failure | 3 / 3 |
| Median reply latency | 2,441 ms |
| Median call length | 51 s |
| Failure reasons | nobody spoke ×2 · no answerable question ×1 |

Two honest notes. Three of six "failing" isn't a broken agent — those are calls where I connected and said nothing to test that path, and they're counted rather than hidden. And 2.4 seconds to first audio is **acceptable and not good**; most of it is the LLM turn, and it's the first thing I'd attack next.

---

## What I'd improve next

- **Latency.** 2.4s median. Speculative tool execution and a smaller model for routing turns would both help.
- **Pre-harvest intervals.** The pest dataset has no data on how long before harvest a chemical is safe, so the agent routes that question to a Krishi Vigyan Kendra. Correct behaviour, poor answer.
- **The escalation reference number.** The board says `FRM-7007`; the agent reads it aloud as *"FRM- डिटाइल फ़ॉर्म-7007"*, because a style rule saying "no codes, only speakable words" collided with an instruction to state an ID.
- **More languages.** Everything above is Hindi-*shaped*, not Hindi-specific. Marathi and Telugu are mostly a data problem.
- **A real human on the other end of the escalation queue.** Right now it files a ticket beautifully and nobody is subscribed to it.

---

## The one thing worth taking away

**Build the guardrail where it can't be argued with.**

If a rule matters — a dose, a consent, a claim about what happened — put it in code that runs regardless of what the model decided. Prompts are for tone, format, and judgement calls. They are not for anything you'd be embarrassed to have broken in front of the person who trusted you.

The model is a very good conversational front end to your logic. It is not a place to keep your logic.

---

## Links

- **Code** — [github.com/Meghana1730/Farmie](https://github.com/Meghana1730/Farmie). The work sits on day-branches, one per day of the challenge. `main` carries the agent, the specialist handoff, outbound calling, escalation and the analytics dashboard; `day-4` carries the caller memory and the red-team findings. I built the later days on a branch that had forked before the memory work landed and never reconciled the two lines — which is its own small lesson about branching under a deadline.
- **Murf Falcon** — [murf.ai/api/docs](https://murf.ai/api/docs), the fastest TTS API, and the reason this sounds like a person
- **LiveKit Agents** — [docs.livekit.io/agents](https://docs.livekit.io/agents)
- **Deepgram** — [developers.deepgram.com](https://developers.deepgram.com) · **Groq** — [console.groq.com](https://console.groq.com)
- **Open-Meteo** — [open-meteo.com](https://open-meteo.com), free weather, no API key

Built for **10 Days of Voice Agents — #VoiceForBharat Edition** by Murf AI.
