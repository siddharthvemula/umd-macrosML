// The portion picker on every menu dish: − / + from 0.5x to 3x in 0.25 steps, the live macros
// for that amount, and its own Log button. The photo screen uses PortionControl directly
// instead, because it logs the whole plate with one button.

import { useState } from 'react'
import { formatServings } from '../portions.js'
import PortionControl from './PortionControl.jsx'

/**
 * A portion picker that remembers its own amount (starting at 1x) and logs one dish.
 *
 * @param {{dishName: string, nutrition: object, disabled: boolean, onLog: (servings: number) => void}} props
 *   nutrition: per-serving calories/protein_g/carbs_g/fat_g.
 *   disabled: true while a log request is in flight, so a double-click can't log twice.
 * @returns {JSX.Element}
 * @example <PortionStepper dishName="Banana" nutrition={item.nutrition} disabled={false}
 *            onLog={(s) => logMeal('111*1', s)} />
 */
export default function PortionStepper({ dishName, nutrition, disabled, onLog }) {
  const [servings, setServings] = useState(1)

  return (
    <PortionControl
      label={`Log ${dishName}`}
      nutrition={nutrition}
      servings={servings}
      disabled={disabled}
      onChange={setServings}
    >
      <button type="button" className="portion-log" disabled={disabled} onClick={() => onLog(servings)}>
        Log {formatServings(servings)}
      </button>
    </PortionControl>
  )
}
