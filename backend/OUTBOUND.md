# Outbound calls — Farmie rings the farmer

Day 6. Everything before this waited for a farmer to dial in. This makes the
agent place the call: when the mandi rate clears the price they said they'd
sell at, when the weather turns against their crop, or when heavy rain is
coming.

Outbound is harder than inbound for a reason that has nothing to do with code:
**the farmer did not ask for this call and does not know who is ringing.** So
the first two sentences always say who is calling, why, and how to make it
stop, and the farmer can end the calls for good by saying so out loud.

---

## How it fits together

```
outbound/watch.py     scan the call list, fetch weather + mandi prices
      |               decide whether anything is worth a call
      v
farm/alerts.py        build the alert, and the two opening sentences
      |
      v
farm/callpolicy.py    may we ring this person, right now? cooldowns, caps, hours
      |
      v
outbound/caller.py    dispatch the agent into a room, then dial the SIP leg
      |
      v
agent.py              wait for the answer, speak the opening, have the conversation
                      write the outcome back to the call history
```

The rules live in `src/farm/` with no LiveKit dependency, so they are unit
tested without a network (`tests/test_outbound_logic.py`). Only `src/outbound/`
talks to the SDK.

---

## Am I done?

```bash
uv run python -m outbound.doctor
```

It answers two separate questions. **Readiness** checks the config — keys,
trunk, who to call, and that the opening still says who/why/how-to-stop.
**Evidence** ignores the config entirely and reads `call_history.jsonl`,
because a trunk that exists proves nothing about a phone that rang. Day 6 is
done when a call shows up there with outcome `answered`.

Exit code is 0 only when both pass, so it works in a script too.

---

## 1. Pick a SIP path

You need something that turns a SIP call into a ringing phone.

| | Linphone | Twilio |
|---|---|---|
| Cost | Free | Trial credit, then paid |
| Rings | The Linphone app | A real phone number |
| Setup | One account | Trunk + credential list + number |
| Good for | Demos, development | Actually reaching farmers |

Both work with the same code — only `SIP_OUTBOUND_ADDRESS` and the destination
change.

### Linphone (free, no trial to exhaust)

1. Install Linphone (desktop or mobile) from <https://linphone.org/en/>.
2. Create a free account. You get a SIP address like
   `sip:yourname@sip.linphone.org`.
3. **Stay signed in on the app** — that registration is what makes the address
   ringable. If the app is closed, the call gets 480 Temporarily Unavailable.
4. In `backend/.env.local`:

   ```bash
   FARMIE_SIP_PROVIDER=linphone
   SIP_OUTBOUND_ADDRESS=sip.linphone.org
   SIP_OUTBOUND_NUMBER=farmie
   FARMIE_CALL_TO=sip:yourname@sip.linphone.org
   ```

### Twilio (real phone numbers)

1. Twilio Console → **Elastic SIP Trunking** → **Trunks** → create a trunk.
2. Under **Termination**, set a SIP URI — you get
   `yourtrunk.pstn.twilio.com`. That is `SIP_OUTBOUND_ADDRESS`.
3. Create a **Credential List** (username + password) and attach it to the
   trunk's Termination settings. Those are `SIP_OUTBOUND_USERNAME` /
   `SIP_OUTBOUND_PASSWORD`.
4. Buy or use a number you own; put it in `SIP_OUTBOUND_NUMBER` in E.164
   (`+15551234567`). It becomes the caller ID.
5. You do **not** need an Origination URI — that is for inbound only.

   ```bash
   FARMIE_SIP_PROVIDER=twilio
   SIP_OUTBOUND_ADDRESS=yourtrunk.pstn.twilio.com
   SIP_OUTBOUND_USERNAME=your_credential_user
   SIP_OUTBOUND_PASSWORD=your_credential_pass
   SIP_OUTBOUND_NUMBER=+15551234567
   FARMIE_CALL_TO=+919876543210
   ```

> **Trial accounts** can only call numbers you have verified in the Twilio
> Console, and Twilio prepends its own trial announcement before your audio.
> Calling Indian (+91) numbers also needs a regulatory bundle and address on
> file. If that stalls, use the Linphone path — the task explicitly allows it.

---

## 2. Create the trunk

Once, per project:

```bash
cd backend
uv run python -m outbound.trunk create
```

It prints a trunk id. Put it in `backend/.env.local`:

```bash
SIP_OUTBOUND_TRUNK_ID=ST_xxxxxxxxxxxx
```

Re-running `create` reuses the existing `farmie-outbound` trunk instead of
piling up duplicates. `list` and `delete <id>` do what they say.

---

## 3. Register someone to call

Consent is the whole basis for ringing a stranger, so it is its own command
rather than a side effect of the first call.

```bash
uv run python -m outbound.register add \
  --farmer ramesh \
  --phone sip:yourname@sip.linphone.org \
  --name रमेश \
  --district Nashik --district-hi नासिक \
  --crops onion,wheat \
  --price onion=2000
```

`--price onion=2000` means *call me when onion clears ₹2000/quintal*. Crops are
stored canonically, so `प्याज`, `pyaaz` and `onion` all land on the same record.

Give **both** district spellings. The English one is what the weather and mandi
APIs are queried with; the Devanagari one is what gets spoken, because the
opening goes straight to Murf without passing through the LLM — leave
`--district-hi` off and a Hindi voice reads "Nashik" as a foreign word
mid-sentence.

```bash
uv run python -m outbound.register list     # who is on the list
uv run python -m outbound.register stop --farmer ramesh    # opt out
uv run python -m outbound.register resume --farmer ramesh  # opt back in
```

The list lives at `farm_log/subscribers.json` — plain JSON, hand-editable.

---

## 4. Place the call

The agent has to be running to answer for its side of the room:

