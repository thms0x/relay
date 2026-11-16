import { Sparkles } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useEffect, useRef } from 'react'

export function Layout() {
  const { pathname } = useLocation()
  const main = useRef<HTMLElement>(null)
  useEffect(() => {
    window.scrollTo(0, 0)
    main.current?.focus()
  }, [pathname])
  return (
    <div className="app-shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <header className="app-header">
        <Link to="/investigations" className="brand" aria-label="SentinelOps Lite home">
          <img src="/favicon.svg" width="31" height="31" alt="" />
          <span>SentinelOps</span>
          <span className="lite-badge">Lite</span>
        </Link>
        <nav aria-label="Main navigation">
          <NavLink to="/alerts" className="nav-link">
            Alerts
          </NavLink>
          <NavLink to="/investigations" className="nav-link">
            Investigations
          </NavLink>
        </nav>
        <div className="header-note">
          <Sparkles size={14} />
          <span>Clarity for your on-call.</span>
        </div>
      </header>
      <main id="main" ref={main} tabIndex={-1}>
        <Outlet />
      </main>
      <footer className="app-footer">
        <span>
          <span className="footer-mark" />
          SentinelOps Lite
        </span>
        <span>AI-powered investigations. Evidence-led answers.</span>
        <span>All timestamps in UTC</span>
      </footer>
    </div>
  )
}
