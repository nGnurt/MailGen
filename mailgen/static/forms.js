// Client-side form validation and the confirmation dialog. Loaded right after core.js.
// The server stays the source of truth: these checks mirror its rules so mistakes show up
// before a round trip, in the page language, on the exact field.

// ---- validation -------------------------------------------------------------------------
// Same rules as the server (mailgen/users_api.py, mailgen/config.py).
const RULES = {
  username: v => /^[a-z0-9][a-z0-9._-]{2,31}$/.test(v.trim().toLowerCase()) || t('badUsername'),
  domain: v => {
    const d = v.trim().toLowerCase().replace(/\.$/, '');
    if (!/^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(d) || d.length > 253) return t('badDomain');
    return !PUBLIC_PROVIDERS.has(d) || t('badDomain');
  },
  email: v => /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.trim()) || t('badEmail'),
};
const PUBLIC_PROVIDERS = new Set(['gmail.com', 'googlemail.com', 'outlook.com', 'hotmail.com', 'live.com', 'msn.com',
  'yahoo.com', 'icloud.com', 'me.com', 'aol.com', 'proton.me', 'protonmail.com', 'gmx.com', 'mail.com', 'yandex.com']);

const labelOf = c => (c.closest('label')?.querySelector('span')?.textContent || c.name).trim();
const checkable = c => c.name && !c.disabled && c.type !== 'checkbox' && c.type !== 'hidden' && c.matches('input, select, textarea');

// Message for one control, or '' when it is fine. Empty optional fields are always fine.
function problem(c) {
  if (!c.value.trim()) return c.required ? `${labelOf(c)}: ${t('required')}` : '';
  return lengthProblem(c) || numberProblem(c) || ruleProblem(c) || matchProblem(c);
}
function lengthProblem(c) {
  const n = c.value.length;
  if (c.minLength > 0 && n < c.minLength) {
    return c.type === 'password' ? t('pwShort', c.minLength) : `${labelOf(c)}: ${t('tooShort', c.minLength)}`;
  }
  return c.maxLength > 0 && n > c.maxLength ? `${labelOf(c)}: ${t('tooLong', c.maxLength)}` : '';
}
function numberProblem(c) {
  if (c.type !== 'number') return '';
  const n = Number(c.value), lo = c.min === '' ? -Infinity : +c.min, hi = c.max === '' ? Infinity : +c.max;
  return Number.isInteger(n) && n >= lo && n <= hi ? '' : `${labelOf(c)}: ${t('range', c.min, c.max)}`;
}
function ruleProblem(c) {
  const rule = RULES[c.dataset.validate || (c.type === 'email' ? 'email' : '')];
  const res = rule ? rule(c.value) : true;
  return res === true ? '' : res;
}
function matchProblem(c) {
  const other = c.dataset.match && c.form.querySelector(`[name="${c.dataset.match}"]`);
  return other && other.value !== c.value ? t('pwMismatch') : '';
}

// Check every named control; throws a fieldErr naming all bad fields (submitForm marks them).
function validateForm(form) {
  const bad = [...form.elements].filter(checkable).map(c => [c, problem(c)]).filter(([, msg]) => msg);
  if (bad.length) throw fieldErr(bad.map(([, msg]) => msg).join(' · '), ...bad.map(([c]) => c.name));
}

// Live feedback: flag a field when the user leaves it, clear the flag as soon as it is fixed.
function liveCheck(ev, onLeave) {
  const c = ev.target, form = c.form;
  if (!form || !checkable(c) || form.getAttribute('aria-busy') === 'true') return;
  const flagged = c.getAttribute('aria-invalid') === 'true';
  if (!onLeave && !flagged) return;
  if (onLeave && !flagged && !c.value) return;   // do not nag about fields only tabbed through
  const msg = problem(c);
  if (!msg && !flagged) return;
  const box = formBox(form);
  const bad = [...form.querySelectorAll('[aria-invalid=true]')].filter(x => x !== c).map(x => x.name);
  if (msg) bad.push(c.name);
  markInvalid(form, box, bad, false);
  const msgs = bad.map(n => problem(form.querySelector(`[name="${n}"]`))).filter(Boolean);
  box.classList.remove('ok');
  box.textContent = msgs.length ? t('error') + msgs.join(' · ') : '';
}
// Browser bubbles would block the submit event before our checks run: switch them off up front
// (forms built later by h() get the same in core.js).
for (const f of document.forms) f.noValidate = true;
document.addEventListener('focusout', ev => liveCheck(ev, true));
document.addEventListener('input', ev => liveCheck(ev, false));

// ---- confirmation dialog ----------------------------------------------------------------
// askConfirm({title, message, confirm, danger, typed}) -> Promise<boolean>.
// `typed`: the user must type this exact text first (for actions that wipe a lot at once).
let dlg = null;
function confirmDialog() {
  if (dlg) return dlg;
  const title = h('h2', {id: 'cf-title'});
  const body = h('p', {id: 'cf-body'});
  const typedHint = h('span');
  const typed = h('input', {autocomplete: 'off', spellcheck: false, autocapitalize: 'none'});
  const typedField = h('label', {class: 'cf-typed'}, typedHint, typed);
  const cancel = h('button', {type: 'button', value: 'cancel'});
  const ok = h('button', {type: 'submit', value: 'ok'});
  const form = h('form', {method: 'dialog'}, title, body, typedField, h('div', {class: 'row cf-acts'}, cancel, ok));
  const box = h('dialog', {class: 'confirm', 'aria-labelledby': 'cf-title', 'aria-describedby': 'cf-body'}, form);
  cancel.onclick = () => box.close('cancel');
  document.body.append(box);
  dlg = {box, title, body, typedField, typedHint, typed, cancel, ok};
  return dlg;
}

function askConfirm({title, message, confirm: confirmText, danger = true, typed = ''}) {
  if (typeof HTMLDialogElement !== 'function') return Promise.resolve(window.confirm(message));
  const d = confirmDialog();
  const back = document.activeElement;
  d.title.textContent = title;
  d.body.textContent = message;
  d.cancel.textContent = t('cancel');
  d.ok.textContent = confirmText;
  d.ok.className = danger ? 'danger solid' : 'primary';
  d.typedField.hidden = !typed;
  d.typed.value = '';
  d.typedHint.textContent = t('typeToConfirm', typed);
  d.ok.disabled = !!typed;
  d.typed.oninput = () => { d.ok.disabled = d.typed.value.trim() !== typed; };
  d.box.returnValue = '';
  return new Promise(resolve => {
    d.box.addEventListener('close', () => {
      if (back && back.isConnected) back.focus();
      resolve(d.box.returnValue === 'ok');
    }, {once: true});
    d.box.showModal();
    (typed ? d.typed : danger ? d.cancel : d.ok).focus();   // risky actions: the safe button is the default
  });
}
