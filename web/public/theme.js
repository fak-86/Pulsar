document.documentElement.dataset.theme =
  localStorage.getItem('pulsar-theme') ||
  (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
