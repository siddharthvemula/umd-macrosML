# Shared "dependencies" that FastAPI hands to endpoints: a database connection,
# today's date, the photo model, the menu downloader, the folder for saved plate photos, and which
# device (phone/browser) is asking, so each student only sees their own meals. Endpoints
# ask for them as parameters instead of creating them, so tests can swap in a test
# database, a fixed date, a fake scorer, a fake downloader, or a temp folder (app.dependency_overrides).

import logging
import secrets
import uuid
from datetime import date, datetime
from functools import lru_cache, partial
from pathlib import Path
from threading import Lock, Thread
from typing import Callable, Iterator
from zoneinfo import ZoneInfo

from fastapi import Depends, Header, HTTPException

from api.remote_scorer import RemotePlateScorer
from config import CRON_SECRET, PHOTO_MODEL_URL, USE_BLOB_STORAGE
from db.connection import Connection, DatabaseUnavailableError
from db.database import DEFAULT_DATABASE, connect, get_menu
from ml.candidates import is_candidate
from ml.photo_store import DEFAULT_PHOTO_DIR, save_photo_file, save_photo_to_blob
from ml.recognizer import ImageTextScorer, build_prompts
from scraper.fetcher import Fetcher

logger = logging.getLogger(__name__)

# UMD's dining halls run on Eastern time. A server hosted elsewhere (often UTC) would
# otherwise flip to "tomorrow's" menu at 8pm here.
CAMPUS_TIMEZONE = ZoneInfo("America/New_York")


def get_db() -> Iterator[Connection]:
    """Open a database connection for one request and close it when the request ends.

    Yields:
        An open connection (FastAPI runs the code after `yield` once the response is sent).

    Example:
        def read_menu(conn: Connection = Depends(get_db)): ...
    """
    # FastAPI may run this dependency and the endpoint on different worker threads, so
    # sqlite3's same-thread check would wrongly fail. It's safe to turn off because
    # each request gets its own connection that no other request ever touches.
    try:
        conn = connect(DEFAULT_DATABASE, check_same_thread=False)
    except DatabaseUnavailableError as error:
        logger.error("%s", error)
        raise HTTPException(status_code=503, detail="The database isn't answering. Try again in a minute.") from error
    try:
        yield conn
    finally:
        conn.close()


def get_today() -> date:
    """Return today's date on campus (Eastern time), not the server's local date.

    Example:
        get_today()  # -> date(2026, 10, 12) at 11pm Eastern, even if UTC is already the 13th
    """
    return datetime.now(CAMPUS_TIMEZONE).date()


# Photos the whole site may send to the model per day on Vercel. Its free plan has 4 hours of
# computing a month and pauses the site past that. Measured on the laptop: 3.7 s a photo, plus 3 s
# if the model has to load first. If Vercel is half as fast, 20 a day is at most 2.3 hours a month,
# which leaves room for new dish names and ordinary page visits.
SITE_PHOTOS_PER_DAY = 20


@lru_cache(maxsize=1)
def _load_app_scorer_once() -> ImageTextScorer:
    """Load the photo model inside this program. Only on a laptop or in Docker, never on Vercel."""
    # Imported here because it brings in torch, which the API on Vercel doesn't have.
    from ml.plate_scorer import load_app_scorer

    return load_app_scorer()


_scorer_lock = Lock()


def get_scorer(conn: Connection = Depends(get_db)) -> ImageTextScorer:
    """Return what scores photos: the photo service on Vercel, else a model in this program.

    Example:
        def recognize_photo(scorer: ImageTextScorer = Depends(get_scorer)): ...
    """
    if PHOTO_MODEL_URL:
        return RemotePlateScorer(PHOTO_MODEL_URL, conn)
    return get_local_scorer()


def get_site_photo_limit() -> int | None:
    """Return how many photos everyone together may upload per day, or None for no limit.

    Example:
        get_site_photo_limit()  # -> None on a laptop, 20 on Vercel
    """
    return SITE_PHOTOS_PER_DAY if PHOTO_MODEL_URL else None


def get_local_scorer() -> ImageTextScorer:
    """Return the photo model, loading it if nothing has yet (see start_warm_up).

    Loading takes a few seconds and up to ~2 GB of memory, so it happens once and is reused.

    Example:
        get_local_scorer().score(image, ["a photo of Rice"])
    """
    # lru_cache alone would let a photo that arrives during the warm-up load a second copy.
    with _scorer_lock:
        return _load_app_scorer_once()


