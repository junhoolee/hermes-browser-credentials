// A stand-in for Aside's vault screen that RUNS the plugin's own `save` statement (browser_credentials/aside.py
// build_statement) in node, so the statement's JavaScript itself is tested, not a description of it.
//
//   node vault_screen.mjs <statement file> <items.json> [<lang> [<variant>]]   -> one JSON line on standard output
//
// The screen is a small document (elements with attributes, a CSS selector subset, input values) built the way
// Aside's vault extension builds its pages as read from the extension's code (the design's bundle scan); it is not
// measured on a real screen:
// - routes are hash routes of the popup page: `#/popup/vault` (the list, with the search box
//   `[data-slot="input-group"] input[data-slot="input-group-control"][aria-label]`), `#/popup/vault?mode=edit&
//   draftCategory=001` (a new login) and `#/popup/vault?id=<id>&mode=edit` (an item's edit form);
// - the edit form is `form#edit-form` with inputs named `title`, `loginPrimary.username`, `loginPrimary.password`,
//   `loginPrimary.urls.<n>.url`, then a `button[type=button]` that adds a website and, last, one that adds a section;
//   the Save button is outside the form: `button[type=submit][form=edit-form]`;
// - a new section holds a `button[type=button]` that opens a menu of 8 `[role=menuitem]` field kinds (string,
//   concealed, email, url, phone, date, monthYear, totp); totp adds one input to the section.
// Every visible word (labels, placeholders, aria-label, button and menu text) is Japanese (`ja`, the default) or
// German (`de`): the statement must need none of them. `variant`: `renamed` names the edit form's username input
// `loginPrimary.user` (a screen that changed); `menu7` gives the field menu 7 items.
// Save writes the item; going to the vault page again shows the list and drops an unsaved form. A click on anything
// the screen does not model throws, as the real screen would not match.
import fs from 'node:fs';
import vm from 'node:vm';

const [stmtFile, itemsFile, lang = 'ja', variant = ''] = process.argv.slice(2);
const T = {
  ja: {search: '項目を検索', name: '名前', user: 'ユーザー名', pass: 'パスワード', site: 'ウェブサイト', addSite: 'ウェブサイトを追加',
       addSection: 'セクションを追加', addField: 'フィールドを追加', save: '保存', cancel: 'キャンセル',
       kinds: ['テキスト', '非表示', 'メール', 'URL', '電話', '日付', '年月', 'ワンタイムパスワード']},
  de: {search: 'Einträge durchsuchen', name: 'Name', user: 'Benutzername', pass: 'Passwort', site: 'Webseite',
       addSite: 'Webseite hinzufügen', addSection: 'Abschnitt hinzufügen', addField: 'Feld hinzufügen',
       save: 'Speichern', cancel: 'Abbrechen',
       kinds: ['Text', 'Verborgen', 'E-Mail', 'URL', 'Telefon', 'Datum', 'Monat/Jahr', 'Einmalpasswort']},
}[lang];
if (!T) throw new Error('unknown lang ' + lang);

