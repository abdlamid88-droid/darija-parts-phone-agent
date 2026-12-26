"""Voice server flow tests with a fake agent (no Twilio, no Gemini)."""
import json
import sys
import time
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class FakeAgent:
    """Mimics PartsAgent: slow replies and a transfer when asked."""
    def __init__(self, caller=""):
        self.caller = caller
        self.calls, self.inputs = [], []
        self.lang = "dz"

    def set_language(self, lang):
        self.lang = lang
        return "Hi! English welcome."

    def reply(self, text):
        self.inputs.append(text)
        if "slow" in text:
            time.sleep(1.2)
        if "stuck" in text:
            time.sleep(3)
        if "موظف" in text:
            self.calls.append("transfer_to_staff({'reason': 'asked'})")
            return "مليح، راني نحوّلك لواحد من الخدامين."
        if "keypad" in text:
            self.calls.append("lookup_reference({'shop_ref': '724255'})")
        return f"ok: {text}"

    def reply_stream(self, text):
        out = self.reply(text)
        yield out[: len(out) // 2]
        yield out[len(out) // 2:]

    def tool_calls(self):
        return list(self.calls)


def _client(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "agent", types.SimpleNamespace(PartsAgent=FakeAgent))
    monkeypatch.setenv("LOG_FILE", str(tmp_path / "log.jsonl"))
    sys.modules.pop("app", None)
    import app
    app.FILLER_AFTER_S = 0.3
    from fastapi.testclient import TestClient
    return app, TestClient(app.app)


def _read_reply(ws):
    """Collect streamed tokens until last=True. Returns (tokens, full_text)."""
    tokens = []
    while True:
        m = json.loads(ws.receive_text())
        if m["type"] != "text":
            return tokens, m
        if m["last"]:
            return tokens, "".join(t for t in tokens)
        tokens.append(m["token"])


def _start(c, sid):
    r = c.post("/twiml", data={"CallSid": sid})  # phone call -> agent mode by default
    assert 'dtmfDetection="true"' in r.text and "Charon" in r.text and "/handoff" in r.text
    ws = c.websocket_connect("/ws").__enter__()
    ws.send_text(json.dumps({"type": "setup", "callSid": sid}))
    return ws


def test_fast_reply_no_filler(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    ws = _start(c, "CA1")
    ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "عندكم بلاكيت"}))
    tokens, full = _read_reply(ws)
    assert full == "ok: عندكم بلاكيت" and len(tokens) == 2


def test_slow_reply_sends_filler_first(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    ws = _start(c, "CA2")
    ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "slow question"}))
    filler = json.loads(ws.receive_text())
    assert filler["token"] in app.FILLERS and filler["last"] is True
    assert _read_reply(ws)[1] == "ok: slow question"


def test_dtmf_digits_collected_into_one_turn(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    ws = _start(c, "CA3")
    for d in "724255":
        ws.send_text(json.dumps({"type": "dtmf", "digit": d}))
    assert "724255" in _read_reply(ws)[1]


def test_lone_hash_is_ignored(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    ws = _start(c, "CA5")
    ws.send_text(json.dumps({"type": "dtmf", "digit": "#"}))
    ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "سلام"}))
    assert _read_reply(ws)[1] == "ok: سلام"


def test_transfer_ends_session(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(app.asyncio, "sleep", _no_sleep)
    ws = _start(c, "CA4")
    ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "نحب نهدر مع موظف"}))
    assert "نحوّلك" in _read_reply(ws)[1]
    end = json.loads(ws.receive_text())
    assert end["type"] == "end" and "transfer" in end["handoffData"]
    r = c.post("/handoff", data={"CallSid": "CA4", "HandoffData": end["handoffData"]})
    assert "<Hangup/>" in r.text  # no STAFF_NUMBER configured


async def _no_sleep(_):
    return None


def test_star_switches_to_english(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    ws = _start(c, "CA6")
    ws.send_text(json.dumps({"type": "dtmf", "digit": "*"}))
    lang_msg = json.loads(ws.receive_text())
    assert lang_msg["type"] == "language" and lang_msg["transcriptionLanguage"] == "en-US"
    assert lang_msg["voice"].startswith("en-US") and lang_msg["transcriptionProvider"] == "Deepgram"
    assert json.loads(ws.receive_text())["token"] == "Hi! English welcome."
    # a second star does nothing; the next question still works
    ws.send_text(json.dumps({"type": "dtmf", "digit": "*"}))
    ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "brake pads for Rio"}))
    assert _read_reply(ws)[1] == "ok: brake pads for Rio"


def test_reservations_page_uses_login_box_not_url(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(app, "PAGE_PASSWORD", "secret-pw")
    import catalog
    monkeypatch.setattr(catalog, "RESERVATIONS_DB", tmp_path / "r.db")  # don't touch data/
    assert c.get("/reservations").status_code == 401
    assert c.get("/reservations?key=secret-pw").status_code == 401  # old URL style no longer works
    assert c.get("/reservations", auth=("shop", "wrong")).status_code == 401
    assert c.get("/reservations", auth=("shop", "secret-pw")).status_code == 200


def test_stuck_gemini_gets_an_apology_not_silence(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(app, "TURN_TIMEOUT_S", 1.0)
    ws = _start(c, "CA9")
    ws.send_text(json.dumps({"type": "prompt", "voicePrompt": "stuck question"}))
    filler = json.loads(ws.receive_text())
    assert filler["token"] in app.LANGS["dz"]["fillers"]
    assert _read_reply(ws)[1] == app.LANGS["dz"]["not_understood"]


def test_twiml_protects_greeting_from_echo(monkeypatch, tmp_path):
    app, c = _client(monkeypatch, tmp_path)
    r = c.post("/twiml", data={"CallSid": "CA10"})
    assert 'welcomeGreetingInterruptible="dtmf"' in r.text and 'interruptSensitivity="low"' in r.text
    assert "سيراتو" not in r.text
