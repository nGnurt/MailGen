// Admin: mail domains. New addresses only use domains that are switched on and not broken,
// so adding a second domain gives an automatic backup when one stops receiving mail.
const STATUS = {
  ok: ['stOk', 'badge'], broken: ['stBroken', 'badge off'],
  unknown: ['stUnknown', 'badge user'], local: ['stLocal', 'badge user'],
};
const usable = d => d.active && d.status !== 'broken';
// The server explains each status in fixed English sentences (see mailgen/domains.py): translate them.
const DETAILS = [
  ['Local domain (Mailpit), not checked', () => t('dtLocal')],
  ['Domain does not exist (NXDOMAIN)', () => t('dtNxdomain')],
  ['No MX record: mail cannot be delivered', () => t('dtNoMx')],
  ['MX does not point to Cloudflare Email Routing: ', rest => t('dtNotCloudflare', rest)],
  ['MX: ', rest => 'MX: ' + rest],
  ['Hosted by mail.tm', () => t('dtMailtm')],
  ['No longer offered by mail.tm', () => t('dtMailtmGone')],
  ['Disabled by mail.tm', () => t('dtMailtmOff')],
];
function detailText(detail) {
  const hit = DETAILS.find(([prefix]) => detail.startsWith(prefix));
  return hit ? hit[1](detail.slice(hit[0].length)) : detail;
}

let usableCount = 0;   // healthy, switched-on domains in the last rendered list
let alertLevel;        // last warning shown, so screen readers only hear it when it changes

function domainRow(d) {
  const [label, cls] = STATUS[d.status] || STATUS.unknown;
  const toggle = async () => {
    // Switching off the last usable domain stops everyone from creating addresses: ask first.
    if (d.active && usable(d) && usableCount === 1 && !confirm(t('confirmLastDomain', d.name))) return;
    await send('PATCH', `/domains/${encodeURIComponent(d.name)}`, {active: !d.active});
    await loadDomainList();
  };
  const remove = async () => {
    if (!confirm(t('confirmDelDomain', d.name, d.address_count))) return;
    await send('DELETE', `/domains/${encodeURIComponent(d.name)}`);
    await loadDomainList();
  };
  return h('li', {class: 'domrow' + (usable(d) ? '' : ' dead')},
    h('div', {class: 'domname'}, h('code', {}, d.name), ' ',
      h('span', {class: cls}, t(label)),
      d.provider === 'mailtm' && [' ', h('span', {class: 'badge user'}, 'mail.tm')],
      !d.active && [' ', h('span', {class: 'badge user'}, t('domainOff'))]),
    h('div', {class: 'meta'}, t('domainMeta', d.address_count, fmtDate(d.last_mail_at), fmtDate(d.checked_at))),
    d.detail && h('div', {class: 'meta detail'}, detailText(d.detail)),
    h('div', {class: 'acts'},
      h('button', {type: 'button', class: 'small', onclick: toggle,
        'aria-label': `${t(d.active ? 'turnOff' : 'turnOn')} ${d.name}`}, t(d.active ? 'turnOff' : 'turnOn')),
      h('button', {type: 'button', class: 'small danger', onclick: remove,
        'aria-label': `${t('del')} ${d.name}`}, t('del'))));
}

function renderDomains(list) {
  const ok = list.filter(usable).length;
  usableCount = ok;
  $('statDomains').textContent = `${ok}/${list.length}`;
  $('credit').hidden = !list.some(d => d.provider === 'mailtm');   // mail.tm terms: visible link back
  $('domainList').replaceChildren(...(list.length ? list.map(domainRow) : [h('li', {class: 'note'}, t('noDomains'))]));
  // Warn before the last healthy domain goes: with none left, nobody can create addresses.
  const level = ok === 0 ? 'noneLeft' : ok === 1 ? 'oneLeft' : null;
  const key = level && level + lang;   // re-render on a language switch too, but not on every reload
  if (key === alertLevel) return;
  alertLevel = key;
  $('domainAlert').replaceChildren(...(level ? [h('p', {class: 'alert' + (ok ? '' : ' bad'), role: 'status'}, t(level))] : []));
}

async function loadDomainList() { renderDomains(await getJson('/domains')); }

const systemBase = viewLoaders.system;
viewLoaders.system = () => Promise.all([systemBase(), loadDomainList()]);

$('enableMailtm').onclick = () => busyClick($('enableMailtm'), async () => {
  const list = await (await send('POST', '/domains/mailtm')).json();
  renderDomains(list);
  say(t('mailtmAdded', list.filter(d => d.provider === 'mailtm' && usable(d)).length), true);
});
$('checkDomains').onclick = () => busyClick($('checkDomains'), async () => {
  renderDomains(await (await send('POST', '/domains/check')).json());
  say(t('checkedDone'), true);
});
$('domainForm').onsubmit = e => {
  e.preventDefault();
  submitForm($('domainForm'), async () => {
    const added = await (await send('POST', '/domains', {name: $('newDomain').value})).json();
    $('domainForm').reset();
    await loadDomainList();
    say(t(added.status === 'broken' ? 'domainAddedBroken' : 'domainAdded', added.name), added.status !== 'broken');
  });
};
langHooks.push(() => { if (ready && view === 'system') run(loadDomainList); });
