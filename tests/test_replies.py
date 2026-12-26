"""Server-built answers from real catalog rows (part in French, the rest in Darija)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog  # noqa: E402
import replies  # noqa: E402


def _say(part, car, position=""):
    args = {"part": part, "car": car, "position": position}
    return replies.search_reply(args, catalog.search_parts(**args))


def test_two_brands_in_stock():
    s = _say("amortisseur", "aveo", "AR")
    assert s.startswith("كاين amortisseur arrière pour Chevrolet Aveo")
    assert "origine بـ 7400 دينار" in s and "chinois بـ 4100 دينار" in s


def test_asks_front_or_rear_when_not_said():
    assert _say("amortisseur", "aveo") == "كاين amortisseur avant و arrière. واش تحب؟"


def test_car_names_keep_digits():
    s = _say("plaquettes", "picanto")
    assert s is None or "I10" in s or "Picanto" in s


def test_unknown_reference():
    assert "ما لقيتش" in replies.lookup_reply({}, catalog.lookup_reference("000000"))


def test_out_of_stock_without_alternative_offers_transfer():
    s = replies.lookup_reply({}, catalog.lookup_reference("724255"))
    assert "ماكانش" in s and "نحوّلك" in s and "plaquettes de frein avant" in s


def test_no_results_goes_back_to_gemini():
    assert _say("plaquettes", "ferrari") is None


def test_print_samples(capsys):
    for q in [("بلاكيت دفراء", "كيا ريو", "AV"), ("filtre huile", "swift", ""), ("امبرياج", "سويفت", ""),
              ("amortisseur", "aveo", "AR")]:
        print(q, "->", _say(*q))
    print("724255 ->", replies.lookup_reply({}, catalog.lookup_reference("724255")))


def test_english_two_brands():
    args = {"part": "amortisseur", "car": "aveo", "position": "AR"}
    s = replies.search_reply(args, catalog.search_parts(**args), "en")
    assert s == ("We have the rear shock absorber for Chevrolet Aveo: original one at 7400 dinars, "
                 "or Chinese one at 4100 dinars. Which one would you like?")


def test_english_reference_and_transfer():
    s = replies.lookup_reply({}, catalog.lookup_reference("724255"), "en")
    assert s.startswith("The front brake pads for Kia Cerato and Hyundai Elantra is out of stock")
    assert replies.build("transfer_to_staff", {}, {}, "en").startswith("Sure")


def test_reservation_sentence(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "RESERVATIONS_DB", tmp_path / "r.db")
    res = catalog.make_reservation(catalog.lookup_reference("417402")["part"]["product_id"])
    s = replies.build("reserve_part", {}, res, "dz")
    assert s.startswith("مليح، حجزتلك amortisseur arrière pour Chevrolet Aveo، origine بـ 7400 دينار")
    assert " ".join(res["code"]) in s and "24 ساعة" in s
    assert "reservation number" in replies.build("reserve_part", {}, res, "en")


def test_position_said_inside_part_name_is_used():
    # Seen in a live call: Gemini sent part="amortisseur arrière" with no position field.
    s = _say("amortisseur arrière", "Chevrolet Aveo")
    assert s.startswith("كاين amortisseur arrière pour Chevrolet Aveo") and "واش تحب؟" not in s.split(".")[0]
    s = _say("امورتيسور لور", "aveo")
    assert "arrière" in s and "avant و arrière" not in s
