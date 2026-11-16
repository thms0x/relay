import { ArrowUpRight, LoaderCircle, Sparkles } from 'lucide-react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useEffect, useRef } from 'react'
import { useInvestigations } from '../state/investigations'

export function Layout() {
  const { investigations } = useInvestigations()
  const active = Object.entries(investigations).filter(([, state]) => state.pending)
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
        <Link to="/incidents" className="brand" aria-label="SentinelOps Lite home">
          <img src="/favicon.svg" width="31" height="31" alt="" />
          <span>SentinelOps</span>
          <span className="lite-badge">Lite</span>
        </Link>
        <nav aria-label="Main navigation">
          <NavLink to="/incidents" className="nav-link">
            Investigations
          </NavLink>
        </nav>
        <div className="header-note">
          <Sparkles size={14} />
          <span>Clarity for your on-call.</span>
        </div>
      </header>
      {active.length > 0 && (
        <div className="active-investigations" role="status">
          <LoaderCircle size={14} className="animate-spin" />
          {active.length} investigation{active.length === 1 ? '' : 's'} running
          <Link to={`/incidents/${active[0][0]}`}>
            View <ArrowUpRight size={13} />
          </Link>
        </div>
      )}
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
