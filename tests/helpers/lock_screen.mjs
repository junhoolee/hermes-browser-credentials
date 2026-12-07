// Offline mock DOM, not a live Aside/browser/unlock. Executes generated JS and
// its evaluate expressions (not precomputed M_STATE markers).
import fs from 'node:fs';
import vm from 'node:vm';

const [statementFile, fixtureFile] = process.argv.slice(2);
const line = fs.readFileSync(statementFile, 'utf8');
const fixture = JSON.parse(fs.readFileSync(fixtureFile, 'utf8'));
const popup = 'chrome-extension://clcdgiameigmljcbkkcbjiljinmfkncl/popup.html';
const marks = [], events = [], navigated = [];
let elapsed = 0, submitted = false, opens = 0, closes = 0, evaluations = 0;
let href = 'about:blank', forcedScreen = null;
const current = () => forcedScreen || (submitted ? fixture.after : fixture.before) || fixture;
const screen = () => {
  const phase = current();
  return (phase.timeline || []).filter(s => elapsed >= s.at).at(-1) || phase;
};
function dom() {
  const s = screen();
  const doc = {readyState: s.readyState || 'complete'};
  const body = {ownerDocument: doc, parentElement: null, children: s.empty ? [] : [{}]};
  const form = {ownerDocument: doc, parentElement: body, hidden: !!s.hiddenForm};
  const fields = Array.from({length: s.passwords ?? 1}, () => ({
    ownerDocument: doc, parentElement: form, form: s.noForm ? null : form,
    hidden: !!s.hiddenPassword, disabled: !!s.disabled, readOnly: !!s.readOnly,
    type: 'password', autocomplete: s.autocomplete || '',
  }));
  const group = {ownerDocument: doc, parentElement: body, hidden: !!s.hiddenSearchGroup};
  const search = Array.from({length: s.searchControls ?? 0}, () => ({
    ownerDocument: doc, parentElement: group, type: s.searchType || 'text',
    hidden: !!s.hiddenSearch, disabled: !!s.disabledSearch, readOnly: !!s.readOnlySearch,
    closest: sel => sel === '[data-slot="input-group"]' ? group : null,
  }));
  const blocker = {ownerDocument: doc, parentElement: body};
  for (const e of [body, form, ...fields, group, ...search, blocker]) {
    e.isConnected = true;
    e.getClientRects = () => e.hidden ? [] : [{width: 100, height: 30}];
    e.getBoundingClientRect = () => ({width: e.hidden ? 0 : 100, height: 30});
    e.hasAttribute = name => name === 'inert' && !!s.inert;
    e.getAttribute = name => name === 'aria-hidden' ? (e.hidden ? 'true' : null)
      : name === 'autocomplete' ? e.autocomplete : null;
    e.setAttribute = (name, value) => {
      if (name === 'autocomplete') { e.autocomplete = value; events.push('autocomplete_' + value); }
    };
  }
  doc.body = body;
  doc.querySelectorAll = sel => {
    // These fixtures model the legacy password form/search, never keyless mode.
    if (sel === '*') return [body, form, ...fields, group, ...search];
    if (sel === 'button[data-slot="button"]') return [];
    if (sel === 'input[type=password]' || sel === 'input[type="password"]') return fields;
    if (sel === '[data-slot="input-group"] input[data-slot="input-group-control"][aria-label]') {
      return s.missingSearchLabel ? [] : search;
    }
    if (sel === 'form') return fields.length && !s.noForm ? [form] : [];
    if (sel === 'form,input,textarea') return [form, ...fields];
    if (sel.includes('aria-busy') || sel.includes('role=')) return s.blocker ? [blocker] : [];
    throw new Error('unmodelled DOM selector ' + sel);
  };
  return {document: doc, location: {href: s.href || href}, URL,
    getComputedStyle: e => ({display: e.hidden ? 'none' : 'block',
      visibility: 'visible', opacity: '1'})};
}
const tab = {
  targetId: 'fixture-target',
  async goto(url) { events.push('goto'); navigated.push(url); href = url; },
  async close() { closes++; },
  async evaluate(expression) {
    evaluations++;
    if (screen().evaluateError) throw new Error('offline evaluation failed');
    const result = vm.runInNewContext(expression, dom(), {timeout: 1000});
    if (expression.includes('setAttribute') && fixture.afterAutocomplete) forcedScreen = fixture.afterAutocomplete;
    return result;
  },
  async snapshot() { return {tree: screen().tree || '- heading "비밀번호로 잠금 해제"\n- form:\n  - textbox "계정 비밀번호"'}; },
  locator(selector) {
    if (selector !== 'input[type=password]') throw new Error('unmodelled locator');
    return {
      async fill() { events.push('fill'); },
      async press(key) { if (key !== 'Enter') throw new Error('unexpected key'); events.push('submit'); submitted = true; },
    };
  },
};
const openTab = async url => { opens++; await tab.goto(url); return tab; };
const listBrowserTabs = async () => [];
const sleep = async ms => { elapsed += ms; };
const fakeConsole = {log: text => marks.push(String(text))};
// Model the real protected-route guard: the requested /vault is redirected when locked.
const originalGoto = tab.goto;
tab.goto = async url => {
  await originalGoto(url);
  if (url.startsWith(popup)) href = screen().href || popup + '#/popup/authentication';
};
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
await new AsyncFunction('openTab', 'listBrowserTabs', 'sleep', 'console', line)(openTab, listBrowserTabs, sleep, fakeConsole);
process.stdout.write(JSON.stringify({marks, events, navigated, opens, closes, elapsed, evaluations}) + '\n');
