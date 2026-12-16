// Shared by both UIs: identity (/api/me), profile form, API keys, "My account" view.
let me = null;            // {username, role, user, auth_required} from /api/me

const roleLabel = role => t(role === 'admin' ? 'roleAdmin' : 'roleUser');

async function loadMe() {
  me = null;
  renderMe();
  me = await getJson('/me');
  renderMe();
}
function renderMe() {
  const who = $('who');
  who.hidden = !me;
  if (me) {   // role is already clear from the page itself (Admin badge / user UI)
    who.textContent = (me.user && me.user.display_name) || me.username;
    who.title = '@' + me.username;
  }
}

// ---- reusable pieces -------------------------------------------------------------------
let uid = 0;   // unique ids for aria-describedby / aria-controls
const nextId = prefix => `${prefix}-${++uid}`;
// Labelled control; `hintKey` adds helper text shown before submitting, linked for screen readers.
function field(labelKey, control, hintKey) {
  if (!hintKey) return h('label', {}, h('span', {}, t(labelKey)), control);
  const id = nextId('hint');
  control.setAttribute('aria-describedby', id);
  return h('label', {}, h('span', {}, t(labelKey)), control, h('small', {class: 'hint', id}, t(hintKey)));
}

function profileForm(user, {admin, onSaved, onDeleted}) {
  const name = h('input', {name: 'display_name', value: user.display_name, maxLength: 80});
  const email = h('input', {name: 'email', type: 'email', value: user.email, maxLength: 120});
  const role = h('select', {name: 'role', disabled: !admin},
    ...['user', 'admin'].map(r => h('option', {value: r, selected: r === user.role}, roleLabel(r))));
  const active = h('input', {type: 'checkbox', checked: user.active, disabled: !admin});
  const save = async () => {
    // Taking access away (admin -> user, or switching the account off) asks first.
    const losses = [
      admin && user.role === 'admin' && role.value !== 'admin' && t('confirmDemote', user.username),
      admin && user.active && !active.checked && t('confirmDisable', user.username),
    ].filter(Boolean);
    if (losses.length && !await askConfirm({title: t('cfChanges'), message: losses.join(' '), confirm: t('save')})) return;
    const body = {display_name: name.value, email: email.value, ...(admin && {role: role.value, active: active.checked})};
    const saved = await (await send('PATCH', `/users/${user.id}`, body)).json();
    await onSaved(saved);
    say(t('saved'), true);
  };
  return h('form', {class: 'form', onsubmit: save},
    field('username', h('div', {class: 'ro'}, user.username)),
    field('displayName', name), field('email', email),
    admin && field('role', role),
    admin && h('label', {class: 'check'}, active, t('active')),
    h('div', {class: 'row'},
      h('button', {class: 'primary', type: 'submit'}, t('save')),
      onDeleted && h('button', {type: 'button', class: 'danger', onclick: onDeleted}, t('delUser'))));
}

// Segmented switcher: one panel visible at a time. `panels` = [[id, labelKey, node], ...];
// `state.current` remembers the choice across re-renders (e.g. language change).
function segmented(panels, state) {
  const base = nextId('seg');
  const bar = h('div', {class: 'seg', role: 'tablist'});
  const body = h('div', {role: 'tabpanel', id: base + '-panel'});
  const show = id => {
    state.current = id;
    for (const b of bar.children) {
      const on = b.dataset.id === id;
      b.setAttribute('aria-selected', on);
      b.tabIndex = on ? 0 : -1;   // roving tabindex: Tab enters the bar once, arrows move inside
      if (on) body.setAttribute('aria-labelledby', b.id);
    }
    body.replaceChildren(panels.find(p => p[0] === id)[2]);
  };
  for (const [id, key] of panels) {
    bar.append(h('button', {type: 'button', role: 'tab', id: `${base}-${id}`, 'aria-controls': body.id,
      'data-id': id, onclick: () => show(id)}, t(key)));
  }
  arrowTabs(bar);
  show(panels.some(p => p[0] === state.current) ? state.current : panels[0][0]);
  return h('div', {}, bar, body);
}

