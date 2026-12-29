# Tests for the meal logging endpoints in api/main.py: POST/GET/DELETE /meals,
# POST /meals/batch and GET /summary. The `client` and `db_path` fixtures come from conftest.py
# (a temp database per test and a fixed "today" of 2026-10-12).

from conftest import DEVICE, TODAY
from db.database import connect, save_nutrition, save_photo
from scraper.label_parser import NutritionLabel

BANANA_ID = "111*1"
BANANA_LABEL = NutritionLabel(
    name="Banana", serving_size="1 each", calories=109.8, protein_g=1.3, carbs_g=28.2,
    fat_g=0.4, sat_fat_g=None, sugar_g=15.1, fiber_g=3.2, sodium_mg=1.2,
    ingredients="Banana (Banana)", allergens=[],
)

RICE_ID = "222*1"
RICE_LABEL = NutritionLabel(
    name="Spanish Rice", serving_size="4 oz", calories=150, protein_g=3, carbs_g=30,
    fat_g=2, sat_fat_g=None, sugar_g=None, fiber_g=None, sodium_mg=None,
    ingredients="Rice", allergens=[],
)


def seed_banana(db_path: str) -> None:
    """Save the banana's nutrition so it can be logged."""
    conn = connect(db_path)
    save_nutrition(conn, BANANA_ID, BANANA_LABEL)
    conn.close()


def test_log_meal_returns_201_with_totals(client, db_path):
    seed_banana(db_path)
    response = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1.5})

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Banana"
    assert body["date"] == "2026-10-12"  # defaulted to "today"
    assert body["calories"] == 164.7  # 109.8 x 1.5, rounded (not 164.70000000000002)


def test_log_meal_for_another_date(client, db_path):
    seed_banana(db_path)
    client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1, "date": "2026-10-11"})

    assert len(client.get("/meals", params={"date": "2026-10-11"}).json()) == 1
    assert client.get("/meals").json() == []  # today has nothing


def test_log_dish_without_nutrition_is_404(client):
    response = client.post("/meals", json={"recipe_id": "nope*1", "servings": 1})
    assert response.status_code == 404
    assert "nope*1" in response.json()["detail"]


def test_bad_servings_are_422(client, db_path):
    seed_banana(db_path)
    for servings in [0, -1, 5.5]:
        response = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": servings})
        assert response.status_code == 422, servings


def test_list_meals_in_logged_order(client, db_path):
    seed_banana(db_path)
    client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1})
    client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 2})

    assert [log["servings"] for log in client.get("/meals").json()] == [1, 2]


def test_delete_meal_is_204_then_404(client, db_path):
    seed_banana(db_path)
    log_id = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1}).json()["id"]

    assert client.delete(f"/meals/{log_id}").status_code == 204
    assert client.get("/meals").json() == []
    assert client.delete(f"/meals/{log_id}").status_code == 404


def test_summary_totals_and_updates_after_delete(client, db_path):
    seed_banana(db_path)
    client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 2})
    log_id = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1}).json()["id"]

    summary = client.get("/summary").json()
    assert summary["calories"] == 329.4  # 109.8 x 3
    assert summary["meal_count"] == 2

    client.delete(f"/meals/{log_id}")
    assert client.get("/summary").json()["calories"] == 219.6


def test_summary_for_empty_day_is_zeros(client):
    summary = client.get("/summary", params={"date": "2026-10-13"}).json()
    assert summary == {
        "date": "2026-10-13", "calories": 0, "protein_g": 0, "carbs_g": 0, "fat_g": 0, "meal_count": 0,
    }


def test_log_from_a_photo_keeps_photo_id(client, db_path):
    seed_banana(db_path)
    conn = connect(db_path)
    photo_id = save_photo(conn, TODAY, "Yahentamitsi", "Lunch", "abc.jpg", device_id=DEVICE)
    conn.close()

    response = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1, "photo_id": photo_id})

    assert response.status_code == 201
    assert response.json()["photo_id"] == photo_id
    assert client.get("/meals").json()[0]["photo_id"] == photo_id


def test_log_without_photo_has_null_photo_id(client, db_path):
    seed_banana(db_path)
    response = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1})
    assert response.json()["photo_id"] is None


def test_log_with_unknown_photo_is_404_and_saves_nothing(client, db_path):
    seed_banana(db_path)
    response = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1, "photo_id": 99})

    assert response.status_code == 404
    assert client.get("/meals").json() == []


