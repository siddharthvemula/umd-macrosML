// The day's totals against the goals: one big red calorie card, then a card each for protein,
// carbs and fat. Display only: DashboardView loads the summary and the goals.

import Icon from './Icons.jsx'
import Ring from './Ring.jsx'

const MACROS = [
  // Passing the protein goal is the aim, not a problem, so it gets no warning.
  { key: 'protein_g', label: 'Protein', tone: 'protein', overIsGood: true },
  { key: 'carbs_g', label: 'Carbs', tone: 'carbs' },
  { key: 'fat_g', label: 'Fat', tone: 'fat' },
]

/**
 * A day's calories and macros against the daily goals.
 *
 * @param {{summary: {calories: number, protein_g: number, carbs_g: number, fat_g: number},
 *   goals: {calories: number, protein_g: number, carbs_g: number, fat_g: number}}} props
 *   summary: the object from getSummary(). goals: from loadGoals().
 * @returns {JSX.Element}
 * @example <MacroTotals summary={{ calories: 1840.5, protein_g: 92.3, carbs_g: 210, fat_g: 61.2 }} goals={DEFAULT_GOALS} />
 *   // big card: "1,841 of 2,000 cal, 159 left"; small cards: "92/150g", "210/225g", "61/65g"
 */
export default function MacroTotals({ summary, goals }) {
  return (
    <>
      <CalorieCard calories={summary.calories} goal={goals.calories} />
      <div className="macro-cards">
        {MACROS.map(({ key, label, tone, overIsGood }) => (
          <MacroCard
            key={key}
            label={label}
            grams={summary[key]}
            goal={goals[key]}
            tone={tone}
            overIsGood={overIsGood}
          />
        ))}
      </div>
    </>
  )
}

/**
 * The big card: calories eaten, the goal, what's left, and the ring.
 *
 * @param {{calories: number, goal: number}} props
 * @returns {JSX.Element}
 * @example <CalorieCard calories={885} goal={2000} />  // "885 of 2,000 cal, 1,115 left"
 */
function CalorieCard({ calories, goal }) {
  const eaten = Math.round(calories)
  return (
    <div className="calorie-card" {...progressProps('Calories', eaten, goal, '')}>
      <div>
        <span className="calorie-value">{eaten.toLocaleString('en-US')}</span>
        <span className="calorie-goal">{`of ${goal.toLocaleString('en-US')} cal`}</span>
        <span className="calorie-left">{leftLabel(eaten, goal, '')}</span>
      </div>
      <Ring fraction={calories / goal} radius={50} stroke={8}>
        {/* A fork and knife, so the ring around it reads as a dinner plate. */}
        <Icon name="menu" size={36} />
      </Ring>
    </div>
  )
}

/**
 * One small card for a macro, with its ring.
 *
 * @param {{label: string, grams: number, goal: number, tone: string, overIsGood?: boolean}} props
 *   tone: which color and icon to use ("protein", "carbs" or "fat").
 *   overIsGood: shows "✓ 20g over" in the normal color instead of an amber warning.
 * @returns {JSX.Element}
 * @example <MacroCard label="Protein" grams={63.3} goal={150} tone="protein" />  // "63/150g", "87g left"
 */
function MacroCard({ label, grams, goal, tone, overIsGood = false }) {
  const eaten = Math.round(grams)
  const isWarning = eaten > goal && !overIsGood
  return (
    <div
      className={`macro-card macro-card--${tone}${isWarning ? ' macro-card--over' : ''}`}
      {...progressProps(label, eaten, goal, 'g')}
    >
      <span className="macro-amount">
        <span className="macro-value">{eaten}</span>
        <span className="macro-goal">{`/${goal}g`}</span>
      </span>
      <span className="macro-label">{label}</span>
      <Ring fraction={grams / goal} radius={30} stroke={5}>
        <Icon name={tone} size={20} />
      </Ring>
      <span className="macro-left">{leftLabel(eaten, goal, 'g', overIsGood)}</span>
    </div>
  )
}

/**
 * The attributes that tell screen readers "63g of 150g", since they can't see a ring.
 *
 * @param {string} label
 * @param {number} value
 * @param {number} goal
 * @param {string} unit - "" or "g".
 * @returns {object} Props to spread onto the card.
 */
function progressProps(label, value, goal, unit) {
  return {
    role: 'progressbar',
    'aria-label': label,
    'aria-valuemin': 0,
    'aria-valuemax': goal,
    'aria-valuenow': Math.min(value, goal),
    'aria-valuetext': `${value}${unit} of ${goal}${unit}`,
  }
}

/**
 * How much of a goal is left, or how far over it is. "Over" gets an icon and words, not just
 * a color change.
 *
 * @param {number} value
 * @param {number} goal
 * @param {string} unit
 * @param {boolean} [overIsGood] - A check mark instead of a warning sign.
 * @returns {string}
 * @example leftLabel(80, 65, 'g')  // -> '⚠ 15g over'
 */
function leftLabel(value, goal, unit, overIsGood = false) {
  const difference = Math.abs(goal - value).toLocaleString('en-US')
  return value > goal ? `${overIsGood ? '✓' : '⚠'} ${difference}${unit} over` : `${difference}${unit} left`
}
