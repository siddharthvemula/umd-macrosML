# The photo model as its own small web server, used only on Vercel. The main API there is a
# separate program without torch, so menus and meals stay fast and use little of the free plan;
# it calls this one when a student uploads a photo (see api/remote_scorer.py).
#   POST /views  photo in  -> one vector for the whole plate + one per tile
#   POST /texts  words in  -> one vector each (only for dishes we've never seen before)
# It has no login because Vercel gives it no public address: only the API can reach it.
# Vercel's free plan gives it 2 GB of memory, so the image half of the model stays loaded and
# the text half is loaded only when needed, then dropped.

import gc
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Lock

import torch
from fastapi import Body, FastAPI, HTTPException
from pydantic import BaseModel, Field

from ml.plate_scorer import CPU_MODEL, TEXT_BATCH, plate_tiles, unit_rows
from ml.recognizer import BadPhotoError, load_photo


class ImageHalf:
    """The half of SigLIP that reads photos (~370 MB)."""

    def __init__(self, model_name: str = CPU_MODEL) -> None:
        from safetensors import safe_open
        from transformers import AutoImageProcessor, SiglipVisionModel
        from transformers.utils import cached_file

        self.processor = AutoImageProcessor.from_pretrained(model_name)
        self.model = SiglipVisionModel.from_pretrained(model_name, dtype=torch.float32).eval()
        # One more learned number, which belongs to neither half: how sharply to separate good
        # matches from bad ones. Read straight from the model file, without loading the rest.
        with safe_open(cached_file(model_name, "model.safetensors"), framework="pt") as weights:
            self.scale = weights.get_tensor("logit_scale").exp().item()

    def encode(self, images: list) -> torch.Tensor:
        """Return one length-1 vector per image (rows)."""
        pixels = self.processor(images=images, return_tensors="pt")["pixel_values"]
        with torch.no_grad():
            return unit_rows(self.model(pixel_values=pixels))


class TextHalf:
    """The half of SigLIP that reads dish names (~440 MB)."""

    def __init__(self, model_name: str = CPU_MODEL) -> None:
        from transformers import PreTrainedTokenizerFast, SiglipTextModel

        self.tokenizer = PreTrainedTokenizerFast.from_pretrained(model_name)
        self.model = SiglipTextModel.from_pretrained(model_name, dtype=torch.float32).eval()

    def encode(self, texts: list[str]) -> torch.Tensor:
        """Return one length-1 vector per text (rows)."""
        length = self.model.config.max_position_embeddings
        batches = []
        for start in range(0, len(texts), TEXT_BATCH):
            # Same padding as ml/plate_scorer.py, or the vectors would come out different.
            tokens = self.tokenizer(texts[start:start + TEXT_BATCH], return_tensors="pt", padding="max_length",
                                    truncation=True, max_length=length)
            with torch.no_grad():
                batches.append(unit_rows(self.model(input_ids=tokens["input_ids"])))
        return torch.cat(batches)


class TextsIn(BaseModel):
    """Example JSON: {"texts": ["a photo of Rice, a dining hall dish"]}"""

    # The cap keeps one request well under Vercel's 5-minute limit.
    texts: list[str] = Field(min_length=1, max_length=512)


class VectorsOut(BaseModel):
    """Example JSON: {"vectors": [[0.01, -0.03, ...]]}"""

    vectors: list[list[float]]


class PhotoOut(VectorsOut):
    """Example JSON: {"vectors": [[0.01, ...], ...], "scale": 100.0}"""

    scale: float


_image_half: ImageHalf | None = None
# One model run at a time: two at once would need twice the memory.
_lock = Lock()


def get_image_half() -> ImageHalf:
    """Return the image half, loading it the first time (call it while holding _lock)."""
    global _image_half
    if _image_half is None:
        _image_half = ImageHalf()
    return _image_half


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Load the image half before taking requests: it's what nearly every request needs."""
    with _lock:
        get_image_half()
    yield


app = FastAPI(title="Plate photo model", docs_url=None, redoc_url=None, lifespan=lifespan)


@app.post("/views")
def read_photo(photo: bytes = Body(media_type="application/octet-stream")) -> PhotoOut:
    """Turn a plate photo into 10 vectors: the whole photo, then its 9 tiles.

    Example:
        POST /views  <jpeg bytes>  # -> {"vectors": [[...768 numbers...], ...10 rows], "scale": 100.0}
    """
    try:
        image = load_photo(photo)
    except BadPhotoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    with _lock:
        image_half = get_image_half()
        vectors = image_half.encode([image, *plate_tiles(image)])
    return PhotoOut(vectors=vectors.tolist(), scale=image_half.scale)


@app.post("/texts")
def read_texts(body: TextsIn) -> VectorsOut:
    """Turn dish-name prompts into vectors. Slow (seconds), so the API stores the results.

    Example:
        POST /texts {"texts": ["a photo of Rice, a dining hall dish"]}  # -> {"vectors": [[...]]}
    """
    with _lock:
        text_half = TextHalf()
        vectors = text_half.encode(body.texts)
        # Free the text half right away, so it never adds up with a photo being read.
        del text_half
        gc.collect()
    return VectorsOut(vectors=vectors.tolist())
