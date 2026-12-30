// The week at the top of the diary: seven days, each with a small calorie ring. Tapping a day
// opens it, the arrows move a week, and the week's name opens the phone's own calendar.
// It loads the week's totals itself, but the chosen day belongs to App.

import { useEffect, useState } from 'react'
import { getSummaryRange } from '../api.js'
import { addDays, formatLongDay, weekLabel, weekOf } from '../dates.js'
import Icon from './Icons.jsx'
import Ring from './Ring.jsx'

/**
 * Seven tappable days around the chosen one.
 *
 * @param {{day: string, today: string, calorieGoal: number, refreshKey: number|string,
 *   onSelect: (day: string) => void}} props
 *   day: the open day, "YYYY-MM-DD". refreshKey: changes when a log is added or deleted.
 *   onSelect: called with the day to open (never a future one).
 * @returns {JSX.Element}
 * @example <WeekStrip day="2026-11-02" today="2026-12-30" calorieGoal={2000} refreshKey={0} onSelect={selectDay} />
 */
export default function WeekStrip({ day, today, calorieGoal, refreshKey, onSelect }) {
  // { "2026-11-02": summary, ... }. Days not loaded yet are simply missing.
  const [summaries, setSummaries] = useState({})
  const week = weekOf(day)
  const [start, end] = [week[0], week[6]]

  useEffect(() => {
    let stale = false
    getSummaryRange(start, end)
      .then((days) => !stale && setSummaries(Object.fromEntries(days.map((summary) => [summary.date, summary]))))
      // The rings are a bonus: without them the days still work, and the diary below shows
      // the error if the server is really down.
      .catch(() => !stale && setSummaries({}))
    return () => {
      stale = true
    }
  }, [start, end, refreshKey])

  /**
   * Opens a day, but never one in the future.
   *
   * @param {string} newDay - "YYYY-MM-DD", or "" if the calendar was cleared (ignored).
   */
  function select(newDay) {
    if (newDay) onSelect(newDay > today ? today : newDay)
  }

  return (
    <section className="week" aria-label="Choose a day">
      <div className="week-nav">
        <button type="button" className="icon-button" aria-label="Previous week" onClick={() => select(addDays(day, -7))}>
          <Icon name="back" />
        </button>
        {/* The real date input is invisible but sits on top of the label, so a tap opens the
            phone's own calendar. */}
        <span className="week-label">
          <span aria-hidden="true">{weekLabel(week, today)}</span>
          <Icon name="down" size={16} />
          <input type="date" aria-label="Pick a date" value={day} max={today} onClick={openCalendar} onChange={(event) => select(event.target.value)} />
        </span>
        <button
          type="button"
          className="icon-button"
          aria-label="Next week"
          disabled={week.includes(today)}
          onClick={() => select(addDays(day, 7))}
        >
          <Icon name="forward" />
        </button>
      </div>
      <div className="week-days">
        {week.map((date) => (
          <DayButton
            key={date}
            date={date}
            summary={summaries[date]}
            calorieGoal={calorieGoal}
            isSelected={date === day}
            isFuture={date > today}
            onSelect={onSelect}
          />
        ))}
      </div>
    </section>
  )
}

/**
 * One day: its weekday, number and calorie ring. A dashed ring means nothing was logged.
 *
 * @param {{date: string, summary?: object, calorieGoal: number, isSelected: boolean,
 *   isFuture: boolean, onSelect: (day: string) => void}} props
 * @returns {JSX.Element}
 */
function DayButton({ date, summary, calorieGoal, isSelected, isFuture, onSelect }) {
  const longDay = formatLongDay(date)
  const isEmpty = summary?.meal_count === 0 && !isFuture
  let status = ''
  if (isEmpty) status = ', nothing logged'
  else if (summary && !isFuture) status = `, ${Math.round(summary.calories)} calories`

  return (
    <button
      type="button"
      className="day"
      aria-label={`${longDay}${status}`}
      aria-current={isSelected ? 'date' : undefined}
      disabled={isFuture}
      onClick={() => onSelect(date)}
    >
      <span className="day-name">{longDay.slice(0, 3)}</span>
      <Ring fraction={(summary?.calories ?? 0) / calorieGoal} radius={17} stroke={3.5} empty={isEmpty}>
        {Number(date.slice(8))}
      </Ring>
    </button>
  )
}

/**
 * Opens the calendar when the date input is clicked. Phones do this by themselves, but on
 * computers a click only puts the cursor in the (invisible) text.
 *
 * @param {React.MouseEvent<HTMLInputElement>} event
 */
function openCalendar(event) {
  try {
    event.currentTarget.showPicker()
  } catch {
    // Older browsers don't have showPicker. The arrows and day buttons still work.
  }
}
