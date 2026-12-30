// The two choices behind the + button: snap a plate, or search the menu. It's the browser's
// own <dialog>, which keeps keyboard focus inside and closes on Escape without extra code.

import { useEffect, useRef } from 'react'
import { formatLongDay } from '../dates.js'
import Icon from './Icons.jsx'

/**
 * The "add food" pop-up.
 *
 * @param {{day: string, today: string, onPhoto: () => void, onMenu: () => void, onClose: () => void}} props
 *   day: the day open in the diary. A photo is logged on that day; the menu is always today's.
 * @returns {JSX.Element}
 * @example {adding && <AddSheet day={day} today={today} onPhoto={openPhoto} onMenu={openMenu} onClose={close} />}
 */
export default function AddSheet({ day, today, onPhoto, onMenu, onClose }) {
  const dialog = useRef(null)

  // showModal() (not the `open` attribute) is what dims the page and traps the focus.
  useEffect(() => {
    dialog.current.showModal()
  }, [])

  return (
    <dialog
      ref={dialog}
      className="add-sheet"
      aria-label="Add food"
      onClose={onClose}
      // The dimmed area belongs to the dialog itself, so a click whose target is the dialog
      // (not something in it) was outside the choices.
      onClick={(event) => event.target === event.currentTarget && onClose()}
    >
      <div className="add-choices">
        <button type="button" className="add-choice" onClick={onPhoto}>
          <Icon name="camera" size={30} />
          <span className="add-choice-title">Snap a plate</span>
          <span className="add-choice-hint">
            {day === today ? "Get guesses from today's menu" : `Log it on ${formatLongDay(day)}`}
          </span>
        </button>
        <button type="button" className="add-choice" onClick={onMenu}>
          <Icon name="search" size={30} />
          <span className="add-choice-title">Search the menu</span>
          <span className="add-choice-hint">{day === today ? 'Pick a dish by name' : 'Logs to today'}</span>
        </button>
      </div>
      <button type="button" className="button add-cancel" onClick={onClose}>
        Cancel
      </button>
    </dialog>
  )
}
