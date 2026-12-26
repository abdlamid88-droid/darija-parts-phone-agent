"""
Voice server for the auto-parts phone agent (Twilio ConversationRelay + Gemini).

Modes (chosen per call):
- agent (default for phone calls): the caller talks to the Gemini parts agent.
- probe: STT/TTS test mode (reads back what it heard). Used during the early tests.

Entry points:
- Phone: Twilio number -> Voice webhook (POST) https://<PUBLIC_HOST>/twiml
- Browser: https://<PUBLIC_HOST>/phone (password protected), via a TwiML App
  whose Voice URL is https://<PUBLIC_HOST>/twiml (POST).

Log: transcripts.jsonl (or GET /results, browser login with the page password)
"""
import asyncio
import itertools
import json
import os
import secrets
import time
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.responses import HTMLResponse, JSONResponse, Response

from languages import DEFAULT_LANG, LANGS, SWITCH_KEY, language_message

load_dotenv()
PUBLIC_HOST = os.environ.get("PUBLIC_HOST", "localhost:8080")
LOG_FILE = Path(os.environ.get("LOG_FILE", "transcripts.jsonl"))
PAGE_PASSWORD = os.environ.get("TEST_PAGE_PASSWORD", "")
PHONE_MODE = os.environ.get("PHONE_MODE", "agent")          # agent | probe
AGENT_TURN = os.environ.get("AGENT_TURN", "timeout_1200")  # see TURN_PRESETS
STAFF_NUMBER = os.environ.get("STAFF_NUMBER", "")          # E.164; empty = no real transfer
FILLER_AFTER_S = float(os.environ.get("FILLER_AFTER_S", "2.0"))
TURN_TIMEOUT_S = float(os.environ.get("TURN_TIMEOUT_S", "9"))  # give up on a stuck Gemini call
INTERRUPT_SENSITIVITY = os.environ.get("INTERRUPT_SENSITIVITY", "low")  # low | medium | high
HERE = Path(__file__).parent

# Domain words help Deepgram nova-3 ("keyterms").
HINTS = os.environ.get(
    "HINTS",
    "plaquettes,disque,filtre à huile,filtre à air,amortisseur,embrayage,courroie,bougie,"
    "radiateur,alternateur,démarreur,triangle,rotule,roulement,bobine,thermostat,"
    "Rio,Cerato,Sportage,Picanto,Atos,i10,i20,Accent,Elantra,Aveo,Spark,Sail,Optra,Swift,Alto,"
    "Kia,Hyundai,Chevrolet,Suzuki,avant,arrière,"
    "أفيو,ريو,سبورتاج,بيكانتو,أتوس,أكسنت,إلانترا,سبارك,سايل,أوبترا,سويفت,ألتو,"
    "امورتيسور,بلاكيت,امبرياج,فيلتر,بوجي,ديسك",
)

# STT profiles: name -> (spoken label in French, ConversationRelay STT attributes)
PROFILES = {
    "dg_ar_dz": ("Deepgram, arabe algérien",
                 {"transcriptionProvider": "Deepgram", "speechModel": "nova-3-general",
                  "transcriptionLanguage": "ar-DZ"}),
    "google_ar_dz": ("Google, arabe algérien",
                     {"transcriptionProvider": "Google", "transcriptionLanguage": "ar-DZ"}),
    "dg_fr": ("Deepgram, français",
              {"transcriptionProvider": "Deepgram", "speechModel": "nova-3-general",
               "transcriptionLanguage": "fr-FR"}),
    "google_fr": ("Google, français",
                  {"transcriptionProvider": "Google", "transcriptionLanguage": "fr-FR"}),
    "dg_multi": ("Deepgram, détection automatique",
                 {"transcriptionProvider": "Deepgram", "speechModel": "nova-3-general",
                  "transcriptionLanguage": "multi"}),
}
TTS_PRESETS = {
    "fr": ("Français (défaut)", {"ttsLanguage": "fr-FR"}),
    "google_charon": ("Google Chirp3 HD Charon (homme)",
                      {"ttsProvider": "Google", "ttsLanguage": "ar-XA",
                       "voice": "ar-XA-Chirp3-HD-Charon"}),
    "google_aoede": ("Google Chirp3 HD Aoede (femme)",
                     {"ttsProvider": "Google", "ttsLanguage": "ar-XA",
                      "voice": "ar-XA-Chirp3-HD-Aoede"}),
    "polly_zayd": ("Amazon Zayd Neural (homme, golfe)",
                   {"ttsProvider": "Amazon", "ttsLanguage": "ar-AE", "voice": "Zayd-Neural"}),
    "polly_hala": ("Amazon Hala Neural (femme, golfe)",
                   {"ttsProvider": "Amazon", "ttsLanguage": "ar-AE", "voice": "Hala-Neural"}),
    "google_wavenet_b": ("Google Wavenet B (homme, standard)",
                         {"ttsProvider": "Google", "ttsLanguage": "ar-XA",
                          "voice": "ar-XA-Wavenet-B"}),
}
TURN_PRESETS = {
    "default": ("Défaut (rapide)", {}),
    "timeout_1200": ("Attendre 1.2 s", {"speechTimeout": "1200"}),
    "timeout_2000": ("Attendre 2 s", {"speechTimeout": "2000"}),
    "td_700": ("Turn Detection, silence 0.7 s",
               {"turnDetection": "true", "turnMinSilence": "700", "speechTimeout": "1200"}),
    "td_1200": ("Turn Detection, silence 1.2 s",
                {"turnDetection": "true", "turnMinSilence": "1200", "speechTimeout": "1600"}),
}
MODES = {"agent": "Agent (Gemini)", "probe": "Test STT/TTS"}

