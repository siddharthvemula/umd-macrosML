// Dark or light mode. Dark is the default; the student's choice is kept in localStorage.
// The theme is a data-theme attribute on <html>, which index.css reads to swap its colors.
// index.html sets it once before the page is drawn, so light mode never flashes dark first.

const THEME_KEY = 'macros.theme'

/**
 * Reads the saved theme. Anything but "light" (including blocked storage) means dark.
 *
 * @returns {'dark'|'light'}
 * @example loadTheme()  // -> 'dark' on a first visit
 */
export function loadTheme() {
  try {
    return window.localStorage.getItem(THEME_KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

/**
 * Switches the page to a theme and remembers it.
 *
 * @param {'dark'|'light'} theme
 * @example applyTheme('light')
 */
export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme
  try {
    window.localStorage.setItem(THEME_KEY, theme)
  } catch {
    // Blocked storage: the theme still changes until the page is reloaded.
  }
}
