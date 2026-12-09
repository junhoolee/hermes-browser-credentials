---
name: human-check
description: "Use when a login needs a code, approval or captcha. Ask."
version: 2.0.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [login, captcha, second-factor, browser, browser-credentials]
---

# Signing in, and handing a second factor to a person

Sign in to a site with a saved login through `browser_credentials_login`, one call. When the site then asks for a one-time code, an approval on the phone or a captcha, do not stop and do not give up: hand that step to the user with the plugin's tools and go on when they have done it.

Not for: saving or changing a login or key (`browser-credentials:credential-save`), a locked store (`browser-credentials:vault-open-lock`), what is saved and where (`browser-credentials:saved-credentials`).

## Sign in with a saved login

1. Open the site's sign-in page with the browser tools. Call `browser_credentials_login` once with `site` (the page's host) or `handle` (from `candidates`, or `bw:<id>` for a login saved in Bitwarden). Done when you hold its `outcome`.
2. Act on `outcome`:

| `outcome` | Do |
|---|---|
| `submitted` | The password (and the code, when the login has an authenticator key) was sent. It does not mean signed in: look at the page and judge it yourself (step 3). |
| `no_login` | No saved login for this site: load `browser-credentials:credential-save`. |
| `ambiguous` | Nothing was typed. Ask the user which of `candidates` (masked ids, shown in backticks) to use, then call again with that `handle`. Never pick one yourself. |
| `origin_mismatch` | The page is not the login's site: open the right sign-in page, then call again. |
| `no_field` | No sign-in field was found (fields inside a frame are not supported). Tell the user; a site hint in the plugin's `login_hints` setting is theirs to add. |
| `needs_human` | Stopped before the password. `human_check` says why: `captcha` (next section), `code_without_key` (`browser_credentials_enter_code`), `unknown` (next section: look at the page and pick the row). |
| `refused` | This login may not be used here; nothing was filled. `reason`: `scope` or `approval_denied` or `approval_timeout` (the user changes places or approval with `!browser-credentials scope` and `!browser-credentials approval`), `store_disabled` (the login's store is not in the profile's `enabled_stores`), `config_error` (`enabled_stores` is wrong and must be fixed). Tell the user the reason and stop; never try another way in. |
| `timeout` | The call passed `login_timeout_seconds` before the password. Call once more; if it times out again, tell the user. |

3. After `submitted`, read the page with the browser tools. Signed in: go on. A wrong-password message: tell the user and do not call again (the account can get locked). A box after the sign-in (for example a password-expiry notice): press that box's own button yourself; the tool leaves the fields as they are, so "change later" can send the sign-in again. A code, an approval or a captcha: the next section. Never read a field's value or screenshot the page after the submit; the plugin takes the only screenshots this skill needs. Done when you know from the page whether the user is signed in.
4. If `browser_vault fill` answers "browser-credentials: browser_vault fill is blocked here for a saved login", call `browser_credentials_login` instead. If a `browser_vault` call is blocked naming `enabled_stores`, that profile leaves Hermes's own vault out: use only `browser_credentials_login` and `browser_credentials_enter_code`. Done when the sign-in went through one of these two tools.

Never type a saved password or code yourself, never read it from a store to type it, and never ask for it in chat. Payment cards and addresses are still filled with `browser_vault fill`.

The login tool never returns `device_approval`. A screen with no field, no account tile and no captcha ends as `needs_human` with `human_check` `unknown`: look at the page and decide which row of the next table it is. `device_approval` is only a `check` value you pass to `browser_credentials_human_check`.

## A second factor: pick the tool by what the page shows

