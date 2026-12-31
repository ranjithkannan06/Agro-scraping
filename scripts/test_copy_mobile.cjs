const assert = require('node:assert/strict')
const { endpoints, readPrices, matches } = require('../mobile/src/utils/market.js')
const { apiUrl } = endpoints({ api: 'http://127.0.0.1:18000/api' })
async function run() {
  const meta = await fetch(apiUrl + '/copy-status').then(r => r.json())
  assert.equal(meta.service, 'market')
  const rows = await readPrices(async page => {
    const query = new URLSearchParams({...page, category:'Flowers'})
    const response = await fetch(apiUrl + '/prices?' + query)
    assert.equal(response.status,200)
    return response.json()
  })
  assert(rows.length > 500)
  assert(rows.every(row => row.category === 'Flowers' && row.market_name && row.commodity_name))
  assert(rows.some(row => matches(row, rows[0].market_name.toLowerCase())))
  console.log('Mobile data client fetched and searched', rows.length, 'flower quotes')
}
run().catch(error => {console.error(error); process.exitCode=1})
