# Tests for the morning job (api/daily_job.py) and the address Vercel calls to start it.

import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pytest

import api.deps
from api.daily_job import run_daily_job
from api.remote_scorer import PhotoModelError
from db.database import get_menu, save_nutrition
from scraper.daily_scrape import HALLS
from scraper.fetcher import FetchError
from scraper.label_parser import parse_label_page
from test_daily_scrape import read_fixture

ROOT = Path(__file__).parent.parent
DAY = date(2026, 10, 12)
MENU = read_fixture("menu_south_campus_2026-10-12.html")
LABEL = read_fixture("label_banana.html")


class FixtureFetcher:
    """Serves one saved menu for every hall and one saved label for every dish."""

    def __init__(self, broken_hall: int | None = None) -> None:
        self.broken_hall = broken_hall
        self.labels_fetched = 0

    def fetch_menu_html(self, location_num, day):
        if location_num == self.broken_hall:
            raise FetchError("site down")
        return MENU

    def fetch_label_html(self, recipe_id):
        self.labels_fetched += 1
        return LABEL


class FakeRemoteScorer:
    """Records the prompts it was asked to prepare."""

    def __init__(self, error: Exception | None = None) -> None:
        self.prompts: list[str] = []
        self.error = error

    def read_texts(self, texts):
        if self.error:
            raise self.error
        self.prompts += texts
        return np.zeros((len(texts), 2))


class SlowClock:
    """A clock that jumps ahead by `step` seconds every time someone looks at it."""

    def __init__(self, step: float) -> None:
        self.now, self.step = 0.0, step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


@pytest.fixture(scope="module")
def label():
    return parse_label_page(LABEL)


def test_scrapes_every_hall_and_prepares_dish_names(conn):
    scorer = FakeRemoteScorer()
    report = run_daily_job(conn, FixtureFetcher(), DAY, scorer, clock=lambda: 0.0)

    assert all(get_menu(conn, DAY, hall) for hall in HALLS)
    assert len(report) == len(HALLS) + 1 and report[-1] == "Dish names: all ready"
    assert any(prompt.startswith("a photo of") for prompt in scorer.prompts)
    assert any(prompt.startswith("a small portion of") for prompt in scorer.prompts)


def test_one_hall_failing_does_not_stop_the_other(conn):
    halls = list(HALLS)
    report = run_daily_job(conn, FixtureFetcher(broken_hall=HALLS[halls[0]]), DAY, None, clock=lambda: 0.0)
    assert report[0].startswith("ERROR") and get_menu(conn, DAY, halls[1])


def test_running_out_of_time_still_saves_every_menu(conn):
    # 10 s pass per label, so only 17 or so fit in the 180 s for scraping.
    fetcher = FixtureFetcher()
    report = run_daily_job(conn, fetcher, DAY, None, clock=SlowClock(10))
    assert fetcher.labels_fetched < 20
    assert "left for the next run" in report[0]
    assert all(get_menu(conn, DAY, hall) for hall in HALLS)


def test_photo_model_being_down_is_only_reported(conn):
    report = run_daily_job(conn, FixtureFetcher(), DAY, FakeRemoteScorer(PhotoModelError("down")), clock=lambda: 0.0)
    assert report[-1] == "ERROR down"


@pytest.mark.parametrize("server_secret, header", [
    ("right-secret", None), ("right-secret", "Bearer wrong"), (None, "Bearer None"), (None, None),
])
def test_strangers_cannot_start_the_job(client, monkeypatch, server_secret, header):
    monkeypatch.setattr(api.deps, "CRON_SECRET", server_secret)
    assert client.get("/cron/daily", headers={"Authorization": header} if header else {}).status_code == 401


def test_the_scheduler_can_start_the_job(client, monkeypatch):
    monkeypatch.setattr(api.deps, "CRON_SECRET", "right-secret")
    monkeypatch.setattr(api.deps, "PHOTO_MODEL_URL", "http://model")  # so no model is loaded here
    response = client.get("/cron/daily", headers={"Authorization": "Bearer right-secret"})
    # conftest's downloader is always offline, so every hall reports an error instead of crashing.
    # If UMD blocks us, that has to show as a failed run on Vercel, not a completed one.
    assert response.status_code == 502
    assert all(line.startswith("ERROR") for line in response.json()["detail"][:len(HALLS)])


def test_a_closed_hall_is_reported_as_no_menu(conn):
    """Winter break: UMD answers, but has no menu. That isn't an error."""
    class ClosedFetcher(FixtureFetcher):
        def fetch_menu_html(self, location_num, day):
            return "<html><body>NO DATA AVAILABLE</body></html>"

    report = run_daily_job(conn, ClosedFetcher(), DAY, None, clock=lambda: 0.0)
    assert report == [f"{hall}: no menu posted (the hall may be closed)" for hall in HALLS]


def test_the_report_reaches_the_hosted_logs():
    """Python drops info lines by default, which hid the whole report on Vercel."""
    code = "import api.hosted, api.daily_job; api.daily_job.logger.info('Daily job: 533 menu entries')"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT)
    assert "INFO Daily job: 533 menu entries" in result.stderr