| The page shows | Call | Then |
|---|---|---|
| A one-time code field (SMS, email, authenticator app) | `browser_credentials_enter_code` (pass the login's `handle` when you have one) | The user gets a screenshot of the page and, under it, a link to type the code. On success read the page again and go on. On `expired` or `cancelled` tell the user, and call again only if they want. On `pick_code_field` (several empty fields and none marked as the code field) the plugin numbered the fields in red. With `status` `look` it saved a screenshot of the numbered page in `capture_file`: look at it yourself with `vision_analyze` (reading the page's words here is fine), pick the code field's number and call again with `field` set to it (and the same `handle`); ask the user only if the image does not tell you. With `status` `asked` the user was asked for the number (no screenshot could be kept): end the turn and call again when the number comes. On `no_code_field` follow the `note`: hand the step to the user with `browser_credentials_human_check`. |
| An approval on the phone (an app push, a number to tap, a passkey) | `browser_credentials_human_check` with `check` `device_approval` and a one-line Korean `question` naming the app and the number or button | `next_action` `wait_for_page_change`: follow the result's `note` (read the page address and state every 10 seconds, up to 12 times; when 2 minutes pass without a change, ask in chat whether they approved). |
| A captcha, a picture quiz, "type the characters", a slider | `browser_credentials_human_check` with `check` `captcha` and a `question` saying what to answer in chat | `next_action` `wait_for_chat_reply`: end the turn. When the reply comes, type it exactly as given into the challenge input and press the site's own confirm button. |
| Anything else only a person can do | `browser_credentials_human_check` with `check` `other` | Same as a captcha: `wait_for_chat_reply`. |

- The screenshot before the code link is taken only when you go through `browser_credentials_enter_code`. Calling core `browser_vault` `enter_code` directly takes no screenshot, and this plugin blocks that call.
- `capture` in the result: `attached` (the screenshot went to the chat with your question), `file` (this chat cannot take a picture from the plugin: attach the image at `capture_file` to your reply), `skipped_plain_secret` (a password was shown as plain text on the page, so no screenshot was taken), `failed` (no screenshot). With any of these the question still went, `status` is `asked`, and you follow `next_action`.
- `status` `not_asked` with `reason` `bad_question`: your `question` was empty or over 300 characters. Write one shorter Korean line and call again.
- A captcha answer is not a secret: it is single-use and tied to this browser session, so the chat is the right place for it. Codes and passwords are secrets: only the link page takes them.
- Do not solve a captcha yourself, use a solver service or switch to the audio version, even if you could.
- After a check many sites show the sign-in form again: call `browser_credentials_login` again with the same `handle`. After three failed rounds of the same check, stop and ask whether to go on, because the account can get locked.

## Site notes

- NAVER (`nid.naver.com`): after a sign-in from a new device it can show a security check with a generated receipt and a question. After a right answer the sign-in form comes back with `chp=` in the URL. Signed in: the `NID_SES` cookie exists (and `NID_AUT`, which is HttpOnly and shows only in CDP `Network.getCookies`).
- Facebook (`www.facebook.com/login`): a new device gets a screen (`/auth_platform/afad/`) with a 2-digit number to tap in the Facebook app; the number changes on every attempt. Signed in: the `c_user` and `xs` cookies exist.

## Pitfalls

- `browser_credentials_login` types the login id only when the page's host is the saved site's host; on a provider on another domain it stops instead of typing there. That is a limit, not a bug to work around.
- A code field with no structural hint (only a label text next to it) reads as an id field. On such a screen do not call `browser_credentials_login` again: it can type the login id into the code field and submit it. Use `browser_credentials_enter_code`: with one empty field it uses that one, with several it asks the user for the number (`pick_code_field`). Never stop the login because the field was not recognised.
- A refusal of a scheduled job sends no chat message; it shows only in the log and the list. Report it in the job's output.
- Do not take the password from `browser_vault` into a field with your own browser calls: that skips the places, the approval and the usage log.

## Verification

- Every saved-login sign-in went through `browser_credentials_login`, and its `outcome` is in your report.
- Every code, approval or captcha went through `browser_credentials_enter_code` or `browser_credentials_human_check`.
- No password, code or unmasked login id appears in the chat.
