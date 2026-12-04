// A stand-in for Aside's vault screen that RUNS the plugin's own `save` statement (secure_input/aside.py
// build_statement) in node, so the statement's JavaScript itself is tested, not a description of it.
//
//   node vault_screen.mjs <statement file> <items.json>      -> one JSON line on standard output
//
// Modelled, and from where:
// - the list filter: Aside's own code (AsidePasswordManager popup): a row is listed when the search text is a
//   lower-case substring of the title, of the user name or of any website address;
// - a list row is `link "<2 initials> <title> <user name>" [ref=eN]` (measured by earlier cards);
// - an opened item keeps the list on the left; its view screen shows one display text (the host) per address;
//   Edit turns it into a form whose snapshot lines are `textbox "<label>" [ref=eN] [placeholder="..."]: "<value>"`
//   with labels Name, Username, Password (value "[redacted]") and Website 1..N holding the stored addresses
//   (all measured on the real Aside vault screen, 2026-12-04); an item with `"hidden_urls": true` shows none;
// - Save writes; going to the vault page again shows the list with an empty search box and drops an unsaved
//   form. Nothing else (an unmodelled click throws, as the real screen would not match).
import fs from 'node:fs';

const [stmtFile, itemsFile] = process.argv.slice(2);
const line = fs.readFileSync(stmtFile, 'utf8').trim();
const items = JSON.parse(fs.readFileSync(itemsFile, 'utf8'));
const events = [];
const opened = [];
const ui = { screen: 'list', query: '', selected: null, draft: null, refs: {} };
const sleep = async () => {};

function listed() {
  const o = ui.query.trim().toLowerCase();
  if (!o) return items;
  return items.filter((i) => i.title.toLowerCase().includes(o) || i.user.toLowerCase().includes(o)
    || i.urls.some((u) => u.toLowerCase().includes(o)));
}

function snapshot() {
  let n = 10;
  ui.refs = {};
  const lines = ['- textbox "Search items" [ref=e1]'];
  for (const i of listed()) {
    const r = 'e' + (n++);
    ui.refs[r] = i;
    lines.push(`  - link "${i.title.slice(0, 2).toUpperCase()} ${i.title} ${i.user}" [ref=${r}]`);
  }
  const s = ui.selected;
  const shown = (u) => { try { return new URL(u).host; } catch (e) { return u; } };
  if (ui.screen === 'detail') {  // the view screen: a display text per address, not the stored address
    lines.push('    - form:', '      - button "Edit" [ref=e3]', `      - heading "${s.title}" [level=2]`,
               `      - button "Username ${s.user}" [ref=e4]`, '      - button "Password••••••••••••" [ref=e5]');
    if (!s.hidden_urls) for (const u of s.urls) lines.push('      - text: "Website"', `      - button "${shown(u)}" [ref=e6]`);
  }
  if (ui.screen === 'edit') {  // the edit form, as measured: textbox "<label>" [ref] [placeholder="..."]: "<value>"
    lines.push('    - form:', '      - button "Save" [ref=e3]',
               `        - textbox "Name" [ref=e4] [placeholder="Item name"]: "${s.title}"`,
               `        - textbox "Username" [ref=e5] [placeholder="username@example.com"]: "${s.user}"`,
               '        - textbox "Password" [ref=e6] [placeholder="Password"]: "[redacted]"');
    if (!s.hidden_urls) {
      s.urls.forEach((u, k) => lines.push(
        `        - textbox "Website ${k + 1}" [ref=e${7 + k}] [placeholder="https://example.com"]: "${u}"`));
    }
  }
  return { tree: lines.join('\n') };
}

const act = (role, name) => ({
  first() { return this; },
  async fill(text) {
    if (role === 'textbox' && name === 'Search items') { ui.query = text; ui.screen = 'list'; ui.selected = null; return; }
    if (!ui.draft) throw new Error('no form open for ' + name);
    ui.draft[name] = text;
  },
  async click() {
    if (role === 'button' && name === 'Add item') return;
    if (role === 'menuitem' && name === 'Login') { ui.screen = 'add'; ui.draft = {}; return; }
    if (role === 'button' && name === 'Cancel') {
      if (ui.screen !== 'edit' && ui.screen !== 'add') throw new Error('Cancel with no form open');
      ui.screen = ui.screen === 'edit' ? 'detail' : 'list'; ui.draft = null; return;
    }
    if (role === 'button' && name === 'Edit') {
      if (ui.screen !== 'detail') throw new Error('Edit with no item open');
      ui.screen = 'edit'; ui.draft = {}; return;
    }
    if (role === 'button' && name === 'Save') {
      if (ui.screen === 'add') {
        const it = { id: 'new-' + items.length, title: ui.draft.Name, user: ui.draft.Username,
                     urls: [ui.draft['Website 1']], password: ui.draft.Password };
        items.push(it); events.push({ type: 'item_created', itemTitle: it.title, itemId: it.id });
      } else if (ui.screen === 'edit') {
        ui.selected.password = ui.draft.Password;
        events.push({ type: 'item_updated', itemTitle: ui.selected.title, itemId: ui.selected.id });
      } else throw new Error('Save with no form');
      ui.screen = 'list'; ui.draft = null; return;
    }
    throw new Error('unmodelled click ' + role + ' ' + name);
  },
});

const tab = {
  targetId: 't1',
  async goto() { ui.screen = 'list'; ui.query = ''; ui.selected = null; ui.draft = null; },
  async close() {}, async evaluate() { return 1; }, async _sendToTarget() {},
  async snapshot() { return snapshot(); },
  getByRole: (role, opt) => act(role, opt && opt.name),
  locator: (ref) => ({
    async click() {
      const it = ui.refs[ref];
      if (!it) throw new Error('stale ref');
      ui.selected = it; ui.screen = 'detail'; opened.push(it.id);
    },
  }),
};
const openTab = async () => tab;
const listBrowserTabs = async () => [{ targetId: 't1', url: 'about:blank' }];

const marks = [];
const fakeConsole = { log: (s) => marks.push(String(s)) };
const before = JSON.parse(JSON.stringify(items));
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
await new AsyncFunction('openTab', 'listBrowserTabs', 'sleep', 'console', line)(openTab, listBrowserTabs, sleep, fakeConsole);
const changed = items.filter((i, k) => !before[k] || before[k].password !== i.password).map((i) => i.id);
// The screen when the statement ended (its `finally` closes the tab): measured, closing the tab right after an edit
// form (open, or closed with Cancel) leaves that form's user name in the profile's Sessions files.
process.stdout.write(JSON.stringify({ marks, events, changed, opened, searched: ui.query, final_screen: ui.screen }) + '\n');
