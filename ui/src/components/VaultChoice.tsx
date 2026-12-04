import { useId } from 'react'
import { AlertCircle } from 'lucide-react'

import { Ident } from '@/components/Ident'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { ASIDE, UNLOCK } from '@/lib/copy'
import type { AsideChoice } from '@/lib/types'
import { vaultLabel } from '@/lib/unlock'

/**
 * The Aside vault an unlock opens or a login goes to (protocol 2, 화면이 보여 줄 것). Two or more vault accounts: a
 * select, one option per vault account ("Work, Personal (user@example.invalid)"); with nothing picked yet its first
 * option is empty. One vault account: only its name, under the same caption. The id is never shown.
 *
 * `field`: the form column, named "Aside 금고" (a field label). `row`: inside the Aside store row, named "넣을 금고" (a
 * caption, like the row's site). The unlock screen shows its only vault above the purpose (RequestSummary).
 */
export function VaultChoice({
  choices,
  value,
  error,
  variant,
  selectProps,
}: {
  choices: AsideChoice[]
  /** The id chosen now ('' for none). */
  value: string
  error?: string
  variant: 'field' | 'row'
  selectProps?: Omit<React.ComponentProps<'select'>, 'size'>
}) {
  const id = useId()
  const errId = `${id}-err`
  const caption = variant === 'field' ? 'text-base font-semibold text-ink' : 'text-sm text-ink-muted'
  // Inside the row, whose own name is already Aside 금고, the vault is the one the login goes to.
  const name = variant === 'field' ? UNLOCK.vaultLabel : ASIDE.rowVaultLabel
  if (choices.length === 1) {
    return (
      <div className="flex flex-col gap-0.5" data-testid="aside-vault-fixed">
        <span className={caption}>{name}</span>
        <span translate="no" className="ident text-base font-semibold text-ink">
          <Ident text={vaultLabel(choices[0])} />
        </span>
      </div>
    )
  }
  const chosen = choices.find((c) => c.id === value)
  return (
    <div className="flex flex-col gap-1.5" data-testid="aside-vault-choice">
      <label htmlFor={id} className={caption}>
        {name}
      </label>
      <NativeSelect
        id={id}
        className="w-full [&_select]:h-12 [&_select]:rounded-md [&_select]:border-input [&_select]:bg-sheet [&_select]:pl-3 [&_select]:text-base [&_select]:text-ink"
        translate="no"
        aria-required
        aria-invalid={!!error}
        aria-describedby={error ? errId : undefined}
        data-testid="aside-vault-select"
        {...selectProps}
      >
        {!value && <NativeSelectOption value="">{UNLOCK.vaultPlaceholder}</NativeSelectOption>}
        {choices.map((c) => (
          <NativeSelectOption key={c.id} value={c.id}>
            {vaultLabel(c)}
          </NativeSelectOption>
        ))}
      </NativeSelect>
      {/* A select shows one line and cuts a long vault name at phone width; the picked name is shown whole under
          it there. The select itself already tells a screen reader, so this copy is hidden from it. */}
      {chosen && (
        <span translate="no" aria-hidden="true" className="ident text-sm text-ink sm:hidden" data-testid="aside-vault-chosen">
          <Ident text={vaultLabel(chosen)} />
        </span>
      )}
      {error && (
        <p id={errId} role="alert" className="flex items-start gap-1.5 text-sm font-medium text-seal" data-testid="aside-vault-error">
          <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span>{error}</span>
        </p>
      )}
    </div>
  )
}
