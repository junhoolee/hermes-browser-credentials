import { Fragment } from 'react'

/** Separators after which a long identifier may break (UI re-review F3). */
const AFTER = /(?<=[.\-_/@])(?=.)/

/**
 * A literal name (env var, keychain, item, account, site address) with a line break opportunity (<wbr>) after each
 * separator, so a name too long for its line breaks after `.`, `-`, `_`, `/` or `@` and not inside a word. The text
 * itself is unchanged: no invisible characters, so a copied name is the name. The `ident` box wraps a part with no
 * separator anywhere, so it never overflows.
 */
export function Ident({ text }: { text: string }) {
  const parts = text.split(AFTER)
  return (
    <>
      {parts.map((p, i) => (
        <Fragment key={i}>
          {i > 0 && <wbr />}
          {p}
        </Fragment>
      ))}
    </>
  )
}