def test_log_from_a_photo_saves_suggested_and_chosen_servings(client, db_path):
    seed_banana(db_path)
    conn = connect(db_path)
    photo_id = save_photo(conn, TODAY, "Yahentamitsi", "Lunch", "abc.jpg", device_id=DEVICE)
    conn.close()

    response = client.post(
        "/meals",
        json={"recipe_id": BANANA_ID, "servings": 1.25, "photo_id": photo_id, "suggested_servings": 1.5},
    )

    assert response.status_code == 201
    assert (response.json()["suggested_servings"], response.json()["servings"]) == (1.5, 1.25)
    assert client.get("/meals").json()[0]["suggested_servings"] == 1.5


def test_menu_log_has_null_suggested_servings(client, db_path):
    seed_banana(db_path)
    response = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1})
    assert response.json()["suggested_servings"] is None


def test_suggested_servings_without_photo_is_422(client, db_path):
    # Only photo guesses have a suggestion, so one without a photo is junk.
    seed_banana(db_path)
    response = client.post("/meals", json={"recipe_id": BANANA_ID, "servings": 1, "suggested_servings": 1.5})
    assert response.status_code == 422


def seed_plate(db_path: str) -> int:
    """Save banana and rice nutrition plus one plate photo; returns the photo's id."""
    conn = connect(db_path)
    save_nutrition(conn, BANANA_ID, BANANA_LABEL)
    save_nutrition(conn, RICE_ID, RICE_LABEL)
    photo_id = save_photo(conn, TODAY, "Yahentamitsi", "Lunch", "abc.jpg", device_id=DEVICE)
    conn.close()
    return photo_id


def test_batch_logs_every_dish_with_its_photo_and_portion(client, db_path):
    photo_id = seed_plate(db_path)
    response = client.post("/meals/batch", json={
        "photo_id": photo_id,
        "dishes": [
            {"recipe_id": BANANA_ID, "servings": 1.25, "suggested_servings": 1.5},
            {"recipe_id": RICE_ID, "servings": 2},  # found through search, so no suggestion
        ],
    })

    assert response.status_code == 201
    logs = response.json()
    assert [(log["name"], log["servings"], log["suggested_servings"]) for log in logs] == [
        ("Banana", 1.25, 1.5), ("Spanish Rice", 2, None),
    ]
    assert all(log["photo_id"] == photo_id for log in logs)
    assert client.get("/meals").json() == logs
    assert client.get("/summary").json()["calories"] == 437.2  # 109.8 x 1.25 + 150 x 2, rounded


def test_batch_saves_nothing_if_one_dish_fails(client, db_path):
    # The bad dish is last, so the banana was already inserted and must be undone.
    seed_plate(db_path)
    response = client.post("/meals/batch", json={
        "dishes": [{"recipe_id": BANANA_ID, "servings": 1}, {"recipe_id": "nope*1", "servings": 1}],
    })

    assert response.status_code == 404
    assert "nope*1" in response.json()["detail"]
    assert client.get("/meals").json() == []


def test_batch_for_a_past_day(client, db_path):
    seed_plate(db_path)
    client.post("/meals/batch", json={
        "date": "2026-10-11", "dishes": [{"recipe_id": BANANA_ID, "servings": 1}],
    })

    assert len(client.get("/meals", params={"date": "2026-10-11"}).json()) == 1
    assert client.get("/meals").json() == []


def test_batch_with_another_devices_photo_is_404_and_saves_nothing(client, db_path):
    seed_plate(db_path)
    conn = connect(db_path)
    other_device = "22222222-2222-4222-8222-222222222222"
    photo_id = save_photo(conn, TODAY, "Yahentamitsi", "Lunch", "other.jpg", device_id=other_device)
    conn.close()
    response = client.post("/meals/batch", json={
        "photo_id": photo_id, "dishes": [{"recipe_id": BANANA_ID, "servings": 1}],
    })

    assert response.status_code == 404
    assert client.get("/meals").json() == []


def test_batch_rejects_bad_input(client, db_path):
    seed_plate(db_path)
    dish = {"recipe_id": BANANA_ID, "servings": 1}
    bad_bodies = [
        {"dishes": []},
        {"dishes": [dish] * 21},
        {"dishes": [dish, {"recipe_id": RICE_ID, "servings": 0}]},
        {"dishes": [{**dish, "suggested_servings": 1.5}]},  # a suggestion needs a photo
    ]
    for body in bad_bodies:
        assert client.post("/meals/batch", json=body).status_code == 422, body
    assert client.get("/meals").json() == []
