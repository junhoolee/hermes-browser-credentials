---
name: credential-save
description: "Use when the user gives or changes a login or key. Link."
version: 0.1.0
platforms: [macos]
metadata:
  hermes:
    tags: [credentials, save, bitwarden, aside, keychain, browser-credentials]
---

# Saving or changing a login or key through a one-time link

When work needs a login, an API key or a password that is not saved yet, or the user wants to change one, ask for it with a one-time input page: the user types the value there, the plugin saves it, and the value never passes through the chat or through you. This skill covers which tool to call, which stores to pick, and what to do with each result word.

Not for: signing in with a saved login (`browser-credentials:human-check`), a locked store (`browser-credentials:vault-open-lock`), listing what is saved (`browser-credentials:saved-credentials`).

## When to Use

- A sign-in returned `no_login`, or a site page has no saved login.
- A command or a job needs an API key or token that is not set (an unset variable, a 401).
- A script on this Mac reads a password from the Mac keychain and the item is missing.
- The user gives you a value in chat or asks to change one: do not use the value from chat; ask for it again through the link.

## Procedure

1. Call `browser_credentials_check` with the same `kind` (and `origin`, `env_var` or `keychain_item`) you will request. Done when you hold its `stores`, `would_overwrite` and `note`.
2. If `would_overwrite` is not empty, or the `note` says logins with the same id exist, ask the user whether to overwrite. Pass `overwrite=true` to the request only after they agree. Without it no request is made (`error_code` `would_overwrite`), and for a login the page does not accept the same id.
3. Call `browser_credentials_request` with `kind` and `stores`. In each store's `reason` write who reads the value from where. Done when the tool returns (it waits until the user submits, cancels or the link's time passes).

| `kind` | Stores | Default |
|---|---|---|
| `login` | `hermes_vault`, `aside_vault`, `bitwarden` | `hermes_vault` |
| `api_key` | `env`, `keychain` | `env` |
| `secret` | `keychain` (pick an allowed `keychain_item` id from the tool's description) | `keychain` |

- `aside_vault` is offered only where Aside is set up (`browser_credentials_check`'s `aside_vault`). A login saved there is used only by the Aside browser's own autofill: Hermes reaches it only by running an Aside browser task with the `aside` command, never through `browser_credentials_login`.
- `bitwarden` is offered when Hermes' Bitwarden vault is open, or when you name it in `stores`. The check result carries the Bitwarden line under the top-level key `bitwarden` (`available`, `reason`, `exists`, `count`); it never shows a login id. A Bitwarden login with the same id is changed in place only with `overwrite=true`; without it the row ends as `exists`. When the Bitwarden vault is locked the request makes no link and answers `bitwarden_locked`: open it first (`browser-credentials:vault-open-lock`), then make a new request.
- An API key that a script on this Mac must read too: add `keychain` and keep `env` on; Hermes reads API keys from `.env`.

4. Act on the result:

| Result | Do |
|---|---|
| Saved | Follow the result's `note`. For a login: sign in with `browser_credentials_login` and the `handle` it names (`storage.item_id`; a Bitwarden login has a `bw:<id>` handle and needs the Bitwarden vault open). |
| No link: `aside_vault_locked` or `aside_vault_state_unknown` | Open the Aside vault with `browser_credentials_unlock` `target` `aside`, then make a new request. |
| No link: `aside_not_running` / `aside_busy` | Ask the user to start Aside / try again a little later. |
| No link: `bitwarden_locked` | `browser_credentials_unlock` `target` `bitwarden`, then a new request. `bw_not_found` or `bitwarden_backend_off`: drop `bitwarden` from `stores` and ask again. |
| Ended: a store was locked when the user submitted (`bitwarden_locked`, `keychain_locked`, `vault_locked`) | A submit that meets a locked store ends the request at once with that word, even when another store row could take the value. Open that store with `browser_credentials_unlock` and the matching `target`, then make a new request. |
| Ended for another store reason | Fix what the `note` names, then make a new request. |
| `expired` or `cancelled` | Tell the user. Do not ask again in the same turn. |

- A line about a failed submit on the open link message needs no answer from you: the request is still open, and the user can send again from the same page.

## Changing the profile keychain's password

`kind='keychain_password'` changes the password of this conversation's profile keychain. Use it only when the user asks, or when a result told you to offer it. It takes no `env_var`, `origin`, `keychain_item`, `stores` or `overwrite`.

## Pitfalls

- Never ask for a password, key or code in chat, and never pass a value you saw in chat to any tool. The result never carries the value, the login id or the link.
- Do not save a login with core `browser_vault save_login`; this plugin blocks it. Use `browser_credentials_request`.
- Bitwarden gets the value only on `bw`'s standard input, never as a command argument.

## Verification

- Every new or changed value went through `browser_credentials_request`, after one `browser_credentials_check`.
- No overwrite happened without the user's yes.
- No value appears in the chat.
