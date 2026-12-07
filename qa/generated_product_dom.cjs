// Actual generated React bundle, actual HTTP only; DOM fixture, NOT a browser.
const {parseHTML}=require('linkedom');
const vm=require('node:vm');
const fs=require('node:fs');
const crypto=require('node:crypto').webcrypto;
const config=JSON.parse(fs.readFileSync(0,'utf8'));
const realFetch=globalThis.fetch.bind(globalThis);
const pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
  const raw=await fetch(config.url); if(raw.status!==200)throw Error('index_http_'+raw.status);
  const page=await raw.text();
  const {window,document}=parseHTML(page);
  const requests=[],errors=[],storage=[];
  let opened;
  window.location=new URL(config.url);
  window.HTMLIFrameElement=class {};
  window.getComputedStyle=()=>({getPropertyValue:()=>'',display:'block',visibility:'visible'});
  window.requestAnimationFrame=cb=>setTimeout(cb,0);window.cancelAnimationFrame=clearTimeout;
  window.matchMedia=()=>({matches:false,addEventListener(){},removeEventListener(){}});
  window.localStorage=window.sessionStorage={getItem(){storage.push('read');return null;},setItem(){storage.push('write');throw Error('storage_forbidden');},removeItem(){storage.push('remove');}};
  const context={window,document,navigator:{userAgent:'QA-DOM-fixture'},location:window.location,
    crypto,TextEncoder,TextDecoder,Uint8Array,ArrayBuffer,URL,btoa,atob,AbortController,
    setTimeout,clearTimeout,setInterval,clearInterval,requestAnimationFrame:window.requestAnimationFrame,
    cancelAnimationFrame:clearTimeout,MutationObserver:window.MutationObserver,HTMLElement:window.HTMLElement,
    getComputedStyle:window.getComputedStyle,performance,queueMicrotask,
    console:{log(){errors.push('console.log');},warn(){},error(){errors.push('console.error');}},
    fetch:async(p,opts={})=>{
      const url=new URL(p,config.url);
      if(url.origin!==new URL(config.url).origin)throw Error('external_fetch_forbidden');
      requests.push({path:url.pathname,body:opts.body||''});
      const res=await realFetch(url,{...opts,headers:{...opts.headers,Origin:url.origin}});
      if(url.pathname.endsWith('/api/open')&&res.status===200)opened=await res.clone().json();
      return res;
    }};
  Object.assign(window,{fetch:context.fetch});
  context.self=window;
  vm.createContext(context);
  const scripts=[...document.querySelectorAll('script[src]')];
  if(scripts.length!==1)throw Error('generated_bundle_count');
  const asset=await fetch(new URL(scripts[0].getAttribute('src'),config.url));
  vm.runInContext(await asset.text(),context,{timeout:5000});
  const deadline=Date.now()+5000;
  while(Date.now()<deadline&&!document.querySelector('form')&&!document.querySelector('[data-testid="end-heading"]'))await pause(10);
  const form=document.querySelector('form');
  if(!form)throw Error('product_form_missing');
  const before=document.body.textContent;
  if(config.submit){
    const fields=[...form.querySelectorAll('input')].filter(e=>e.type==='password');
    if(fields.length!==1)throw Error('native_password_field_count');
    const field=fields[0]; field.value=config.publicValue;
    const key=Object.keys(field).find(k=>k.startsWith('__reactProps$'));
    if(!key||typeof field[key].onChange!=='function')throw Error('real_input_handler_missing');
    field[key].onChange({target:field,type:'change'});await pause(30);
    // The user's submit is the confirmation; exercise the real React handler.
    const fk=Object.keys(form).find(k=>k.startsWith('__reactProps$'));
    if(!fk||typeof form[fk].onSubmit!=='function')throw Error('real_form_handler_missing');
    await form[fk].onSubmit({preventDefault(){},persist(){},target:form});
    const done=Date.now()+5000;
    while(Date.now()<done&&document.querySelector('form'))await pause(10);
  }
  const result={form_present:!!document.querySelector('form'),before,text:document.body.textContent,
    password_fields:document.querySelectorAll('input[type="password"]').length,
    previews:[...document.querySelectorAll('img')].map(e=>e.getAttribute('src')),
    selects:document.querySelectorAll('select').length,
    plaintext_on_wire:requests.some(r=>r.body.includes(config.publicValue)),
    submit_count:requests.filter(r=>r.path.endsWith('/api/submit')).length,
    open_count:requests.filter(r=>r.path.endsWith('/api/open')).length,
    errors,storage};
  console.log(JSON.stringify(result));process.exit(0);
})().catch(e=>{console.error('QA_GENERATED_UI_ERROR:'+e.message);process.exit(2);});
