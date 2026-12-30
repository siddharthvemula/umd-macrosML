// The sun/moon button in the header that switches between dark and light mode.

import { useState } from 'react'
import { applyTheme, loadTheme } from '../theme.js'
import Icon from './Icons.jsx'

/**
 * A button that flips the theme and remembers the choice.
 *
 * @returns {JSX.Element}
 * @example <ThemeToggle />
 */
export default function ThemeToggle() {
  const [theme, setTheme] = useState(loadTheme)
  const otherTheme = theme === 'dark' ? 'light' : 'dark'

  function switchTheme() {
    applyTheme(otherTheme)
    setTheme(otherTheme)
  }

  return (
    <button type="button" className="icon-button theme-toggle" aria-label={`Switch to ${otherTheme} mode`} onClick={switchTheme}>
      <Icon name={theme === 'dark' ? 'sun' : 'moon'} size={20} />
    </button>
  )
}
