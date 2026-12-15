// Login and register pages. A session token is kept like an API key: sessionStorage "key".
async function post(path, body) {
  const r = await fetch('/api' + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw apiError(r.status, data);
  return data;
}
const enter = (token, role) => { setKey(token); location.replace(homeFor(role)); };

$('loginForm')?.addEventListener('submit', e => {
  e.preventDefault();
  submitForm(e.currentTarget, async () => {
    const res = await post('/login', {username: $('username').value, password: $('password').value});
    enter(res.token, res.role);
  });
});

$('keyForm')?.addEventListener('submit', e => {
  e.preventDefault();
  submitForm(e.currentTarget, async () => {
    const key = $('apikey').value;
    const r = await fetch('/api/me', {headers: {'X-API-Key': key}});
    if (!r.ok) throw new Error(r.status === 401 ? t('errLogin') : errorText(r.status, await r.json().catch(() => ({}))));
    enter(key, (await r.json()).role);
  });
});

$('registerForm')?.addEventListener('submit', e => {
  e.preventDefault();
  submitForm(e.currentTarget, async () => {
    if ($('password').value.length < PASSWORD_MIN) throw fieldErr(t('pwShort', PASSWORD_MIN), 'password');
    if ($('password').value !== $('password2').value) throw fieldErr(t('pwMismatch'), 'password2');
    const res = await post('/register', {
      username: $('username').value, display_name: $('name').value,
      email: $('email').value, password: $('password').value,
    });
    enter(res.token, res.role);
  });
});
