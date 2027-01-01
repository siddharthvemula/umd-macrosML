// Gray placeholder shapes shown while data loads ("loading skeletons"). They have the same
// layout as the real content, so the page doesn't jump when it arrives. Shared by the
// dashboard, the menu and the photo screen.

/**
 * Placeholder calorie card and macro cards while a day's totals load.
 *
 * @returns {JSX.Element}
 * @example {!day && <TotalsSkeleton />}
 */
export function TotalsSkeleton() {
  return (
    <div aria-hidden="true">
      <span className="skeleton skeleton--calories" />
      <div className="macro-cards">
        {[0, 1, 2].map((index) => (
          <span key={index} className="skeleton skeleton--macro" />
        ))}
      </div>
    </div>
  )
}

/**
 * Placeholder rows for a list of dishes while it loads.
 *
 * @param {{count?: number}} props - How many rows to draw (default 4).
 * @returns {JSX.Element}
 * @example {!menu && <RowsSkeleton count={6} />}
 */
export function RowsSkeleton({ count = 4 }) {
  return (
    <ul className="dish-list" aria-hidden="true">
      {Array.from({ length: count }, (_, index) => (
        <li key={index} className="skeleton-row">
          <span className="skeleton skeleton--title" />
          <span className="skeleton skeleton--text" />
        </li>
      ))}
    </ul>
  )
}
