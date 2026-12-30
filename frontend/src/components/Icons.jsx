// The app's line icons, drawn by hand as SVG paths so there's no icon library to download.
// Every icon uses the text color around it (currentColor) and is hidden from screen readers:
// the button or label next to it already says what it means.

const PATHS = {
  bolt: <path d="M13 2 5 13.5h6L10 22l9-12.5h-6.2z" fill="currentColor" />,
  protein: <path d="M3 10v4M6 7v10M18 7v10M21 10v4M6 12h12" />,
  carbs: <path d="M4 13h16a8 8 0 0 1-16 0zM8 9c0-2 2-2 2-4M14 9c0-2 2-2 2-4" />,
  fat: <path d="M12 3c4 5 6 7.5 6 11a6 6 0 0 1-12 0c0-3.5 2-6 6-11z" />,
  diary: <path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3zM9 9h6M9 13h6" />,
  menu: <path d="M7 3v7a2 2 0 0 0 4 0V3M9 12v9M17 3c-2 1-3 4-3 8h3zM17 11v10" />,
  camera: <path d="M4 8h3l2-3h6l2 3h3v11H4zM15.5 13a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0z" />,
  search: <path d="M17.5 11a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0zM20 20l-4.2-4.2" />,
  plus: <path d="M12 5v14M5 12h14" />,
  trash: <path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10.5 11v5M13.5 11v5" />,
  back: <path d="m14.5 5-7 7 7 7" />,
  forward: <path d="m9.5 5 7 7-7 7" />,
  down: <path d="m6 9 6 6 6-6" />,
  flame: <path d="M13 2c.5 4 6 6.5 6 12a7 7 0 0 1-14 0c0-2.6 1.4-4.6 3-6 .2 1.6.8 2.6 2 3 .5-3.5.5-6 3-9z" fill="currentColor" />,
  sun: <path d="M16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.4 1.4M17.6 17.6 19 19M5 19l1.4-1.4M17.6 6.4 19 5" />,
  moon: <path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z" />,
}

/**
 * One icon.
 *
 * @param {{name: string, size?: number}} props - name: a key of PATHS. size: pixels (default 22).
 * @returns {JSX.Element}
 * @example <Icon name="camera" size={28} />
 */
export default function Icon({ name, size = 22 }) {
  return (
    <svg
      className="icon"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {PATHS[name]}
    </svg>
  )
}
