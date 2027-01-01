// Tests for dates.js: campus "today", day and week labels, and moving between days.

import { describe, expect, it } from 'vitest'
import { addDays, formatDay, formatLongDay, todayOnCampus, weekLabel, weekOf } from './dates.js'

describe('todayOnCampus', () => {
  it('uses Eastern time, so late evening in Maryland is still that day', () => {
    // 03:30 UTC on Nov 11 is 10:30pm on Nov 10 in Maryland.
    expect(todayOnCampus(new Date('2026-11-11T03:30:00Z'))).toBe('2026-11-10')
  })

  it('returns the YYYY-MM-DD form the date input and the API use', () => {
    expect(todayOnCampus(new Date('2026-11-10T17:00:00Z'))).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  })
})

describe('formatDay', () => {
  it('turns an ISO date into a short label', () => {
    expect(formatDay('2026-11-03')).toBe('Nov 3')
  })
})

describe('moving between days', () => {
  it('crosses month and year ends', () => {
    expect(addDays('2026-10-31', 1)).toBe('2026-11-01')
    expect(addDays('2027-01-01', -1)).toBe('2026-12-31')
  })

  it('does not skip or repeat a day when the clocks change (Nov 1, 2026)', () => {
    expect(addDays('2026-10-31', 2)).toBe('2026-11-02')
    expect(addDays('2026-11-02', -1)).toBe('2026-11-01')
  })

  it('gives the Sunday-to-Saturday week around a date, including when it is the Sunday', () => {
    const week = ['2026-11-01', '2026-11-02', '2026-11-03', '2026-11-04', '2026-11-05', '2026-11-06', '2026-11-07']
    expect(weekOf('2026-11-04')).toEqual(week)
    expect(weekOf('2026-11-01')).toEqual(week)
    expect(weekOf('2026-11-07')).toEqual(week)
  })
})

describe('labels', () => {
  it('names the current week, a past week, and a week from another year', () => {
    expect(weekLabel(weekOf('2026-12-30'), '2026-12-30')).toBe('This week')
    expect(weekLabel(weekOf('2026-11-03'), '2026-12-30')).toBe('Nov 1 – Nov 7')
    expect(weekLabel(weekOf('2025-11-03'), '2026-12-30')).toBe('Nov 2 – Nov 8, 2025')
  })

  it('writes a full day for headings', () => {
    expect(formatLongDay('2026-11-02')).toBe('Monday, Nov 2')
  })
})
