// The progress ring used everywhere: the big calorie ring, the three macro rings, and the
// small ring around each day in the week strip. Drawn with plain SVG, no chart library.
// Display only: colors come from CSS (--ring and --ring-track), so each place can pick its own.

/**
 * A ring that fills clockwise from the top.
 *
 * How the fill works: the colored circle's outline is drawn as one dash as long as the whole
 * circle (strokeDasharray), then shifted back (strokeDashoffset) by the part not reached yet.
 * At 40% of the goal, 60% of the outline is shifted out of view.
 *
 * @param {{fraction: number, radius: number, stroke: number, empty?: boolean, children?: React.ReactNode}} props
 *   fraction: 0 to 1; past 1 it stays a full ring. radius, stroke: sizes in SVG units (the
 *   ring scales to fit its box). empty: draws the track dashed, for a day with nothing logged.
 *   children: shown in the middle.
 * @returns {JSX.Element}
 * @example <Ring fraction={0.4} radius={30} stroke={7}>63g</Ring>
 */
export default function Ring({ fraction, radius, stroke, empty = false, children }) {
  const circumference = 2 * Math.PI * radius
  const center = radius + stroke / 2
  const circle = { cx: center, cy: center, r: radius, strokeWidth: stroke }

  return (
    <span className="ring">
      <svg viewBox={`0 0 ${center * 2} ${center * 2}`} aria-hidden="true">
        <circle className={empty ? 'ring-track ring-track--empty' : 'ring-track'} {...circle} />
        {/* Not drawn at 0: a round line end would still show as a dot. */}
        {fraction > 0 && (
          <circle
            className="ring-fill"
            {...circle}
            // The CSS animation starts from this: a fully hidden ring that then fills up.
            style={{ '--circumference': circumference }}
            strokeDasharray={circumference}
            strokeDashoffset={circumference * (1 - Math.min(fraction, 1))}
          />
        )}
      </svg>
      <span className="ring-center">{children}</span>
    </span>
  )
}
