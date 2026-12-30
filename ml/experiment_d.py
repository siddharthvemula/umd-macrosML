# Experiment D: which changes find more of the dishes on a plate? Tries, one at a time and
# then together: dropping toppings from the candidates, other prompt wordings, bigger
# models, averaging several views (TTA) and looking at the plate in overlapping tiles.
# Offline only: the app never imports this. Results: ml/results/experiment_d.md.
#
# Every (photo view, prompt) pair is embedded once per model and reused, so hundreds of
# combinations cost no more than one. Speed is NOT measured here: see ml/benchmark_api.py.
#
# Run: .venv/bin/python -m ml.experiment_d [--any-meal]

import argparse
import gc
import json
import random
import re
from collections.abc import Callable
from pathlib import Path

import torch
from PIL import Image

from config import DB_PATH
from db.database import MenuRow, get_menu
from ml.candidates import is_condiment, is_garnish
from ml.evaluate import (
    PhotoResult, Plate, count_found, open_read_only, prepare_plates, read_labels, require_every_plate,
    score_photo, summarize,
)
from ml.experiment_c import EmbeddingScorer, make_views
from ml.plate_scorer import plate_tiles
from ml.recognizer import DEFAULT_TEMPLATE, Guess

MODELS = {
    "B/32": "openai/clip-vit-base-patch32",
    "L/14": "openai/clip-vit-large-patch14",
    "SigLIP-B": "google/siglip-base-patch16-224",
    "so400m": "google/siglip-so400m-patch14-384",
}
SHORT = "a photo of {name}"
# "clean:" means the dish name is tidied first (see clean_name).
PROMPTS = {
    "current": [DEFAULT_TEMPLATE],
    "bare name": ["{name}"],
    "photo of": [SHORT],
    "plate with": ["a plate of food with {name}"],
    "SigLIP style": ["This is a photo of {name}."],
    "current, clean": ["clean:" + DEFAULT_TEMPLATE],
    "ensemble of 5": [DEFAULT_TEMPLATE, "{name}", SHORT, "a plate of food with {name}", "This is a photo of {name}."],
    "ensemble of 5, clean": [
        "clean:" + t for t in
        [DEFAULT_TEMPLATE, "{name}", SHORT, "a plate of food with {name}", "This is a photo of {name}."]
    ],
}


# ---- Candidate filters under test ----

# Also raw toppings and sandwich parts. Some of these ARE on our plates (lettuce, onion).
TOPPING = re.compile(
    r"^(shredded|sliced|diced|chopped|julienne|grated)\b|\b(sliced|diced)$|\bcheese sliced\b|"
    r"\b(lettuce|spring mix|bean sprouts|water chestnuts|bamboo shoots|baby corn)$|\b(bun|buns|tortilla \d+\"|roll)$", re.I,
)


def keep_all(row: MenuRow) -> bool:
    """The app's filter before this experiment: no condiments, nothing without nutrition."""
    return row.nutrition is not None and not is_condiment(row.name, row.station)


def drop_garnish(row: MenuRow) -> bool:
    """Also drop cereals and garnishes. Example: "Chopped Ginger" -> False."""
    return keep_all(row) and not is_garnish(row.name)


def drop_toppings(row: MenuRow) -> bool:
    """Also drop raw toppings, sliced cheese and buns. Example: "Shredded Lettuce" -> False."""
    return drop_garnish(row) and not TOPPING.search(re.sub(r"\(.*?\)", "", row.name).strip())


FILTERS = {"current": keep_all, "no garnish/cereal": drop_garnish, "no toppings either": drop_toppings}


# ---- Prompts ----

def clean_name(name: str) -> str:
    """Remove UMD's kitchen notes from a dish name.

    Example:
        clean_name("Breakfast Potatoes w/ Peppers & Onions (purple)")  # -> "Breakfast Potatoes with Peppers and Onions"
    """
    name = re.sub(r"\(.*?(\)|$)", "", name)
    name = re.sub(r"\bw/\s*", "with ", name)
    name = re.sub(r"\bGF\b", "", name).replace("&", " and ")
    return " ".join(name.split())


def fill(template: str, name: str) -> str:
    """Put a dish name into a template, tidying it if the template starts with "clean:"."""
    if template.startswith("clean:"):
        return template.removeprefix("clean:").format(name=clean_name(name))
    return template.format(name=name)


# ---- Photo views ----

