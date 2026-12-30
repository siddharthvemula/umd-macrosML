// A React hook for "today on campus" that stays right when the app is left open. Phones keep
// a tab alive for days, so the date is checked again each time the student comes back to it.

import { useEffect, useState } from 'react'
import { todayOnCampus } from './dates.js'

/**
 * Today's campus date, updated when the page becomes visible again.
 *
 * @returns {string} "YYYY-MM-DD"
 * @example const today = useToday()  // '2026-12-30', then '2026-12-31' when reopened tomorrow
 */
export function useToday() {
  const [today, setToday] = useState(todayOnCampus)

  useEffect(() => {
    const checkDate = () => setToday(todayOnCampus())
    document.addEventListener('visibilitychange', checkDate)
    return () => document.removeEventListener('visibilitychange', checkDate)
  }, [])

  return today
}
