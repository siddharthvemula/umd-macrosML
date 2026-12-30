// The app's root component: the header (logo, streak, theme switch), the three screens (diary,
// menu, photo), and the bottom bar that moves between them. It connects them: a new log
// makes the diary reload, and the menu and photo screens follow the one hall picker.

import { useCallback, useEffect, useState } from 'react'
import { getHalls } from './api.js'
import AddSheet from './components/AddSheet.jsx'
import BottomBar from './components/BottomBar.jsx'
import Celebration from './components/Celebration.jsx'
import DashboardView from './components/DashboardView.jsx'
import HallPicker from './components/HallPicker.jsx'
import MenuView from './components/MenuView.jsx'
import PhotoLogView from './components/PhotoLogView.jsx'
import { PrivacyDetails } from './components/PrivacyNotice.jsx'
import StreakBadge from './components/StreakBadge.jsx'
import ThemeToggle from './components/ThemeToggle.jsx'
import { useToday } from './useToday.js'

/**
 * Top-level layout of the page.
 *
 * @returns {JSX.Element}
 */
export default function App() {
  // "diary", "menu" or "photo".
  const [screen, setScreen] = useState('diary')
  const today = useToday()
  // A past day picked in the diary, or null for today. Storing null (not today's date) means
  // the diary moves on by itself when a new day starts.
  const [pastDay, setPastDay] = useState(null)
  const day = pastDay ?? today
  // The day the photo screen starts on: undefined for today.
  const [photoDay, setPhotoDay] = useState(undefined)
  const [adding, setAdding] = useState(false)
  const [celebrating, setCelebrating] = useState(false)
  // Goes up by 1 after every successful log. The diary reloads when it changes, so the
  // screens stay in sync without sharing all their data.
  const [logCount, setLogCount] = useState(0)
  const [deleteCount, setDeleteCount] = useState(0)
  const [halls, setHalls] = useState([])
  const [hallId, setHallId] = useState(null)
  const [hallsError, setHallsError] = useState(null)

  // Load the hall list once, when the page first appears, and pick the first hall.
  useEffect(() => {
    getHalls()
      .then((loadedHalls) => {
        setHalls(loadedHalls)
        setHallId(loadedHalls[0]?.id ?? null)
      })
      .catch((err) => setHallsError(err.message))
  }, [])

  const handleLogged = () => setLogCount((count) => count + 1)
  // useCallback keeps the same function between renders, so Celebration's timer isn't
  // restarted by an unrelated re-render.
  const endCelebration = useCallback(() => setCelebrating(false), [])

  /**
   * Shows a screen from its top, and closes the add sheet if it was open.
   *
   * @param {'diary'|'menu'|'photo'} newScreen
   */
  function showScreen(newScreen) {
    setScreen(newScreen)
    setAdding(false)
    window.scrollTo(0, 0)
  }

  /**
   * Opens the photo screen for the day that's open in the diary.
   */
  function openPhoto() {
    setPhotoDay(pastDay ?? undefined)
    showScreen('photo')
  }

  return (
    <>
      <header className="app-header">
        <img className="app-logo" src="/favicon.svg" alt="" width="36" height="36" />
        <h1 className="app-title">UMD Macros</h1>
        <StreakBadge refreshKey={`${logCount}-${deleteCount}`} />
        <ThemeToggle />
      </header>

      <main className="app">
        {/* All three screens stay loaded and only the open one is visible, so switching tabs
            doesn't lose a photo in progress or reload the menu. */}
        <div hidden={screen !== 'diary'}>
          <DashboardView
            day={day}
            today={today}
            refreshKey={logCount}
            onSelectDay={(newDay) => setPastDay(newDay === today ? null : newDay)}
            onDeleted={() => setDeleteCount((count) => count + 1)}
            onProteinGoal={() => setCelebrating(true)}
          />
        </div>

        {screen !== 'diary' && hallId && <HallPicker halls={halls} hallId={hallId} onChange={setHallId} />}
        {hallsError && <p className="notice notice--error">{hallsError}</p>}
        {screen !== 'diary' && !hallsError && !hallId && <p className="notice">Loading halls…</p>}
        {hallId && (
          <>
            {/* A new key makes React start these screens fresh when the hall (or the photo's
                day) changes, so no menu, photo or guesses from the old one are left over. */}
            <div hidden={screen !== 'photo'}>
              <PhotoLogView
                key={`photo-${hallId}-${photoDay}`}
                hallId={hallId}
                startDay={photoDay}
                onLogged={handleLogged}
              />
            </div>
            <div hidden={screen !== 'menu'}>
              <MenuView key={`menu-${hallId}`} hallId={hallId} onLogged={handleLogged} />
            </div>
          </>
        )}

        <footer className="app-footer">
          {/* <details> is a built-in show/hide box: no state or JavaScript needed. */}
          <details>
            <summary>Privacy</summary>
            <PrivacyDetails />
          </details>
        </footer>
      </main>

      <BottomBar screen={screen} onChange={showScreen} onAdd={() => setAdding(true)} />
      {adding && (
        <AddSheet
          day={day}
          today={today}
          onPhoto={openPhoto}
          onMenu={() => showScreen('menu')}
          onClose={() => setAdding(false)}
        />
      )}
      {celebrating && <Celebration onDone={endCelebration} />}
    </>
  )
}
