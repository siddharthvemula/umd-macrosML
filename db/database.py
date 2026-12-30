# The app's SQLite database: where scraped menus and nutrition are stored, plus the
# meals a student logs. The scraper writes menus into it (save_menu, save_nutrition)
# and the backend reads them (get_menu, get_nutrition) and manages meal logs
# (log_meal, log_meals, get_meal_logs, delete_meal_log, get_daily_totals). It also acts as our cache: has_nutrition lets the scraper skip
# dishes whose label we already have, so we don't re-download them from UMD.
# Plate photos sent to the recognizer are recorded in `photos` (save_photo); a meal log
# with a photo_id says "this dish was on that photo", which is our ML training label.
# get_photo_labels gathers those labels for ml/export_training_data.py.
# Meal logs and photos store the device_id that made them, and every read/delete of
# them filters by it, so one student never sees or changes another's data.

import json
import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Set

from config import DB_PATH
from scraper.label_parser import NutritionLabel
from scraper.menu_parser import MenuItem

# data/macros.db locally; MACROS_DB_PATH overrides it on the server (see config.py).
DEFAULT_DB_PATH = DB_PATH

# Two tables:
#   items        - one row per dish (keyed by UMD's recipe ID) with its nutrition.
#                  A banana served every day is stored once here.
#   menu_entries - one row per "dish X served at hall H, meal M, on date D".
# menu_entries keeps the dish name itself and has no foreign key to items, so a
# menu can be saved even if one dish's label failed to download. get_menu then
# shows that dish with nutrition=None instead of losing it.
SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    recipe_id    TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    serving_size TEXT NOT NULL,
    calories     REAL NOT NULL,
    protein_g    REAL NOT NULL,
    carbs_g      REAL NOT NULL,
    fat_g        REAL NOT NULL,
    sat_fat_g    REAL,
    sugar_g      REAL,
    fiber_g      REAL,
    sodium_mg    REAL,
    ingredients  TEXT NOT NULL,
    allergens    TEXT NOT NULL,  -- JSON list, e.g. '["Gluten", "Milk"]'
    updated_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS menu_entries (
    id        INTEGER PRIMARY KEY,
    date      TEXT NOT NULL,  -- ISO format, e.g. '2026-10-12'
    hall      TEXT NOT NULL,
    meal      TEXT NOT NULL,
    station   TEXT NOT NULL,
    name      TEXT NOT NULL,
    recipe_id TEXT NOT NULL,
    UNIQUE (date, hall, meal, recipe_id)
);

-- One row per dish a student logged. The macros are copied from items at log time
-- (per serving), so re-scraping a dish later never changes a past log.
CREATE TABLE IF NOT EXISTS meal_logs (
    id        INTEGER PRIMARY KEY,
    date      TEXT NOT NULL,  -- campus date the meal counts toward, ISO format
    recipe_id TEXT NOT NULL,
    name      TEXT NOT NULL,
    servings  REAL NOT NULL,  -- e.g. 1.5 for one and a half servings
    calories  REAL NOT NULL,
    protein_g REAL NOT NULL,
    carbs_g   REAL NOT NULL,
    fat_g     REAL NOT NULL,
    logged_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,  -- UTC
    photo_id  INTEGER,  -- photos.id if logged from a plate photo, else NULL
    device_id TEXT,     -- which phone/browser logged it (random ID, see api/deps.py)
    suggested_servings REAL  -- CLIP's portion guess when logged from a photo, else NULL
);

