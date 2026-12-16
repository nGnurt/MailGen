// Shared helpers, translations, themes and view switching. Loaded first.
const $ = id => document.getElementById(id);

// Everything dynamic goes through textContent / text nodes: mail content is untrusted.
function el(tag, text, onclick, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (onclick) e.onclick = ev => { ev.stopPropagation(); tag === 'button' ? busyClick(e, onclick) : run(onclick); };
  if (cls) e.className = cls;
  return e;
}
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'onclick') e.onclick = ev => {
      ev.stopPropagation();
      tag === 'button' ? busyClick(e, () => v(ev)) : run(() => v(ev));
    };
    else if (k === 'onsubmit') {
      e.noValidate = true;   // forms.js validates instead of the browser bubbles
      e.onsubmit = ev => { ev.preventDefault(); submitForm(e, () => v(ev)); };
    }
    else if (k in e) e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.flat().filter(c => c != null && c !== false));
  return e;
}
const PASSWORD_MIN = 8;
const getKey = () => sessionStorage.getItem('key') || '';
const setKey = key => sessionStorage.setItem('key', key);
function goLogin() { sessionStorage.removeItem('key'); location.replace('/login'); }
const homeFor = role => role === 'admin' ? '/admin' : '/';
async function api(path, opts = {}) {
  const r = await fetch('/api' + path, {...opts, headers: {'Content-Type': 'application/json', 'X-API-Key': getKey()}});
  if (r.status === 401 && PAGE !== 'auth') goLogin();   // missing, expired or revoked credentials
  if (!r.ok) throw apiError(r.status, await r.json().catch(() => ({})));
  return r;
}
// An Error that also names the inputs it is about (their name= attribute), so forms can mark them.
const fieldErr = (message, ...fields) => Object.assign(new Error(message), {fields});
function apiError(status, body) {
  const fields = Array.isArray(body.detail) ? body.detail.map(d => d.loc && d.loc[d.loc.length - 1]).filter(Boolean) : [];
  return fieldErr(errorText(status, body), ...fields);
}

// ---- readable errors --------------------------------------------------------------------
// Server messages are English/technical: map the known ones to the current language.
const SERVER_ERRORS = {
  'Wrong username or password': 'errLogin', 'Too many attempts, try again later': 'errThrottle',
  'Username already exists': 'errTaken', 'Current password is wrong': 'errCurrentPw',
  'Cannot remove the last active admin': 'errLastAdmin', 'Create the first admin before opening registration': 'errNoAdmin',
  'Only admins can change role or status': 'errForbidden', 'Not allowed': 'errForbidden', 'Cần quyền quản trị': 'errForbidden',
  'Domain already exists': 'errDomainTaken', 'Domain not found': 'errNotFound',
  'No usable mail domain left: all are switched off or broken': 'errNoDomain',
  'This domain is switched off, broken or unknown': 'errDomainOff',
  'The mail provider for this domain is not responding': 'errProvider', 'mail.tm is not responding': 'errProvider',
  'User not found': 'errNotFound', 'Không tìm thấy địa chỉ': 'errNotFound', 'Key not found or already revoked': 'errNotFound',
};
const FIELD_LABELS = {username: 'username', password: 'password', new_password: 'newPassword', display_name: 'displayName',
  email: 'email', name: 'keyName', count: 'count', label: 'label', days: 'cleanupDays', ttl_days: 'ttl', q: 'search'};
function fieldError(d) {
  const field = d.loc ? d.loc[d.loc.length - 1] : '';
  const label = FIELD_LABELS[field] ? t(FIELD_LABELS[field]) : field;
  if (d.type === 'string_too_short' && /password/.test(field)) return t('pwShort', d.ctx.min_length);
  if (d.type === 'string_too_short') return `${label}: ${t('tooShort', d.ctx.min_length)}`;
  if (d.type === 'string_too_long') return `${label}: ${t('tooLong', d.ctx.max_length)}`;
  if (field === 'username') return t('badUsername');
  if (field === 'name' && d.type === 'value_error') return t('badDomain');
  if (field === 'email') return t('badEmail');
  return `${label}: ${t('badValue')}`;
}
function errorText(status, body) {
  if (Array.isArray(body.detail)) return body.detail.map(fieldError).join(' · ');
  if (SERVER_ERRORS[body.detail]) return t(SERVER_ERRORS[body.detail]);
  if (status >= 500 || !body.detail) return t('errServer');
  return body.detail;
}
const send = (method, path, body) => api(path, {method, body: body === undefined ? undefined : JSON.stringify(body)});
const getJson = async path => (await api(path)).json();

