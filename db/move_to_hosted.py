# One-time script, run on the laptop: copies what's in the laptop's SQLite database to the
# hosted Postgres one, so the hosted app starts with your meals, all the menus and nutrition so
# far, and the photo model's work on every dish name.
#   1. Open the hosted app on your phone, log any one dish, and note the 8-character device
#      code under Privacy. Do the same (just the code) in the laptop version.
#   2. DATABASE_URL="postgresql://..." .venv/bin/python -m db.move_to_hosted \
#          --from-db docker-data/macros.db --old-device 3f2a9c1e --new-device 7b4d1c2e
# Running it again is safe: rows that are already there are skipped. Nothing on the laptop is
# deleted. Plate photos stay on the laptop, since they're training data.

import argparse
import sys
from datetime import date
from pathlib import Path

from config import DATABASE_URL
from db.claim_old_data import DeviceNotFoundError, find_device_id
from db.connection import Connection, DatabaseUnavailableError
from db.database import NUTRITION_COLUMNS, connect, get_menu, save_dish_vectors

ITEM_COLUMNS = ["recipe_id", *NUTRITION_COLUMNS, "updated_at"]
MENU_COLUMNS = ["date", "hall", "meal", "station", "name", "recipe_id"]
LOG_COLUMNS = ["date", "recipe_id", "name", "servings", "calories", "protein_g", "carbs_g", "fat_g", "logged_at"]


def copy_table(source: Connection, target: Connection, table: str, columns: list[str], order_by: str) -> int:
    """Copy a whole table, skipping rows the target already has.

    Returns:
        How many rows were read (not how many were new).

    Example:
        copy_table(laptop, hosted, "items", ITEM_COLUMNS, "recipe_id")  # -> 1042
    """
    names = ", ".join(columns)
    rows = source.execute(f"SELECT {names} FROM {table} ORDER BY {order_by}").fetchall()
    marks = ", ".join("?" for _ in columns)
    with target:
        target.executemany(
            f"INSERT INTO {table} ({names}) VALUES ({marks}) ON CONFLICT DO NOTHING",
            [tuple(row[column] for column in columns) for row in rows],
        )
    return len(rows)


def copy_meals(source: Connection, target: Connection, old_device: str, new_device: str) -> int:
    """Copy one device's meal logs to another device on the target.

    The link to the plate photo is dropped, because the photos stay on the laptop.

    Returns:
        How many meals were added. Running it again adds none.

    Example:
        copy_meals(laptop, hosted, "3f2a9c1e-...", "7b4d1c2e-...")  # -> 57
    """
    names = ", ".join(LOG_COLUMNS)
    rows = source.execute(f"SELECT {names} FROM meal_logs WHERE device_id = ? ORDER BY id", (old_device,)).fetchall()
    existing = target.execute(f"SELECT {names} FROM meal_logs WHERE device_id = ?", (new_device,)).fetchall()
    # Meals have no natural ID, so compare everything. A list, not a set: logging the same dish
    # twice in the same second is two real meals, and each should match only one copy.
    already_there = [tuple(row[column] for column in LOG_COLUMNS) for row in existing]
    new = []
    for row in rows:
        values = tuple(row[column] for column in LOG_COLUMNS)
        if values in already_there:
            already_there.remove(values)
        else:
            new.append((*values, new_device))
    marks = ", ".join("?" for _ in range(len(LOG_COLUMNS) + 1))
    with target:
        target.executemany(f"INSERT INTO meal_logs ({names}, device_id) VALUES ({marks})", new)
    return len(new)


def copy_dish_vectors(source: Connection, target: Connection, cache_dir: Path) -> int:
    """Run every dish name through the photo model here, and store the results on the target.

    It takes a few minutes on a laptop, but would use up a lot of Vercel's free computing time.

    Returns:
        How many prompts are now stored.
    """
    # Imported here because it loads torch, which only this step needs.
    from ml.candidates import is_candidate
    from ml.plate_scorer import CPU_MODEL, PlateScorer
    from ml.recognizer import build_prompts, portion_prompts

    menus = source.execute("SELECT DISTINCT date, hall FROM menu_entries").fetchall()
    rows = [row for menu in menus for row in get_menu(source, date.fromisoformat(menu["date"]), menu["hall"])]
    names = list(dict.fromkeys(row.name for row in rows if is_candidate(row)))
    prompts = build_prompts(names) + portion_prompts(names)
    if not prompts:
        return 0
    # The hosted app uses the small model, so its vectors are the ones needed, even on a Mac.
    scorer = PlateScorer(CPU_MODEL, "cpu", cache_dir / f"dish_embeddings_{CPU_MODEL.split('/')[-1]}.pt")
    vectors = scorer.embed_texts(prompts).numpy()
    save_dish_vectors(target, CPU_MODEL, dict(zip(prompts, vectors)))
    return len(prompts)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Returns the exit code (0 ok, 1 something is missing).

    Example:
        main(["--from-db", "docker-data/macros.db", "--old-device", "3f2a9c1e", "--new-device", "7b4d1c2e"])
    """
    parser = argparse.ArgumentParser(description="Copy the laptop's meals, menus and nutrition to the hosted database.")
    parser.add_argument("--from-db", required=True, type=Path, help="the laptop's SQLite file, e.g. docker-data/macros.db")
    parser.add_argument("--old-device", help="device code shown in the laptop version (leave out to copy no meals)")
    parser.add_argument("--new-device", help="device code shown in the hosted version")
    parser.add_argument("--skip-vectors", action="store_true", help="don't prepare dish names for the photo model")
    args = parser.parse_args(argv)

    if not DATABASE_URL:
        print("Error: set DATABASE_URL to the hosted database's address first.", file=sys.stderr)
        return 1
    if not args.from_db.is_file():  # sqlite3 would quietly create an empty database
        print(f"Error: there's no database at {args.from_db}.", file=sys.stderr)
        return 1
    if bool(args.old_device) != bool(args.new_device):
        print("Error: to copy meals, give both --old-device and --new-device.", file=sys.stderr)
        return 1

    source = connect(str(args.from_db))
    try:
        target = connect(DATABASE_URL)
    except DatabaseUnavailableError as error:
        print(f"Error: {error}", file=sys.stderr)
        source.close()
        return 1
    try:
        # Both looked up before copying anything, so a typo changes nothing.
        devices = None
        if args.old_device:
            devices = find_device_id(source, args.old_device), find_device_id(target, args.new_device)
        print(f"Nutrition: {copy_table(source, target, 'items', ITEM_COLUMNS, 'recipe_id')} dishes")
        print(f"Menus: {copy_table(source, target, 'menu_entries', MENU_COLUMNS, 'id')} entries")
        if devices:
            print(f"Meals: {copy_meals(source, target, *devices)} added")
        if not args.skip_vectors:
            print("Preparing dish names for the photo model (a few minutes)...")
            print(f"Dish names: {copy_dish_vectors(source, target, args.from_db.parent)} prompts ready")
    except DeviceNotFoundError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    finally:
        source.close()
        target.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
