// Tests for the photo screen's plate helpers (plate.js). Pure functions, no rendering.

import { describe, expect, it } from 'vitest'
import { logButtonLabel, toPlateDish, updateDish } from './plate.js'

const TACOS = { recipe_id: '111*1', name: 'Beef Tacos', suggested_servings: 1.5, nutrition: { calories: 250.4 } }
const RICE = { recipe_id: '333*1', name: 'Spanish Rice', nutrition: { calories: 150 } }

describe('plate', () => {
  it("starts a guess unticked at CLIP's portion, and a searched dish ticked at 1x", () => {
    expect(toPlateDish(TACOS)).toMatchObject({ servings: 1.5, ticked: false, logged: false })
    expect(toPlateDish(RICE, true)).toMatchObject({ servings: 1, ticked: true, logged: false })
  })

  it('changes only the chosen dish, without editing the old list', () => {
    const plate = [toPlateDish(TACOS), toPlateDish(RICE)]
    const updated = updateDish(plate, '333*1', { servings: 2 })

    expect(updated.map((dish) => dish.servings)).toEqual([1.5, 2])
    expect(plate[1].servings).toBe(1)
  })

  it('labels the button with the count and the total calories for the chosen portions', () => {
    const tacos = toPlateDish(TACOS)
    const rice = toPlateDish(RICE)

    expect(logButtonLabel([])).toBe('Tick the dishes on your plate')
    expect(logButtonLabel([tacos])).toBe('Log 1 dish · 376 cal')
    expect(logButtonLabel([tacos, rice])).toBe('Log 2 dishes · 526 cal')
  })
})
