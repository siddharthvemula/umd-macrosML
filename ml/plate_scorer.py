# The photo model the app uses: SigLIP, looking at the plate in overlapping tiles.
# A plate holds several foods, and one glance at the whole photo mostly describes the
# biggest one. So we also zoom in on 9 tiles, let every view vote for dishes, and average
# the votes: fries only have to win the tiles with fries in them.
# It's an ImageTextScorer, so ml/recognizer.py uses it exactly like the older ClipScorer.
# How it was chosen: ml/results/experiment_d.md.

import logging
import os
import tempfile
import time
from pathlib import Path
from threading import RLock

import torch
from PIL import Image

from config import DB_PATH

logger = logging.getLogger(__name__)

# The big model finds the most dishes but needs a GPU (a Mac's "mps") to answer in under
# 5 s. Without one (e.g. in Docker, even on a Mac) we use its small sibling.
GPU_MODEL = "google/siglip-so400m-patch14-384"
CPU_MODEL = "google/siglip-base-patch16-224"

TILE_GRID = 3  # 3 x 3 tiles
TILE_SHARE = 0.5  # each tile covers half the square's width and height, so neighbors overlap
TEXT_BATCH = 64  # prompts encoded at once; keeps memory flat for a 300-dish menu


def plate_tiles(image: Image.Image, grid: int = TILE_GRID, share: float = TILE_SHARE) -> list[Image.Image]:
    """Cut the photo's center square into grid x grid overlapping tiles.

    Args:
        image: the plate photo, any shape.
        grid: tiles per row and per column (at least 2).
        share: a tile's side as a share of the square's side.

    Returns:
        grid * grid square crops, left to right, top to bottom.

    Example:
        plate_tiles(Image.new("RGB", (100, 200)), grid=2, share=0.6)  # -> 4 crops, each 60x60
    """
    side = min(image.size)
    left, top = (image.width - side) // 2, (image.height - side) // 2
    size = round(side * share)
    steps = [round(i * (side - size) / (grid - 1)) for i in range(grid)]
    return [image.crop((left + x, top + y, left + x + size, top + y + size)) for y in steps for x in steps]


def average_votes(views: torch.Tensor, texts: torch.Tensor, scale: float) -> torch.Tensor:
    """Let each view split 1 vote over the texts (a softmax), then average the views.

    Args:
        views: one embedding per view (rows of length 1).
        texts: one embedding per text (rows of length 1).
        scale: the model's learned multiplier for similarities.

    Returns:
        The log of each text's average vote. rank_menu_items applies a softmax to scores,
        and the softmax of these logs gives the averages back.

    Example:
        # one view is all fries, the other all rice: each food gets half the votes
        average_votes(torch.eye(2), torch.eye(2), 100.0).exp()  # -> [0.5, 0.5]
    """
    votes = (views @ texts.T * scale).log_softmax(dim=1)
    # Averaging in log space (logsumexp) keeps tiny probabilities from rounding to 0.
    return votes.logsumexp(dim=0) - torch.tensor(float(len(views))).log()


