import { useState } from 'react'
import { api } from './services/apiClient'
import { Form, Feedback, useResource } from './Forms'

export function Account() {
  const profile = useResource('/me/profile')
  const p = profile.data
  if (!p) return <Feedback resource={profile}/>
  async function download() {
    const data = await api('/me/export')
    const link = document.createElement('a')
    link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type:'application/json'}))
    link.download = 'harvesthub-account.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  }
  return <><h1>My profile</h1>
    <Form action={async fields => {await api('/me/profile','PUT',fields); return {message:'Saved.'}}} submit="Save profile">
      {['full_name','phone','district','village','state','land_acres'].map(field =>
        <label key={field}>{field.replace('_',' ')}<input name={field} defaultValue={p[field] || ''} required={field === 'full_name'}/></label>)}
      <label>Preferred language<select name="preferred_language" defaultValue={p.preferred_language}>
        <option value="en">English</option><option value="ta">தமிழ்</option></select></label>
    </Form>
    <Form action={download} submit="Download my data"/>
    {p.deletion_scheduled_for ?
      <Form action={async () => {await api('/me/cancel-deletion','POST'); profile.reload()}} submit="Cancel deletion">
        <p>Deletion scheduled for {p.deletion_scheduled_for}</p></Form> :
      <details><summary>Account deletion</summary><Form submit="Schedule deletion" action={async () => {
        await api('/me','DELETE'); profile.reload()
      }}><label><input type="checkbox" required/> I understand my account will be deactivated after the grace period.</label></Form></details>}
  </>
}

export function Sales() {
  const [cursor, go] = useState('')
  const list = useResource('/me/sales' + (cursor ? '?cursor=' + cursor : ''))
  const summary = useResource('/me/summary')
  const [entry, newEntry] = useState(0)
  const [manual, setManual] = useState(true)
  const [edit, choose] = useState(null)
  function refresh() {go(''); list.reload(); summary.reload(); choose(null); newEntry(n => n + 1)}
  async function save(fields) {
    if (manual) fields.price_unit = fields.unit
    await api(edit ? '/me/sales/' + (edit.id || edit._id) : '/me/sales', edit ? 'PUT' : 'POST', fields)
    refresh()
    return {message:'Sale saved.'}
  }
  return <><h1>My sales</h1>
    <Feedback resource={summary}/>
    {summary.data && <h2>₹{summary.data.total_revenue} · {summary.data.total_sales} {summary.data.total_sales === 1 ? "sale" : "sales"}</h2>}
    <Form key={edit?.id || edit?._id || 'new-' + entry} submit={edit ? 'Save changes' : 'Record sale'} action={save}>
      {['commodity_name','category','market_name','district','sale_date','quantity'].map(field =>
        <label key={field}>{field.replace('_',' ')}<input name={field} required defaultValue={field === 'sale_date' ? edit?.sale_date?.slice(0,10) : edit?.[field] ?? ''}
          type={field === 'sale_date' ? 'date' : field === 'quantity' ? 'number' : 'text'} step="any"/></label>)}
      <label>Unit<select name="unit" defaultValue={edit?.unit}>{['kg','quintal','tonne','piece'].map(u => <option key={u}>{u}</option>)}</select></label>
      <label>Price source<select name="price_source" value={manual ? 'manual' : 'scraped'} onChange={e => setManual(e.target.value === 'manual')}>
        <option value="manual">Actual sale price</option><option value="scraped">Market benchmark</option></select></label>
      {manual && <label>₹ per selected unit<input name="price_snapshot" type="number" step="any" required defaultValue={edit?.price_snapshot}/></label>}
    </Form>
    {edit && <button onClick={() => choose(null)}>Cancel changes</button>}
    <Feedback resource={list}/>
    {list.data?.items.map(row => <section className="bar" key={row.id || row._id}>
      <div><strong>{row.commodity_name} · ₹{row.total_amount}</strong>
        <small>{row.sale_date.slice(0,10)} · {row.market_name} · {row.quantity} {row.unit} · {row.price_source === 'manual' ? 'Actual sale price' : 'Market price on ' + row.price_source_date} · ₹{row.price_snapshot}/{row.price_unit}</small></div>
      <nav><button onClick={() => {choose(row); setManual(row.price_source === 'manual')}}>Edit</button>
      <button onClick={async () => {
        if (!confirm('Delete this sale?')) return
        try {await api('/me/sales/' + (row.id || row._id),'DELETE'); refresh()} catch(e) {alert(e.message)}
      }}>Delete</button></nav></section>)}
    <nav>{cursor && <button onClick={() => go('')}>First page</button>}
    {list.data?.next_cursor && <button onClick={() => go(list.data.next_cursor)}>More sales</button>}</nav>
  </>
}

function Member({id}) {
  const result = useResource('/admin/users/' + id)
  const [phone, display] = useState('')
  if (!result.data) return <Feedback resource={result}/>
  const member = result.data
  return <><p>{[member.full_name, member.district, member.state].filter(Boolean).join(' · ')}</p>
    {!member.phone_masked ? <small>No phone on file</small> : phone ? <button onClick={() => display('')}>{phone} · Hide</button> :
      <Form submit="Reveal phone" action={async fields => {
        const res = await api('/admin/users/' + id + '/reveal-phone','POST',fields)
        display(res.phone)
      }}><label>Reason for access (logged)<input name="reason" required minLength={5} maxLength={200}/></label></Form>}
  </>
}

export function Users() {
  const [skip, set] = useState(0)
  const list = useResource('/admin/users?limit=25&skip=' + skip)
  const [open, select] = useState(null)
  return <><h1>User directory</h1><Feedback resource={list}/>
    {list.data?.map(row => <section key={row.id} data-member={row.id}><div className="bar">
      <div><strong>{row.email_masked}</strong> · #{row.id.slice(-6)}<small>{row.phone_masked || "No phone"} · {row.role} · {row.is_active ? 'Active' : 'Inactive'} · {row.email_verified ? 'Verified' : 'Unverified'}</small></div>
      <button onClick={() => select(open === row.id ? null : row.id)}>{open === row.id ? 'Close' : 'View profile'}</button></div>
      {open === row.id && <Member id={row.id}/>}</section>)}
    <nav><button disabled={!skip} onClick={() => set(skip-25)}>Previous</button>
    <button disabled={list.data?.length !== 25} onClick={() => set(skip+25)}>Next</button></nav></>
}
