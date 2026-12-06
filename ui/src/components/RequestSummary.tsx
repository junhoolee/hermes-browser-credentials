import { useId } from 'react'

import { Ident } from '@/components/Ident'
import { StoreList, type StoreSelection } from '@/components/StoreList'
import { destination, KEYCHAIN_FILE, NATIVE, NOT_STORED, requesterText, ROUTE, STORES, UNLOCK } from '@/lib/copy'
import { isKeychainFileKind, isUnlockKind, type OpenResponse, type StoreName } from '@/lib/types'
import { vaultLabel } from '@/lib/unlock'

export type StoreControls = {
  selection: StoreSelection
  onToggle: (store: StoreName, on: boolean) => void
  disabled: boolean
  noneError: boolean
  failed: Partial<Record<StoreName, string>>
  blocked: StoreName[]
  /** login with the Aside row: the vault chosen in that row, its change and whether a send found none chosen. */
  vault?: { value: string; onChange: (id: string) => void; error: boolean }
}

/** What is being asked for, why, and the path the value takes (contract 5 a-e). */
export function RequestSummary({ open, profile, stores }: { open: OpenResponse; profile: string; stores: StoreControls }) {
  const storesHeadingId = useId()
  if (open.kind === 'macos_login_password') return (
    <div className="flex flex-col gap-4" data-testid="native-summary">
      <h1 className="text-3xl font-bold tracking-tight text-balance text-ink">{NATIVE.title}</h1>
      <p className="text-lg font-semibold text-route">{NATIVE.appLabel}: <span translate="no">{open.target.native?.app_name}</span></p>
      <blockquote className="border-l-[3px] border-route pl-4 text-xl font-medium text-ink">{open.purpose}</blockquote>
      <p className="text-sm text-ink-muted">{requesterText(open.requester)}</p>
    </div>
  )
  if (isKeychainFileKind(open.kind)) return <KeychainFileSummary open={open} kind={open.kind} />
  if (isUnlockKind(open.kind)) return <UnlockSummary open={open} kind={open.kind} />

  return (
    <div className="flex flex-col gap-7">
      <div className="flex flex-col gap-4">
        <h1 className="text-3xl font-bold tracking-tight text-balance text-ink">{open.label}</h1>
        <figure className="flex flex-col gap-2">
          <blockquote className="border-l-[3px] border-route pl-4 text-xl font-medium text-ink">
            {open.purpose}
          </blockquote>
          <figcaption className="pl-[1.1875rem] text-sm text-ink-muted" data-testid="requester">
            {requesterText(open.requester)}
          </figcaption>
        </figure>
      </div>

      {/* The three steps of the route say where the value goes; they need no heading of their own. */}
      <div className="flex flex-col gap-4">
        <ol className="route flex flex-col" data-testid="route">
          <RouteStep n={1} title={ROUTE.encrypt.title} body={ROUTE.encrypt.body} />
          <RouteStep n={2} title={ROUTE.transfer.title} body={ROUTE.transfer.body} />
          {open.kind === 'otp_code' ? <OtpStop open={open} /> : <StoresStop open={open} profile={profile} stores={stores} headingId={storesHeadingId} />}
        </ol>
        <p className="text-sm text-ink-muted">{ROUTE.slackNote(open.kind)}</p>
      </div>
    </div>
  )
}

/**
 * keychain_password and keychain_unlock (protocol 8.6): the title, the keychain it acts on and why it was asked.
 * There is no store to choose and no profile to pick, so the route and the store list are not shown.
 */
function KeychainFileSummary({ open, kind }: { open: OpenResponse; kind: 'keychain_password' | 'keychain_unlock' }) {
  const file = open.target.keychain_file
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-bold tracking-tight text-balance text-ink">{KEYCHAIN_FILE.title[kind]}</h1>
      <dl className="flex flex-col gap-0.5">
        <dt className="text-sm text-ink-muted">{KEYCHAIN_FILE.nameTerm}</dt>
        <dd translate="no" className="ident text-lg font-semibold text-route" data-testid="keychain-file-name">
          {file?.name && <Ident text={file.name} />}
        </dd>
      </dl>
      <blockquote className="border-l-[3px] border-route pl-4 text-xl font-medium text-ink">{open.purpose}</blockquote>
      {kind === 'keychain_password' && file && !file.exists && (
        <p className="text-sm text-ink" data-testid="keychain-file-missing">
          {KEYCHAIN_FILE.missing}
        </p>
      )}
    </div>
  )
}

