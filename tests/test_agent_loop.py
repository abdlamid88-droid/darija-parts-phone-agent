"""Agent tool loop with a fake Gemini client (no network)."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent  # noqa: E402
from google.genai import types  # noqa: E402


def _response(*parts):
    return NS(candidates=[NS(content=types.Content(role="model", parts=list(parts)))])


class FakeModels:
    """First request: model asks for search_parts. Second: it answers in two text parts."""
    def __init__(self):
        self.requests = []

    def generate_content(self, model, contents, config):
        self.requests.append(list(contents))
        if len(self.requests) == 1:
            fc = types.Part.from_function_call(name="search_parts",
                                               args={"part": "plaquettes", "car": "rio", "position": "AV"})
            return _response(fc)
        return _response(types.Part.from_text(text="كاين، "), types.Part.from_text(text="بـ 2600 دينار."))


def test_template_reply_skips_second_request(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(agent, "TEMPLATE_REPLIES", True)
    a = agent.PartsAgent()
    a.client = NS(models=FakeModels())
    text = "".join(a.reply_stream("عندكم بلاكيت تاع ريو؟"))
    assert len(a.client.models.requests) == 1           # one Gemini request only
    assert [k for k, _ in a.timings] == ["llm", "tool", "template"]
    assert "ميتين وستين ألف" in text and "Rio" in text   # 2600 DA said in words
    assert "2600 دينار" in a.history[-1].parts[0].text  # Gemini's history keeps the digits


class BusyThenOk(FakeModels):
    def __init__(self):
        super().__init__()
        self.failed = False

    def generate_content(self, model, contents, config):
        if model == agent.MODEL:
            raise RuntimeError("503 UNAVAILABLE high demand")
        return _response(types.Part.from_text(text="واش من طوموبيل عندك؟"))


def test_main_model_error_goes_to_backup(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    a = agent.PartsAgent()
    a.client = NS(models=BusyThenOk())
    assert a.reply("عندكم بلاكيت؟") == "واش من طوموبيل عندك؟"
    assert ("backup", 0) in a.timings


class SlowMain:
    """Main model hangs; backup answers fast: the caller gets the backup's answer."""
    def generate_content(self, model, contents, config):
        if model == agent.MODEL:
            import time as _t
            _t.sleep(1.5)
            return _response(types.Part.from_text(text="slow main"))
        return _response(types.Part.from_text(text="fast backup"))


def test_slow_main_model_is_hedged(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(agent, "HEDGE_AFTER_S", 0.2)
    a = agent.PartsAgent()
    a.client = NS(models=SlowMain())
    import time as _t
    t0 = _t.perf_counter()
    assert a.reply("سلام") == "fast backup"
    assert _t.perf_counter() - t0 < 1.0
    assert ("backup", 0) in a.timings


def test_tool_round_trip_and_streaming(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(agent, "TEMPLATE_REPLIES", False)
    a = agent.PartsAgent()
    a.client = NS(models=FakeModels())
    pieces = list(a.reply_stream("عندكم بلاكيت تاع ريو؟"))
    assert pieces == ["كاين، ", "بـ ميتين وستين ألف."]
    assert a.tool_calls()[0].startswith("search_parts(")
    assert [k for k, _ in a.timings] == ["llm", "tool", "llm"]
    # the second request carried the (slimmed, max 3) tool result back to Gemini
    fr = a.client.models.requests[1][-1].parts[0].function_response
    assert fr.name == "search_parts" and len(fr.response["results"]) <= 3
    assert "cars_ar" not in fr.response["results"][0]


def test_set_language_english_uses_english_templates(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(agent, "TEMPLATE_REPLIES", True)
    a = agent.PartsAgent()
    a.client = NS(models=FakeModels())
    welcome = a.set_language("en")
    assert welcome.startswith("Hi!") and a.history[-2].parts[0].text.startswith("[The caller pressed star")
    text = "".join(a.reply_stream("brake pads for kia rio"))
    assert text.startswith("We have the front brake pads for Kia Rio")


def test_gemini_deadline_never_below_google_minimum(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("GEMINI_TIMEOUT_S", "8")
    a = agent.PartsAgent()
    assert a.client._api_client._http_options.timeout >= 10_000