// ---- feedback & busy state --------------------------------------------------------------
let msgBox = null;   // message area of the form being submitted; otherwise the page status line
function say(msg, ok) {
  const box = msgBox && msgBox.isConnected ? msgBox : $('status');
  box.textContent = msg;
  box.classList.toggle('ok', !!ok);
}
// Runs fn and shows any error; returns the error (or undefined) so callers can react to it.
async function run(fn) {
  try { say(''); await fn(); }
  catch (e) { say(t('error') + (e instanceof TypeError ? t('errNetwork') : e.message)); return e; }
}
let msgSeq = 0;
// Point the inputs the server rejected (matched by name=) at the form message and flag them invalid.
function markInvalid(form, box, fields, focus = true) {
  const ids = c => (c.getAttribute('aria-describedby') || '').split(' ').filter(x => x && x !== box.id);
  for (const c of form.querySelectorAll('[aria-invalid]')) {
    c.removeAttribute('aria-invalid');
    const rest = ids(c);
    rest.length ? c.setAttribute('aria-describedby', rest.join(' ')) : c.removeAttribute('aria-describedby');
  }
  const bad = (fields || []).map(f => form.querySelector(`[name="${f}"]`)).filter(Boolean);
  for (const c of bad) {
    c.setAttribute('aria-invalid', 'true');
    c.setAttribute('aria-describedby', [...ids(c), box.id].join(' '));
  }
  if (focus && bad.length) bad[0].focus();
}
// The form's own message line (created on first use, right under its buttons).
function formBox(form) {
  let box = form.querySelector('.form-msg');
  if (!box) {
    box = h('p', {class: 'status form-msg', role: 'status', id: 'form-msg-' + (++msgSeq)});
    const actions = form.querySelector('.row');
    actions ? actions.after(box) : form.append(box);
  }
  return box;
}
// Submit a form once: validate it, lock its buttons while the request runs and report inside the form.
async function submitForm(form, fn) {
  if (form.getAttribute('aria-busy') === 'true') return;
  form.noValidate = true;   // our messages (page language, all fields at once) replace the browser bubbles
  const box = formBox(form);
  const back = document.activeElement;
  const buttons = [...form.querySelectorAll('button')];
  form.setAttribute('aria-busy', 'true');
  buttons.forEach(b => { b.disabled = true; });
  $('status').textContent = '';
  const outer = msgBox;
  msgBox = box;
  let err;
  try { err = await run(() => { validateForm(form); return fn(); }); } finally {
    msgBox = outer;
    form.removeAttribute('aria-busy');
    buttons.forEach(b => { b.disabled = false; });
    // A confirm dialog may have handed focus back while the buttons were still locked.
    if (document.activeElement === document.body && back && back.isConnected) back.focus();
  }
  markInvalid(form, box, err && err.fields);
}
// A button that starts a request: ignore repeat clicks until it finishes.
async function busyClick(btn, fn) {
  if (btn.getAttribute('aria-busy') === 'true') return;
  btn.setAttribute('aria-busy', 'true');
  try { await run(fn); } finally { btn.removeAttribute('aria-busy'); }
}
// ---- pagination ------------------------------------------------------------------------
// Every list endpoint answers {items, total, limit, offset}, 5 items per page by default.
const PAGE_SIZE = 5;
// A pager for one list: `load` re-reads the list (it calls fetchPage with this pager).
// `pg.el` holds the Previous / Next buttons and "1–5 / 23"; it hides when one page is enough.
function makePager(load) {
  const info = h('span', {'aria-live': 'polite'});
  const move = step => async () => { pg.offset = Math.max(0, pg.offset + step * pg.limit); await load(); };
  const prev = h('button', {type: 'button', class: 'small', onclick: move(-1)});
  const next = h('button', {type: 'button', class: 'small', onclick: move(1)});
  const pg = {limit: PAGE_SIZE, offset: 0, total: 0, el: h('div', {class: 'pager', hidden: true}, info, h('div', {class: 'row'}, prev, next))};
  pg.render = () => {
    const to = Math.min(pg.offset + pg.limit, pg.total);
    pg.el.hidden = pg.total <= pg.limit && pg.offset === 0;
    info.textContent = t('pageInfo', pg.total ? pg.offset + 1 : 0, to, pg.total);
    prev.textContent = t('prev'); next.textContent = t('next');
    prev.disabled = pg.offset === 0;
    next.disabled = to >= pg.total;
  };
  return pg;
}
// One page of `path` (extra query `params` kept). If the page became empty (its last items were
// deleted), step back to the new last page.
async function fetchPage(pg, path, params = {}) {
  const get = () => getJson(`${path}?${new URLSearchParams({...params, limit: pg.limit, offset: pg.offset})}`);
  let res = await get();
  if (!res.items.length && res.total && pg.offset >= res.total) {
    pg.offset = Math.floor((res.total - 1) / pg.limit) * pg.limit;
    res = await get();
  }
  pg.total = res.total;
  pg.render();
  return res;
}
// A list row that opens something on click: reachable and usable from the keyboard too.
// The row stays a list item; its main text (target) is the keyboard button, so screen readers
// still hear "list, N items" and the row's own checkboxes/buttons are not nested inside a button.
function activatable(row, target) {
  target.classList.add('opener');
  target.tabIndex = 0;
  target.setAttribute('role', 'button');
  target.addEventListener('keydown', ev => {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    ev.preventDefault();
    row.click();
  });
  return row;
}
// Highlight the open row and tell assistive tech which one it is.
function markCurrent(list, isCurrent) {
  for (const li of list.children) {
    const on = isCurrent(li);
    li.classList.toggle('on', on);
    const opener = li.querySelector('.opener');
    if (opener) on ? opener.setAttribute('aria-current', 'true') : opener.removeAttribute('aria-current');
  }
}
// Arrow keys / Home / End move between the tabs of a tablist (WAI-ARIA tabs pattern).
function arrowTabs(list) {
  list.addEventListener('keydown', e => {
    const tabs = [...list.querySelectorAll('[role=tab]')].filter(b => !b.hidden);
    const i = tabs.indexOf(document.activeElement);
    const next = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1}[e.key];
    if (i < 0 || next === undefined) return;
    e.preventDefault();
    const tab = tabs[(next + tabs.length) % tabs.length];
    tab.focus();
    tab.click();
  });
}
async function copy(text) {
  await navigator.clipboard.writeText(text);
  say(t('copied') + text, true);
}
const fmtDate = iso => iso ? new Date(iso).toLocaleString(lang === 'vi' ? 'vi-VN' : 'en-GB') : t('never');

