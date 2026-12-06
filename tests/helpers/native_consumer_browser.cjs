// DOM+WebCrypto fixture, real loopback fetch, NOT a real browser or native UI.
const {parseHTML} = require('linkedom');
const vm = require('node:vm');
const crypto = require('node:crypto').webcrypto;
const fs = require('node:fs');
(async () => {
  const config = JSON.parse(fs.readFileSync(0, 'utf8'));
  const {document} = parseHTML(config.page);
  let plaintextOnWire = false;
  const context = {document, crypto, TextEncoder, Uint8Array, btoa, atob,
    fetch: (path, options) => {
      if (String(options.body).includes('PUBLIC-NATIVE-CONSUMER-SENTINEL')) plaintextOnWire = true;
      const origin=(config.failCancel && path==='api/cancel')?'https://wrong.invalid':config.origin;
      return fetch(new URL(path, config.url), {...options, headers:{...options.headers, Origin:origin}});
    }, window:{addEventListener() {}}, console:{log(){throw Error('client_logging_forbidden');}}};
  vm.runInNewContext(config.script, context, {timeout:5000});
  const deadline = Date.now()+5000;
  const form = document.getElementById('form');
  while (!form.onsubmit && Date.now()<deadline) await new Promise(r=>setTimeout(r,10));
  if (!form.onsubmit) throw Error('client_not_opened');
  const field = document.getElementById('password');
  field.value = 'PUBLIC-NATIVE-CONSUMER-SENTINEL';
  if (config.failCancel) await document.getElementById('cancel').onclick();
  else await form.onsubmit({preventDefault(){}});
  console.log(JSON.stringify({field_empty:field.value==='', field_disabled:field.disabled,
    plaintext_on_wire:plaintextOnWire, message:document.getElementById('status').textContent}));
})().catch(()=>{console.error('native_dom_fixture_failed');process.exitCode=1;});
