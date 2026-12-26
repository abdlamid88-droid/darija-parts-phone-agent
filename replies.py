"""
Answers built straight from tool results, so the caller hears them without a second
Gemini request. Prices and stock are read from the catalog as-is.

"dz" style (as Algerian parts sellers talk): the part, its description, the car and the
brand tier stay in French; availability ("كاين / ماكانش"), prices and questions in Darija.
e.g. "كاين amortisseur arrière pour Chevrolet Aveo: origine بـ 7400 دينار، ولا chinois بـ 4100 دينار."
"en" style: plain short English for callers who pressed star.

Each builder returns a sentence, or None when the result needs Gemini's judgment.
"""
import catalog

PART = {
    "fr": {
        "brake_pads": "plaquettes de frein", "brake_discs": "disques de frein",
        "oil_filter": "filtre à huile", "air_filter": "filtre à air", "fuel_filter": "filtre à carburant",
        "spark_plug": "bougies d'allumage", "shock": "amortisseur", "clutch_kit": "kit d'embrayage",
        "timing_belt": "courroie de distribution", "water_pump": "pompe à eau", "radiator": "radiateur",
        "thermostat": "thermostat", "ball_joint": "rotule de direction",
        "control_arm": "triangle de suspension", "wheel_bearing": "roulement de roue",
        "ignition_coil": "bobine d'allumage", "alternator": "alternateur", "starter": "démarreur",
    },
    "en": {
        "brake_pads": "brake pads", "brake_discs": "brake discs", "oil_filter": "oil filter",
        "air_filter": "air filter", "fuel_filter": "fuel filter", "spark_plug": "spark plugs",
        "shock": "shock absorber", "clutch_kit": "clutch kit", "timing_belt": "timing belt",
        "water_pump": "water pump", "radiator": "radiator", "thermostat": "thermostat",
        "ball_joint": "steering ball joint", "control_arm": "control arm",
        "wheel_bearing": "wheel bearing", "ignition_coil": "ignition coil",
        "alternator": "alternator", "starter": "starter motor",
    },
}
TIER = {"fr": {"ORIGINE": "origine", "KOREA": "coréen", "TAIWAN": "taïwanais", "CHINE": "chinois"},
        "en": {"ORIGINE": "original", "KOREA": "Korean", "TAIWAN": "Taiwanese", "CHINE": "Chinese"}}
POS = {"fr": {"AV": "avant", "AR": "arrière"}, "en": {"AV": "front", "AR": "rear"}}

# Sentence templates per language. {what} = part + position + car, {offer} = tier + price.
SAY = {
    "dz": {
        "two": "كاين {what}: {a}، ولا {b}. واش من واحد تحب؟",
        "one": "كاين {what}، {a}. تحبها؟",
        "alt": "{what} ماكانش ضرك، بصح كاين {a}. تحبها؟",
        "none": "{what} ماكانش ضرك في الستوك، وماكانش بديل. تحب نحوّلك لواحد من الخدامين؟",
        "which_pos": "كاين {part} avant و arrière. واش تحب؟",
        "no_ref": "ما لقيتش الرقم {digits}. تقدر تعاود تكتبو؟",
        "transfer": "مليح، راني نحوّلك لواحد من الخدامين. دقيقة برك.",
        "reserved": "مليح، حجزتلك {what}، {a}. رقم الحجز {code}، نخليوهالك {hours} ساعة في المحل.",
        "not_reserved": "سمحلي، {what} ماكانش في الستوك باش نحجزها.",
        "offer": "{tier} بـ {price} دينار", "for": "pour", "and": " et ",
    },
    "en": {
        "two": "We have the {what}: {a}, or {b}. Which one would you like?",
        "one": "We have the {what}, {a}. Would you like it?",
        "alt": "The {what} is out of stock right now, but we have a {a}. Would you like it?",
        "none": "The {what} is out of stock and there is no alternative. Shall I transfer you to a staff member?",
        "which_pos": "We have {part} for the front and the rear. Which one do you need?",
        "no_ref": "I couldn't find reference {digits}. Could you type it again?",
        "transfer": "Sure, I'm transferring you to a staff member. One moment.",
        "reserved": "Done, I reserved the {what}, {a}. Your reservation number is {code}. "
                    "We'll hold it at the shop for {hours} hours.",
        "not_reserved": "Sorry, the {what} is not in stock, so I can't reserve it.",
        "offer": "{tier} one at {price} dinars", "for": "for", "and": " and ",
    },
}