// ---- translations ---------------------------------------------------------------------
const I18N = {
  en: {apiKey: 'API key', loading: 'Loading…',
    domain: 'Domain', domainAuto: 'Automatic (healthy domains)', statDomains: 'Usable domains', domains: 'Mail domains',
    domainsHelp: 'New addresses only use domains that are on and healthy. If one breaks, the others take over automatically. MX records are re-checked every few hours.',
    checkNow: 'Check now', addDomain: 'Add a domain', domainPh: 'e.g. mail.example.com', add: 'Add',
    stOk: 'Working', stBroken: 'Broken', stUnknown: 'Not checked', stLocal: 'Local', domainOff: 'Off',
    turnOn: 'Turn on', turnOff: 'Turn off', noDomains: 'No domains yet. Add one below.',
    confirmDelDomain: (n, c) => `Remove ${n} from MailGen? No new addresses will use it. Its ${c} existing address(es) and their mail are kept.`,
    confirmLastDomain: n => `${n} is the only usable domain. Switching it off means nobody can create new addresses until another domain works. Switch it off?`,
    newTab: '(opens in a new tab)',
    ttl: 'Expires after', days: n => `${n} days`, expiresAt: 'Expires',
    expiresDays: n => `expires in ${n} day${n === 1 ? '' : 's'}`, expiresHours: n => `expires in ${n} h`, expiresNow: 'expired',
    tabHistory: 'History', search: 'Search', searchBtn: 'Search', historyPh: 'Address, creator or label',
    historyHelp: 'Every address ever created, including ones that expired or were deleted. Addresses delete themselves (with their mail) when they expire; this record stays so you can trace them.',
    hAddress: 'Address', hCreator: 'Created by', hCreated: 'Created', hExpires: 'Expires', hStatus: 'Status', hMail: 'Mail',
    allStatus: 'All', onlyDeleted: 'Removed', stActive: 'Active', stExpired: 'Expired', stDeleted: 'Deleted', stCleanup: 'Cleaned up',
    byWho: n => `by ${n}`, byPurge: 'removed automatically', prev: 'Previous', next: 'Next', pageInfo: (a, b, n) => `${a}–${b} of ${n}`,
    noHistory: 'No addresses created yet.', noMatch: 'Nothing matches this search.',
    required: 'required', range: (a, b) => `enter a whole number from ${a} to ${b}`, cancel: 'Cancel',
    typeToConfirm: x => `Type “${x}” to confirm`, typedAll: 'DELETE',
    cfDelAddr: 'Delete this address?', cfDelSel: 'Delete the selected addresses?', cfRevoke: 'Revoke this API key?',
    cfDelUser: 'Delete this user?', cfDelDomain: 'Remove this domain?', cfLastDomain: 'Switch off the last domain?',
    cfCleanup: 'Clean up old addresses?', cfChanges: 'Save these changes?', cfResetPw: 'Reset this password?',
    cfFirstUser: 'Create the first user?',
    confirmDemote: n => `“${n}” will lose admin rights and can no longer open the admin console.`,
    confirmDisable: n => `“${n}” will be signed out everywhere and cannot sign in or use their API keys until you turn them back on.`,
    confirmResetPw: n => `Give “${n}” this new password? They will be signed out on every device.`,
    confirmFirstUser: 'This user becomes the admin, and from now on the API only opens with their key. Copy the key shown next before leaving the page.',
    confirmCleanupAll: 'Days = 0 deletes EVERY address of every user, with all their mail. This cannot be undone.',
    domainMeta: (c, last, chk) => `${c} address${c === 1 ? '' : 'es'} · last mail: ${last} · checked: ${chk}`,
    oneLeft: 'Only one domain is usable. Add a backup domain so new addresses keep working if it breaks.',
    noneLeft: 'No usable domain: nobody can create addresses. Fix a domain or add a new one.',
    dtLocal: 'Local domain (Mailpit): not checked', dtNxdomain: 'The domain does not exist (NXDOMAIN).',
    dtNoMx: 'No MX record: mail cannot be delivered.', dtNotCloudflare: mx => `MX does not point to Cloudflare Email Routing: ${mx}`,
    useMailtm: 'Use free mail.tm domains', mailtmAdded: n => `mail.tm connected: ${n} usable domain(s).`,
    dtMailtm: 'Hosted by mail.tm: mail is read through the mail.tm API.', dtMailtmGone: 'mail.tm no longer offers this domain.',
    dtMailtmOff: 'mail.tm has disabled this domain.', creditText: 'Free temporary mailboxes provided by',
    errProvider: 'The free mail provider (mail.tm) is not responding. Try again, or pick another domain.',
    checkedDone: 'Domains checked', domainAdded: n => `Added ${n}`,
    domainAddedBroken: n => `Added ${n}, but its MX check failed, so it is not used yet. Point its MX to Cloudflare Email Routing, then press “Check now”.`,
    errDomainTaken: 'That domain is already in the list.', errNoDomain: 'No usable mail domain: ask an admin to fix or add one.',
    errDomainOff: 'That domain is switched off or broken. Pick another one or use Automatic.',
    badDomain: 'Enter a domain you own, e.g. mail.example.com. Public providers such as gmail.com are not allowed.', skip: 'Skip to content',
    confirmDelOne: a => `Delete ${a} and all its mail?`, pwHint: `At least ${PASSWORD_MIN} characters`, pwHintOptional: `Optional · at least ${PASSWORD_MIN} characters`,
    errLogin: 'Wrong username or password.', errThrottle: 'Too many failed attempts. Wait a few minutes and try again.',
    errTaken: 'That username is taken. Pick another one.', errCurrentPw: 'Your current password is not correct.',
    errLastAdmin: 'You cannot remove the last active admin.', errNoAdmin: 'Registration opens once an admin account exists.',
    errForbidden: 'You do not have permission to do this.', errNotFound: 'It no longer exists. Refresh and try again.',
    errServer: 'The server had a problem. Try again in a moment.', errNetwork: 'Cannot reach the server. Check your connection.',
    tooShort: n => `needs at least ${n} characters`, tooLong: n => `can be at most ${n} characters`,
    badUsername: 'Username: 3–32 characters, only a–z, 0–9, dot, dash or underscore.',
    badEmail: 'Enter a valid email, e.g. name@example.com.', badValue: 'invalid value', logout: 'Log out', count: 'Count', label: 'Label (optional)', labelPh: 'e.g. signup-test',
    create: 'Create addresses', csv: 'Export CSV', addresses: 'Addresses', refresh: 'Refresh',
    pick: 'Select an address to view its inbox', none: 'No addresses yet. Press “Create addresses”.',
    selectAll: 'Select page', delSel: n => `Delete selected (${n})`, confirmDel: n => `Delete ${n} address(es) and their mail?`, deletedN: n => `Deleted ${n}`,
    theme: 'Colour theme', th_vivid: 'Vivid', th_soft: 'Soft', th_lagoon: 'Lagoon', th_sunset: 'Sunset', th_graphite: 'Graphite',
    inbox: 'Inbox', copy: 'Copy', del: 'Delete', copied: 'Copied: ', error: 'Error: ', noSubject: '(no subject)',
    noMail: 'No mail yet. Press Refresh to check again.',
    signIn: 'Sign in', signUp: 'Create account', password: 'Password', password2: 'Repeat password',
    haveNoAccount: 'No account yet?', haveAccount: 'Already have an account?', useKey: 'Sign in with an API key',
    pwMismatch: 'Passwords do not match', changePassword: 'Change password', setPassword: 'Set a password',
    resetPassword: 'Reset password', currentPassword: 'Current password', newPassword: 'New password',
    pwChanged: 'Password changed. Other sessions were signed out.', pwReset: 'Password reset. The user was signed out everywhere.', pwShort: n => `Password needs at least ${n} characters`, welcome: 'Welcome back',
    tabMail: 'Mailboxes', tabAccount: 'My account', tabUsers: 'Users', close: 'Close',
    newUserHelp: 'The user gets an API key straight away; it is shown once, right after you create them. Without a password they can only sign in with that key.', tabSystem: 'System', adminBadge: 'Admin',
    statUsers: 'Users', statAdmins: 'Active admins', statAddresses: 'Addresses (all users)',
    maintenance: 'Maintenance', cleanupDays: 'Delete addresses older than (days)', cleanup: 'Clean up', cleanedN: n => `Removed ${n} address(es)`,
    confirmCleanup: d => `Delete all addresses older than ${d} day(s), with their mail?`,
    profile: 'Profile', apiKeys: 'API keys', username: 'Username', displayName: 'Display name', email: 'Email',
    role: 'Role', roleAdmin: 'Admin', roleUser: 'User', active: 'Active', save: 'Save', saved: 'Saved',
    keyName: 'Key name (optional)', createKey: 'Create key', revoke: 'Revoke', revokedBadge: 'Revoked',
    keyNew: 'New key. Copy it now, it will not be shown again.', noKeys: 'No API keys.',
    confirmRevoke: 'Revoke this key? Apps using it stop working.', never: 'never', createdAt: 'Created', lastUsed: 'Last used',
    rootNote: 'You are using the server API_KEY (full admin). It has no profile or personal keys; create a user to get one.',
    openNote: 'Open mode: no API key or user exists yet. Creating the first user makes them admin and locks the API behind their key.',
    users: 'Users', newUser: 'New user', createUser: 'Create user', pickUser: 'Select a user', noUsers: 'No users yet.',
    pickUserHint: 'Select a user on the left to edit their profile and keys.', disabled: 'Disabled', you: 'you',
    delUser: 'Delete user', confirmDelUser: n => `Delete user “${n}” and revoke all their keys? Their addresses are kept.`,
    userCreated: 'User created. Copy the key below now.', userDeleted: 'User deleted', counts: (k, a) => `${k} key${k === 1 ? '' : 's'} · ${a} address${a === 1 ? '' : 'es'}`},
  vi: {apiKey: 'API key', loading: 'Đang tải…',
    domain: 'Domain', domainAuto: 'Tự động (domain còn tốt)', statDomains: 'Domain dùng được', domains: 'Domain nhận thư',
    domainsHelp: 'Địa chỉ mới chỉ dùng domain đang bật và còn tốt. Nếu một domain hỏng, các domain còn lại tự động gánh thay. Bản ghi MX được kiểm tra lại vài giờ một lần.',
    checkNow: 'Kiểm tra ngay', addDomain: 'Thêm domain', domainPh: 'vd: mail.example.com', add: 'Thêm',
    stOk: 'Hoạt động', stBroken: 'Hỏng', stUnknown: 'Chưa kiểm tra', stLocal: 'Nội bộ', domainOff: 'Đã tắt',
    turnOn: 'Bật', turnOff: 'Tắt', noDomains: 'Chưa có domain. Thêm ở bên dưới.',
    confirmDelDomain: (n, c) => `Gỡ ${n} khỏi MailGen? Địa chỉ mới sẽ không dùng nó nữa. ${c} địa chỉ đã có và thư của chúng vẫn được giữ.`,
    confirmLastDomain: n => `${n} là domain khả dụng duy nhất. Tắt nó thì không ai tạo được địa chỉ mới cho tới khi có domain khác hoạt động. Vẫn tắt?`,
    newTab: '(mở trong tab mới)',
    ttl: 'Hết hạn sau', days: n => `${n} ngày`, expiresAt: 'Hết hạn',
    expiresDays: n => `còn ${n} ngày`, expiresHours: n => `còn ${n} giờ`, expiresNow: 'đã hết hạn',
    tabHistory: 'Lịch sử', search: 'Tìm kiếm', searchBtn: 'Tìm', historyPh: 'Địa chỉ, người tạo hoặc nhãn',
    historyHelp: 'Mọi địa chỉ từng được tạo, kể cả đã hết hạn hoặc đã xoá. Địa chỉ tự xoá (cùng thư) khi hết hạn; bản ghi này vẫn được giữ để tra cứu.',
    hAddress: 'Địa chỉ', hCreator: 'Người tạo', hCreated: 'Ngày tạo', hExpires: 'Hết hạn', hStatus: 'Trạng thái', hMail: 'Thư',
    allStatus: 'Tất cả', onlyDeleted: 'Đã gỡ', stActive: 'Đang dùng', stExpired: 'Hết hạn', stDeleted: 'Đã xoá', stCleanup: 'Đã dọn',
    byWho: n => `bởi ${n}`, byPurge: 'tự động xoá', prev: 'Trước', next: 'Sau', pageInfo: (a, b, n) => `${a}–${b} / ${n}`,
    noHistory: 'Chưa có địa chỉ nào được tạo.', noMatch: 'Không có kết quả phù hợp.',
    required: 'bắt buộc', range: (a, b) => `nhập số nguyên từ ${a} đến ${b}`, cancel: 'Huỷ',
    typeToConfirm: x => `Gõ “${x}” để xác nhận`, typedAll: 'XOA',
    cfDelAddr: 'Xoá địa chỉ này?', cfDelSel: 'Xoá các địa chỉ đã chọn?', cfRevoke: 'Thu hồi API key này?',
    cfDelUser: 'Xoá người dùng này?', cfDelDomain: 'Gỡ domain này?', cfLastDomain: 'Tắt domain cuối cùng?',
    cfCleanup: 'Dọn địa chỉ cũ?', cfChanges: 'Lưu các thay đổi này?', cfResetPw: 'Đặt lại mật khẩu này?',
    cfFirstUser: 'Tạo người dùng đầu tiên?',
    confirmDemote: n => `“${n}” sẽ mất quyền quản trị và không vào được trang quản trị nữa.`,
    confirmDisable: n => `“${n}” sẽ bị đăng xuất khỏi mọi nơi, không đăng nhập hay dùng API key được cho tới khi bạn bật lại.`,
    confirmResetPw: n => `Đặt mật khẩu mới này cho “${n}”? Họ sẽ bị đăng xuất trên mọi thiết bị.`,
    confirmFirstUser: 'Người dùng này sẽ là quản trị, và từ giờ API chỉ mở bằng key của họ. Hãy chép key hiện ra ngay sau đó trước khi rời trang.',
    confirmCleanupAll: 'Số ngày = 0 sẽ xoá MỌI địa chỉ của mọi người dùng cùng toàn bộ thư. Không hoàn tác được.',
    domainMeta: (c, last, chk) => `${c} địa chỉ · thư gần nhất: ${last} · kiểm tra: ${chk}`,
    oneLeft: 'Chỉ còn một domain dùng được. Hãy thêm domain dự phòng để vẫn tạo được địa chỉ nếu nó hỏng.',
    noneLeft: 'Không còn domain nào dùng được: không ai tạo được địa chỉ. Hãy sửa hoặc thêm domain.',
    dtLocal: 'Domain nội bộ (Mailpit): không kiểm tra', dtNxdomain: 'Domain không tồn tại (NXDOMAIN).',
    dtNoMx: 'Không có bản ghi MX: thư không gửi tới được.', dtNotCloudflare: mx => `MX không trỏ về Cloudflare Email Routing: ${mx}`,
    useMailtm: 'Dùng domain miễn phí của mail.tm', mailtmAdded: n => `Đã kết nối mail.tm: ${n} domain dùng được.`,
    dtMailtm: 'Do mail.tm cung cấp: thư được đọc qua API của mail.tm.', dtMailtmGone: 'mail.tm không còn cung cấp domain này.',
    dtMailtmOff: 'mail.tm đã tắt domain này.', creditText: 'Hộp thư tạm miễn phí cung cấp bởi',
    errProvider: 'Nhà cung cấp mail miễn phí (mail.tm) không phản hồi. Hãy thử lại hoặc chọn domain khác.',
    checkedDone: 'Đã kiểm tra domain', domainAdded: n => `Đã thêm ${n}`,
    domainAddedBroken: n => `Đã thêm ${n}, nhưng kiểm tra MX thất bại nên chưa được dùng. Trỏ MX về Cloudflare Email Routing rồi bấm “Kiểm tra ngay”.`,
    errDomainTaken: 'Domain này đã có trong danh sách.', errNoDomain: 'Không còn domain nào dùng được: hãy báo admin sửa hoặc thêm domain.',
    errDomainOff: 'Domain này đang tắt hoặc bị hỏng. Hãy chọn domain khác hoặc để Tự động.',
    badDomain: 'Hãy nhập domain bạn sở hữu, vd: mail.example.com. Không dùng được nhà cung cấp công cộng như gmail.com.', skip: 'Bỏ qua tới nội dung',
    confirmDelOne: a => `Xoá ${a} và toàn bộ thư của nó?`, pwHint: `Tối thiểu ${PASSWORD_MIN} ký tự`, pwHintOptional: `Không bắt buộc · tối thiểu ${PASSWORD_MIN} ký tự`,
    errLogin: 'Sai tên đăng nhập hoặc mật khẩu.', errThrottle: 'Sai quá nhiều lần. Hãy đợi vài phút rồi thử lại.',
    errTaken: 'Tên đăng nhập đã có người dùng. Hãy chọn tên khác.', errCurrentPw: 'Mật khẩu hiện tại không đúng.',
    errLastAdmin: 'Không thể bỏ quyền quản trị cuối cùng đang hoạt động.', errNoAdmin: 'Chỉ đăng ký được sau khi đã có tài khoản quản trị.',
    errForbidden: 'Bạn không có quyền làm việc này.', errNotFound: 'Mục này không còn tồn tại. Hãy làm mới rồi thử lại.',
    errServer: 'Máy chủ gặp sự cố. Hãy thử lại sau giây lát.', errNetwork: 'Không kết nối được máy chủ. Hãy kiểm tra mạng.',
    tooShort: n => `cần tối thiểu ${n} ký tự`, tooLong: n => `tối đa ${n} ký tự`,
    badUsername: 'Tên đăng nhập: 3–32 ký tự, chỉ gồm a–z, 0–9, dấu chấm, gạch ngang hoặc gạch dưới.',
    badEmail: 'Email không hợp lệ, ví dụ: ten@example.com.', badValue: 'giá trị không hợp lệ', logout: 'Đăng xuất', count: 'Số lượng', label: 'Nhãn (tuỳ chọn)', labelPh: 'vd: signup-test',
    create: 'Tạo địa chỉ', csv: 'Xuất CSV', addresses: 'Địa chỉ', refresh: 'Làm mới',
    pick: 'Chọn một địa chỉ để xem hộp thư', none: 'Chưa có địa chỉ nào. Bấm “Tạo địa chỉ”.',
    selectAll: 'Chọn cả trang', delSel: n => `Xoá đã chọn (${n})`, confirmDel: n => `Xoá ${n} địa chỉ và thư của chúng?`, deletedN: n => `Đã xoá ${n}`,
    theme: 'Tông màu', th_vivid: 'Rực rỡ', th_soft: 'Dịu', th_lagoon: 'Biển', th_sunset: 'Hoàng hôn', th_graphite: 'Than chì',
    inbox: 'Hộp thư', copy: 'Chép', del: 'Xoá', copied: 'Đã chép: ', error: 'Lỗi: ', noSubject: '(không tiêu đề)',
    noMail: 'Chưa có thư. Bấm Làm mới để kiểm tra lại.',
    signIn: 'Đăng nhập', signUp: 'Tạo tài khoản', password: 'Mật khẩu', password2: 'Nhập lại mật khẩu',
    haveNoAccount: 'Chưa có tài khoản?', haveAccount: 'Đã có tài khoản?', useKey: 'Đăng nhập bằng API key',
    pwMismatch: 'Mật khẩu nhập lại không khớp', changePassword: 'Đổi mật khẩu', setPassword: 'Đặt mật khẩu',
    resetPassword: 'Đặt lại mật khẩu', currentPassword: 'Mật khẩu hiện tại', newPassword: 'Mật khẩu mới',
    pwChanged: 'Đã đổi mật khẩu. Các phiên đăng nhập khác đã bị đăng xuất.', pwReset: 'Đã đặt lại mật khẩu. Người dùng bị đăng xuất khỏi mọi nơi.', pwShort: n => `Mật khẩu tối thiểu ${n} ký tự`, welcome: 'Chào mừng trở lại',
    tabMail: 'Địa chỉ', tabAccount: 'Tài khoản', tabUsers: 'Người dùng', close: 'Đóng',
    newUserHelp: 'Người dùng được cấp API key ngay; key chỉ hiện một lần, ngay sau khi tạo. Không đặt mật khẩu thì họ chỉ đăng nhập được bằng key đó.', tabSystem: 'Hệ thống', adminBadge: 'Quản trị',
    statUsers: 'Người dùng', statAdmins: 'Quản trị đang hoạt động', statAddresses: 'Địa chỉ (mọi người dùng)',
    maintenance: 'Bảo trì', cleanupDays: 'Xoá địa chỉ cũ hơn (ngày)', cleanup: 'Dọn dẹp', cleanedN: n => `Đã xoá ${n} địa chỉ`,
    confirmCleanup: d => `Xoá mọi địa chỉ cũ hơn ${d} ngày, cùng thư của chúng?`,
    profile: 'Hồ sơ', apiKeys: 'API key', username: 'Tên đăng nhập', displayName: 'Tên hiển thị', email: 'Email',
    role: 'Vai trò', roleAdmin: 'Quản trị', roleUser: 'Người dùng', active: 'Đang hoạt động', save: 'Lưu', saved: 'Đã lưu',
    keyName: 'Tên key (tuỳ chọn)', createKey: 'Tạo key', revoke: 'Thu hồi', revokedBadge: 'Đã thu hồi',
    keyNew: 'Key mới. Hãy chép ngay, sẽ không hiện lại lần nữa.', noKeys: 'Chưa có API key.',
    confirmRevoke: 'Thu hồi key này? Ứng dụng đang dùng nó sẽ ngừng hoạt động.', never: 'chưa bao giờ', createdAt: 'Tạo lúc', lastUsed: 'Dùng gần nhất',
    rootNote: 'Bạn đang dùng API_KEY của máy chủ (toàn quyền quản trị). Khoá này không có hồ sơ hay key riêng; hãy tạo người dùng để có.',
    openNote: 'Chế độ mở: chưa có API key hay người dùng nào. Người dùng đầu tiên sẽ là quản trị và API sẽ bị khoá sau key của họ.',
    users: 'Người dùng', newUser: 'Người dùng mới', createUser: 'Tạo người dùng', pickUser: 'Chọn một người dùng', noUsers: 'Chưa có người dùng.',
    pickUserHint: 'Chọn một người dùng bên trái để sửa hồ sơ và key.', disabled: 'Đã khoá', you: 'bạn',
    delUser: 'Xoá người dùng', confirmDelUser: n => `Xoá người dùng “${n}” và thu hồi mọi key của họ? Địa chỉ của họ được giữ lại.`,
    userCreated: 'Đã tạo người dùng. Hãy chép key bên dưới ngay.', userDeleted: 'Đã xoá người dùng', counts: (k, a) => `${k} key · ${a} địa chỉ`}
};
let lang = localStorage.getItem('lang') in I18N ? localStorage.getItem('lang') : 'en';
const t = (k, ...a) => { const v = I18N[lang][k]; return typeof v === 'function' ? v(...a) : v; };
let ready = false;      // set once the first load has run
const langHooks = [];   // other files register re-render callbacks here

