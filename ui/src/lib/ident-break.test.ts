// UI re-review F3: a long identifier gets a line break opportunity after each separator, and nothing else.
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { Ident } from '@/components/Ident'

/** The text a browser would give as textContent for the markup (tags dropped, entities decoded). */
const textOf = (html: string) =>
  html
    .replace(/<[^>]*>/g, '')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/&#x27;/g, "'")

const render = (text: string) => renderToStaticMarkup(createElement(Ident, { text }))

describe('Ident', () => {
  const names = ['hermes-secure-input.exa-api-key', 'EXA_API_KEY', 'https://admin.example.com/login', 'ops@example.com', 'default', '']

  it('keeps the text exactly, with no invisible characters', () => {
    for (const n of names) {
      const html = render(n)
      expect(textOf(html)).toBe(n)
      expect(html).not.toMatch(/[\u200b\u200c\u200d\u2060\u00ad\ufeff]|&shy;|&#8203;/)
    }
  })

  it('puts a <wbr> after each . - _ / @ and nowhere else', () => {
    expect(render('hermes-secure-input.exa-api-key')).toBe('hermes-<wbr/>secure-<wbr/>input.<wbr/>exa-<wbr/>api-<wbr/>key')
    expect(render('a/b@c_d')).toBe('a/<wbr/>b@<wbr/>c_<wbr/>d')
    expect(render('default')).toBe('default')
  })

  it('adds no break opportunity after a separator that ends the text', () => {
    expect(render('name.')).toBe('name.')
  })
})
