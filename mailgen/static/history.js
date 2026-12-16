// Admin: history of every address ever created. Rows stay after the address expires or is
// deleted, so an old address can still be traced to who made it and when it went.
const hist = {q: '', status: 'all'};
const histPager = makePager(() => loadHistory());
document.querySelector('.history .table-wrap').after(histPager.el);
const REASONS = {expired: 'stExpired', deleted: 'stDeleted', cleanup: 'stCleanup'};

function statusCell(r) {
  if (!r.deleted_at) {
    const over = new Date(r.expires_at) <= new Date();   // expired, waiting for the next purge
    return h('span', {class: over ? 'badge off' : 'badge'}, t(over ? 'stExpired' : 'stActive'));
  }
  const who = r.deleted_by === 'system' ? t('byPurge') : r.deleted_by && t('byWho', r.deleted_by);
  const by = who ? ` · ${who}` : '';
  return [h('span', {class: 'badge off'}, t(REASONS[r.delete_reason] || 'stDeleted')),
    h('small', {class: 'meta'}, fmtDate(r.deleted_at) + by)];
}

function histRow(r) {
  return h('tr', {},
    h('td', {}, h('code', {}, r.address), r.label && h('small', {class: 'meta'}, r.label)),
    h('td', {}, r.owner_username || '—'),
    h('td', {}, fmtDate(r.created_at)),
    h('td', {}, fmtDate(r.expires_at)),
    h('td', {class: 'state'}, statusCell(r)),
    h('td', {class: 'num'}, r.deleted_at ? String(r.message_count) : '—'));
}

async function loadHistory() {
  const body = $('histBody');
  body.setAttribute('aria-busy', 'true');
  let res;
  try { res = await fetchPage(histPager, '/history', {q: hist.q, status: hist.status}); }
  finally { body.removeAttribute('aria-busy'); }
  const filtered = hist.q || hist.status !== 'all';
  body.replaceChildren(...(res.items.length ? res.items.map(histRow)
    : [h('tr', {}, h('td', {colSpan: 6, class: 'note'}, t(filtered ? 'noMatch' : 'noHistory')))]));
}
viewLoaders.history = loadHistory;

$('histForm').onsubmit = e => {
  e.preventDefault();
  submitForm($('histForm'), async () => {
    hist.q = $('histQ').value.trim();
    hist.status = $('histStatus').value;
    histPager.offset = 0;
    await loadHistory();
  });
};
$('histStatus').onchange = () => $('histForm').requestSubmit();
$('histCsv').onclick = () => busyClick($('histCsv'), async () => {
  const params = new URLSearchParams({q: hist.q, status: hist.status});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await (await api('/history.csv?' + params)).blob());
  a.download = 'address-history.csv'; a.click(); URL.revokeObjectURL(a.href);
});
langHooks.push(() => { histPager.render(); if (ready && view === 'history') run(loadHistory); });
