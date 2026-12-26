# Darija Parts Line: a phone agent for Algerian auto-parts shops

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Twilio ConversationRelay](https://img.shields.io/badge/Twilio-ConversationRelay-F22F46)
![Gemini](https://img.shields.io/badge/LLM-Gemini%20Flash--Lite-4285F4)

Call a phone number, ask for a car part the way people really talk in Algeria (Darija mixed with
French part names), and the agent searches the shop's stock, quotes the price, offers an
alternative when the part is out of stock, and **reserves it for you** with a 4-digit code.
The shop sees the reservation appear on its screen during the call.

> **Try it:** call **+1 (419) 515-4423**. The agent answers in Algerian Darija.
> **Press `*` on your keypad for English.** Try: *"I need rear shock absorbers for a Chevrolet Aveo"*,
> then *"I'll take the original one."*

Built for the [Twilio Voice AI Hackathon](https://twilio.devpost.com/) (Track 1: Voice AI Agent).

---

## Why

In Algeria, most parts are still sold by phone and WhatsApp. Customers describe parts in Darija,
use French names for the parts themselves ("plaquettes", "amortisseur arrière"), and say prices in
old centimes ("زوج ملاين" = two million centimes = 20,000 DA). Off-the-shelf voice bots handle
none of this. A shop answering every call by hand loses sales when it is busy.

## What a call looks like

```
Caller: نحوس على amortisseur arrière تاع Chevrolet Aveo
Agent:  كاين amortisseur arrière pour Chevrolet Aveo: origine بـ سبعمية وربعين ألف، ولا chinois بـ ربعمية وعشرة آلاف. واش من واحد تحب؟
Caller: chinois، شدها لي
Agent:  مليح، حجزتلك ... رقم الحجز 8 8 9 9، نخليوهالك 24 ساعة في المحل.
```
*(Darija for: "Do you have a rear shock absorber for a Chevrolet Aveo?" → two options with prices →
"The Chinese one, hold it for me" → reserved, code 8899, held 24 hours.)*

## Features

- **Speaks like a local seller**: Darija for the conversation, French for part names, prices said in
  centimes ("ميتين وستين ألف" for 2,600 DA). An English mode for everyone else (keypad `*`).
- **Understands messy speech**: speech-to-text returns things like *"امورتيسير اريير شوف ريليت abou"*;
  the agent maps them to the catalog (amortisseur arrière, Chevrolet Aveo) and only to cars the shop
  actually stocks. If unsure, it asks: *"تقصد Chevrolet Aveo؟"*
- **Never invents a price**: catalog answers are read from the database and spoken from templates.
  The model chooses *what* to look up; the numbers come from the data.
- **Real actions**: search, alternatives when out of stock, lookup by a 6-digit shop reference typed
  on the **keypad (DTMF)**, **reservations** with a code, and **transfer to a human**.
- **Fast**: 0.7 to 1.6 s from the end of the caller's sentence to the first words of the answer in
  live calls (one LLM request per turn; see [Latency](#latency)).
- **Interruptions**: the caller can talk over the agent; it stops and listens.

## Architecture

```mermaid
flowchart LR
    Caller((Caller<br/>phone or browser)) -- voice --> Twilio
    subgraph Twilio["Twilio"]
        Num[Phone number /<br/>Voice JS SDK]
        CR[ConversationRelay<br/>STT: Deepgram nova-3 ar-DZ / en-US<br/>TTS: Google Chirp3-HD]
        Num --> CR
    end
    CR -- "text, DTMF, interrupts<br/>(WebSocket)" --> App
    App -- "streamed text,<br/>language switch, end" --> CR
    subgraph Server["Our server (FastAPI)"]
        App[app.py<br/>call loop, fillers,<br/>keypad, handoff]
        Agent[agent.py<br/>Gemini tool loop]
        Tools[catalog.py<br/>search, lookup,<br/>alternatives, reserve]
        Replies[replies.py + prices.py<br/>Darija/English sentences,<br/>prices in words]
        DB[(catalog.db<br/>reservations.db)]
        App --> Agent --> Tools --> DB
        Tools --> Replies --> App
    end
    Agent <-- "1 request per turn,<br/>hedged" --> Gemini[Gemini 3.5 Flash-Lite<br/>+ 3.1 Flash-Lite backup]
    Shop[Shop screen<br/>/reservations] --> DB
```

**One turn:** ConversationRelay sends the caller's words → Gemini decides which tool to call (or
answers directly) → the tool reads the catalog → the server turns the result into a Darija (or English)
sentence with prices in words → the words stream back to ConversationRelay, which speaks them.
If nothing is ready after 2 s, the agent says *"دقيقة نشوفلك..."* ("one moment, let me check").

## Twilio products used

| Product | How |
|---|---|
| Programmable Voice (US number) | Inbound calls, `<Connect><ConversationRelay>` |
| ConversationRelay | Deepgram nova-3 STT (`ar-DZ`, switched to `en-US` mid-call), Google Chirp3-HD TTS, `dtmfDetection`, interruptions, `language` message to switch language, `end` + `<Connect action>` for transfers |
| Voice JavaScript SDK + TwiML App | Browser test page (`/phone`) to test without international calls |

## How we chose the settings (measured)

| Question | Tested | Result |
|---|---|---|
| Which STT understands Darija? | Deepgram nova-3 `ar-DZ`, `fr-FR`, `multi`; Google `ar-DZ`, `fr-FR` | Deepgram `ar-DZ` wins: Darija well understood, French words kept (in Arabic letters). `multi` drifts to Portuguese/Spanish; `fr-FR` ignores Darija |
| Which voice? | Google Chirp3-HD Charon / Aoede, Amazon Polly Zayd / Hala, Google Wavenet | Chirp3-HD Charon sounds the most natural to Algerian ears and pronounces French part names acceptably |
| Spoken reference numbers? | 0 of 2 read correctly in any STT profile | References are typed on the keypad instead |
| Which LLM? | Gemini 3.5 Flash, 3.5 Flash-Lite, 3.1 Flash-Lite × thinking levels | Flash-Lite models, thinking `minimal`: 0.5 to 1.5 s per request on a good day (3.5 Flash: 21 to 85 s on the free tier). The same model can swing to 9+ s within a day, so every request is **hedged**: if 3.5 Flash-Lite has not answered after 2.5 s, the request also goes to 3.1 Flash-Lite and the first answer wins |

### Latency

Two Gemini requests per search turn (decide, then phrase the answer) took 3 to 9 s.
We now speak catalog results from templates, so each turn needs **one** request:
first words in **0.7 to 1.6 s** in live calls (logged per turn as `first_words_ms`).

## Run it

```bash
git clone https://github.com/abdlamid88-droid/darija-parts-phone-agent.git
cd darija-parts-phone-agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill in keys
python -m pytest -q tests       # 39 tests, no network needed
python chat.py                  # talk to the agent in the terminal (type * for English, #724255 for a reference)
python -m uvicorn app:app --port 8765
```

Expose the server over HTTPS (we use `tailscale funnel`; ngrok also works), then in Twilio set the
number's **"A call comes in"** webhook to `https://<PUBLIC_HOST>/twiml` (POST).
For the browser page, create a TwiML App with the same Voice URL and an API key (see `.env.example`).
`deploy/parts-voice-agent.service` runs it as a systemd user service.

| Path | What |
|---|---|
| `/twiml` | TwiML for incoming calls |
| `/ws` | ConversationRelay WebSocket |
| `/phone` | Browser test phone (password) |
| `/reservations` | Shop screen with live reservations (password, login box) |

## Project layout

```
app.py          call loop: ConversationRelay WebSocket, fillers, DTMF, language switch, handoff
agent.py        Gemini tool loop, hedged requests across two models, system prompt
catalog.py      search (fuzzy, Darija/French/English names), lookup, alternatives, reservations
replies.py      catalog results -> Darija/English sentences
prices.py       prices in Darija words (centimes or dinars)
languages.py    language packs (STT, TTS, greeting, fillers); add a pack for a new dialect
data/           build_catalog.py -> catalog.db (synthetic demo data)
tests/          39 tests (catalog, replies, prices, agent loop, voice flow with fakes)
chat.py, bench_*.py   text-mode agent and latency benchmarks
```

## Data

`data/catalog.db` is **synthetic**: 162 invented parts for the 15 Korean, Chevrolet and Suzuki models
most common in Algerian shops, with invented prices, stock and 6-digit shop references
(not manufacturer part numbers). Only aggregate patterns (which models dominate, price ranges per
category, share of out-of-stock lines) were taken from a real shop; no real records are included.

## Limitations and next steps

- Speech recognition of Darija is good but not perfect; the agent compensates by mapping to known
  cars and confirming implicitly. Browser microphones transcribe worse than phone lines.
- SMS confirmations need US A2P 10DLC registration; the next step is WhatsApp confirmations.
- A Gulf Arabic pack (Amazon Polly Zayd/Hala, Deepgram `ar-SA`) is a config change in `languages.py`.

## License

[MIT](LICENSE) © 2026 Abdelhamid Bali
