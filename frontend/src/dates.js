// Small date helpers for the week strip and the photo screen's date picker. UMD's menus follow campus (Eastern)
// time, so "today" is computed there, not from the phone's own timezone.

/**
 * Today's date on campus, in the "YYYY-MM-DD" form <input type="date"> and the API use.
 *
 * @param {Date} [now] - The moment to convert (tests pass a fixed one).
 * @returns {string}
 * @example todayOnCampus(new Date('2026-11-11T03:30:00Z'))  // -> '2026-11-10' (still evening in Maryland)
 */
export function todayOnCampus(now = new Date()) {
  // The 'en-CA' locale writes dates as YYYY-MM-DD, which is exactly the format we need.
  return now.toLocaleDateString('en-CA', { timeZone: 'America/New_York' })
}

/**
 * Turns "YYYY-MM-DD" into a short label for messages.
 *
 * @param {string} isoDate
 * @returns {string}
 * @example formatDay('2026-11-03')  // -> 'Nov 3'
 */
export function formatDay(isoDate) {
  // Noon avoids the date sliding to the previous day in timezones behind UTC.
  return new Date(`${isoDate}T12:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

/**
 * Moves a date forward (or back) by whole days.
 *
 * @param {string} isoDate - "YYYY-MM-DD".
 * @param {number} days - Negative goes back.
 * @returns {string}
 * @example addDays('2026-10-31', 1)  // -> '2026-11-01'
 */
export function addDays(isoDate, days) {
  // Done in UTC, which has no daylight saving, so adding a day can never skip or repeat one.
  const date = new Date(`${isoDate}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() + days)
  return date.toISOString().slice(0, 10)
}

/**
 * The seven days, Sunday to Saturday, of the week a date falls in.
 *
 * @param {string} isoDate
 * @returns {string[]}
 * @example weekOf('2026-11-03')  // -> ['2026-11-01', ..., '2026-11-07']
 */
export function weekOf(isoDate) {
  const weekday = new Date(`${isoDate}T00:00:00Z`).getUTCDay() // 0 = Sunday
  const sunday = addDays(isoDate, -weekday)
  return Array.from({ length: 7 }, (_, index) => addDays(sunday, index))
}

/**
 * Names a week for the heading above the strip. The year is added only when it isn't this year.
 *
 * @param {string[]} week - From weekOf().
 * @param {string} today - "YYYY-MM-DD".
 * @returns {string}
 * @example weekLabel(weekOf('2026-11-03'), '2026-12-30')  // -> 'Nov 1 – Nov 7'
 */
export function weekLabel(week, today) {
  if (week.includes(today)) return 'This week'
  const label = `${formatDay(week[0])} – ${formatDay(week[6])}`
  const year = week[6].slice(0, 4)
  return year === today.slice(0, 4) ? label : `${label}, ${year}`
}

/**
 * Turns "YYYY-MM-DD" into a full label for headings.
 *
 * @param {string} isoDate
 * @returns {string}
 * @example formatLongDay('2026-11-02')  // -> 'Monday, Nov 2'
 */
export function formatLongDay(isoDate) {
  return new Date(`${isoDate}T12:00:00`).toLocaleDateString('en-US', {
    weekday: 'long', month: 'short', day: 'numeric',
  })
}
