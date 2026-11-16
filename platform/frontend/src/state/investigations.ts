import { createContext, useContext } from 'react'
import type { Investigation } from '../api/types'

export interface InvestigationState {
  pending: boolean
  result?: Investigation
  error?: string
}
export interface InvestigationStore {
  investigations: Record<string, InvestigationState>
  investigate: (id: string) => Promise<void>
}
export const InvestigationContext = createContext<InvestigationStore | null>(null)
export function useInvestigations() {
  const store = useContext(InvestigationContext)
  if (!store) throw new Error('InvestigationProvider is required')
  return store
}
