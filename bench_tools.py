"""
Time a full tool round trip (request 1 -> search -> request 2) per model / thinking level.

Run: python bench_tools.py
Each combination runs 3 times. llm1 = Gemini decides to search, llm2 = Gemini answers
from the search result (the slow step we want to fix).
"""
import os
import time

import agent

COMBOS = [
    ("gemini-3.1-flash-lite", "minimal"),
    ("gemini-3.1-flash-lite", ""),
    ("gemini-3.1-flash-lite", "low"),
    ("gemini-3.5-flash-lite", "minimal"),
    ("gemini-3.5-flash-lite", ""),
]
QUESTION = "نحوس على امورتيسور لور تاع افيو"

for model, thinking in COMBOS:
    agent.MODEL, agent.THINKING = model, thinking
    for i in range(3):
        a = agent.PartsAgent()
        t0 = time.perf_counter()
        try:
            text = a.reply(QUESTION)
            steps = " + ".join(f"{k} {ms}" for k, ms in a.timings)
            print(f"{model:24} thinking={thinking or 'default':8} run{i + 1}: "
                  f"total {(time.perf_counter() - t0) * 1000:6.0f} ms = {steps}  | {text[:50]}")
        except Exception as e:  # show rate limits or rejected settings
            print(f"{model:24} thinking={thinking or 'default':8} run{i + 1}: ERROR {str(e)[:120]}")
