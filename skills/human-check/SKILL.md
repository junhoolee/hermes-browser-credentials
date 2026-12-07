---
name: human-check
description: "Use when signing in or a login is blocked. Ask via link."
version: 1.3.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [login, captcha, credentials, browser, secure-input]
---

# Signing in, and what to do when a sign-in or task is blocked

Sign in to a site with a saved login through `secure_input_login`, one call. When that call or any task stops on a missing credential, a refusal or a human check, hand the user exactly what they need to unblock it, through the right channel, and keep the page alive until they answer.

Not for questions about what is saved or who used a saved login: load `secure-input:saved-credentials`.

## Sign in with a saved login

1. Open the site's sign-in page with the browser tools. Then call `secure_input_login` once with `site` (the page's host) or `handle` (from the candidates below). Done when you hold its `outcome`.
2. Act on `outcome`:

| `outcome` | Do |
|---|---|
| `submitted` | The password (and the code, when the login has an authenticator key) was sent. It does not mean signed in: look at the page and judge it yourself (step 3). |
| `no_login` | No saved login: ask for one (route table below, `kind: login`). |
| `ambiguous` | Nothing was typed. Ask the user which of `candidates` (masked ids, shown in backticks) to use, then call again with that `handle`. Never pick one yourself. |
| `origin_mismatch` | The page is not the login's site: open the right sign-in page, then call again. |
| `no_field` | No sign-in field was found (fields inside a frame are not supported). Tell the user; a site hint in the plugin's `login_hints` setting is theirs to add. |
| `needs_human` | Stopped before the password. `human_check` says why: `captcha` (next section), `device_approval` (approval on the phone, next section steps 2 and 3), `code_without_key` (get the code with `secure_input_enter_code`), `unknown` (ask in chat). |
| `refused` | This login may not be used here; nothing was filled. `reason`: `scope` or `approval_denied` or `approval_timeout` (the user changes places or approval with `!secure-input scope` and `!secure-input approval`), `store_disabled` (the login's store is not in the profile's `enabled_stores`), `config_error` (`enabled_stores` is wrong and must be fixed). Tell the user the reason and stop; never try another way in. |
| `timeout` | The call passed `login_timeout_seconds` before the password. Call once more; if it times out again, tell the user. |

3. After `submitted`, read the page with the browser tools. Signed in: go on. A wrong-password message: tell the user and do not call again (the account can get locked). A box after the sign-in (password expiry, "stay signed in"): press that box's own button yourself; the tool leaves the fields as they are, so "change later" can send the sign-in again. A code screen: `secure_input_enter_code`. A captcha or a phone approval: the human-check section below. Never read a field's value or screenshot the page after the submit; the only capture allowed is the challenge box of a human check. Done when you know from the page whether the user is signed in.
4. If `browser_vault fill` answers "secure-input: browser_vault fill is blocked here for a saved login", call `secure_input_login` instead. If a `browser_vault` call is blocked naming `enabled_stores`, that profile leaves Hermes's own vault out: use only `secure_input_login` and `secure_input_enter_code`. Done when the sign-in went through one of these two tools.

Never type a saved password or code yourself, never read it from a store to type it, and never ask for it in chat. Payment cards and addresses are still filled with `browser_vault fill`.

## Pick the route by what blocks you

| What blocks you | How to ask |
|---|---|
| No saved ID or password for the site | `secure_input_check`, then `secure_input_request` with `kind: login`; after it is saved, follow the result's note (usually `secure_input_login` with the new handle) |
| A missing API key or token | `secure_input_check`, then `secure_input_request` with `kind: api_key` |
| A one-time code (SMS, email, authenticator app) | `secure_input_enter_code` |
| A locked Bitwarden or Aside vault | `secure_input_vault_unlock` |
| A locked profile keychain | `secure_input_keychain_unlock` |
| A human check you must not solve: CAPTCHA, picture or receipt quiz, "type the characters", slider puzzle, a QR code to scan with the phone | Capture it and ask in chat (next section) |
| An approval on the user's phone (app push with a number to tap, passkey) | Capture the approval box, say in chat which app and which number or button, and keep polling the page until it moves on (next section, steps 2 and 3) |

Passwords, API keys and codes are secrets: they go only through the link page or the tools, never through chat. The answer to a human check is not a secret (it is single-use and tied to this one browser session), so the chat is the fastest place for it.

