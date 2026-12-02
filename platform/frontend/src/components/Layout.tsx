import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { useEffect, useRef } from 'react'

export function Layout() {
  const { pathname } = useLocation()
  const main = useRef<HTMLElement>(null)
  useEffect(() => {
    const section = pathname.startsWith('/alerts')
      ? 'Alerts'
      : pathname === '/investigations/new'
        ? 'New manual investigation'
        : 'Investigations'
    document.title = `${section} · Relay`
    window.scrollTo(0, 0)
    main.current?.focus()
  }, [pathname])
  return (
    <div className="app-shell">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <header className="app-header">
        <Link to="/investigations" className="brand" aria-label="Relay home">
          <img src="/favicon.svg" width="31" height="31" alt="" />
          <span>Relay</span>
        </Link>
        <nav aria-label="Main navigation">
          <NavLink to="/alerts" className="nav-link">
            Alerts
          </NavLink>
          <NavLink to="/investigations" className="nav-link">
            Investigations
          </NavLink>
        </nav>
      </header>
      <main id="main" ref={main} tabIndex={-1}>
        <Outlet />
      </main>
      <footer className="app-footer">
        <span>
          <span className="footer-mark" />
          Relay
        </span>
        <span>AI-powered investigations. Evidence-led answers.</span>
        <span>All timestamps in UTC</span>
      </footer>
    </div>
  )
}
