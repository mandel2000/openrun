import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter/wght.css'
import '@fontsource-variable/inter-tight/wght.css'
import './index.css'
import App from './App.tsx'

try {
  const theme = localStorage.getItem('theme')
  if (theme === 'light' || theme === 'dark') document.documentElement.setAttribute('data-theme', theme)
} catch {
  /* storage unavailable: follow the system theme */
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// The service worker (public/sw.js) handles push notifications and the offline copy. Only in the
// built app: with the dev server it would keep files that change.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/sw.js').catch(() => {}) })
}
// A page opened before a deploy may ask for files of the old build that no longer exist: load the new one.
window.addEventListener('vite:preloadError', (e) => {
  try {
    const last = +(sessionStorage.getItem('reloaded') ?? 0)
    if (Date.now() - last < 60_000 || !navigator.onLine) return
    sessionStorage.setItem('reloaded', String(Date.now()))
    e.preventDefault()
    window.location.reload()
  } catch { /* storage unavailable: show the error */ }
})