```bash
# terminal 1
uv run python src/agent.py dev

# terminal 2 — a demo price alert, ignoring calling hours so you can record
uv run python -m outbound.caller --farmer ramesh --demo --force
```

Your phone (or the Linphone app) rings. Answer it and you hear the opening,
then a normal conversation — all nine of Farmie's tools still work mid-call.

For the real thing, driven by live weather and mandi data:

```bash
uv run python -m outbound.watch --dry-run   # who would be called, and what it would say
uv run python -m outbound.watch             # actually dial
```

`--dry-run` prints the exact opening sentence for each farmer without dialling.
Use it before pointing this at anyone real.

Run `watch` on a schedule — every few hours is plenty. It refuses to dial
outside the calling window on its own, so an hourly cron is harmless.

---

## The opening

Built in `farm/alerts.py` as `Alert.opening_hi`, and asserted by tests:

> नमस्ते, मैं फार्मी हूं, आपकी खेती की साथी. आज नासिक मंडी में प्याज का भाव 2400
> रुपये क्विंटल चल रहा है, जो आपके 2000 रुपये के लक्ष्य से ऊपर है, इसलिए फोन किया
> है. ये सूचना आपने खुद मांगी थी, और आगे न चाहिए तो कहिए 'कॉल बंद करो', फिर फोन
> नहीं आएगा.

- **Who** — "मैं फार्मी हूं, आपकी खेती की साथी"
- **Why** — the news itself, not a preamble. A farmer should not have to wait
  to find out whether this matters.
- **How to stop** — a short phrase that survives a noisy field and a
  speech-to-text pass.

Saying "कॉल बंद करो" really does stop the calls. The agent has a
`stop_alert_calls` tool, and `farm/alerts.py::is_opt_out_request` is a second
check straight off the transcript, so a missed tool call cannot cost a farmer
the opt-out they just asked for out loud.

---

## Outcome handling

Inbound has one outcome. Outbound has six.

| Outcome | Detected by | Retry |
|---|---|---|
| Answered | the farmer takes a turn | never |
| Busy | SIP 486 / 600 | 3 attempts, 15 min apart |
| No answer | SIP 408 / 480 / 487, or ring timeout | 3 attempts, 2 h apart |
| Voicemail | line held open ≥20 s, farmer never speaks | 2 attempts, 4 h apart |
| Immediate hangup | dropped <8 s, farmer never speaks | 2 attempts, 24 h apart |
| Declined | SIP 603 / 607 / 404 / 403 | **never** — that is a no |

On top of the per-outcome rules:

- **Max 3 calls per farmer per day**, however many alerts fire.
- **20-hour cooldown** per alert kind once it has actually been delivered.
- **Retries are clamped into the calling window** — a no-answer at 19:00 does
  not schedule a 21:00 callback.
- Calling hours default to **08:00–20:00 IST**. TRAI allows 09:00–21:00 for
  commercial calls; the default is narrower at both ends because a farmer is up
  before nine and asleep well before nine at night. Override with
  `FARMIE_CALL_WINDOW=HH:MM-HH:MM`.

Attempts are appended to `farm_log/call_history.jsonl`. The dialler records the
outcomes it can see (the call never connected); the agent records the verdict
for calls that did connect, since it is the only side that can tell a farmer
from an answering machine.

> **Note on voicemail:** livekit-agents 1.4.5 has no built-in answering-machine
> detection, so this is the heuristic above rather than carrier AMD. It is good
> enough to stop us re-dialling a voicemail box three times; it is not
> forensic.

---

## Troubleshooting

**Nothing rings, no error.** The agent was never dispatched. `agent_name` is
set to `farmie`, and a named agent is never dispatched automatically — check
`src/agent.py dev` is actually running, and watch for `dispatched farmie into
farmie-out-...` in the caller's log.

**403 Forbidden.** Trunk auth. Twilio: the credential list is not attached to
the trunk's Termination settings. Linphone: try setting
`SIP_OUTBOUND_USERNAME`/`PASSWORD` to your account credentials.

**480 Temporarily Unavailable (Linphone).** The Linphone app is not signed in,
or is backgrounded on a phone that has suspended it. Open the app.

**486 Busy.** Genuinely busy, or another call is already up in the app.

**400 / 403 from Linphone specifically.** The trunk's `numbers` entry becomes
the From user (`sip:farmie@sip.linphone.org` by default), and some SIP proxies
reject a From they do not recognise. Try `SIP_OUTBOUND_NUMBER=*`, or set it to
your own Linphone username, then recreate the trunk:

```bash
uv run python -m outbound.trunk delete ST_xxxxxxxx
uv run python -m outbound.trunk create
```

**Rings, answers, silence.** The agent joined but the opening never played.
Check `MURF_API_KEY` and that `MURF_VOICE` is a **Falcon** Hindi voice — the
general-library `hi-IN-*` voices are Gen2-only and 400 on Falcon.

**`SIP_OUTBOUND_TRUNK_ID is not set`.** Run `outbound.trunk create` and paste
the printed id into `.env.local`.

**Calls refused with `outside_window_...`.** It is outside 08:00–20:00 IST. Use
`--force` for a demo recording, or widen `FARMIE_CALL_WINDOW`.

---

## A note on the SDK version

This repo pins `livekit-api==1.1.0`. The current LiveKit docs show

```python
except api.SipCallError as e:   # does NOT exist on 1.1.0
```

That attribute was added later. On the pinned version the only exported
exception is `TwirpError`, and the SIP response code arrives in
`err.metadata["sip_status_code"]` as a string. `outbound/caller.py` reads it
from there, with a fallback to parsing the message. If you upgrade
`livekit-api`, `TwirpError` remains as an alias, so the code keeps working.