-- One row per plate photo the recognizer saw. The image itself is a file on disk
-- (databases are bad at big blobs); this row says where it is and what menu it was
-- matched against. Its labels are the meal_logs rows that point to it.
CREATE TABLE IF NOT EXISTS photos (
    id          INTEGER PRIMARY KEY,
    date        TEXT NOT NULL,  -- campus date, ISO format
    hall        TEXT NOT NULL,  -- display name, like menu_entries.hall
    meal        TEXT,           -- e.g. 'Lunch'; NULL if the whole day's menu was used
    filename    TEXT NOT NULL UNIQUE,  -- e.g. '3f2a...c1.jpg', inside the photo folder
    uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,  -- UTC
    device_id   TEXT,  -- which phone/browser uploaded it
    uploaded_on TEXT   -- campus date the upload happened (date is the menu's day, which can be in the past)
);
"""

NUTRITION_COLUMNS = [
    "name", "serving_size", "calories", "protein_g", "carbs_g", "fat_g",
    "sat_fat_g", "sugar_g", "fiber_g", "sodium_mg", "ingredients", "allergens",
]


@dataclass
class MenuRow:
    """One dish on a day's menu, joined with its nutrition (if we have it).

    Example:
        MenuRow(name="Banana", recipe_id="111*1", station="Fruit", meal="Breakfast",
                nutrition=NutritionLabel(name="Banana", calories=109.8, ...))
    """

    name: str
    recipe_id: str
    station: str
    meal: str
    # None means the label hasn't been scraped yet (e.g. its download failed).
    nutrition: Optional[NutritionLabel]


@dataclass
class MealLog:
    """One logged dish. Macros are per serving; multiply by servings for the total.

    Example:
        MealLog(id=1, date=date(2026, 10, 12), recipe_id="111*1", name="Banana",
                servings=2.0, calories=109.8, protein_g=1.3, carbs_g=28.2, fat_g=0.4,
                logged_at="2026-10-12 16:30:00")
    """

    id: int
    date: date
    recipe_id: str
    name: str
    servings: float
    calories: float
    protein_g: float
    carbs_g: float
    fat_g: float
    logged_at: str
    # The plate photo this dish was logged from, or None if logged from the menu.
    photo_id: Optional[int] = None
    # The device that logged it; None only for logs made before devices existed.
    device_id: Optional[str] = None
    # CLIP's portion suggestion for a dish logged from a photo (servings is what was chosen).
    suggested_servings: Optional[float] = None


@dataclass
class PhotoLabels:
    """A saved plate photo plus the dishes logged from it (its training labels).

    Example:
        PhotoLabels(photo_id=1, filename="3f2a.jpg", date=date(2026, 10, 15),
                    hall="Yahentamitsi", meal="Lunch", dishes=["Spanish Rice", "Guacamole"])
    """

    photo_id: int
    filename: str
    date: date
    hall: str
    meal: Optional[str]  # None if the whole day's menu was used
    dishes: List[str]


@dataclass
class DailyTotals:
    """A day's macro totals across all logged dishes (servings already applied).

    Example:
        DailyTotals(calories=829.2, protein_g=27.4, carbs_g=104.4, fat_g=10.3, meal_count=2)
    """

    calories: float
    protein_g: float
    carbs_g: float
    fat_g: float
    meal_count: int


def connect(path: str = str(DEFAULT_DB_PATH), check_same_thread: bool = True) -> sqlite3.Connection:
    """Open the database (creating the file and tables if needed).

    Args:
        path: File path for the database, or ":memory:" for a throwaway one (tests).
        check_same_thread: sqlite3's guard that a connection is only used by the thread
            that opened it. The API turns it off (see api/deps.py).

    Returns:
        An open connection whose rows can be read by column name.

    Example:
        conn = connect(":memory:")
    """
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row  # lets us write row["calories"] instead of row[2]
    create_tables(conn)
    return conn


def create_tables(conn: sqlite3.Connection) -> None:
    """Create the tables if they don't exist yet. Safe to call more than once.

    Example:
        create_tables(conn)  # second call does nothing
    """
    conn.executescript(SCHEMA)
    _add_missing_columns(conn)


# Columns added after a table first shipped: (table, column, SQL type). CREATE TABLE IF
# NOT EXISTS skips a table that already exists, so an older database file would never
# get these. This list is a tiny "migration" step that adds them.
ADDED_COLUMNS = [
    ("meal_logs", "photo_id", "INTEGER"),
    ("meal_logs", "device_id", "TEXT"),
    ("photos", "device_id", "TEXT"),
    ("meal_logs", "suggested_servings", "REAL"),
    ("photos", "uploaded_on", "TEXT"),
]


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """Add any column from ADDED_COLUMNS that an older database file is missing.

    Example:
        A database made before photo_id existed gets `meal_logs.photo_id` (NULL for old rows).
    """
    for table, column, sql_type in ADDED_COLUMNS:
        # PRAGMA table_info lists a table's columns; row["name"] is each column's name.
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            with conn:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}")


def save_nutrition(conn: sqlite3.Connection, recipe_id: str, label: NutritionLabel) -> None:
    """Insert a dish's nutrition, or overwrite it if the dish is already stored.

    Args:
        recipe_id: UMD's ID for the dish, e.g. "080603*4".
        label: The parsed nutrition label.

    Example:
        save_nutrition(conn, "111*1", banana_label)
    """
    values = [getattr(label, column) for column in NUTRITION_COLUMNS]
    # SQLite has no list type, so allergens are stored as JSON text.
    values[NUTRITION_COLUMNS.index("allergens")] = json.dumps(label.allergens)

    columns = ", ".join(NUTRITION_COLUMNS)
    placeholders = ", ".join("?" for _ in NUTRITION_COLUMNS)
    updates = ", ".join(f"{column} = excluded.{column}" for column in NUTRITION_COLUMNS)
    # "Upsert": if this recipe_id exists, update it in place (UMD may fix a label).
    # The ? placeholders let sqlite3 escape values, which prevents SQL injection.
    with conn:
        conn.execute(
            f"""
            INSERT INTO items (recipe_id, {columns}) VALUES (?, {placeholders})
            ON CONFLICT (recipe_id) DO UPDATE SET {updates}, updated_at = CURRENT_TIMESTAMP
            """,
            [recipe_id, *values],
        )


def has_nutrition(conn: sqlite3.Connection, recipe_id: str) -> bool:
    """Check whether we already stored this dish's nutrition (so we can skip fetching it).

    Example:
        has_nutrition(conn, "111*1")  # -> True after save_nutrition(conn, "111*1", ...)
    """
    row = conn.execute("SELECT 1 FROM items WHERE recipe_id = ?", (recipe_id,)).fetchone()
    return row is not None


def save_menu(conn: sqlite3.Connection, menu_date: date, hall: str, items: List[MenuItem]) -> None:
    """Store a hall's menu for one day, replacing whatever was saved for that day before.

    Args:
        menu_date: The day the menu is for.
        hall: Dining hall name, e.g. "South Campus".
        items: Dishes from parse_menu_page. An empty list saves an empty day.

    Example:
        save_menu(conn, date(2026, 10, 12), "South Campus", menu_items)
    """
    # Replace the whole day instead of merging, so a dish UMD removed from the menu
    # disappears on re-scrape. Inside `with conn`, the delete and inserts happen as
    # one transaction: if anything fails, the old menu is kept untouched.
    with conn:
        conn.execute(
            "DELETE FROM menu_entries WHERE date = ? AND hall = ?",
            (menu_date.isoformat(), hall),
        )
        # OR IGNORE: if a dish is listed twice in the same meal, keep the first one.
        conn.executemany(
            """
            INSERT OR IGNORE INTO menu_entries (date, hall, meal, station, name, recipe_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (menu_date.isoformat(), hall, item.meal, item.station, item.name, item.recipe_id)
                for item in items
            ],
        )