VIEW_SETS: dict[str, Callable[[Image.Image], list[Image.Image]]] = {
    "whole": lambda image: [image],
    "tta": make_views,
    "2x2": lambda image: [image, *plate_tiles(image, 2, 0.6)],
    "3x3": lambda image: [image, *plate_tiles(image, 3, 0.5)],
}
# name -> (views, how to combine them). "mean" averages embeddings; "max" takes each dish's
# best view, so a food that fills one tile isn't drowned out by the rest of the plate.
VIEWS = {
    "1 view": ("whole", "mean"), "TTA x4": ("tta", "mean"),
    "2x2 mean": ("2x2", "mean"), "2x2 max": ("2x2", "max"), "2x2 prob": ("2x2", "prob"),
    "3x3 mean": ("3x3", "mean"), "3x3 max": ("3x3", "max"), "3x3 prob": ("3x3", "prob"),
}


def combine(views: torch.Tensor, texts: torch.Tensor, how: str, scale: float) -> torch.Tensor:
    """Turn view embeddings (V x D) and text embeddings (N x D) into one score per text.

    "prob" averages each view's softmax probabilities instead of its raw similarities.
    """
    if how == "mean":
        return texts @ torch.nn.functional.normalize(views.mean(dim=0), dim=0) * scale
    similarities = views @ texts.T * scale  # V x N
    return similarities.max(dim=0).values if how == "max" else similarities.softmax(dim=1).mean(dim=0)


class Embedder:
    """One model, with every text and view embedding remembered."""

    def __init__(self, model_id: str, device: str, dtype: torch.dtype = torch.float32) -> None:
        self.scorer = EmbeddingScorer(model_id)
        self.model = self.scorer.model.to(device, dtype=dtype)
        self.dtype = dtype
        self.device = device
        self.scale = self.model.logit_scale.exp().item()
        self.texts: dict[str, torch.Tensor] = {}
        self.views: dict[tuple[str, str], torch.Tensor] = {}

    def add_texts(self, prompts: list[str]) -> None:
        """Embed the prompts we haven't seen yet, 64 at a time."""
        new = [p for p in dict.fromkeys(prompts) if p not in self.texts]
        for start in range(0, len(new), 64):
            batch = new[start:start + 64]
            tokens = self.scorer.tokenizer(
                batch, return_tensors="pt", padding=self.scorer.padding, truncation=True, max_length=self.scorer.max_tokens
            )
            inputs = {"input_ids": tokens["input_ids"].to(self.device)}
            if not self.scorer.is_siglip:
                inputs["attention_mask"] = tokens["attention_mask"].to(self.device)
            with torch.no_grad():
                output = self.model.get_text_features(**inputs)
            for prompt, vector in zip(batch, normalized(output)):
                self.texts[prompt] = vector

    def view_embeddings(self, plate: Plate, view_set: str) -> torch.Tensor:
        """Embed one plate's views (V x D), once."""
        key = (plate.label.photo, view_set)
        if key not in self.views:
            pixels = self.scorer.image_processor(images=VIEW_SETS[view_set](plate.image), return_tensors="pt")["pixel_values"]
            with torch.no_grad():
                self.views[key] = normalized(self.model.get_image_features(pixel_values=pixels.to(self.device, self.dtype)))
        return self.views[key]

    def text_matrix(self, names: list[str], prompt_set: str) -> torch.Tensor:
        """One row per dish: the average of its prompts' embeddings, rescaled to length 1."""
        per_template = [
            torch.stack([self.texts[fill(template, name)] for name in names]) for template in PROMPTS[prompt_set]
        ]
        return torch.nn.functional.normalize(torch.stack(per_template).mean(dim=0), dim=1)


def normalized(output) -> torch.Tensor:
    """Return embeddings scaled to length 1, on the CPU (newer transformers wrap them in an object)."""
    vectors = output if isinstance(output, torch.Tensor) else output.pooler_output
    return torch.nn.functional.normalize(vectors.float(), dim=1).cpu()


# ---- Scoring ----

def run(
    embedder: Embedder, plates: list[Plate], names: list[list[str]], prompt_set: str, view: str
) -> list[PhotoResult]:
    """Score every plate with one combination of settings."""
    view_set, how = VIEWS[view]
    results = []
    for plate, candidates in zip(plates, names):
        scores = combine(
            embedder.view_embeddings(plate, view_set), embedder.text_matrix(candidates, prompt_set), how, embedder.scale
        )
        order = scores.argsort(descending=True, stable=True).tolist()
        guesses = [Guess(candidates[i], scores[i].item()) for i in order[:5]]
        results.append(score_photo(plate.label.photo, guesses, plate.true_dishes))
    return results


