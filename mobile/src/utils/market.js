// Pure helpers shared by the React Native clients and offline contract tests.
function endpoints({ api, ws, metro, androidEmulator }) {
  let host = metro?.split(':')[0];
  if (androidEmulator && (!host || ['localhost', '127.0.0.1'].includes(host))) host = '10.0.2.2';
  const apiUrl = (api || (host && `http://${host}:8000/api`) || '').replace(/\/+$/, '');
  if (!/^https?:\/\/[^/]+/.test(apiUrl)) return {};
  const wsUrl = ws || apiUrl.replace(/^http/, 'ws').replace(/\/api$/, '') + '/ws/prices';
  return { apiUrl, wsUrl };
}

// India has a fixed UTC+05:30 offset. Keep the selected civil day independent
// of the phone's zone, including when the user travels across time zones.
function indiaDay(now = Date.now()) {
  return new Date(now + 330 * 60000).toISOString().slice(0, 10);
}

function priceKey(row) {
  return JSON.stringify([row.commodity_name, row.category, row.variety, row.district,
    row.market_name, row.date_scraped, row.unit]);
}

function matches(row, query) {
  return [row.commodity_name, row.market_name, row.district, row.variety, row.category]
    .some(value => String(value || '').toLowerCase().includes(query));
}

async function readPrices(getPage) {
  const records = new Map();
  const page_size = 500;
  for (let page = 1; ; page++) {
    const { data, status, has_more, total } = await getPage({ page, page_size });
    if (status !== 'success' || !Array.isArray(data)) throw new Error('Invalid price response');
    const before = records.size;
    for (const row of data) records.set(priceKey(row), row);
    const more = has_more ?? (total != null ? page * page_size < total : data.length === page_size);
    if (!more) return Array.from(records.values());
    if (records.size === before) throw new Error('Pagination stalled');
  }
}

// Reconnect after interruptions. Messages are hints to refetch the selected
// day and category, never substitutes for the filtered API response.
function watchPrices(url, refresh, connect = uri => new WebSocket(uri)) {
  let socket, retry, timer, stopped = false, delay = 1000;
  function schedule() {
    if (stopped) return;
    retry = setTimeout(open, delay);
    delay = Math.min(delay * 2, 30000);
  }
  function open() {
    try {
      socket = connect(url);
    } catch {
      schedule();
      return;
    }
    socket.onopen = () => {
      delay = 1000;
      refresh();
    };
    socket.onmessage = () => {
      if (timer) return;
      timer = setTimeout(() => {
        timer = null;
        refresh();
      }, 500);
    };
    socket.onerror = () => socket.close();
    socket.onclose = schedule;
  }
  open();
  return () => {
    stopped = true;
    clearTimeout(retry);
    clearTimeout(timer);
    if (socket) {
      socket.onmessage = socket.onopen = socket.onerror = socket.onclose = null;
      socket.close();
    }
  };
}

module.exports = { endpoints, indiaDay, priceKey, matches, readPrices, watchPrices };
