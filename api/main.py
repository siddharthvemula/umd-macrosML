# The FastAPI backend: serves the menus and nutrition the scraper saved to the
# database, lets a student log meals and see their daily totals, and guesses which
# dishes are on a plate photo (POST /recognize), saving each photo so the dishes logged
# from it become ML training data. Meal logs and photos belong to a device (the
# X-Device-Id header, see api/deps.py), so each student sees only their own. Run it locally with
#   .venv/bin/uvicorn api.main:app --reload
# then open http://127.0.0.1:8000/docs to try the endpoints in the browser.

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date, timedelta

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile

from api.deps import (
    get_db, get_device_id, get_fetcher, get_photo_saver, get_scorer, get_site_photo_limit, get_today, require_cron_secret,
    start_warm_up,
)
from api.schemas import (
    DailySummaryOut, GuessOut, HallOut, MealBatchIn, MealLogIn, MealLogOut, MenuItemOut, MenuOut,
    NutritionOut, RecognizeOut, StreakOut,
)
from api.daily_job import run_daily_job
from api.remote_scorer import PhotoModelError, RemotePlateScorer
from db.connection import Connection
from db.database import (
    DailyTotals, DishToLog, MealLog, UnknownDishError, claim_photo_scan, count_photos, delete_meal_log, get_daily_totals,
    get_logged_days, get_meal_logs, get_menu, get_nutrition, get_totals_by_day, log_meal, log_meals,
    photo_exists, save_photo,
)
from ml.candidates import is_candidate
from ml.photo_store import PhotoSaveError
from ml.recognizer import BadPhotoError, ImageTextScorer, load_photo, rank_menu_items, suggest_servings
from scraper.daily_scrape import HALLS, ScrapeError, scrape_hall
from scraper.fetcher import Fetcher

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Start loading the photo model as soon as the server starts (FastAPI calls this)."""
    start_warm_up()
    yield


app = FastAPI(title="UMD Dining Macro Tracker", lifespan=lifespan)


def hall_id(hall_name: str) -> str:
    """Turn a hall's display name into its URL-friendly ID.

    Example:
        hall_id("South Campus")  # -> "south_campus"
    """
    return hall_name.lower().replace(" ", "_")


# Built once from the scraper's HALLS, so adding a hall there adds it to the API too.
HALL_NAMES_BY_ID: dict[str, str] = {hall_id(name): name for name in HALLS}


@app.get("/health")
def health_check(conn: Connection = Depends(get_db)) -> dict[str, str]:
    """Tell a hosting service the server is up and can reach its database.

    Hosts call this every few seconds and restart the server if it stops answering.
    It runs a trivial query instead of using the photo model, so it stays fast.

    Example:
        GET /health  # -> {"status": "ok"}
    """
    conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/halls")
def list_halls() -> list[HallOut]:
    """List the dining halls we have menus for.

    Example response: [{"id": "south_campus", "name": "South Campus"}]
    """
    return [HallOut(id=id_, name=name) for id_, name in HALL_NAMES_BY_ID.items()]


# Phone photos are usually 2-5 MB; anything far bigger is probably not a plate photo.
MAX_PHOTO_BYTES = 10 * 1024 * 1024
# A few meals a day plus retakes is well under this. The cap stops one device (or a
# script) from filling the server's disk with photos.
MAX_PHOTOS_PER_DAY = 20


def get_hall_name(hall: str) -> str:
    """Look up a hall ID's display name, or raise a 404 for an unknown hall.

    Example:
        get_hall_name("south_campus")  # -> "South Campus"
    """
    hall_name = HALL_NAMES_BY_ID.get(hall)
    if hall_name is None:
        raise HTTPException(status_code=404, detail=f"Unknown hall '{hall}'. See /halls for valid IDs.")
    return hall_name


def ensure_menu_stored(conn: Connection, fetcher: Fetcher, hall_name: str, day: date) -> None:
    """Scrape one hall's menu for a day if we have nothing stored for it.

    Lets a student photograph a plate from a day the daily scrape never ran. A failed
    scrape isn't an error here: the caller sees an empty menu and answers "no guesses",
    the same as a day UMD has no menu for. Nothing is saved on failure (scrape_hall
    checks first), so the next photo tries again.

    Example:
        ensure_menu_stored(conn, Fetcher(), "Yahentamitsi", date(2026, 11, 3))
        # menu_entries now has that day's Yahentamitsi dishes, and any new nutrition labels
    """
    if get_menu(conn, day, hall_name):
        return
    try:
        scrape_hall(conn, fetcher, hall_name, HALLS[hall_name], day)
    except ScrapeError as error:
        logger.warning("Auto-scrape failed: %s", error)


@app.get("/menu")
def read_menu(
    hall: str,
    # alias: the URL says ?date=..., but naming the variable `date` would hide the date type.
    menu_date: date | None = Query(None, alias="date"),
    conn: Connection = Depends(get_db),
    today: date = Depends(get_today),
) -> MenuOut:
    """Get one hall's menu for a day, with each dish's nutrition.

    Query params:
        hall: Hall ID from /halls, e.g. "south_campus".
        date: Optional, e.g. "2026-10-12". Defaults to today (Eastern time).

    Returns:
        The menu; items is [] if nothing is stored for that day.
        404 if the hall is unknown, 422 (automatic) if the date isn't a valid date.

    Example:
        GET /menu?hall=south_campus&date=2026-10-12
    """
    day = menu_date or today
    rows = get_menu(conn, day, get_hall_name(hall))
    return MenuOut(hall=hall, date=day, items=[MenuItemOut.model_validate(row) for row in rows])


@app.get("/items/{recipe_id}")
def read_item_nutrition(recipe_id: str, conn: Connection = Depends(get_db)) -> NutritionOut:
    """Get one dish's nutrition per serving by its UMD recipe ID.

    Returns:
        The nutrition. 404 if we haven't scraped this dish's label (or the ID is wrong).

    Example:
        GET /items/080603*4  # -> {"name": "Fresh Chicken Burger", "calories": 240.8, ...}
    """
    label = get_nutrition(conn, recipe_id)
    if label is None:
        raise HTTPException(status_code=404, detail=f"No nutrition stored for recipe '{recipe_id}'.")
    return NutritionOut.model_validate(label)


# A plain `def`, not `async def`: the photo model is slow work, and FastAPI runs plain `def`
# endpoints on a worker thread, so one photo doesn't freeze the server for other requests.
@app.post("/recognize")
def recognize_photo(
    photo: UploadFile = File(...),
    hall: str = Form(...),
    meal: str | None = Form(None),
    # Which day's menu the plate came from (YYYY-MM-DD). Named plate_date so it doesn't hide the date type.
    plate_date: date | None = Form(None, alias="date"),
    conn: Connection = Depends(get_db),
    today: date = Depends(get_today),
    scorer: ImageTextScorer = Depends(get_scorer),
    fetcher: Fetcher = Depends(get_fetcher),
    site_limit: int | None = Depends(get_site_photo_limit),
    save_photo_bytes: Callable[[bytes], str] = Depends(get_photo_saver),
    device_id: str = Depends(get_device_id),
) -> RecognizeOut:
    """Guess which of a day's dishes are on a plate photo (today's, unless a date is given).

    Form fields (multipart upload, like a file input in an HTML form):
        photo: the image file (JPEG/PNG/...).
        hall: hall ID from /halls, e.g. "yahentamitsi".
        meal: optional, e.g. "Lunch". Without it, every dish served that day is a candidate.
        date: optional, e.g. "2026-11-03", for a plate eaten on an earlier day. Defaults to
            today. If we have no menu stored for that hall and day, it is scraped first
            (a few seconds, longer if dishes are new).

    Returns:
        Top 5 guesses, best first, each with nutrition so it can be logged right away,
        plus photo_id: the photo is saved, and POST /meals with that photo_id links a
        logged dish to it as a training label.
        photo_id is null if the photo couldn't be stored; the guesses still come back.
        guesses is [] (and photo_id null, nothing saved) if no menu exists for that day
        (or for that meal). A saved photo is filed under that day, not the upload day.
        400 for a file that isn't an image (or no X-Device-Id) or a date in the future,
        413 if it's over 10 MB, 404 for an unknown hall,
        429 if this device already uploaded 20 photos today, or (on Vercel) if the whole site
        used up its daily photos, 503 if the photo model can't be reached.

    Example:
        POST /recognize  photo=plate.jpg, hall=yahentamitsi, meal=Lunch
        # -> {"guesses": [{"recipe_id": "...", "name": "Fried Chicken Thigh", "score": 0.31, ...}]}
    """
    hall_name = get_hall_name(hall)
    day = plate_date or today
    if day > today:
        raise HTTPException(status_code=400, detail="Pick today or an earlier day: that menu hasn't been served yet.")
    # Checked before running the photo model, so a device over the cap costs the server almost nothing.
    if count_photos(conn, today, device_id=device_id) >= MAX_PHOTOS_PER_DAY:
        raise HTTPException(
            status_code=429,
            detail=f"Daily photo limit reached ({MAX_PHOTOS_PER_DAY}). Log from the menu instead.",
        )

    data = photo.file.read()
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(status_code=413, detail="Photo is too large (max 10 MB).")
    try:
        image = load_photo(data)
    except BadPhotoError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error

    # After the photo is known to be valid, so a junk upload can't trigger a scrape of UMD's site.
    ensure_menu_stored(conn, fetcher, hall_name, day)

    # is_candidate drops dishes with no nutrition (can't be logged) and condiments, cereals,
    # garnishes and Salad Bar toppings (they crowd real dishes out of the top 5). Case-insensitive meal match.
    candidates = [
        row for row in get_menu(conn, day, hall_name)
        if is_candidate(row) and (meal is None or row.meal.lower() == meal.lower())
    ]
    # The recognizer works on names; this maps each guessed name back to its dish.
    rows_by_name = {}
    for row in candidates:
        rows_by_name.setdefault(row.name, row)

    # Last check before the expensive part, so only photos the model really reads are counted.
    if rows_by_name and site_limit is not None and not claim_photo_scan(conn, today, site_limit):
        raise HTTPException(
            status_code=429,
            detail="Everyone together used up today's free photo scans. Log from the menu instead.",
        )

    try:
        guesses = rank_menu_items(image, list(rows_by_name), scorer)
        # Only the 5 guesses get a portion size, not all ~130 candidates (3 prompts each).
        servings = suggest_servings(image, [guess.name for guess in guesses], scorer)
    except PhotoModelError as error:
        logger.error("%s", error)
        raise HTTPException(
            status_code=503, detail="The photo model isn't answering. Try again in a minute, or log from the menu."
        ) from error

    # Save only photos someone could label: with no guesses there's no menu to pick from.
    # The file is written before the database row, so a row never points to a missing file.
    photo_id = None
    if guesses:
        try:
            filename = save_photo_bytes(data)
        except PhotoSaveError as error:
            # The student still gets the guesses and can log them. We only lose a training photo.
            logger.error("%s", error)
            filename = None
        # Filed under the plate's day (that's the menu it was matched to); the cap counts the upload day.
        if filename:
            photo_id = save_photo(conn, day, hall_name, meal, filename, device_id=device_id, uploaded_on=today)

    return RecognizeOut(
        hall=hall, date=day, meal=meal, photo_id=photo_id,
        guesses=[
            GuessOut(
                recipe_id=rows_by_name[guess.name].recipe_id,
                name=guess.name,
                score=round(guess.score, 3),
                suggested_servings=servings[guess.name],
                nutrition=NutritionOut.model_validate(rows_by_name[guess.name].nutrition),
            )
            for guess in guesses
        ],
    )


@app.get("/cron/daily", dependencies=[Depends(require_cron_secret)])
def daily_job(
    conn: Connection = Depends(get_db),
    fetcher: Fetcher = Depends(get_fetcher),
    scorer: ImageTextScorer = Depends(get_scorer),
    today: date = Depends(get_today),
) -> dict[str, list[str]]:
    """Scrape today's menus. Vercel's scheduler calls this every morning (see vercel.json).

    Returns:
        One line per hall, plus one about the dish names if the photo model is separate.
        401 without the CRON_SECRET. 502 if every hall's menu failed, so the run shows up as
        failed on Vercel instead of "Completed".

    Example:
        GET /cron/daily  # -> {"report": ["South Campus: 533 menu entries, ...", ...]}
    """
    remote = scorer if isinstance(scorer, RemotePlateScorer) else None
    report = run_daily_job(conn, fetcher, today, remote)
    # The first lines are the halls. One hall failing still leaves a useful menu, so only all of them counts.
    if all(line.startswith("ERROR") for line in report[:len(HALLS)]):
        raise HTTPException(status_code=502, detail=report)
    return {"report": report}


def round_macro(value: float) -> float:
    """Round a macro for display, only at the very end so errors don't add up.

    Example:
        round_macro(109.8 * 1.5)  # -> 164.7 instead of 164.70000000000002
    """
    return round(value, 1)


def to_meal_log_out(log: MealLog) -> MealLogOut:
    """Turn a stored MealLog (per-serving macros) into the API shape (macros x servings).

    Example:
        A log of 2 servings of a 109.8-calorie banana comes out with calories=219.6.
    """
    return MealLogOut(
        id=log.id, date=log.date, recipe_id=log.recipe_id, name=log.name,
        servings=log.servings, logged_at=log.logged_at, photo_id=log.photo_id,
        suggested_servings=log.suggested_servings,
        calories=round_macro(log.calories * log.servings),
        protein_g=round_macro(log.protein_g * log.servings),
        carbs_g=round_macro(log.carbs_g * log.servings),
        fat_g=round_macro(log.fat_g * log.servings),
    )


@app.post("/meals", status_code=201)
def create_meal_log(
    meal: MealLogIn,
    conn: Connection = Depends(get_db),
    today: date = Depends(get_today),
    device_id: str = Depends(get_device_id),
) -> MealLogOut:
    """Log that the student ate some servings of a dish.

    Body:
        {"recipe_id": "111*1", "servings": 1.5, "date": "2026-10-12", "photo_id": 7,
         "suggested_servings": 1.5}
        (date, photo_id and suggested_servings optional; the last two come from POST
        /recognize, and suggested_servings needs photo_id)

    Returns:
        201 with the new log. 404 if we have no nutrition for the dish, or this device
        has no such photo.
        422 (automatic) if servings isn't in (0, 5], or suggested_servings comes without photo_id.

    Example:
        POST /meals {"recipe_id": "111*1", "servings": 2}  # -> {"id": 1, "calories": 219.6, ...}
    """
    # Checked here so a typo'd photo_id fails loudly instead of saving a broken label.
    if meal.photo_id is not None and not photo_exists(conn, meal.photo_id, device_id=device_id):
        raise HTTPException(status_code=404, detail=f"No photo with id {meal.photo_id}.")
    log = log_meal(
        conn, meal.log_date or today, meal.recipe_id, meal.servings, meal.photo_id,
        device_id=device_id, suggested_servings=meal.suggested_servings,
    )
    if log is None:
        raise HTTPException(
            status_code=404, detail=f"Can't log '{meal.recipe_id}': no nutrition stored for it."
        )
    return to_meal_log_out(log)


@app.post("/meals/batch", status_code=201)
def create_meal_logs(
    batch: MealBatchIn,
    conn: Connection = Depends(get_db),
    today: date = Depends(get_today),
    device_id: str = Depends(get_device_id),
) -> list[MealLogOut]:
    """Log several dishes from one plate in one request. Either all are saved or none are.

    Body:
        {"photo_id": 7, "date": "2026-10-12",
         "dishes": [{"recipe_id": "111*1", "servings": 1, "suggested_servings": 1.5}, ...]}
        (date, photo_id and suggested_servings are optional, as in POST /meals)

    Returns:
        201 with the new logs, in the order sent. 404 if any dish has no nutrition, or this
        device has no such photo. 422 (automatic) for an empty list or bad servings.

    Example:
        POST /meals/batch {"dishes": [{"recipe_id": "111*1", "servings": 2}]}
        # -> [{"id": 1, "calories": 219.6, ...}]
    """
    if batch.photo_id is not None and not photo_exists(conn, batch.photo_id, device_id=device_id):
        raise HTTPException(status_code=404, detail=f"No photo with id {batch.photo_id}.")
    dishes = [DishToLog(dish.recipe_id, dish.servings, dish.suggested_servings) for dish in batch.dishes]
    try:
        logs = log_meals(conn, batch.log_date or today, dishes, batch.photo_id, device_id=device_id)
    except UnknownDishError as error:
        raise HTTPException(
            status_code=404,
            detail=f"Can't log '{error.recipe_id}': no nutrition stored for it. Nothing was logged.",
        ) from error
    return [to_meal_log_out(log) for log in logs]


@app.get("/meals")
def list_meal_logs(
    log_date: date | None = Query(None, alias="date"),
    conn: Connection = Depends(get_db),
    today: date = Depends(get_today),
    device_id: str = Depends(get_device_id),
) -> list[MealLogOut]:
    """List the dishes this device logged on a day (default today), oldest first.

    Example:
        GET /meals?date=2026-10-12  # -> [{"id": 1, "name": "Banana", ...}, ...]
    """
    return [to_meal_log_out(log) for log in get_meal_logs(conn, log_date or today, device_id=device_id)]


@app.delete("/meals/{log_id}", status_code=204)
def remove_meal_log(
    log_id: int,
    conn: Connection = Depends(get_db),
    device_id: str = Depends(get_device_id),
) -> None:
    """Delete one logged dish. 204 (empty response) on success, 404 if this device has
    no such log (another student's log counts as missing).

    Example:
        DELETE /meals/1
    """
    if not delete_meal_log(conn, log_id, device_id=device_id):
        raise HTTPException(status_code=404, detail=f"No meal log with id {log_id}.")


@app.get("/summary")
def read_daily_summary(
    log_date: date | None = Query(None, alias="date"),
    conn: Connection = Depends(get_db),
    today: date = Depends(get_today),
    device_id: str = Depends(get_device_id),
) -> DailySummaryOut:
    """Get this device's macro totals for a day (default today). A day with nothing logged is all zeros.

    Example:
        GET /summary  # -> {"date": "2026-10-12", "calories": 460.4, ..., "meal_count": 2}
    """
    day = log_date or today
    return to_summary_out(day, get_daily_totals(conn, day, device_id=device_id))


# The app shows a week at a time; a month leaves room for a calendar view later. The cap
# stops one request from asking for thousands of days.
MAX_SUMMARY_DAYS = 31


@app.get("/summary/range")
def read_summary_range(
    start: date,
    end: date,
    conn: Connection = Depends(get_db),
    device_id: str = Depends(get_device_id),
) -> list[DailySummaryOut]:
    """Get this device's totals for every day from `start` to `end`, for the week strip.

    Returns:
        One summary per day, oldest first. Days with nothing logged are all zeros, so the
        app doesn't have to fill gaps. 400 if the range is backwards or over MAX_SUMMARY_DAYS.

    Example:
        GET /summary/range?start=2026-10-11&end=2026-10-17  # -> 7 summaries
    """
    day_count = (end - start).days + 1
    if not 1 <= day_count <= MAX_SUMMARY_DAYS:
        raise HTTPException(
            status_code=400, detail=f"Pick a range of 1 to {MAX_SUMMARY_DAYS} days, with start before end."
        )
    totals_by_day = get_totals_by_day(conn, start, end, device_id=device_id)
    empty_day = DailyTotals(calories=0, protein_g=0, carbs_g=0, fat_g=0, meal_count=0)
    days = [start + timedelta(days=offset) for offset in range(day_count)]
    return [to_summary_out(day, totals_by_day.get(day, empty_day)) for day in days]


@app.get("/streak")
def read_streak(
    conn: Connection = Depends(get_db),
    today: date = Depends(get_today),
    device_id: str = Depends(get_device_id),
) -> StreakOut:
    """Get how many days in a row this device has logged something.

    Example:
        GET /streak  # -> {"days": 4}
    """
    return StreakOut(days=count_streak(get_logged_days(conn, device_id=device_id), today))


def count_streak(logged_days: set[date], today: date) -> int:
    """Count the days in a row with a log, ending today (or yesterday).

    Example:
        count_streak({date(2026, 10, 11), date(2026, 10, 12)}, date(2026, 10, 12))  # -> 2
    """
    # Nothing logged yet today doesn't break the streak: the day isn't over.
    day = today if today in logged_days else today - timedelta(days=1)
    streak = 0
    while day in logged_days:
        streak += 1
        day -= timedelta(days=1)
    return streak


def to_summary_out(day: date, totals: DailyTotals) -> DailySummaryOut:
    """Turn a day's totals into the API shape, rounded for display.

    Example:
        to_summary_out(date(2026, 10, 12), totals)  # -> DailySummaryOut(calories=460.4, ...)
    """
    return DailySummaryOut(
        date=day,
        calories=round_macro(totals.calories),
        protein_g=round_macro(totals.protein_g),
        carbs_g=round_macro(totals.carbs_g),
        fat_g=round_macro(totals.fat_g),
        meal_count=totals.meal_count,
    )
