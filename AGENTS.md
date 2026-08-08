# AGENTS.md

Farmie is a Hindi-first voice assistant for Indian farmers (Farm & Field), built on Murf Falcon TTS and LiveKit Agents.

## Repository structure

```
Farmie/
├── backend/              # Python voice agent
│   ├── src/agent.py      # prompt, pipeline, and the 9 @function_tool methods
│   ├── src/farm/         # domain logic — plain Python, no LiveKit dependency
│   │   └── data/*.json   # crops, pests, schemes, mandi price bands
│   └── tests/            # unit tests + LLM-judged evals
├── frontend/             # Next.js voice UI
│   ├── app/
│   ├── components/
│   └── app-config.ts     # branding and feature config
├── start_app.sh          # Start all services (macOS/Linux)
└── start_app.ps1         # Start all services (Windows)
```

## Backend

### Tech stack

- **Python 3.10+** with **uv**
- **LiveKit Agents SDK** (`livekit-agents ~1.4`)
- **Murf Falcon** (`livekit-murf`) — text-to-speech, Hindi voice
- **Deepgram Nova-3** with `language="multi"` — speech-to-text for Hindi/English/Hinglish
- **LLM**: Gemini (`gemini-3.5-flash-lite`, default) or Groq (`openai/gpt-oss-120b`), switched by `LLM_PROVIDER`
- **Silero VAD** + **LiveKit Turn Detector** (multilingual)

### Key file: `backend/src/agent.py`

- `SYSTEM_PROMPT` — six labelled sections (IDENTITY, OBJECTIVES, KNOWLEDGE, LANGUAGE, GUARDRAILS, STYLE). **Written in English on purpose**: Devanagari costs ~3x the tokens for the same instruction and every line is re-sent every turn. The rules still produce Hindi output.
- `GREETING`, `BUSY_MESSAGE`, `SILENCE_REPROMPT`, `SILENCE_CLOSING` — spoken lines that cannot be left to the model. The LLM only runs when a transcript arrives, so a silent caller can never trigger a prompt rule; the idle handler speaks these instead.
- `build_llm()` — provider switch. Quotas are metered per provider, so this is the escape hatch when one runs dry.
- `Farmie(Agent)` — the agent, with nine `@function_tool` methods
- `Farmie.tts_node` — rewrites the Devanagari danda to a full stop so the (English-only) sentence tokenizer can split Hindi and stream audio promptly
- `my_agent()` — builds the STT → LLM → TTS pipeline, registered as `agent_name="farmie"`

### Key package: `backend/src/farm/`

Domain logic lives here, deliberately free of LiveKit imports so it can be tested directly. `agent.py` is a thin tool wrapper over it.

| Module        | Responsibility                                                     |
| ------------- | ------------------------------------------------------------------ |
| `weather.py`  | Open-Meteo forecast (no API key), spray window, irrigation decision |
| `crops.py`    | Crop calendar; converts N-P-K per acre into bags of urea/DAP/MOP    |
| `diagnose.py` | Ranks pests/diseases/deficiencies against described symptoms        |
| `mandi.py`    | Mandi price — live via data.gov.in, else labelled reference bands   |
| `schemes.py`  | Government scheme lookup                                            |
| `logbook.py`  | Farm diary, one JSONL file per farmer                               |
| `text.py`     | Hindi/romanised/English matching, and spoken-number parsing         |
| `_data.py`    | Cached JSON loader                                                  |

To change what Farmie *knows*, edit `src/farm/data/*.json`. To change how it *speaks*, edit `SYSTEM_PROMPT`.

### Running the backend

```bash
cd backend
uv sync
uv run python src/agent.py download-files   # first time only
uv run python src/agent.py dev              # development
uv run python src/agent.py console          # terminal-only testing
```

### Environment variables

Copy `backend/.env.example` to `backend/.env.local`. Required:

- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`
- `MURF_API_KEY`, `DEEPGRAM_API_KEY`, `GROQ_API_KEY`

Optional: `GROQ_MODEL`, `MURF_VOICE`, `MURF_LOCALE`, `DATA_GOV_API_KEY` (live mandi prices), `FARMIE_LOG_DIR`.

### Gotchas that will cost you an hour

1. **Falcon has its own voice catalog.** The `hi-IN-*` voices in Murf's general voice library are Gen2-only and 400 on Falcon. Valid Falcon Hindi voices: `hi-IN-khyati`, `hi-IN-sunaina`, `hi-IN-namrita`, `hi-IN-karan`, `hi-IN-aman`. Check with `GET https://api.murf.ai/v1/speech/voices?model=FALCON`.
2. **Declare numeric tool arguments as `str`.** The LLM emits `"acres": "2"`; Groq validates against the schema, rejects the string with `tool_use_failed`, and the turn dies after 4 retries. Take numbers as text and run them through `farm.text.parse_number`.
3. **`agent_name` disables automatic dispatch.** Because the backend registers `agent_name="farmie"`, `AGENT_NAME=farmie` must be set in `frontend/.env.local` or no agent ever joins.
4. **Groq free tier is metered per model, per minute and per day.** Nine tool schemas plus the prompt cost ~1,030 tokens per turn on gpt-oss-120b (~1,780 on llama-3.3-70b). Keep tool docstrings terse; they are re-sent every turn. Because quota is per model, `GROQ_MODEL=...` plus a restart is the fastest way out of a rate limit.
5. **Never let a provider failure become silence.** `session.on("error")` speaks a Hindi "line is busy" line; on a phone call dead air reads as a dropped connection.
6. **Gemini's free tier limits REQUESTS, not tokens** — 15 per minute on flash-lite. A turn can cost two (tool call, then reply). Fine for a human conversation, fatal for an unpaced test suite.
7. **Never hand the model a chemical name off a weak match.** `diagnose` withholds `chemical_hi` unless the crop is known and two symptoms matched. A guess does not earn a dose.
8. **The farm diary is a stored prompt-injection channel.** It is farmer-dictated text replayed into context on a later call, so `logbook._clean` strips instruction-shaped text on write.

### Code style

**ruff** for linting and formatting — 88 char lines, double quotes:

```bash
uv run ruff check .
uv run ruff format .
```

### Testing

```bash
uv run pytest tests/test_farm_logic.py   # 92 unit tests, no network, <1s
uv run pytest                            # + 12 LLM-judged evals (needs a provider key)
```

- `tests/test_farm_logic.py` — deterministic. Add cases here when you touch anything in `src/farm/`.
- `tests/test_agent.py` — runs the real prompt and tools, judged by an LLM. These are paced with a fixture to stay under the Groq per-minute cap; without it, later tests fail with 429s that look like agent bugs.

When modifying the system prompt or adding tools, write tests first.

### Dependencies

Managed via `uv` in `pyproject.toml`. Always `uv sync` and `uv run` — never `pip install`.

## Frontend

### Tech stack

Next.js (React, TypeScript), pnpm, LiveKit Agents UI, Tailwind CSS.

### Key files

- `frontend/lib/strings.ts` — **every word the farmer reads**, in one place. Add UI copy here, not inline in components.
- `frontend/components/app/view-controller.tsx` — the five-state machine: ready → connecting → live → ended, plus mic-denied and error
- `frontend/components/app/status-views.tsx` — connecting, call ended, mic denied, error screens
- `frontend/components/app/agent-status.tsx` — the live "who is talking" pill
- `frontend/hooks/useMicPermission.ts` — asks for the mic *before* joining, so a denial is a screen and not a dead call
- `frontend/app-config.ts` — branding, accent colours, visualizer, `agentName`
- `frontend/app/api/token/route.ts` — LiveKit token endpoint; sets up explicit agent dispatch from `AGENT_NAME`
- `frontend/components/app/welcome-view.tsx` — Hindi welcome screen and example prompts

### Frontend states

The starter shipped two states — connected or not — which made the wait for the
agent look identical to the welcome screen, and made hanging up dump you back to
the start with no acknowledgement. There are now five:

| State | What the farmer sees |
| --- | --- |
| `ready` | Sprout, tagline, five example questions, one big button |
| `connecting` | "जुड़ रहे हैं" with a pulsing mark — never a blank screen |
| `live` | Visualizer, live transcript, and the status pill |
| `ended` | "बातचीत खत्म हुई" and a **फिर से बात करें** button |
| `mic-denied` | What happened, then three numbered steps to fix it |

`isConnected` from the room is the source of truth for `live`, because the agent
can also hang up on its own after two silences — no button press would tell us.

### Running the frontend

```bash
cd frontend
pnpm install
pnpm dev
```

### Linting

```bash
pnpm lint
pnpm format        # prettier --write, needed after editing files on Windows (CRLF)
```

## Common tasks

### Add a crop, pest or scheme

Edit the JSON in `backend/src/farm/data/`. Crops need `aliases` covering Hindi, romanised Hindi and English so speech matches all three. Add a case to `tests/test_farm_logic.py`.

### Add a tool

Add an `async` method to `Farmie` in `agent.py` with `@function_tool`, keeping the docstring terse (it is re-sent every turn). Put the real logic in `src/farm/` and unit-test it there. Declare any numeric argument as `str` and parse with `parse_number`.

### Change the voice

Set `MURF_VOICE` in `.env.local` to another **Falcon** Hindi voice — see gotcha 1.

### Change frontend branding

Edit `frontend/app-config.ts`.

## Documentation references

- Murf Falcon TTS: https://murf.ai/api/docs/text-to-speech/streaming
- Murf Voice Library: https://murf.ai/api/docs/voices-styles/voice-library
- LiveKit Agents SDK: https://docs.livekit.io/agents
- Deepgram STT: https://developers.deepgram.com
- Groq: https://console.groq.com/docs
- Open-Meteo (weather, no key): https://open-meteo.com/
