// Tests for shrink.js. The test browser (jsdom) can't draw images, so the real shrinking is
// checked by hand in Chromium; these cover the size math and the "send the original" cases.

import { afterEach, describe, expect, it, vi } from 'vitest'
import { shrinkPhoto, shrunkSize } from './shrink.js'

afterEach(() => vi.unstubAllGlobals())

describe('shrunkSize', () => {
  it('makes the longer side 1600 and keeps the shape', () => {
    expect(shrunkSize(4000, 3000)).toEqual({ width: 1600, height: 1200 })
    expect(shrunkSize(3000, 4000)).toEqual({ width: 1200, height: 1600 })
  })

  it('leaves a small photo alone', () => {
    expect(shrunkSize(1600, 900)).toBeNull()
  })
})

describe('shrinkPhoto', () => {
  const photo = new File(['x'], 'plate.jpg', { type: 'image/jpeg' })

  it('sends the original when the browser cannot read the file', async () => {
    vi.stubGlobal('createImageBitmap', vi.fn().mockRejectedValue(new Error('not an image')))
    expect(await shrinkPhoto(photo)).toBe(photo)
  })

  it('sends the original when it is already small', async () => {
    vi.stubGlobal('createImageBitmap', vi.fn().mockResolvedValue({ width: 800, height: 600 }))
    expect(await shrinkPhoto(photo)).toBe(photo)
  })
})
