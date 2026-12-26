"""
Catalog tools for the voice agent. Pure Python + SQLite, no LLM.

The functions below are given to Gemini as tools. Their docstrings and type
hints become the tool descriptions, so keep them short and precise.
"""
import difflib
import random
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "catalog.db"
# Reservations are written to their own file so the catalog stays read-only.
RESERVATIONS_DB = Path(__file__).parent / "data" / "reservations.db"
HOLD_HOURS = 24

# English names, so callers in English mode can be matched too.
CATEGORY_EN = {
    "brake_pads": "brake pads", "brake_discs": "brake discs rotors", "oil_filter": "oil filter",
    "air_filter": "air filter", "fuel_filter": "fuel filter", "spark_plug": "spark plugs",
    "shock": "shock absorber shocks", "clutch_kit": "clutch kit", "timing_belt": "timing belt",
    "water_pump": "water pump", "radiator": "radiator", "thermostat": "thermostat",
    "ball_joint": "ball joint tie rod end", "control_arm": "control arm wishbone",
    "wheel_bearing": "wheel bearing", "ignition_coil": "ignition coil",
    "alternator": "alternator", "starter": "starter motor",
}

_AR_DIACRITICS = re.compile(r"[ؗ-ًؚ-ْـ]")


def _norm(text: str) -> str:
    """Lower-case, strip Arabic diacritics/tatweel, unify common letter variants."""
    t = _AR_DIACRITICS.sub("", (text or "").lower())
    t = re.sub("[إأآا]", "ا", t).replace("ة", "ه").replace("ى", "ي")
    t = t.replace("é", "e").replace("è", "e").replace("à", "a")
    return re.sub(r"[^\w\s]", " ", t).strip()


def _tokens(text: str) -> list[str]:
    return [w for w in _norm(text).split() if len(w) > 1]


def _connect() -> sqlite3.Connection:
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _best_ratio(word: str, candidates: list[str]) -> float:
    return max((difflib.SequenceMatcher(None, word, c).ratio() for c in candidates), default=0.0)


def _row_out(r: sqlite3.Row, db: sqlite3.Connection) -> dict:
    has_alt = db.execute(
        "SELECT 1 FROM alternatives a JOIN products q ON q.id = a.alternative_id "
        "WHERE a.product_id = ? AND q.stock_qty > 0", (r["id"],)).fetchone() is not None
    return {
        "product_id": r["id"],
        "shop_ref": r["shop_ref"],
        "category": r["category"],
        "designation": r["designation_fr"],
        "name_ar": r["name_ar"],
        "cars_ar": r["cars_ar"],
        "cars_fr": r["cars_fr"],
        "position_code": r["position"] or "",
        "position": {"AV": "قدامي", "AR": "لور"}.get(r["position"] or "", ""),
        "brand_tier": r["tier"],
        "price_dzd": r["price_dzd"],
        "in_stock": r["stock_qty"] > 0,
        "stock_qty": r["stock_qty"],
        "in_stock_alternative_available": has_alt,
    }


def known_cars() -> list[str]:
    """All car models the shop has parts for, e.g. ["Chevrolet Aveo", ...]."""
    db = _connect()
    names = {c.strip().title().replace("I10", "i10").replace("I20", "i20")
             for (cars,) in db.execute("SELECT DISTINCT cars_fr FROM products") for c in cars.split("/")}
    db.close()
    return sorted(names)


# Position words the caller may say inside the part name ("amortisseur arrière", "بلاكيت قدام")
_POSITION_WORDS = {
    "AR": ("arriere", "arrier", "arière", "rear", "back", "لور", "اللور", "لورانيين", "تالي", "خلفي", "الخلفي",
           "اريير", "ارير", "اريال"),
    "AV": ("avant", "front", "قدام", "القدام", "قدامي", "القدامي", "قداميين", "امامي", "الامامي", "افون"),
}


def infer_position(text: str) -> str:
    """'amortisseur arrière' -> 'AR'; '' when no position word is present."""
    words = set(_norm(text).split())
    for code, names in _POSITION_WORDS.items():
        if words & {_norm(n) for n in names}:
            return code
    return ""


