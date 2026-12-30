# Evaluation script for the plate recognizer (Phase 4 Step 3).
# Runs ml/recognizer.py on our labeled photos (ml/eval_photos/labels.csv), compares its
# guesses with what was really on each plate, and reports top-1 / top-3 / recall@5 for
# a few prompt wordings. Each run is appended to ml/eval_history.csv so we can watch the
# numbers change as more photos are labeled.
#
# Every labeled plate must be scored: if one can't be (no stored menu, missing photo), the
# run stops with an error before loading the model, because an average over fewer plates
# looks like a normal result but isn't comparable with earlier ones.
#
# Run: .venv/bin/python -m ml.evaluate
#      .venv/bin/python -m ml.evaluate --any-meal   (like picking meal "Any" in the app)
#      .venv/bin/python -m ml.evaluate --training   (photos logged in the app; run
#      ml.export_training_data first)

import argparse
import csv
import difflib
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PIL import Image

from config import DB_PATH, TOOLS_DB_PATH, TOOLS_PHOTO_DIR
from db.database import MenuRow, get_menu
from ml.candidates import is_candidate, is_condiment
from ml.export_training_data import TRAINING_LABELS_PATH
from ml.recognizer import BadPhotoError, Guess, ImageTextScorer, load_photo, rank_menu_items

EVAL_DIR = Path(__file__).parent / "eval_photos"
LABELS_PATH = EVAL_DIR / "labels.csv"
HISTORY_PATH = Path(__file__).parent / "eval_history.csv"
HISTORY_COLUMNS = ["run_date", "template", "photos", "top1", "top3", "recall_at_5"]

# Wordings to compare. The last one is recognizer.DEFAULT_TEMPLATE.
TEMPLATES = [
    "{name}",
    "a photo of {name}",
    "a photo of {name}, a dining hall dish",
]


@dataclass
class LabeledPhoto:
    """One row of labels.csv: a photo and the dishes that were really on the plate."""

    photo: str
    day: date
    hall: str
    meal: str
    dishes: list[str]


@dataclass
class Plate:
    """One labeled plate with everything needed to score it."""

    label: LabeledPhoto
    image: Image.Image
    candidates: list[str]  # what the recognizer may guess
    true_dishes: list[str]  # what it should have guessed


class SkippedPlateError(Exception):
    """Raised when a labeled plate can't be scored, so the results would be incomplete."""


@dataclass
class PhotoResult:
    """How the recognizer did on one photo."""

    photo: str
    guesses: list[Guess]
    true_dishes: list[str]
    top1_hit: bool  # the #1 guess is on the plate
    top3_hit: bool  # at least one of the top 3 is on the plate
    recall_at_5: float  # share of the plate's dishes found in the top 5


def read_labels(path: Path = LABELS_PATH, strict: bool = False) -> list[LabeledPhoto]:
    """Read labels.csv, skipping photos whose menu we don't have.

    Args:
        path: the labels file (columns: photo,date,hall,meal,dishes,notes).
        strict: raise SkippedPlateError instead of skipping a row.

    Returns:
        One LabeledPhoto per usable row, in file order. Rows whose notes start with
        "menu unavailable" are skipped (we can't score guesses with no candidate list).

    Example:
        read_labels()[0].dishes  # -> ["Greek Pita Flat Bread", "Shredded Lettuce", ...]
    """
    photos = []
    with open(path, newline="") as file:
        for row in csv.DictReader(file):
            if row["notes"].strip().lower().startswith("menu unavailable"):
                if strict:
                    raise SkippedPlateError(f"{row['photo']}: marked 'menu unavailable' in {path.name}")
                print(f"Skipping {row['photo']}: menu unavailable")
                continue
            # ";" separates dishes because some dish names contain commas.
            dishes = [name.strip() for name in row["dishes"].split(";") if name.strip()]
            photos.append(
                LabeledPhoto(
                    photo=row["photo"],
                    day=date.fromisoformat(row["date"]),
                    hall=row["hall"],
                    meal=row["meal"],
                    dishes=dishes,
                )
            )
    return photos


