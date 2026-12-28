import { StrictMode, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

declare global {
  interface Window {
    __neoAppMounted?: () => void
  }
}

function MountedApp() {
  useEffect(() => {
    window.__neoAppMounted?.()
  }, [])

  return <App />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <MountedApp />
  </StrictMode>,
)
