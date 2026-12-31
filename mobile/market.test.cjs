const test = require('node:test');
const assert = require('node:assert/strict');
const { indiaDay, endpoints, readPrices, matches, watchPrices } = require('./src/utils/market');

test('India day changes at 18:30 UTC', () => {
  assert.equal(indiaDay(Date.parse('2026-06-09T18:29:59Z')), '2026-06-09');
  assert.equal(indiaDay(Date.parse('2026-06-09T18:30:00Z')), '2026-06-10');
});
test('LAN development, emulator, release and HTTPS proxy', () => {
  assert.equal(endpoints({metro: '192.168.1.5:8081'}).apiUrl, 'http://192.168.1.5:8000/api');
  assert.equal(endpoints({androidEmulator:true}).apiUrl, 'http://10.0.2.2:8000/api');
  assert.deepEqual(endpoints({}), {});
  assert.equal(endpoints({api:'https://host/app/api/'}).wsUrl, 'wss://host/app/ws/prices');
});
test('all pages, variety identity and raw backend names', async () => {
  const rows = await readPrices(async ({page}) => ({
    data: [{commodity_name:'Jasmine', market_name:'Town', variety:String(page)}],
    status:'success', has_more:page < 3,
  }));
  assert.equal(rows.length, 3);
  assert.ok(matches(rows[0], 'jasmine'));
  assert.ok(matches(rows[0], 'town'));
  await assert.rejects(readPrices(async () => ({data:[], status:'success', has_more:true})));
});
test('reconnects, refreshes with the latest filter and cleans up', async t => {
  t.mock.timers.enable({apis:['setTimeout']});
  const sockets = [], seen = [];
  let filter = 'Flowers';
  const stop = watchPrices('ws://example', () => seen.push(filter), () => {
    const socket = {close() { this.onclose?.(); }};
    sockets.push(socket);
    return socket;
  });
  sockets[0].onopen();
  filter = 'Banana';
  sockets[0].onmessage();
  sockets[0].onmessage();
  t.mock.timers.tick(500);
  sockets[0].close();
  t.mock.timers.tick(1000);
  sockets[1].onopen();
  stop();
  t.mock.timers.tick(60000);
  assert.deepEqual(seen, ['Flowers','Banana','Banana']);
  assert.equal(sockets.length, 2);
});
