// Tests for the diary (DashboardView + WeekStrip + MacroTotals + GoalsForm + LoggedMealsList).
// api.js is faked, so we control what "the server" answers and check what we sent it.

import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, deleteMeal, getMeals, getSummary, getSummaryRange } from '../api.js'
import DashboardView from './DashboardView.jsx'

vi.mock('../api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getSummary: vi.fn(),
  getMeals: vi.fn(),
  getSummaryRange: vi.fn(),
  deleteMeal: vi.fn(),
}))

const TODAY = '2026-10-13' // a Tuesday

const BANANA_LOG = { id: 1, name: 'Banana', servings: 2, calories: 219.6, protein_g: 2.6, carbs_g: 56.4, fat_g: 0.8 }
const EGGS_LOG = { id: 2, name: 'Scrambled Eggs', servings: 1, calories: 180.2, protein_g: 12.4, carbs_g: 1.9, fat_g: 13.1 }

/**
 * Builds a summary like the API's /summary from a list of logs.
 *
 * @param {object[]} logs
 * @returns {object} e.g. { calories: 399.8, protein_g: 15, ..., meal_count: 2 }
 */
function summaryOf(logs) {
  const total = (key) => logs.reduce((sum, log) => sum + log[key], 0)
  return {
    date: '2026-10-13', calories: total('calories'), protein_g: total('protein_g'),
    carbs_g: total('carbs_g'), fat_g: total('fat_g'), meal_count: logs.length,
  }
}

/**
 * Makes the fake API answer as if these dishes were logged today.
 *
 * @param {object[]} logs
 */
function serverHas(logs) {
  getSummary.mockResolvedValue(summaryOf(logs))
  getMeals.mockResolvedValue(logs)
}

/**
 * The diary open on today, with any props replaced.
 *
 * @param {object} [props] - e.g. { refreshKey: 1 } or { day: '2026-10-12' }.
 * @returns {JSX.Element}
 */
function diary(props) {
  return <DashboardView day={TODAY} today={TODAY} refreshKey={0} onSelectDay={() => {}} {...props} />
}

