// The dishes logged on the open day, each with a delete button. Display only: it gets the
// logs and an onDelete callback as props and never calls the API itself.

import Icon from './Icons.jsx'

/**
 * A day's logged dishes, oldest first.
 *
 * @param {{meals: object[], isToday: boolean, deletingId: number|null, onDelete: (meal: object) => void}} props
 *   meals: logs from getMeals(). deletingId: id of the log being deleted right now (its button
 *   is disabled). onDelete: called when a delete button is clicked.
 * @returns {JSX.Element}
 * @example <LoggedMealsList meals={[bananaLog]} isToday deletingId={null} onDelete={handleDelete} />
 *   // one row: "Banana, 2x · 3g protein, 220 cal [delete]"
 */
export default function LoggedMealsList({ meals, isToday, deletingId, onDelete }) {
  if (meals.length === 0) {
    return (
      <div className="empty-state">
        <span className="empty-state-icon" aria-hidden="true">🍽️</span>
        <p className="empty-state-title">{isToday ? 'Nothing logged yet today.' : 'Nothing logged this day.'}</p>
        <p className="empty-state-hint">
          {isToday ? 'Tap + to snap your plate or pick a dish.' : 'Tap + to add a plate photo from this day.'}
        </p>
      </div>
    )
  }

  return (
    <ul className="logged-meals">
      {meals.map((meal) => (
        <li key={meal.id} className="logged-meal">
          <div className="logged-meal-info">
            <span className="dish-name">{meal.name}</span>
            <span className="dish-meta">{`${meal.servings}x · ${Math.round(meal.protein_g)}g protein`}</span>
          </div>
          <span className="logged-meal-calories">{`${Math.round(meal.calories)} cal`}</span>
          <button
            type="button"
            className="icon-button"
            aria-label={`Delete ${meal.name}`}
            disabled={meal.id === deletingId}
            onClick={() => onDelete(meal)}
          >
            <Icon name="trash" size={20} />
          </button>
        </li>
      ))}
    </ul>
  )
}
