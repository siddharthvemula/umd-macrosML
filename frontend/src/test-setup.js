// Runs before every Vitest test file. Adds DOM matchers like toBeInTheDocument() and
// clears rendered components and mocks between tests so tests can't affect each other.

import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, vi } from 'vitest'

// jsdom doesn't implement these two browser features, so give it the smallest stand-ins.
window.scrollTo = () => {}
HTMLDialogElement.prototype.showModal = function showModal() {
  this.open = true
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