def load_candidates(conn: sqlite3.Connection, day: date, hall: str, meal: str) -> list[str]:
    """Get the dish names on one meal's stored menu: the recognizer's candidate list.

    Uses the same rule as POST /recognize (ml/candidates.is_candidate): dishes with
    nutrition, minus condiments and the Salad Bar. Scoring against any other list would
    measure a different problem than the one the app has.

    Args:
        day: the menu date.
        hall: hall name in any capitalization (labels say "yahentamitsi", the DB "Yahentamitsi").
        meal: meal name, e.g. "Lunch", or "" for the whole day (photos taken with meal
            "Any" in the app, where the recognizer also used the whole day's menu).

    Returns:
        Unique dish names in menu order. [] if nothing is stored (or nothing has nutrition).

    Example:
        load_candidates(conn, date(2026, 10, 14), "yahentamitsi", "Lunch")  # -> ["Spanish Rice", ...]
    """
    return list(dict.fromkeys(row.name for row in _menu_rows(conn, day, hall, meal) if is_candidate(row)))


def load_scorable(conn: sqlite3.Connection, day: date, hall: str, meal: str) -> set[str]:
    """Get the dish names that count as "dishes on the plate" when we compute recall.

    This is deliberately NOT the candidate list. If it were, making the candidate filter
    stricter would also delete the filtered dishes from the answer key, and recall would go
    up for free. Here only condiments and dishes without nutrition are left out (the rule
    every score since 2026-10-23 used), so a labeled dish that a newer filter removes from
    the candidates counts as a miss.

    Example:
        load_scorable(conn, date(2026, 10, 14), "yahentamitsi", "Lunch")  # -> {"Spanish Rice", ...}
    """
    return {
        row.name for row in _menu_rows(conn, day, hall, meal)
        if row.nutrition is not None and not is_condiment(row.name, row.station)
    }


def _menu_rows(conn: sqlite3.Connection, day: date, hall: str, meal: str) -> list[MenuRow]:
    """Return one meal's stored menu rows (the whole day's for meal "")."""
    rows = get_menu(conn, day, _stored_hall_name(conn, hall))
    return [row for row in rows if not meal or row.meal.lower() == meal.lower()]


def open_read_only(path: Path) -> sqlite3.Connection:
    """Open a database so that nothing here can change it.

    db.database.connect would create a missing file and add missing columns; an evaluation
    must never touch the real data, and a wrong path should be an error.

    Raises:
        SkippedPlateError: if there is no database at that path.

    Example:
        open_read_only(Path("data/macros.db")).execute("DELETE FROM items")  # -> OperationalError
    """
    if not path.is_file():
        raise SkippedPlateError(f"No database at {path}, so no plate has a menu.")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _stored_hall_name(conn: sqlite3.Connection, hall: str) -> str:
    """Return the hall name as the database spells it, e.g. "yahentamitsi" -> "Yahentamitsi"."""
    stored = [row[0] for row in conn.execute("SELECT DISTINCT hall FROM menu_entries")]
    return next((name for name in stored if name.lower() == hall.lower()), hall)


def find_unknown_dishes(labeled: list[str], candidates: list[str]) -> list[str]:
    """Return labeled dish names that aren't on the menu (usually a typo in labels.csv).

    Args:
        labeled: dish names from labels.csv.
        candidates: dish names on that meal's stored menu.

    Returns:
        The labeled names with no exact match, in label order.

    Example:
        find_unknown_dishes(["Rice", "Salsa"], ["Rice", "Salsa Roja"])  # -> ["Salsa"]
    """
    menu = set(candidates)
    return [name for name in labeled if name not in menu]


def score_photo(photo: str, guesses: list[Guess], true_dishes: list[str]) -> PhotoResult:
    """Compare ranked guesses with the plate's real dishes.

    Args:
        photo: photo file name (kept for the report).
        guesses: recognizer output, best first (at least 5 for a full recall@5).
        true_dishes: dishes really on the plate; must not be empty.

    Returns:
        A PhotoResult with top-1 hit, top-3 hit, and recall@5.

    Example:
        score_photo("a.jpg", [Guess("Rice", 0.6), Guess("Salad", 0.3)], ["Salad"])
        # -> top1_hit=False, top3_hit=True, recall_at_5=1.0
    """
    on_plate = set(true_dishes)
    names = [guess.name for guess in guesses]
    found_in_top5 = on_plate.intersection(names[:5])
    return PhotoResult(
        photo=photo,
        guesses=guesses,
        true_dishes=true_dishes,
        top1_hit=bool(names) and names[0] in on_plate,
        top3_hit=bool(on_plate.intersection(names[:3])),
        recall_at_5=len(found_in_top5) / len(on_plate),
    )


