// Offline reconstructed UI, NOT Aside, a native dialog, or authentication.
// Real React DOM + linkedom selectors; only non-browser layout is shimmed.
// linkedom/react/react-dom resolve through NODE_PATH (the test passes ui/node_modules).
import fs from 'node:fs';
import vm from 'node:vm';
import {createRequire} from 'node:module';
const require = createRequire(import.meta.url);
const {parseHTML} = require('linkedom');
const React = require('react');
const {createRoot} = require('react-dom/client');
const {flushSync} = require('react-dom');
const [statementFile, fixtureFile] = process.argv.slice(2);
const line = fs.readFileSync(statementFile, 'utf8');
const fixture = JSON.parse(fs.readFileSync(fixtureFile, 'utf8'));
const {window, document} = parseHTML('<html><head></head><body><main id="root"></main></body></html>');
globalThis.window = window;
globalThis.document = document;
const h = React.createElement;
let elapsed = 0, evaluations = 0, opens = 0, closes = 0;
let href = 'about:blank', forced = null, last = null;
const marks = [], events = [];
const detached = [];
const current = () => {
  const phase = forced || fixture;
  return (phase.timeline || []).filter(x => elapsed >= x.at).at(-1) || phase;
};
const styleOf = e => ({display: e.hidden ? 'none' : (e.style?.display || 'block'),
  visibility: e.style?.visibility || 'visible', opacity: e.style?.opacity || '1'});
window.Element.prototype.getClientRects = function () {
  return this.hidden || this.style?.display === 'none' ? [] : [{width: 100, height: 30}];
};
window.Element.prototype.getBoundingClientRect = function () {
  return {width: this.getClientRects().length ? 100 : 0, height: 30};
};
// linkedom has real selectors/tree ownership but not form-owner/layout APIs.
Object.defineProperty(window.HTMLInputElement.prototype, 'form', {get() { return this.closest('form'); }});
Object.defineProperty(document, 'readyState', {get() { return current().readyState || 'complete'; }});
const root = createRoot(document.getElementById('root'));
function NativeMode(props) {
  const s = props.fixture;
  const controls = [];
  for (let i = 0; i < (s.buttons ?? 1); i++) controls.push(h('button', {
    key: i, 'data-slot': s.missingSlot ? undefined : 'button',
    type: 'button', disabled: !!s.disabled, hidden: !!s.hiddenButton,
    style: s.buttonStyle || {},
    onClick: () => { events.push('click'); },
  }, s.spinner ? h('svg', {className: 'animate-spin', 'aria-hidden': 'true'}) : null,
  s.label ?? 'Mac 비밀번호 인증으로 잠금 해제'));
  return h('div', {className: 'space-y-3', hidden: !!s.hiddenMode,
    'aria-hidden': s.ariaHidden ? 'true' : undefined, inert: s.inert ? true : undefined},
  ...(s.wrapButton ? [h('section', {key: 'wrapper'}, ...controls)] : controls),
  h('p', null, 'Synthetic device authentication hint'));
}
function App({s}) {
  const native = s.mode !== false ? h(NativeMode, {
    accountId: 0,
    state: {kind: s.kind ?? 'keyless', locked: s.locked ?? true},
    standalone: s.standalone ?? false,
    onUnlocked: () => {}, fixture: s,
  }) : h('button', {'data-slot': 'button', type: 'button', disabled: !!s.disabled},
    s.spinner ? h('svg', {className: 'animate-spin'}) : null,
    s.label ?? 'Mac 비밀번호 인증으로 잠금 해제');
  return h(React.Fragment, null,
    s.empty ? null : native,
    s.password ? h('form', null, h('input', {type: 'password', autoComplete: 'current-password'})) : null,
    s.extraInput ? h('input', {type: s.extraInput}) : null,
    s.search ? h('div', {'data-slot': 'input-group'}, h('input', {
      'data-slot': 'input-group-control', 'aria-label': 'Synthetic search', type: 'text'})) : null,
    s.blocker ? h('div', {role: s.blocker}, 'Synthetic blocker') : null,
    s.busy ? h('div', {'aria-busy': 'true'}) : null,
    s.extraGeneric ? h('button', {'data-slot': 'button'}, 'Synthetic unrelated button') : null);
}
function render() {
  const s = current();
  if (s !== last) {
    flushSync(() => root.render(h(App, {s})));
    if (s.detach) {
      const node = document.getElementById('root').firstElementChild;
      if (node) { detached.push({node, parent: node.parentNode, next: node.nextSibling}); node.remove(); }
    }
    if (s.removeHostFibers) for (const element of document.querySelectorAll('*'))
      for (const key of Object.keys(element).filter(k => k.startsWith('__reactFiber$'))) delete element[key];
    const button = document.querySelector('button');
    if (button) {
      const keys = Object.keys(button).filter(k => k.startsWith('__reactFiber$'));
      if (s.removeFiber) for (const k of keys) delete button[k];
      if (s.extraFiber) button.__reactFiber$synthetic = {};
      if (s.readTraps) for (const name of ['innerText', 'textContent', 'value'])
        Object.defineProperty(button, name, {get() {throw new Error('forbidden content read');}, configurable: true});
    }
    last = s;
  }
  return s;
}
const tab = {
  targetId: 'synthetic-native-ui',
  async goto(url) { href = url; },
  async close() { closes++; },
  async evaluate(expression) {
    evaluations++;
    const s = render();
    if (s.evaluateError) throw new Error('synthetic DOM error');
    const result = vm.runInNewContext(expression, {document, location: {href: s.href || href}, URL,
      getComputedStyle: styleOf}, {timeout: 1000});
    if (expression.includes('setAttribute') && fixture.afterAutocomplete) forced = fixture.afterAutocomplete;
    return result;
  },
  locator(selector) {
    if (selector !== 'input[type=password]') throw new Error('unexpected input selector');
    const fields = document.querySelectorAll(selector);
    if (fields.length !== 1 || !fields[0].form) throw new Error('ambiguous input target');
    const input = fields[0];
    return {
      async fill(value) { input.value = value; events.push('fill'); },
      async press(key) {
        if (key !== 'Enter') throw new Error('unexpected submit key');
        input.form.dispatchEvent(new window.Event('submit'));
        events.push('submit');
        if (fixture.afterSubmit) forced = fixture.afterSubmit;
      },
    };
  },
  getByRole() { throw new Error('unexpected UI action'); },
};
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
await new AsyncFunction('openTab', 'listBrowserTabs', 'sleep', 'console', line)(
  async url => { opens++; await tab.goto(url); return tab; }, async () => [],
  async ms => { elapsed += ms; }, {log: text => marks.push(String(text))});
const button = document.querySelector('button');
process.stdout.write(JSON.stringify({marks, events, elapsed, evaluations, opens, closes,
  realReactFiberAttached: !!button && Object.keys(button).some(k => k.startsWith('__reactFiber$'))}) + '\n');
// Restore test-only DOM corruption after observation so React can unmount its
// original children. Otherwise cleanup, not the generated probe, throws.
for (const {node, parent, next} of detached.reverse()) parent.insertBefore(node, next);
flushSync(() => root.unmount());
