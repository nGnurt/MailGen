// Mailbox view: address list, bulk selection and inbox.
let current = null;
let items = [], lastIdx = -1;
const selected = new Set();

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
  if (current === address) { current = null; $('title').textContent = t('pick'); $('inbox').replaceChildren(); }
}
function addressRow(a, i) {
  const li = el('li', undefined, undefined, 'addr' + (a.address === current ? ' on' : ''));
  li.dataset.address = a.address;
  if (a.address === current) li.setAttribute('aria-current', 'true');
  li.onclick = () => run(() => open(a.address));
  activatable(li);
  const box = el('input', undefined, undefined, 'pick');
  box.type = 'checkbox'; box.checked = selected.has(a.address); box.setAttribute('aria-label', a.address);
  box.onclick = ev => { ev.stopPropagation(); pickRow(i, box, ev.shiftKey); };
  const acts = el('div', undefined, undefined, 'acts');
  acts.append(
    el('button', t('copy'), () => copy(a.address), 'small'),
    el('button', t('del'), async () => {
      if (!confirm(t('confirmDelOne', a.address))) return;
      await send('DELETE', '/addresses/' + encodeURIComponent(a.address));
      resetOpen(a.address);
      await load();
    }, 'small'));
  li.append(box, el('code', a.address), el('span', a.name + (a.label ? ' · ' + a.label : ''), undefined, 'who'), acts);
  return li;
}
function showLoading(box, tag = 'li') {
  if (!box.querySelector('[data-id], [data-address], article')) box.replaceChildren(el(tag, t('loading'), undefined, 'empty'));
}
async function load() {
  showLoading($('list'));
  $('list').setAttribute('aria-busy', 'true');
  try { items = await getJson('/addresses'); } finally { $('list').removeAttribute('aria-busy'); }
  const known = new Set(items.map(a => a.address));
  for (const a of [...selected]) if (!known.has(a)) selected.delete(a);
  $('total').textContent = items.length;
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
  if (!targets.length || !confirm(t('confirmDel', targets.length))) return;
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
  for (const li of $('list').children) {
    li.classList.toggle('on', li.dataset.address === address);
    li.toggleAttribute('aria-current', li.dataset.address === address);
  }
  if (switching) { $('title').textContent = address; $('inbox').replaceChildren(el('p', t('loading'), undefined, 'empty')); }
  const msgs = await getJson('/addresses/' + encodeURIComponent(address) + '/messages');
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
    await send('POST', '/addresses', {count: +$('count').value, label: $('label').value, domain: $('domain').value || null});
    await load();
  });
};
$('csv').onclick = () => run(async () => {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await (await api('/export.csv')).blob());
  a.download = 'addresses.csv'; a.click(); URL.revokeObjectURL(a.href);
});
// Domain picker: "Automatic" spreads over healthy domains and skips broken ones (failover).
async function loadDomains() {
  const domains = await getJson('/domains');
  const keep = $('domain').value;
  $('domain').replaceChildren(h('option', {value: ''}, t('domainAuto')),
    ...domains.map(d => h('option', {value: d.name, selected: d.name === keep},
      d.provider === 'mailtm' ? `${d.name} (mail.tm)` : d.name)));
  $('domainField').hidden = domains.length < 2;   // one domain: nothing to choose
  $('credit').hidden = !domains.some(d => d.provider === 'mailtm');   // mail.tm terms: visible link back
}
viewLoaders.mail = async () => { await Promise.all([load(), loadDomains()]); if (current) await open(current); };
$('refresh').onclick = () => busyClick($('refresh'), viewLoaders.mail);
langHooks.push(() => {
  $('delSel').textContent = t('delSel', selected.size);
  if (!current) $('title').textContent = t('pick');
  if (ready && view === 'mail') run(viewLoaders.mail);
});
