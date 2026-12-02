"""Unit tests for Hot Wheels casting normalization and priority tiers."""

from pathlib import Path

from app.classify import CastingClassifier, load_castings_from_csv, normalize_title
from app.models import Casting


def test_normalize_title_strips_noise() -> None:
    norm = normalize_title("Hot Wheels '94 Audi Avant Rs2 Die Cast Car- Yellow #123/250")
    assert "hot wheels" not in norm
    assert "die cast" not in norm
    assert "audi avant rs2" in norm


def test_classifier_assigns_tiers_1_2_and_3() -> None:
    castings = [
        Casting(1, "Nissan Skyline GT-R (R34)", 2025, "Mainline", False, False, "real"),
        Casting(2, "Bone Shaker", 2025, "Mainline", False, False, "fantasy"),
        Casting(3, "Circle Tracker", 2025, "Mainline", False, False, "fantasy"),
        Casting(4, "Porsche 911 GT3", 2025, "Treasure Hunt", True, False, "real"),
    ]
    clf = CastingClassifier(castings)

    # Tier 1: Treasure Hunt casting & Premium line keywords
    r_th = clf.classify("Hot Wheels Porsche 911 GT3 Die-Cast Toy Car")
    assert r_th.tier == 1
    assert r_th.casting_id == 4

    r_prem = clf.classify("Hot Wheels Premium Car Culture Nissan Skyline GT-R R34")
    assert r_prem.tier == 1

    # Tier 2: Mainline real car & unmatched default
    r_real = clf.classify("Hot Wheels Nissan Skyline GT-R R34 Blue")
    assert r_real.tier == 2
    assert r_real.casting_id == 1

    r_unknown = clf.classify("Hot Wheels Totally Unknown Experimental Prototype Car")
    assert r_unknown.tier == 2
    assert r_unknown.casting_id is None

    # Tier 3: Fantasy castings
    r_fantasy = clf.classify("Hot Wheels Circle Tracker die-cast toy car #237/250 - Light Blue")
    assert r_fantasy.tier == 3
    assert r_fantasy.casting_id == 3


def test_csv_seed_loads_real_and_fantasy() -> None:
    csv_path = Path(__file__).resolve().parent.parent / "data" / "castings.csv"
    castings = load_castings_from_csv(csv_path)
    assert len(castings) >= 100
    types = {c.car_type for c in castings}
    assert {"real", "fantasy"}.issubset(types)
