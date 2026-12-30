# Shared pytest fixtures for the API tests (pytest loads this file automatically).
# `client` is a TestClient whose requests use a temporary database file, a temporary
# photo folder, a fixed "today", a downloader that always fails (so no test reaches UMD's site)
# and one device's X-Device-Id header, swapped in through FastAPI's dependency_overrides,
# so API tests never touch the real database, real training photos, the real clock or the network.
# Tests that use `db_path` or `conn` run twice, on SQLite and on Postgres (the two databases the
# app supports). The Postgres half is skipped unless you point TEST_DATABASE_URL at a Postgres you
# don't mind testing on, e.g. TEST_DATABASE_URL=postgresql://postgres@localhost/macros_test

import os
import uuid
from datetime import date

import psycopg
import pytest
from fastapi.testclient import TestClient

from api.deps import get_db, get_fetcher, get_photo_dir, get_today
from api.main import app
from db.database import connect
from scraper.fetcher import FetchError

TODAY = date(2026, 10, 12)
# The device every `client` request comes from (sent as the X-Device-Id header).
DEVICE = "11111111-1111-4111-8111-111111111111"


class OfflineFetcher:
    """A downloader that always fails like a site that's down, and records what it was asked for."""

    def __init__(self) -> None:
        self.menu_requests: list[tuple[int, date]] = []

    def fetch_menu_html(self, location_num: int, day: date) -> str:
        self.menu_requests.append((location_num, day))
        raise FetchError("offline in tests")

    def fetch_label_html(self, recipe_id: str) -> str:
        raise FetchError("offline in tests")


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")


@pytest.fixture(params=["sqlite", "postgres"])
def db_path(request, tmp_path):
    """Where a fresh, empty database for this test is: a temp file, then a Postgres address."""
    if request.param == "sqlite":
        path = str(tmp_path / "test.db")
        connect(path).close()  # creates the tables
        yield path
        return

    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL isn't set")
    # A Postgres "schema" is like a folder of tables. Each test gets its own and deletes it after,
    # so tests can't see each other's rows or touch anything else in that database.
    schema = f"test_{uuid.uuid4().hex}"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {schema}")
        separator = "&" if "?" in TEST_DATABASE_URL else "?"
        url = f"{TEST_DATABASE_URL}{separator}options=-csearch_path%3D{schema}"
        try:
            connect(url).close()
            yield url
        finally:
            admin.execute(f"DROP SCHEMA {schema} CASCADE")


@pytest.fixture
def conn(db_path):
    """An open connection to this test's empty database."""
    connection = connect(db_path)
    yield connection
    connection.close()


@pytest.fixture
def photo_dir(tmp_path):
    """A temp folder for saved plate photos (doesn't exist until a photo is saved)."""
    return tmp_path / "photos"


@pytest.fixture
def client(db_path, photo_dir):
    """A TestClient using the test database, the temp photo folder, and a date of TODAY."""

    def get_test_db():
        # db_path is a file, not ":memory:": each in-memory connection is its own separate,
        # empty database, so data seeded by the test wouldn't be visible here.
        conn = connect(db_path, check_same_thread=False)
        try:
            yield conn
        finally:
            conn.close()

    app.dependency_overrides[get_db] = get_test_db
    app.dependency_overrides[get_today] = lambda: TODAY
    app.dependency_overrides[get_photo_dir] = lambda: photo_dir
    app.dependency_overrides[get_fetcher] = lambda: OfflineFetcher()
    # headers= is sent with every request, like the real frontend does.
    yield TestClient(app, headers={"X-Device-Id": DEVICE})
    app.dependency_overrides.clear()  # don't leak fakes into other test files
