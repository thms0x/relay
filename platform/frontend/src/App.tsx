import { BrowserRouter, Link, Navigate, Route, Routes, useParams } from 'react-router-dom'
import { Layout } from './components/Layout'
import { EmptyState } from './components/ui'
import { Dashboard } from './pages/Dashboard'
import { AlertDetail } from './pages/AlertDetail'
import { Investigations, InvestigationDetailPage, NewInvestigation } from './pages/Investigations'

function LegacyAlert() {
  const { id } = useParams()
  return <Navigate to={`/alerts/${id}`} replace />
}
export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<Navigate to="/investigations" replace />} />
          <Route path="/alerts" element={<Dashboard />} />
          <Route path="/alerts/:id" element={<AlertDetail />} />
          <Route path="/investigations" element={<Investigations />} />
          <Route path="/investigations/new" element={<NewInvestigation />} />
          <Route path="/investigations/:id" element={<InvestigationDetailPage />} />
          <Route path="/incidents" element={<Navigate to="/alerts" replace />} />
          <Route path="/incidents/:id" element={<LegacyAlert />} />
          <Route
            path="*"
            element={
              <div className="page">
                <EmptyState
                  title="Page not found"
                  action={<Link to="/investigations">Back to investigations</Link>}
                >
                  This page doesn’t exist.
                </EmptyState>
              </div>
            }
          />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
