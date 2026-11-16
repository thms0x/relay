import { useCallback, useEffect, useState } from 'react'

interface Resource<T> {
  data?: T
  error?: unknown
  loading: boolean
}
export function useResource<T>(load: (signal: AbortSignal) => Promise<T>, refreshKey?: string) {
  const [state, setState] = useState<Resource<T>>({ loading: true })
  const [version, setVersion] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setState({ loading: true })
    load(controller.signal).then(
      (data) => {
        if (!controller.signal.aborted) setState({ data, loading: false })
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setState({ error, loading: false })
      },
    )
    return () => controller.abort()
  }, [load, version, refreshKey])
  const reload = useCallback(() => setVersion((value) => value + 1), [])
  return { ...state, reload }
}
