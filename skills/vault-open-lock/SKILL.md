---
name: vault-open-lock
description: "Use when a vault is locked or must be locked. Open or lock."
version: 0.1.0
platforms: [macos]
metadata:
  hermes:
    tags: [vault, unlock, lock, keychain, bitwarden, aside, browser-credentials]
---

# Opening and locking a credential store

Three stores can be locked: this conversation's profile keychain (`hermes-<profile>`), Hermes' Bitwarden vault and the Aside vault. `browser_credentials_unlock` opens any of the three; `browser_credentials_lock` locks any of the three (one Aside vault at a time). This skill covers when to call each, and what to do with each result word.

Not for: saving a value (`browser-credentials:credential-save`), signing in (`browser-credentials:human-check`), counting what is saved (`browser-credentials:saved-credentials`).

## Open a store

Call `browser_credentials_unlock` with `target`:

| A result or message says | `target` |
|---|---|
| The profile keychain is locked (`keychain_locked`), or a command must read a value from it | `keychain` |
| Bitwarden is locked (`bitwarden_locked`, `browser_vault` `unlock_required` or `unlock_unavailable`) | `bitwarden` |
| The Aside vault is locked (`aside_vault_locked`, `vault_locked`, `aside_vault_state_unknown`) | `aside` (add `aside_vault` with the 8-character `vaults[].id` from an earlier `browser_credentials_check` or unlock result to check one vault) |

- When a password is needed the user types it on a one-time page (a link in this conversation). Never ask for it in chat. One link is one try.
- `purpose`: one optional Korean line (up to 200 characters) telling the user why.
- `success` is true only for `status` `unlocked` and `already_unlocked`: go on with the work that needed it.
- A link that ran out or that the user refused ends as `expired` or `cancelled` for the keychain, and as `declined` with `reason` `expired` or `cancelled` for Bitwarden and Aside. Tell the user, and do not ask again in the same turn.
- Any other `status` (`unlock_failed`, `unavailable`, `failed`, `no_keychain` and others): tell the user what the result's `note` says. For example `reason` `bw_not_found` means there is no Bitwarden CLI on this machine.
- Bitwarden locks again by itself 30 minutes after its last use.
- A request that ended because a store was locked when the user submitted (it ends the request at once with `bitwarden_locked`, `keychain_locked` or `vault_locked`) does not come back after an unlock: open the store, then make a new request with `browser_credentials_request`.

## The macOS login password is never asked for

`native_auth_required` means the Aside extension is in native macOS authentication mode. The macOS login password is not the Aside vault password or a keychain-file password, and the unlock tool never asks for it: for this mode `browser_credentials_unlock` `target` `aside` returns `unavailable` / `native_input_unsupported`, with no link. Do not ask for the macOS login password through `browser_credentials_request`, an unlock page, keychain storage or chat. Do not use DOM fill, the clipboard, AppleScript or keystrokes as a substitute. Tell the user that native input is unsupported and ask them to finish macOS authentication themselves, then check the vault again.

## Lock a store

Only when the user asks to lock. Never lock a store on your own, for example at the end of a task.

Call `browser_credentials_lock` with `target` `keychain` (this profile's keychain file), `bitwarden` (drops Hermes' Bitwarden session and runs `bw lock`) or `aside` with `aside_vault` (one Aside vault, below). After locking, commands and sign-ins that read from that store fail until `browser_credentials_unlock` is called again.

| `status` | Meaning |
|---|---|
| `locked` | Locked now. `state_after` is the state read again after locking. |
| `already_locked` | It was locked before the call. |
| `no_keychain` | This profile has no keychain file. |
| `unavailable` or `failed` | Not locked: tell the user the `reason` and the `note`. |

`success` is true only when `state_after` is `locked`. A Bitwarden lock without a `bw` on this machine still drops Hermes' session: `status` `locked`, `reason` `bw_not_found`.

## Locking one Aside vault

Only when the user asks: `browser_credentials_lock` with `target` `aside` and `aside_vault` (the vault's 8-character id from `browser_credentials_inventory` or an unlock result). With more than one vault and no id, the tool answers `pick_vault` with the `vaults` list and locks nothing: ask the user which one. It locks that one vault through the extension's own lock message, never Lock-all, then reads the state again. A locked Aside vault stops the scheduled jobs that use its autofill until it is opened again; say so when you report the lock.

## Pitfalls

- Never call the unlock tool just to count a store: it can send the user a password link.
- Opening a store does not let you read its values. Commands that print a stored value are blocked before they run (`browser-credentials:secrets-in-commands`).

## Verification

- Every lock was asked for by the user.
- No password was asked for in chat, and no macOS login password was asked for at all.
