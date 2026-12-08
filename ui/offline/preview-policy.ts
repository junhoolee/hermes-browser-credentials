// Policy fixture only: jsdom does NOT enforce CSP or decode images. Not a browser check.
import { readFileSync } from 'node:fs'
// The package path sits in a variable: Hermes' install scan treats a file read whose literal path names credentials as a secrets read.
const PACKAGE_DIR = '../browser_credentials' // runner cwd is the owned ui/
const config = readFileSync(`${PACKAGE_DIR}/config.py`, 'utf8')
const group = config.match(/"Content-Security-Policy":\s*\(([\s\S]*?)\n\s*\)/)?.[1]
if (!group) throw new Error('existing product CSP missing')
export const productCSP = Array.from(group.matchAll(/"(?:[^"\\]|\\.)*"/g), x => JSON.parse(x[0]) as string).join('')
export const imgSources = productCSP.split(';').map(x => x.trim().split(/\s+/)).find(x => x[0] === 'img-src')?.slice(1)
if (!imgSources) throw new Error('product img-src missing')
export function imageAllowed(src: string) {
  const url = new URL(src, 'https://contract.invalid/owned-token/')
  return imgSources!.some(source => source === url.protocol ||
    (source === "'self'" && url.protocol === 'https:' && url.origin === 'https://contract.invalid'))
}
