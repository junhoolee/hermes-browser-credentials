---
name: human-check
description: "Use when a login is blocked. Ask the user via link or chat."
version: 1.1.0
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [login, captcha, credentials, browser, secure-input]
---

# When a sign-in or task is blocked: ask the person

An agent that stops with "the site asked something I may not answer" has failed the user. When a credential or a human check blocks the work, hand the user exactly what they need to unblock it, through the right channel, and keep the page alive until they answer.

Not for questions about what is already saved (how many, which sites, which store): load `secure-input:saved-credentials`.

## Pick the route by what blocks you

| What blocks you | How to ask |
|---|---|
| No saved ID or password for the site | `secure_input_check`, then `secure_input_request` with `kind: login` |
| A missing API key or token | `secure_input_check`, then `secure_input_request` with `kind: api_key` |
| A one-time code (SMS, email, authenticator app) | `secure_input_enter_code` |
| A locked Bitwarden or Aside vault | `secure_input_vault_unlock` |
| A locked profile keychain | `secure_input_keychain_unlock` |
| A human check you must not solve: CAPTCHA, picture or receipt quiz, "type the characters", slider puzzle, a QR code to scan with the phone | Capture it and ask in chat (next section) |
| An approval on the user's phone (app push with a number to tap, passkey) | Capture the approval box, say in chat which app and which number or button, and keep polling the page until it moves on (next section, steps 2 and 3) |

Passwords, API keys and codes are secrets: they go only through the link page or the code tools, never through chat. The answer to a human check is not a secret (it is single-use and tied to this one browser session), so the chat is the fastest place for it.

## Human check: capture it and ask in chat

Do this first, before any other work in the turn. The page can expire, and an idle browser session is closed after `browser.inactivity_timeout` (120 s by default) or when the turn ends. Look things up after the question is posted, not before.

1. **Capture only the challenge box.** Take a screenshot clipped to the challenge container plus about 8 px, with `captureBeyondViewport` on and scale 2 (CDP `Page.captureScreenshot` with `clip`). It must show the question text, the image and any hint. It must not show the password field or anything else from the page, and it is never taken between filling the password and pressing submit. Look at the image yourself before sending: readable, nothing cut off.
2. **Send it to the same chat and thread right away**, in the middle of the turn: `hermes send --to <platform>:<chat_id>:<thread_id> "<one sentence> MEDIA:<png path>"`. A `MEDIA:` line in the final reply arrives too late, because the turn and usually the browser are gone by then. Write the sentence in the user's language and say what to answer and where, for example "Reply in this thread with the number of kg." In a shared thread, use the answer of the person who asked for the task.
3. **Keep the page and the turn alive while you wait.** Run browser calls of about 100 s that read the page URL every 20 s. The user's reply arrives as a steering message after a tool result. Do not give up after a few minutes: ending the turn closes the browser, so an answer or a phone approval that comes afterwards is lost and the whole sign-in has to start again.
4. **Type the answer exactly as given** into the challenge input and press the site's own confirm button. Do not guess, read the image yourself, use a solver service or switch to the audio version, even if you could.
5. **Expect the login form again.** Many sites reload the sign-in form after the check. Type the ID again, fill the password again from the same vault handle, and submit.
6. **A wrong answer or a new question:** capture the new one and ask again. After three failed rounds, stop and ask whether to go on, because the account can get locked.
7. **Delete the capture file** when you are done.
8. **Report the result from evidence:** the URL after sign-in and the names (not values) of the session cookies.

## Site notes

- NAVER (`nid.naver.com`): after a sign-in from a new device it can show "Please complete additional security verification" with a generated receipt and a question (how many kg of an item, a blank in the store address). Challenge box `.captcha_wrap`, answer input `#captcha`, confirm button `#log.login`. After a right answer the sign-in form comes back with `chp=` in the URL and "Please sign in again". Signed in: the `NID_SES` cookie exists (and `NID_AUT`, which is HttpOnly and shows only in CDP `Network.getCookies`, not in `document.cookie`).
- Facebook (`www.facebook.com/login`): fields `input[name=email]` and `input[name=pass]`; submit with Enter in the password field. A new device gets "Check your other device" (`/auth_platform/afad/`) with a 2-digit number to tap in the Facebook app; the number changes on every attempt. Signed in: the `c_user` and `xs` cookies exist.
