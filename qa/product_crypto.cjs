// Execute actual product TS (no duplicated encryption or API validator).
const fs = require('node:fs');
const path = require('node:path');
const {stripTypeScriptTypes} = require('node:module');
globalThis.crypto = require('node:crypto').webcrypto;
const cfg = JSON.parse(fs.readFileSync(0, 'utf8'));
const cache = new Map();
function load(file) {
  file = path.resolve(file);
  if (cache.has(file)) return cache.get(file).exports;
  const module = {exports:{}}; cache.set(file, module);
  let source = stripTypeScriptTypes(fs.readFileSync(file, 'utf8'), {mode:'strip'});
  const names = [...source.matchAll(/export\s+(?:async\s+)?(?:function|const|let|class)\s+(\w+)/g)].map(m=>m[1]);
  source = source.replace(/import\s*\{([^}]+)\}\s*from\s*['"]([^'"]+)['"]/g, (_,ids,where) => {
    if (!where.startsWith('.')) throw Error('unsupported_external_TS_import');
    return `const {${ids.replace(/\s+as\s+/g,':')}}=require(${JSON.stringify(where)});`;
  }).replace(/export\s+(?=(?:async\s+)?(?:function|const|let|class)\b)/g, '');
  const localRequire = p => load(path.resolve(path.dirname(file), p+'.ts'));
  new Function('require','module','exports',source+'\nObject.assign(module.exports,{'+names.join(',')+'});')(localRequire,module,module.exports);
  return module.exports;
}
(async()=>{
  if(cfg.action==='encrypt') {
    const result=await load(path.join(cfg.root,'ui/src/lib/crypto.ts')).encryptSubmission(cfg.open,cfg.plain);
    console.log(JSON.stringify(result));
  } else if(cfg.action==='isopen') {
    console.log(JSON.stringify({accepted:load(path.join(cfg.root,'ui/src/lib/api.ts')).isOpenResponse(cfg.open)}));
  } else throw Error('unsupported_QA_action');
})().catch(e=>{console.error('QA_TS_EXECUTION_ERROR:'+e.message);process.exitCode=2;});
