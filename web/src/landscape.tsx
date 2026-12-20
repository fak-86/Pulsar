// Deterministic contours keep the cover sharp and theme-aware at any display size.
function line(row: number) {
  const points = []
  for (let x = -10; x <= 910; x += 3) {
    const curve =
      80 * Math.sin(x / 150 - 1.6 + row / 60) +
      39 * Math.sin(x / 96 - 2.2 + row / 42) +
      15 * Math.cos(x / 47 + row / 39) +
      8 * Math.sin(x / 39 + row / 25)
    const y = 165 + row * 2.25 + curve * Math.min(1, x / 590)
    points.push(x + ',' + y.toFixed(1))
  }
  return 'M' + points.join(' ')
}

const contours = Array.from({ length: 76 }, (_, i) => line(i))
export function Landscape() {
  return (
    <svg className="landscape" viewBox="0 0 900 240" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id="ink">
          <stop offset="0.23" stopColor="currentColor" stopOpacity="0" />
          <stop offset="0.63" stopColor="currentColor" stopOpacity=".62" />
          <stop offset="1" stopColor="currentColor" />
        </linearGradient>
        <pattern id="dots" x="0" y="0" width="13" height="13" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r="0.85" fill="currentColor" />
        </pattern>
        <linearGradient id="fade">
          <stop offset=".25" stopColor="white" stopOpacity="0" />
          <stop offset="1" stopColor="white" stopOpacity=".38" />
        </linearGradient>
        <mask id="grid">
          <path d="M0 0H900V240H0Z" fill="url(#fade)" />
        </mask>
      </defs>
      <path d="M0 0H900V240H0Z" mask="url(#grid)" fill="url(#dots)" />
      <g fill="none" stroke="url(#ink)" strokeWidth=".85">
        {contours.map((d, i) => (
          <path key={i} d={d} />
        ))}
      </g>
    </svg>
  )
}
