// The only file that talks to the FastAPI backend. Components call these functions
// instead of building URLs themselves, so tests can fake the API in one place and a
// backend change only needs updating here. Every URL starts with /api, which Vite's dev
// server proxies to FastAPI (see vite.config.js). Every request also carries this
// device's ID (device.js), so the backend knows whose meals to show.

import { getDeviceId } from './device.js'

const API_BASE = '/api'

/** Thrown when the backend can't be reached or answers with an error status. */
export class ApiError extends Error {
  /**
   * @param {string} message - Readable explanation to show the user.
   * @param {number|null} status - HTTP status code, or null if the request never got an answer.
   */
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

/**
 * Sends one request and returns the parsed JSON, turning every failure into an ApiError.
 *
 * @param {string} path - Path after /api, e.g. "/menu?hall=south_campus".
 * @param {RequestInit} [options] - fetch options (method, body, headers).
 * @returns {Promise<any>} The JSON body, or null for an empty response (204).
 * @example
 *   await request('/halls')  // -> [{ id: 'south_campus', name: 'South Campus' }]
 */
async function request(path, options = {}) {
  let response
  try {
    // Added here, once, so no individual API function can forget it.
    const headers = { ...options.headers, 'X-Device-Id': getDeviceId() }
    response = await fetch(`${API_BASE}${path}`, { ...options, headers })
  } catch {
    // fetch only throws when there's no response at all, e.g. the backend isn't running.
    throw new ApiError("Can't reach the server. Is the backend running?", null)
  }

  if (!response.ok) {
    throw new ApiError(await readErrorMessage(response), response.status)
  }
  return response.status === 204 ? null : response.json()
}

/**
 * Pulls FastAPI's error message out of a failed response.
 *
 * FastAPI sends {"detail": "..."} for our 404s, but a list of problems for 422 validation
 * errors, and the body may not be JSON at all (e.g. the proxy's 502), so fall back to the status.
 *
 * @param {Response} response - A response with a 4xx/5xx status.
 * @returns {Promise<string>} e.g. "No nutrition stored for recipe '111*1'."
 */
async function readErrorMessage(response) {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return body.detail
  } catch {
    // Not JSON: use the generic message below.
  }
  return `Request failed (HTTP ${response.status}).`
}

/**
 * Builds a query string, leaving out params that are undefined.
 *
 * @param {Record<string, string|undefined>} params
 * @returns {string} e.g. "?hall=south_campus" (or "" if nothing is set)
 */
function queryString(params) {
  const defined = Object.entries(params).filter(([, value]) => value !== undefined)
  return defined.length ? `?${new URLSearchParams(defined)}` : ''
}

/**
 * Lists the dining halls we have menus for.
 *
 * @returns {Promise<{id: string, name: string}[]>}
 * @example await getHalls()  // -> [{ id: 'south_campus', name: 'South Campus' }, ...]
 */
export function getHalls() {
  return request('/halls')
}

/**
 * Gets one hall's menu for a day (today if date is left out).
 *
 * @param {string} hall - Hall ID from getHalls(), e.g. "yahentamitsi".
 * @param {string} [date] - "YYYY-MM-DD".
 * @returns {Promise<{hall: string, date: string, items: object[]}>} Each item has name,
 *   recipe_id, station, meal and nutrition (null if we have no label).
 * @example await getMenu('south_campus')  // -> { hall: 'south_campus', date: '2026-10-13', items: [...] }
 */
export function getMenu(hall, date) {
  return request(`/menu${queryString({ hall, date })}`)
}

/**
 * Logs that the student ate some servings of one menu dish today. Dishes from a plate photo
 * go through logPlate() instead.
 *
 * @param {string} recipeId - e.g. "080603*4".
 * @param {number} servings - Between 0 (exclusive) and 5, e.g. 1.5.
 * @returns {Promise<object>} The new log, with macros already multiplied by servings.
 * @example await logMeal('111*1', 2)  // -> { id: 1, name: 'Banana', servings: 2, calories: 219.6, ... }
 */
export function logMeal(recipeId, servings) {
  return request('/meals', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ recipe_id: recipeId, servings }),
  })
}