describe('DashboardView', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    // Goals live in localStorage, so start every test from the defaults.
    window.localStorage.clear()
    getSummaryRange.mockResolvedValue([])
  })

  it("shows today's totals, rounded, and each logged dish", async () => {
    serverHas([BANANA_LOG, EGGS_LOG])
    render(diary())

    expect(await screen.findByText('400')).toBeInTheDocument() // 219.6 + 180.2 calories
    expect(screen.getByRole('progressbar', { name: 'Protein' })).toHaveAttribute('aria-valuetext', '15g of 150g') // 2.6 + 12.4
    expect(screen.getByText('Banana')).toBeInTheDocument()
    expect(screen.getByText('2x · 3g protein')).toBeInTheDocument()
    expect(screen.getByText('220 cal')).toBeInTheDocument()
    expect(screen.getByText('Scrambled Eggs')).toBeInTheDocument()
  })

  it('shows zeros and a friendly message on a day with nothing logged', async () => {
    serverHas([])
    render(diary())

    expect(await screen.findByText('Nothing logged yet today.')).toBeInTheDocument()
    expect(screen.getAllByText('0')).toHaveLength(4) // calories, protein, carbs, fat
  })

  it("shows the error when the server can't be reached", async () => {
    getSummary.mockRejectedValue(new ApiError("Can't reach the server. Is the backend running?", null))
    getMeals.mockResolvedValue([])
    render(diary())

    expect(await screen.findByText("Can't reach the server. Is the backend running?")).toBeInTheDocument()
  })

  it('reloads when refreshKey changes (a dish was logged on the menu)', async () => {
    serverHas([BANANA_LOG])
    const { rerender } = render(diary())
    await screen.findByText('Banana')

    serverHas([BANANA_LOG, EGGS_LOG])
    rerender(diary({ refreshKey: 1 }))

    expect(await screen.findByText('Scrambled Eggs')).toBeInTheDocument()
    expect(getMeals).toHaveBeenCalledTimes(2)
  })

  it('deletes a dish and shows the totals the server recalculated', async () => {
    serverHas([BANANA_LOG, EGGS_LOG])
    deleteMeal.mockResolvedValue(null)
    render(diary())
    await screen.findByText('Banana')

    serverHas([EGGS_LOG]) // what the server returns after the delete
    await userEvent.click(screen.getByRole('button', { name: 'Delete Banana' }))

    expect(deleteMeal).toHaveBeenCalledWith(1)
    expect(await screen.findByText('180')).toBeInTheDocument()
    expect(screen.queryByText('Banana')).not.toBeInTheDocument()
  })

  it('disables the Delete button while the request is in flight, so a double-click deletes once', async () => {
    serverHas([BANANA_LOG])
    // A promise we resolve by hand, to freeze the request "in flight".
    let finishRequest
    deleteMeal.mockReturnValue(new Promise((resolve) => (finishRequest = resolve)))
    render(diary())
    const deleteButton = await screen.findByRole('button', { name: 'Delete Banana' })

    await userEvent.click(deleteButton)
    expect(deleteButton).toBeDisabled()
    await userEvent.click(deleteButton)

    serverHas([])
    finishRequest(null)
    expect(await screen.findByText('Nothing logged yet today.')).toBeInTheDocument()
    expect(deleteMeal).toHaveBeenCalledTimes(1)
  })

  it("keeps the dish and explains why when a delete fails", async () => {
    serverHas([BANANA_LOG])
    deleteMeal.mockRejectedValue(new ApiError('Meal log 1 not found.', 404))
    render(diary())

    await userEvent.click(await screen.findByRole('button', { name: 'Delete Banana' }))

    expect(await screen.findByText("Couldn't delete Banana: Meal log 1 not found.")).toBeInTheDocument()
    expect(screen.getByText('Banana')).toBeInTheDocument()
  })

  it('fills each ring toward its default goal and says how much is left', async () => {
    serverHas([BANANA_LOG, EGGS_LOG])
    render(diary())

    const calories = await screen.findByRole('progressbar', { name: 'Calories' })
    expect(calories).toHaveAttribute('aria-valuetext', '400 of 2000')
    expect(screen.getByText('1,600 left')).toBeInTheDocument()
    expect(screen.getByText('135g left')).toBeInTheDocument() // 150g protein goal - 15g
  })

  it('says how far over a goal the day is', async () => {
    serverHas([{ ...BANANA_LOG, fat_g: 80 }])
    render(diary())

    expect(await screen.findByText('⚠ 15g over')).toBeInTheDocument() // 80g of a 65g goal
  })

  it('treats extra protein as a win, not a warning', async () => {
    serverHas([{ ...BANANA_LOG, protein_g: 170 }])
    render(diary())

    expect(await screen.findByText('✓ 20g over')).toBeInTheDocument()
  })

  it('saves edited goals, uses them in the rings, and remembers them', async () => {
    serverHas([BANANA_LOG])
    const { unmount } = render(diary())
    await screen.findByText('Banana')

    await userEvent.click(screen.getByRole('button', { name: 'Edit goals' }))
    const caloriesBox = screen.getByRole('spinbutton', { name: 'Calories' })
    await userEvent.clear(caloriesBox)
    await userEvent.type(caloriesBox, '2500')
    await userEvent.click(screen.getByRole('button', { name: 'Save goals' }))

    expect(screen.getByRole('progressbar', { name: 'Calories' })).toHaveAttribute('aria-valuetext', '220 of 2500')
    unmount()
    render(diary())
    expect(await screen.findByText('of 2,500 cal')).toBeInTheDocument()
  })

  it('keeps the old goal when a box is left empty', async () => {
    serverHas([])
    render(diary())
    await screen.findByText('Nothing logged yet today.')

    await userEvent.click(screen.getByRole('button', { name: 'Edit goals' }))
    await userEvent.clear(screen.getByRole('spinbutton', { name: 'Protein (g)' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save goals' }))

    expect(screen.getByText('/150g')).toBeInTheDocument()
  })

  it('shows loading placeholders until the day arrives', async () => {
    serverHas([BANANA_LOG])
    render(diary())

    expect(screen.getByText('Loading your meals…')).toBeInTheDocument()
    await screen.findByText('Banana')
    expect(screen.queryByText('Loading your meals…')).not.toBeInTheDocument()
  })

  it('shows a past day from the server under its own date, with a way back', async () => {
    serverHas([EGGS_LOG])
    const onSelectDay = vi.fn()
    render(diary({ day: '2026-10-05', onSelectDay }))

    expect(await screen.findByText('Scrambled Eggs')).toBeInTheDocument()
    expect(getSummary).toHaveBeenCalledWith('2026-10-05')
    expect(getMeals).toHaveBeenCalledWith('2026-10-05')
    expect(screen.getByRole('heading', { name: 'Monday, Oct 5' })).toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Back to today' }))
    expect(onSelectDay).toHaveBeenCalledWith(TODAY)
  })

  it('lets the server decide what today is, by sending no date', async () => {
    serverHas([])
    render(diary())
    await screen.findByText('Nothing logged yet today.')
    expect(getSummary).toHaveBeenCalledWith(undefined)
  })

  it("never shows the old day's numbers under the new day's date", async () => {
    serverHas([BANANA_LOG])
    const { rerender } = render(diary())
    await screen.findByText('Banana')

    getSummary.mockReturnValue(new Promise(() => {})) // the past day never answers
    rerender(diary({ day: '2026-10-05' }))

    expect(screen.queryByText('Banana')).not.toBeInTheDocument()
    expect(screen.getByText('Loading your meals…')).toBeInTheDocument()
  })

  it('ignores a slow answer for a day the student already left', async () => {
    let answerOldDay
    getSummary.mockImplementation((date) =>
      date === '2026-10-05' ? new Promise((resolve) => (answerOldDay = resolve)) : Promise.resolve(summaryOf([EGGS_LOG])))
    getMeals.mockImplementation(async (date) => (date === '2026-10-05' ? [BANANA_LOG] : [EGGS_LOG]))
    const { rerender } = render(diary({ day: '2026-10-05' }))
    rerender(diary())
    await screen.findByText('Scrambled Eggs')

    await act(async () => answerOldDay(summaryOf([BANANA_LOG])))
    expect(screen.getByText('Scrambled Eggs')).toBeInTheDocument()
  })

  describe('protein goal', () => {
    const CHICKEN_LOG = { ...EGGS_LOG, id: 3, name: 'Chicken', protein_g: 160 }

    it('celebrates when a new log passes the goal, once a day', async () => {
      const onProteinGoal = vi.fn()
      serverHas([EGGS_LOG])
      const { rerender } = render(diary({ onProteinGoal }))
      await screen.findByText('Scrambled Eggs')

      serverHas([EGGS_LOG, CHICKEN_LOG])
      rerender(diary({ onProteinGoal, refreshKey: 1 }))
      await screen.findByText('Chicken')
      expect(onProteinGoal).toHaveBeenCalledTimes(1)

      // Deleting the chicken and logging it again must not celebrate a second time.
      serverHas([EGGS_LOG])
      rerender(diary({ onProteinGoal, refreshKey: 2 }))
      await waitFor(() => expect(screen.queryByText('Chicken')).not.toBeInTheDocument())
      serverHas([EGGS_LOG, CHICKEN_LOG])
      rerender(diary({ onProteinGoal, refreshKey: 3 }))
      await screen.findByText('Chicken')
      expect(onProteinGoal).toHaveBeenCalledTimes(1)
    })

    it('stays quiet when the page opens on a day that already met the goal', async () => {
      const onProteinGoal = vi.fn()
      serverHas([CHICKEN_LOG])
      render(diary({ onProteinGoal }))
      await screen.findByText('Chicken')
      expect(onProteinGoal).not.toHaveBeenCalled()
    })
  })
})
