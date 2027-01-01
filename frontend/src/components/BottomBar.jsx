// The bar at the bottom of the screen: Diary and Menu tabs, and the gold + button that opens
// the "add food" choices. Display only: App owns which screen is showing.

import Icon from './Icons.jsx'

const TABS = [
  { id: 'diary', label: 'Diary' },
  { id: 'menu', label: 'Menu' },
]

/**
 * The tabs and the + button.
 *
 * @param {{screen: string, onChange: (screen: string) => void, onAdd: () => void}} props
 *   screen: "diary", "menu" or "photo" (the photo screen has no tab; + opens it).
 * @returns {JSX.Element}
 * @example <BottomBar screen="diary" onChange={setScreen} onAdd={() => setAdding(true)} />
 */
export default function BottomBar({ screen, onChange, onAdd }) {
  return (
    <nav className="bottom-bar" aria-label="Main">
      <div className="tabs">
        {TABS.map(({ id, label }) => (
          <button
            key={id}
            type="button"
            className="tab"
            aria-current={screen === id ? 'page' : undefined}
            onClick={() => onChange(id)}
          >
            <Icon name={id} />
            {label}
          </button>
        ))}
      </div>
      <button type="button" className="add-button" aria-label="Add food" onClick={onAdd}>
        <Icon name="plus" size={30} />
      </button>
    </nav>
  )
}
