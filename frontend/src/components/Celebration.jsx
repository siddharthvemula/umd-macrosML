// Confetti and a short message when the day's protein goal is reached. Made of plain colored
// <span>s moved by CSS, so there's no animation library. App shows it over any screen.

import { useEffect } from 'react'

// How long it stays up. Matches the animation length in index.css.
export const CELEBRATION_MS = 3500
const PIECES = 28

/**
 * A burst of confetti that removes itself.
 *
 * @param {{onDone: () => void}} props - Called after CELEBRATION_MS.
 * @returns {JSX.Element}
 * @example {celebrating && <Celebration onDone={() => setCelebrating(false)} />}
 */
export default function Celebration({ onDone }) {
  useEffect(() => {
    const timer = setTimeout(onDone, CELEBRATION_MS)
    return () => clearTimeout(timer)
  }, [onDone])

  return (
    <div className="celebration">
      {Array.from({ length: PIECES }, (_, index) => (
        // Spread out by simple arithmetic instead of Math.random(), so a re-render can't
        // make pieces jump. 37 and 28 share no factors, so every piece gets its own column.
        <span
          key={index}
          className="confetti"
          aria-hidden="true"
          style={{ '--x': `${((index * 37) % PIECES) * (100 / PIECES)}%`, '--delay': `${((index * 5) % 11) * 0.08}s` }}
        />
      ))}
      <p className="celebration-message" role="status">
        Protein goal hit! 💪
      </p>
    </div>
  )
}
