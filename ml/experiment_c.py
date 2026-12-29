# Experiment C: can a stronger zero-shot model, a "dishes you've eaten before" prior, or
# test-time augmentation beat the CLIP baseline? Offline only: the app never imports this.
# Uses the same plates, candidate filter and scoring as ml/evaluate.py, so the numbers
# are comparable. Results and the decision are in ml/results/experiment_c.md.
#
# Run: .venv/bin/python -m ml.experiment_c        (downloads several GB the first time)

import gc
import math
import time
from collections import Counter
from dataclasses import dataclass

import torch
from PIL import Image, ImageOps

from config import DB_PATH
from db.database import connect
from ml.evaluate import (
    EVAL_DIR, LabeledPhoto, PhotoResult, find_unknown_dishes, load_candidates, read_labels,
    score_photo, summarize,
)
from ml.export_training_data import TRAINING_LABELS_PATH
from ml.recognizer import MODEL_NAME, Guess, ImageTextScorer, load_photo, rank_menu_items

STRONGER_MODELS = {
    "SigLIP base 224": "google/siglip-base-patch16-224",
    "SigLIP so400m 384": "google/siglip-so400m-patch14-384",
    "CLIP ViT-L/14": "openai/clip-vit-large-patch14",
}
WEIGHTS = [0.05, 0.1, 0.2]
CROP_SHARES = (0.9, 0.75)  # the two center crops keep this share of the width and height


@dataclass
class Plate:
    """One eval plate, ready to score."""

    label: LabeledPhoto
    image: Image.Image
    candidates: list[str]
    true_dishes: list[str]


class EmbeddingScorer:
    """Scores with any CLIP-like model (CLIP or SigLIP), optionally averaging several views."""

    def __init__(self, model_name: str, augment: bool = False) -> None:
        """Load the model on CPU. augment=True turns on test-time augmentation."""
        from transformers import AutoImageProcessor, AutoModel, PreTrainedTokenizerFast

        self.model = AutoModel.from_pretrained(model_name).eval()
        self.image_processor = AutoImageProcessor.from_pretrained(model_name)
        # Reads the repo's tokenizer.json directly, because transformers' own SigLIP
        # tokenizer class needs the sentencepiece package, which we don't install.
        self.tokenizer = PreTrainedTokenizerFast.from_pretrained(model_name)
        # SigLIP was trained on text padded to a fixed 64 tokens; other padding hurts it.
        self.is_siglip = "siglip" in model_name
        self.padding = "max_length" if self.is_siglip else True
        self.max_tokens = self.model.config.text_config.max_position_embeddings
        self.augment = augment

    def score(self, image: Image.Image, texts: list[str]) -> list[float]:
        """Return one logit per text, using the average embedding of the image's views."""
        views = make_views(image) if self.augment else [image]
        pixels = self.image_processor(images=views, return_tensors="pt")["pixel_values"]
        # truncation: SigLIP has 64 text positions and CLIP 77, so no prompt may be longer.
        tokens = self.tokenizer(
            texts, return_tensors="pt", padding=self.padding, truncation=True, max_length=self.max_tokens
        )
        # SigLIP was trained without an attention mask, so it only gets the token ids.
        text_inputs = {"input_ids": tokens["input_ids"]}
        if not self.is_siglip:
            text_inputs["attention_mask"] = tokens["attention_mask"]
        with torch.no_grad():
            output = self.model(pixel_values=pixels, **text_inputs)
            # Both embeddings come back with length 1; the average needs rescaling to length 1.
            mean_view = torch.nn.functional.normalize(output.image_embeds.mean(dim=0), dim=0)
            # SigLIP also adds a constant bias, which can't change a softmax, so it's skipped.
            logits = output.text_embeds @ mean_view * self.model.logit_scale.exp()
        return logits.tolist()


def make_views(image: Image.Image) -> list[Image.Image]:
    """Return the original, its mirror image, and two center crops.

    Example:
        [v.size for v in make_views(Image.new("RGB", (100, 80)))]
        # -> [(100, 80), (100, 80), (90, 72), (75, 60)]
    """
    width, height = image.size
    crops = [ImageOps.fit(image, (round(width * s), round(height * s)), bleed=(1 - s) / 2) for s in CROP_SHARES]
    return [image, ImageOps.mirror(image), *crops]


def load_plates() -> list[Plate]:
    """Load the eval plates with the same candidates and scorable dishes as ml.evaluate."""
    # data/macros.db, not docker-data/: only the local one has the Oct 31 - Nov 4 menus.
    conn = connect(str(DB_PATH))
    plates = []
    for label in read_labels():
        candidates = load_candidates(conn, label.day, label.hall, label.meal)
        if not candidates:
            raise SystemExit(f"No menu stored for {label.photo} in {DB_PATH}; every variant must score every plate.")
        unknown = find_unknown_dishes(label.dishes, candidates)
        true_dishes = [name for name in label.dishes if name not in unknown]
        image = load_photo((EVAL_DIR / label.photo).read_bytes())
        plates.append(Plate(label, image, candidates, true_dishes))
    conn.close()
    return plates


