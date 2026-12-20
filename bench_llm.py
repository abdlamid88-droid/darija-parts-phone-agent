"""
Measure Gemini latency per model / thinking setting, to find why replies are slow.

Run: python bench_llm.py
Prints, for each combination: time, thinking tokens used, and any error (e.g. 429 rate limit).
"""
import os
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
client = genai.Client(
    api_key=os.environ["GEMINI_API_KEY"],
    # No silent retries: we want to SEE rate-limit errors instead of waiting.
    http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)),
)

MODELS = os.environ.get("BENCH_MODELS", "gemini-3.5-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",")
THINKING = ["low", "minimal", ""]
PROMPT = "رد بجملة وحدة بالدارجة: عندكم بلاكيت تاع كيا ريو؟"

for model in MODELS:
    for level in THINKING:
        cfg = {"max_output_tokens": 200}
        if level:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_level=level)
        t0 = time.perf_counter()
        try:
            r = client.models.generate_content(model=model, contents=PROMPT,
                                               config=types.GenerateContentConfig(**cfg))
            ms = (time.perf_counter() - t0) * 1000
            u = r.usage_metadata
            print(f"{model:28} thinking={level or 'default':8} {ms:7.0f} ms  "
                  f"thoughts={getattr(u, 'thoughts_token_count', None)}  out={u.candidates_token_count}  "
                  f"| {(r.text or '').strip()[:60]}")
        except Exception as e:  # show the real reason: 429, unknown model, bad thinking level...
            ms = (time.perf_counter() - t0) * 1000
            print(f"{model:28} thinking={level or 'default':8} {ms:7.0f} ms  ERROR: {str(e)[:120]}")
