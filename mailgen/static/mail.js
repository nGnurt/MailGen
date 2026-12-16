// Mailbox view: address list, bulk selection and inbox.
let current = null;
let items = [], lastIdx = -1;   // items: the addresses on the current page
const selected = new Set();        // only ever holds addresses of the current page
const listPager = makePager(() => load());
const inboxPager = makePager(() => open(current));
$('list').after(listPager.el);
$('inbox').after(inboxPager.el);

function updateBulk() {
  const n = selected.size;
  $('delSel').textContent = t('delSel', n);
  $('delSel').disabled = n === 0;
  $('all').checked = items.length > 0 && n === items.length;
  $('all').indeterminate = n > 0 && n < items.length;
  $('all').disabled = items.length === 0;
  for (const li of $('list').children) li.classList.toggle('sel', selected.has(li.dataset.address));
}
function setSelected(address, on) { on ? selected.add(address) : selected.delete(address); }
function pickRow(i, checkbox, shift) {
  const on = checkbox.checked;
  const [from, to] = shift && lastIdx >= 0 ? [Math.min(lastIdx, i), Math.max(lastIdx, i)] : [i, i];
  for (let k = from; k <= to; k++) setSelected(items[k].address, on);
  for (const li of $('list').children) if (li.dataset.address) li.querySelector('.pick').checked = selected.has(li.dataset.address);
  lastIdx = i;
  updateBulk();
}
function resetOpen(address) {
  if (current !== address) return;
  current = null;
  $('title').textContent = t('pick');
  $('inbox').replaceChildren();
  inboxPager.total = 0; inboxPager.offset = 0; inboxPager.render();
}
function addressRow(a, i) {
  const li = el('li', undefined, undefined, 'addr' + (a.address === current ? ' on' : ''));
  li.dataset.address = a.address;
  li.onclick = () => run(() => open(a.address));
  const name = el('code', a.address);
  activatable(li, name);
  if (a.address === current) name.setAttribute('aria-current', 'true');
  const box = el('input', undefined, undefined, 'pick');
  box.type = 'checkbox'; box.checked = selected.has(a.address); box.setAttribute('aria-label', a.address);
  box.onclick = ev => { ev.stopPropagation(); pickRow(i, box, ev.shiftKey); };
  const acts = el('div', undefined, undefined, 'acts');
  acts.append(
    el('button', t('copy'), () => copy(a.address), 'small'),
    el('button', t('del'), async () => {
      if (!await askConfirm({title: t('cfDelAddr'), message: t('confirmDelOne', a.address), confirm: t('del')})) return;
      await send('DELETE', '/addresses/' + encodeURIComponent(a.address));
      resetOpen(a.address);
      await load();
    }, 'small'));
  const who = el('span', `${a.name}${a.label ? ' · ' + a.label : ''} · ${expiresText(a.expires_at)}`, undefined, 'who');
  who.title = `${t('expiresAt')}: ${fmtDate(a.expires_at)}`;
  li.append(box, name, who, acts);
  return li;
}
// "expires in 6 days" / "expires in 5 hours": addresses delete themselves when this runs out.
function expiresText(iso) {
  const left = new Date(iso) - Date.now(), hour = 3600e3;
  if (left <= 0) return t('expiresNow');
  return left >= 24 * hour ? t('expiresDays', Math.ceil(left / (24 * hour))) : t('expiresHours', Math.max(1, Math.ceil(left / hour)));
}
// Lifetime picker: the range and default come from the server (/api/me).
function fillTtl() {
  const ttl = me && me.ttl;
  if (!ttl) return;
  const keep = $('ttl').dataset.ready ? +$('ttl').value : ttl.default;   // keep the user's pick on re-render
  const days = Array.from({length: ttl.max - ttl.min + 1}, (_, i) => ttl.min + i);
  $('ttl').replaceChildren(...days.map(d => h('option', {value: d, selected: d === keep}, t('days', d))));
  $('ttl').dataset.ready = '1';
}
function showLoading(box, tag = 'li') {
  if (!box.querySelector('[data-id], [data-address], article')) box.replaceChildren(el(tag, t('loading'), undefined, 'empty'));
}
async function load() {
  showLoading($('list'));
  $('list').setAttribute('aria-busy', 'true');
  try { items = (await fetchPage(listPager, '/addresses')).items; } finally { $('list').removeAttribute('aria-busy'); }
  const known = new Set(items.map(a => a.address));
  for (const a of [...selected]) if (!known.has(a)) selected.delete(a);   // another page: selection resets
  lastIdx = -1;
  $('total').textContent = listPager.total;
  $('list').replaceChildren(...(items.length ? items.map(addressRow) : [el('li', t('none'), undefined, 'empty')]));
  updateBulk();
}
$('all').onchange = () => {
  if ($('all').checked) items.forEach(a => selected.add(a.address)); else selected.clear();
  for (const li of $('list').children) if (li.dataset.address) li.querySelector('.pick').checked = selected.has(li.dataset.address);
  updateBulk();
};
$('delSel').onclick = () => run(async () => {
  const targets = [...selected];
  if (!targets.length) return;
  if (!await askConfirm({title: t('cfDelSel'), message: t('confirmDel', targets.length),
    confirm: t('delSel', targets.length)})) return;
  let deleted = 0;
  for (let i = 0; i < targets.length; i += 500) {
    const res = await (await send('POST', '/addresses/delete', {addresses: targets.slice(i, i + 500)})).json();
    deleted += res.deleted;
  }
  targets.forEach(resetOpen);
  selected.clear();
  await load();
  say(t('deletedN', deleted), true);
});
async function open(address) {
  const switching = current !== address;
  current = address;
  markCurrent($('list'), li => li.dataset.address === address);
  if (switching) {
    inboxPager.offset = 0;
    $('title').textContent = address;
    $('inbox').replaceChildren(el('p', t('loading'), undefined, 'empty'));
  }
  const msgs = (await fetchPage(inboxPager, '/addresses/' + encodeURIComponent(address) + '/messages')).items;
  if (current !== address) return;
  $('title').textContent = address;
  $('inbox').replaceChildren(...(msgs.length ? msgs.map(m => {
    const a = el('article');
    a.append(el('h3', m.subject || t('noSubject')), el('div', m.sender, undefined, 'from'));
    if (m.codes.length) {
      const codes = el('div', undefined, undefined, 'codes');
      for (const c of m.codes) codes.append(el('button', c, () => copy(c), 'code'));
      a.append(codes);
    }
    for (const link of m.links) a.append(el('button', link, () => copy(link), 'link'));
    a.append(el('pre', m.body_text));
    return a;
  }) : [el('p', t('noMail'), undefined, 'empty')]));
}
$('f').onsubmit = e => {
  e.preventDefault();
  submitForm($('f'), async () => {
    await send('POST', '/addresses', {count: +$('count').value, label: $('label').value, domain: $('domain').value || null,
      ttl_days: +$('ttl').value || null});
    listPager.offset = 0;   // newest first: the new addresses are on the first page
    await load();
  });
};
$('csv').onclick = () => run(async () => {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await (await api('/export.csv')).blob());
  a.download = 'addresses.csv'; a.click(); URL.revokeObjectURL(a.href);
});
// Domain picker: "Automatic" spreads over healthy domains and skips broken ones (failover).
// A dropdown needs every choice at once, so it asks for one large page instead of the default 5.
const MAX_DOMAINS = 100;
async function loadDomains() {
  const domains = (await getJson(`/domains?limit=${MAX_DOMAINS}`)).items;
  const keep = $('domain').value;
  $('domain').replaceChildren(h('option', {value: ''}, t('domainAuto')),
    ...domains.map(d => h('option', {value: d.name, selected: d.name === keep},
      d.provider === 'mailtm' ? `${d.name} (mail.tm)` : d.name)));
  $('domainField').hidden = domains.length < 2;   // one domain: nothing to choose
  $('credit').hidden = !domains.some(d => d.provider === 'mailtm');   // mail.tm terms: visible link back
}
viewLoaders.mail = async () => { fillTtl(); await Promise.all([load(), loadDomains()]); if (current) await open(current); };
$('refresh').onclick = () => busyClick($('refresh'), viewLoaders.mail);
langHooks.push(() => {
  listPager.render(); inboxPager.render();
  $('delSel').textContent = t('delSel', selected.size);
  if (!current) $('title').textContent = t('pick');
  if (ready && view === 'mail') run(viewLoaders.mail);
});
