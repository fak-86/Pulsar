// Keep an existing light/dark choice on this origin across the application rename.
function preferredTheme() {
  const key = 'pulsar-theme'
  const saved = localStorage.getItem(key)
  if (saved === 'dark' || saved === 'light') return saved
  const previous = Object.keys(localStorage).filter((name) => name.endsWith('-theme'))
  if (previous.length === 1) {
    const theme = localStorage.getItem(previous[0])
    if (theme === 'dark' || theme === 'light') {
      localStorage.setItem(key, theme)
      return theme
    }
  }
  return matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}
document.documentElement.dataset.theme = preferredTheme()