def get_menu(conn: sqlite3.Connection, menu_date: date, hall: str) -> List[MenuRow]:
    """Get a hall's menu for one day, with each dish's nutrition attached.

    Returns:
        Dishes in the order they were saved (the order on UMD's page).
        An empty list if no menu is stored for that day.

    Example:
        get_menu(conn, date(2026, 10, 12), "South Campus")[0].nutrition.protein_g  # -> 15.0
    """
    # LEFT JOIN keeps menu dishes even when they have no row in items yet.
    rows = conn.execute(
        """
        SELECT menu_entries.name AS menu_name, menu_entries.recipe_id,
               menu_entries.station, menu_entries.meal, items.*
        FROM menu_entries
        LEFT JOIN items ON items.recipe_id = menu_entries.recipe_id
        WHERE menu_entries.date = ? AND menu_entries.hall = ?
        ORDER BY menu_entries.id
        """,
        (menu_date.isoformat(), hall),
    ).fetchall()
    return [_row_to_menu_row(row) for row in rows]


def get_nutrition(conn: sqlite3.Connection, recipe_id: str) -> Optional[NutritionLabel]:
    """Look up one dish's stored nutrition.

    Returns:
        The NutritionLabel, or None if we don't have this dish's label.

    Example:
        get_nutrition(conn, "111*1").calories  # -> 109.8
    """
    row = conn.execute("SELECT * FROM items WHERE recipe_id = ?", (recipe_id,)).fetchone()
    return None if row is None else _row_to_label(row)