/**
 * bitwarden_unlock and aside_unlock (protocol 2, 화면이 보여 줄 것): the title and why it was asked. The password is
 * never stored, so there is no route, no store list and no profile. One Aside vault is named here; two or more are
 * chosen in the form.
 */
function UnlockSummary({ open, kind }: { open: OpenResponse; kind: 'bitwarden_unlock' | 'aside_unlock' }) {
  // aside_unlock with one vault account: its name between the title and the purpose, in the keychain unlock's order.
  // Two or more: the choice is in the form.
  const choices = kind === 'aside_unlock' ? (open.target.aside?.choices ?? []) : []
  return (
    <div className="flex flex-col gap-4" data-testid="unlock-summary">
      <h1 className="text-3xl font-bold tracking-tight text-balance text-ink">{UNLOCK.title[kind]}</h1>
      {choices.length === 1 && (
        <dl className="flex flex-col gap-0.5" data-testid="aside-vault-fixed">
          <dt className="text-sm text-ink-muted">{UNLOCK.vaultLabel}</dt>
          <dd translate="no" className="ident text-lg font-semibold text-route">
            <Ident text={vaultLabel(choices[0])} />
          </dd>
        </dl>
      )}
      <blockquote className="border-l-[3px] border-route pl-4 text-xl font-medium text-ink">{open.purpose}</blockquote>
    </div>
  )
}

/** A one-time code is never stored: the last stop is the login screen it is typed into (unchanged). */
function OtpStop({ open }: { open: OpenResponse }) {
  const dest = destination(open)
  return (
    <RouteStep n={3} title={dest.title} last>
      <p className="mt-2 text-sm text-ink">{dest.use}</p>
      <p className="mt-1 text-sm text-ink">{NOT_STORED}</p>
    </RouteStep>
  )
}

/** The last stop branches into one row per store the kind can use (plan 4.1). */
function StoresStop({
  open,
  profile,
  stores,
  headingId,
}: {
  open: OpenResponse
  profile: string
  stores: StoreControls
  headingId: string
}) {
  const single = open.target.stores.every((r) => r.fixed)
  return (
    <RouteStep n={3} title={STORES.heading} titleId={headingId} last branch>
      {!single && <p className="mt-0.5 text-sm text-ink-muted">{STORES.choose}</p>}
      <StoreList
        open={open}
        profile={profile}
        selection={stores.selection}
        onToggle={stores.onToggle}
        disabled={stores.disabled}
        noneError={stores.noneError}
        failed={stores.failed}
        blocked={stores.blocked}
        vault={stores.vault}
        labelledBy={headingId}
      />
    </RouteStep>
  )
}

function RouteStep({
  n,
  title,
  titleId,
  body,
  last,
  branch,
  children,
}: {
  n: number
  title: string
  titleId?: string
  body?: string[]
  last?: boolean
  /** The route line keeps running down this stop so the rows below can branch off it. */
  branch?: boolean
  children?: React.ReactNode
}) {
  return (
    <li className="relative grid grid-cols-[1.75rem_minmax(0,1fr)] gap-x-3">
      {/* The route line: a solid rule joining each stop to the next. */}
      {(!last || branch) && <span aria-hidden="true" className="absolute top-7 bottom-0 left-[0.8125rem] w-0.5 bg-route" />}
      <span
        aria-hidden="true"
        className={
          last
            ? 'relative z-10 flex size-7 items-center justify-center rounded-full bg-route text-xs font-bold text-primary-foreground'
            : 'relative z-10 flex size-7 items-center justify-center rounded-full border-2 border-route bg-sheet text-xs font-bold text-route'
        }
      >
        {n}
      </span>
      <div className={last ? 'pb-0' : 'pb-5'}>
        <p id={titleId} className="pt-0.5 font-semibold text-ink">
          {title}
        </p>
        {body?.map((b) => (
          <p key={b} className="mt-0.5 text-sm text-ink-muted">
            {b}
          </p>
        ))}
        {children}
      </div>
    </li>
  )
}
