"""
Build the demo catalog (catalog.db) for the voice agent.

All rows are invented. Only aggregate patterns were borrowed from a real
Algerian parts shop: which car models dominate, typical retail price ranges
per category, share of out-of-stock lines (~40%), small stock quantities,
French upper-case designations with models separated by "/".

Shop references are invented 6-digit codes so callers can type them on the
phone keypad (DTMF). They are not manufacturer part numbers.

Run: python data/build_catalog.py  ->  data/catalog.db
"""
import random
import sqlite3
from pathlib import Path

SEED = 2027
OUT = Path(__file__).with_name("catalog.db")

# Car groups that share parts (as in the real shop, one line covers several models).
CARS = {
    "rio": ("KIA RIO", "كيا ريو"),
    "cerato": ("KIA CERATO", "كيا سيراتو"),
    "sportage": ("KIA SPORTAGE", "كيا سبورتاج"),
    "picanto": ("KIA PICANTO", "كيا بيكانتو"),
    "atos": ("HYUNDAI ATOS", "هيونداي أتوس"),
    "i10": ("HYUNDAI I10", "هيونداي i10"),
    "i20": ("HYUNDAI I20", "هيونداي i20"),
    "accent": ("HYUNDAI ACCENT", "هيونداي أكسنت"),
    "elantra": ("HYUNDAI ELANTRA", "هيونداي إلانترا"),
    "aveo": ("CHEVROLET AVEO", "شيفروليه أفيو"),
    "spark": ("CHEVROLET SPARK", "شيفروليه سبارك"),
    "sail": ("CHEVROLET SAIL", "شيفروليه سايل"),
    "optra": ("CHEVROLET OPTRA", "شيفروليه أوبترا"),
    "swift": ("SUZUKI SWIFT", "سوزوكي سويفت"),
    "alto": ("SUZUKI ALTO", "سوزوكي ألتو"),
}
FITMENTS = [  # groups of cars a single invented line fits
    ["rio"], ["rio", "accent"], ["cerato"], ["cerato", "elantra"], ["sportage"],
    ["picanto", "i10"], ["atos", "i10"], ["i20"], ["accent"], ["elantra"],
    ["aveo"], ["aveo", "optra"], ["spark"], ["sail"], ["optra"], ["swift"], ["alto", "swift"],
]

# category -> (French designation, Arabic name, Darija/phonetic aliases, retail range DZD, has AV/AR)
CATEGORIES = {
    "brake_pads": ("PLAQUETTE DE FREIN", "بلاقات الفرامل",
                   "بلاكيت,بلاكات,بلاكيت دفران,plaquettes,فرانات", (2400, 4500), True),
    "brake_discs": ("DISQUE DE FREIN", "ديسك الفرامل", "ديسك,ديسكات,disque,ديسك فران", (4600, 7500), True),
    "oil_filter": ("FILTRE A HUILE", "فلتر الزيت", "فيلتر زيت,فلتر ليل,filtre huile,فيلتر لويل", (750, 2500), False),
    "air_filter": ("FILTRE A AIR", "فلتر الهواء", "فيلتر لير,فلتر هوا,filtre air", (950, 2500), False),
    "fuel_filter": ("FILTRE A CARBURANT", "فلتر البنزين", "فيلتر ليصانص,فلتر المازوت,filtre gasoil", (2000, 5800), False),
    "spark_plug": ("BOUGIE D'ALLUMAGE", "شمعة الإشعال", "بوجي,بوجيات,bougie", (1800, 2900), False),
    "shock": ("AMORTISSEUR", "مساعد", "امورتيسور,لامورتيسور,امورتي,amortisseur", (3600, 7500), True),
    "clutch_kit": ("KIT EMBRAYAGE", "طقم الدبرياج", "امبرياج,لمبرياج,embrayage,كيت امبرياج", (12600, 22700), False),
    "timing_belt": ("COURROIE DE DISTRIBUTION", "سير التوزيع", "كوروا,كورويا,courroie,سير", (1100, 4500), False),
    "water_pump": ("POMPE A EAU", "مضخة الماء", "بومبا دلما,بومب الما,pompe a eau", (2400, 7700), False),
    "radiator": ("RADIATEUR", "رادياتور", "راديا,رادياتور,radiateur", (6000, 12800), False),
    "thermostat": ("THERMOSTAT", "ترموستا", "ترموستا,thermostat", (1250, 2200), False),
    "ball_joint": ("ROTULE DE DIRECTION", "روتيل", "روتيل,روطيل,rotule", (1800, 2700), False),
    "control_arm": ("TRIANGLE DE SUSPENSION", "ذراع التعليق", "تريونغل,ترينغل,triangle", (5800, 8100), True),
    "wheel_bearing": ("ROULEMENT DE ROUE", "رولمان العجلة", "رولمو,رولمان,roulement", (1500, 3500), True),
    "ignition_coil": ("BOBINE D'ALLUMAGE", "بوبينة", "بوبين,بوبينة,bobine", (2800, 6100), False),
    "alternator": ("ALTERNATEUR", "ألترناتور", "الترناتور,ديناموا,alternateur", (8000, 13700), False),
    "starter": ("DEMARREUR", "ديمارور", "ديمارور,démarreur", (10000, 12300), False),
}

