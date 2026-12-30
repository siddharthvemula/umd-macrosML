// Tests for the week strip: which days it shows, what tapping does, and that the future is off limits.
// api.js is faked, so no backend runs.

import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, getSummaryRange } from '../api.js'
import { weekOf } from '../dates.js'
import WeekStrip from './WeekStrip.jsx'

vi.mock('../api.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getSummaryRange: vi.fn(),
}))

const TODAY = '2026-12-30' // a Wednesday

/**
 * Renders the strip and returns the fake onSelect.
 *
 * @param {string} day - The open day.
 * @returns {import('vitest').Mock}
 */
function renderStrip(day) {
  const onSelect = vi.fn()
  render(<WeekStrip day={day} today={TODAY} calorieGoal={2000} refreshKey={0} onSelect={onSelect} />)
  return onSelect
}

describe('WeekStrip', () => {
  beforeEach(() => {
    vi.resetAllMocks()
    // 1000 calories on the 28th, nothing on any other day.
    getSummaryRange.mockImplementation(async (start) =>
      weekOf(start).map((date) => ({
        date, calories: date === '2026-12-28' ? 1000 : 0, meal_count: date === '2026-12-28' ? 2 : 0,
      })))
  })

  it('asks for the whole week at once and says what was eaten each day', async () => {
    renderStrip(TODAY)

    expect(await screen.findByRole('button', { name: 'Monday, Dec 28, 1000 calories' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tuesday, Dec 29, nothing logged' })).toBeInTheDocument()
    expect(getSummaryRange).toHaveBeenCalledTimes(1)
    expect(getSummaryRange).toHaveBeenCalledWith('2026-12-27', '2027-01-02')
  })

  it('opens the day that is tapped, and marks the open one', async () => {
    const onSelect = renderStrip(TODAY)

    await userEvent.click(await screen.findByRole('button', { name: /Monday, Dec 28/ }))
    expect(onSelect).toHaveBeenCalledWith('2026-12-28')
    expect(screen.getByRole('button', { name: /Wednesday, Dec 30/ })).toHaveAttribute('aria-current', 'date')
  })

  it("can't open a day that hasn't happened", async () => {
    renderStrip(TODAY)
    expect(screen.getByRole('button', { name: 'Thursday, Dec 31' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Next week' })).toBeDisabled()
  })

  it('moves a week with the arrows, stopping at today', async () => {
    const onSelect = renderStrip('2026-12-25') // a Friday; a week later is after today

    await userEvent.click(screen.getByRole('button', { name: 'Previous week' }))
    expect(onSelect).toHaveBeenLastCalledWith('2026-12-18')
    await userEvent.click(screen.getByRole('button', { name: 'Next week' }))
    expect(onSelect).toHaveBeenLastCalledWith(TODAY)
  })

  it('jumps to a date picked in the calendar, and ignores a cleared one', () => {
    const onSelect = renderStrip(TODAY)
    fireEvent.change(screen.getByLabelText('Pick a date'), { target: { value: '' } })
    expect(onSelect).not.toHaveBeenCalled()
    fireEvent.change(screen.getByLabelText('Pick a date'), { target: { value: '2026-11-04' } })
    expect(onSelect).toHaveBeenCalledWith('2026-11-04')
  })

  it("still lets you pick days when the totals can't load", async () => {
    getSummaryRange.mockRejectedValue(new ApiError('Server error.', 500))
    const onSelect = renderStrip(TODAY)
    await userEvent.click(screen.getByRole('button', { name: 'Monday, Dec 28' }))
    expect(onSelect).toHaveBeenCalledWith('2026-12-28')
  })
})
