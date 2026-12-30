// The dishes that might be on a photographed plate, as cards: a checkbox, rank, name, a
// "% match" badge and bar, the macros, and a portion picker that starts at CLIP's suggestion.
// Holds the recognizer's guesses, then any dish the student added from search. Display only:
// PhotoLogView owns the ticks and portions, and logs every ticked dish with one button.

import PortionControl from './PortionControl.jsx'

/**
 * Ranked dish guesses, best first, followed by dishes added from search.
 *
 * @param {{plate: object[], disabled: boolean, onChange: (recipeId: string, changes: object) => void}} props
 *   plate: dishes from toPlateDish(). disabled: true while the plate is being logged.
 *   onChange: called with what to change, e.g. ('111*1', { ticked: true }).
 * @returns {JSX.Element}
 * @example <PlateList plate={plate} disabled={false} onChange={changeDish} />
 */
export default function PlateList({ plate, disabled, onChange }) {
  if (plate.length === 0) {
    return (
      <div className="empty-state">
        <span className="empty-state-icon" aria-hidden="true">🤷</span>
        <p className="empty-state-title">No dishes with nutrition info on today's menu for this meal.</p>
        <p className="empty-state-hint">Try another meal above, or log from the menu below.</p>
      </div>
    )
  }

  return (
    <>
      <p className="guess-intro">Tick each dish on your plate, set its portion, then log them together.</p>
      <ol className="guess-list">
        {plate.map((dish, index) => {
          const { nutrition } = dish
          const isGuess = dish.score !== undefined
          return (
            <li key={dish.recipe_id} className={dish.ticked ? 'guess-card is-ticked' : 'guess-card'}>
              <div className="guess-top">
                {/* The label wraps the name too, so tapping anywhere on it ticks the box. */}
                <label className="guess-pick">
                  <input
                    type="checkbox"
                    aria-label={dish.name}
                    checked={dish.ticked}
                    disabled={disabled}
                    onChange={(event) => onChange(dish.recipe_id, { ticked: event.target.checked })}
                  />
                  <span className="guess-rank" aria-hidden="true">{isGuess ? index + 1 : '+'}</span>
                  <span className="dish-name">{dish.name}</span>
                </label>
                <Badge dish={dish} />
              </div>
              {/* The bar shows the real score, not one scaled to the top guess, so a weak
                  "best" guess also looks weak. At least 2% wide, so a tiny score is still visible. */}
              {isGuess && (
                <div className="match-bar" aria-hidden="true">
                  <span style={{ width: `${Math.max(dish.score * 100, 2)}%` }} />
                </div>
              )}
              <span className="dish-meta">
                {`${Math.round(nutrition.calories)} cal · ${nutrition.protein_g}g protein · ` +
                  `${nutrition.carbs_g}g carbs · ${nutrition.fat_g}g fat per serving`}
              </span>
              <PortionControl
                label={`Portion of ${dish.name}`}
                nutrition={nutrition}
                servings={dish.servings}
                suggestedServings={dish.suggested_servings}
                disabled={disabled}
                onChange={(servings) => onChange(dish.recipe_id, { servings })}
              />
            </li>
          )
        })}
      </ol>
    </>
  )
}

/**
 * The small tag on the right of a card: "✓ Logged" once saved, else the match or "Added".
 *
 * @param {{dish: object}} props
 * @returns {JSX.Element}
 * @example <Badge dish={{ score: 0.31, logged: false }} />  // "31% match"
 */
function Badge({ dish }) {
  if (dish.logged) return <span className="match-badge match-badge--logged">✓ Logged</span>
  if (dish.score === undefined) return <span className="match-badge">Added</span>
  return <span className="match-badge">{formatScore(dish.score)} match</span>
}

/**
 * Turns a 0-1 score into a percentage label.
 *
 * Scores are spread over ~130 candidate dishes, so even a correct guess can be a few
 * percent; "<1%" reads better than "0%".
 *
 * @param {number} score - e.g. 0.123
 * @returns {string} e.g. "12%"
 */
function formatScore(score) {
  const percent = Math.round(score * 100)
  return percent < 1 ? '<1%' : `${percent}%`
}
