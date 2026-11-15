import { BrowserRouter, Link, Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { EmptyState } from './components/ui'
import { Dashboard } from './pages/Dashboard'
import { IncidentDetail } from './pages/IncidentDetail'
import { InvestigationProvider } from './state/InvestigationProvider'

export function App() {
  return (
    <BrowserRouter>
      <InvestigationProvider>
        <Routes>
          <Route element={<Layout />}>
            <Route path="/" element={<Navigate to="/incidents" replace />} />
            <Route path="/incidents" element={<Dashboard />} />
            <Route path="/incidents/:id" element={<IncidentDetail />} />
            <Route
              path="*"
              element={
                <div className="page panel">
                  <EmptyState
                    title="Page not found"
                    action={
                      <Link to="/incidents" className="button button-secondary mt-5">
                        Back to investigations
                      </Link>
                    }
                  >
                    This page doesn’t exist. Head back to your incidents to continue.
                  </EmptyState>
                </div>
              }
            />
          </Route>
        </Routes>
      </InvestigationProvider>
    </BrowserRouter>
  )
}