AGENT_GREETING = LANGS[DEFAULT_LANG]["greeting"]
PROBE_GREETING = "السلام عليكم، مرحبا بيك في محل قطع الغيار. واش راك تحوس عليه؟"
PROBE_REPLY = "فهمت: {text}. كاين حاجة أخرى؟"
FILLERS = LANGS[DEFAULT_LANG]["fillers"]
DTMF_LEN = 6  # shop references are 6 digits

_rotation = itertools.cycle(PROFILES)
_calls: dict[str, dict] = {}  # CallSid -> call settings

app = FastAPI()


def _log(record: dict) -> None:
    record["ts"] = datetime.now(timezone.utc).isoformat()
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(json.dumps(record, ensure_ascii=False), flush=True)


def _check_password(value: str | None) -> None:
    if not PAGE_PASSWORD or not secrets.compare_digest(value or "", PAGE_PASSWORD):
        raise HTTPException(status_code=403, detail="wrong or missing password")


_basic = HTTPBasic(realm="parts-agent")


def _require_login(creds: HTTPBasicCredentials = Depends(_basic)) -> None:
    """Browser login box (any user name, page password). Keeps the password out of URLs and logs."""
    if not PAGE_PASSWORD or not secrets.compare_digest(creds.password, PAGE_PASSWORD):
        raise HTTPException(status_code=401, detail="wrong password",
                            headers={"WWW-Authenticate": 'Basic realm="parts-agent"'})


def _pick(value: str | None, allowed: dict, default: str) -> str:
    return value if value in allowed else default


@app.api_route("/twiml", methods=["GET", "POST"])
async def twiml(request: Request) -> Response:
    form = await request.form() if request.method == "POST" else {}
    q = request.query_params
    call_sid = form.get("CallSid", "unknown")
    mode = _pick(form.get("mode") or q.get("mode"), MODES, PHONE_MODE)
    if mode == "agent":
        name = _pick(form.get("profile") or q.get("profile"), PROFILES, "dg_ar_dz")
        tts = _pick(form.get("tts") or q.get("tts"), TTS_PRESETS, "google_charon")
        turn = _pick(form.get("turn") or q.get("turn"), TURN_PRESETS, AGENT_TURN)
        greeting = AGENT_GREETING
    else:  # probe: browser params, or phone rotation through STT profiles
        name = _pick(form.get("profile") or q.get("profile") or next(_rotation), PROFILES, "dg_ar_dz")
        tts = _pick(form.get("tts") or q.get("tts"), TTS_PRESETS, "fr")
        turn = _pick(form.get("turn") or q.get("turn"), TURN_PRESETS, "default")
        greeting = (f"Test {PROFILES[name][0]}. Parlez après le bip... bip." if tts == "fr"
                    else PROBE_GREETING)
    _calls[call_sid] = {"mode": mode, "profile": name, "tts": tts, "turn_mode": turn}

    attrs = {
        "url": f"wss://{PUBLIC_HOST}/ws",
        "welcomeGreeting": greeting,
        "hints": HINTS,
        "dtmfDetection": "true",
        # Echo of the agent's own voice must not cut the greeting; the keypad (star) still can.
        "welcomeGreetingInterruptible": "dtmf",
        "interruptSensitivity": INTERRUPT_SENSITIVITY,
        **PROFILES[name][1],
        **TTS_PRESETS[tts][1],
        **TURN_PRESETS[turn][1],
    }
    attr_str = " ".join(f'{k}="{escape(v, quote=True)}"' for k, v in attrs.items())
    # action= is requested when the session ends (e.g. transfer to staff).
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Connect action="https://{PUBLIC_HOST}/handoff">'
        f"<ConversationRelay {attr_str} /></Connect></Response>"
    )
    _log({"event": "call_start", "call_sid": call_sid, **_calls[call_sid]})
    return Response(content=xml, media_type="application/xml")