function applyLang() {
  document.documentElement.lang = lang;
  for (const e of document.querySelectorAll('[data-i18n]')) e.textContent = t(e.dataset.i18n);
  for (const e of document.querySelectorAll('[data-i18n-ph]')) e.placeholder = t(e.dataset.i18nPh);
  for (const e of document.querySelectorAll('[data-i18n-aria]')) e.setAttribute('aria-label', t(e.dataset.i18nAria));
  for (const b of document.querySelectorAll('[data-lang]')) b.setAttribute('aria-pressed', b.dataset.lang === lang);
  labelThemes();
  langHooks.forEach(fn => fn());
}

// ---- themes ---------------------------------------------------------------------------
// Palettes: [bg, surface, sunk, text, muted, edge, shadow, blue, lime, coral, ok, navy, focus, danger, link]
// Checked for WCAG AA: white text on blue/coral >= 4.5, danger/link text >= 4.5 and edge >= 3 on bg/surface/sunk.
const KEYS = ['bg', 'surface', 'sunk', 'text', 'muted', 'edge', 'shadow', 'blue', 'lime', 'coral', 'ok', 'navy', 'focus', 'danger', 'link'];
const THEMES = {
  vivid: {off: [6, 4],
    light: ['#eef2ff','#ffffff','#dfe7ff','#0b1437','#55608a','#0b1437','#0b1437','#1f5bff','#c8f31d','#d14130','#0a7a43','#0b1437','#1f5bff','#b8392a','#1d56f2'],
    dark: ['#070b22','#0f1738','#0b1230','#eaf0ff','#93a0d6','#4a62d6','#000000','#2d66ff','#c8f31d','#c25141','#5ee09b','#0b1437','#c8f31d','#ff6a55','#4a7bff']},
  soft: {off: [4, 3],
    light: ['#f2f4f8','#ffffff','#e8ecf4','#1b2340','#5f6884','#2a3358','#2a3358','#3f5bd0','#d3e48a','#c05141','#1f7a4d','#1b2340','#3f5bd0','#ae493b','#3f5bd0'],
    dark: ['#0d1020','#151a30','#10152a','#e6eaf7','#8d98c0','#5f688b','#05070f','#4565d8','#d3e48a','#b25a4c','#5ee09b','#1b2340','#c9dc7c','#f07a67','#657fdf']},
  lagoon: {off: [6, 4],
    light: ['#ecf7f6','#ffffff','#d6eeec','#0a2a2e','#4b6b6e','#0a2a2e','#0a2a2e','#0d8282','#ffd23f','#cc483b','#0a7a43','#0a2a2e','#0e8a8a','#b54035','#0c7373'],
    dark: ['#061a1c','#0c2a2d','#082123','#e4f7f6','#7fb0b2','#1f7d80','#000000','#0e8282','#ffd23f','#b8584b','#5ee09b','#0a2a2e','#ffd23f','#ff7a68','#12a3a3']},
  sunset: {off: [6, 4],
    light: ['#fff4ea','#ffffff','#ffe5d0','#2b1409','#7a5a48','#2b1409','#2b1409','#d3420e','#ffc83d','#b3202a','#0a7a43','#2b1409','#e8480f','#b3202a','#bc3a0c'],
    dark: ['#1a0d07','#28150c','#200f08','#ffeede','#c79c82','#a8512c','#000000','#c94c1f','#ffc83d','#bf5050','#5ee09b','#2b1409','#ffc83d','#ff6b6b','#ec5a24']},
  graphite: {off: [6, 4],
    light: ['#f4f4f2','#ffffff','#e9e9e5','#141414','#666660','#141414','#141414','#141414','#ffe14d','#da3628','#0a7a43','#141414','#141414','#c03023','#141414'],
    dark: ['#0e0e0e','#181818','#121212','#f1f1ee','#9a9a94','#676763','#000000','#2a2a2a','#ffe14d','#c25144','#5ee09b','#141414','#ffe14d','#ff6b5a','#ffe14d']}
};
const darkQuery = matchMedia('(prefers-color-scheme: dark)');
let theme = localStorage.getItem('theme') in THEMES ? localStorage.getItem('theme') : 'vivid';
function applyTheme() {
  const th = THEMES[theme], vals = darkQuery.matches ? th.dark : th.light, st = document.documentElement.style;
  KEYS.forEach((k, i) => st.setProperty('--' + k, vals[i]));
  st.setProperty('--off-lg', th.off[0] + 'px'); st.setProperty('--off-md', th.off[1] + 'px');
  for (const b of $('themes').children) b.setAttribute('aria-pressed', b.dataset.theme === theme);
  setDot($('themeMenu').querySelector('.dot'), theme);
  document.querySelector('meta[name=theme-color]').content = vals[7];
}
function setDot(dot, id) {
  const l = THEMES[id].light;
  dot.style.setProperty('--c1', l[7]); dot.style.setProperty('--c2', l[8]);
}
function labelThemes() {
  $('themeName').textContent = t('th_' + theme);
  $('themeMenu').querySelector('summary').setAttribute('aria-label', t('theme'));
  for (const b of $('themes').children) b.lastChild.textContent = t('th_' + b.dataset.theme);
}
function buildThemeMenu() {
  for (const id of Object.keys(THEMES)) {
    const dot = h('i', {class: 'dot'});
    setDot(dot, id);
    $('themes').append(h('button', {type: 'button', 'data-theme': id, onclick: () => {
      theme = id; localStorage.setItem('theme', id); applyTheme(); labelThemes(); $('themeMenu').open = false;
    }}, dot, h('span')));
  }
  document.addEventListener('click', e => { if (!$('themeMenu').contains(e.target)) $('themeMenu').open = false; });
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $('themeMenu').open = false; });
  darkQuery.addEventListener('change', applyTheme);
}

