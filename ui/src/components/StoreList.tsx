import { useId } from 'react'
import { AlertCircle, AlertTriangle, Info, Lock } from 'lucide-react'

import { Literal } from '@/components/form-parts'
import { Ident } from '@/components/Ident'
import { Checkbox } from '@/components/ui/checkbox'
import { VaultChoice } from '@/components/VaultChoice'
import { A12, ASIDE, STORE_NAME, STORES, reasonText } from '@/lib/copy'
import type { OpenResponse, StoreName, StoreRow } from '@/lib/types'
import { cn } from '@/lib/utils'

export type StoreSelection = Record<StoreName, boolean>

/** The Aside row's vault (protocol 3.1 target.aside): the id chosen now, its change, and whether a send found none. */
export type RowVault = { value: string; onChange: (id: string) => void; error: boolean }

/** Initial on/off state of every row: what the server pre-selected; a fixed row is always on (A.6). */
export function initialSelection(open: OpenResponse): StoreSelection {
  const sel: StoreSelection = { env: false, hermes_vault: false, aside_vault: false, bitwarden: false, keychain: false }
  for (const r of open.target.stores) sel[r.store] = r.fixed || r.selected
  return sel
}

/** Turned-on store names in the server's row order (A.7 `stores`). */
export function chosenStores(open: OpenResponse, sel: StoreSelection): StoreName[] {
  return open.target.stores.filter((r) => r.fixed || sel[r.store]).map((r) => r.store)
}

/** True when some turned-on store keeps the value per profile, so the profile choice matters (plan 2.5). */
export function profileMatters(open: OpenResponse, sel: StoreSelection): boolean {
  return open.target.stores.some((r) => r.scope === 'profile' && (r.fixed || sel[r.store]))
}

/**
 * The warning for a row that is off (plan 2.4, A.12): api_key's .env has the fixed A.12 sentence whether
 * the agent left it off or the user turned it off; any other store the agent marked `needed` gets the
 * needed-store sentence.
 */
export function offWarning(open: OpenResponse, row: StoreRow, on: boolean, blocked = false): string | null {
  // A blocked row (a value it may not overwrite) cannot be turned on: no warning about leaving it off.
  if (on || row.fixed || blocked) return null
  if (open.kind === 'api_key' && row.store === 'env') return A12.envOff
  if (row.needed) return STORES.neededOff(row.store)
  return null
}

/**
 * The storage list (plan 4.1). It hangs off the last stop of the route: the route line runs down past
 * every row, and each row joins it with a short branch, solid when the row is on and dashed when off.
 * A row names the store, its state and its target; overwrite warnings sit by the send button (FormActions).
 */
export function StoreList({
  open,
  profile,
  selection,
  onToggle,
  disabled,
  noneError,
  failed,
  blocked,
  vault,
  labelledBy,
}: {
  open: OpenResponse
  profile: string
  selection: StoreSelection
  onToggle: (store: StoreName, on: boolean) => void
  /** True while saving: nothing can change. */
  disabled: boolean
  /** True when the user tried to send with every row off. */
  noneError: boolean
  /** Stores the last submit found unusable (422 store_unavailable), with the A.4 word. */
  failed: Partial<Record<StoreName, string>>
  /** Stores whose target has a value this request may not overwrite (overwrite.ts blockedStores). */
  blocked: StoreName[]
  /** The Aside row's vault: the id chosen now, its change, and whether a send found none chosen. */
  vault?: RowVault
  labelledBy: string
}) {
  const errId = useId()
  const rows = open.target.stores
  const anyOn = rows.some((r) => r.fixed || selection[r.store])
  // With the Aside row, every row puts its state under its name at phone width, so the two state words line up
  // (the vault row's long name wraps it there anyway). A list without that row keeps its layout.
  const stackState = rows.some((r) => r.store === 'aside_vault' || r.store === 'bitwarden')
  return (
    <div
      role="group"
      aria-labelledby={labelledBy}
      aria-describedby={noneError && !anyOn ? errId : undefined}
      className="mt-3 flex flex-col gap-3"
      data-testid="store-list"
    >
      {/* Above the rows: the last row must end the step, where the route line stops. */}
      {noneError && !anyOn && (
        <p id={errId} role="alert" className="flex items-start gap-1.5 text-sm font-medium text-seal" data-testid="stores-none">
          <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
          <span>{STORES.noneOn}</span>
        </p>
      )}
      <ul className="flex flex-col gap-3">
        {rows.map((row, i) => (
          <StoreRowItem
            key={row.store}
            open={open}
            row={row}
            profile={profile}
            on={row.fixed || selection[row.store]}
            last={i === rows.length - 1}
            disabled={disabled}
            blocked={blocked.includes(row.store)}
            failedReason={failed[row.store]}
            onToggle={onToggle}
            vault={row.store === 'aside_vault' ? vault : undefined}
            stackState={stackState}
          />
        ))}
      </ul>
    </div>
  )
}