class PlateScorer:
    """SigLIP on the whole photo plus its tiles, remembering every prompt it has encoded.

    Dish names repeat day after day, so each prompt's embedding is computed once and kept,
    in memory and in a small file. Without that, a new menu's first photo would take ~4 s longer.
    """

    def __init__(self, model_name: str, device: str = "cpu", cache_path: Path | None = None) -> None:
        """Load the model.

        Args:
            model_name: Hugging Face ID of a SigLIP model.
            device: "cpu" or "mps" (a Mac's GPU).
            cache_path: file that keeps prompt embeddings between restarts; None = memory only.

        Example:
            PlateScorer("google/siglip-base-patch16-224")  # 0.8 GB download the first time
        """
        # Imported here so importing this module (e.g. in tests) doesn't load transformers.
        from transformers import AutoImageProcessor, AutoModel, PreTrainedTokenizerFast

        self.device = device
        # Half-size numbers on the GPU: half the memory (~1.8 GB), faster, same guesses.
        self.dtype = torch.float32 if device == "cpu" else torch.float16
        self.model = AutoModel.from_pretrained(model_name, dtype=self.dtype).eval().to(device)
        self.scale = self.model.logit_scale.exp().item()
        self.image_processor = AutoImageProcessor.from_pretrained(model_name)
        # Reads tokenizer.json directly: transformers' own SigLIP tokenizer class needs the
        # sentencepiece package, which we don't install.
        self.tokenizer = PreTrainedTokenizerFast.from_pretrained(model_name)
        self.max_tokens = self.model.config.text_config.max_position_embeddings
        self._set_up_memory(cache_path)

    def _set_up_memory(self, cache_path: Path | None) -> None:
        """Start with the prompts saved in cache_path, if any."""
        self.cache_path = cache_path
        self._texts = load_embeddings(cache_path)
        self._last_photo: tuple[Image.Image, torch.Tensor] | None = None
        # FastAPI handles photos on several threads. One model run at a time: two at once
        # would need twice the memory, and GPU calls from several threads can crash.
        self._lock = RLock()

    def score(self, image: Image.Image, texts: list[str]) -> list[float]:
        """Return how strongly the photo's views vote for each text.

        Args:
            image: RGB plate photo.
            texts: prompts, e.g. ["a photo of Rice", ...].

        Returns:
            One raw score per text, same order (a softmax turns them into probabilities).

        Example:
            scorer.score(image, ["a photo of Rice", "a photo of Salad"])  # -> [-0.1, -2.4]
        """
        if not texts:
            return []
        with self._lock:
            return average_votes(self._embed_photo(image), self.embed_texts(texts), self.scale).tolist()

    def embed_texts(self, texts: list[str]) -> torch.Tensor:
        """Encode prompts into one length-1 vector each (rows), reusing remembered ones."""
        with self._lock:
            new = [text for text in dict.fromkeys(texts) if text not in self._texts]
            for start in range(0, len(new), TEXT_BATCH):
                batch = new[start:start + TEXT_BATCH]
                self._texts.update(zip(batch, self._encode_texts(batch)))
            if new and self.cache_path:
                save_embeddings(self.cache_path, self._texts)
            return torch.stack([self._texts[text] for text in texts])

    def warm_up(self, prompts: list[str]) -> None:
        """Get the slow one-time work done before a student uploads a photo.

        Args:
            prompts: every prompt photos are likely to need (dishes on stored menus).

        Example:
            scorer.warm_up(build_prompts(["Rice", "Tacos"]))
        """
        # The first image is slower on a GPU, so get it over with. One blank view is enough;
        # a full 10-view photo here would only delay a real one that is already waiting.
        with self._lock:
            self._encode_images([Image.new("RGB", (64, 64))])
        # Batch by batch, so a real photo arriving meanwhile waits for one batch, not all.
        new = [prompt for prompt in prompts if prompt not in self._texts]
        for start in range(0, len(new), TEXT_BATCH):
            self.embed_texts(new[start:start + TEXT_BATCH])
            # A lock doesn't queue fairly: without this pause the loop would grab it right
            # back and a waiting photo could sit through the whole warm-up.
            time.sleep(0.05)

    def _embed_photo(self, image: Image.Image) -> torch.Tensor:
        """Encode the photo and its tiles, or reuse them if this is the same photo object.

        /recognize scores each photo twice (dishes, then portion sizes); reading it is the slow part.
        """
        if self._last_photo is None or self._last_photo[0] is not image:
            self._last_photo = (image, self._encode_images([image, *plate_tiles(image)]))
        return self._last_photo[1]

    def _encode_images(self, images: list[Image.Image]) -> torch.Tensor:
        """Run the image half of the model."""
        pixels = self.image_processor(images=images, return_tensors="pt")["pixel_values"]
        with torch.no_grad():
            return _unit_rows(self.model.get_image_features(pixel_values=pixels.to(self.device, self.dtype)))

    def _encode_texts(self, texts: list[str]) -> torch.Tensor:
        """Run the text half of the model (skipped for remembered prompts)."""
        # SigLIP was trained on text padded to a fixed length and without an attention mask.
        tokens = self.tokenizer(
            texts, return_tensors="pt", padding="max_length", truncation=True, max_length=self.max_tokens
        )
        with torch.no_grad():
            return _unit_rows(self.model.get_text_features(input_ids=tokens["input_ids"].to(self.device)))


def _unit_rows(output) -> torch.Tensor:
    """Scale embeddings to length 1, on the CPU. transformers 5 wraps them in an object; older versions don't."""
    vectors = output if isinstance(output, torch.Tensor) else output.pooler_output
    return torch.nn.functional.normalize(vectors.float(), dim=1).cpu()


def load_embeddings(path: Path | None) -> dict[str, torch.Tensor]:
    """Read saved prompt embeddings; {} if there are none or the file is damaged.

    Example:
        load_embeddings(Path("data/dish_embeddings_siglip-base-patch16-224.pt"))  # -> {"a photo of Rice...": tensor}
    """
    if path is None or not path.exists():
        return {}
    try:
        # weights_only: a .pt file can otherwise run code when it's opened.
        saved = torch.load(path, weights_only=True)
        return dict(zip(saved["prompts"], saved["vectors"]))
    except Exception as error:  # torch raises many types here, and a cache can always be rebuilt
        logger.warning("Ignoring unreadable embeddings file %s: %s", path, error)
        return {}


def save_embeddings(path: Path, embeddings: dict[str, torch.Tensor]) -> None:
    """Save prompt embeddings (~2-5 KB each). A failure (e.g. a full disk) only logs a warning.

    Example:
        save_embeddings(Path("data/dish_embeddings.pt"), {"a photo of Rice": torch.zeros(768)})
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write next to the target, then swap: a crash midway can't leave a half-written file.
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as file:
            torch.save({"prompts": list(embeddings), "vectors": torch.stack(list(embeddings.values()))}, file)
        os.replace(file.name, path)
    except (OSError, RuntimeError) as error:
        logger.warning("Couldn't save dish embeddings to %s: %s", path, error)


def pick_model(gpu_available: bool) -> tuple[str, str]:
    """Choose (model, device). MACROS_PHOTO_DEVICE=cpu forces the small one, e.g. to save memory.

    Example:
        pick_model(gpu_available=False)  # -> ("google/siglip-base-patch16-224", "cpu")
    """
    if gpu_available and os.environ.get("MACROS_PHOTO_DEVICE", "").strip().lower() != "cpu":
        return GPU_MODEL, "mps"
    return CPU_MODEL, "cpu"


def load_app_scorer(cache_dir: Path = DB_PATH.parent) -> PlateScorer:
    """Load the scorer the app uses on this computer, with its embeddings file next to the database.

    Example:
        load_app_scorer()  # on an Apple Silicon Mac: SigLIP so400m on the GPU
    """
    model_name, device = pick_model(torch.backends.mps.is_available())
    # One file per model: their embeddings can't be mixed.
    return PlateScorer(model_name, device, cache_dir / f"dish_embeddings_{model_name.split('/')[-1]}.pt")
