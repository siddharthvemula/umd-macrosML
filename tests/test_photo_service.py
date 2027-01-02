# Tests for the photo model running as its own program (ml/photo_service.py) and the API's side
# of the conversation (api/remote_scorer.py). They use a tiny SigLIP with random weights: its
# guesses mean nothing, but the split version must give the same answers as the laptop's.

import json
import subprocess
import sys
from pathlib import Path

import httpx
import numpy as np
import pytest
import torch
from fastapi.testclient import TestClient
from PIL import Image
from tokenizers import Tokenizer, models, pre_tokenizers
from transformers import PreTrainedTokenizerFast, SiglipConfig, SiglipImageProcessor, SiglipModel

import ml.photo_service as service
from api import deps
from api.remote_scorer import MODEL_NAME, PhotoModelError, RemotePlateScorer
from ml.plate_scorer import CPU_MODEL, PlateScorer
from ml.recognizer import rank_menu_items, suggest_servings

ROOT = Path(__file__).parent.parent
DISHES = ["Rice", "Tacos", "Salad", "Soup"]


@pytest.fixture(scope="module")
def tiny_model(tmp_path_factory):
    """A folder with a complete, tiny SigLIP: model, image settings and tokenizer."""
    folder = str(tmp_path_factory.mktemp("siglip"))
    small = {"hidden_size": 32, "intermediate_size": 64, "num_hidden_layers": 2, "num_attention_heads": 2}
    words = ["[PAD]", "[UNK]", "a", "photo", "of", ",", "dining", "hall", "dish", "small", "medium", "large",
             "portion", "on", "plate", *DISHES]
    torch.manual_seed(0)
    SiglipModel(SiglipConfig(
        text_config={**small, "vocab_size": len(words), "max_position_embeddings": 16, "projection_size": 32,
                     "pad_token_id": 0, "bos_token_id": None, "eos_token_id": None},
        vision_config={**small, "image_size": 32, "patch_size": 16},
    )).eval().save_pretrained(folder)
    SiglipImageProcessor(size={"height": 32, "width": 32}).save_pretrained(folder)
    tokenizer = Tokenizer(models.WordLevel({word: i for i, word in enumerate(words)}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    PreTrainedTokenizerFast(tokenizer_object=tokenizer, pad_token="[PAD]", unk_token="[UNK]").save_pretrained(folder)
    return folder


@pytest.fixture
def photo_service(tiny_model, monkeypatch):
    """The real service, running the tiny model. `texts_read` lists what its text half was given."""
    texts_read = []

    class TinyTextHalf(service.TextHalf):
        def __init__(self):
            super().__init__(tiny_model)

        def encode(self, texts):
            texts_read.extend(texts)
            return super().encode(texts)

    monkeypatch.setattr(service, "_image_half", service.ImageHalf(tiny_model))
    monkeypatch.setattr(service, "TextHalf", TinyTextHalf)
    client = TestClient(service.app)
    client.texts_read = texts_read
    return client


@pytest.fixture
def plate():
    """A photo with some variety, so its views differ."""
    pixels = np.random.default_rng(0).integers(0, 255, (8, 8, 3), dtype=np.uint8)
    return Image.fromarray(pixels).resize((160, 120))


def test_split_model_gives_the_same_answers_as_the_laptop(conn, photo_service, tiny_model, plate):
    remote = RemotePlateScorer("http://testserver", conn, client=photo_service)
    laptop = PlateScorer(tiny_model)

    ours, theirs = (rank_menu_items(plate, DISHES, scorer) for scorer in (remote, laptop))
    assert [guess.name for guess in ours] == [guess.name for guess in theirs]
    # Not exact: the photo is sent as a JPEG, which changes pixels very slightly.
    assert [guess.score for guess in ours] == pytest.approx([guess.score for guess in theirs], abs=0.01)


def test_each_dish_name_goes_through_the_model_only_once(conn, photo_service, plate):
    rank_menu_items(plate, ["Rice", "Tacos"], RemotePlateScorer("http://testserver", conn, client=photo_service))
    # A new scorer, like the next request: Rice and Tacos now come from the database.
    rank_menu_items(plate, DISHES, RemotePlateScorer("http://testserver", conn, client=photo_service))
    assert len(photo_service.texts_read) == len(set(photo_service.texts_read)) == len(DISHES)


def test_photo_is_sent_once_for_dishes_and_portions(conn, photo_service, plate, monkeypatch):
    reads = []
    real_encode = service._image_half.encode
    monkeypatch.setattr(service._image_half, "encode", lambda images: reads.append(len(images)) or real_encode(images))
    scorer = RemotePlateScorer("http://testserver", conn, client=photo_service)
    rank_menu_items(plate, DISHES, scorer)
    suggest_servings(plate, ["Rice"], scorer)
    assert reads == [10]  # one request: the whole photo and 9 tiles


def test_service_rejects_a_file_that_is_not_a_photo(photo_service):
    response = photo_service.post("/views", content=b"hello", headers={"Content-Type": "application/octet-stream"})
    assert response.status_code == 400


def test_model_being_down_is_a_clear_error(conn, plate):
    down = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(500)))
    with pytest.raises(PhotoModelError):
        RemotePlateScorer("http://model", conn, client=down).score(plate, ["Rice"])


def test_api_uses_the_service_only_when_it_has_an_address(conn, monkeypatch):
    assert deps.get_site_photo_limit() is None
    monkeypatch.setattr(deps, "PHOTO_MODEL_URL", "http://model")
    assert isinstance(deps.get_scorer(conn), RemotePlateScorer)
    assert deps.get_site_photo_limit() == deps.SITE_PHOTOS_PER_DAY


def test_both_sides_and_the_image_name_the_same_model():
    assert MODEL_NAME == CPU_MODEL
    assert f"name = '{CPU_MODEL}'" in (ROOT / "Dockerfile.photo").read_text()


def test_hosted_api_starts_without_torch():
    # torch isn't installed in Dockerfile.api, so an import that needs it would crash the site.
    code = "import sys; sys.modules['torch'] = sys.modules['transformers'] = None; import api.hosted"
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_hosted_packages_are_the_versions_we_test_with():
    ours = set((ROOT / "requirements.txt").read_text().split())
    assert set((ROOT / "requirements-api.txt").read_text().split()) <= ours


def test_only_master_is_deployed():
    """Every deploy stores another ~2 GB copy of the containers, and the free plan holds 10 GB."""
    branches = json.loads((ROOT / "vercel.json").read_text())["git"]["deploymentEnabled"]
    assert branches == {"**": False, "master": True}


def test_photo_container_runs_torch_on_one_thread():
    """Torch counts the host's cores, not our 1-CPU limit; the extra threads made photos ~3x slower."""
    assert "ENV OMP_NUM_THREADS=1" in (ROOT / "Dockerfile.photo").read_text().splitlines()
