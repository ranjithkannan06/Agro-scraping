import { useEffect, useState } from 'react'
import { api } from './services/apiClient'

export function useResource(path) {
  const [state, set] = useState({})
  const [version, reload] = useState(0)
  useEffect(() => {
    let live = true
    set({})
    if (path) api(path).then(data => { if (live) set({data, path}) })
      .catch(err => { if (live) set({error: err.message, path}) })
    return () => { live = false }
  }, [path, version])
  return { ...(state.path === path ? state : {}), reload: () => reload(v => v + 1) }
}

export function Feedback({resource}) {
  if (resource.error) return <p role="alert">{resource.error} <button onClick={resource.reload}>Retry</button></p>
  return resource.data ? null : <p role="status">Loading…</p>
}

export function Form({children, action, submit, reset = false}) {
  const [pending, busy] = useState(false)
  const [message, show] = useState('')
  const [error, warn] = useState('')
  async function send(event) {
    event.preventDefault()
    const form = event.currentTarget
    busy(true); show(''); warn('')
    try {
      const fields = Object.fromEntries([...new FormData(form)].filter(([,v]) => v !== ''))
      const result = await action(fields)
      if (reset) form.reset()
      show(result?.message || '')
    } catch (err) { warn(err.message) } finally { busy(false) }
  }
  return <form onSubmit={send}><div className="fields">{children}</div>
    <button className="primary" disabled={pending}>{pending ? 'Working…' : submit}</button>
    {error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
  </form>
}

