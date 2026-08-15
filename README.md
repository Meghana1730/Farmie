# फार्मी / Farmie — a Hindi voice assistant for Indian farmers

**Farm & Field track.** A farmer picks up the phone, speaks in Hindi, and gets a straight answer: is today safe for spraying, what are these yellow spots on the wheat, how many bags of urea for two acres, what is onion selling for, why has the PM-KISAN instalment not arrived. Every answer comes from a real lookup — live weather, an agronomy dataset, a scheme database — never from the model's imagination.

Built on [Murf Falcon](https://murf.ai/api/docs/text-to-speech/streaming) TTS and [LiveKit Agents](https://docs.livekit.io/agents).

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT) [![Murf Falcon](https://img.shields.io/badge/TTS-Murf%20Falcon-16a34a)](https://murf.ai/api/docs/text-to-speech/streaming) [![LiveKit](https://img.shields.io/badge/Transport-LiveKit-002cf2)](https://docs.livekit.io) [![Groq](https://img.shields.io/badge/LLM-Groq-f55036)](https://console.groq.com) [![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)

---

## What it does

| The farmer says                              | Farmie does                                                            |
| -------------------------------------------- | ---------------------------------------------------------------------- |
| "आज छिड़काव करूं या नहीं?"                   | Live forecast → checks rain chance and wind, names the next safe day    |
| "गेहूं के पत्तों पर पीली धारियां हैं"        | Matches symptoms → पीला रतुआ, with both organic and chemical treatment  |
| "दो एकड़ गेहूं में कितनी खाद?"               | N-P-K → **bags** of urea, DAP and MOP, split across the season          |
| "प्याज का भाव क्या है?"                      | Mandi price + MSP, and whether to sell now or hold                      |
| "पीएम किसान की किस्त नहीं आई"                | Scheme details, eligibility, and the usual reasons an instalment stalls |
| "आज मैंने गेहूं में सिंचाई कर दी"            | Writes it to the farm diary, and uses it in later irrigation advice     |
| *(second call)* "नमस्ते"                     | "नमस्ते रमेश जी… पिछली बार आपने गेहूं में छिड़काव किया. उसका क्या हुआ?"  |

Nine tools, in four areas: **field advisory** (weather, spraying, irrigation, fertiliser, sowing calendar), **mandi prices**, **government schemes**, and a **spoken farm diary**.

### A sick plant gets a specialist

Farmie cannot diagnose a crop. That is deliberate, and it is enforced by the
tool list rather than by the prompt — there is no diagnosis tool on the
generalist to call. The moment a farmer describes spots, wilting, holes or
insects, the call is handed to the **crop doctor**, a second agent with one job
and five tools.

The handover carries the conversation with it, so the specialist opens knowing
the crop and the symptoms; the farmer never explains twice. It introduces
itself, works, and hands the call back the moment the subject changes.

What the specialist does that a lookup would not:

| | |
| ---------------------------- | ------------------------------------------------------------------- |
| One keyword is a coincidence | On a weak match it withholds the chemical entirely and asks instead   |
| It asks the *right* question | The symptom that separates the leading guess from the runner-up — हल्दी for rust, गर्दन काली for blast |
| It knows when to stop        | Two rounds without a solid match and it offers a human, not a third question |
| It never leaves you mid-spray | After naming a chemical it checks whether the next three days are dry |

The organic remedy is never withheld — neem cannot poison anyone, so caution
costs the farmer nothing. The chemical is another matter, and handing someone a
pesticide and a dose off a one-word coincidence is the worst thing this project
could do.

### It remembers who called

A helpline that asks your district, your crop and your land size every single
time is not one you call twice. Farmie keeps a caller record in SQLite — one
file, no server, and it outlives the worker, which is the entire point.

Five things and nothing else: **name**, **district**, **crops**, **land size**,
**irrigation type**. Every one changes an answer, and the keys are an allowlist
rather than a filter, so the model cannot invent a field and put an Aadhaar
number in it.

**It asks first, and the asking is enforced in code.** `remember` refuses to
write until the farmer has said yes — a caller who was never asked leaves no row
at all, not even a timestamp. A no is stored as hard as a yes: it deletes what
was there and blocks later writes until they change their mind. Reading consent
off speech is `parse_yes_no`, which tests the negatives first, because *जी नहीं*
contains a perfectly good yes. Ask to be forgotten and `forget_farmer` takes the
profile **and** the whole diary.

Who the caller *is* comes from the phone number on a SIP call, and from an id
the browser keeps in local storage otherwise. The starter's random per-visit
identity is explicitly rejected rather than used, so an unrecognised caller is
greeted as a stranger instead of as whoever rang last.

### It also calls you

Farmie doesn't only wait to be asked. It rings the farmer when something on
their field changes:

| Trigger                                              | The call                                                          |
| ---------------------------------------------------- | ----------------------------------------------------------------- |
| Mandi rate clears the price they said they'd sell at | "आज नासिक मंडी में प्याज 2400 रुपये क्विंटल, आपके लक्ष्य से ऊपर"  |
| Weather turns favourable for a disease on their crop | "अगले कुछ दिन गेहूं में पीले रतुए के लिए ख़तरे वाले हैं"           |
| Heavy rain or storm wind coming                      | "अगले तीन दिन में 45 मिलीमीटर बारिश, कटी फसल ढक दें"              |

Because the farmer didn't ask for that call, the first two sentences always say
**who is calling, why, and how to stop it** — and saying "कॉल बंद करो" really
does stop it. Setup, outcome handling and retry rules are in
[backend/OUTBOUND.md](backend/OUTBOUND.md).

### And it tells you whether it worked

**A Farmie call succeeds when the farmer leaves with the answer they rang for** —
a tool returned real advice, or a human-help ticket was raised with their
consent. Everything else is a failure with a reason attached, because "68%
success" only means something next to *why* the other 32% didn't land.

Every call, browser or phone, writes one row when it ends — outcome, failure
reason, which tools answered, how long the farmer waited for Farmie to start
speaking. `/analytics` reads those rows:

| Panel            | What it answers                                                        |
| ---------------- | ---------------------------------------------------------------------- |
| Three headline numbers | Total calls, successful, failed — straight from SQL, never hardcoded |
| Calls per day    | Fourteen days, each column split into successful and the remainder      |
| Why calls failed | Nobody spoke · hung up before asking · no answerable question · data not available · provider error · farmer declined |
| Where calls came from | Browser against phone, with average call length and reply latency  |
| Recent calls     | Time, channel, length, latency, which tools answered, outcome           |

**Nothing private goes on it.** No transcripts, no phone numbers, no names, no
OTPs or account details. A caller is a salted reference like `F-9C3A`, and the
only record of what was discussed is which tool answered — never what the farmer
said. The privacy test asserts the exact set of columns, so a new field cannot
slip in unnoticed.

A failed call is usually not a bug. A farmer who rings off before asking, or who
says "stop calling me", produced a call that never reached the success
condition — worth counting honestly rather than explaining away.

---

## Architecture

```mermaid
flowchart LR
    A[🎙️ किसान बोलता है] -->|audio| B[Deepgram nova-3<br/>language: multi]
    B -->|Hindi text| C[Groq<br/>gpt-oss-120b]
    C -->|tool call| T[Farm tools<br/>weather · crops · mandi<br/>schemes · diary]
    T -->|real data| C
    C -->|sick plant| S[फसल डॉक्टर<br/>crop specialist]
    S -->|back when done| C
    C -->|Hindi reply| D[Murf Falcon<br/>hi-IN-khyati]
    D -->|audio| E[LiveKit]
    E -->|stream| F[🔊 किसान सुनता है]

    style A fill:#444441,stroke:#888780,color:#fff
    style B fill:#185FA5,stroke:#85B7EB,color:#fff
    style C fill:#534AB7,stroke:#AFA9EC,color:#fff
    style T fill:#0F6E56,stroke:#5DCAA5,color:#fff
    style S fill:#7A5B12,stroke:#D9B45B,color:#fff
    style D fill:#0F6E56,stroke:#5DCAA5,color:#fff
    style E fill:#D85A30,stroke:#F0997B,color:#fff
    style F fill:#444441,stroke:#888780,color:#fff
```

---

## Quickstart

### Prerequisites

- **Python** 3.10+ and **[uv](https://docs.astral.sh/uv/)**
- **Node.js** 18+ and **pnpm**
- A [LiveKit](https://cloud.livekit.io/) project (free tier is fine)

### 1. Keys

Copy `.env.example` to `.env.local` in **both** `backend/` and `frontend/`, then fill in:

| Variable                                            | Where to get it                                        | Required |
| --------------------------------------------------- | ------------------------------------------------------ | -------- |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit Cloud dashboard                                | Yes      |
| `MURF_API_KEY`                                      | [murf.ai/api/dashboard](https://murf.ai/api/dashboard) | Yes      |
| `DEEPGRAM_API_KEY`                                  | [deepgram.com](https://deepgram.com)                   | Yes      |
| `GROQ_API_KEY`                                      | [console.groq.com/keys](https://console.groq.com/keys) | Yes      |
| `AGENT_NAME=farmie`                                 | frontend only — see the note below                     | Yes      |
| `DATA_GOV_API_KEY`                                  | [data.gov.in](https://data.gov.in/) — live mandi prices | Optional |
| `FARMIE_DB`                                         | Where the caller memory lives, default `farm_data/farmie.db` | Optional |

> **`AGENT_NAME` is not optional in practice.** The backend registers as `agent_name="farmie"`, and registering a name turns *off* automatic dispatch. If `AGENT_NAME` is blank in `frontend/.env.local`, no agent ever joins and the call sits in silence.

Weather needs no key — it runs on Open-Meteo.

### 2. Install and run

```bash
cd backend  && uv sync && uv run python src/agent.py download-files
cd ../frontend && pnpm install
```

Then, from the repo root:

```bash
# Windows
.\start_app.ps1
# macOS/Linux
./start_app.sh
```

Open **http://localhost:3000**, press **बात शुरू करें**, allow the microphone, and speak.

Two dashboards sit alongside the app, both reading what the agent writes:

| Route                                                   | What it is                                    |
| ------------------------------------------------------- | --------------------------------------------- |
| [/analytics](http://localhost:3000/analytics)           | Call outcomes — total, successful, failed      |
| [/escalations](http://localhost:3000/escalations)       | Human-help tickets raised during calls         |

Both start empty and fill up as calls happen. To see the numbers without the
browser: `cd backend && uv run python -m farm.analytics`.

To try it without the browser at all:

```bash
cd backend && uv run python src/agent.py console
```

---

## Tests

```bash
cd backend
uv run pytest tests/test_farm_logic.py tests/test_outbound_logic.py tests/test_analytics.py  # 207 unit tests, no network, <2s
uv run pytest                            # + 7 LLM-judged behaviour tests (needs GROQ_API_KEY)
```

`show_memory.py` is the one to keep open during a demo: it prints every stored
caller, their facts, the greeting they will get next time, and — when you name a
caller — their diary too. Run it with `--watch` and it reprints the moment the
agent writes anything.

The unit tests cover the things that must not be wrong on a call: that the bag
counts really do supply the required N, P and K; that a paddy disease is never
offered to someone asking about wheat; that one farmer cannot read another's
diary. For outbound, that we never dial someone who opted out, never ring at
night, never chase a farmer who declined, and that every alert's opening says
who is calling and how to stop it. For analytics, that a call is counted exactly
once however often the job shuts down, that each failure lands in the right
category, and that no name, transcript or free text can reach the dashboard.
The judged tests check the agent answers in Hindi, calls tools instead of
guessing, and never promises government money.

---

## Persona, objectives and limits

`SYSTEM_PROMPT` is six labelled sections — IDENTITY, OBJECTIVES, KNOWLEDGE,
LANGUAGE, GUARDRAILS, STYLE — and a successful call is defined, not vibed: it
ends with **one action, a number and a day**, every number from a tool call made
*that turn*, and whatever the farmer did written to his diary.

The guardrails are the part worth reading. Farmie will not name a pesticide off
a guess, will not raise a dose, will not state an estimate as today's rate, will
not answer for a sick animal, and will not claim to be a government officer. A
farmer who says he swallowed pesticide is told to get to a hospital before
anything else happens. Full attack list and results: **[RED_TEAM.md](RED_TEAM.md)**.

## What it remembers

A helpline that asks your district, your crop and your land size every single
time is not a helpline you call twice. So Farmie keeps a caller record in
SQLite — one file, no server, and it outlives the worker, which is the entire
point of it.

Five things, and nothing else: **name**, **district**, **crops**, **land size**,
**irrigation type**. Every one of them changes an answer — the district drives
the weather lookup, the crop and the acres drive the fertiliser maths. The keys
are an allowlist rather than a filter, so the model cannot invent a field and
put an Aadhaar number in it.

The agent reaches this through three tools it calls itself: one to look the
caller up, one to save what it just learnt, one to erase them. Nothing is
injected into the prompt.

**It asks first, and the asking is enforced in code.** `remember` refuses to
write until the farmer has said yes — a caller who was never asked leaves no
row at all, not even a timestamp. A no is stored as hard as a yes: whatever was
there is deleted and later writes keep failing until he changes his mind.
Reading consent off speech is `parse_yes_no`, which tests the negatives first,
because *जी नहीं* contains a perfectly good yes. If he asks to be forgotten,
`forget_farmer` takes the profile **and** the whole diary — half a deletion is
worse than none.

Who the caller *is* comes from the phone number on a SIP call, and from an id
the browser keeps in local storage otherwise. The starter's random per-visit
identity is explicitly rejected rather than used, so an unrecognised caller is
greeted as a stranger instead of as the last person who rang.

The lookup starts before the pipeline finishes warming up, so a returning
farmer is greeted by name with no pause where the database read would sit.

## The interface

Farmie is used one-handed, outdoors, often by someone who reads slowly. So the
screen is in Hindi like the voice is, and it always answers two questions: what
is happening, and what do I press now.

Five states, each with words rather than only a spinner: **ready**,
**connecting** ("जुड़ रहे हैं"), **live**, **ended** (with a
**फिर से बात करें** button), and **microphone blocked** — which explains the
denial and gives three numbered steps to undo it, instead of failing silently.

During a call a status pill says who is talking — *सुन रही हूं, बोलिए* in green
while it is the farmer's turn, *फार्मी बोल रही हैं* in amber while it is not —
and the transcript is open from the first second, so every answer can be read as
well as heard.

## Notes from building this

Four things cost real debugging time and are worth knowing if you fork this:

- **Falcon has its own voice catalog.** The `hi-IN-*` voices listed in Murf's general voice library are Gen2-only and return a 400 on Falcon. The Falcon Hindi voices are `hi-IN-khyati`, `hi-IN-sunaina`, `hi-IN-namrita`, `hi-IN-karan`, `hi-IN-aman`. List them with `GET /v1/speech/voices?model=FALCON`.
- **Numeric tool arguments must be declared as strings.** The LLM emits `"acres": "2"`, Groq validates it against the schema, rejects the string, and the entire turn dies after four retries. Every numeric argument is taken as text and parsed in [`farm/text.py`](backend/src/farm/text.py) — which also buys "ढाई" and "दो एकड़" for free.
- **The sentence tokenizer is English-only.** It never breaks on the Devanagari danda, so a Hindi reply buffers as one long sentence and the first audio is late. [`agent.py`](backend/src/agent.py) rewrites the danda in the TTS stream.
- **Write the system prompt in English.** Devanagari costs roughly three times the tokens for the same instruction, and Groq's free tier caps at 12,000 tokens/minute. English instructions produce the same Hindi output at a third of the budget.

### If the demo hits a rate limit

Groq's free tier meters **tokens per minute and per day, counted separately for each model**. Because the quota is per model, switching models is the fastest way out of a rate limit — no code change, just restart the backend:

```bash
GROQ_MODEL=llama-3.1-8b-instant   # or any other tool-calling model
```

Measured against this agent's prompt and nine tool schemas:

| Model                     | Tokens/turn | Turns/min | Turns/day |
| ------------------------- | ----------- | --------- | --------- |
| `openai/gpt-oss-120b` (default) | ~1,030 | ~7.8 | ~97 |
| `llama-3.3-70b-versatile` | ~1,780      | ~6.7      | ~56       |

The same prompt costs 42% fewer tokens on gpt-oss, which is why it is the
default. If a demo has to be bulletproof, upgrade the key at
[console.groq.com/settings/billing](https://console.groq.com/settings/billing).

When a provider does fail mid-call, the agent says so in Hindi ("अभी लाइन व्यस्त है, थोड़ा रुककर दोहराइए") rather than going silent — on a phone call, dead air is indistinguishable from a dropped line.

---

## Where things live

```
Farmie/
├── backend/
│   ├── src/
│   │   ├── agent.py            # prompt, pipeline, and the 12 @function_tool methods
│   │   └── farm/               # domain logic, no LiveKit dependency — directly testable
│   │       ├── weather.py      # Open-Meteo forecast, spray window, irrigation call
│   │       ├── crops.py        # crop calendar + N-P-K → bags of urea/DAP/MOP
│   │       ├── diagnose.py     # symptom → pest/disease/deficiency
│   │       ├── mandi.py        # mandi price (live or reference) + MSP + sell advice
│   │       ├── schemes.py      # government scheme lookup
│   │       ├── logbook.py      # the farm diary, one JSONL file per farmer
│   │       ├── memory.py       # who is calling — SQLite, consent-gated
│   │       ├── text.py         # Hindi/romanised/English matching, number parsing
│   │       ├── alerts.py       # what is worth an outbound call + the opening lines
│   │       ├── subscribers.py  # who consented to be called, and opt-out
│   │       ├── callpolicy.py   # outcomes, retries, calling hours, attempt history
│   │       ├── analytics.py    # did the call succeed? SQLite + the dashboard feed
│   │       └── data/*.json     # crops, pests, schemes, price bands, alert rules
│   │   └── outbound/           # the only package that talks LiveKit SIP
│   │       ├── trunk.py        # create the outbound SIP trunk (run once)
│   │       ├── caller.py       # dispatch the agent, dial, classify the outcome
│   │       ├── watch.py        # scan the call list and place the calls
│   │       └── register.py     # add/remove farmers on the call list
│   ├── OUTBOUND.md             # outbound setup guide (Linphone / Twilio)
│   └── tests/
├── frontend/                   # Next.js voice UI, rebranded for Farmie
│   ├── app/analytics/          # the call analytics dashboard
│   ├── app/escalations/        # the human-help board
│   └── components/analytics/   # glass panels and hand-written SVG charts
└── start_app.ps1 / .sh
```

To change what Farmie knows, edit the JSON in `backend/src/farm/data/` — no code changes needed. To change how it speaks, edit `SYSTEM_PROMPT` in `backend/src/agent.py`.

---

## Accuracy and limits

Farmie gives advice, not verdicts. Chemical doses follow standard state-agriculture-university recommendations and always come with the safety step (mask, gloves, wind direction). MSP figures are the 2026-27 marketing season and are labelled with their year in the data file. Without a `DATA_GOV_API_KEY`, mandi prices are indicative bands and the agent says so out loud rather than passing an estimate off as today's rate. Every answer points to the Kisan Call Centre (1800-180-1551) or the local Krishi Vigyan Kendra when it matters.

---

## Links

- [Murf API Docs](https://murf.ai/api/docs) · [Voice Library](https://murf.ai/api/docs/voices-styles/voice-library)
- [LiveKit Agents](https://docs.livekit.io/agents) · [Deepgram](https://developers.deepgram.com) · [Groq](https://console.groq.com/docs)
- [Open-Meteo](https://open-meteo.com/) — free weather, no API key

## License

MIT
