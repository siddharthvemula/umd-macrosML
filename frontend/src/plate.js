// The photo screen's plate: the list of dishes that might be on it (the recognizer's guesses
// plus any the student added from search), each with a tick and a portion. Pure functions,
// so they're tested without rendering anything.

/**
 * Turns a guess or a menu dish into a plate dish, adding the student's choices to it.
 *
 * @param {object} dish - A guess from recognizePhoto(), or a dish from getMenu().
 * @param {boolean} [ticked] - Guesses start unticked (the student confirms them); a dish
 *   added from search starts ticked, since searching for it already confirms it.
 * @returns {object} The dish plus servings, ticked, and logged (true once it's been saved).
 * @example toPlateDish({ recipe_id: '111*1', name: 'Tacos', suggested_servings: 1.5 })
 *   // -> { recipe_id: '111*1', name: 'Tacos', suggested_servings: 1.5, servings: 1.5, ticked: false, logged: false }
 */
export function toPlateDish(dish, ticked = false) {
  return { ...dish, servings: dish.suggested_servings ?? 1, ticked, logged: false }
}

/**
 * Changes one dish on the plate and leaves the others as they were.
 *
 * @param {object[]} plate - The current plate dishes.
 * @param {string} recipeId - Which dish to change.
 * @param {object} changes - The fields to replace, e.g. { ticked: true }.
 * @returns {object[]} A new list (React only redraws when it gets a new one).
 * @example updateDish(plate, '111*1', { servings: 2 })
 */
export function updateDish(plate, recipeId, changes) {
  return plate.map((dish) => (dish.recipe_id === recipeId ? { ...dish, ...changes } : dish))
}

/**
 * The text on the shared log button: how many dishes are ticked and their total calories.
 *
 * @param {object[]} tickedDishes - Only the ticked plate dishes.
 * @returns {string}
 * @example logButtonLabel([tacos, rice])  // -> "Log 2 dishes · 526 cal"
 * @example logButtonLabel([])  // -> "Tick the dishes on your plate"
 */
export function logButtonLabel(tickedDishes) {
  if (tickedDishes.length === 0) return 'Tick the dishes on your plate'
  const calories = tickedDishes.reduce((sum, dish) => sum + dish.nutrition.calories * dish.servings, 0)
  const count = tickedDishes.length === 1 ? '1 dish' : `${tickedDishes.length} dishes`
  return `Log ${count} · ${Math.round(calories)} cal`
}