def search_parts(part: str, car: str = "", position: str = "") -> dict:
    """Search the shop catalog for a car part.

    Args:
        part: the part as the caller described it, in French, Arabic or Darija
            (e.g. "plaquettes de frein", "بلاكيت", "امورتيسور").
        car: car make/model as said by the caller (e.g. "rio", "كيا ريو", "aveo"). Empty if unknown.
        position: "AV" for front, "AR" for rear, empty if not said.

    Returns:
        {"results": [...]} best matches first (max 5). Each result has shop_ref,
        designation, price_dzd, in_stock, stock_qty and in_stock_alternative_available.
    """
    position = (position or "").upper() or infer_position(part)
    pos_words = {_norm(n) for names in _POSITION_WORDS.values() for n in names}
    p_tokens = [w for w in _tokens(part) if w not in pos_words] or _tokens(part)
    c_tokens = _tokens(car)
    if not c_tokens:
        # Never guess the car: a price for the wrong car is worse than a question.
        return {"results": [], "count": 0,
                "note": "No car model given. Ask the caller for the car model before searching.",
                "known_cars": known_cars()}
    db = _connect()
    scored = []
    for r in db.execute("SELECT * FROM products"):
        part_words = _tokens(f"{r['designation_fr']} {r['name_ar']} {r['aliases'].replace(',', ' ')} "
                             f"{CATEGORY_EN.get(r['category'], '')}")
        car_words = _tokens(f"{r['cars_fr']} {r['cars_ar']}")
        part_score = sum(_best_ratio(w, part_words) for w in p_tokens) / max(len(p_tokens), 1)
        if part_score < 0.6:
            continue
        score = part_score
        if c_tokens:
            car_score = max(_best_ratio(w, car_words) for w in c_tokens)
            if car_score < 0.7:
                continue
            score += car_score
        if position and r["position"] and position.upper() != r["position"]:
            score -= 0.5
        score += 0.05 if r["stock_qty"] > 0 else 0  # prefer in-stock lines on ties
        scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    results = [_row_out(r, db) for _, r in scored[:5]]
    db.close()
    out = {"results": results, "count": len(results), "position_used": position}
    if not results and c_tokens:
        # Often the car name was misheard: give the model the list to pick the closest.
        out["note"] = "No match for this car. The shop only has parts for these models:"
        out["known_cars"] = known_cars()
    return out


def lookup_reference(shop_ref: str) -> dict:
    """Find a part by its 6-digit shop reference (typed on the keypad or read out).

    Args:
        shop_ref: the reference digits, e.g. "724255". Spaces and dashes are ignored.
    """
    digits = re.sub(r"\D", "", shop_ref or "")
    db = _connect()
    r = db.execute("SELECT * FROM products WHERE shop_ref = ?", (digits,)).fetchone()
    out = {"found": bool(r), "part": _row_out(r, db) if r else None, "searched": digits}
    db.close()
    return out


def get_alternatives(product_id: int) -> dict:
    """List in-stock alternatives for a part (same part, other brand/quality).

    Args:
        product_id: the product_id from a previous search or lookup result.
    """
    db = _connect()
    rows = db.execute(
        "SELECT q.* FROM alternatives a JOIN products q ON q.id = a.alternative_id "
        "WHERE a.product_id = ? AND q.stock_qty > 0", (int(product_id),)).fetchall()
    out = {"alternatives": [_row_out(r, db) for r in rows]}
    db.close()
    return out


def transfer_to_staff(reason: str) -> dict:
    """Hand the call to a human staff member. Use when the caller asks for a person,
    or when you cannot help after two attempts.

    Args:
        reason: one short sentence in English for the staff member.
    """
    # The voice server turns this into a real transfer; in text mode we just record it.
    return {"status": "transfer_requested", "reason": reason}


def reserve_part(product_id: int, quantity: int = 1) -> dict:
    """Reserve an in-stock part for the caller (held at the shop for 24 hours).
    Use when the caller wants to take/buy/hold a part ("شدها لي", "نديها", "reserve it").

    Args:
        product_id: the product_id from a previous search or lookup result.
        quantity: how many, default 1.
    """
    return make_reservation(product_id, quantity, caller="")


def _reservations() -> sqlite3.Connection:
    db = sqlite3.connect(RESERVATIONS_DB)
    db.execute("""CREATE TABLE IF NOT EXISTS reservations (
        code TEXT PRIMARY KEY, created_at TEXT, expires_at TEXT, caller TEXT,
        product_id INTEGER, shop_ref TEXT, designation TEXT, tier TEXT,
        quantity INTEGER, unit_price_dzd INTEGER)""")
    return db


def make_reservation(product_id: int, quantity: int = 1, caller: str = "") -> dict:
    """reserve_part with the caller's phone number added by the server (never by the model)."""
    quantity = max(1, int(quantity or 1))
    db = _connect()
    r = db.execute("SELECT * FROM products WHERE id = ?", (int(product_id),)).fetchone()
    part = _row_out(r, db) if r else None
    db.close()
    if not part:
        return {"reserved": False, "reason": "unknown product_id"}
    if part["stock_qty"] < quantity:
        return {"reserved": False, "reason": "not enough stock", "part": part}
    now = datetime.now(timezone.utc)
    rdb = _reservations()
    while True:
        code = f"{random.randint(1000, 9999)}"
        if not rdb.execute("SELECT 1 FROM reservations WHERE code = ?", (code,)).fetchone():
            break
    rdb.execute("INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?,?,?)",
                (code, now.isoformat(timespec="seconds"),
                 (now + timedelta(hours=HOLD_HOURS)).isoformat(timespec="seconds"), caller,
                 part["product_id"], part["shop_ref"], part["designation"], part["brand_tier"],
                 quantity, part["price_dzd"]))
    rdb.commit()
    rdb.close()
    return {"reserved": True, "code": code, "hold_hours": HOLD_HOURS, "quantity": quantity,
            "total_dzd": quantity * part["price_dzd"], "part": part}


def list_reservations(limit: int = 50) -> list[dict]:
    rdb = _reservations()
    rdb.row_factory = sqlite3.Row
    rows = [dict(r) for r in rdb.execute(
        "SELECT * FROM reservations ORDER BY created_at DESC LIMIT ?", (limit,))]
    rdb.close()
    return rows


TOOLS = [search_parts, lookup_reference, get_alternatives, reserve_part, transfer_to_staff]
