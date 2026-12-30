# Tests for ml/experiment_d.py's own logic (no model is loaded).

import torch

from db.database import MenuRow
from ml.experiment_d import FILTERS, clean_name, combine, compare
from ml.evaluate import score_photo
from ml.votes import average_votes
from ml.recognizer import Guess
from test_candidates import LABEL


def row(name: str) -> MenuRow:
    return MenuRow(name, "1*1", "Woks", "Lunch", LABEL)


def test_clean_name_removes_kitchen_notes():
    assert clean_name("Breakfast Potatoes w/ Peppers & Onions (purple)") == "Breakfast Potatoes with Peppers and Onions"
    assert clean_name("Cheese Pizza GF") == "Cheese Pizza"


def test_filters_get_stricter():
    names = ["Fried Rice", "Shredded Lettuce", "Chopped Ginger"]
    kept = {label: [n for n in names if keep(row(n))] for label, keep in FILTERS.items()}
    assert list(kept.values()) == [names, names[:2], names[:1]]


def test_max_keeps_a_dish_only_one_view_sees():
    # Two views, each showing a different food: with "max" both foods score full marks.
    assert combine(torch.eye(2), torch.eye(2), "max", 10.0).tolist() == [10.0, 10.0]


def test_experiment_and_app_average_votes_the_same_way():
    views = torch.nn.functional.normalize(torch.rand(4, 8, generator=torch.manual_seed(0)), dim=1)
    texts = torch.nn.functional.normalize(torch.rand(6, 8, generator=torch.manual_seed(1)), dim=1)
    assert torch.allclose(combine(views, texts, "prob", 20.0), torch.from_numpy(average_votes(views.numpy(), texts.numpy(), 20.0)).exp().float(), atol=1e-6)


def test_compare_counts_plates_that_changed():
    hit, miss = score_photo("a", [Guess("Rice", 1)], ["Rice"]), score_photo("a", [Guess("Soup", 1)], ["Rice"])
    assert compare([hit, miss, hit], [miss, hit, hit]).startswith("1 better, 1 worse")