def _row_to_label(row: sqlite3.Row) -> NutritionLabel:
    """Turn a row that has the items columns into a NutritionLabel (decoding allergens JSON)."""
    values = {column: row[column] for column in NUTRITION_COLUMNS}
    values["allergens"] = json.loads(values["allergens"])
    return NutritionLabel(**values)


def _row_to_menu_row(row: sqlite3.Row) -> MenuRow:
    """Turn one joined database row into a MenuRow (nutrition=None if the join found nothing)."""
    # calories is NOT NULL in items, so NULL here means the LEFT JOIN found no item row.
    nutrition = _row_to_label(row) if row["calories"] is not None else None
    return MenuRow(
        name=row["menu_name"],
        recipe_id=row["recipe_id"],
        station=row["station"],
        meal=row["meal"],
        nutrition=nutrition,
    )


class UnknownDishError(Exception):
    """Raised when a dish can't be logged because we have no nutrition stored for it.

    `recipe_id` says which dish, so the API can name it in its error message.
    """

    def __init__(self, recipe_id: str) -> None:
        super().__init__(f"No nutrition stored for '{recipe_id}'.")
        self.recipe_id = recipe_id


@dataclass
class DishToLog:
    """One dish in a group being logged together (see log_meals)."""

    recipe_id: str
    servings: float
    suggested_servings: Optional[float] = None


