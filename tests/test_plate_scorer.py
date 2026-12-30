# Tests for ml/plate_scorer.py and its warm-up in api/deps.py. The real SigLIP is never
# loaded: FakeModelScorer replaces only the two methods that run the model.

import threading
from datetime import date
from pathlib import Path

import numpy as np
import pytest
import torch
from PIL import Image

import api.deps
import api.main
from api.server import create_server
from db.database import connect, save_menu, save_nutrition
from fastapi.testclient import TestClient
from ml.plate_scorer import (
    CPU_MODEL, GPU_MODEL, PlateScorer, load_embeddings, pick_model, plate_tiles, save_embeddings,
)
from ml.votes import average_votes
from ml.recognizer import rank_menu_items
from scraper.label_parser import NutritionLabel
from scraper.menu_parser import MenuItem

FOODS = ["Rice", "Tacos", "Salad"]


class FakeModelScorer(PlateScorer):
    """A "model" where a view's center color says which food it shows: white = Rice, red = Tacos, green = Salad."""

    def __init__(self, cache_path=None) -> None:
        self.scale = 100.0
        self.encoded_texts: list[str] = []
        self.photos_read = 0
        self._set_up_memory(cache_path)

    def _encode_images(self, images):
        self.photos_read += 1
        palette = {(255, 255, 255): 0, (255, 0, 0): 1, (0, 128, 0): 2}
        return torch.eye(3)[[palette[im.getpixel((im.width // 2, im.height // 2))] for im in images]]

    def _encode_texts(self, texts):
        self.encoded_texts += texts
        return torch.stack([torch.eye(3)[next((i for i, f in enumerate(FOODS) if f in t), 0)] for t in texts])


@pytest.fixture
def plate():
    """A white (Rice) plate with a small red (Tacos) corner."""
    image = Image.new("RGB", (100, 100), "white")
    image.paste("red", (0, 0, 40, 40))
    return image


def test_tiles_are_overlapping_squares_from_the_center():
    # 100 x 200 photo: the center square is rows 50-150, so all 9 tiles are 50 x 50.
    image = Image.new("RGB", (100, 200), "black")
    image.paste("white", (0, 50, 100, 150))
    tiles = plate_tiles(image)
    assert [t.size for t in tiles] == [(50, 50)] * 9
    assert all(t.getextrema() == ((255, 255),) * 3 for t in tiles)  # none reach outside the square


def test_a_food_in_one_corner_is_found(plate):
    # The whole photo looks like Rice; only a tile sees the Tacos. It must beat Salad, which no view sees.
    guesses = rank_menu_items(plate, ["Salad", "Rice", "Tacos"], FakeModelScorer())
    assert [g.name for g in guesses] == ["Rice", "Tacos", "Salad"]
    assert guesses[1].score == pytest.approx(0.1)  # 1 of the 10 views


def test_votes_are_probabilities_even_when_scores_are_extreme():
    votes = average_votes(np.eye(2), np.eye(2), 1000.0)
    assert np.exp(votes).tolist() == pytest.approx([0.5, 0.5])
    assert np.isfinite(average_votes(np.eye(1, 2), np.eye(2), 1000.0)).all()  # no log(0)


def test_dish_names_and_the_photo_are_encoded_once(plate):
    scorer = FakeModelScorer()
    scorer.score(plate, ["Rice", "Tacos"])
    scorer.score(plate, ["Tacos", "Salad"])  # same photo, one new name
    assert scorer.encoded_texts == ["Rice", "Tacos", "Salad"]
    assert scorer.photos_read == 1
    scorer.score(plate.copy(), ["Rice"])  # a different photo must be read again
    assert scorer.photos_read == 2


def test_no_texts_gives_no_scores(plate):
    assert FakeModelScorer().score(plate, []) == []


def test_embeddings_survive_a_restart(tmp_path, plate):
    path = tmp_path / "names.pt"
    before = FakeModelScorer(path).score(plate, FOODS)
    restarted = FakeModelScorer(path)
    assert restarted.score(plate, FOODS) == before
    assert restarted.encoded_texts == []
    assert [p.name for p in tmp_path.iterdir()] == ["names.pt"]  # no temporary files left


def test_a_damaged_embeddings_file_is_ignored(tmp_path):
    path = tmp_path / "names.pt"
    path.write_bytes(b"not an embeddings file")
    assert load_embeddings(path) == {}
    assert load_embeddings(tmp_path / "missing.pt") == {}


def test_failing_to_save_embeddings_does_not_crash(tmp_path):
    (tmp_path / "file").write_text("")  # a file where a folder is needed
    save_embeddings(tmp_path / "file" / "names.pt", {"Rice": torch.zeros(3)})


def test_model_choice(monkeypatch):
    monkeypatch.delenv("MACROS_PHOTO_DEVICE", raising=False)
    assert pick_model(gpu_available=True) == (GPU_MODEL, "mps")
    assert pick_model(gpu_available=False) == (CPU_MODEL, "cpu")
    monkeypatch.setenv("MACROS_PHOTO_DEVICE", "CPU")  # forced, even with a GPU
    assert pick_model(gpu_available=True) == (CPU_MODEL, "cpu")


def test_dockerfile_downloads_the_model_the_container_uses():
    # The container runs offline, so a different name here would break every photo.
    dockerfile = (Path(__file__).parent.parent / "Dockerfile").read_text()
    assert f"name = '{CPU_MODEL}'" in dockerfile


def test_warm_up_encodes_the_dishes_on_stored_menus(tmp_path, monkeypatch):
    conn = connect(str(tmp_path / "test.db"))
    label = NutritionLabel(
        name="x", serving_size="1 each", calories=1.0, protein_g=1.0, carbs_g=1.0, fat_g=1.0, sat_fat_g=None,
        sugar_g=None, fiber_g=None, sodium_mg=None, ingredients="", allergens=[],
    )
    items = [MenuItem(name=n, recipe_id=f"{i}*1", station="Grill", meal="Lunch") for i, n in enumerate(["Rice", "Chopped Ginger"])]
    for item in items:
        save_nutrition(conn, item.recipe_id, label)
    save_menu(conn, date(2026, 11, 4), "Yahentamitsi", items)
    conn.close()
    scorer = FakeModelScorer()
    monkeypatch.setattr(scorer, "_encode_images", lambda images: torch.eye(3)[[0] * len(images)])  # blank warm-up photo
    monkeypatch.setattr(api.deps, "DEFAULT_DATABASE", str(tmp_path / "test.db"))
    monkeypatch.setattr(api.deps, "get_local_scorer", lambda: scorer)

    api.deps.warm_up_scorer()

    # The same wording rank_menu_items uses, or the work would be wasted; no garnish.
    assert "a photo of Rice, a dining hall dish" in scorer.encoded_texts
    assert not any("Ginger" in text for text in scorer.encoded_texts)


def test_a_failed_warm_up_is_only_logged(monkeypatch, caplog):
    def broken():
        raise OSError("no model")
    monkeypatch.setattr(api.deps, "get_local_scorer", broken)
    api.deps.warm_up_scorer()
    assert "warm-up failed" in caplog.text


def test_scorer_is_loaded_once_when_two_threads_ask(monkeypatch):
    # Two copies of the big model wouldn't fit in memory.
    loads = []
    monkeypatch.setattr(api.deps, "_load_app_scorer_once", api.deps.lru_cache(maxsize=1)(lambda: loads.append(1) or object()))
    threads = [threading.Thread(target=api.deps.get_local_scorer) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert loads == [1]


def test_both_servers_start_the_warm_up(tmp_path, monkeypatch):
    # Startup code of a mounted app doesn't run by itself, so the production server needs its own.
    calls = []
    monkeypatch.setattr(api.main, "start_warm_up", lambda: calls.append(1))
    (tmp_path / "index.html").write_text("hi")
    with TestClient(api.main.app):
        assert len(calls) == 1
    with TestClient(create_server(tmp_path)):
        assert len(calls) == 2