def compare(results: list[PhotoResult], baseline: list[PhotoResult]) -> str:
    """Say how a variant differs from the baseline plate by plate, and how sure that is.

    The interval resamples plates 10,000 times (a paired bootstrap): if it includes 0, the
    difference could easily be down to which 11 plates we happen to have.
    """
    gains = [r.recall_at_5 - b.recall_at_5 for r, b in zip(results, baseline)]
    rng = random.Random(0)
    means = sorted(sum(rng.choices(gains, k=len(gains))) / len(gains) for _ in range(10_000))
    better, worse = sum(g > 0 for g in gains), sum(g < 0 for g in gains)
    return f"{better} better, {worse} worse | {means[250]:+.0%} to {means[9749]:+.0%}"


def main() -> None:
    """Print one Markdown row per combination."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--any-meal", action="store_true")
    parser.add_argument("--models", nargs="*", default=list(MODELS))
    parser.add_argument("--prompts", nargs="*", default=list(PROMPTS))
    parser.add_argument("--views", nargs="*", default=list(VIEWS))
    parser.add_argument("--filters", nargs="*", default=list(FILTERS))
    parser.add_argument("--half", action="store_true", help="16-bit numbers, as the app uses on a GPU")
    parser.add_argument("--save", type=Path, help="also write each combination's per-plate results to this JSONL file")
    args = parser.parse_args()

    conn = open_read_only(DB_PATH)
    photos = read_labels(strict=True)
    plates, problems = prepare_plates(photos, conn, any_meal=args.any_meal)
    require_every_plate(problems, len(photos))
    halls = [r[0] for r in conn.execute("SELECT DISTINCT hall FROM menu_entries")]
    names_by_filter = {}
    for label, keep in FILTERS.items():
        names_by_filter[label] = []
        for plate in plates:
            hall = next(h for h in halls if h.lower() == plate.label.hall.lower())
            rows = [
                r for r in get_menu(conn, plate.label.day, hall)
                if keep(r) and (args.any_meal or r.meal.lower() == plate.label.meal.lower())
            ]
            names_by_filter[label].append(list(dict.fromkeys(r.name for r in rows)))
        gone = {d for p, n in zip(plates, names_by_filter[label]) for d in p.true_dishes if d not in n}
        print(f"filter '{label}': {[len(n) for n in names_by_filter[label]]} candidates; labeled dishes lost: {sorted(gone)}")
    conn.close()

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    # "vs baseline" compares with the first combination printed, so keep B/32 first.
    baseline: list[PhotoResult] | None = None
    print("| Model | Filter | Prompt | Views | Top-1 | Top-3 | Recall@5 | Dishes | Plates vs baseline | 95% interval |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for model_name in args.models:
        embedder = Embedder(MODELS[model_name], device, torch.float16 if args.half else torch.float32)
        everything = {n for names in names_by_filter["current"] for n in names}
        embedder.add_texts([fill(t, n) for key in args.prompts for t in PROMPTS[key] for n in sorted(everything)])
        for filter_name in args.filters:
            names = names_by_filter[filter_name]
            for prompt_set in args.prompts:
                for view in args.views:
                    results = run(embedder, plates, names, prompt_set, view)
                    baseline = baseline or results  # the very first combination is today's app
                    if args.save:
                        row = {"config": [model_name, filter_name, prompt_set, view], "plates": [
                            {"photo": r.photo, "recall": r.recall_at_5, "top1": r.top1_hit, "top3": r.top3_hit,
                             "guesses": [g.name for g in r.guesses]} for r in results]}
                        with open(args.save, "a") as file:
                            file.write(json.dumps(row) + "\n")
                    s = summarize(results)
                    found, total = count_found(results)
                    print(
                        f"| {model_name} | {filter_name} | {prompt_set} | {view} | {s['top1']:.1%} | {s['top3']:.1%} | "
                        f"{s['recall_at_5']:.1%} | {found}/{total} | {compare(results, baseline)} |", flush=True,
                    )
        del embedder
        gc.collect()


if __name__ == "__main__":
    main()
