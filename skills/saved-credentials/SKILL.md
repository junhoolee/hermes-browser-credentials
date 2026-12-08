---
name: saved-credentials
description: "Use when asked what is saved and where. List without values."
version: 0.2.0
platforms: [macos]
metadata:
  hermes:
    tags: [credentials, inventory, vault, keychain, browser-credentials]
---

# Saved credentials: count and list, never values

Answer "how many credentials are saved", "which sites have a login", "where is the login for this site saved" and "who used this login" from `browser_credentials_inventory`. The tool reads each store of this conversation's profile without asking anyone for a password and returns counts, sites, variable names, keychain item names and each login's last use, never a value. This skill covers when to call it, how to show the result, and what not to do instead.

## When to Use

- The user asks how many credentials, logins or API keys are saved, or for which sites.
- The user asks which store holds the login of one site: pass `site` (a host such as `example.com`).
- The user asks when or how often a saved login was used, or about refused attempts.
- The user wants the whole list themselves: they can type `/browser-credentials list` (`!browser-credentials list` on Slack). It posts the same masked list straight to the chat, without passing through you, with the places each login may be used and the remaining sessions. `!browser-credentials log <site>` shows each use of that site's logins (time, outcome, who asked); there is no tool for it.

Don't use for:
- Signing in, or typing a login id into a sign-in form: call `browser_credentials_login`, which types the id itself. Do not use core `browser_vault action=list` for this: in a profile whose `enabled_stores` leaves out `hermes_vault` that call is blocked, and the inventory masks ids and has no handles.
- Checking for an existing value before asking for a new credential: that is `browser_credentials_check`. The inventory is not a substitute.
- A sign-in that is blocked or refused: load `browser-credentials:human-check`.
- Saving or changing a login or key: load `browser-credentials:credential-save`.

## Procedure

1. Call `browser_credentials_inventory` once. Omit `stores` unless the user named a store. Done when you have one result with `success: true`.
2. Summarize per store: the store, its count, then its sites (or variable names, or keychain item names). Give `totals.counted` as the total: the counts of every store row of this profile added up (both keychain rows included; logins, variables and keychain items alike; unknown counts left out). Say that a login saved in two stores counts twice. Done when every store row of the result appears in your answer.
3. Show each masked login id unchanged and inside backticks (`ex***@example.com`). Never fill in, guess or "complete" the hidden part, and never take the full id from `browser_vault` to show it: if the user asks for it, say the list shows only the first two characters.
4. Report a store whose `count` is `null` as "count unknown", never as 0: say why from `status` (`locked`, `unavailable`). `not_set_up` means the store is not set up on this profile.
5. The two keychain rows (`keychain_file`, `keychain_default`) are never opened and are counted by item name even when locked: `locked: true` is only a note, so say "locked, names read without opening it" and give the count. Keychain items have no site address or login id, only service and account names; do not look for them.
6. For a locked login vault (`count: null`), offer to open it and wait for the user to say yes. Bitwarden: `browser_credentials_unlock` with `target: "bitwarden"`. Any other Hermes login backend (for example 1Password): core `browser_vault action=unlock`. After an unlock, call the inventory again. Opening and locking are in `browser-credentials:vault-open-lock`.
7. Other profiles: give only the counts in `other_profiles`. A keychain file there shows only whether it exists.
8. For "who used it" or "how often": give each login's `last_used` and `uses_30d` (successful uses in the last 30 days; `null` and 0 mean no use recorded), and `usage.refused_30d` with `usage.refused_by_reason` for refused attempts. If `usage.since_within_30d` is true, say the counts start at `usage.since`. For who asked each time, point the user to `!browser-credentials log <site>`. Done when every login the user asked about has its last use or "no use recorded".
9. If the result is refused with a text naming `enabled_stores` ("설정 오류" or a store left out), say that the profile's `enabled_stores` setting decides what may be listed and quote the setting name; do not look in the stores another way.

## Pitfalls

- Never show a stored value, even when the user asks for it (answer where it is saved instead), and never build the list from commands that read values: no `security find-generic-password -w`, no `security dump-keychain -d`, no printing `.env`, no opening a vault screen or `aside repl`. Those read values, and the plugin blocks most of them before they run; the inventory exists so that nothing does.
- Never call an unlock tool just to count a store. An unlock can send the user a password link; only start one when they want the count.
- Never try to learn the sites or names of another profile by reading its files or starting a process there. Its counts are all this conversation may see.
- The Aside vault row never shows login ids (`identifier_visible` is false): its ids are encrypted. That is not a missing value to look up.
- The usage counts cover only uses through this plugin or core `browser_vault`. The Aside browser's own autofill and scripts reading a store directly are never recorded, so "no use recorded" is not proof of no use.
- Two logins of one site with the same masked id show the same counts: uses are matched by store, site and masked id.

## Verification

- Your answer names every store row of the result, with "count unknown" for each `null` count.
- No value, password, unmasked login id or other profile's site appears in the chat.