// Own password: needs the current one (if set). Admin reset of another user: `reset: true`.
function passwordForm(user, {reset = false} = {}) {
  const cur = h('input', {name: 'current_password', type: 'password', maxLength: 200, autocomplete: 'current-password', required: true});
  const pw = h('input', {name: 'new_password', type: 'password', minLength: PASSWORD_MIN, maxLength: 200, autocomplete: 'new-password', required: true});
  const pw2 = h('input', {name: 'password2', type: 'password', maxLength: 200, autocomplete: 'new-password', required: true,
    'data-match': 'new_password'});
  const askCurrent = !reset && user.has_password;
  const form = h('form', {class: 'form pwform', onsubmit: async () => {
    if (reset && !await askConfirm({title: t('cfResetPw'), message: t('confirmResetPw', user.username),
      confirm: t('resetPassword')})) return;
    await send('POST', `/users/${user.id}/password`, {current_password: askCurrent ? cur.value : '', new_password: pw.value});
    form.reset();
    say(t(reset ? 'pwReset' : 'pwChanged'), true);
  }},
    askCurrent && field('currentPassword', cur),
    field('newPassword', pw, 'pwHint'), field('password2', pw2),
    h('div', {class: 'row'}, h('button', {class: 'primary', type: 'submit'}, t('save'))));
  return form;
}

function mountKeys(root, userId) {
  const nameInput = h('input', {name: 'name', maxLength: 60});
  const banner = h('div');
  const list = h('ul', {class: 'keys'});
  const pager = makePager(() => refresh());

  async function refresh() {
    if (!list.children.length) list.replaceChildren(h('li', {class: 'note'}, t('loading')));
    const keys = (await fetchPage(pager, `/users/${userId}/keys`)).items;
    list.replaceChildren(...(keys.length ? keys.map(keyRow) : [h('li', {class: 'note'}, t('noKeys'))]));
  }
  function keyRow(k) {
    const dead = !!k.revoked_at;
    return h('li', {class: 'keyrow' + (dead ? ' dead' : '')},
      h('div', {}, h('strong', {}, k.name || '—'), ' ', h('code', {}, k.prefix + '…'), ' ',
        dead && h('span', {class: 'badge off'}, t('revokedBadge'))),
      h('div', {class: 'meta'}, `${t('createdAt')}: ${fmtDate(k.created_at)} · ${t('lastUsed')}: ${fmtDate(k.last_used_at)}`),
      !dead && h('button', {type: 'button', class: 'small', onclick: async () => {
        if (!await askConfirm({title: t('cfRevoke'), message: `${k.name || k.prefix + '…'}: ${t('confirmRevoke')}`,
          confirm: t('revoke')})) return;
        await send('DELETE', `/users/${userId}/keys/${k.id}`);
        await refresh();
      }}, t('revoke')));
  }
  function showNewKey(secret, message = t('keyNew')) {
    banner.replaceChildren(h('div', {class: 'newkey'}, h('p', {}, message), h('code', {}, secret),
      h('button', {type: 'button', class: 'small', onclick: () => copy(secret)}, t('copy'))));
  }
  const bar = h('form', {class: 'keybar', onsubmit: async () => {
    const created = await (await send('POST', `/users/${userId}/keys`, {name: nameInput.value})).json();
    nameInput.value = '';
    showNewKey(created.key);
    pager.offset = 0;   // newest first: the new key is on the first page
    await refresh();
  }}, field('keyName', nameInput), h('button', {class: 'primary', type: 'submit'}, t('createKey')));

  root.replaceChildren(bar, banner, list, pager.el);
  run(refresh);
  return {showNewKey};
}

// ---- My account ------------------------------------------------------------------------
const accountTab = {current: 'profile'};
function renderAccount() {
  const profile = $('accountProfile'), keys = $('accountKeys');
  if (!me) { profile.replaceChildren(); keys.replaceChildren(); return; }
  if (!me.user) {
    profile.replaceChildren(h('p', {class: 'note'}, t(me.auth_required ? 'rootNote' : 'openNote')));
    keys.replaceChildren();
    return;
  }
  profile.replaceChildren(segmented([
    ['profile', 'profile', profileForm(me.user, {admin: false, onSaved: async () => { await loadMe(); renderAccount(); }})],
    ['password', me.user.has_password ? 'changePassword' : 'setPassword', passwordForm(me.user)],
  ], accountTab));
  mountKeys(keys, me.user.id);
}
viewLoaders.account = async () => { await loadMe(); renderAccount(); };

langHooks.push(() => {
  renderMe();
  if (ready && view === 'account') renderAccount();
});
