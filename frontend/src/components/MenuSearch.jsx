// The "not listed? search today's menu" box on the photo screen. When the recognizer misses
// a dish, the student finds it here and adds it to the plate, where it's logged with the
// rest. That log is linked to the photo, which makes it a correction label for training.
// Display only: it gets the menu and an onAdd callback, never calls the API.

import { useState } from 'react'
import { searchMenu } from '../menu.js'

/**
 * A search box over a day's menu, with an Add button on each match.
 *
 * @param {{items: object[], meal: string, excludeIds: string[], disabled: boolean,
 *   onAdd: (item: object) => void, dayLabel?: string}} props
 *   items: the day's menu from getMenu(). meal: "" for the whole day.
 *   dayLabel: names the menu in the label, "today's menu" (default) or "that day's menu".
 *   excludeIds: recipe IDs already on the plate, so they aren't listed twice.
 *   disabled: true while the plate is being logged.
 * @returns {JSX.Element}
 * @example <MenuSearch items={menu.items} meal="Lunch" excludeIds={['111*1']} disabled={false} onAdd={addDish} />
 */
export default function MenuSearch({ items, meal, excludeIds, disabled, onAdd, dayLabel = "today's menu" }) {
  const [query, setQuery] = useState('')
  const matches = searchMenu(items, query, { meal, excludeIds })

  /**
   * Adds a dish and empties the box. The added dish is no longer a match, so keeping the
   * text could show "No dishes match" right after a successful add.
   *
   * @param {object} item - The chosen menu dish.
   */
  function handleAdd(item) {
    onAdd(item)
    setQuery('')
  }

  return (
    <div className="menu-search">
      <label>
        Search {dayLabel}{' '}
        <input type="search" value={query} placeholder="e.g. rice" onChange={(event) => setQuery(event.target.value)} />
      </label>
      {query.trim() && matches.length === 0 && <p className="notice">No dishes match "{query.trim()}".</p>}
      <ul className="dish-list">
        {matches.map((item) => (
          <li key={item.recipe_id} className="dish">
            <div className="dish-info">
              <span className="dish-name">{item.name}</span>
              <span className="dish-meta">{`${item.station} · ${Math.round(item.nutrition.calories)} cal per serving`}</span>
            </div>
            <button
              type="button"
              className="button menu-search-add"
              aria-label={`Add ${item.name}`}
              disabled={disabled}
              onClick={() => handleAdd(item)}
            >
              Add
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
