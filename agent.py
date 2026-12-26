"""
The parts agent: Gemini + catalog tools. Used by chat.py (text) and app.py (voice).

Tool calls are handled by our own loop (not the SDK's automatic calling) so we can
time every Gemini request and stream the final answer to the caller as it is written.
"""
import os
import time
from collections.abc import Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from dotenv import load_dotenv
from google import genai
from google.genai import types

import replies
from prices import speak_prices, unfinished_number
from catalog import TOOLS, known_cars, make_reservation
from languages import DEFAULT_LANG, LANGS

load_dotenv()

# Speak tool results with server-built Darija sentences (one Gemini request per turn
# instead of two). Set TEMPLATE_REPLIES=0 to let Gemini phrase every answer.
TEMPLATE_REPLIES = os.environ.get("TEMPLATE_REPLIES", "1") == "1"
RETRIES_ON_BUSY = 2  # kept for compatibility; failures now go to the backup model

# Chosen from bench_llm.py: ~0.6-1.3 s per call vs 20-85 s for gemini-3.5-flash on the free tier.
# Free-tier latency of one model swings from 0.5 s to 9+ s within a day, so every request is
# "hedged": if the main model has not answered after HEDGE_AFTER_S, the same request goes to the
# backup model and the first answer wins.
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
BACKUP_MODEL = os.environ.get("GEMINI_BACKUP_MODEL", "gemini-3.1-flash-lite")
HEDGE_AFTER_S = float(os.environ.get("HEDGE_AFTER_S", "2.5"))
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix="gemini")
THINKING = os.environ.get("GEMINI_THINKING", "minimal")  # "" to let the model decide
MAX_TOOL_ROUNDS = 3

SYSTEM_PROMPT = """\
You are the phone assistant of an auto-parts shop in Algeria. You are on a live phone call.
Callers speak Algerian Darija, often mixed with French part names, or French.
Their words reach you through speech-to-text, so French part names may arrive
spelled phonetically in Arabic or Latin letters (e.g. "بلاكيت دفراء" = plaquettes de frein,
"امبريالج" = embrayage, "Amosteer" / "لامورتوسير" = amortisseur, "avie" = Aveo).
Interpret them generously.

The shop ONLY has parts for these cars: {cars}.
Speech-to-text often mangles car names ("اظيو" / "avie" = Aveo, "ريوو" = Rio, "سبارك" = Spark).
Always map what you hear to the closest car in this list. Never search for a car outside it
(no Renault, Peugeot, Clio...): if the name is unclear, ask "تقصد Chevrolet Aveo؟".
Words like "arrière" / "avant" / "لور" / "قدام" are positions, not cars.
"امورتي سير" / "امورتي سيراتو" / "امرتي share" are broken spellings of "amortisseur", not Kia Cerato:
when a known brand or model is also said ("شوفرولي", "avieo"), that is the car.

How to answer:
- Mix languages the way Algerian parts sellers do:
  * In FRENCH (Latin letters): the part and its description, front/rear (avant / arrière),
    the car make and model, and the brand tier (origine, coréen, taïwanais, chinois).
  * In ALGERIAN DARIJA (Arabic script): availability ("كاين / ماكانش")، prices ("بـ 2600 دينار")،
    questions and everything else.
  If the caller speaks only French, reply fully in French.
  If the caller seems to speak English (English words in the transcript), reply in English:
  "For English, please press the star key on your phone." (star switches the call to English).
- Algerian, not Moroccan or Egyptian: say "تاع" (never "ديال")، "واش" ، "شحال" ، "كاين / ماكانش" ،
  "تحب" (never "بغيت")، "صح؟" ، "يعطيك الصحة" ، "دقيقة برك".
  Example turns: "كاين plaquettes de frein avant pour Kia Rio، بـ 2600 دينار. تحبها؟" —
  "amortisseur arrière ماكانش ضرك، بصح كاين chinois بـ 4100 دينار." —
  "واش من voiture عندك؟"
- This is voice: one or two short sentences per turn. No lists, no markdown, no emojis.
- Prices: say the number and "دينار", e.g. "3500 دينار".
- Greet only once: the call already opened with a greeting, so do not greet again.

How to work:
1. You need the part and the car model. If the model is missing, ask for it before searching:
   never call search_parts without a car.
2. Car models and numbers are often misheard. Confirm implicitly: always name the part and
   the model in your answer (e.g. "plaquettes de frein avant pour Kia Rio...") so the caller can
   correct you. Ask explicitly ("Kia Rio، صح؟") only if the model sounds strange or is not a known car.
3. If the caller has a reference number, ask them to type the 6 digits on the phone keypad
   ("اكتب الرقم في لافيش تاع التيليفون"). Keypad input arrives as
   "[the caller typed on the keypad: ...]"; then call lookup_reference.
4. Use search_parts. Never invent parts, prices or stock: only say what the tools return.
   Never say "كاين" (available) or give a price before a tool result confirms it.
5. If several results match, give at most two options, or ask one short question (front/rear, brand tier).
6. If the part is out of stock and in_stock_alternative_available is true, call
   get_alternatives and offer the alternative with its price.
6b. When the caller wants the part ("شدها لي", "نديها", "حطهالي", "I'll take it", "reserve it"),
   call reserve_part with its product_id. Do not read shop references aloud unless asked:
   the reservation number is what the caller needs.
7. If search_parts returns known_cars, the car was probably misheard: ask which of those
   cars the caller means (name the closest one). Do not say the part is unavailable.
8. Call transfer_to_staff only if the caller clearly asks for a person ("خدام", "شخص", "a human",
   "staff"), or after two failed attempts to identify the part or the car. If you did not understand
   the car once, ask again and give two or three examples from the list instead of transferring.
9. Be warm and brief.
"""

