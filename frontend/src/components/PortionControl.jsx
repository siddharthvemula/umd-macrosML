// The − / + portion picker with live calories and macros. Display only: whoever uses it holds
// the amount. PortionStepper (menu) keeps it itself; the photo screen keeps every dish's
// amount together, because its one log button needs them all.

import { formatServings, macrosFor, MAX_SERVINGS, MIN_SERVINGS, stepServings } from '../portions.js'

/**
 * Draws the − / + buttons, the current amount, and the macros for that amount.
 *
 * @param {{label: string, nutrition: object, servings: number, disabled: boolean,
 *   suggestedServings?: number, onChange: (servings: number) => void, children?: React.ReactNode}} props
 *   label: names the group for screen readers, e.g. "Portion of Banana".
 *   suggestedServings: CLIP's guess, shown as "Suggested: 1.5x". Left out on the menu.
 *   children: anything to put after the + button (the menu puts its Log button there).
 * @returns {JSX.Element}
 * @example <PortionControl label="Portion of Banana" nutrition={banana.nutrition} servings={1}
 *            disabled={false} onChange={setServings} />
 */
export default function PortionControl({
  label, nutrition, servings, disabled, suggestedServings, onChange, children,
}) {
  return (
    <div className="portions" role="group" aria-label={label}>
      {suggestedServings !== undefined && (
        <span className="portion-suggested">Suggested: {formatServings(suggestedServings)}</span>
      )}
      <div className="stepper">
        <button
          type="button"
          aria-label="Fewer servings"
          disabled={disabled || servings <= MIN_SERVINGS}
          onClick={() => onChange(stepServings(servings, -1))}
        >
          −
        </button>
        {/* aria-live so a screen reader says the new amount after each tap. A plain span, not
            <output>: that counts as a "status" region, and the menu would have dozens of them. */}
        <span className="stepper-value" aria-live="polite">
          {formatServings(servings)}
        </span>
        <button
          type="button"
          aria-label="More servings"
          disabled={disabled || servings >= MAX_SERVINGS}
          onClick={() => onChange(stepServings(servings, +1))}
        >
          +
        </button>
        {children}
      </div>
      <span className="portion-macros">{macrosFor(nutrition, servings)}</span>
    </div>
  )
}
