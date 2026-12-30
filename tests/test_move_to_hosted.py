# Tests for db/move_to_hosted.py: copying the laptop's data to the hosted database.

from datetime import date

import pytest
import torch

import db.move_to_hosted as move
import ml.plate_scorer
from api.remote_scorer import MODEL_NAME
from db.database import connect, get_dish_vectors, get_meal_logs, get_menu, log_meal, save_menu, save_nutrition
from ml.recognizer import build_prompts, portion_prompts
from scraper.label_parser import NutritionLabel
from scraper.menu_parser import MenuItem

DAY = date(2026, 10, 12)
OLD = "11111111-1111-4111-8111-111111111111"
FRIEND = "22222222-2222-4222-8222-222222222222"
NEW = "33333333-3333-4333-8333-333333333333"
BANANA = NutritionLabel(
    name="Banana", serving_size="1 each", calories=109.8, protein_g=1.3, carbs_g=28.2, fat_g=0.4,
    sat_fat_g=None, sugar_g=None, fiber_g=None, sodium_mg=None, ingredients="", allergens=["Milk"],
)


@pytest.fixture
def hosted(conn, db_path, monkeypatch):
    """The hosted database: empty except for the one dish logged there to register the new device."""
    save_nutrition(conn, "111*1", BANANA)
    log_meal(conn, date(2026, 12, 30), "111*1", 1, device_id=NEW)
    monkeypatch.setattr(move, "DATABASE_URL", db_path)
    return conn


@pytest.fixture
def laptop_path(tmp_path):
    """The laptop's database: a menu, two meals logged by OLD and one by a friend."""
    path = str(tmp_path / "laptop.db")
    laptop = connect(path)
    save_nutrition(laptop, "111*1", BANANA)
    save_nutrition(laptop, "222*1", BANANA)
    save_menu(laptop, DAY, "South Campus", [MenuItem(name="Banana", recipe_id="222*1", station="Fruit", meal="Lunch")])
    log_meal(laptop, DAY, "111*1", 2, device_id=OLD)
    log_meal(laptop, DAY, "111*1", 2, device_id=OLD)  # the same dish again, a second real meal
    log_meal(laptop, DAY, "111*1", 5, device_id=FRIEND)
    laptop.close()
    return path


def run(laptop_path, *extra):
    return move.main(["--from-db", laptop_path, "--skip-vectors", *extra])


def test_moves_menus_nutrition_and_only_my_meals(hosted, laptop_path):
    assert run(laptop_path, "--old-device", OLD[:8], "--new-device", NEW[:8]) == 0

    assert get_menu(hosted, DAY, "South Campus")[0].nutrition == BANANA
    assert [log.servings for log in get_meal_logs(hosted, DAY, device_id=NEW)] == [2, 2]


def test_running_it_twice_adds_nothing(hosted, laptop_path, capsys):
    codes = ["--old-device", OLD[:8], "--new-device", NEW[:8]]
    run(laptop_path, *codes)
    run(laptop_path, *codes)
    assert "Meals: 0 added" in capsys.readouterr().out
    assert len(get_meal_logs(hosted, DAY, device_id=NEW)) == 2


def test_logging_still_works_after_the_move(hosted, laptop_path):
    run(laptop_path, "--old-device", OLD[:8], "--new-device", NEW[:8])
    assert log_meal(hosted, DAY, "222*1", 1, device_id=NEW) is not None


def test_a_wrong_code_copies_nothing(hosted, laptop_path, capsys):
    assert run(laptop_path, "--old-device", "99999999", "--new-device", NEW[:8]) == 1
    assert "No device with code" in capsys.readouterr().err
    assert get_menu(hosted, DAY, "South Campus") == []


def test_missing_file_is_an_error_and_is_not_created(hosted, tmp_path):
    assert run(str(tmp_path / "typo.db")) == 1
    assert not (tmp_path / "typo.db").exists()


def test_missing_address_is_a_clear_error(monkeypatch, laptop_path, capsys):
    monkeypatch.setattr(move, "DATABASE_URL", None)
    assert run(laptop_path) == 1
    assert "DATABASE_URL" in capsys.readouterr().err


def test_dish_names_are_prepared_on_the_laptop(hosted, laptop_path, monkeypatch):
    class FakeScorer:
        def __init__(self, model_name, device, cache_path):
            self.model_name = model_name

        def embed_texts(self, texts):
            return torch.ones(len(texts), 3)

    monkeypatch.setattr(ml.plate_scorer, "PlateScorer", FakeScorer)
    assert move.main(["--from-db", laptop_path]) == 0
    # Filed under the name the hosted API looks for: the dish itself, plus its three portion sizes.
    prompts = build_prompts(["Banana"]) + portion_prompts(["Banana"])
    assert set(get_dish_vectors(hosted, MODEL_NAME, prompts)) == set(prompts)
