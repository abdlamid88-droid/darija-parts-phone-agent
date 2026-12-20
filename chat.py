"""
Text-mode test of the parts agent, before any phone call.

Run:  python chat.py
Type what a caller would say (Darija, French...). To simulate keypad digits,
type them after "#", e.g.  #724255.  Type "*" to switch to English (like the phone star key).
Type "q" to quit. Each reply shows the time to the first words, the total,
and every step (each Gemini request and each tool).
"""
import time

from agent import MODEL, PartsAgent


def main() -> None:
    agent = PartsAgent()
    print(f"Model: {MODEL}.  'q' to quit, '#123456' to simulate keypad digits.\n")
    seen = 0
    while True:
        try:
            said = input("المتصل> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if said.lower() in {"q", "quit", "exit"}:
            break
        if not said:
            continue
        if said == "*":
            print(f"الوكيل> {agent.set_language('en')}\n")
            continue
        if said.startswith("#"):
            said = f"[the caller typed on the keypad: {said[1:]}]"
        t0 = time.perf_counter()
        first_ms = None
        print("الوكيل> ", end="", flush=True)
        for piece in agent.reply_stream(said):
            if first_ms is None:
                first_ms = (time.perf_counter() - t0) * 1000
            print(piece, end="", flush=True)
        total = (time.perf_counter() - t0) * 1000
        steps = " + ".join(f"{k} {ms}" for k, ms in agent.timings)
        calls = agent.tool_calls()[seen:]
        seen = len(agent.tool_calls())
        print(f"\n        (first words {first_ms or 0:.0f} ms, total {total:.0f} ms = {steps}"
              + (f"; tools: {'; '.join(calls)}" if calls else "") + ")\n")


if __name__ == "__main__":
    main()
