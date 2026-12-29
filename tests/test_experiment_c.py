# Tests for ml/experiment_c.py: mostly that the history prior never sees the answers of
# the plate being scored. No model is loaded.

from collections import Counter
from datetime import date

import pytest
from PIL import Image

from ml.evaluate import LabeledPhoto
from ml.experiment_c import Plate, add_history, count_history, make_views, score_with_history
from ml.recognizer import Guess


def plate(photo: str, day: int, *dishes: str) -> LabeledPhoto:
    """A labeled plate from November {day}."""
    return LabeledPhoto(photo=photo, day=date(2026, 11, day), hall="Yahentamitsi", meal="Lunch", dishes=list(dishes))


A, B, C = plate("a", 1, "Rice"), plate("b", 2, "Fries"), plate("c", 3, "Rice", "Bacon")


def test_history_excludes_the_plate_itself_and_counts_other_plates():
    assert count_history(B, [A, B, C], []) == Counter(Rice=2, Bacon=1)


def test_history_only_counts_app_logs_dated_before_the_plate():
    # The log from the same day (Nov 2) and the later one (Nov 3) must not count.
    logs = [plate("x", 1, "Soup"), plate("y", 2, "Tofu"), plate("z", 3, "Waffle")]
    assert count_history(B, [B], logs) == Counter(Soup=1)


def test_past_only_history_drops_later_eval_plates():
    assert count_history(B, [A, B, C], [], past_only=True) == Counter(Rice=1)


def test_hidden_plate_is_left_out_of_history():
    # While w is picked for test plate C, C's labels can't show up in B's history.
    assert count_history(B, [A, B, C], [], hide=C) == Counter(Rice=1)


def test_add_history_boosts_logged_dishes_and_leaves_others_alone():
    guesses = [Guess("Rice", 0.5), Guess("Fries", 0.45)]
    boosted = add_history(guesses, Counter(Fries=1), 0.1)
    assert [g.name for g in boosted] == ["Fries", "Rice"]
    assert boosted[0].score == pytest.approx(0.45 + 0.1 * 0.6931, abs=1e-4)
    assert add_history(guesses, Counter(), 0.2) == guesses


def test_picked_weight_does_not_depend_on_the_test_plates_labels():
    # Relabeling the test plate must not change the w picked for it (no peeking).
    image = Image.new("RGB", (10, 10))
    ranking = [Guess("Bacon", 0.30), Guess("Soup", 0.25), Guess("Tofu", 0.2), Guess("Rice", 0.15), Guess("Fries", 0.1)]

    def picked_for_last(last: LabeledPhoto) -> float:
        labels = [plate("a", 1, "Rice"), plate("b", 2, "Rice"), last]
        plates = [Plate(label, image, [g.name for g in ranking], label.dishes) for label in labels]
        return score_with_history(plates, [ranking] * 3, [])[1][-1]

    assert picked_for_last(plate("c", 3, "Rice")) == picked_for_last(plate("c", 3, "Fries")) == 0.1


def test_views_are_original_mirror_and_two_center_crops():
    image = Image.new("RGB", (100, 80), "white")
    image.putpixel((0, 0), (255, 0, 0))
    original, mirrored, *crops = make_views(image)
    assert original is image
    assert mirrored.getpixel((99, 0)) == (255, 0, 0)
    assert [crop.size for crop in crops] == [(90, 72), (75, 60)]


def test_crops_are_not_resized_copies_of_the_whole_photo():
    # A red border 5 px wide must be gone from the 75% crop.
    image = Image.new("RGB", (100, 100), "red")
    image.paste("blue", (5, 5, 95, 95))
    crop = make_views(image)[-1]
    assert crop.getcolors() == [(75 * 75, (0, 0, 255))]
