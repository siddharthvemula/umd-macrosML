# The work Vercel's scheduler starts every morning: scrape today's menus, then have the photo
# model read any dish names it hasn't seen, so the day's first photo doesn't wait for that.
# On a laptop you run `python -m scraper.daily_scrape` instead.

import logging
import time
from collections.abc import Callable
from datetime import date

from api.remote_scorer import TEXTS_PER_REQUEST, PhotoModelError, RemotePlateScorer
from db.connection import Connection
from db.database import get_menu
from ml.candidates import is_candidate
from ml.recognizer import build_prompts, portion_prompts
from scraper.daily_scrape import HALLS, ScrapeError, format_result, scrape_hall
from scraper.fetcher import Fetcher

logger = logging.getLogger(__name__)

# Vercel stops any request after 300 seconds. Scraping gets the first 180, and no new batch of
# dish names starts after 240, so whatever is running then still has time to finish.
SCRAPE_SECONDS = 180
NAMES_SECONDS = 240


def run_daily_job(
    conn: Connection, fetcher: Fetcher, day: date, scorer: RemotePlateScorer | None,
    clock: Callable[[], float] = time.monotonic,
) -> list[str]:
    """Scrape every hall's menu for `day`, then prepare the new dish names for the photo model.

    Safe to run twice: menus are replaced, and stored labels and names are skipped. Whatever
    doesn't fit in the time limit is picked up by the next run.

    Args:
        conn: Open database connection.
        fetcher: Polite page downloader.
        day: Which day's menus to get.
        scorer: The photo service's client, or None if the model isn't a separate program.
        clock: How to read the time; tests pass a fake.

    Returns:
        One line of text per hall, plus one about the dish names.

    Example:
        run_daily_job(conn, Fetcher(), date(2026, 12, 30), scorer)
        # -> ["South Campus: 533 menu entries, ...", "Yahentamitsi: ...", "Dish names: all ready"]
    """
    started = clock()
    report = []
    for hall, location_num in HALLS.items():
        try:
            result = scrape_hall(conn, fetcher, hall, location_num, day, lambda: clock() - started > SCRAPE_SECONDS)
            report.append(format_result(result))
        except ScrapeError as error:
            # Keep going, so one hall's outage doesn't block the other.
            logger.error("%s", error)
            report.append(f"ERROR {error}")

    if scorer is not None:
        report.append(_prepare_dish_names(conn, day, scorer, lambda: clock() - started > NAMES_SECONDS))
    logger.info("Daily job: %s", " / ".join(report))
    return report


def _prepare_dish_names(
    conn: Connection, day: date, scorer: RemotePlateScorer, out_of_time: Callable[[], bool]
) -> str:
    """Have the photo model read every prompt the day's menus may need. Returns a one-line report."""
    names = list(dict.fromkeys(row.name for hall in HALLS for row in get_menu(conn, day, hall) if is_candidate(row)))
    # Names first: every photo needs all of them. Portion sizes are only needed for the 5 guesses.
    prompts = build_prompts(names) + portion_prompts(names)
    try:
        for start in range(0, len(prompts), TEXTS_PER_REQUEST):
            if out_of_time():
                return f"Dish names: {start} of {len(prompts)} prompts ready, the rest next time"
            scorer.read_texts(prompts[start:start + TEXTS_PER_REQUEST])
    except PhotoModelError as error:
        # Not a disaster: the first photo that needs them will do this work instead.
        logger.error("%s", error)
        return f"ERROR {error}"
    return "Dish names: all ready"