def warm_up_scorer() -> None:
    """Load the photo model and encode the dish names of every stored menu.

    The first run encodes ~1,000 names; later runs find them in the embeddings file and only
    encode new dishes. A failure is only logged: the first photo will then do the work.
    """
    try:
        scorer = get_local_scorer()
        conn = connect(DEFAULT_DATABASE)
        try:
            # Newest menus first: those are the ones students are about to photograph.
            menus = conn.execute("SELECT DISTINCT date, hall FROM menu_entries ORDER BY date DESC").fetchall()
            rows = [row for menu in menus for row in get_menu(conn, date.fromisoformat(menu["date"]), menu["hall"])]
        finally:
            conn.close()
        names = dict.fromkeys(row.name for row in rows if is_candidate(row))
        scorer.warm_up(build_prompts(list(names)))
        logger.info("Photo model ready (%d dishes)", len(names))
    except Exception:  # a background thread has nobody to raise to
        logger.exception("Photo model warm-up failed")


def start_warm_up() -> None:
    """Run warm_up_scorer in the background, so the server answers menu requests right away.

    Example:
        start_warm_up()  # returns immediately
    """
    if PHOTO_MODEL_URL:
        return  # the model is in another program, which loads it by itself
    # daemon: stopping the server doesn't wait for the warm-up to finish.
    Thread(target=warm_up_scorer, name="warm-up", daemon=True).start()


def get_fetcher() -> Fetcher:
    """Return a polite UMD page downloader, used to scrape a day's menu that is missing.

    A new one per request is fine: it only remembers the time of its own last request,
    and a request scrapes one hall's day.

    Example:
        def recognize_photo(fetcher: Fetcher = Depends(get_fetcher)): ...
    """
    return Fetcher()


def get_photo_dir() -> Path:
    """Return the folder where plate photos are saved as training data.

    Example:
        get_photo_dir()  # -> Path(".../ml/training_photos")
    """
    return DEFAULT_PHOTO_DIR


def get_photo_saver(photo_dir: Path = Depends(get_photo_dir)) -> Callable[[bytes], str]:
    """Return the function that stores an uploaded photo and gives back its file name.

    Vercel keeps no files between visits, so there it's an upload to Vercel's private storage.
    Everywhere else it writes to the photo folder.

    Example:
        save = get_photo_saver(Path("ml/training_photos"))
        save(jpeg_bytes)  # -> "3f2a9c...e1.jpg"
    """
    if USE_BLOB_STORAGE:
        return save_photo_to_blob
    return partial(save_photo_file, photo_dir)


def require_cron_secret(authorization: str | None = Header(None)) -> None:
    """Let a request through only if it carries the CRON_SECRET, as Vercel's scheduler does.

    Without this, anyone could make our server scrape UMD's site over and over.

    Raises:
        HTTPException 401: if the secret is missing, wrong, or not set up on this server.

    Example:
        require_cron_secret("Bearer the-secret")  # -> None (allowed)
    """
    # compare_digest takes the same time however wrong the guess is, so timing gives nothing away.
    # Compared as bytes, because it refuses text with non-English letters.
    expected = f"Bearer {CRON_SECRET}".encode()
    if not CRON_SECRET or not secrets.compare_digest((authorization or "").encode(), expected):
        raise HTTPException(status_code=401, detail="Only the scheduler can start this.")


def get_device_id(x_device_id: str | None = Header(None)) -> str:
    """Read which device is making the request from its X-Device-Id header.

    The browser makes a random ID (a UUID) the first time the app opens, keeps it, and
    sends it with every request (frontend/src/device.js). There are no passwords: the ID
    only keeps one student's meals apart from another's.

    Args:
        x_device_id: FastAPI fills this from the "X-Device-Id" header (it turns the
            underscores into dashes for us).

    Returns:
        The ID in standard lowercase UUID form.

    Raises:
        HTTPException 400: if the header is missing or isn't a UUID.

    Example:
        get_device_id("3F2A9C1E-...")  # -> "3f2a9c1e-..."
    """
    try:
        # Parsing rejects junk (and very long strings) before it reaches the database,
        # and str() gives one spelling, so "ABC..." and "abc..." are the same device.
        return str(uuid.UUID(x_device_id or ""))
    except ValueError as error:
        raise HTTPException(
            status_code=400, detail="Missing or invalid X-Device-Id header. Try reloading the app."
        ) from error
