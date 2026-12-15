// Admin console: user management and system maintenance.
let users = [];
let activeUser = null;    // id of the user open in the Users tab
const detailTab = {current: 'profile'};   // Profile / Reset password switch in the user detail

// ---- Users (admin) ---------------------------------------------------------------------
function userRow(u) {
  const mine = me && me.user && me.user.id === u.id;
  return activatable(h('li', {class: 'urow' + (u.id === activeUser ? ' on' : ''), 'data-id': u.id,
    'aria-current': u.id === activeUser ? 'true' : null, onclick: () => {
    activeUser = u.id;
    for (const li of $('userList').children) {
      li.classList.toggle('on', +li.dataset.id === u.id);
      li.toggleAttribute('aria-current', +li.dataset.id === u.id);
    }
    renderUserDetail();
  }},
    h('span', {class: 'avatar'}, (u.display_name || u.username)[0]),
    h('strong', {}, u.display_name || u.username, ' ',
      h('span', {class: 'badge' + (u.role === 'admin' ? '' : ' user')}, roleLabel(u.role)),
      !u.active && [' ', h('span', {class: 'badge off'}, t('disabled'))],
      mine && [' ', h('span', {class: 'badge user'}, t('you'))]),
    h('span', {class: 'who'}, `@${u.username}${u.email ? ' · ' + u.email : ''}`),
    h('span', {class: 'meta'}, t('counts', u.key_count, u.address_count))));
}

function renderUserDetail(newSecret) {
  const u = users.find(x => x.id === activeUser);
  const box = $('userDetail');
  $('userTitle').textContent = u ? '@' + u.username : t('pickUser');
  if (!u) { box.replaceChildren(h('p', {class: 'note'}, t('pickUserHint'))); return; }
  const keysRoot = h('div');
  const profile = profileForm(u, {
    admin: true,
    onSaved: async () => { await loadUsers(); await loadMe(); },
    onDeleted: async () => {
      if (!confirm(t('confirmDelUser', u.username))) return;
      await send('DELETE', `/users/${u.id}`);
      activeUser = null;
      await loadUsers();
      say(t('userDeleted'), true);
    },
  });
  const self = me.user && me.user.id === u.id;   // own password is changed in "My account"
  box.replaceChildren(self ? profile : segmented([
    ['profile', 'profile', profile],
    ['password', 'resetPassword', passwordForm(u, {reset: true})],
  ], detailTab), keysRoot);
  const keys = mountKeys(keysRoot, u.id);
  if (newSecret) keys.showNewKey(newSecret, t('userCreated'));
}

async function loadUsers(newSecret) {
  if (!users.length) $('userList').replaceChildren(h('li', {class: 'note'}, t('loading')));
  users = await getJson('/users');
  $('userTotal').textContent = users.length;
  $('userList').replaceChildren(...(users.length ? users.map(userRow) : [h('li', {class: 'note'}, t('noUsers'))]));
  if (!users.some(u => u.id === activeUser)) activeUser = null;
  renderUserDetail(newSecret);
}
viewLoaders.users = () => loadUsers();

$('newUser').onclick = () => { $('userForm').hidden = !$('userForm').hidden; };
$('userForm').onsubmit = e => {
  e.preventDefault();
  submitForm($('userForm'), async () => {
    const res = await (await send('POST', '/users', {
      username: $('nu-username').value, display_name: $('nu-name').value,
      email: $('nu-email').value, role: $('nu-role').value,
      password: $('nu-password').value || null,
    })).json();
    const firstUser = !me.auth_required;   // the API locks behind this key from now on
    if (firstUser) setKey(res.key.key);
    $('userForm').reset();
    $('userForm').hidden = true;
    activeUser = res.user.id;
    await loadMe();
    await loadUsers(res.key.key);
  });
};

// ---- System (cleanup + totals) ---------------------------------------------------------
async function loadSystem() {
  const [addresses, list] = await Promise.all([getJson('/addresses'), getJson('/users')]);
  $('statUsers').textContent = list.length;
  $('statAdmins').textContent = list.filter(u => u.role === 'admin' && u.active).length;
  $('statAddresses').textContent = addresses.length;
}
viewLoaders.system = loadSystem;
$('cleanupForm').onsubmit = e => {
  e.preventDefault();
  submitForm($('cleanupForm'), async () => {
    const days = +$('cleanupDays').value;
    if (!confirm(t('confirmCleanup', days))) return;
    const res = await (await send('POST', '/cleanup', {days})).json();
    await viewLoaders.system();   // totals and domain counts
    say(t('cleanedN', res.deleted), true);
  });
};

langHooks.push(() => {
  if (ready && view === 'users') run(() => loadUsers());
});
