# Backend — Farmie voice agent

The Python backend for Farmie, a Hindi-first voice assistant for Indian farmers. It runs a real-time voice pipeline on [LiveKit Agents](https://docs.livekit.io/agents), wiring Deepgram STT, a Groq LLM and Murf Falcon TTS into one conversation — and grounds every answer in a real lookup rather than the model's memory.

## How it works

```
किसान बोलता है → [Deepgram nova-3, language=multi] → Hindi text
                → [Groq gpt-oss-120b] → tool call → [farm/ modules: weather, crops, mandi, schemes, diary]
                → Hindi reply → [Murf Falcon hi-IN-khyati] → audio → किसान सुनता है
```

LiveKit handles transport. The agent joins the room as a participant, listens, and answers.

## Setup

### 1. Install dependencies

```bash
cd backend
uv sync
```

### 2. Configure environment

```bash
cp .env.example .env.local
```

| Variable             | Where to get it                                         |
| -------------------- | ------------------------------------------------------- |
| `LIVEKIT_URL`        | [LiveKit Cloud](https://cloud.livekit.io/) → Settings    |
| `LIVEKIT_API_KEY`    | [LiveKit Cloud](https://cloud.livekit.io/) → Settings    |
| `LIVEKIT_API_SECRET` | [LiveKit Cloud](https://cloud.livekit.io/) → Settings    |
| `MURF_API_KEY`       | [murf.ai/api/dashboard](https://murf.ai/api/dashboard)  |
| `DEEPGRAM_API_KEY`   | [deepgram.com](https://console.deepgram.com/)           |
| `GROQ_API_KEY`       | [console.groq.com/keys](https://console.groq.com/keys)  |

Optional: `GROQ_MODEL`, `MURF_VOICE`, `MURF_LOCALE`, `DATA_GOV_API_KEY` (live mandi
prices instead of reference bands), `FARMIE_LOG_DIR` (where the farm diary is kept).

Weather needs no key — it runs on Open-Meteo.

LiveKit Cloud users can auto-populate LiveKit credentials:

```bash
lk cloud auth
lk app env -w -d .env.local
```

### 3. Download models

```bash
uv run python src/agent.py download-files
```

This downloads Silero VAD and the LiveKit turn detector models.

### 4. Run the agent

```bash
uv run python src/agent.py dev       # development, auto-reload
uv run python src/agent.py console   # terminal only, no frontend needed
uv run python src/agent.py start     # production
```

## Layout

```
src/
├── agent.py          # prompt, pipeline, and the 9 @function_tool methods
└── farm/             # domain logic — plain Python, no LiveKit imports
    ├── weather.py    # Open-Meteo forecast, spray window, irrigation decision
    ├── crops.py      # crop calendar; N-P-K per acre → bags of urea/DAP/MOP
    ├── diagnose.py   # symptoms → pest / disease / deficiency, ranked
    ├── mandi.py      # mandi price (live or reference) + MSP + sell advice
    ├── schemes.py    # government scheme lookup
    ├── logbook.py    # farm diary, one JSONL file per farmer
    ├── text.py       # Hindi/romanised/English matching, spoken-number parsing
    └── data/*.json   # crops, pests, schemes, price bands
```

`agent.py` is a thin tool wrapper. The logic lives in `farm/`, which has no LiveKit
dependency and is therefore directly testable.

## Configuration

### What the agent knows

Edit the JSON in [`src/farm/data/`](src/farm/data/) — no code changes needed.

- `crops.json` — sowing windows, seed rates, spacing, N-P-K per acre, irrigation stages, MSP
- `pests.json` — symptoms, organic and chemical treatment, prevention
- `schemes.json` — benefit, eligibility, how to apply, helpline
- `mandi_reference.json` — indicative price bands used when no data.gov.in key is set

Crops need `aliases` covering Hindi, romanised Hindi and English, because speech
arrives in all three ("गेहूं", "gehu", "wheat").

### How the agent speaks

`SYSTEM_PROMPT` in [`src/agent.py`](src/agent.py). It is written in English on
purpose: Devanagari costs roughly three times the tokens for the same instruction
and Groq's free tier caps at 12,000 tokens per minute. The rules still drive Hindi
output.

### Voice

Set `MURF_VOICE`. **Falcon has its own voice catalog** — the `hi-IN-*` voices in
Murf's general voice library are Gen2-only and return a 400 here. Working Falcon
Hindi voices:

| Voice            | Gender |
| ---------------- | ------ |
| `hi-IN-khyati`   | F (default) |
| `hi-IN-sunaina`  | F      |
| `hi-IN-namrita`  | F      |
| `hi-IN-karan`    | M      |
| `hi-IN-aman`     | M      |

List them yourself:

```bash
curl -H "api-key: $MURF_API_KEY" "https://api.murf.ai/v1/speech/voices?model=FALCON"
```

### LLM

Any tool-calling Groq model works; set `GROQ_MODEL`. `openai/gpt-oss-120b` is the
default: it tokenises this prompt and tool set at ~1,030 tokens against
llama-3.3-70b-versatile's ~1,780, which yields nearly twice the turns per day
from the same free tier. Quotas are metered per model, so changing `GROQ_MODEL`
and restarting is also the quickest escape from a rate limit.

Note that `_strict_tool_schema=False` is required — Groq rejects OpenAI's strict
tool schema.

### Adding a tool

Add an `async` method to `Farmie` with `@function_tool`. Keep the docstring terse;
it is re-sent to the model on every turn. Put the real logic in `farm/` and unit-test
it there.

**Declare numeric arguments as `str`.** The LLM emits `"acres": "2"`, Groq validates
it against the schema, rejects the string with `tool_use_failed`, and the whole turn
dies after four retries. Take the value as text and run it through
`farm.text.parse_number`, which also understands "ढाई", "दो एकड़" and Devanagari digits.

## Testing

```bash
uv run pytest tests/test_farm_logic.py   # 72 unit tests, no network, <1s
uv run pytest                            # + 7 LLM-judged evals (needs GROQ_API_KEY)
```

`tests/test_farm_logic.py` covers what must not be wrong on a call: that the bag
counts really do supply the required nutrients, that a paddy disease is never
offered to someone asking about wheat, that one farmer cannot read another's diary.

`tests/test_agent.py` runs the real prompt and tools and judges the result with an
LLM. A fixture paces these to stay under the Groq per-minute cap — without it the
later tests fail with 429s that look like agent bugs.

## Code style

```bash
uv run ruff check .
uv run ruff format .
```

88 character lines, double quotes. Config in `pyproject.toml`.

## Deployment

Deploy as a long-lived process (the agent connects out to LiveKit; it does not
serve HTTP). `railway.toml` and `Dockerfile` are included. Set the same
`LIVEKIT_*` values as the frontend, plus `MURF_API_KEY`, `DEEPGRAM_API_KEY` and
`GROQ_API_KEY`.

Because the agent registers as `agent_name="farmie"`, the frontend must set
`AGENT_NAME=farmie` for explicit dispatch — otherwise no agent joins the room.
