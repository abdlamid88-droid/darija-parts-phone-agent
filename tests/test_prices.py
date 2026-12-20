"""Prices said in Darija words."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prices import say_price, speak_prices, unfinished_number  # noqa: E402


def test_centimes_style():
    assert say_price(24900, "centimes") == "زوج ملاين وربعمية وتسعين ألف"
    assert say_price(7400, "centimes") == "سبعمية وربعين ألف"
    assert say_price(2600, "centimes") == "ميتين وستين ألف"


def test_dinars_style():
    assert say_price(24900, "dinars") == "ربعة وعشرين ألف وتسعمية دينار"


def test_sentence_and_stream_guard():
    s = speak_prices("origine بـ 7400 دينار، ولا chinois بـ 4100 دينار.", "centimes")
    assert "7400" not in s and "سبعمية وربعين ألف" in s
    assert unfinished_number("بـ 24") and not unfinished_number("بـ 24900 دينار.")