def prepare_plates(
    photos: list[LabeledPhoto], conn: sqlite3.Connection, photo_dir: Path = EVAL_DIR, any_meal: bool = False
) -> tuple[list[Plate], list[str]]:
    """Load each labeled photo with its candidate dishes, and list the ones that can't be scored.

    Labeled dishes that aren't on the menu are left out of scoring, with a warning.

    Args:
        photos: from read_labels.
        conn: database with the stored menus.
        photo_dir: folder holding the photo files.
        any_meal: guess from the whole day's menu, like picking meal "Any" in the app.

    Returns:
        (plates ready to score, one "photo: reason" line per plate that isn't).

    Example:
        prepare_plates(read_labels(), conn)  # -> ([Plate(...), ...], [])
    """
    plates, problems = [], []
    for labeled in photos:
        scorable = load_scorable(conn, labeled.day, labeled.hall, labeled.meal)
        if not scorable:
            problems.append(
                f"{labeled.photo}: no {labeled.meal or 'day'} dishes with nutrition stored for {labeled.day}"
            )
            continue

        unknown = find_unknown_dishes(labeled.dishes, list(scorable))
        for name in unknown:
            close = difflib.get_close_matches(name, scorable, n=1)
            hint = f" (did you mean '{close[0]}'?)" if close else ""
            print(
                f"Warning: {labeled.photo}: '{name}' is a condiment, is not on the menu, or has no "
                f"nutrition{hint}; not scored"
            )
        true_dishes = [name for name in labeled.dishes if name not in unknown]
        if not true_dishes:
            problems.append(f"{labeled.photo}: none of its labeled dishes are on the menu")
            continue

        try:
            image = load_photo((photo_dir / labeled.photo).read_bytes())
        except (FileNotFoundError, BadPhotoError) as error:
            problems.append(f"{labeled.photo}: {error}")
            continue

        candidates = load_candidates(conn, labeled.day, labeled.hall, "" if any_meal else labeled.meal)
        plates.append(Plate(labeled, image, candidates, true_dishes))
    return plates, problems


def score_plates(plates: list[Plate], scorer: ImageTextScorer, template: str) -> list[PhotoResult]:
    """Run the recognizer on every prepared plate with one prompt wording.

    Example:
        score_plates(plates, ClipScorer(), "a photo of {name}")[0].top1_hit  # -> True
    """
    return [
        score_photo(
            plate.label.photo,
            rank_menu_items(plate.image, plate.candidates, scorer, top_k=5, template=template),
            plate.true_dishes,
        )
        for plate in plates
    ]


def evaluate(
    photos: list[LabeledPhoto],
    scorer: ImageTextScorer,
    conn: sqlite3.Connection,
    template: str,
    photo_dir: Path = EVAL_DIR,
) -> list[PhotoResult]:
    """Prepare and score labeled photos, printing (not raising) the ones that can't be scored.

    `python -m ml.evaluate` doesn't use this lenient version: it stops on any problem.

    Args:
        photos: from read_labels.
        scorer: ClipScorer for a real run, a fake in tests.
        conn: database with the stored menus.
        template: prompt wording with a {name} slot.
        photo_dir: folder holding the photo files.

    Returns:
        One PhotoResult per photo that could be scored.

    Example:
        evaluate(read_labels(), ClipScorer(), conn, "a photo of {name}")[0].top1_hit  # -> True
    """
    plates, problems = prepare_plates(photos, conn, photo_dir)
    for problem in problems:
        print(f"Skipping {problem}")
    return score_plates(plates, scorer, template)


def require_every_plate(problems: list[str], total: int) -> None:
    """Raise SkippedPlateError, naming every plate and reason, if any plate can't be scored.

    Example:
        require_every_plate(["a.jpg: no Lunch dishes ..."], 11)  # -> SkippedPlateError
    """
    if problems:
        raise SkippedPlateError(f"{len(problems)} of {total} labeled plates can't be scored:\n  " + "\n  ".join(problems))


def count_found(results: list[PhotoResult]) -> tuple[int, int]:
    """Count dishes over all plates: (found in the top 5, really on the plates).

    recall@5 averages plates, so one dish is worth more on a 2-dish plate. The plain count
    shows how few dishes a difference in percent can be.

    Example:
        count_found(results)  # -> (13, 35)
    """
    found = sum(len(set(r.true_dishes) & {g.name for g in r.guesses[:5]}) for r in results)
    return found, sum(len(set(r.true_dishes)) for r in results)


