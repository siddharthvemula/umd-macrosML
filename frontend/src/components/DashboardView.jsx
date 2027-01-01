// The diary screen: the week strip, then the open day's totals against the goals and the dishes
// logged on it, with delete. It owns the loading/error state, the goals and the API calls;
// App owns which day is open. MacroTotals, GoalsForm and LoggedMealsList just draw.

import { useEffect, useRef, useState } from 'react'
import { deleteMeal, getMeals, getSummary } from '../api.js'
import { formatLongDay } from '../dates.js'
import { claimCelebration, loadGoals, saveGoals } from '../goals.js'
import GoalsForm from './GoalsForm.jsx'
import LoggedMealsList from './LoggedMealsList.jsx'
import MacroTotals from './MacroTotals.jsx'
import { RowsSkeleton, TotalsSkeleton } from './Skeleton.jsx'
import WeekStrip from './WeekStrip.jsx'

/**
 * Loads one day's totals and logs, and reloads them when the day or refreshKey changes or a
 * log is deleted.
 *
 * @param {{day: string, today: string, refreshKey: number, onSelectDay: (day: string) => void,
 *   onDeleted?: () => void, onProteinGoal?: () => void}} props
 *   day: the open day, "YYYY-MM-DD". refreshKey: a counter App bumps after each new log.
 *   onDeleted: called after a delete, so App can update the streak.
 *   onProteinGoal: called when a new log takes today's protein past the goal.
 * @returns {JSX.Element}
 * @example <DashboardView day="2026-11-02" today="2026-12-30" refreshKey={logCount} onSelectDay={selectDay} />
 */
export default function DashboardView({ day, today, refreshKey, onSelectDay, onDeleted, onProteinGoal }) {
  // { day, summary, meals } of the last day that loaded, or null before the first one.
  const [loaded, setLoaded] = useState(null)
  const [error, setError] = useState(null)
  // Goes up after each delete, which makes the day and the week strip reload.
  const [deleteCount, setDeleteCount] = useState(0)
  // id of the log being deleted right now (its button is disabled), or null.
  const [deletingId, setDeletingId] = useState(null)
  // Read once when the screen appears (a function, so localStorage isn't read every render).
  const [goals, setGoals] = useState(loadGoals)
  const [editingGoals, setEditingGoals] = useState(false)
  // Today's protein at the last load, to notice the moment it passes the goal.
  const lastProtein = useRef(null)
  const isToday = day === today
  // While another day loads, the old day's numbers must not show under the new date.
  const shown = loaded?.day === day ? loaded : null

  // The "stale" guard: if the student taps through days quickly, only the newest answer counts.
  useEffect(() => {
    let stale = false
    // Today is sent as "no date", so the server's own Eastern clock decides what today is.
    loadDay(isToday ? undefined : day)
      .then((data) => {
        if (stale) return
        setLoaded({ day, ...data })
        setError(null)
      })
      .catch((err) => !stale && setError(err.message))
    return () => {
      stale = true
    }
  }, [day, isToday, refreshKey, deleteCount])

  // Celebrate only when protein goes from under the goal to at or over it because of a new
  // log: not when the page opens, and not when the goal itself is lowered.
  useEffect(() => {
    if (!isToday || !shown) return
    const protein = shown.summary.protein_g
    const before = lastProtein.current
    lastProtein.current = { day, protein }
    const justPassed = before?.day === day && before.protein < goals.protein_g && protein >= goals.protein_g
    if (justPassed && claimCelebration(day)) onProteinGoal?.()
  }, [day, isToday, shown, goals.protein_g, onProteinGoal])

  /**
   * Deletes one log. The reload that follows gets the new totals from the server, rather than
   * subtracting in the browser.
   *
   * @param {{id: number, name: string}} meal - The log to delete.
   * @example handleDelete(bananaLog)  // Banana disappears and the totals drop
   */
  async function handleDelete(meal) {
    // Stays set after a success, so the button can't be tapped again before the row is gone.
    setDeletingId(meal.id)
    try {
      await deleteMeal(meal.id)
      setDeleteCount((count) => count + 1)
      onDeleted?.()
    } catch (err) {
      setError(`Couldn't delete ${meal.name}: ${err.message}`)
      setDeletingId(null)
    }
  }

  /**
   * Opens another day, clearing any error that belonged to the old one.
   *
   * @param {string} newDay - "YYYY-MM-DD".
   */
  function selectDay(newDay) {
    setError(null)
    onSelectDay(newDay)
  }

  /**
   * Saves new goals and closes the form.
   *
   * @param {object} newGoals - From GoalsForm, already cleaned.
   */
  function handleSaveGoals(newGoals) {
    setGoals(saveGoals(newGoals))
    setEditingGoals(false)
  }

  return (
    <div className="diary">
      <WeekStrip
        day={day}
        today={today}
        calorieGoal={goals.calories}
        refreshKey={`${refreshKey}-${deleteCount}`}
        onSelect={selectDay}
      />

      <div className="day-heading">
        <h2>{isToday ? 'Today' : formatLongDay(day)}</h2>
        {isToday && !editingGoals && (
          <button type="button" className="link-button" onClick={() => setEditingGoals(true)}>
            Edit goals
          </button>
        )}
        {!isToday && (
          <button type="button" className="link-button" onClick={() => selectDay(today)}>
            Back to today
          </button>
        )}
      </div>

      {isToday && editingGoals && (
        <GoalsForm goals={goals} onSave={handleSaveGoals} onCancel={() => setEditingGoals(false)} />
      )}
      {error && <p className="notice notice--error" role="alert">{error}</p>}
      {!error && !shown && (
        <div aria-busy="true">
          {/* Screen readers hear this; everyone else sees the gray placeholders. */}
          <p className="visually-hidden">Loading your meals…</p>
          <TotalsSkeleton />
          <RowsSkeleton count={2} />
        </div>
      )}
      {shown && (
        <>
          <MacroTotals summary={shown.summary} goals={goals} />
          <h3 className="logged-heading">Logged</h3>
          <LoggedMealsList meals={shown.meals} isToday={isToday} deletingId={deletingId} onDelete={handleDelete} />
        </>
      )}
    </div>
  )
}

/**
 * Fetches a day's summary and logs at the same time (one wait instead of two in a row).
 *
 * @param {string} [date] - "YYYY-MM-DD"; leave out for today.
 * @returns {Promise<{summary: object, meals: object[]}>}
 * @example await loadDay('2026-11-02')  // -> { summary: { calories: 219.6, ... }, meals: [bananaLog] }
 */
async function loadDay(date) {
  const [summary, meals] = await Promise.all([getSummary(date), getMeals(date)])
  return { summary, meals }
}
