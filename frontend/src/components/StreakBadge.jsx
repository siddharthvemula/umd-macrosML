// The flame in the header: how many days in a row the student has logged something.

import { useEffect, useState } from 'react'
import { getStreak } from '../api.js'
import Icon from './Icons.jsx'

/**
 * Loads and shows the streak, or nothing until it's known.
 *
 * @param {{refreshKey: number|string}} props - Changes when a log is added or deleted.
 * @returns {JSX.Element|null}
 * @example <StreakBadge refreshKey={0} />  // a flame and "4"
 */
export default function StreakBadge({ refreshKey }) {
  const [days, setDays] = useState(null)

  useEffect(() => {
    let stale = false
    getStreak()
      .then((streak) => !stale && setDays(streak.days))
      // A missing streak isn't worth an error message; the badge just doesn't appear.
      .catch(() => {})
    return () => {
      stale = true
    }
  }, [refreshKey])

  if (days === null) return null
  const label = `${days}-day logging streak`
  return (
    <span className={days > 0 ? 'streak streak--on' : 'streak'} title={label}>
      <Icon name="flame" size={18} />
      <span aria-hidden="true">{days}</span>
      <span className="visually-hidden">{label}</span>
    </span>
  )
}
