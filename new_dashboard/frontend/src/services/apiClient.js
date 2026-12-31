const origin = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '')
let refreshing

// Share concurrent public lookups across React mounts. Never cache account data.
const pending = new Map()
const choices = new Map()

export function api(path, method = 'GET', data, retry = true) {
  if (method !== 'GET' || !path.startsWith('/prices'))
    return request(path, method, data, retry)
  const cached = choices.get(path)
  if (cached?.expires > Date.now()) return Promise.resolve(cached.result)
  if (!pending.has(path)) {
    const promise = request(path, method, data, retry).then(result => {
      if (/^\/prices\/(markets|commodities|districts)(\?|$)/.test(path)) {
        if (choices.size >= 100) choices.clear()
        choices.set(path, { result, expires: Date.now() + 60000 })
      }
      return result
    }).finally(() => pending.delete(path))
    pending.set(path, promise)
  }
  return pending.get(path)
}

async function request(path, method, data, retry) {
  const csrf = document.cookie.split('; ').find(entry => entry.startsWith('hh_csrf_token='))
  const headers = { Accept: 'application/json' }
  if (data) headers['Content-Type'] = 'application/json'
  if (csrf && method !== 'GET') headers['X-CSRF-Token'] = decodeURIComponent(csrf.slice('hh_csrf_token='.length))
  const response = await fetch(origin + path, {
    method, headers, credentials: 'include', cache: 'no-store', body: JSON.stringify(data)
  })
  if (response.status === 401 && retry && csrf && (!path.startsWith('/auth/') || path === '/auth/me')) {
    refreshing ??= api('/auth/refresh', 'POST', {}, false).finally(() => { refreshing = null })
    await refreshing
    return api(path, method, data, false)
  }
  if (response.status === 204) return null
  const body = await response.json()
  if (!response.ok) {
    const detail = body.detail ?? body.error?.message
    throw new Error(Array.isArray(detail) ? detail.map(d => d.loc.slice(1).join(' ') + ' ' + d.msg).join(', ')
      : typeof detail === 'string' ? detail : 'Request failed (' + response.status + ')')
  }
  return body
}

export const fetchHealth = () => api('/api/v1/health')