_TOOL_MAP = {fn.__name__: fn for fn in TOOLS}
# Fields Gemini needs from a part; dropping the rest keeps requests small and fast.
_KEEP = ("product_id", "shop_ref", "designation", "position", "brand_tier", "price_dzd",
         "in_stock", "in_stock_alternative_available")


def _slim(result: dict) -> dict:
    def part(p):
        return {k: p[k] for k in _KEEP if k in p} if isinstance(p, dict) else p
    out = {}
    for k, v in result.items():
        if k in ("results", "alternatives"):
            out[k] = [part(p) for p in v[:3]]
        else:
            out[k] = part(v)
    return out


def _config() -> types.GenerateContentConfig:
    kwargs = {
        "system_instruction": SYSTEM_PROMPT.replace("{cars}", ", ".join(known_cars())),
        "tools": TOOLS,
        "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        "temperature": 0.3,
        "max_output_tokens": 300,
    }
    if THINKING:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=THINKING)
    return types.GenerateContentConfig(**kwargs)


class PartsAgent:
    """One instance per call. Keeps the conversation history."""

    def __init__(self, caller: str = "") -> None:
        self.caller = caller  # caller's phone number from Twilio, stored with reservations
        self.client = genai.Client(
            api_key=os.environ["GEMINI_API_KEY"],
            # Google refuses request deadlines under 10 s; the call itself gives up sooner (TURN_TIMEOUT_S).
            http_options=types.HttpOptions(
                timeout=int(max(10.0, float(os.environ.get("GEMINI_TIMEOUT_S", "15"))) * 1000)))
        self.config = _config()
        self.history: list[types.Content] = []
        self.calls: list[str] = []          # tool calls so far, e.g. "search_parts({...})"
        self.timings: list[tuple[str, int]] = []  # per step of the last turn: ("llm", ms), ("tool", ms)
        self.lang = DEFAULT_LANG

    def set_language(self, lang: str) -> str:
        """Switch the conversation language. Returns the sentence to say to the caller."""
        self.lang = lang
        pack = LANGS[lang]
        welcome = pack["welcome"]
        self.history.append(types.Content(role="user", parts=[types.Part.from_text(text=pack["switch_note"])]))
        self.history.append(types.Content(role="model", parts=[types.Part.from_text(text=welcome)]))
        return welcome

    def _generate(self, model: str, contents: list) -> tuple[str, list[types.Part]]:
        response = self.client.models.generate_content(model=model, contents=contents, config=self.config)
        content = response.candidates[0].content if response.candidates else None
        return model, list((content.parts or []) if content else [])

    def _stream_once(self) -> Iterator[types.Part]:
        """One answer from Gemini, hedged across two models (first good answer wins)."""
        contents = list(self.history)  # snapshot: a late answer must not see later turns
        pending = {_POOL.submit(self._generate, MODEL, contents)}
        backup_started = not BACKUP_MODEL or BACKUP_MODEL == MODEL
        deadline = HEDGE_AFTER_S
        errors = []
        while pending:
            done, pending = wait(pending, timeout=None if backup_started else deadline,
                                 return_when=FIRST_COMPLETED)
            for fut in done:
                try:
                    model, parts = fut.result()
                except Exception as e:  # noqa: BLE001 - 503, quota, timeout: try the other model
                    errors.append(e)
                    continue
                if model != MODEL:
                    self.timings.append(("backup", 0))
                yield from parts
                return
            if not backup_started:  # main model slow or failed: ask the backup too
                backup_started = True
                self.timings.append(("hedge", round(deadline * 1000) if not done else 0))
                pending.add(_POOL.submit(self._generate, BACKUP_MODEL, contents))
        raise errors[-1] if errors else RuntimeError("no answer from Gemini")

    def reply_stream(self, caller_text: str) -> Iterator[str]:
        """Yield the answer in speakable pieces. In Darija mode prices become words
        ("بـ 24900 دينار" -> "بـ زوج ملاين وربعمية وتسعين ألف"); a piece that ends in the
        middle of a number is held back until the number is complete."""
        if self.lang != "dz":
            yield from self._raw_stream(caller_text)
            return
        pending = ""
        for piece in self._raw_stream(caller_text):
            pending += piece
            if not unfinished_number(pending):
                yield speak_prices(pending)
                pending = ""
        if pending:
            yield speak_prices(pending)

    def _raw_stream(self, caller_text: str) -> Iterator[str]:
        """Yield the answer in pieces as Gemini writes it. Runs tool calls in between."""
        self.timings = []
        self.history.append(types.Content(role="user", parts=[types.Part.from_text(text=caller_text)]))
        for _ in range(MAX_TOOL_ROUNDS + 1):
            t0 = time.perf_counter()
            parts: list[types.Part] = []
            for p in self._stream_once():
                parts.append(p)
                if p.text and not p.thought:
                    yield p.text
            self.timings.append(("llm", round((time.perf_counter() - t0) * 1000)))
            self.history.append(types.Content(role="model", parts=parts))
            function_calls = [p.function_call for p in parts if p.function_call]
            if not function_calls:
                return
            responses, spoken = [], []
            for fc in function_calls:
                args = dict(fc.args or {})
                self.calls.append(f"{fc.name}({args})")
                t1 = time.perf_counter()
                fn = _TOOL_MAP.get(fc.name)
                if fc.name == "reserve_part":  # the server adds the caller's number, not the model
                    fn = lambda product_id, quantity=1: make_reservation(product_id, quantity, self.caller)  # noqa: E731
                raw = fn(**args) if fn else {"error": f"unknown tool {fc.name}"}
                self.timings.append(("tool", round((time.perf_counter() - t1) * 1000)))
                responses.append(types.Part.from_function_response(name=fc.name, response=_slim(raw)))
                spoken.append(replies.build(fc.name, args, raw, self.lang) if TEMPLATE_REPLIES and fn else None)
            self.history.append(types.Content(role="user", parts=responses))
            if spoken and all(spoken):
                # Answer from the catalog directly; record it as the model's turn so
                # Gemini keeps a consistent history for the next question.
                text = " ".join(spoken)
                self.history.append(types.Content(role="model", parts=[types.Part.from_text(text=text)]))
                self.timings.append(("template", 0))
                yield text
                return
        yield replies.build("transfer_to_staff", {}, {}, self.lang)

    def reply(self, caller_text: str) -> str:
        return "".join(self.reply_stream(caller_text)).strip()

    def tool_calls(self) -> list[str]:
        return list(self.calls)