def summarize(results: list[PhotoResult]) -> dict[str, float]:
    """Average the per-photo results.

    Returns:
        {"photos": n, "top1": share, "top3": share, "recall_at_5": mean}; all 0 if empty.

    Example:
        summarize([hit_result, miss_result])  # -> {"photos": 2, "top1": 0.5, ...}
    """
    count = len(results)
    if count == 0:
        return {"photos": 0, "top1": 0.0, "top3": 0.0, "recall_at_5": 0.0}
    return {
        "photos": count,
        "top1": sum(r.top1_hit for r in results) / count,
        "top3": sum(r.top3_hit for r in results) / count,
        "recall_at_5": sum(r.recall_at_5 for r in results) / count,
    }


def append_history(summary: dict[str, float], template: str, run_date: date, path: Path = HISTORY_PATH) -> None:
    """Add one row for this run and wording to the history CSV (writing the header if new).

    Example:
        append_history({"photos": 3, "top1": 0.67, ...}, "{name}", date(2026, 10, 15))
    """
    is_new = not path.exists()
    with open(path, "a", newline="") as file:
        writer = csv.writer(file)
        if is_new:
            writer.writerow(HISTORY_COLUMNS)
        writer.writerow([
            run_date.isoformat(),
            template,
            summary["photos"],
            f"{summary['top1']:.3f}",
            f"{summary['top3']:.3f}",
            f"{summary['recall_at_5']:.3f}",
        ])


def print_report(template: str, results: list[PhotoResult]) -> None:
    """Print one wording's summary, then each photo's top 5 with ✓ (on plate) or ✗."""
    summary = summarize(results)
    print(f"\n=== Template: {template!r}  (n={summary['photos']} photos) ===")
    print(
        f"top-1 {summary['top1']:.0%}   top-3 {summary['top3']:.0%}   "
        f"recall@5 {summary['recall_at_5']:.1%}   "
        "dishes found {} of {}".format(*count_found(results))
    )
    for result in results:
        print(f"\n  {result.photo}  ({len(result.true_dishes)} dishes on plate)")
        for rank, guess in enumerate(result.guesses, start=1):
            mark = "✓" if guess.name in result.true_dishes else "✗"
            print(f"    {rank}. {mark} {guess.score:.3f}  {guess.name}")


def main() -> None:
    """Evaluate every prompt wording on all labeled photos and log the results."""
    parser = argparse.ArgumentParser(description="Score the plate recognizer on labeled photos.")
    parser.add_argument(
        "--training", action="store_true",
        help="use photos logged in the app (docker-data/photos/ if it exists, else ml/training_photos/) instead of ml/eval_photos/",
    )
    parser.add_argument(
        "--any-meal", action="store_true", help='guess from the whole day\'s menu, like picking meal "Any" in the app'
    )
    args = parser.parse_args()
    labels_path, photo_dir = (TRAINING_LABELS_PATH, TOOLS_PHOTO_DIR) if args.training else (LABELS_PATH, EVAL_DIR)
    # App photos were saved next to the Docker database. The hand-labeled plates' menus were
    # scraped into the local one, and docker-data/ is missing 5 of their 7 days.
    db_path = TOOLS_DB_PATH if args.training else DB_PATH

    if not labels_path.exists():
        print(f"No {labels_path}. Run: .venv/bin/python -m ml.export_training_data")
        return
    try:
        photos = read_labels(labels_path, strict=True)
        if not photos:
            print(f"No usable labeled photos in {labels_path.name} yet.")
            return
        conn = open_read_only(db_path)
        plates, problems = prepare_plates(photos, conn, photo_dir, args.any_meal)
        conn.close()
        require_every_plate(problems, len(photos))
    except SkippedPlateError as error:
        sys.exit(f"ERROR: {error}\nMenus were read from {db_path} (set MACROS_DB_PATH to use another database).")

    from ml.plate_scorer import load_app_scorer

    print(f"Scoring {len(plates)} of {len(photos)} labeled plates, menus from {db_path}")
    scorer = load_app_scorer()  # the model /recognize uses on this computer; reused for every wording
    model = scorer.model.name_or_path.split("/")[-1]
    print(f"Model: {model} on {scorer.device}")
    # Rows before 2026-12-30 have no [model] and are CLIP ViT-B/32.
    # eval_history.csv tracks the hand-labeled set with known meals only, so its trend compares like with like.
    log_history = not args.training and not args.any_meal
    for template in TEMPLATES:
        results = score_plates(plates, scorer, template)
        print_report(template, results)
        if log_history:
            append_history(summarize(results), f"[{model}] {template}", date.today())
    if log_history:
        print(f"\nAppended results to {HISTORY_PATH.name}")


if __name__ == "__main__":
    main()
