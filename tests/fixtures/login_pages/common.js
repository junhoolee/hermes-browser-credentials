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
// The default error text is in the page's own language (the ja/ and de/ copies differ from the main pages in text only).
const FAIL_TEXT = {ko: '비밀번호가 올바르지 않습니다.', ja: 'パスワードが正しくありません。', de: 'Das Passwort ist falsch.'};
function fail(msg) {
  const e = $('#err');
  e.textContent = msg || FAIL_TEXT[document.documentElement.lang] || FAIL_TEXT.ko;
  e.hidden = false;
}
