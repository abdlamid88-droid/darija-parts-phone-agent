"""
Say prices the way Algerians do, in Darija words, so the voice does not read bare digits.

Two styles (PRICE_STYLE in .env):
- "centimes" (default, street style): 24900 DA -> "زوج ملاين وربعمية وتسعين ألف"
  (1 "ألف" = 1000 centimes = 10 DA; 1 "مليون" = 10,000 DA)
- "dinars": 24900 DA -> "ربعة وعشرين ألف وتسعمية دينار"
"""
import os
import re

PRICE_STYLE = os.environ.get("PRICE_STYLE", "centimes")

UNITS = ["", "واحد", "زوج", "ثلاثة", "ربعة", "خمسة", "ستة", "سبعة", "ثمنية", "تسعة", "عشرة",
         "حداش", "طناش", "ثلطاش", "ربعطاش", "خمسطاش", "سطاش", "سبعطاش", "ثمنطاش", "تسعطاش"]
TENS = ["", "", "عشرين", "ثلاثين", "ربعين", "خمسين", "ستين", "سبعين", "ثمانين", "تسعين"]
HUNDREDS = ["", "مية", "ميتين", "ثلثمية", "ربعمية", "خمسمية", "ستمية", "سبعمية", "ثمنمية", "تسعمية"]
# Short forms used before "آلاف" / "ملاين" (3 to 10)
SHORT = {3: "ثلث", 4: "ربع", 5: "خمس", 6: "ست", 7: "سبع", 8: "ثمن", 9: "تسع", 10: "عشر"}


def _below_1000(n: int) -> str:
    parts = []
    h, rest = divmod(n, 100)
    if h:
        parts.append(HUNDREDS[h])
    if rest:
        if rest < 20:
            parts.append(UNITS[rest])
        else:
            t, u = divmod(rest, 10)
            parts.append(f"{UNITS[u]} و{TENS[t]}" if u else TENS[t])
    return " و".join(parts)


def _count(n: int, one: str, two: str, few: str, many: str) -> str:
    """n thousand / n million with Darija agreement."""
    if n == 1:
        return one
    if n == 2:
        return two
    if 3 <= n <= 10:
        return f"{SHORT[n]} {few}"
    # Compound numbers ending in 3..10 take the plural too: "ربعمية وعشرة آلاف"
    return f"{_below_1000(n)} {few if 3 <= n % 100 <= 10 else many}"


def _thousands(n: int) -> str:  # n in 1..999
    return _count(n, "ألف", "زوج آلاف", "آلاف", "ألف")


def _millions(n: int) -> str:
    return _count(n, "مليون", "زوج ملاين", "ملاين", "مليون")


def say_price(dzd: int, style: str | None = None) -> str:
    style = style or PRICE_STYLE
    dzd = int(dzd)
    if style == "dinars":
        th, rest = divmod(dzd, 1000)
        parts = [_thousands(th)] if th else []
        if rest:
            parts.append(_below_1000(rest))
        return " و".join(parts) + " دينار"
    centimes = dzd * 100
    mil, rest = divmod(centimes, 1_000_000)
    th, small = divmod(rest, 1000)
    parts = []
    if mil:
        parts.append(_millions(mil))
    if th:
        parts.append(_thousands(th))
    if small or not parts:  # amounts not on a 10 DA step: fall back to dinars
        return say_price(dzd, "dinars")
    return " و".join(parts)


_PRICE_RE = re.compile(r"(?:بـ\s*)?(\d[\d\s.,]*\d|\d)\s*(?:دينار|دج|DA\b)")


def speak_prices(text: str, style: str | None = None) -> str:
    """Replace '24900 دينار' / 'بـ 24900 دينار' in a sentence with words."""
    def repl(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(1))
        prefix = "بـ " if m.group(0).startswith("بـ") else ""
        return prefix + say_price(int(digits), style) if digits else m.group(0)
    return _PRICE_RE.sub(repl, text)


def unfinished_number(text: str) -> bool:
    """True if text ends in the middle of a number/price (wait for more before speaking)."""
    return bool(re.search(r"\d[\d\s.,]*$", text))
