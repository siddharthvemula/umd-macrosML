# Decides which menu dishes the plate recognizer may guess. Both POST /recognize and
# ml/evaluate.py use is_candidate, so the evaluation always scores the list the app uses.
# Condiments, sauces, dressings and the whole Salad Bar are left out: they're ~40% of a
# day's menu, rarely what a photo is "of", and they crowd real dishes out of the top 5.
# Cereals and garnishes (is_garnish) are left out too: "Chopped Ginger" and "Cereal Rice
# Chex" kept showing up as guesses for plates of hot food.
# A left-out dish can still be logged from the menu or the photo screen's search.

import re

from db.database import MenuRow

# Every Salad Bar item is a topping (lettuce, croutons, dressings, fruit cups).
EXCLUDED_STATIONS = {"salad bar"}

# A name ending in one of these is a condiment: "Ranch Dressing", "Pancake Syrup", "Beef Gravy".
CONDIMENT_ENDINGS = (
    "sauce", "dressing", "vinegar", "mayonnaise", "mayo", "aioli", "ketchup", "mustard",
    "relish", "syrup", "gravy", "salsa", "dip", "topping", "sprinkles", "margarine",
    "butter", "oil", "jam", "jelly", "cream cheese", "sour cream", "whipped cream",
)

# Condiments whose names don't end in one of the words above.
CONDIMENT_NAMES = {"guacamole", "pico de gallo", "salsa roja", "salsa verde"}

# "Meatball no sauce", "Pasta with Butter Cream Sauce", "Vegetables in Vodka Sauce",
# "Catfish & ... Lemon Butter Sauce" are dishes described by their sauce, not sauces.
DISH_MARKERS = re.compile(r"\b(with|w/|no|in)\b|&")

# Real sauces have short names; 6+ words ("Tilapia Mushroom Tomato Herb Butter Sauce") is a dish.
MAX_CONDIMENT_WORDS = 5

# Never what a plate photo is of: herbs, aromatics, citrus to squeeze, sandwich pickles, candy bits.
GARNISH_NAMES = {
    "chopped basil", "chopped cilantro", "chopped garlic", "chopped ginger", "chopped green onions",
    "cilantro", "limes", "lime wedges", "sliced lemons", "jalapenos", "sliced jalapeno peppers",
    "banana peppers", "bacon bits", "brown sugar", "pickle slice", "m&m pieces", "oreo pieces",
}
GARNISH_STARTS = ("cereal ", "pickled ", "special k", "coco puffs", "liquid eggs")
GARNISH_ENDINGS = (" vinaigrette", " chutney", " pickles", " broth")


def is_garnish(name: str) -> bool:
    """Tell whether a menu item is a cereal, garnish or add-in rather than a dish.

    Kept apart from is_condiment because ml/evaluate.py's answer key uses is_condiment only:
    if a labeled dish ever turns out to be a "garnish", it has to count as a miss.

    Toppings like "Shredded Lettuce" and "Sliced Red Onion" are NOT garnishes: they really
    are on our labeled plates, and removing them lowered the score.

    Example:
        is_garnish("Cereal Rice Chex")  # -> True
        is_garnish("Roasted Potato Bacon Salad with Dijon Vinaigrette")  # -> False
    """
    clean = re.sub(r"\(.*?\)", "", name).strip().lower()
    if clean in GARNISH_NAMES or clean.startswith(GARNISH_STARTS):
        return True
    return clean.endswith(GARNISH_ENDINGS) and not DISH_MARKERS.search(clean)


def is_condiment(name: str, station: str) -> bool:
    """Tell whether a menu item is a condiment, sauce, dressing or salad-bar topping.

    Args:
        name: the dish name as UMD lists it.
        station: the station it's served at, e.g. "Salad Bar".

    Returns:
        True if the recognizer should leave it out.

    Example:
        is_condiment("Alfredo Sauce", "Al Forno Pastas")       # -> True
        is_condiment("Meatball no sauce", "Al Forno Pastas")   # -> False
        is_condiment("Chopped Romaine", "Salad Bar")           # -> True
    """
    if station.strip().lower() in EXCLUDED_STATIONS:
        return True
    # Drop notes like "(RTU)" in "Sweet Sour Sauce (RTU)" so the real last word is checked.
    clean = re.sub(r"\(.*?\)", "", name).strip().lower()
    if clean in CONDIMENT_NAMES:
        return True
    if DISH_MARKERS.search(clean) or len(clean.split()) > MAX_CONDIMENT_WORDS:
        return False
    # Whole words only, so "Shrimp Boil" doesn't count as ending in "oil".
    return any(re.search(rf"\b{ending}$", clean) for ending in CONDIMENT_ENDINGS)


def is_candidate(row: MenuRow) -> bool:
    """Tell whether a menu row can be one of the recognizer's guesses.

    It needs nutrition (a guess you can't log wastes a top-5 slot) and must not be a
    condiment, cereal or garnish (see is_condiment and is_garnish).

    Example:
        is_candidate(MenuRow(name="Spanish Rice", station="Chef's Corner Sides", ...))  # -> True
    """
    return row.nutrition is not None and not is_condiment(row.name, row.station) and not is_garnish(row.name)