function StoreRowItem({
  open,
  row,
  profile,
  on,
  last,
  disabled,
  blocked,
  failedReason,
  onToggle,
  vault,
  stackState,
}: {
  open: OpenResponse
  row: StoreRow
  profile: string
  on: boolean
  last: boolean
  disabled: boolean
  blocked: boolean
  failedReason?: string
  onToggle: (store: StoreName, on: boolean) => void
  vault?: RowVault
  /** Below the sm breakpoint, the state goes under the name in every row (StoreList). */
  stackState: boolean
}) {
  const id = useId()
  const warnId = `${id}-warn`
  const stateId = `${id}-state`
  const blockedId = `${id}-blocked`
  const whyId = `${id}-why`
  const warning = offWarning(open, row, on, blocked)
  // The Aside vault row the open reply marks unusable cannot be turned on (protocol 화면이 보여 줄 것); it says why in
  // one line. A row that came on stays switchable, so it can be turned off.
  const aside = row.store === 'aside_vault'
  const asideOff = aside && !row.available && !on && !failedReason
  const choices = aside ? (open.target.aside?.choices ?? []) : []
  // A fixed box is a disabled checkbox; its state line is its description, so a screen reader hears why it is
  // dimmed. A blocked box (a value it may not overwrite) cannot be turned on, and says why.
  const describedBy =
    [row.fixed ? stateId : null, blocked ? blockedId : null, asideOff ? whyId : null, warning ? warnId : null].filter(Boolean).join(' ') ||
    undefined
  const kc = row.store === 'keychain' ? open.target.keychain : undefined
  const ident = row.store === 'keychain' ? (kc?.service ?? row.ident) : row.ident
  // A plugin-owned keychain item goes to the chosen profile's keychain file (protocol 3.1, 8.4); an allow-list item to
  // the Mac's default keychain, named only when the server read it.
  const keychainFile = !kc
    ? null
    : kc.listed !== true
      ? kc.keychain_file
        ? `hermes-${profile}`
        : null
      : kc.default_keychain || null
  const unavailable = failedReason ?? (row.available ? null : row.unavailable_reason)

  return (
    <li className="relative" data-testid={`store-${row.store}`} data-on={on} data-fixed={row.fixed}>
      {/* The branch from the route line (left of the content column, at the route stop's centre) to this row. */}
      <span
        aria-hidden="true"
        className={cn(
          'absolute top-[1.375rem] -left-[1.625rem] w-[1.625rem]',
          on ? 'h-0.5 bg-route' : 'h-0 border-t-2 border-dashed border-ink-muted/60',
        )}
      />
      {/* Below the last branch, hide the route line that runs down the step. */}
      {last && <span aria-hidden="true" className="absolute top-[1.5rem] -bottom-px -left-[1.75rem] w-1.5 bg-sheet" />}
      <div
        className={cn(
          'flex flex-col gap-2.5 rounded-md border bg-sheet p-3.5',
          on ? 'border-route' : 'border-dashed border-ink-muted/60',
        )}
      >
        <div className="flex items-start gap-3">
          {/* The box is 20px. This text-less label pads it to a 44px hit area that runs up to the name label
              (no dead zone); Chromium does not hit-test the overflow of a <button>, so the box's own ::after cannot. */}
          <label htmlFor={id} className={cn('-m-3 flex shrink-0 p-3', !row.fixed && !disabled && 'cursor-pointer')}>
            <Checkbox
              id={id}
              checked={on}
              disabled={row.fixed || disabled || (blocked && !on) || asideOff}
              aria-describedby={describedBy}
              onCheckedChange={(v) => onToggle(row.store, v === true)}
              className={cn(
                'mt-1 size-5 rounded-[5px] border-2 border-input bg-sheet enabled:hover:border-route [&_svg]:size-4',
                row.fixed && 'disabled:cursor-default disabled:opacity-100',
              )}
            />
          </label>
          <div
            className={cn(
              'flex min-w-0 flex-1 flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5',
              stackState && 'max-sm:flex-col max-sm:items-start',
            )}
          >
            <label htmlFor={id} className={cn('text-base font-semibold text-ink', !row.fixed && !disabled && 'cursor-pointer')}>
              {STORE_NAME[row.store]}
            </label>
            <span id={stateId} className="flex items-center gap-1 text-sm text-ink-muted" data-testid="store-switch">
              {row.fixed && <Lock aria-hidden="true" className="size-3.5" />}
              {row.fixed ? '끌 수 없음' : on ? '켜짐' : '꺼짐'}
            </span>
          </div>
        </div>

        <div className="flex flex-col gap-0.5">
          {STORES.description[row.store] && (
            <span className="text-sm text-ink" data-testid="store-description">
              {STORES.description[row.store]}
            </span>
          )}
          {keychainFile && (
            <>
              <span className="text-sm text-ink-muted">{STORES.keychainFileCaption}</span>
              <span translate="no" className="ident text-base font-semibold text-ink" data-testid="store-keychain-file">
                <Ident text={keychainFile} />
              </span>
            </>
          )}
          <span className="text-sm text-ink-muted">{STORES.identCaption[row.store]}</span>
          {ident ? (
            <span translate="no" className="ident text-lg font-semibold text-route" data-testid="store-ident">
              <Ident text={ident} />
            </span>
          ) : (
            <span className="text-sm font-medium text-ink">{STORES.keychainNameMissing}</span>
          )}
          {/* The account is half of the item's name: the new-item note asks the user to check both (A.12). */}
          {kc?.account && ident && (
            <span className="text-sm text-ink-muted" data-testid="keychain-account">
              {STORES.accountCaption}{' '}
              <span translate="no" className="ident font-medium text-ink">
                <Ident text={kc.account} />
              </span>
            </span>
          )}
          {kc?.listed && kc.label && (
            <span className="text-sm text-ink" data-testid="keychain-listed-label">
              {STORES.listedLabel(kc.label, row.exists)}
            </span>
          )}
          {kc?.listed && kc.used_by && <span className="text-sm text-ink">{STORES.usedBy(kc.used_by)}</span>}
        </div>

        {/* The vault the login goes to: a choice with two or more vault accounts, else its name. Gone while off. */}
        {aside && on && choices.length > 0 && (
          <VaultChoice
            choices={choices}
            value={vault?.value ?? ''}
            error={vault?.error && !vault.value ? ASIDE.noVault : undefined}
            variant="row"
            selectProps={{
              value: vault?.value ?? '',
              disabled,
              onChange: (e) => vault?.onChange(e.target.value),
            }}
          />
        )}

        {/* New-item notes: plugin facts, shown only while the store is on (plan 4.1). */}
        {on && row.store === 'keychain' && ident && kc?.new_item && row.exists !== true && (
          <Note tone="route" testId="keychain-new">
            {A12.newItem}
          </Note>
        )}
        {/* A listed name the keychain does not have: the send creates it, so a typo in the allow-list shows here (R3-4). */}
        {on && row.store === 'keychain' && ident && kc?.listed && row.exists === false && (
          <Note tone="seal" testId="keychain-listed-missing">
            {STORES.listedMissing}
          </Note>
        )}
        {blocked && (
          <Note id={blockedId} tone="seal" testId="store-overwrite-blocked">
            {STORES.overwriteBlocked}
          </Note>
        )}

        {row.reason && (
          // The agent's own words: only ever in this quote shape, captioned, never mixed with plugin sentences (plan 3.3).
          <figure className="flex flex-col gap-1" data-testid="store-reason">
            <figcaption className="text-sm text-ink-muted">{STORES.reasonCaption}</figcaption>
            <blockquote className="border-l-[3px] border-route pl-3 text-base text-ink">“{row.reason}”</blockquote>
          </figure>
        )}

        {unavailable && asideOff && (
          <p id={whyId} className="flex items-start gap-1.5 text-sm font-semibold text-seal" data-testid="store-unavailable">
            <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            <span>{reasonText(unavailable)}</span>
          </p>
        )}
        {unavailable && !asideOff && (
          <div className="flex items-start gap-1.5 text-sm text-seal" data-testid="store-unavailable">
            <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
            <p className="flex flex-col">
              <span className="font-semibold">{STORES.unavailable(row.store)}</span>
              <span className="text-ink">
                <Literal text={reasonText(unavailable)} />
              </span>
              {/* After a refused submit the alert by the send button already says what to do next (storeUnavailableAlert). */}
              {!failedReason && <span className="text-ink">{STORES.unavailableNext(row.fixed, row.store)}</span>}
            </p>
          </div>
        )}

        {/* Always rendered so a screen reader announces the warning when the row is switched off. */}
        <p id={warnId} aria-live="polite" className="empty:hidden" data-testid={`store-warning-${row.store}`}>
          {warning && (
            <span className="flex items-start gap-1.5 text-sm font-medium text-seal">
              <AlertTriangle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
              <span>
                <Literal text={warning} />
              </span>
            </span>
          )}
        </p>
      </div>
    </li>
  )
}

/** A boxed plugin fact. `children` is one copy sentence; backticked names in it are drawn as literals. */
export function Note({ tone, testId, children, id }: { tone: 'seal' | 'route'; testId: string; children: string; id?: string }) {
  const Icon = tone === 'seal' ? AlertTriangle : Info
  return (
    <p
      id={id}
      className={cn(
        'flex items-start gap-2 rounded-md border px-3 py-2 text-sm font-medium text-ink',
        tone === 'seal' ? 'border-seal bg-seal-soft' : 'border-route bg-route-soft',
      )}
      data-testid={testId}
    >
      <Icon aria-hidden="true" className={cn('mt-0.5 size-4 shrink-0', tone === 'seal' ? 'text-seal' : 'text-route')} />
      <span>
        <Literal text={children} />
      </span>
    </p>
  )
}
