"""Catalog tool tests (no network). Run: python -m pytest -q"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import catalog  # noqa: E402


def test_darija_phonetic_brake_pads_for_rio():
    res = catalog.search_parts("بلاكيت دفراء", "كيا ريو")["results"]
    assert res, "expected matches"
    assert "PLAQUETTE" in res[0]["designation"] and "RIO" in res[0]["designation"]


def test_french_and_latin_car_name():
    res = catalog.search_parts("amortisseur", "aveo")["results"]
    assert res and all("AMORTISSEUR" in r["designation"] for r in res)
    assert all("AVEO" in r["designation"] for r in res)


def test_unknown_car_returns_nothing():
    assert catalog.search_parts("plaquettes", "ferrari")["count"] == 0


def test_lookup_reference_ignores_spaces():
    db = sqlite3.connect(catalog.DB_PATH)
    ref = db.execute("SELECT shop_ref FROM products LIMIT 1").fetchone()[0]
    spaced = " ".join(ref)
    out = catalog.lookup_reference(spaced)
    assert out["found"] and out["part"]["shop_ref"] == ref


def test_out_of_stock_part_has_in_stock_alternative():
    db = sqlite3.connect(catalog.DB_PATH)
    pid = db.execute(
        "SELECT p.id FROM products p JOIN alternatives a ON a.product_id = p.id "
        "JOIN products q ON q.id = a.alternative_id WHERE p.stock_qty = 0 AND q.stock_qty > 0 LIMIT 1"
    ).fetchone()[0]
    alts = catalog.get_alternatives(pid)["alternatives"]
    assert alts and all(a["in_stock"] for a in alts)


def test_english_part_names_match():
    res = catalog.search_parts("shock absorber", "aveo", "AR")["results"]
    assert res and "AMORTISSEUR" in res[0]["designation"] and "AVEO" in res[0]["designation"]


def test_no_car_means_no_guess():
    out = catalog.search_parts("amortisseur", "")
    assert out["count"] == 0 and "Ask the caller" in out["note"] and out["known_cars"]


def test_reservation_in_stock_and_refused_when_out(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "RESERVATIONS_DB", tmp_path / "r.db")
    ok = catalog.make_reservation(catalog.lookup_reference("417402")["part"]["product_id"], 1, "+213555123456")
    assert ok["reserved"] and len(ok["code"]) == 4 and ok["total_dzd"] == 7400
    rows = catalog.list_reservations()
    assert rows[0]["code"] == ok["code"] and rows[0]["caller"] == "+213555123456"
    out = catalog.make_reservation(catalog.lookup_reference("724255")["part"]["product_id"])
    assert out["reserved"] is False and out["reason"] == "not enough stock"


def test_infer_position():
    assert catalog.infer_position("amortisseur arrière") == "AR"
    assert catalog.infer_position("بلاكيت قدام") == "AV"
    assert catalog.infer_position("filtre à huile") == ""
