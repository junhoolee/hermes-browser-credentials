// Test-only Node/WebCrypto client: execute the existing UI encryptSubmission unchanged.
// No browser, no OS input, no real secret. The only argv is an owned loopback URL.
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';

const base = process.argv[2];
if (!/^http:\/\/127\.0\.0\.1:\d+\/[A-Za-z0-9_-]+\/$/.test(base)) throw new Error('owned loopback only');
const asModule = text => 'data:text/javascript;base64,' + Buffer.from(stripTypeScriptTypes(text)).toString('base64');
const b64Source = readFileSync(new URL('../ui/src/lib/b64.ts', import.meta.url), 'utf8');
const cryptoSource = readFileSync(new URL('../ui/src/lib/crypto.ts', import.meta.url), 'utf8');
const source = cryptoSource.replace("from './b64'", `from '${asModule(b64Source)}'`);
if (source === cryptoSource) throw new Error('existing crypto import not found');
const { encryptSubmission } = await import(asModule(source));
const post = (path, data) => fetch(base + path, {
  method: 'POST', headers: { 'Content-Type': 'application/json', Origin: new URL(base).origin },
  body: JSON.stringify(data),
});
const openedResponse = await post('api/open', {});
if (!openedResponse.ok) throw new Error('open failed');
const opened = await openedResponse.json();
const preview = await fetch(base + opened.target.native.preview_path);
if (!preview.ok || preview.headers.get('cache-control') !== 'no-store') throw new Error('preview failed');
const bytes = await preview.arrayBuffer();
const hash = Buffer.from(await crypto.subtle.digest('SHA-256', bytes)).toString('hex');
if (hash !== opened.target.native.preview_sha256) throw new Error('preview hash mismatch');
const plaintext = { kind: 'macos_login_password', password: 'synthetic-native-canary',
  preview_id: opened.target.native.preview_id, preview_sha256: hash, human_confirmed: true };
const envelope = await encryptSubmission(opened, plaintext);
plaintext.password = '';
const response = await post('api/submit', envelope);
const result = await response.json();
if (!response.ok || result.result?.native_status !== 'input_delivered') throw new Error('submit failed');
if (JSON.stringify(result).includes('synthetic-native-canary')) throw new Error('secret escaped');
console.log(JSON.stringify({ status: result.result.status, native_status: result.result.native_status,
  storage_type: result.result.storage.type, webcrypto: true }));