When `secure_input_request` makes no link because the Aside vault is locked (`aside_vault_locked`, `aside_vault_state_unknown`), call `secure_input_vault_unlock` with `target: "aside"`, then make a new request. `aside_not_running`: ask the user to start Aside. `aside_busy`: ask again a little later. When a request ended because a store failed (the result names the store and its reason, for example `vault_locked` or `keychain_locked`), unlock that store with the matching unlock tool, then make a new request. A line about a failed submit on the open link message needs no answer from you: the request is still open and the user can send again from the same page.

## Aside native authentication is not a vault password

`native_auth_required` means the Aside extension is in native macOS authentication mode; it does not prove that a live, usable native secure field exists. The macOS login password is not the Aside vault password or a keychain-file password. `secure_input_vault_unlock target="aside"` returns `unavailable` / `native_input_unsupported` for this mode, with no OS password request or input link.

Do not request that OS password through `secure_input_request`, an `aside_unlock` page, keychain storage or chat. Do not use DOM fill, clipboard, AppleScript/global keystrokes or arbitrary foreground typing as a substitute. Tell the person that native input is unsupported and ask them to complete macOS authentication themselves; then recheck the vault. Never claim an Accessibility permission, a detected native mode or a successful test-UI input establishes real OS authentication acceptance.

## Human check: capture it and ask in chat

Do this first, before any other work in the turn. The page can expire, and an idle browser session is closed after `browser.inactivity_timeout` (120 s by default) or when the turn ends. Look things up after the question is posted, not before.

1. **Capture only the challenge box.** Take a screenshot clipped to the challenge container plus about 8 px, with `captureBeyondViewport` on and scale 2 (CDP `Page.captureScreenshot` with `clip`). It must show the question text, the image and any hint. It must not show the password field or anything else from the page. Look at the image yourself before sending: readable, nothing cut off.
2. **Send it to the same chat and thread right away**, in the middle of the turn: `hermes send --to <platform>:<chat_id>:<thread_id> "<one sentence> MEDIA:<png path>"`. A `MEDIA:` line in the final reply arrives too late, because the turn and usually the browser are gone by then. Write the sentence in the user's language and say what to answer and where, for example "Reply in this thread with the number of kg." In a shared thread, use the answer of the person who asked for the task.
3. **Keep the page and the turn alive while you wait.** Run browser calls of about 100 s that read the page URL every 20 s. The user's reply arrives as a steering message after a tool result. Do not give up after a few minutes: ending the turn closes the browser, so an answer or a phone approval that comes afterwards is lost and the whole sign-in has to start again.
4. **Type the answer exactly as given** into the challenge input and press the site's own confirm button. Do not guess, read the image yourself, use a solver service or switch to the audio version, even if you could.
5. **Expect the sign-in form again.** Many sites reload it after the check. Call `secure_input_login` again with the same `handle`. Done when it returns an outcome from the table above and, after `submitted`, the page shows whether you are signed in.
6. **A wrong answer or a new question:** capture the new one and ask again. After three failed rounds, stop and ask whether to go on, because the account can get locked.
7. **Delete the capture file** when you are done.
8. **Report the result from evidence:** the URL after sign-in and the names (not values) of the session cookies.

## Site notes

- NAVER (`nid.naver.com`): after a sign-in from a new device it can show "Please complete additional security verification" with a generated receipt and a question (how many kg of an item, a blank in the store address). Challenge box `.captcha_wrap`, answer input `#captcha`, confirm button `#log.login`. After a right answer the sign-in form comes back with `chp=` in the URL and "Please sign in again". Signed in: the `NID_SES` cookie exists (and `NID_AUT`, which is HttpOnly and shows only in CDP `Network.getCookies`, not in `document.cookie`).
- Facebook (`www.facebook.com/login`): a new device gets "Check your other device" (`/auth_platform/afad/`) with a 2-digit number to tap in the Facebook app; the number changes on every attempt. Signed in: the `c_user` and `xs` cookies exist.

## Pitfalls

- `secure_input_login` types the login id only when the page's host is the saved site's host; on a provider on another domain it stops instead of typing there. That is a limit, not a bug to work around.
- A refusal of a scheduled job sends no chat message; it shows only in the log and the list. Report it in the job's output.
- Do not take the password from `browser_vault` into a field with your own browser calls: that skips the places, the approval and the usage log.

## Verification

- Every saved-login sign-in went through `secure_input_login`, and its `outcome` is in your report.
- No password, code or unmasked login id appears in the chat.