def _insert_meal_log(
    conn: sqlite3.Connection, day: date, dish: DishToLog, photo_id: Optional[int], device_id: str
) -> MealLog:
    """Insert one meal log WITHOUT committing, so the caller decides what is saved together.

    Raises:
        UnknownDishError: if we have no nutrition for the dish.

    Example:
        with conn:  # commits at the end, or undoes everything on an error
            _insert_meal_log(conn, day, DishToLog("111*1", 1.5), None, "d1")
    """
    label = get_nutrition(conn, dish.recipe_id)
    if label is None:
        raise UnknownDishError(dish.recipe_id)
    cursor = conn.execute(
        """
        INSERT INTO meal_logs
            (date, recipe_id, name, servings, calories, protein_g, carbs_g, fat_g,
             photo_id, device_id, suggested_servings)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (day.isoformat(), dish.recipe_id, label.name, dish.servings,
         label.calories, label.protein_g, label.carbs_g, label.fat_g, photo_id, device_id,
         dish.suggested_servings),
    )
    # Read the row back so the result includes the id and logged_at SQLite filled in.
    row = conn.execute("SELECT * FROM meal_logs WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _row_to_meal_log(row)


def log_meal(
    conn: sqlite3.Connection, day: date, recipe_id: str, servings: float,
    photo_id: Optional[int] = None, *, device_id: str, suggested_servings: Optional[float] = None,
) -> Optional[MealLog]:
    """Log that a student ate `servings` of a dish on `day`.

    Args:
        photo_id: The plate photo this dish was picked from (see save_photo), or None.
            Check it belongs to this device first with photo_exists.
        device_id: Which device logged it. Keyword-only (after the `*`), so a caller
            can't forget it or mix it up with another string argument.
        suggested_servings: CLIP's portion guess for a photo guess, or None. Stored next to
            the chosen `servings`, so the pair shows how far off the suggestion was.

    Returns:
        The saved MealLog, or None (and nothing saved) if we have no nutrition for
        this dish, since we can't count macros we don't know.

    Example:
        log_meal(conn, date(2026, 10, 12), "111*1", 1.5, device_id="d1").calories  # -> 109.8
    """
    try:
        with conn:
            return _insert_meal_log(
                conn, day, DishToLog(recipe_id, servings, suggested_servings), photo_id, device_id
            )
    except UnknownDishError:
        return None


def log_meals(
    conn: sqlite3.Connection, day: date, dishes: List[DishToLog],
    photo_id: Optional[int] = None, *, device_id: str,
) -> List[MealLog]:
    """Log several dishes from one plate together: either all are saved or none are.

    Args:
        dishes: The dishes and how much of each was eaten.
        photo_id: The plate photo they came from, or None. Check it with photo_exists first.
        device_id: Which device logged them.

    Returns:
        The saved logs, in the same order as `dishes`.

    Raises:
        UnknownDishError: if any dish has no nutrition. Nothing is saved then.

    Example:
        log_meals(conn, day, [DishToLog("111*1", 1), DishToLog("222*1", 0.5)], device_id="d1")
        # -> [MealLog(name="Banana", ...), MealLog(name="Spanish Rice", ...)]
    """
    # One `with conn` around the whole loop makes it one transaction: an error on the third
    # dish also undoes the first two, so a plate is never half-logged.
    with conn:
        return [_insert_meal_log(conn, day, dish, photo_id, device_id) for dish in dishes]


def get_meal_logs(conn: sqlite3.Connection, day: date, *, device_id: str) -> List[MealLog]:
    """Get every dish one device logged on `day`, oldest first. An empty list if none.

    Example:
        [log.name for log in get_meal_logs(conn, date(2026, 10, 12), device_id="d1")]
        # -> ["Banana", ...]
    """
    rows = conn.execute(
        "SELECT * FROM meal_logs WHERE date = ? AND device_id = ? ORDER BY id",
        (day.isoformat(), device_id),
    ).fetchall()
    return [_row_to_meal_log(row) for row in rows]


def delete_meal_log(conn: sqlite3.Connection, log_id: int, *, device_id: str) -> bool:
    """Delete one of this device's meal logs.

    Returns:
        True if it was deleted, False if no log has that id *for this device*, so one
        student can't delete another's log by guessing ids.

    Example:
        delete_meal_log(conn, 1, device_id="d1")  # -> True, then False if called again
    """
    with conn:
        cursor = conn.execute(
            "DELETE FROM meal_logs WHERE id = ? AND device_id = ?", (log_id, device_id)
        )
    return cursor.rowcount > 0


def get_daily_totals(conn: sqlite3.Connection, day: date, *, device_id: str) -> DailyTotals:
    """Add up one device's macros for a day, multiplying each dish by its servings.

    Returns:
        The totals. A day with nothing logged gives all zeros.

    Example:
        # 2 bananas (109.8 cal each) + 1 burger (240.8 cal)
        get_daily_totals(conn, date(2026, 10, 12), device_id="d1").calories  # -> 460.4
    """
    # SUM over zero rows is NULL in SQL, so COALESCE turns that into 0.
    row = conn.execute(
        """
        SELECT COALESCE(SUM(calories * servings), 0)  AS calories,
               COALESCE(SUM(protein_g * servings), 0) AS protein_g,
               COALESCE(SUM(carbs_g * servings), 0)   AS carbs_g,
               COALESCE(SUM(fat_g * servings), 0)     AS fat_g,
               COUNT(*)                               AS meal_count
        FROM meal_logs WHERE date = ? AND device_id = ?
        """,
        (day.isoformat(), device_id),
    ).fetchone()
    return DailyTotals(**dict(row))


def get_totals_by_day(conn: sqlite3.Connection, start: date, end: date, *, device_id: str) -> Dict[date, DailyTotals]:
    """Add up one device's macros for each day from `start` to `end` (both included).

    Returns:
        A dict of day -> totals. Days with nothing logged are left out.

    Example:
        get_totals_by_day(conn, date(2026, 10, 11), date(2026, 10, 17), device_id="d1")
        # -> {date(2026, 10, 12): DailyTotals(calories=460.4, ...)}
    """
    # GROUP BY makes one row per day, so a week is one query instead of seven. ISO dates sort
    # as text in the same order as real dates, so BETWEEN works on them.
    rows = conn.execute(
        """
        SELECT date,
               SUM(calories * servings)  AS calories,
               SUM(protein_g * servings) AS protein_g,
               SUM(carbs_g * servings)   AS carbs_g,
               SUM(fat_g * servings)     AS fat_g,
               COUNT(*)                  AS meal_count
        FROM meal_logs WHERE date BETWEEN ? AND ? AND device_id = ?
        GROUP BY date
        """,
        (start.isoformat(), end.isoformat(), device_id),
    ).fetchall()
    totals_by_day = {}
    for row in rows:
        fields = dict(row)
        # Popped on its own line: Python evaluates the right side of an assignment first.
        day = date.fromisoformat(fields.pop("date"))
        totals_by_day[day] = DailyTotals(**fields)
    return totals_by_day


def get_logged_days(conn: sqlite3.Connection, *, device_id: str) -> Set[date]:
    """Get every day one device logged at least one dish on (used for the streak).

    Example:
        get_logged_days(conn, device_id="d1")  # -> {date(2026, 10, 11), date(2026, 10, 12)}
    """
    rows = conn.execute("SELECT DISTINCT date FROM meal_logs WHERE device_id = ?", (device_id,)).fetchall()
    return {date.fromisoformat(row["date"]) for row in rows}


def save_photo(
    conn: sqlite3.Connection, day: date, hall: str, meal: Optional[str], filename: str,
    *, device_id: str, uploaded_on: Optional[date] = None,
) -> int:
    """Record a plate photo that was saved to disk as `filename`.

    Args:
        day: The campus date whose menu the photo was matched against (the day the plate
            was eaten, which can be in the past).
        hall: Hall display name, e.g. "Yahentamitsi".
        meal: e.g. "Lunch", or None if the whole day's menu was used.
        filename: The file's name inside the photo folder.
        device_id: Which device uploaded it (for the daily cap and deletion requests).
        uploaded_on: The campus date of the upload, which the daily cap counts. Defaults
            to `day`, which is right when you photograph a plate the same day.

    Returns:
        The new photo's id, which meal logs use as photo_id.

    Example:
        save_photo(conn, date(2026, 10, 15), "Yahentamitsi", "Lunch", "3f2a.jpg", device_id="d1")
        # -> 1
    """
    with conn:
        cursor = conn.execute(
            "INSERT INTO photos (date, hall, meal, filename, device_id, uploaded_on)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (day.isoformat(), hall, meal, filename, device_id, (uploaded_on or day).isoformat()),
        )
    return cursor.lastrowid


def photo_exists(conn: sqlite3.Connection, photo_id: int, *, device_id: str) -> bool:
    """Check whether this device uploaded a photo with this id.

    Another device's photo counts as missing, so nobody can attach labels to it.

    Example:
        photo_exists(conn, 1, device_id="d1")  # -> True after d1's first save_photo
    """
    row = conn.execute(
        "SELECT 1 FROM photos WHERE id = ? AND device_id = ?", (photo_id, device_id)
    ).fetchone()
    return row is not None


def count_photos(conn: sqlite3.Connection, day: date, *, device_id: str) -> int:
    """Count the photos one device uploaded on a campus day (for the daily upload cap).

    Counts by upload day, not menu day, so uploading photos of old plates can't get around
    the cap. Photos saved before `uploaded_on` existed fall back to their menu day.

    Example:
        count_photos(conn, date(2026, 10, 15), device_id="d1")  # -> 3
    """
    row = conn.execute(
        "SELECT COUNT(*) FROM photos WHERE COALESCE(uploaded_on, date) = ? AND device_id = ?",
        (day.isoformat(), device_id),
    ).fetchone()
    return row[0]


def get_photo_labels(conn: sqlite3.Connection) -> List[PhotoLabels]:
    """Get every photo that has at least one dish logged from it, oldest photo first.

    Photos nobody logged from are left out: with no dishes, there's nothing to learn.

    Returns:
        One PhotoLabels per photo. Each dish name appears once, in the order it was
        logged, even if it was logged twice (e.g. two servings logged separately).

    Example:
        get_photo_labels(conn)[0].dishes  # -> ["Spanish Rice", "Guacamole"]
    """
    # The JOIN gives one row per (photo, logged dish); we group them per photo below.
    rows = conn.execute(
        """
        SELECT photos.id, photos.filename, photos.date, photos.hall, photos.meal,
               meal_logs.name AS dish
        FROM photos
        JOIN meal_logs ON meal_logs.photo_id = photos.id
        ORDER BY photos.id, meal_logs.id
        """
    ).fetchall()

    labels_by_id: dict[int, PhotoLabels] = {}
    for row in rows:
        labels = labels_by_id.setdefault(
            row["id"],
            PhotoLabels(
                photo_id=row["id"], filename=row["filename"], date=date.fromisoformat(row["date"]),
                hall=row["hall"], meal=row["meal"], dishes=[],
            ),
        )
        if row["dish"] not in labels.dishes:
            labels.dishes.append(row["dish"])
    return list(labels_by_id.values())


def _row_to_meal_log(row: sqlite3.Row) -> MealLog:
    """Turn one meal_logs row into a MealLog (parsing the ISO date text back into a date)."""
    values = dict(row)
    values["date"] = date.fromisoformat(values["date"])
    return MealLog(**values)
