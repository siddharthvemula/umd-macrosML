# Tests for db/connection.py: the layer that lets the same queries run on SQLite and Postgres.

import re
from datetime import date

import pytest

import api.deps
from api.main import app
from api.deps import get_db
from conftest import DEVICE
from db.connection import DatabaseUnavailableError, is_postgres_url, open_connection, to_postgres_placeholders
from db.database import connect, log_meal, save_nutrition
from scraper.daily_scrape import main as scrape_main
from scraper.label_parser import NutritionLabel

# Port 1 has nothing listening, so connecting fails right away.
UNREACHABLE = "postgresql://sid:secret-password@127.0.0.1:1/macros"

LABEL = NutritionLabel(
    name="Banana", serving_size="1 each", calories=109.8, protein_g=1.3, carbs_g=28.2, fat_g=0.4,
    sat_fat_g=None, sugar_g=None, fiber_g=None, sodium_mg=None, ingredients="", allergens=[],
)


def test_placeholders_become_postgres_style():
    assert to_postgres_placeholders("a = ? AND b LIKE ? || '%'") == "a = %s AND b LIKE %s || '%%'"


@pytest.mark.parametrize("database, expected", [
    ("postgresql://host/macros", True), ("postgres://host/macros", True),
    ("data/macros.db", False), (":memory:", False),
])
def test_postgres_addresses_are_told_apart_from_files(database, expected):
    assert is_postgres_url(database) is expected


def test_saves_survive_reconnecting_even_after_a_read(db_path):
    first = connect(db_path)
    first.execute("SELECT 1 FROM items").fetchall()
    save_nutrition(first, "111*1", LABEL)
    first.close()

    second = connect(db_path)
    assert second.execute("SELECT calories FROM items").fetchone()["calories"] == 109.8
    second.close()


def test_an_error_inside_with_undoes_everything(conn):
    with pytest.raises(RuntimeError):
        with conn:
            conn.execute("INSERT INTO photos (date, hall, filename) VALUES ('2026-10-12', 'X', 'a.jpg')")
            raise RuntimeError("stop halfway")
    assert conn.execute("SELECT id FROM photos").fetchall() == []


def test_time_logged_looks_the_same_on_both_databases(conn):
    save_nutrition(conn, "111*1", LABEL)
    log = log_meal(conn, date(2026, 10, 12), "111*1", 1, device_id=DEVICE)
    assert re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", log.logged_at)


def test_unreachable_database_error_never_shows_the_password():
    with pytest.raises(DatabaseUnavailableError) as caught:
        open_connection(UNREACHABLE)
    assert "secret-password" not in str(caught.value) and "127.0.0.1" not in str(caught.value)


def test_api_answers_503_when_the_database_is_down(client, monkeypatch):
    del app.dependency_overrides[get_db]  # use the real one, pointed at the dead address
    monkeypatch.setattr(api.deps, "DEFAULT_DATABASE", UNREACHABLE)
    response = client.get("/health")
    assert response.status_code == 503
    assert "Try again" in response.json()["detail"]


def test_scraper_stops_with_a_message_when_the_database_is_down(capsys):
    assert scrape_main(["--db", UNREACHABLE]) == 1
    assert "Can't reach the database" in capsys.readouterr().err
