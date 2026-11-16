import { useCallback, useEffect, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { errorMessage, investigateIncident } from '../api/client'
import { InvestigationContext } from './investigations'
import type { InvestigationState } from './investigations'

export function InvestigationProvider({ children }: { children: ReactNode }) {
  const [investigations, setInvestigations] = useState<Record<string, InvestigationState>>({})
  const pending = useRef(new Set<string>())
  const investigate = useCallback(async (id: string) => {
    if (pending.current.has(id)) return
    pending.current.add(id)
    setInvestigations((all) => ({ ...all, [id]: { ...all[id], pending: true, error: undefined } }))
    try {
      const result = await investigateIncident(id)
      if (
        result.incident_id !== id ||
        typeof result.analysis !== 'string' ||
        !result.baseline?.metrics
      ) {
        throw new Error('The investigation returned an unexpected report. Please try again.')
      }
      setInvestigations((all) => ({ ...all, [id]: { pending: false, result } }))
    } catch (error) {
      setInvestigations((all) => ({
        ...all,
        [id]: { ...all[id], pending: false, error: errorMessage(error) },
      }))
    } finally {
      pending.current.delete(id)
    }
  }, [])
  const hasPending = Object.values(investigations).some((state) => state.pending)
  useEffect(() => {
    if (!hasPending) return
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
    }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [hasPending])
  return (
    <InvestigationContext value={{ investigations, investigate }}>{children}</InvestigationContext>
  )
}
