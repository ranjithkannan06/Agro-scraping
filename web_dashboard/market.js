function marketToday(now = new Date()) {
    return new Intl.DateTimeFormat('sv-SE', {timeZone: 'Asia/Kolkata'}).format(now);
}

function escapeLabel(value) {
    const span = document.createElement('span');
    span.textContent = value ?? '';
    return span.innerHTML;
}

// Keep local grid/table pagination and chart calculations over the complete result.
async function fetchAllQuotes(endpoint, signal) {
    const url = new URL(endpoint);
    const rows = [];
    let page = 1;
    let effectiveDate = null;
    do {
        url.searchParams.set('page', page++);
        url.searchParams.set('page_size', 500);
        const response = await fetch(url.href, {cache: 'no-store', signal});
        if (!response.ok) throw new Error('Price query returned ' + response.status);
        const result = await response.json();
        if (result.status !== 'success' || !Array.isArray(result.data))
            throw new Error('Unexpected price response');
        if (result.effective_date) {
            effectiveDate = result.effective_date;
            url.searchParams.set('date', effectiveDate);
            url.searchParams.delete('latest_fallback');
        }
        rows.push(...result.data);
        if (!result.has_more && !(rows.length < result.total)) break;
        if (!result.data.length) throw new Error('Incomplete price page');
    } while (true);
    return {data: rows, effective_date: effectiveDate};
}
