import { useCallback, useEffect, useState } from 'react'

// Preserve the last good response when a poll fails; polling never submits work.
export function usePollingResource<T>(load: (signal: AbortSignal) => Promise<T>, interval = 2000) {
  const [state, setState] = useState<{ data?: T; error?: unknown; loading: boolean }>({
    loading: true,
  })
  const [version, setVersion] = useState(0)
  const reload = useCallback(() => setVersion((value) => value + 1), [])
  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    setState({ loading: true })
    async function poll() {
      try {
        const data = await load(controller.signal)
        if (!controller.signal.aborted) setState({ data, loading: false })
      } catch (error) {
        if (!controller.signal.aborted)
          setState((previous) => ({ ...previous, error, loading: false }))
      }
      if (!controller.signal.aborted) timer = setTimeout(() => void poll(), interval)
    }
    void poll()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [load, interval, version])
  return { ...state, reload }
}