@app.post("/handoff")
async def handoff(request: Request) -> Response:
    """Called by Twilio when the ConversationRelay session ends."""
    form = await request.form()
    data = form.get("HandoffData") or ""
    _log({"event": "handoff", "call_sid": form.get("CallSid"), "data": data[:300]})
    if "transfer" in data and STAFF_NUMBER:
        body = f"<Dial>{escape(STAFF_NUMBER)}</Dial>"
    else:
        body = "<Hangup/>"
    return Response(content=f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>',
                    media_type="application/xml")


async def _send_text(websocket: WebSocket, text: str, last: bool = True) -> None:
    await websocket.send_text(json.dumps({"type": "text", "token": text, "last": last}))


_DONE = object()


async def _agent_turn(websocket: WebSocket, agent, text: str, log: dict) -> bool:
    """Run one agent turn, streaming Gemini's words to Twilio as they arrive.

    If nothing is ready after FILLER_AFTER_S, a short filler is spoken first.
    Returns True if the agent asked for a transfer to staff.
    """
    before = len(agent.tool_calls())
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    def produce() -> None:  # runs in a worker thread
        try:
            for piece in agent.reply_stream(text):
                loop.call_soon_threadsafe(queue.put_nowait, piece)
        except Exception as e:  # noqa: BLE001 - report any Gemini/tool failure to the caller
            loop.call_soon_threadsafe(queue.put_nowait, e)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, _DONE)

    t0 = time.perf_counter()
    worker = asyncio.create_task(asyncio.to_thread(produce))
    filler_ms = first_ms = None
    pieces: list[str] = []
    error = None
    abandoned = False
    while True:
        if first_ms is None and filler_ms is None:
            wait = FILLER_AFTER_S
        elif first_ms is None:
            wait = max(0.1, TURN_TIMEOUT_S - (time.perf_counter() - t0))
        else:
            wait = TURN_TIMEOUT_S  # gap between pieces of an answer already started
        try:
            item = await asyncio.wait_for(queue.get(), timeout=wait)
        except asyncio.TimeoutError:
            if first_ms is None and filler_ms is None:
                fillers = LANGS[getattr(agent, "lang", DEFAULT_LANG)]["fillers"]
                await _send_text(websocket, fillers[log["turn"] % len(fillers)])
                filler_ms = round((time.perf_counter() - t0) * 1000)
                continue
            # Gemini is stuck: apologise instead of leaving the caller in silence.
            error, abandoned = f"timeout after {TURN_TIMEOUT_S}s", True
            break
        if item is _DONE:
            break
        if isinstance(item, Exception):
            error = repr(item)[:300]
            continue
        if first_ms is None:
            first_ms = round((time.perf_counter() - t0) * 1000)
        pieces.append(item)
        await _send_text(websocket, item, last=False)
    if not abandoned:
        await worker
    reply = "".join(pieces).strip()
    if not reply:
        reply = LANGS[getattr(agent, "lang", DEFAULT_LANG)]["not_understood"]
        await _send_text(websocket, reply, last=False)
    await _send_text(websocket, "", last=True)
    new_calls = agent.tool_calls()[before:]
    _log({**log, "event": "agent_reply", "reply": reply,
          "first_words_ms": first_ms, "total_ms": round((time.perf_counter() - t0) * 1000),
          "filler_ms": filler_ms, "steps": getattr(agent, "timings", []), "tools": new_calls,
          **({"error": error} if error else {})})
    return any(c.startswith("transfer_to_staff") for c in new_calls)


