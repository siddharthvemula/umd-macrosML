# Tests for browsing previous days: GET /summary/range (the week strip) and GET /streak.
# The `client` and `db_path` fixtures come from conftest.py (a temp database per test and a
# fixed "today" of 2026-10-12).

from datetime import date, timedelta

import pytest

from api.main import count_streak
from conftest import TODAY
from test_api_meals import BANANA_ID, seed_banana

OTHER = {"X-Device-Id": "22222222-2222-4222-8222-222222222222"}
WEEK = {"start": "2026-10-11", "end": "2026-10-17"}


def log_banana(client, day: str, servings: float = 1) -> None:
    """Log bananas on `day`, e.g. log_banana(client, "2026-10-11", 2)."""
    assert client.post("/meals", json={"recipe_id": BANANA_ID, "servings": servings, "date": day}).status_code == 201


def test_range_returns_every_day_with_zeros_for_empty_ones(client, db_path):
    seed_banana(db_path)
    log_banana(client, "2026-10-10")  # the day before the range: must not be counted
    log_banana(client, "2026-10-11", 2)
    log_banana(client, "2026-10-12")
    log_banana(client, "2026-10-12")

    days = client.get("/summary/range", params=WEEK).json()

    assert [day["date"] for day in days] == [f"2026-10-{n}" for n in range(11, 18)]
    assert [day["calories"] for day in days] == [219.6, 219.6, 0, 0, 0, 0, 0]
    assert [day["meal_count"] for day in days] == [1, 2, 0, 0, 0, 0, 0]


def test_range_matches_the_single_day_summary(client, db_path):
    seed_banana(db_path)
    log_banana(client, "2026-10-12", 1.25)
    days = client.get("/summary/range", params=WEEK).json()
    assert days[1] == client.get("/summary").json()


@pytest.mark.parametrize("start, end", [("2026-10-12", "2026-10-11"), ("2026-01-01", "2026-10-11")])
def test_backwards_or_huge_range_is_400(client, start, end):
    response = client.get("/summary/range", params={"start": start, "end": end})
    assert response.status_code == 400
    assert "1 to 31 days" in response.json()["detail"]


def test_range_and_streak_only_count_my_device(client, db_path):
    seed_banana(db_path)
    log_banana(client, "2026-10-12")
    others = client.get("/summary/range", params=WEEK, headers=OTHER).json()
    assert sum(day["meal_count"] for day in others) == 0
    assert client.get("/streak", headers=OTHER).json() == {"days": 0}


def test_streak_counts_days_in_a_row_ending_today(client, db_path):
    seed_banana(db_path)
    for day in ("2026-10-08", "2026-10-10", "2026-10-11", "2026-10-12"):  # the 9th is a gap
        log_banana(client, day)
    assert client.get("/streak").json() == {"days": 3}


def days_ago(*offsets: int) -> set[date]:
    """Days before TODAY, e.g. days_ago(0, 1) -> {today, yesterday}."""
    return {TODAY - timedelta(days=offset) for offset in offsets}


def test_streak_survives_until_the_day_is_over():
    # Nothing logged yet today: yesterday's streak still stands.
    assert count_streak(days_ago(1, 2), TODAY) == 2


def test_streak_is_zero_after_a_missed_day_or_with_no_logs():
    assert count_streak(days_ago(2, 3), TODAY) == 0
    assert count_streak(set(), TODAY) == 0
