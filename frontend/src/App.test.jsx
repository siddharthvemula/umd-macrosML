// Tests for App: moving between screens, the open day, the theme, and the one hall picker that
// drives both the photo screen and the menu screen.
// api.js is faked, so no backend runs.

import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, getHalls, getMeals, getMenu, getStreak, getSummary, getSummaryRange, logMeal, recognizePhoto } from './api.js'
import App from './App.jsx'
import { formatLongDay, todayOnCampus, addDays } from './dates.js'

vi.mock('./api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getHalls: vi.fn(),
  getMenu: vi.fn(),
  getMeals: vi.fn(),
  getSummary: vi.fn(),
  getSummaryRange: vi.fn(),
  getStreak: vi.fn(),
  logMeal: vi.fn(),
  recognizePhoto: vi.fn(),
}))

const BANANA = {
  name: 'Banana', recipe_id: '111*1', station: 'Fruit', meal: 'Breakfast',
  nutrition: { calories: 109.8, protein_g: 1.3, carbs_g: 28.2, fat_g: 0.4 },
}
const CRAB_SOUP = {
  name: 'Maryland Crab Soup', recipe_id: '222*1', station: 'Soup', meal: 'Lunch', nutrition: null,
}

describe('App', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    URL.createObjectURL = vi.fn(() => 'blob:fake-preview')
    URL.revokeObjectURL = vi.fn()
    window.localStorage.clear()
    window.localStorage.setItem('macros.photoNoticeAccepted', 'yes')
    getHalls.mockResolvedValue([
      { id: 'south_campus', name: 'South Campus' },
      { id: 'yahentamitsi', name: 'Yahentamitsi' },
    ])
    getMenu.mockImplementation(async (hall) => ({
      hall, date: '2026-10-15', items: hall === 'yahentamitsi' ? [CRAB_SOUP] : [BANANA],
    }))
    getSummary.mockResolvedValue({ date: '2026-10-15', calories: 0, protein_g: 0, carbs_g: 0, fat_g: 0, meal_count: 0 })
    getMeals.mockResolvedValue([])
    getSummaryRange.mockResolvedValue([])
    getStreak.mockResolvedValue({ days: 3 })
    recognizePhoto.mockResolvedValue({ hall: 'yahentamitsi', date: '2026-10-15', meal: null, guesses: [] })
  })

  it('switching the hall reloads the menu and sends later photos to the new hall', async () => {
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    expect(await screen.findByText('Banana')).toBeInTheDocument()

    await userEvent.selectOptions(screen.getByLabelText('Dining hall'), 'yahentamitsi')
    expect(await screen.findByText('Maryland Crab Soup')).toBeInTheDocument()
    expect(screen.queryByText('Banana')).not.toBeInTheDocument()

    await userEvent.upload(screen.getByLabelText(/plate photo/i), new File(['x'], 'plate.jpg', { type: 'image/jpeg' }))
    expect(recognizePhoto).toHaveBeenCalledWith(expect.any(File), 'yahentamitsi', '', undefined)
  })

  it('has a privacy section in the footer with this device\'s code', async () => {
    window.localStorage.setItem('macros.deviceId', 'abcd1234-0000-4000-8000-000000000000')
    render(<App />)

    await userEvent.click(screen.getByText('Privacy'))
    expect(screen.getByText(/only the app's developer can see them/i)).toBeVisible()
    expect(screen.getByText('abcd1234')).toBeInTheDocument()
  })

  it("shows the API's error when the halls can't load", async () => {
    getHalls.mockRejectedValue(new ApiError("Can't reach the server. Is the backend running?", null))
    render(<App />)

    expect(await screen.findByText(/Can't reach the server/)).toBeInTheDocument()
  })

  /**
   * Taps + and then one of its two choices.
   *
   * @param {RegExp} choice - e.g. /Snap a plate/
   */
  async function addFood(choice) {
    await userEvent.click(screen.getByRole('button', { name: 'Add food' }))
    await userEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: choice }))
  }

  it('opens on the diary, and + leads to the photo screen or the menu', async () => {
    render(<App />)
    expect(await screen.findByText('Nothing logged yet today.')).toBeVisible()
    expect(screen.getByText("Today's menu")).not.toBeVisible()

    await addFood(/Snap a plate/)
    expect(screen.getByText('Log from a photo')).toBeVisible()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

    await addFood(/Search the menu/)
    expect(screen.getByText("Today's menu")).toBeVisible()
    expect(screen.getByText('Log from a photo')).not.toBeVisible()
  })

  it('keeps a photo in progress when switching tabs', async () => {
    render(<App />)
    await screen.findByText("Today's menu")
    await addFood(/Snap a plate/)
    await userEvent.upload(screen.getByLabelText(/plate photo/i), new File(['x'], 'plate.jpg', { type: 'image/jpeg' }))

    await userEvent.click(screen.getByRole('button', { name: 'Diary' }))
    await addFood(/Snap a plate/)
    expect(screen.getByAltText('Your plate')).toBeVisible()
  })

  it('starts a photo on the past day that is open in the diary', async () => {
    const lastWeek = addDays(todayOnCampus(), -7)
    render(<App />)
    await screen.findByText("Today's menu")
    await userEvent.click(screen.getByRole('button', { name: 'Previous week' }))
    expect(screen.getByRole('heading', { name: formatLongDay(lastWeek) })).toBeInTheDocument()

    await addFood(/Snap a plate/)
    expect(screen.getByLabelText('Day')).toHaveValue(lastWeek)
  })

  it('updates the diary and the streak after a dish is logged from the menu', async () => {
    logMeal.mockResolvedValue({ id: 1, calories: 109.8 })
    render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Menu' }))
    await userEvent.click(await screen.findByText('Fruit'))
    expect(screen.getByText('3-day logging streak')).toBeInTheDocument()

    getStreak.mockResolvedValue({ days: 4 })
    await userEvent.click(screen.getByRole('button', { name: 'Log 1x' }))

    expect(await screen.findByText('4-day logging streak')).toBeInTheDocument()
    expect(getMeals).toHaveBeenCalledTimes(2)
  })

  it('is dark at first, and remembers light mode once chosen', async () => {
    const { unmount } = render(<App />)
    await userEvent.click(screen.getByRole('button', { name: 'Switch to light mode' }))
    expect(document.documentElement.dataset.theme).toBe('light')

    unmount()
    render(<App />)
    expect(screen.getByRole('button', { name: 'Switch to dark mode' })).toBeInTheDocument()
  })
})