@app.websocket("/ws")
async def ws(websocket: WebSocket) -> None:
    await websocket.accept()
    call_sid, turn = "unknown", 0
    info = {"mode": "probe", "profile": "unknown", "tts": "fr", "turn_mode": "default"}
    agent, digits = None, ""
    try:
        while True:
            msg = json.loads(await websocket.receive_text())
            kind = msg.get("type")
            if kind == "setup":
                call_sid = msg.get("callSid", "unknown")
                info = _calls.get(call_sid, info)
                if info["mode"] == "agent":
                    from agent import PartsAgent  # imported lazily: probe mode needs no Gemini key
                    agent = PartsAgent(caller=msg.get("from", ""))
            elif kind in ("prompt", "dtmf"):
                if kind == "dtmf" and msg.get("digit") == SWITCH_KEY:
                    digits = ""
                    if agent is not None and agent.lang != "en":
                        await websocket.send_text(json.dumps(language_message("en")))
                        welcome = agent.set_language("en")
                        await _send_text(websocket, welcome)
                        _log({"event": "language_switch", "call_sid": call_sid, "to": "en"})
                    continue
                if kind == "dtmf":
                    digits += msg.get("digit", "")
                    if msg.get("digit") != "#" and len(digits) < DTMF_LEN:
                        continue  # keep collecting
                    typed, digits = digits.strip("#"), ""
                    if not typed:
                        continue  # a lone "#" or empty input: nothing to look up
                    text = f"[the caller typed on the keypad: {typed}]"
                else:
                    text = msg.get("voicePrompt", "")
                turn += 1
                log = {"call_sid": call_sid, **info, "turn": turn, "lang": msg.get("lang")}
                _log({**log, "event": "transcript" if kind == "prompt" else "dtmf", "text": text})
                if agent is None:
                    reply = (f"Phrase {turn}, reçue. Suivante." if info["tts"] == "fr"
                             else PROBE_REPLY.format(text=text))
                    await _send_text(websocket, reply)
                    continue
                if await _agent_turn(websocket, agent, text, log):
                    # Let the goodbye sentence play, then end the session -> /handoff.
                    await asyncio.sleep(4)
                    await websocket.send_text(json.dumps(
                        {"type": "end", "handoffData": json.dumps({"reason": "transfer"})}))
            elif kind == "interrupt":
                _log({"event": "interrupt", "call_sid": call_sid, "turn": turn,
                      "heard": msg.get("utteranceUntilInterrupt", "")[:200]})
            elif kind == "error":
                _log({"event": "error", "call_sid": call_sid, **info,
                      "description": msg.get("description")})
    except WebSocketDisconnect:
        _log({"event": "call_end", "call_sid": call_sid, **info, "turns": turn})


@app.get("/phone")
async def phone_page() -> HTMLResponse:
    return HTMLResponse((HERE / "phone.html").read_text(encoding="utf-8"))


@app.get("/options")
async def options() -> JSONResponse:
    return JSONResponse({
        "modes": MODES,
        "profiles": {k: v[0] for k, v in PROFILES.items()},
        "tts": {k: v[0] for k, v in TTS_PRESETS.items()},
        "turn": {k: v[0] for k, v in TURN_PRESETS.items()},
        "defaults": {"mode": "agent", "profile": "dg_ar_dz", "tts": "google_charon", "turn": AGENT_TURN},
    })


@app.post("/token")
async def token(request: Request) -> JSONResponse:
    body = await request.json()
    _check_password(body.get("password"))
    from twilio.jwt.access_token import AccessToken
    from twilio.jwt.access_token.grants import VoiceGrant

    try:
        tok = AccessToken(
            os.environ["TWILIO_ACCOUNT_SID"],
            os.environ["TWILIO_API_KEY_SID"],
            os.environ["TWILIO_API_KEY_SECRET"],
            identity="browser-tester",
            ttl=3600,
        )
        tok.add_grant(VoiceGrant(outgoing_application_sid=os.environ["TWIML_APP_SID"],
                                 incoming_allow=False))
    except KeyError as missing:
        raise HTTPException(status_code=500, detail=f"missing {missing} in .env")
    return JSONResponse({"token": tok.to_jwt()})


@app.get("/reservations")
async def reservations(_: None = Depends(_require_login)) -> HTMLResponse:
    """Shop-side view of reservations made by the phone agent (refreshes every 5 s)."""
    from catalog import list_reservations
    rows = list_reservations()
    def mask(n: str) -> str:  # hide the middle of phone numbers on screen
        return n[:4] + "•••" + n[-3:] if len(n) > 7 else n
    body = "".join(
        f"<tr><td>{escape(r['code'])}</td><td>{escape(r['created_at'][11:16])}</td>"
        f"<td>{escape(r['designation'])}</td><td>{escape(r['tier'])}</td><td>{r['quantity']}</td>"
        f"<td>{r['unit_price_dzd'] * r['quantity']} DA</td><td>{escape(mask(r['caller'] or ''))}</td></tr>"
        for r in rows) or "<tr><td colspan=7>No reservations yet</td></tr>"
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="5">
<title>Reservations</title><style>body{{font-family:system-ui,sans-serif;margin:2rem}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #ddd;padding:.5rem;text-align:left}}
th{{background:#f3f4f6}}</style></head><body><h1>Phone reservations</h1>
<table><tr><th>Code</th><th>Time (UTC)</th><th>Part</th><th>Tier</th><th>Qty</th><th>Total</th><th>Caller</th></tr>
{body}</table></body></html>"""
    return HTMLResponse(html)


@app.get("/results")
async def results(_: None = Depends(_require_login)) -> JSONResponse:
    if not LOG_FILE.exists():
        return JSONResponse([])
    rows = [json.loads(line) for line in LOG_FILE.read_text(encoding="utf-8").splitlines()]
    keep = ("transcript", "dtmf", "agent_reply", "interrupt", "handoff", "error")
    return JSONResponse([r for r in rows if r["event"] in keep])
