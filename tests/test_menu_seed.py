import json
from pathlib import Path


def test_menu_seed_includes_both_menus_and_known_prd_prices() -> None:
    source = json.loads(Path("data/menu_seed.json").read_text(encoding="utf-8"))
    items = {(item[0], item[2]): item[3] for item in source["items"]}
    assert items[("cevicheria", "Titanic Cevichero")] == 300
    assert items[("cevicheria", "Ceviche mixto")] == 70
    assert items[("carnes", "Buffet adulto, por persona")] == 159.99
    assert items[("carnes", "Titanic Parrillero (para compartir)")] == 599
    assert len([item for item in source["items"] if item[0] == "cevicheria"]) > 40
    assert len([item for item in source["items"] if item[0] == "carnes"]) > 30


def test_menu_seed_preserves_source_categories() -> None:
    categories = {item[2]: item[1] for item in json.loads(Path("data/menu_seed.json").read_text(encoding="utf-8"))["items"]}
    assert categories["Titanic Parrillero (para compartir)"] == "buffet"
    assert categories["Buffet adulto, por persona"] == "buffet"
    assert categories["Picaña ciudad de lago — Argentino, 400 gr"] == "carnes-plato"


def test_delivery_prices_are_not_seeded() -> None:
    source = json.loads(Path("data/menu_seed.json").read_text(encoding="utf-8"))
    assert all(len(item) < 6 or item[4] is not None for item in source["items"])