/**
 * Logs several dishes from one plate photo in a single request. Either all are saved or none.
 *
 * @param {{recipe_id: string, servings: number, suggested_servings?: number}[]} dishes -
 *   The ticked dishes. Other fields (name, score...) are not sent.
 * @param {number|null} photoId - The plate photo they came from (from recognizePhoto()), or null
 *   if the server couldn't save it.
 * @param {string} [date] - "YYYY-MM-DD" the plate was eaten; leave out for today.
 * @returns {Promise<object[]>} The new logs, in the order sent.
 * @example await logPlate([{ recipe_id: '111*1', servings: 1.5 }], 7)  // -> [{ id: 1, calories: 164.7, ... }]
 */
export function logPlate(dishes, photoId, date) {
  // JSON.stringify drops undefined values, so a missing date or suggestion isn't sent at all.
  const body = {
    photo_id: photoId,
    date,
    dishes: dishes.map(({ recipe_id, servings, suggested_servings }) => ({
      recipe_id,
      servings,
      // The server only takes a suggestion together with the photo it came from.
      suggested_servings: photoId == null ? undefined : suggested_servings,
    })),
  }
  return request('/meals/batch', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

/**
 * Lists the dishes logged on a day (today if date is left out), oldest first.
 *
 * @param {string} [date] - "YYYY-MM-DD".
 * @returns {Promise<object[]>}
 */
export function getMeals(date) {
  return request(`/meals${queryString({ date })}`)
}

/**
 * Deletes one logged dish.
 *
 * @param {number} logId - The log's id from getMeals() or logMeal().
 * @returns {Promise<null>}
 */
export function deleteMeal(logId) {
  return request(`/meals/${logId}`, { method: 'DELETE' })
}

/**
 * Gets a day's macro totals (today if date is left out).
 *
 * @param {string} [date] - "YYYY-MM-DD".
 * @returns {Promise<{date: string, calories: number, protein_g: number, carbs_g: number,
 *   fat_g: number, meal_count: number}>}
 */
export function getSummary(date) {
  return request(`/summary${queryString({ date })}`)
}

/**
 * Gets the totals for every day in a range (for the week strip), oldest first.
 *
 * @param {string} start - "YYYY-MM-DD".
 * @param {string} end - "YYYY-MM-DD", included.
 * @returns {Promise<object[]>} One summary per day, like getSummary(). Empty days are zeros.
 * @example await getSummaryRange('2026-11-01', '2026-11-07')  // -> 7 summaries
 */
export function getSummaryRange(start, end) {
  return request(`/summary/range${queryString({ start, end })}`)
}

/**
 * Gets how many days in a row this device has logged something.
 *
 * @returns {Promise<{days: number}>}
 * @example await getStreak()  // -> { days: 4 }
 */
export function getStreak() {
  return request('/streak')
}

/**
 * Uploads a plate photo and gets the recognizer's top guesses from a day's menu (today by default).
 *
 * Sent as multipart form data (how browsers upload files), not JSON. We don't set
 * Content-Type ourselves: the browser has to add the multipart "boundary" to it.
 *
 * @param {File|Blob} photo - The image the user picked or took.
 * @param {string} hall - Hall ID, e.g. "yahentamitsi".
 * @param {string} [meal] - e.g. "Lunch"; leave out (or "") to consider the whole day's menu.
 * @param {string} [date] - "YYYY-MM-DD" for a plate from an earlier day; leave out for today.
 *   The server scrapes that day's menu first if it doesn't have it.
 * @returns {Promise<{hall: string, date: string, meal: string|null, photo_id: number|null,
 *   guesses: object[]}>} Each guess has recipe_id, name, score (0-1) and nutrition.
 *   photo_id is the saved photo (null if there were no guesses or it couldn't be saved); pass it to logPlate().
 * @example await recognizePhoto(file, 'yahentamitsi', 'Lunch')  // -> { guesses: [{ name: 'Banana', score: 0.42, ... }] }
 * @example await recognizePhoto(file, 'yahentamitsi', 'Dinner', '2026-11-03')  // Nov 3's dinner menu
 */
export function recognizePhoto(photo, hall, meal, date) {
  const form = new FormData()
  form.append('photo', photo)
  form.append('hall', hall)
  if (meal) form.append('meal', meal)
  if (date) form.append('date', date)
  return request('/recognize', { method: 'POST', body: form })
}
