// Shared by the fake login pages: post what was typed, get {ok} back, move on.
async function post(kind, body) {
  const r = await fetch('api/' + kind, {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(body)});
  return (await r.json()).ok === true;
}
const $ = (s) => document.querySelector(s);
const show = (s) => { $(s).hidden = false; };
const hide = (s) => { $(s).hidden = true; };
const home = () => { location.href = 'home'; };
function fail(msg) {
  const e = $('#err');
  e.textContent = msg || '비밀번호가 올바르지 않습니다.';
  e.hidden = false;
}
