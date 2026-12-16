// Admin console: user management and system maintenance.
let users = [];           // the users on the current page
let activeUser = null;    // id of the user open in the Users tab
let activeDetail = null;  // that user's record (they may be on another page than the one shown)
const userPager = makePager(() => loadUsers());
$('userList').after(userPager.el);
const detailTab = {current: 'profile'};   // Profile / Reset password switch in the user detail

// ---- Users (admin) ---------------------------------------------------------------------
function userRow(u) {
  const mine = me && me.user && me.user.id === u.id;
  const name = h('strong', {'aria-current': u.id === activeUser ? 'true' : null}, u.display_name || u.username, ' ',
    h('span', {class: 'badge' + (u.role === 'admin' ? '' : ' user')}, roleLabel(u.role)),
    !u.active && [' ', h('span', {class: 'badge off'}, t('disabled'))],
    mine && [' ', h('span', {class: 'badge user'}, t('you'))]);
  return activatable(h('li', {class: 'urow' + (u.id === activeUser ? ' on' : ''), 'data-id': u.id, onclick: () => {
    activeUser = u.id;
    activeDetail = u;
    markCurrent($('userList'), li => +li.dataset.id === u.id);
    renderUserDetail();
  }},
    h('span', {class: 'avatar', 'aria-hidden': 'true'}, (u.display_name || u.username)[0]),
    name,
    h('span', {class: 'who'}, `@${u.username}${u.email ? ' · ' + u.email : ''}`),
    h('span', {class: 'meta'}, t('counts', u.key_count, u.address_count))), name);
}

function renderUserDetail(newSecret) {
  const u = activeDetail;
  const box = $('userDetail');
  $('userTitle').textContent = u ? '@' + u.username : t('pickUser');
  if (!u) { box.replaceChildren(h('p', {class: 'note'}, t('pickUserHint'))); return; }
  const keysRoot = h('div');
  const profile = profileForm(u, {
    admin: true,
    onSaved: async () => { await loadUsers(); await loadMe(); },
    onDeleted: async () => {
      if (!await askConfirm({title: t('cfDelUser'), message: t('confirmDelUser', u.username),
        confirm: t('delUser'), typed: u.username})) return;
      await send('DELETE', `/users/${u.id}`);
      activeUser = null;
      await loadUsers();   // stays on this page, or steps back if it is now empty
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
  users = (await fetchPage(userPager, '/users')).items;
  $('userTotal').textContent = userPager.total;
  $('userList').replaceChildren(...(users.length ? users.map(userRow) : [h('li', {class: 'note'}, t('noUsers'))]));
  await refreshActive();
  renderUserDetail(newSecret);
}
// Keep the open user's detail fresh even when they are not on the page being shown.
async function refreshActive() {
  if (activeUser == null) { activeDetail = null; return; }
  activeDetail = users.find(u => u.id === activeUser) || await getJson(`/users/${activeUser}`).catch(() => null);
  if (!activeDetail) activeUser = null;   // deleted meanwhile
}
viewLoaders.users = () => loadUsers();

// "+ New user" opens the create form in a modal; it starts empty every time.
const userDialog = $('userDialog');
function openUserDialog() {
  const form = $('userForm');
  form.reset();
  markInvalid(form, formBox(form), [], false);
  formBox(form).textContent = '';
  userDialog.showModal();
  $('nu-username').focus();
}
$('newUser').onclick = openUserDialog;
// Back to the "+ New user" button when the modal closes (unless the user detail took focus).
userDialog.addEventListener('close', () => {
  if (!document.activeElement || document.activeElement === document.body) $('newUser').focus();
});
$('nuClose').onclick = $('nuCancel').onclick = () => userDialog.close();
// Esc closes too, but not while the request is running (its result would land nowhere).
userDialog.addEventListener('cancel', e => { if ($('userForm').getAttribute('aria-busy') === 'true') e.preventDefault(); });
// A click on the backdrop closes it. The dialog's own padding is also `e.target === dialog`, so
// compare with its box instead.
userDialog.addEventListener('click', e => {
  if (e.target !== userDialog || $('userForm').getAttribute('aria-busy') === 'true') return;
  const r = userDialog.getBoundingClientRect();
  if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) userDialog.close();
});
$('userForm').onsubmit = e => {
  e.preventDefault();
  submitForm($('userForm'), async () => {
    if (!me.auth_required && !await askConfirm({title: t('cfFirstUser'), message: t('confirmFirstUser'),
      confirm: t('createUser'), danger: false})) return;
    const res = await (await send('POST', '/users', {
      username: $('nu-username').value, display_name: $('nu-name').value,
      email: $('nu-email').value, role: $('nu-role').value,
      password: $('nu-password').value || null,
    })).json();
    const firstUser = !me.auth_required;   // the API locks behind this key from now on
    if (firstUser) setKey(res.key.key);
    userDialog.close();
    activeUser = res.user.id;
    userPager.offset = 0;   // newest first: the new user is at the top
    await loadMe();
    await loadUsers(res.key.key);   // opens the new user, with their key to copy
  });
};

// ---- System (cleanup + totals) ---------------------------------------------------------
async function loadSystem() {
  const stats = await getJson('/stats');   // counts only: no list is downloaded for the totals
  $('statUsers').textContent = stats.users;
  $('statAdmins').textContent = stats.admins;
  $('statAddresses').textContent = stats.addresses;
}
viewLoaders.system = loadSystem;
$('cleanupForm').onsubmit = e => {
  e.preventDefault();
  submitForm($('cleanupForm'), async () => {
    const days = +$('cleanupDays').value;
    const all = days === 0;
    if (!await askConfirm({title: t('cfCleanup'), message: t(all ? 'confirmCleanupAll' : 'confirmCleanup', days),
      confirm: t('cleanup'), typed: all ? t('typedAll') : ''})) return;
    const res = await (await send('POST', '/cleanup', {days})).json();
    await viewLoaders.system();   // totals and domain counts
    say(t('cleanedN', res.deleted), true);
  });
};

langHooks.push(() => {
  userPager.render();
  if (ready && view === 'users') run(() => loadUsers());
});