TIERS = ["ORIGINE", "KOREA", "TAIWAN", "CHINE"]
TIER_FACTOR = {"ORIGINE": 1.35, "KOREA": 1.1, "TAIWAN": 0.95, "CHINE": 0.75}


def build() -> None:
    rnd = random.Random(SEED)
    OUT.unlink(missing_ok=True)
    db = sqlite3.connect(OUT)
    db.executescript("""
        CREATE TABLE products (
            id INTEGER PRIMARY KEY,
            shop_ref TEXT UNIQUE NOT NULL,      -- 6 digits, typed on the keypad
            category TEXT NOT NULL,
            designation_fr TEXT NOT NULL,       -- shop-style French designation
            name_ar TEXT NOT NULL,
            aliases TEXT NOT NULL,              -- Darija / phonetic spellings, comma-separated
            cars_fr TEXT NOT NULL,              -- e.g. "KIA RIO / HYUNDAI ACCENT"
            cars_ar TEXT NOT NULL,
            position TEXT,                      -- AV (front) / AR (rear) / NULL
            tier TEXT NOT NULL,                 -- ORIGINE / KOREA / TAIWAN / CHINE
            price_dzd INTEGER NOT NULL,
            stock_qty INTEGER NOT NULL
        );
        CREATE TABLE alternatives (
            product_id INTEGER REFERENCES products(id),
            alternative_id INTEGER REFERENCES products(id),
            note TEXT
        );
    """)
    refs: set[str] = set()

    def new_ref() -> str:
        while True:
            r = f"{rnd.randint(100000, 999999)}"
            if r not in refs:
                refs.add(r)
                return r

    pid = 0
    for cat, (fr, ar, aliases, (lo, hi), has_pos) in CATEGORIES.items():
        fitments = rnd.sample(FITMENTS, k=4)
        for cars in fitments:
            positions = ["AV", "AR"] if has_pos and rnd.random() < 0.5 else (["AV"] if has_pos else [None])
            for pos in positions:
                base = rnd.uniform(lo, hi)
                # Two quality tiers per line, so an out-of-stock one can have an alternative.
                t_main, t_alt = rnd.sample(TIERS, k=2)
                ids = []
                for tier in (t_main, t_alt):
                    pid += 1
                    price = int(round(base * TIER_FACTOR[tier] / 50) * 50)
                    out = rnd.random() < 0.4
                    qty = 0 if out else rnd.choice([1, 1, 2, 2, 3, 4, 5, 8])
                    cars_fr = " / ".join(CARS[c][0] for c in cars)
                    cars_ar = " / ".join(CARS[c][1] for c in cars)
                    designation = f"{fr} {pos + ' ' if pos else ''}{cars_fr}"
                    db.execute("INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                               (pid, new_ref(), cat, designation, ar, aliases, cars_fr, cars_ar,
                                pos, tier, price, qty))
                    ids.append(pid)
                db.execute("INSERT INTO alternatives VALUES (?,?,?)", (ids[0], ids[1], "same part, other brand"))
                db.execute("INSERT INTO alternatives VALUES (?,?,?)", (ids[1], ids[0], "same part, other brand"))
    db.commit()
    n, out = db.execute("SELECT COUNT(*), AVG(stock_qty = 0) FROM products").fetchone()
    print(f"{OUT.name}: {n} products, {out:.0%} out of stock")
    db.close()


if __name__ == "__main__":
    build()