def count_history(
    target: LabeledPhoto,
    eval_labels: list[LabeledPhoto],
    logged_labels: list[LabeledPhoto],
    hide: LabeledPhoto | None = None,
    past_only: bool = False,
) -> Counter[str]:
    """Count how often each dish was logged, as seen from one plate, without its own labels.

    Args:
        target: the plate being scored; its own dishes are never counted.
        eval_labels: all eval plates.
        logged_labels: plates logged in the app; only those dated before target count.
        hide: another plate to leave out (the test plate, while w is being picked).
        past_only: also require eval plates to be dated before target, like production.

    Returns:
        Dish name -> times logged.

    Example:
        count_history(plate_b, [plate_a, plate_b], [])  # -> Counter of plate_a's dishes
    """
    others = [
        label for label in eval_labels
        if label.photo != target.photo
        and (hide is None or label.photo != hide.photo)
        and (not past_only or label.day < target.day)
    ]
    earlier_logs = [label for label in logged_labels if label.day < target.day]
    return Counter(dish for label in others + earlier_logs for dish in label.dishes)


def add_history(guesses: list[Guess], history: Counter[str], weight: float) -> list[Guess]:
    """Re-rank guesses with final = model probability + weight * log(1 + times logged).

    Example:
        add_history([Guess("Rice", 0.5), Guess("Fries", 0.45)], Counter(Fries=1), 0.1)[0].name  # -> "Fries"
    """
    boosted = [Guess(g.name, g.score + weight * math.log1p(history[g.name])) for g in guesses]
    return sorted(boosted, key=lambda guess: guess.score, reverse=True)


def quality(results: list[PhotoResult]) -> tuple[float, float, float]:
    """The order we compare variants in: top-3, then recall@5, then top-1."""
    summary = summarize(results)
    return summary["top3"], summary["recall_at_5"], summary["top1"]


def score_with_history(
    plates: list[Plate], rankings: list[list[Guess]], logged: list[LabeledPhoto], past_only: bool = False
) -> tuple[list[PhotoResult], list[float]]:
    """Score every plate with the history prior, picking w without looking at that plate.

    For each test plate, w is the one that does best on the other plates. The test plate
    is hidden from their histories too, so its labels can't influence the choice.

    Returns:
        (one PhotoResult per plate, the w picked for each plate).
    """
    labels = [plate.label for plate in plates]

    def result(i: int, weight: float, hide: LabeledPhoto | None = None) -> PhotoResult:
        history = count_history(labels[i], labels, logged, hide, past_only)
        ranked = add_history(rankings[i], history, weight)
        return score_photo(labels[i].photo, ranked[:5], plates[i].true_dishes)

    results, picked = [], []
    for test in range(len(plates)):
        others = [i for i in range(len(plates)) if i != test]
        # max() keeps the first of equal scores, so ties go to the smallest (gentlest) w.
        best = max(WEIGHTS, key=lambda w: quality([result(i, w, labels[test]) for i in others]))
        picked.append(best)
        results.append(result(test, best))
    return results, picked


def run_model(plates: list[Plate], scorer: ImageTextScorer) -> tuple[list[list[Guess]], list[float]]:
    """Rank every plate's full candidate list and time each photo (image and text encoding)."""
    rank_menu_items(plates[0].image, plates[0].candidates, scorer)  # warm-up, not timed
    rankings, seconds = [], []
    for plate in plates:
        start = time.perf_counter()
        rankings.append(rank_menu_items(plate.image, plate.candidates, scorer, top_k=len(plate.candidates)))
        seconds.append(time.perf_counter() - start)
    return rankings, seconds


def report(name: str, results: list[PhotoResult], seconds: list[float], note: str = "") -> None:
    """Print one Markdown table row, plus which plates hit top-3 (useful at n=11)."""
    s = summarize(results)
    print(
        f"| {name} | {s['top1']:.1%} | {s['top3']:.1%} | {s['recall_at_5']:.1%} | "
        f"{sum(seconds) / len(seconds):.2f} (max {max(seconds):.2f}) | {note} |"
        f"  top3 hits: {''.join(str(int(r.top3_hit)) for r in results)}", flush=True,
    )


def main() -> None:
    """Run variants A-E and print one row each."""
    plates = load_plates()
    logged = read_labels(TRAINING_LABELS_PATH) if TRAINING_LABELS_PATH.exists() else []
    print(f"{len(plates)} plates, {[len(p.candidates) for p in plates]} candidates, CPU threads {torch.get_num_threads()}")

    def try_model(name: str, model_id: str) -> tuple[float, float, float]:
        """Print a model's rows (plain, +history, +TTA, +both); return the plain quality."""
        plain_quality = (0.0, 0.0, 0.0)
        scorer = EmbeddingScorer(model_id)
        for augment in (False, True):
            scorer.augment = augment
            label = name + (" + TTA" if augment else "")
            rankings, seconds = run_model(plates, scorer)
            plain = [score_photo(p.label.photo, r[:5], p.true_dishes) for p, r in zip(plates, rankings)]
            if not augment:
                plain_quality = quality(plain)
            report(label, plain, seconds)
            for past_only in (False, True):
                results, weights = score_with_history(plates, rankings, logged, past_only)
                kind = "past-only history" if past_only else "history"
                report(f"{label} + {kind}", results, seconds, f"w picked: {dict(Counter(weights))}")
        return plain_quality

    try_model("CLIP ViT-B/32 (baseline)", MODEL_NAME)
    scores = {}
    for name, model_id in STRONGER_MODELS.items():
        gc.collect()  # free the previous model before loading the next (up to 3.5 GB)
        scores[name] = try_model(name, model_id)
    print("Best model from B:", max(scores, key=scores.get))


if __name__ == "__main__":
    main()