// ---- views ----------------------------------------------------------------------------
const viewLoaders = {};   // name -> function, registered by mail.js / admin.js
const PAGE = document.body.dataset.page;      // 'user' or 'admin': each role has its own UI
let view = document.body.dataset.home;
function showView(name) {
  view = name;
  for (const s of document.querySelectorAll('.view')) s.hidden = s.id !== 'view-' + name;
  for (const b of document.querySelectorAll('.tabs [data-view]')) {
    b.setAttribute('aria-selected', b.dataset.view === name);
    b.tabIndex = b.dataset.view === name ? 0 : -1;
  }
  history.replaceState(null, '', '#' + name);   // reload keeps the open tab
  run(() => viewLoaders[name]?.());
}

function boot() {
  buildThemeMenu();
  applyTheme();
  for (const b of document.querySelectorAll('[data-lang]')) b.onclick = () => {
    lang = b.dataset.lang; localStorage.setItem('lang', lang); applyLang();
  };
  for (const b of document.querySelectorAll('.tabs [data-view]')) {
    const panel = $('view-' + b.dataset.view);
    b.id = 'tab-' + b.dataset.view;
    b.setAttribute('aria-controls', panel.id);
    panel.setAttribute('role', 'tabpanel');
    panel.setAttribute('aria-labelledby', b.id);
    b.onclick = () => showView(b.dataset.view);
  }
  for (const list of document.querySelectorAll('.tabs')) arrowTabs(list);
  applyLang();
  if (PAGE === 'auth') return;
  $('who').onclick = () => showView('account');
  $('logout').onclick = () => busyClick($('logout'), async () => {
    await send('POST', '/logout').catch(() => {});
    goLogin();
  });
  start();
}
// Reload identity first (decides which tabs exist), then the current view.
async function start() {
  const fromUrl = location.hash.slice(1);
  if (fromUrl && $('view-' + fromUrl)) view = fromUrl;
  await run(loadMe);
  if (me && (me.role === 'admin') !== (PAGE === 'admin')) {   // wrong UI for this role
    location.replace(homeFor(me.role));
    return;
  }
  showView(view);
  ready = true;
}