// --- a small document ------------------------------------------------------------------------------------------
const popup = 'chrome-extension://clcdgiameigmljcbkkcbjiljinmfkncl/popup.html';
let href = popup + '#/popup/vault';
const parseSel = (s) => s.split(',').map((x) => x.trim()).filter(Boolean).map((one) =>
  one.split(/\s+/).map((part) => {
    const m = part.match(/^(\*|[a-z]+)?((?:#[\w-]+)?)((?:\[[^\]]+\])*)$/i);
    if (!m) throw new Error('unsupported selector ' + part);
    const attrs = [...(m[3] || '').matchAll(/\[([\w-]+)(?:([\^$*]?=)"?([^"\]]*)"?)?(?:\s+i)?\]/g)]
      .map((a) => ({k: a[1], op: a[2] || null, v: a[3]}));
    return {tag: m[1] && m[1] !== '*' ? m[1].toUpperCase() : '', id: (m[2] || '').slice(1), attrs};
  }));
const matchOne = (e, p) => (!p.tag || e.tagName === p.tag) && (!p.id || e.getAttribute('id') === p.id)
  && p.attrs.every(({k, op, v}) => { const x = e.getAttribute(k); if (x === null) return false;
    return !op || (op === '=' && x === v) || (op === '^=' && x.startsWith(v)) || (op === '$=' && x.endsWith(v))
      || (op === '*=' && x.includes(v)); });
const matches = (e, chain) => { if (!matchOne(e, chain[chain.length - 1])) return false;
  let i = chain.length - 2;
  for (let a = e.parentElement; a && i >= 0; a = a.parentElement) if (matchOne(a, chain[i])) i--;
  return i < 0; };
class El {
  constructor(tag, attrs = {}, kids = [], text = '') {
    this.tagName = tag.toUpperCase(); this.attrs = {...attrs}; this.children = []; this.parentElement = null;
    this.text = text; this.value = attrs.value || ''; delete this.attrs.value;
    this.disabled = false; this.readOnly = false; this.onclick = null;
    kids.forEach((k) => this.append(k));
  }
  append(k) { k.parentElement = this; this.children.push(k); return k; }
  insertBefore(k, ref) { k.parentElement = this; this.children.splice(this.children.indexOf(ref), 0, k); return k; }
  remove() { const p = this.parentElement; if (p) p.children.splice(p.children.indexOf(this), 1); this.parentElement = null; }
  get isConnected() { let n = this; while (n.parentElement) n = n.parentElement; return n === doc.documentElement; }
  get ownerDocument() { return doc; }
  get type() { return this.attrs.type || (this.tagName === 'INPUT' ? 'text' : ''); }
  get hidden() { return 'hidden' in this.attrs; }
  get form() { let n = this.parentElement; while (n && n.tagName !== 'FORM') n = n.parentElement;
    return n || (this.attrs.form ? doc.getElementById(this.attrs.form) : null); }
  getAttribute(k) { return k in this.attrs ? String(this.attrs[k]) : null; }
  hasAttribute(k) { return k in this.attrs; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  getClientRects() { return this.isConnected ? [{width: 100, height: 20}] : []; }
  getBoundingClientRect() { return {width: 100, height: 20, right: 100, bottom: 20}; }
  descendants() { const out = []; const walk = (n) => { for (const c of n.children) { out.push(c); walk(c); } }; walk(this); return out; }
  querySelectorAll(sel) { const chains = parseSel(sel); return this.descendants().filter((e) => chains.some((c) => matches(e, c))); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { const chains = parseSel(sel);
    for (let n = this; n; n = n.parentElement) if (chains.some((c) => matches(n, c))) return n; return null; }
  get textContent() { return this.text + this.children.map((c) => c.textContent).join(''); }
  click() { if (!this.onclick) throw new Error('unmodelled click ' + this.tagName); this.onclick(); }
}
const doc = {readyState: 'complete', documentElement: new El('html')};
doc.body = doc.documentElement.append(new El('body'));
doc.querySelectorAll = (s) => doc.documentElement.querySelectorAll(s);
doc.querySelector = (s) => doc.documentElement.querySelector(s);
doc.getElementById = (id) => doc.documentElement.descendants().find((e) => e.getAttribute('id') === id) || null;
const getComputedStyle = (e) => ({display: e.hidden ? 'none' : 'block', visibility: 'visible', opacity: '1'});

// --- the vault screen ------------------------------------------------------------------------------------------
const items = JSON.parse(fs.readFileSync(itemsFile, 'utf8'));
const events = [], opened = [], typed = [];
let draft = null;  // {item (null for a new login), form}
const button = (attrs, text, onclick) => { const b = new El('button', {'data-slot': 'button', ...attrs}, [], text);
  b.onclick = onclick; return b; };
const route = () => { const h = new URL(href).hash; const [path, query = ''] = h.slice(1).split('?');
  return {path, q: new URLSearchParams(query)}; };

function render() {
  for (const c of [...doc.body.children]) c.remove();
  draft = null;
  const {path, q} = route();
  if (path !== '/popup/vault') return;
  if (q.get('mode') !== 'edit') {  // the list
    const group = new El('div', {'data-slot': 'input-group'}, [new El('input', {'data-slot': 'input-group-control',
      type: 'text', 'aria-label': T.search, placeholder: T.search})]);
    const list = new El('ul', {}, items.map((i) => new El('li', {}, [], i.title + ' ' + i.user)));
    doc.body.append(new El('main', {}, [group, list]));
    return;
  }
  let item = null;
  if (q.has('id')) { item = items.find((i) => i.id === q.get('id')); if (!item) return; opened.push(item.id); }
  else if (q.get('draftCategory') !== '001') return;
  const field = (name, label, value, type = 'text') => new El('label', {}, [new El('input', {name, type, value,
    placeholder: label, 'aria-label': label})], label);
  const urls = item ? (item.hidden_urls ? [''] : item.urls) : [''];
  const form = new El('form', {id: 'edit-form'}, [
    field('title', T.name, item ? item.title : ''),
    field(variant === 'renamed' ? 'loginPrimary.user' : 'loginPrimary.username', T.user, item ? item.user : ''),
    field('loginPrimary.password', T.pass, item ? '[redacted]' : '', 'password'),
    ...urls.map((u, k) => field(`loginPrimary.urls.${k}.url`, `${T.site} ${k + 1}`, u)),
  ]);
  form.append(button({type: 'button'}, T.addSite, () => { throw new Error('adding a website is not modelled'); }));
  const addSection = form.append(button({type: 'button'}, T.addSection, () => {
    const section = form.insertBefore(new El('section', {}), addSection);
    section.append(button({type: 'button'}, T.addField, () => openMenu(section)));
  }));
  const header = new El('header', {}, [
    button({type: 'button'}, T.cancel, () => { href = popup + '#/popup/vault'; render(); }),
    button({type: 'submit', form: 'edit-form'}, T.save, save)]);
  doc.body.append(new El('main', {}, [header, form]));
  draft = {item, form};
}

function openMenu(section) {
  const n = variant === 'menu7' ? 7 : 8;
  const menu = new El('div', {role: 'menu'});
  T.kinds.slice(0, n).forEach((k, i) => {
    const it = menu.append(new El('div', {role: 'menuitem'}, [], k));
    it.onclick = () => {
      menu.remove();
      if (i !== 7) throw new Error('field kind not modelled');
      section.append(new El('input', {name: `sections.0.fields.${section.children.length}.value`, type: 'text',
                                      placeholder: k}));
    };
  });
  doc.body.append(menu);
}

function save() {
  if (!draft) throw new Error('Save with no form');
  const val = (n) => { const e = draft.form.querySelector(`input[name="${n}"]`); return e ? e.value : undefined; };
  const otp = draft.form.querySelectorAll('section input').map((e) => e.value).filter(Boolean);
  if (!draft.item) {
    const it = {id: 'new-' + items.length, title: val('title'), user: val('loginPrimary.username'),
                urls: [val('loginPrimary.urls.0.url')], password: val('loginPrimary.password'), otp: otp[0] || ''};
    items.push(it); events.push({type: 'item_created', itemTitle: it.title, itemId: it.id});
  } else {
    draft.item.password = val('loginPrimary.password');
    events.push({type: 'item_updated', itemTitle: draft.item.title, itemId: draft.item.id});
  }
  href = popup + '#/popup/vault'; render();
}

const locate = (sel) => { const all = doc.querySelectorAll(sel);
  if (all.length !== 1) throw new Error('locator found ' + all.length + ': ' + sel); return all[0]; };
const tab = {
  targetId: 't1',
  async goto(url) { if (!url.startsWith(popup)) throw new Error('foreign page');
    href = url === popup ? popup + '#/popup/vault' : url; render(); },
  async close() {},
  async evaluate(expression) {
    return vm.runInNewContext(expression, {document: doc, location: {href}, URL, getComputedStyle}, {timeout: 1000});
  },
  async _sendToTarget() {},
  locator: (sel) => ({
    async fill(text) { const e = locate(sel); if (e.tagName !== 'INPUT') throw new Error('fill on ' + e.tagName);
      e.value = text; typed.push(e.getAttribute('name')); },
    async click() { locate(sel).click(); },
  }),
};
render();
const openTab = async () => tab;
const listBrowserTabs = async () => [{targetId: 't1', url: 'about:blank'}];

const line = fs.readFileSync(stmtFile, 'utf8').trim();
const marks = [];
const fakeConsole = {log: (s) => marks.push(String(s))};
const before = JSON.parse(JSON.stringify(items));
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
await new AsyncFunction('openTab', 'listBrowserTabs', 'sleep', 'console', line)(openTab, listBrowserTabs,
  async () => {}, fakeConsole);
const changed = items.filter((i, k) => !before[k] || before[k].password !== i.password).map((i) => i.id);
const otp = items.filter((i, k) => !before[k] && i.otp).map((i) => i.id);
// The screen when the statement ended (its `finally` closes the tab): measured, closing the tab right after an edit
// form (open, or closed with Cancel) leaves that form's user name in the profile's Sessions files.
process.stdout.write(JSON.stringify({marks, events, changed, otp, opened, typed,
  final_screen: route().q.get('mode') === 'edit' ? 'edit' : 'list'}) + '\n');
