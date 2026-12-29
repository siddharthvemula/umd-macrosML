// Custom React hooks for logging: useMealLogger logs one dish (the menu screen) and
// usePlateLogger logs a whole plate at once (the photo screen). Both show the result the
// same way, through useLogResult, so "log it, then show a toast" lives in one place.

import { useEffect, useRef, useState } from 'react'
import { logMeal, logPlate } from './api.js'
import { formatDay } from './dates.js'

// How long the "Logged ..." toast stays up. Errors stay until the next log, since they need reading.
export const TOAST_MS = 3000

/**
 * Keeps the message LogBanner shows after a log.
 *
 * @returns {{logResult: {ok: boolean, text: string, id: number}|null,
 *   showResult: (ok: boolean, text: string) => void}}
 *   logResult: the last message, or null. A success clears itself after TOAST_MS.
 *   id is new for every message, so the toast restarts its animation when you log twice in a row.
 * @example showResult(true, 'Logged 2x Banana (220 cal).')
 */
function useLogResult() {
  const [logResult, setLogResult] = useState(null)
  // useRef keeps the timer between renders without causing a re-render when it changes.
  const hideTimer = useRef(null)
  const nextId = useRef(1)

  // If the screen goes away (e.g. hall switched) while a toast is up, cancel its timer.
  useEffect(() => () => clearTimeout(hideTimer.current), [])

  function showResult(ok, text) {
    // Un-schedule the previous message, so its timer can't hide this one early.
    clearTimeout(hideTimer.current)
    setLogResult({ ok, text, id: nextId.current++ })
    if (ok) hideTimer.current = setTimeout(() => setLogResult(null), TOAST_MS)
  }

  return { logResult, showResult }
}

/**
 * Logs one dish at a time, for the menu screen.
 *
 * @param {() => void} [onLogged] - Called after each successful log, so App can reload the dashboard.
 * @returns {{loggingId: string|null, logResult: object|null,
 *   handleLog: (item: {recipe_id: string, name: string}, servings: number) => Promise<void>}}
 *   loggingId: recipe_id being logged right now (its buttons are disabled), or null.
 *   logResult: see useLogResult.
 * @example
 *   const { loggingId, logResult, handleLog } = useMealLogger(onLogged)
 *   handleLog(banana, 2)  // banner: "Logged 2x Banana (220 cal)."
 */
export function useMealLogger(onLogged) {
  const [loggingId, setLoggingId] = useState(null)
  const { logResult, showResult } = useLogResult()

  async function handleLog(item, servings) {
    setLoggingId(item.recipe_id)
    try {
      const log = await logMeal(item.recipe_id, servings)
      // Use the server's calories (already multiplied by servings): it's what was saved.
      showResult(true, `Logged ${servings}x ${item.name} (${Math.round(log.calories)} cal).`)
      onLogged?.()
    } catch (err) {
      showResult(false, `Couldn't log ${item.name}: ${err.message}`)
    } finally {
      setLoggingId(null)
    }
  }

  return { loggingId, logResult, handleLog }
}

/**
 * Logs every ticked dish on a plate in one request, for the photo screen.
 *
 * @param {() => void} [onLogged] - Called after a successful log, so App can reload the dashboard.
 * @returns {{loggingPlate: boolean, logResult: object|null,
 *   handleLogPlate: (dishes: object[], photoId: number, logDate?: string) => Promise<boolean>}}
 *   handleLogPlate: logDate is "YYYY-MM-DD" for a plate from a past day. Resolves to true if
 *   the dishes were saved, so the screen knows whether to mark them as logged.
 * @example
 *   const { handleLogPlate } = usePlateLogger(onLogged)
 *   await handleLogPlate([tacos, rice], 7)  // banner: "Logged 2 dishes (526 cal)."
 */
export function usePlateLogger(onLogged) {
  const [loggingPlate, setLoggingPlate] = useState(false)
  const { logResult, showResult } = useLogResult()

  async function handleLogPlate(dishes, photoId, logDate) {
    setLoggingPlate(true)
    try {
      const logs = await logPlate(dishes, photoId, logDate)
      const calories = Math.round(logs.reduce((sum, log) => sum + log.calories, 0))
      const what = dishes.length === 1 ? `${dishes[0].servings}x ${dishes[0].name}` : `${dishes.length} dishes`
      // A past day is named, since it won't show up in today's dashboard.
      const onDay = logDate ? ` on ${formatDay(logDate)}` : ''
      showResult(true, `Logged ${what} (${calories} cal)${onDay}.`)
      onLogged?.()
      return true
    } catch (err) {
      showResult(false, `Couldn't log your plate: ${err.message}`)
      return false
    } finally {
      setLoggingPlate(false)
    }
  }

  return { loggingPlate, logResult, handleLogPlate }
}
