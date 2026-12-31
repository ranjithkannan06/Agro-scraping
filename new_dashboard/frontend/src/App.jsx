import { useEffect, useState } from 'react'
import { Sprout, ArrowRight, ArrowLeft } from 'lucide-react'
import { api } from './services/apiClient'
import { Form, Feedback, useResource } from './Forms'
import { Account, Sales, Users } from './Workspace'

const labels = {login:'Sign in', signup:'Create account', 'forgot-password':'Request reset link',
  'verify-email':'Verify email', 'reset-password':'Reset password'}
const initial = location.pathname.slice(1)
const token = new URLSearchParams(location.search).get('token')
if (token) history.replaceState(null, '', '/')

function Login({onLogin}) {
  const [mode, change] = useState(Object.hasOwn(labels, initial) && (token || location.pathname !== '/') ? initial : 'login')
  async function submit(fields) {
    if (mode === 'signup') Object.assign(fields, {consent_accepted:true, consent_version:'1.0'})
    if (['verify-email','reset-password'].includes(mode)) fields.token = token
    const res = await api('/auth/' + mode, 'POST', fields)
    if (mode === 'login') { history.replaceState(null, '', '/'); onLogin(res) }
    return res
  }
  return <section className="narrow"><h1>{labels[mode]}</h1>
    <Form key={mode} submit={labels[mode]} action={submit} reset>
      {mode === 'signup' && <label>Full name<input autoComplete="name" name="full_name" required minLength={2}/></label>}
      {['login','signup','forgot-password'].includes(mode) && <label>Email<input type="email" spellCheck={false} name="email" autoComplete="email" required/></label>}
      {['login','signup','reset-password'].includes(mode) && <label>Password<input type="password" autoComplete={mode === 'login' ? 'current-password' : 'new-password'} name={mode === 'reset-password' ? 'new_password' : 'password'} required/></label>}
      {mode === 'signup' && <label><input type="checkbox" required/> I agree to the storage of my account, profile and sales data for this service.</label>}
    </Form>
    <nav>{['login','signup','forgot-password'].filter(m => m !== mode).map(m =>
      <button key={m} onClick={() => change(m)}>{labels[m]}</button>)}</nav>
  </section>
}

function Markets() {
  const [filters, filter] = useState({})
  const [page, go] = useState(1)
  const [district, select] = useState('')
  const districts = useResource('/prices/districts')
  const markets = useResource('/prices/markets?district=' + encodeURIComponent(district))
  const commodities = useResource('/prices/commodities')
  const result = useResource('/prices?' + new URLSearchParams({...filters, cursor:page, limit:30}))
  const rows = result.data?.items
  return <>
    <h1>Market prices</h1>
    <Form submit="Find prices" action={fields => {filter(fields); go(1)}}>
      {[[districts,'district','District'],[markets,'market','Market'],[commodities,'commodity','Commodity']].map(([list, name, label]) =>
        <label key={name}>{label}<select name={name} key={name === 'market' ? district : name}
          onChange={name === 'district' ? e => select(e.target.value) : undefined}>
          <option value="">All</option>{list.data?.items.map(item => <option key={item}>{item}</option>)}
        </select>{list.error && <small role="alert">{list.error}</small>}</label>)}
      <label>From<input type="date" name="date_from"/></label>
      <label>Through<input type="date" name="date_to"/></label>
    </Form>
    <Feedback resource={result}/>
    {rows && <section><div className="bar"><h2>Daily quotes</h2><small>Page {page} · Indian market dates</small></div>
      {!rows.length ? <p>No prices match these filters.</p> : <div className="scroll"><table><thead>
        <tr>{['Commodity','Market','District','Date','Price'].map(s => <th key={s}>{s}</th>)}</tr></thead>
        <tbody>{rows.map(row => <tr key={row.id}><td><strong>{row.commodity_name}</strong><small>{row.variety || row.category}</small></td>
          <td>{row.market_name}</td><td>{row.district}</td><td>{row.date_scraped}</td><td><b>₹{row.price}</b> / {row.unit || 'Kg'}</td></tr>)}</tbody></table></div>}
      <nav><button disabled={page <= 1} onClick={() => go(page-1)}><ArrowLeft aria-hidden="true"/> Previous</button>
        <button disabled={!result.data.next_cursor} onClick={() => go(Number(result.data.next_cursor))}>Next page <ArrowRight aria-hidden="true"/></button></nav>
    </section>}
  </>
}

export default function App() {
  const [user, setUser] = useState(null)
  const [view, show] = useState(Object.hasOwn(labels, location.pathname.slice(1)) || token ? 'Sign in' : 'Markets')
  const [error, warn] = useState('')
  useEffect(() => {
    let live = true
    if (!token) api('/auth/me').then(u => {if (live) setUser(u)}).catch(() => {})
    return () => {live = false}
  }, [])
  const tabs = user ? ['Markets','Sales','Profile',...(['admin','super_admin'].includes(user.role) ? ['Users'] : [])] : ['Markets','Sign in']
  const active = tabs.includes(view) ? view : 'Markets'
  return <><a className="skip" href="#content">Skip to content</a><header><div className="bar"><strong><Sprout aria-hidden="true"/> HarvestHub</strong>
    <nav>{tabs.map(tab => <button key={tab} aria-current={tab === active ? 'page' : undefined} onClick={() => show(tab)}>{tab}</button>)}
    {user && <button onClick={async () => {
      try {await api('/auth/logout','POST',{}); setUser(null); show('Markets'); warn('')} catch(e) {warn(e.message)}
    }}>Sign out</button>}</nav></div></header>
    <main id="content">{import.meta.env.VITE_COPY_MODE === '1' &&
      <p className="copy-note">Test workspace · Historical prices and sample data. Changes stay in this local copy.</p>}{error && <p role="alert">{error}</p>}
    {active === 'Markets' && <Markets/>}
    {active === 'Sign in' && <Login onLogin={u => {setUser(u); show('Markets')}}/>}
    {active === 'Profile' && <Account/>}
    {active === 'Sales' && <Sales/>}
    {active === 'Users' && <Users/>}</main></>
}