def _words(lang: str) -> str:
    return "en" if lang == "en" else "fr"  # part names: French in Darija mode


def _cars(p: dict, lang: str) -> str:
    """'KIA RIO / HYUNDAI ACCENT' -> 'Kia Rio et Hyundai Accent'"""
    names = [" ".join(w if any(c.isdigit() for c in w) else w.capitalize() for w in car.split())
             for car in p["cars_fr"].split(" / ")]
    return SAY[lang]["and"].join(names)


def _what(p: dict, lang: str) -> str:
    w = _words(lang)
    part = PART[w].get(p["category"], p["designation"].lower())
    pos = POS[w].get(p.get("position_code", ""), "")
    if lang == "en":  # "rear shock absorber for Chevrolet Aveo"
        return " ".join(x for x in (pos, part, SAY[lang]["for"], _cars(p, lang)) if x)
    return " ".join(x for x in (part, pos, SAY[lang]["for"], _cars(p, lang)) if x)


def _offer(p: dict, lang: str) -> str:
    tier = TIER[_words(lang)].get(p["brand_tier"], p["brand_tier"].lower())
    return SAY[lang]["offer"].format(tier=tier, price=p["price_dzd"])


def _alternative(p: dict) -> dict | None:
    alts = catalog.get_alternatives(p["product_id"])["alternatives"]
    return alts[0] if alts else None


def _about_one_line(rows: list[dict], lang: str) -> str:
    """Rows are the same part for the same car (different brand tiers)."""
    say = SAY[lang]
    in_stock = [r for r in rows if r["in_stock"]]
    what = _what(rows[0], lang)
    if len(in_stock) >= 2:
        a, b = sorted(in_stock, key=lambda r: -r["price_dzd"])[:2]
        return say["two"].format(what=what, a=_offer(a, lang), b=_offer(b, lang))
    if len(in_stock) == 1:
        return say["one"].format(what=what, a=_offer(in_stock[0], lang))
    alt = _alternative(rows[0])
    if alt:
        return say["alt"].format(what=what, a=_offer(alt, lang))
    return say["none"].format(what=what)


def search_reply(args: dict, result: dict, lang: str = "dz") -> str | None:
    rows = result.get("results", [])
    if not rows:
        return None  # let Gemini ask which car, or offer a transfer
    top = [r for r in rows if r["designation"] == rows[0]["designation"]]
    positions = {r["position_code"] for r in rows if r["category"] == rows[0]["category"]
                 and r["cars_fr"] == rows[0]["cars_fr"]} - {""}
    asked_position = args.get("position") or result.get("position_used") or ""
    if asked_position:
        rows = [r for r in rows if r["position_code"] in ("", asked_position.upper())] or rows
        top = [r for r in rows if r["designation"] == rows[0]["designation"]]
    elif len(positions) > 1:
        part = PART[_words(lang)].get(rows[0]["category"], rows[0]["designation"].lower())
        return SAY[lang]["which_pos"].format(part=part)
    return _about_one_line(top, lang)


def lookup_reply(args: dict, result: dict, lang: str = "dz") -> str | None:
    if not result.get("found"):
        return SAY[lang]["no_ref"].format(digits=" ".join(result.get("searched", "")))
    return _about_one_line([result["part"]], lang)


def transfer_reply(args: dict, result: dict, lang: str = "dz") -> str:
    return SAY[lang]["transfer"]


def reserve_reply(args: dict, result: dict, lang: str = "dz") -> str | None:
    part = result.get("part")
    if not part:
        return None
    what = _what(part, lang)
    if not result.get("reserved"):
        return SAY[lang]["not_reserved"].format(what=what)
    code = " ".join(result["code"])  # read digit by digit
    return SAY[lang]["reserved"].format(what=what, a=_offer(part, lang), code=code,
                                        hours=result["hold_hours"])


BUILDERS = {"search_parts": search_reply, "lookup_reference": lookup_reply,
            "reserve_part": reserve_reply, "transfer_to_staff": transfer_reply}


def build(name: str, args: dict, result: dict, lang: str = "dz") -> str | None:
    fn = BUILDERS.get(name)
    return fn(args, result, lang if lang in SAY else "dz") if fn else None
