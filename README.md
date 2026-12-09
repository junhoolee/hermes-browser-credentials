# hermes-browser-credentials

`browser-credentials` is a [Hermes Agent](https://hermes-agent.nousresearch.com/) plugin that lets you give Hermes a credential without the value ever passing through Slack.
A credential here means one of four things: an API key, a website login (username and password), a password that a script on the Mac running Hermes reads from the macOS Keychain, or a one-time code that a website asks for in the middle of a login.
The same kind of page also takes the password that unlocks a Bitwarden vault or an Aside vault. Hermes uses that password once to unlock the vault and does not store it (see [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault) and [Unlocking an Aside vault](#unlocking-an-aside-vault)).

How it works:

- The Slack conversation receives a message that describes the request and has an "입력 페이지 열기" (open input page) link button. The value itself never goes to Slack.
- The link opens an input page that the computer running Hermes starts for that one request only.
- You type the value into that page. The browser encrypts it and sends it straight to the computer running Hermes.
- That computer decrypts the value and saves it where you chose. The Slack message is then replaced by a result line such as "saved".

> **Language: the user interface is Korean only.**
> The input page, the Slack messages, the `!browser-credentials` command replies and the notes the agent receives are all written in Korean. There is no English version yet.
> This README quotes the Korean text you will see with an English translation (in parentheses, or to the right of each line in the sample messages), so you can match what is on screen.

> **Platform: tested only on macOS, with Hermes Agent v0.23.3.** The Keychain store works only on macOS. The plugin also needs [Tailscale](https://tailscale.com/). See [Requirements](#requirements).

## Why not just paste it into Slack

A value you type into a chat message passes through Slack's servers.
By default Slack keeps messages for the lifetime of the workspace ([Slack help](https://slack.com/help/articles/115005393586-Edit-message-retention-settings-for-specific-conversations): "By default, Slack will retain all messages for the lifetime of your workspace").
A value typed into a Slack modal (an input dialog opened by a Slack app) also passes through Slack's servers, and Slack's own documentation says not to ask for passwords in modals ([Slack modals documentation](https://docs.slack.dev/surfaces/modals/), "Don't prompt for login information").
Hermes itself asks for login one-time codes through a Slack button that opens such a modal.
This plugin therefore takes values on a separate page instead of in Slack.

## What you can enter and where it is stored

Two terms first:

- **Profile**: an independent workspace inside Hermes. Each profile has its own configuration, `.env` file and vault. The `default` profile's folder is `~/.hermes`; any other profile's folder is `~/.hermes/profiles/<profile name>`.
- **Store**: a place a value is saved to. There are five. The Korean label each store has on the input page is in quotes.
  - `.env` ("설정 파일(.env)"): the environment-variable file in the profile's folder. Values are not encrypted.
  - vault ("Hermes 암호화 저장소(vault)"): Hermes's encrypted store, one per profile. Hermes uses the logins saved here to fill in login forms in its browser.
  - Aside vault ("Aside 금고"): the password vault of the Aside browser on the Hermes computer, for website logins only. It is offered only where Aside is set up (see [Saving a login to the Aside vault](#saving-a-login-to-the-aside-vault)).
  - Bitwarden ("Bitwarden"): the Bitwarden vault Hermes uses, for website logins only. It is offered only when Hermes holds that vault unlocked or the agent chose this store (see [Saving a login to Bitwarden](#saving-a-login-to-bitwarden)).
  - macOS Keychain ("Mac 키체인"): the macOS password store, written with macOS's `/usr/bin/security` command. The plugin keeps its own items in a keychain file of the profile, `~/Library/Keychains/hermes-<profile>.keychain-db` (see [The profile keychain and its password](#the-profile-keychain-and-its-password)). Items on the allow list `keychain_items` stay in the default keychain (usually `login`) of the macOS user account that runs Hermes.

| What you enter | Stores you can choose | Store selected at first |
|---|---|---|
| API key | `.env`, macOS Keychain. You may select both. | `.env` |
| Website login (username type, username, password, and optionally an authenticator setup key) | vault, and the Aside vault and Bitwarden where they are offered. You may select several. | vault |
| Keychain password (a password a script on this Mac reads from the Keychain) | macOS Keychain only | macOS Keychain |
| One-time code during a login | none. It is never stored. | none |

How each store keeps the value:

- `.env`: one `NAME=value` line in the chosen profile's `.env`. If a line for the same variable exists, that line is overwritten, but only by a request that allows overwriting (see [Values that already exist](#values-that-already-exist)). Other lines are not touched. If saving fails, the file is left exactly as it was.
- vault: a login item for that site's address in the chosen profile's vault. If an item already exists for the same site address and the same username, it is overwritten only by a request that allows overwriting: the new item is saved and then the old one is deleted. If you leave the "2차 인증 키(선택)" (2FA key, optional) field empty, the old item's authenticator setup key is moved to the new item. If that key cannot be moved, nothing is saved and the old item stays. Items saved under a different username stay.
- Aside vault: a login item in the Aside vault account you choose. If an item already exists for the same site and the same username, its password is changed only by a request that allows overwriting. The rules are in [Saving a login to the Aside vault](#saving-a-login-to-the-aside-vault).
- Bitwarden: a login item in the Bitwarden vault. If an item already exists for the same site and the same username, its password is changed only by a request that allows overwriting. The rules are in [Saving a login to Bitwarden](#saving-a-login-to-bitwarden).
- macOS Keychain: one Keychain item, found by two names, `service` and `account`. How those names are chosen is in [Keychain item names](#keychain-item-names). If an item with those names exists, its value is overwritten only by a request that allows overwriting, and the old value cannot be recovered.
- One-time code: Hermes types it once into the code field of the login page it is working on, then discards it.

API keys and Keychain passwords may contain only characters you can type on a US keyboard (ASCII letters, digits, symbols and spaces). An API key may be up to 4,096 characters. Any value going into the Keychain (a Keychain password, or an API key with the Keychain store selected) must be at most 1,024 characters and must not start or end with a space. The reason: `security find-generic-password ... -w`, the command a script uses to read the value, prints a value with other characters as a hexadecimal string, and prints spaces at the start or end as they are. A value saved to `.env` must be one line of ASCII, because Hermes's own `.env` writer accepts only that. A website login password may contain any characters except line breaks and control characters, up to 1,024 characters, and is saved exactly as typed, including spaces at the start or end.

You do not need to create or unlock a vault first. If the profile has no vault yet, Hermes creates the vault file and its key when the first login is saved.

You choose the username type on the input page with one of three buttons: "이메일" (email), "사용자 이름" (user name), "전화번호" (phone number).
The choice changes the label and example of the username field and is saved with the vault item. Hermes fills login forms the same way whichever type you pick.
An authenticator app is a phone app that makes time-based login codes (TOTP). The authenticator setup key is the key a site shows next to a QR code when you add your account to such an app. It is not the 6-digit code that changes at every login. The input page calls it "2차 인증 키(선택)" (2FA key, optional) and takes a base32 setup key or an `otpauth://totp/...` address.
If you save the setup key with the login, Hermes generates the code itself when that site later asks for one during a login, and no input page is opened.

### Keychain passwords

Use a Keychain password request for a password that a script on this Mac reads from the Keychain with the `security` command, for example a backup script's password.
The value is saved to the macOS Keychain only.
On the input page you type the password twice, once in each of two fields; the two must match before you can send.
The value rules are the Keychain rules above.
In the Slack message and on the input page this request type is called "비밀번호" (password).
You do not choose a profile on the input page. The profile shown in the Slack message is the profile whose [audit log](#audit-log) records the request. It is the profile of the conversation the request came from, unless the agent set another one with the tool argument `target_profile`. A plugin-owned item is saved in the keychain file of that profile.

### Keychain item names

The agent or the command passes only one name, `keychain_item`. The plugin turns that name into the actual Keychain item:

- **A name on the Keychain allow list.** The allow list is the setting `keychain_items`, where you list Keychain items the plugin may write to, normally items a script already reads (see [Letting the plugin write to an existing Keychain item](#letting-the-plugin-write-to-an-existing-keychain-item-keychain_items)). If the name equals an entry's `id`, the plugin writes to the existing item with that entry's `service` and `account`. Allow-list entries can only be used by Keychain password requests; if the agent passes an allow-list `id` for an API key, the tool refuses the request.
- **Any other name.** The plugin uses its own item in the profile's keychain file: `service` is `hermes-secure-input.<name>` and `account` is `hermes-secure-input`. The name must be 1 to 40 characters of lowercase letters, digits and `-`, starting with a lowercase letter or a digit.
- If such a plugin-owned item does not exist yet, the input page says "새 항목입니다. 값을 쓸 프로그램이 이 항목 이름과 키체인 계정 이름으로 읽게 되어 있는지는 값을 보낸 뒤 그 프로그램의 설정에서 직접 확인하세요." (This is a new item. After sending, check in the reading program's own settings that it reads this item name and Keychain account name.) The agent's result carries a different note: no program reads this item yet, the user has to check that in the program's settings, and the agent should tell the user the item name and account name and must not read the item's value. Changing a script to read the new item is up to you.
- When an API key is saved to the Keychain and the agent passes no name (the `!browser-credentials key` command never does), the name is the variable name in lowercase with `_` changed to `-`. For example, `EXA_API_KEY` is saved under the service `hermes-secure-input.exa-api-key`. If that name breaks the name rules above (for example, a variable starting with `_` or longer than 40 characters) or is the same as an allow-list entry's `id`, `service` or `account` (ignoring case), the Keychain store cannot be used for that key unless the agent passes a name of its own. The `!browser-credentials key` command cannot pass one, so save such a key to `.env`. If the agent asked for the Keychain store for such a key, no link is made and the agent is told to pass a name. Otherwise the link is made and the Keychain row on the input page says "지금은 Mac 키체인에 저장할 수 없습니다." (cannot save to the macOS Keychain now) and "키체인 항목 이름이 이름 규칙에 맞지 않습니다." (the Keychain item name does not follow the name rules).

### Which stores are selected in advance

The "저장 위치" (stores) list on the input page shows one row for each store that the request type can use.

- When the agent makes a request it may choose which stores to select and give a reason for each. Those stores start selected, and each reason is shown as a quotation under "AI 모델이 이 저장 위치에 적은 이유" (the reason the AI model gave for this store). The Slack message shows it too, as a bullet: the row name `Hermes가 적은 이유(Mac 키체인)` (reason Hermes gave (macOS Keychain)) in bold, two spaces, then the quoted reason `"..."`, with no colon between them. Double quotes (`"`) inside a reason are shown as single quotes (`'`), so a reason cannot close the quotation and continue as if the plugin were speaking.
- In the Slack message the facts are one bulleted list, one fact per bullet: the plugin's fixed row name (such as "목적", "저장 위치") in bold, then the text. The title is a large header, and the time limit's first sentence and the overwrite warning are bold. Reasons, the purpose text, the label, and the allow list's `label` and `used_by` are sent after the row name as unstyled text (a Block Kit `rich_text` `text` element without a style), exactly as written. The plugin never makes link, mention, channel, emoji or date elements from them. In a test post, Slack stored such text unchanged as plain text, and Slack's Block Kit Builder preview showed it as typed: `*bold*`, `_italic_`, `~strike~`, `` `code` ``, emoji names such as `:smile:`, addresses, link syntax and mention syntax with made-up ids stayed plain characters, not formatting, emoji images, links or mentions. The result message (which contains the label) works the same way. Outside Slack (CLI, the Hermes desktop app, other messengers), and when the plugin falls back to a plain text message because it could not send the Slack button message, the Hermes gateway decides how text looks. The plugin cannot stop formatting there, so the same text may show up formatted or as a link.
- If the agent chooses nothing, the "Store selected at first" column of the table above applies.
- For an API key, whatever the agent chose, every store where a key with that variable name was ever saved successfully also starts selected. This history is shared by all profiles: a past save to the `worker` profile's `.env` also selects `.env` for a request that saves to `default`. This stays so even after you delete that value (see [The copies record](#the-copies-record)). You can still switch it off on the page.
- With an API key you switch each of its two stores on or off yourself. A website login with the Aside vault row also has two stores that you switch on or off. A website login without that row and a Keychain password have only one store each, which cannot be switched off. At least one store must be selected to send.
- If you switch off `.env` for an API key, the page warns: "Hermes는 이 키를 `.env`에서 읽습니다. 끄면 Hermes는 이번에 넣는 키를 쓰지 못하고, `.env`에 이미 값이 있으면 그 값은 바뀌지 않습니다." (Hermes reads this key from `.env`. If you switch it off, Hermes cannot use the key you are entering now, and any value already in `.env` stays unchanged.) To let Hermes use a key kept only in the Keychain, see [Using an API key kept only in the Keychain](#using-an-api-key-kept-only-in-the-keychain).
- You can send anyway after the warning. The agent cannot lock a store on or off.

### Saving to several stores

Only an API key, or a website login with the Aside vault row or the Bitwarden row, can have more than one store selected. The stores are written in this order: `.env`, vault, Aside vault, Bitwarden, Keychain. So an API key is written to `.env` first and then to the Keychain, and a website login is written to the vault first, then to the Aside vault, then to Bitwarden.

- Before writing anything, the plugin checks every selected store. If any one of them cannot be written, nothing is written anywhere (when the reason is on the store's side, such as a lock, the request can end at once; see "A store failure the page cannot fix" under "Saving a login to the Aside vault" below). The page says "아무 데도 저장하지 않았습니다" (nothing was saved), with the store that cannot be written and why. This does not count as a failed attempt, and your input stays on the page. Fix the cause, or, for an API key, switch that store off, and send again from the same page.
- If one store fails in the middle of writing, the stores already written are not rolled back. The page title is "일부만 저장했습니다" (only partly saved) and it shows, per store, whether it was saved. To fill in the store that failed, ask for a new link and send with that store selected. (If an already-saved store is also selected, it is written again with the value you enter this time.)
- If none of the selected stores could be saved, it counts as one failed attempt and you can send again from the same page.

### Values that already exist

The plugin does not overwrite a saved value unless the request allows it.

- Before the agent makes a link, it calls the tool `browser_credentials_check`. The tool tells, for each store, whether a value is already there. It never returns a value or its length, makes no link, sends no Slack message and writes no audit log line.
- `.env` variables and Keychain items have names that are known before the link is made. If a store selected in advance already holds a value, the link is made only when the agent passes `overwrite=true` or the command has `--overwrite`. The tool description tells the agent to pass `overwrite=true` only after you agreed. Otherwise no link is made: the agent gets the error code `would_overwrite`, and the command replies "이미 값이 있어 요청을 만들지 않았습니다: … 덮어쓰려면 명령 끝에 --overwrite 를 붙이세요." (No request was made because a value already exists: …. To overwrite, add --overwrite at the end of the command.)
- When an overwriting request is made, the Slack message has the line "이미 있는 값을 덮어쓰는 요청입니다: …" (this request overwrites an existing value: …). The input page shows a warning right above the send button that starts with the store's name, for example "Mac 키체인: 이 이름의 항목에 이미 값이 있습니다. 보내면 기존 값을 덮어씁니다. 예전 값은 되돌릴 수 없습니다." (macOS Keychain: this item already has a value. Sending overwrites the existing value. The old value cannot be recovered.)
- For a website login, you type the username on the page, and the page compares it with the usernames already saved for that site in the profile the request was made for. If the request allows overwriting, the page warns right above the send button: "이 아이디로 저장된 로그인이 있습니다. 보내면 덮어씁니다. 2차 인증 키 칸을 비워 두면 예전 2차 인증 키는 그대로 둡니다." (a login with this username exists; sending overwrites it; if you leave the 2FA key field empty, the old 2FA key is kept). If the request does not allow it, the page switches the send button off and says above it "이 아이디로 저장된 로그인이 이미 있어 덮어쓸 수 없습니다." (a login with this username already exists and cannot be overwritten), followed by how to ask again; another username can still be sent.
- An overwrite is allowed only in the profile the request was made for, and only for a value that was already there when the link was made. Right before writing, the plugin checks once more. A value that appeared after the link was made is not overwritten, and if you switch to another profile on the page, no value in that profile is overwritten (the page then shows no overwrite warning for that profile). That store is then handled as in the pre-write check of [Saving to several stores](#saving-to-several-stores): nothing is written anywhere, it does not count as a failed attempt, and your input stays on the page.
- After a save that overwrote a value, the Slack result line adds "(기존 값 덮어씀)" (existing value overwritten) after that store.

### Saving a login to the Aside vault

Aside is a web browser with its own password vault, the Aside vault. Aside's browser fills login forms from that vault.
Where Aside is set up on the Hermes computer, a website login request can save the login to the Aside vault as well, so that the Aside browser can use it too.

- The input page then shows a second store row, "Aside 금고" (Aside vault), under the vault row. If the agent does not choose the stores, only the vault row starts selected. If the agent chooses them, only the rows it chose start selected (for example, if it names only the Aside vault, only the Aside vault row starts selected; see [Which stores are selected in advance](#which-stores-are-selected-in-advance)). If you select both, one login you enter is saved to both.
- The row is offered when three things hold: the setting `aside_vault_enabled` is not `false` (it is on by default), the plugin finds the Aside command-line tool `aside`, and Aside has at least one browser profile connected to a vault account. Requirements are in [Requirements](#requirements).
- If the Aside app is not running, the row is still shown, but it cannot be switched on, and it says "Aside 앱이 떠 있지 않습니다." (the Aside app is not running). The plugin never starts the Aside app.
- A login request started with `!browser-credentials login` offers the row by the same rules as the agent's request. With one vault account, that account is already chosen; with several, you choose on the page. (Up to 0.6.1 the command's page never had the row.)
- To stop offering the row, run `hermes config set plugins.entries.browser-credentials.settings.aside_vault_enabled false`. It applies from the next request.

**Vault accounts.** In Aside, one or more browser profiles connect to a vault account, and the vault belongs to that account. The plugin works per vault account, not per browser profile.

- Browser profiles connected to the same vault account are one choice on the page. Each choice shows its browser profile names, then the account in parentheses, usually an email address.
- With two or more vault accounts, you choose one in the box "Aside 금고" (Aside vault). With one vault account there is no box; the page just names it.
- The page never shows a vault account's id. Slack and the agent get only an 8-character id that the plugin makes from it, and the browser profile names. They never get the account's email address.
- While only the Aside vault row is selected, the page hides the "저장할 프로필" (profile to save to) box, because the Aside vault does not belong to any Hermes profile.
- If the vault account has sync switched on, Aside sends an encrypted copy of the saved item to Aside's servers. This is how the Aside vault itself works, and the plugin cannot switch it off. The tool `browser_credentials_check` tells the agent, per vault account, whether sync is on.

**Adding or changing a login.** The plugin looks in the chosen vault account for items with the same site and exactly the same username. The search on Aside's vault screen also lists other sites' items (an item is listed when the search text appears anywhere in its name, username or addresses). So for each row with the same username the plugin opens the item's edit form, reads its stored site addresses (an item it does not change is left without saving), and counts the item only when one address has exactly the requested site's host (`sub.example.com` is not `example.com`). If there are more than 3 such rows, or the address of one cannot be read, nothing is written to the Aside vault and the result is `internal_error`. Then:

- No such item: the plugin adds a new login item with the label as its name, the username, the password and the site address.
- One such item, and the request allows overwriting: the plugin changes that item's password and nothing else. A request allows this only when the agent passed `overwrite=true` and the chosen vault account already had an item for that site when the link was made. The page then shows, right above the send button, "Aside 금고: 같은 아이디의 로그인이 있으면 덮어씁니다." (Aside vault: a login with the same username is overwritten.)
- One such item, and the request does not allow overwriting: nothing is written to the Aside vault, and the result is `exists`.
- Two or more such items: nothing is written to the Aside vault, and the result is `ambiguous`. Tidy them up in the Aside vault itself.
- An authenticator setup key goes in only when a new item is added. A changed item keeps its old key. When a new item is added but the plugin cannot find the key field, the item is saved without the key.
- If you typed an authenticator setup key and it did not go into the Aside vault (a changed item, or a new item whose key field was not found), the result says "Aside 금고에는 2차 인증 키를 넣지 않았습니다." (no 2FA key was put in the Aside vault).

**A locked Aside vault.** If the vault is locked when saving, the plugin tries once to open it with the Aside password from the setting `aside_password_keychain_item` (see [Unlocking an Aside vault](#unlocking-an-aside-vault)). It sends no link for this. If the vault stays locked, nothing is written to it, and the result is `vault_locked`.

**Checking the lock before the link.** When the Aside vault row starts switched on (the agent chose it, or [`enabled_stores`](#limiting-the-stores-a-profile-uses-enabled_stores) leaves the Aside vault as the only login store), the plugin reads the lock state of each vault account the page could offer before it makes the link. A locked account is opened once with the `aside_password_keychain_item` value, as above. Reading the state opens Aside's vault screen for each account, so the link appears that much later. The lock detection was measured in this release on Aside framework `1.0.1125.1` (vault extension `1.26.1124.1745`).

- No account is open: no link is made. The agent gets the error code `aside_vault_locked` (or `aside_vault_state_unknown` when the state could not be read) and is told to call `browser_credentials_unlock` with `target` `aside` and then ask again. The command `!browser-credentials login` replies "Aside 금고가 잠겨 있어 링크를 만들지 않았습니다. `aside-unlock` 명령으로 금고를 연 뒤 다시 요청하세요." (no link was made because the Aside vault is locked; open it with the `aside-unlock` command and ask again).
- The Aside app is not running: no link is made (`aside_not_running`). Open the Aside app and ask again. Another vault-screen job still running: no link is made (`aside_busy`); ask again a little later.
- Some accounts are open: the link is made with only the open accounts as choices, and the link message adds "열려 있지 않은 Aside 금고 {n}개는 고를 수 없습니다." (the {n} Aside vaults that are not open cannot be chosen). The agent's result carries the same number as `aside_excluded`.
- `browser_credentials_check` shows each Aside vault account's `state` (`locked`, `unlocked` or `unknown`) under the same condition, reading only.

**A failed submit is shown on the link message.** While the input page stays open, a submit that could not be saved adds a line to the Slack link message, for example "2번째 제출을 저장하지 못했습니다(사유 Aside 금고: …). 같은 페이지에서 다시 보낼 수 있습니다. 남은 시도 3번." (the 2nd submit could not be saved (reason …); you can send again from the same page; 3 tries left). The agent does not have to answer this line; the request is still open.

**A store failure the page cannot fix ends the request at once.** If every selected store failed with a reason on the store's side (for example `aside_not_running`, or a lock reason), the request ends right away instead of waiting for another send. The lock reasons are the three for a store that locked after the link was made: `vault_locked` (Aside vault), `bitwarden_locked` (Bitwarden) and `keychain_locked` (profile keychain). If one of the failures is a lock reason, the request ends even when it has another store row that was usable when the link was made. Without a lock reason, the request ends only when it has no such row. The page shows the end screen "저장하지 못했습니다" (could not save) with each store and its reason, and the agent's note says the reason and what to do before making a new request. For a lock reason, open that store with `browser_credentials_unlock`, then make a new request. Up to 0.6.x such a request stayed open and the page asked you to fix the cause and send again.

**How the plugin knows the login was saved.** Saving to the Aside vault has a time limit of 120 seconds, added to the Hermes vault's 30 seconds when both are selected (see [How long a link lives](#how-long-a-link-lives)).

- The plugin decides whether the login was saved only from the Aside vault's own record of changes (its audit log), not from the screen. The reason is that Aside can finish a save after the plugin has stopped waiting for it.
- After the save itself ends, the plugin reads that record again for up to 30 seconds; those 30 seconds are part of the Aside vault's 120 seconds.
- If no record of this save appears in that time, the plugin does not call it a failure. The result is `unknown`, and Slack and the agent get "Aside 금고 {vault}에 저장됐는지 알 수 없습니다. Aside 금고에서 직접 확인하세요." (could not tell whether it was saved to Aside vault {vault}; check in the Aside vault yourself). Then check in the Aside vault whether the login is there.

### Saving a login to Bitwarden

When Hermes uses a Bitwarden vault, a website login request can also save the login to that vault. `browser_credentials_login` then uses the saved login with the handle `bw:<item id>`.

- The input page shows a store row "Bitwarden" with the line "Bitwarden 금고의 로그인 항목으로 저장합니다" (saves it as a login item in the Bitwarden vault) under it.
- The row appears in two cases. First, the agent put `bitwarden` in the request's stores; the row then starts selected. Second, Hermes holds that profile's Bitwarden vault unlocked; the row then starts unselected, and you can select it.
- A request where the agent chose the Bitwarden row checks Bitwarden before the link is made. If the vault is locked, no link is made and the answer is `bitwarden_locked`; the agent then calls `browser_credentials_unlock` with `target` `bitwarden` to open the vault and asks again. Without the Bitwarden CLI `bw` the answer is `bw_not_found`, and with Bitwarden turned off in the Hermes settings (`vault.bitwarden.enabled`) it is `bitwarden_backend_off`; neither makes a link.
- If the vault locks after the link is made, the send fails with `bitwarden_locked` and the request ends there (see "A store failure the page cannot fix" in [Saving a login to the Aside vault](#saving-a-login-to-the-aside-vault)). Open the vault, then make a new request.
- Overwriting: the plugin looks for a login item with the same site address and the same username (ignoring spaces at either end). With none, it adds a new item. With one, and a request that allows overwriting (the agent passed `overwrite=true`), it changes only that item's password, and the 2FA key too if you typed one. With one and no permission, it writes nothing and the result is `exists`. With two or more, it writes nothing and the result is `ambiguous`.
- After writing, the plugin runs `bw sync` once more. If that sync fails, the save still counts as saved.
- The save limit is 90 seconds. With the vault also selected, it is added to the vault's 30 seconds (see [How long a link lives](#how-long-a-link-lives)).
- The saved handle is `bw:<item id>`, and the agent passes it to `browser_credentials_login`. In the result of the check tool `browser_credentials_check`, the Bitwarden row is under the top-level key `bitwarden`.

### Which browser uses which store

| Store | Where the value is used |
|---|---|
| Hermes vault | Hermes's browser. The agent calls this plugin's `browser_credentials_login`, which logs in with the saved login in one call (see [Logging in with a saved login](#logging-in-with-a-saved-login)). |
| Bitwarden | Hermes's browser, the same way: `browser_credentials_login` uses a login kept in Bitwarden too (handle `bw:<item id>`). The Bitwarden vault has to be unlocked first (see [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault)). |
| Aside vault | The Aside browser. A login in the Aside vault is used only by the Aside browser's autofill. When Hermes starts an Aside browser task with the `aside` command, Aside fills it. |
| macOS Keychain, `.env` | Scripts and API calls. A script reads a Keychain value with the `security` command, and Hermes reads API keys from `.env`. |

`browser_credentials_login` never reads the password or the code itself. It asks Hermes's own `browser_vault` to fill the password and to enter the one-time code, so the value goes from the store straight into the page. By default the agent can no longer call `browser_vault fill` itself for a saved login: the plugin blocks that call and tells the agent to use `browser_credentials_login` (setting `intercept_core_fill`, see [Intercepting Hermes's own prompts](#intercepting-hermess-own-prompts-on-by-default-can-be-switched-off)). Filling a saved payment card or address with `browser_vault fill` is not blocked.

## Requirements

- **Hermes Agent**: built and tested on v0.23.3. Older versions were not checked; if yours is older, update Hermes first (`hermes update`, see [Updating Hermes](https://hermes-agent.nousresearch.com/docs/getting-started/updating)). `hermes --version` shows the installed version; its first line looks like `Hermes Agent v0.23.3 (2026.9.24) · ...`. The Python packages the plugin needs (a web server and a cryptography library) already come with Hermes, so there is nothing else to install.
- **Operating system**: the computer running Hermes was tested on macOS only. Other systems were not checked. The macOS Keychain store works only on macOS.
- **Tailscale**: a service that joins your devices into one private network, called a tailnet. Follow the [Tailscale quickstart](https://tailscale.com/docs/how-to/quickstart) to install it and add devices. You need all of the following:
  - Tailscale is installed and logged in on the computer running Hermes.
  - The device you type values on (phone or PC) is in the same tailnet with Tailscale switched on, and the tailnet's access rules allow that device to connect to the plugin's port on the Hermes computer (10000 by default, see [The port of the links](#the-port-of-the-links-https_port)). You type values in that device's browser. Who else can connect is in [Who can open a link](#who-can-open-a-link).
  - If the device you read Slack on is not in the tailnet, the input page does not open there. Press the same Slack message's button on another device that is in the tailnet, within the open limit (60 seconds by default). A try on which the page did not load does not use up the link (what counts as opening is in [How long a link lives](#how-long-a-link-lives)).
  - If the device you type on cannot join the tailnet, you can switch on Tailscale Funnel instead (see [Opening links from outside the tailnet (Tailscale Funnel)](#opening-links-from-outside-the-tailnet-tailscale-funnel)). With Funnel the typing device needs no Tailscale, but the Hermes computer needs the `funnel` permission in the tailnet policy.
  - MagicDNS (names for tailnet devices) and HTTPS certificates are enabled for the tailnet. Both are switched on in the admin console's [DNS page](https://console.tailscale.com/admin/dns): MagicDNS under its MagicDNS section ([MagicDNS docs](https://tailscale.com/docs/features/magicdns)), HTTPS with "Enable HTTPS" under "HTTPS Certificates" ([Enabling HTTPS docs](https://tailscale.com/docs/how-to/set-up-https-certificates)). Tailscale warns when you enable HTTPS that the names of devices that get certificates are published in a public certificate log. The plugin does not work without HTTPS certificates, so if you cannot accept device names in a public log, you cannot use this plugin.
  - Tailscale Serve is available. Serve makes a web server on this computer reachable over HTTPS from devices that can connect to this computer through Tailscale, not from the public internet (see [Who can open a link](#who-can-open-a-link)). Serve needs HTTPS certificates enabled ([Tailscale Serve docs](https://tailscale.com/docs/features/tailscale-serve)).
  - The plugin looks for the Tailscale command-line tool in this order. If the environment variable `BROWSER_CREDENTIALS_TAILSCALE_BIN` has a value, that value is used even if no file exists at that path. Otherwise `/Applications/Tailscale.app/Contents/MacOS/Tailscale` is used, and if that does not exist either, `tailscale` from `PATH`. If you installed the macOS app, the app path above is the command-line tool and you do not need to set anything, even if `which tailscale` prints nothing.
  - Only if you need `BROWSER_CREDENTIALS_TAILSCALE_BIN`: add the line `BROWSER_CREDENTIALS_TAILSCALE_BIN=<path>` with a text editor to the `.env` of the profile that starts the gateway (use an editor because the plugin itself refuses to save names starting with `BROWSER_CREDENTIALS_`). In the standard setup the `default` profile starts the gateway, so that is `~/.hermes/.env`. Hermes reads that `.env` into its environment at startup, so restart the gateway after adding the line (`hermes gateway restart`).
- **Slack** (optional): to use the plugin from Slack, the Hermes gateway must be connected to Slack. The gateway is the Hermes process that handles messenger and CLI conversations. The plugin also works in Hermes CLI conversations (see [Starting a request yourself](#starting-a-request-yourself-with-a-command)).
  - `hermes gateway status` shows only whether the gateway is running, not whether Slack is connected. To check Slack, run `grep -E "slack (connected|failed to connect)" ~/.hermes/logs/gateway.log | tail -1` on the Hermes computer. `✓ slack connected` means connected; `✗ slack failed to connect` means it could not connect. If nothing is printed, restart the gateway with `hermes gateway restart` and run the same command again: at startup the gateway tries to connect to Slack if Slack is enabled and writes one of the two lines. If there is still nothing, Slack is not enabled on this gateway.
  - If Slack is not connected or not enabled, follow the [Hermes Slack setup guide](https://hermes-agent.nousresearch.com/docs/user-guide/messaging/slack).
- **Bitwarden CLI** (optional): needed only to unlock or lock a Bitwarden vault, or to save a login to it (see [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault) and [Saving a login to Bitwarden](#saving-a-login-to-bitwarden)).
  - Install the Bitwarden CLI `bw` on the Hermes computer, for example with `brew install bitwarden-cli`. If `bw` is not on `PATH`, put its path in Hermes's setting `vault.bitwarden.binary_path`.
  - Hermes itself uses Bitwarden as a source of logins as soon as it finds `bw`. To stop that, run `hermes config set vault.bitwarden.enabled false`. With that setting the plugin's unlock tool answers `unavailable` (reason `backend_off`) and does not run `bw`.
- **Aside** (optional): needed only to save logins to the Aside vault or to unlock it (see [Saving a login to the Aside vault](#saving-a-login-to-the-aside-vault) and [Unlocking an Aside vault](#unlocking-an-aside-vault)).
  - The Aside app and its command-line tool `aside` are installed on the Hermes computer. The plugin uses the path in the environment variable `BROWSER_CREDENTIALS_ASIDE_BIN` if it has a value, and otherwise `aside` from `PATH`.
  - The Aside app is running whenever the plugin needs the vault. The plugin never starts the Aside app.
  - At least one Aside browser profile is connected to a vault account.
- The input page is committed to the repository already built (`browser_credentials/static/`). You do not need Node.js just to use the plugin.

Check Tailscale on the Hermes computer before installing, with the two commands below. Neither changes any setting. If you installed the macOS app and have no `tailscale` command, use `/Applications/Tailscale.app/Contents/MacOS/Tailscale` instead of `tailscale` here and in every other `tailscale` command in this README.

```bash
tailscale status --json | grep -E '"BackendState"|"MagicDNSEnabled"|"CertDomains"|ts\.net"$'
tailscale serve status
```

When things are ready, the first command prints lines like these. Device and tailnet names differ for every setup.

```text
  "BackendState": "Running",
    "MagicDNSEnabled": true
  "CertDomains": [
    "my-mac.tail1234.ts.net"
```

- `"BackendState": "Running"` means this computer is logged in to Tailscale and connected.
- `"MagicDNSEnabled": true` means MagicDNS is on.
- The name on the line after `"CertDomains"` is the name this computer can get an HTTPS certificate for, which means HTTPS certificates are enabled. Input page addresses start with `https://<that name>:10000/` (the port is the setting `https_port`; with port 443 the address has no port). If no name appears, as in `"CertDomains": null`, HTTPS certificates are off; switch them on in the DNS page above.
- `tailscale serve status` shows what Serve currently publishes. With no other Serve configuration it prints "No serve config". If the command ends without an error, this computer can use Serve commands. If it fails, look up the error message in the [Tailscale Serve docs](https://tailscale.com/docs/features/tailscale-serve), fix it and run the command again.

## Install, enable, disable, remove

Run these commands on the computer running Hermes.

### Install and enable

Download the repository:

```bash
git clone https://github.com/junhoolee/hermes-browser-credentials.git ~/hermes-browser-credentials
```

Create a link named exactly `browser-credentials` in Hermes's user plugin folder, pointing to the downloaded folder:

```bash
mkdir -p ~/.hermes/plugins
ln -s ~/hermes-browser-credentials ~/.hermes/plugins/browser-credentials
```

Enable the plugin. Hermes does not load a user plugin until it is enabled.

```bash
hermes plugins enable browser-credentials
```

Check that it is in place:

```bash
hermes plugins list --user
hermes plugins doctor browser-credentials
hermes tools list --platform slack
```

- `hermes plugins list --user` should show `browser-credentials` as `enabled`.
- `hermes plugins doctor browser-credentials` should print "OK: runtime discovery, manifest parsing, import, and registration passed".
- `hermes tools list --platform slack` should show `browser_credentials` as `enabled`. `browser_credentials` is the toolset that holds this plugin's eight tools (`browser_credentials_check`, `browser_credentials_request`, `browser_credentials_enter_code`, `browser_credentials_unlock`, `browser_credentials_lock`, `browser_credentials_inventory`, `browser_credentials_login` and `browser_credentials_human_check`); `enabled` means the agent in Slack conversations can use them.
- If something differs, see the first entry of [Troubleshooting](#troubleshooting).

Finally restart the gateway. The gateway looks for plugins only once, when it starts, so the tools and the command appear in Slack only after a restart.

```bash
hermes gateway restart
```

Restart the gateway with this command even if you only use CLI conversations. Every other place in this README that says to restart the gateway applies to CLI conversations too.

### If the tool is disabled for Slack

If `hermes tools list --platform slack` shows `browser_credentials` as disabled, enable it and restart the gateway. This can happen if you once disabled this tool for Slack.

```bash
hermes tools enable browser_credentials --platform slack
hermes gateway restart
```

### Using it in other profiles

Plugin folders and the enabled setting are per profile.
To use the plugin in a profile other than `default` (for example `worker`), create the link in that profile's folder too and enable it there:

```bash
mkdir -p ~/.hermes/profiles/worker/plugins
ln -s ~/hermes-browser-credentials ~/.hermes/profiles/worker/plugins/browser-credentials
hermes -p worker plugins enable browser-credentials
hermes gateway restart
```

Three rules apply when you work with another profile. They apply to every install, check, disable, remove and settings command in this README.

- **Link path**: the `default` profile's link is `~/.hermes/plugins/browser-credentials`; another profile's link is `~/.hermes/profiles/<profile>/plugins/browser-credentials`. Change the path given to `mkdir`, `ln -s` and `rm` accordingly.
- **`-p <profile>`**: `hermes plugins ...`, `hermes tools ...`, `hermes config ...` and `hermes vault ...` apply to a profile when you put `-p <profile>` right after `hermes`, for example `hermes -p worker plugins list --user` or `hermes -p worker tools list --platform slack`. Without `-p` they apply to the active profile. That is `default` unless you changed it with `hermes profile use`; if you did, also add `-p default` to the `hermes` commands in [Install and enable](#install-and-enable).
- **Gateway restart**: once, not once per profile. In the standard setup a single gateway started by the `default` profile handles the conversations of every profile, so whichever profile you changed, run `hermes gateway restart` once. It reconnects every profile's messengers. If you changed the active profile with `hermes profile use`, run `hermes -p default gateway restart` instead.

To see whether a profile runs on the shared gateway, run `hermes -p <profile> gateway status`.
If the first line is "✓ Gateway is running via the default-profile multiplexer", that profile shares the `default` gateway.
If the first line is "✗ Gateway is not running", no gateway is handling that profile's conversations right now; first check with `hermes -p default gateway status` that the `default` gateway is running.
Any other first line means the profile runs its own gateway. After changing that profile, restart its gateway with `hermes -p <profile> gateway restart` instead of `hermes gateway restart`.

The plugin's settings (the four interception settings in [Intercepting Hermes's own prompts](#intercepting-hermess-own-prompts-on-by-default-can-be-switched-off), `keychain_items`, the two time limits in [Changing the time limits](#changing-the-time-limits), `use_funnel`, `https_port`, `keychain_lock_after_seconds`, `aside_vault_enabled`, `aside_password_keychain_item`, the settings added in 0.7.0 listed in [Settings added in 0.7.0](#settings-added-in-070), and the two settings in [Keeping stored values away from the agent](#keeping-stored-values-away-from-the-agent)) are per profile. The plugin reads the settings of the profile of the conversation the request came from, not of the profile the value is saved to.

### The profile keychain and its password

The plugin keeps its own Keychain items in one keychain file per Hermes profile, `~/Library/Keychains/hermes-<profile>.keychain-db` (for the `default` profile, `hermes-default.keychain-db`). The plugin does not add this file to the keychain list of the Keychain Access app. Items on the allow list `keychain_items` are not in this file; they stay in the Mac's default keychain (the login keychain, `login`, on a Mac whose default keychain was not changed), and the input page shows that keychain's name as "키체인 이름" (keychain name).

- The first Keychain save of a profile creates its keychain file. The first password of the file is the profile name (`default` for the `default` profile).
- While the password is still the first password, the plugin unlocks the locked file by itself when one of its requests or tools needs the file; it does not unlock it when the gateway starts. So you can start without setting a keychain password.
- **Keeping the first password is fine only when one person uses the Hermes computer. If several people use that computer, change the password.** The first password is the profile name, so anyone can guess it.
- To change it, ask the agent (for example "change the keychain password"), or send `!browser-credentials keychain-password` in Slack (`/browser-credentials keychain-password` in the CLI). You get a one-time link to a page titled "키체인 비밀번호 바꾸기" (change keychain password); this link and the unlock link below follow the rules of [How long a link lives](#how-long-a-link-lives), and on either page a wrong password shows "비밀번호가 맞지 않습니다. 다시 입력해 주세요." (the password is wrong; type it again) and counts as a failed attempt. On that page you type the new password in "새 비밀번호" (new password) and again in "새 비밀번호 확인" (confirm new password). If you changed the password before, the page also has "지금 비밀번호" (current password) for the current one. The unlock page has one field, "비밀번호" (password). Changing the password and unlocking always apply to the keychain file of the conversation's profile. For another profile's file (for example the `worker` file that was made when you chose `worker` on the page of a request from a `default` conversation), change the password or unlock it from a conversation of that profile, for example a CLI conversation started with `hermes -p worker`.
- The password follows the Keychain value rules: US-keyboard characters only, no space at the start or end, 1 to 1,024 characters.
- The new password is not stored anywhere: not in the plugin, its state file, the audit log or Slack. If you forget it, the values in that keychain cannot be read. In that case delete the keychain file and enter the values again.
- `<profile folder>/secure-input/keychain-state.json` records only whether the password is still the first one (`initial`) or was changed (`changed`).
- After a change, the plugin cannot unlock the file by itself once it has locked (when the Mac restarts or you log out, at sleep, or after `keychain_lock_after_seconds` without use). A save that meets the locked file writes nothing and stops with `keychain_locked`. Unlock it by sending `!browser-credentials keychain-unlock` (`/browser-credentials keychain-unlock` in the CLI), or ask the agent to unlock the keychain; the agent then calls the tool `browser_credentials_unlock` with `target` `keychain`. Either way you get a link to a page titled "키체인 잠금 해제" (unlock keychain), where you type the password.
- Before the agent runs a command that reads a Keychain value, it calls the tool `browser_credentials_unlock` with `target` `keychain`. While the password is the first password, the tool unlocks the file without asking anyone. The tool result contains no value and no password.
- When you ask the agent to lock it, the agent calls the tool `browser_credentials_lock` with `target` `keychain`. After that, a command that reads a value of that keychain fails until it is unlocked again (see [Locking the keychain and Bitwarden](#locking-the-keychain-and-bitwarden)).
- If you change the password back to the profile name (with the same change request, typing the profile name as the new password), the plugin again unlocks the file by itself.
- The setting `keychain_lock_after_seconds` sets how long the unlocked file may go unused before it locks: 300 seconds by default, `0` for no time limit, otherwise a whole number from 30 to 86400. Whatever the setting, the file also locks at sleep and when the Mac restarts or you log out; restarting only the gateway does not lock it. A changed value applies to a file when the plugin next creates or unlocks it, or when `browser_credentials_unlock` finds the keychain file already unlocked. Example: `hermes config set plugins.entries.browser-credentials.settings.keychain_lock_after_seconds 120`. Any other value is replaced by 300, with a warning line in the Hermes log.
- A program reads a value by naming the keychain file at the end of the command, for example `security find-generic-password -s hermes-secure-input.exa-api-key -a hermes-secure-input -w ~/Library/Keychains/hermes-default.keychain-db`. If the agent's terminal tool ran this command as it is, the value would be printed, so the plugin blocks it before it runs. The agent keeps the value in a variable and passes it to another command (see [Keeping stored values away from the agent](#keeping-stored-values-away-from-the-agent)).
- This README describes version 0.9.1 of the plugin (`version` in `plugin.yaml`). Plugin-owned items that earlier versions (0.1 and 0.2) saved in the login keychain are not moved to the profile's file, and `browser_credentials_check` does not look at them. The list in [Listing what is saved](#listing-what-is-saved) still shows them by name in its default keychain row. If you still need such a value, enter it again, and delete the old item from the login keychain yourself (see [How to delete from each store](#how-to-delete-from-each-store)).

Who can read an unlocked keychain file is in [What it does not protect against](#what-it-does-not-protect-against).

### Letting the plugin write to an existing Keychain item (`keychain_items`)

To put a new value, through a Keychain password request, into a Keychain item that a script on this Mac already reads, list that item in the allow list `keychain_items`.
The plugin does not write to Keychain items that are not on the allow list, except its own items (whose `service` starts with `hermes-secure-input.`).

Each allow-list entry needs all five fields:

- `id`: the name the agent and the command pass. 1 to 40 characters of lowercase letters, digits and `-`, starting with a lowercase letter or a digit.
- `service`, `account`: the two names of the existing Keychain item. Up to 128 characters of letters, digits, `.`, `_`, `@` and `-`, starting with a letter or a digit.
- `label`: one line (up to 120 characters) saying what the value is.
- `used_by`: one line (up to 120 characters) saying which program reads the value.

A made-up example. Always write the whole list at once:

```bash
hermes config set plugins.entries.browser-credentials.settings.keychain_items '[{"id": "nightly-backup", "service": "backup-script", "account": "backup", "label": "Backup script password", "used_by": "the backup script that runs every night"}]'
hermes gateway restart
```

- The agent sees each entry's `id`, `label` and `used_by` in the tool description. `service` and `account` are not in the tool description. The tool description is built when the gateway starts, which is why the example restarts the gateway. Requests, including `!browser-credentials secret <id>`, always use the current setting, so only the agent's knowledge of a new entry waits for the restart.
- When a request is made, the entry's `service` appears in the Slack message and in the result the agent receives. `account` does not; it appears only on the input page and in this computer's audit log (see [Audit log](#audit-log)).
- If the agent passes, as `keychain_item`, a name equal to an entry's `service` or `account` (ignoring case) instead of its `id`, the tool makes no request and instead answers which allow-list entry (`id`) uses that name. This comparison runs before the name rules are checked, so a guessed name containing `.` or `@` is compared too. The answer never shows an `account`, but it does tell the agent whether a guessed name matches an entry's `service` or `account`, and Slack shows nothing about such a check.
- Entries that break the rules are left out of the list: entries with a missing or an extra field, entries whose field text breaks the rules above, entries whose `service` starts with `hermes-secure-input.`, and entries with the same `id` as an earlier entry.
- Only the first 20 valid entries are used; the rest are left out with a warning in the log. The allow list goes into the tool description every time the agent calls the model, so 20 entries make the tool description up to about 6,000 characters longer.
- Each left-out entry leaves one warning line in the Hermes log, `browser-credentials: keychain_items item <number> left out (field <field name>)`. Entries left out for going over the limit leave just one line, with the number of the first such entry and the field name `limit`. The warning never contains field text.
- If the `id` of a left-out entry is passed, the plugin treats it as a name that is not on the allow list, so it writes to its own item (`service` `hermes-secure-input.<id>`) instead of the existing item. If that item does not exist yet, the page shows the "새 항목입니다…" (This is a new item…) note from [Keychain item names](#keychain-item-names). If you see that note in a request that was meant for an existing item, do not send; check the allow list again.

The plugin writes to an existing Keychain item (on the allow list or plugin-owned) only if `/usr/bin/security` is in that item's access list. The access list is the list of programs the Keychain lets read that item.
To check this condition, run the same check the plugin runs, from the downloaded folder. Put the item's `service` and `account` in place of `backup-script` and `backup`. The check does not read the value and writes nothing.

```bash
cd ~/hermes-browser-credentials
python3 -c 'from browser_credentials.stores import keychain; print(keychain.preflight({"service": "backup-script", "account": "backup"}))'
```

- `{'available': True, 'reason': None, 'exists': True}`: the item exists and the plugin can write to it.
- `{'available': False, 'reason': 'keychain_acl_denied', 'exists': True}`: the item exists, but `/usr/bin/security` is not in its access list, so the plugin will not write to it. Items set to "Allow all applications to access this item" in Keychain Access also give this result, because the check passes only if `/usr/bin/security` is literally on the list. Slack and the agent's result show it as `keychain_acl_denied: 접근 허용 목록에 /usr/bin/security 없음` (/usr/bin/security not in the access list). In both of these cases, save to a plugin-owned item under a new name that is not in `keychain_items`, and change the script to read that item.
- `{'available': True, 'reason': None, 'exists': False}`: no item has those names. For an allow-list entry, saving creates a new item with those names in the Mac's default keychain. The input page then shows on the Keychain row: "허용 목록에 적힌 이름의 항목이 키체인에 아직 없습니다. 보내면 이 이름으로 새 항목을 만듭니다. 보내기 전에, 허용 목록에 적은 키체인 항목 이름과 키체인 계정 이름이 맞는지 확인하세요." (The Keychain has no item with the names on the allow list yet. Sending creates a new item with these names. Before sending, check that the item name and account name on the allow list are right.) Check that `service` and `account` are not mistyped.
- If `python3` is not found, use the Python Hermes uses, which in a standard install is `~/.hermes/hermes-agent/.venv/bin/python`. The check uses only the Python standard library, so any Python 3 works.

### Disable

Disable the plugin and restart the gateway. The files stay.

```bash
hermes plugins disable browser-credentials
hermes gateway restart
```

### Remove

Disable it first, then delete the link. The path given to `rm` is the link, so the downloaded folder is not deleted.
Do not use `hermes plugins remove browser-credentials` for this kind of install: it fails with "Error: Plugin 'browser-credentials' is a link to ..., outside the plugins directory" and deletes nothing, so delete the link with `rm`.

```bash
hermes plugins disable browser-credentials
rm ~/.hermes/plugins/browser-credentials
hermes gateway restart
```

To remove the downloaded folder as well, move it to the Trash (or drag it to the Trash in Finder). You can still put it back from the Trash until you empty it.

```bash
mv ~/hermes-browser-credentials ~/.Trash/
```

Removing the plugin does not remove values already saved. They live in each profile's `.env`, vault and keychain file, and in the Mac's default keychain for allow-list items, not in the plugin folder. How to delete them is in [Finding and deleting saved values](#finding-and-deleting-saved-values).

### Intercepting Hermes's own prompts (on by default, can be switched off)

While enabled, this plugin blocks four of Hermes's own behaviours and tells the agent to use this plugin's tools instead.
All four settings are on by default, so unless you change them all four behaviours are blocked.
The interception does not depend on whether the conversation is Slack or CLI; it applies to every conversation of a profile where the plugin is enabled.
Only calls the agent makes itself are blocked. This plugin's own calls to `browser_vault` (for example from `browser_credentials_login`) do not pass through the block.

- Filling a saved login (`browser_vault` `fill` with a login item), setting `intercept_core_fill`, new in 0.7.0: the agent is told to call `browser_credentials_login` instead (see [Logging in with a saved login](#logging-in-with-a-saved-login)). A saved payment card or address is still filled. A call whose handle Hermes does not list (for example while a password manager is locked) is blocked too, because the plugin cannot tell what it is.
- Login one-time code entry (`enter_code` of `browser_vault`, Hermes's built-in vault tool), setting `intercept_core_code_prompt`: blocked because in Slack conversations Hermes asks for this code with a Slack modal.
- Saving a login (`browser_vault` `save_login`), setting `intercept_core_save_login`: in Slack conversations Hermes has no input field for this, so it tells you to add the login yourself in a terminal with `hermes vault add`. The plugin blocks that and has the agent send an input page link instead.
- Unlocking Bitwarden (`browser_vault` with `action: "unlock"` and `backend: "bitwarden"`), setting `intercept_core_unlock`: in Slack conversations Hermes has no way to ask for the master password, so this call ends without unlocking. The plugin blocks it and has the agent call `browser_credentials_unlock` with `target` `bitwarden` instead (see [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault)). Unlocking 1Password is not blocked.

In CLI conversations Hermes asks for the one-time code and the login directly in an input field of that CLI screen. The code is shown as you type it; for a login it asks for the username and then takes the password hidden. This built-in way does not pass through Slack.
With interception on, CLI conversations also get an input page link instead of that input field.

To switch any of the interceptions off, set its setting to `false` with the commands below. The change applies from the next tool call, so no gateway restart is needed.
With the setting `false`, the plugin no longer blocks that Hermes behaviour.
The plugin's tools stay available, so the agent may use either the built-in way or an input page link.
To have only the built-in way, disable the plugin (see [Disable](#disable)).
For other profiles, use `hermes -p <profile> config set ...` as described above.

```bash
hermes config set plugins.entries.browser-credentials.settings.intercept_core_fill false
hermes config set plugins.entries.browser-credentials.settings.intercept_core_code_prompt false
hermes config set plugins.entries.browser-credentials.settings.intercept_core_save_login false
hermes config set plugins.entries.browser-credentials.settings.intercept_core_unlock false
```

To switch it back on, run the same command with `true` instead of `false`. This also applies from the next tool call.

Two checks stay on whatever these four settings say:

- With `intercept_core_fill` or `intercept_core_code_prompt` set to `false`, the agent's own `fill` and `enter_code` with a handle still follow [where each login may be used](#where-a-saved-login-may-be-used-and-approval). A login used from a place it is not written for is still blocked. A login that needs approval is blocked too, because Hermes's own fill cannot ask for the approval; only a scheduled job written in that login's places passes.
- The setting [`enabled_stores`](#limiting-the-stores-a-profile-uses-enabled_stores) blocks `browser_vault` `list`, `fill`, `save_login` and `enter_code` in a profile whose list leaves out `hermes_vault`, or whose list is wrong.

## Usage

### When the agent sends a link by itself

When the agent gets stuck for lack of a credential, it calls this plugin's tools on its own:

- When an API key is missing (the environment variable is empty, or the service returns an authentication error), it calls the `browser_credentials_request` tool for an API key.
- When it has opened a login page but no login is saved for that site, it calls the same tool for a website login.
- When a script on this Mac needs a password that it reads from the Keychain, it calls the same tool for a Keychain password.
- When it has opened a login page and a login is saved for that site, it calls `browser_credentials_login`, which logs in without a link (see [Logging in with a saved login](#logging-in-with-a-saved-login)).
- When a site asks for a one-time code during a login, it calls the `browser_credentials_enter_code` tool. When a phone approval or a captcha appears, it calls the `browser_credentials_human_check` tool (see [When a login asks for a second factor](#when-a-login-asks-for-a-second-factor)).
- When the profile keychain, Hermes's Bitwarden vault or the Aside vault is locked, it calls the `browser_credentials_unlock` tool (see [The profile keychain and its password](#the-profile-keychain-and-its-password), [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault) and [Unlocking an Aside vault](#unlocking-an-aside-vault)).
- Only when you ask it to lock the profile keychain or the Bitwarden vault does it call the `browser_credentials_lock` tool (see [Locking the keychain and Bitwarden](#locking-the-keychain-and-bitwarden)).
- Before it asks for an API key, a website login or a Keychain password, it calls `browser_credentials_check` to see whether a value already exists (see [Values that already exist](#values-that-already-exist)).

What you see, step by step:

**1.** The Hermes bot posts one message in the Slack conversation the request came from (inside the thread, if the conversation is a thread), with the content below and an "입력 페이지 열기" (open input page) button. The English translation is on the right of each line.

```text
자격증명 입력 요청: API 키                                    Credential request: API key
이름표: Exa API 키                                            Label: Exa API key
목적: Exa 웹 검색 도구를 쓰려면 API 키가 필요합니다            Purpose: the Exa web search tool needs an API key
변수: EXA_API_KEY                                             Variable: EXA_API_KEY
저장 위치: .env (페이지에서 켜고 끌 수 있음)                   Store: .env (can be switched on/off on the page)
키체인 항목(켜면 저장): hermes-secure-input.exa-api-key        Keychain item (saved if switched on): ...
  (계정 hermes-secure-input, 이 플러그인 전용 이름)              (account hermes-secure-input, a name owned by this plugin)
저장될 프로필: default (페이지에서 바꿀 수 있음)               Profile to save to: default (can be changed on the page)
60초 안에 열어야 하고 한 번만 열 수 있습니다.                   Open within 60 seconds; it opens only once.
연 뒤 5분 안에 제출하세요.                                     Submit within 5 minutes of opening.
```

In Slack the first line is the message's large header and each line after it up to the profile line is a bullet whose name before the colon is bold (for example **목적**  Exa 웹 검색 도구를 …). The time-limit lines come below the list, right above the button, with the first sentence in bold.

The last two lines are written with the default time limits. If you change the limits, they show your values (see [Changing the time limits](#changing-the-time-limits)). The same goes for every other Korean text with a time in this README.

For a website login there is a line such as `사이트: https://admin.example.com` (site) instead of `변수:`.
For a Keychain password the title is `자격증명 입력 요청: 비밀번호` (credential request: password). For a plugin-owned item the profile line is `저장될 프로필: default (키체인 hermes-default)` (profile to save to: default (keychain hermes-default)). For an allow-list item it is `로그를 남길 프로필: default (허용 목록 항목은 Mac 기본 키체인에 있어 프로필과 무관합니다)` (profile to log to: default (allow-list items are in the Mac's default keychain and do not depend on profiles)).
For a one-time code there is no store line, and instead of `저장될 프로필:` it says "저장: 하지 않음(코드는 로그인 페이지에 바로 입력됩니다)" (saved: no (the code is typed straight into the login page)).

**2.** Pressing the button opens the input page. It shows who asked, the list of stores, the input fields, the time left and, for API keys and website logins, a box to choose the profile to save to.
Check the stores, enter the value and press "암호화해서 보내기" (encrypt and send). If you do not want to enter it, press "요청 거절" (decline request); the page then changes to "요청을 거절했습니다" (request declined).

**3.** The page changes to "저장했습니다" (saved) and shows the result for each store. For a one-time code it changes to "전달했습니다" (handed over).
At the same time the Slack message loses its button and is replaced by the result. In Slack the result is a bulleted list like the request: the first bullet is the result's first word in bold followed by the rest of the result sentence, and the request and any notes are further bullets. The result sentences are, for example:

```text
저장 완료: EXA_API_KEY, 프로필 default                                    saved: EXA_API_KEY, profile default
저장 완료: EXA_API_KEY, 프로필 default (기존 값 덮어씀)                     saved: ... (existing value overwritten)
저장 완료: EXA_API_KEY, 프로필 default; Mac 키체인 hermes-secure-input.exa-api-key  saved: ..., and macOS Keychain ...
저장 완료: https://admin.example.com 로그인, 프로필 worker                 saved: login for https://admin.example.com, profile worker
저장 완료: Mac 키체인 hermes-secure-input.backup-script-password          saved: macOS Keychain ...
일부만 저장: EXA_API_KEY, 프로필 default; 실패: Mac 키체인 hermes-secure-input.exa-api-key(사유 keychain_write_failed) (API 키 'Exa API 키')
                                                                          partly saved: ...; failed: macOS Keychain ... (reason keychain_write_failed)
전달 완료: accounts.example.com 일회용 코드를 로그인 페이지로 넘겼습니다     handed over: the one-time code was passed to the login page
만료: 60초 안에 열리지 않았습니다 (API 키 'Exa API 키')                     expired: not opened within 60 seconds
거절: 사용자가 입력 페이지에서 요청을 거절했습니다 (API 키 'Exa API 키')      declined: the user declined on the input page
```

**4.** The agent receives the result. The result never contains the value. What happens next depends on the type.
What the agent receives is listed under "What this plugin gives the model" in [Security](#security-the-path-a-value-takes).

- Website login: once saved, the agent follows the note in the result, which says whether to call `browser_credentials_login` with the saved item's handle, and carries on.
- One-time code: once handed over, Hermes types the code into the login page's code field and the agent carries on.
- Keychain password: once saved, the agent receives the name of the Keychain item. The script that needs the value reads it from the Keychain itself.
- API key: even when saved, the agent does not carry on with the work that needed the key. It tells you what to do, as in [After an API key is saved](#after-an-api-key-is-saved).

The agent waits for the result before going on, for at most the open limit + the submit limit + 10 seconds + the longest save limit the request can have (at most 240 seconds; see [Changing the time limits](#changing-the-time-limits)). For an API key, or a website login without the Aside vault row and the Bitwarden row, with the default limits that is 60 + 300 + 10 + 30 = 400 seconds (6 minutes 40 seconds). For a website login with the Aside vault row it is 60 + 300 + 10 + 150 = 520 seconds (8 minutes 40 seconds). For a website login with the Bitwarden row it is 60 + 300 + 10 + 120 = 490 seconds (8 minutes 10 seconds). With both rows it is 60 + 300 + 10 + 240 = 610 seconds (10 minutes 10 seconds).

For a login one-time code, if the saved login has an authenticator setup key, Hermes makes the code and types it in without any link. A link is sent only when there is no setup key. A login saved in Bitwarden is the exception on a free Bitwarden account: Bitwarden makes codes from a stored key only for Premium accounts (`bw get totp`), so on a free account a link is sent even though the key is saved (measured on a real free account).

### After an API key is saved

Saving an API key writes it to `.env` (and to the Keychain, if selected). It does not put the key into the running Hermes.
With the result, the agent is told to tell you two things:

1. Restart the gateway once: send `!restart` in the Slack conversation, or run `hermes gateway restart` on the Hermes computer. The gateway finishes the work in progress and then restarts. If the profile you saved to runs its own gateway, restart that one with `hermes -p <profile> gateway restart`. If you sent `!restart`, a restart notice such as "♻ Gateway restarted successfully. Your session continues." appears in that conversation when the restart is done.
2. After the restart, ask again, in the same conversation, for the work that needed the key.

### Using an API key kept only in the Keychain

If you switch `.env` off and only the Keychain on when saving an API key, Hermes cannot read that key, because Hermes normally reads API keys from `.env`.
In that case the agent's result says "Hermes가 이 값을 쓰려면 본체 설정 `secrets.command`가 필요합니다." (Hermes needs its own setting `secrets.command` to use this value), together with the item's `service` and `account`.
`secrets.command` is a Hermes setting, not a setting of this plugin. When the gateway starts, it runs the command once for each profile that has the setting, and reads the `NAME=value` lines the command prints into that profile's environment.
The commands below make Hermes read `EXA_API_KEY` from the Keychain item `hermes-secure-input.exa-api-key`. Set it in the profile that uses the key (`-p <profile>` for another profile) and restart the gateway.

```bash
hermes config set secrets.command.enabled true
hermes config set secrets.command.command "printf 'EXA_API_KEY=%s\n' \"\$(/usr/bin/security find-generic-password -s hermes-secure-input.exa-api-key -a hermes-secure-input -w ~/Library/Keychains/hermes-default.keychain-db)\""
hermes gateway restart
```

- Type the commands as shown; the backslashes are for your shell, and the setting stores the command without them.
- You run these commands in a terminal on the Hermes computer. The command text holds a Keychain read, so the plugin blocks it if the agent's terminal tool runs it (see [Keeping stored values away from the agent](#keeping-stored-values-away-from-the-agent)).
- The item is in the keychain file of the profile it was saved to; put that profile's name in place of `default` in the file name.
- A command of this shape without the keychain file path was checked, with a test item, to make Hermes read the value from the login keychain on the Mac this plugin was built on. The form with the file path was not checked through Hermes.
- If `.env` or the gateway's own environment already has the same variable, Hermes uses that value and not the command's.
- If the command does not finish within 3 seconds, Hermes does not read any value from it.
- For several keys, make one command print several `NAME=value` lines. A profile has only one `secrets.command.command`.

**`.env` or Keychain for API keys?**
`.env` is a plain text file. If it is copied anywhere (a backup, a file attachment, an agent reading the file into a conversation), every key in it goes along. A Keychain item is encrypted and does not travel with copied files.
The Keychain does not protect against programs running as the same macOS user while the keychain file is unlocked: Hermes must be able to read the key with no one around, so the plugin's items can be read by `/usr/bin/security` without a prompt. The plugin blocks the agent's terminal tool from running a command that prints the value, but it cannot stop other programs running as the same macOS user (see [Keeping stored values away from the agent](#keeping-stored-values-away-from-the-agent) and [What it does not protect against](#what-it-does-not-protect-against)).
The Keychain also adds a way to fail: the file is locked after the Mac restarts or you log out, after sleep and after `keychain_lock_after_seconds`, even while its password is still the first password, because the plugin unlocks it only for its own requests and tools. If the gateway starts while the file is locked, the command cannot read the key, and anything that needs the key fails. Then unlock the file (ask the agent to unlock the keychain, or send `!browser-credentials keychain-unlock`) and restart the gateway.

### Starting a request yourself with a command

To put in an API key, a login or a Keychain password ahead of time, start the link with a command.
In Slack, Hermes commands start with `!` (like Hermes's own `!restart`), as written below. In the Hermes CLI, write `/browser-credentials` instead. `key` starts an API key request, `login` a website login request and `secret` a Keychain password request. `keychain-password` and `keychain-unlock` change the password of, and unlock, the keychain file of the conversation's profile (see [The profile keychain and its password](#the-profile-keychain-and-its-password)). `bitwarden-unlock` and `aside-unlock` unlock the Bitwarden vault and the Aside vault (see [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault) and [Unlocking an Aside vault](#unlocking-an-aside-vault)). `list` sends no link; it lists what is saved (see [Listing what is saved](#listing-what-is-saved)). `log`, `scope`, `approval` and `logout` send no link either; they are described in [Who used a saved login](#who-used-a-saved-login), [Where a saved login may be used, and approval](#where-a-saved-login-may-be-used-and-approval) and [Remaining sessions and logout](#remaining-sessions-and-logout).

```text
!browser-credentials key <variable name> [--profile <profile>] [--purpose "<purpose text>"] [--label "<label>"] [--overwrite]
!browser-credentials login <https://site address> [--profile <profile>] [--purpose "<purpose text>"] [--label "<label>"] [--overwrite]
!browser-credentials secret <Keychain item name> [--profile <profile>] [--purpose "<purpose text>"] [--label "<label>"] [--overwrite]
!browser-credentials keychain-password [--purpose "<purpose text>"]
!browser-credentials keychain-unlock [--purpose "<purpose text>"]
!browser-credentials bitwarden-unlock [--purpose "<purpose text>"]
!browser-credentials aside-unlock [--purpose "<purpose text>"]
!browser-credentials list [--store <store>]... [--site <host>]
!browser-credentials log [<site>]
!browser-credentials scope [apply]
!browser-credentials scope <site> allow|deny user <me|platform:user id> [--login <number>]
!browser-credentials scope <site> allow|deny job <name> [--login <number>]
!browser-credentials scope <site> clear [--login <number>]
!browser-credentials approval <site> on|off [--login <number>]
!browser-credentials logout <site> [--confirm]
!browser-credentials help
```

Examples:

```text
!browser-credentials key EXA_API_KEY
!browser-credentials key OPENROUTER_API_KEY --profile worker --label "OpenRouter key"
!browser-credentials login https://admin.example.com --label "Example shop admin"
!browser-credentials secret backup-script-password --label "Backup script password"
```

- Variable names use only uppercase letters, digits and `_`, and do not start with a digit.
- Names Hermes uses for running programs or for security settings (for example `PATH`, `PYTHONPATH`, `HERMES_HOME`) and names starting with `BROWSER_CREDENTIALS_` or the 0.8.x prefix `SECURE_INPUT_` cannot be saved with this plugin. For such a name no link is made, and the reply starts with "이 변수 이름으로는 저장할 수 없습니다." (This variable name cannot be saved.)
- Site addresses must start with `https://`. If you send an address with a path, the plugin drops the path and keeps only the site address: `https://admin.example.com/login` is saved as `https://admin.example.com`.
- A site address with non-ASCII characters is saved as an ASCII address starting with `xn--`, and is shown that way in the Slack message and on the input page. For example, `https://한글.example` becomes `https://xn--bj0bj06e.example`.
- Keychain item names follow [Keychain item names](#keychain-item-names): an allow-list `id` writes to that existing item, any other name to a plugin-owned item.
- Without `--label`, the label is the variable name, the site's host name or the Keychain item name. Without `--purpose`, a default purpose text ending in "직접 등록합니다" (registering it myself) is used.
- The purpose text is one line of up to 200 characters, the label one line of up to 80 characters. If either contains a line break, a control character or an invisible formatting character (Unicode category Cf, for example U+200B zero-width space or U+202E right-to-left override), no link is made, and the refusal does not repeat that text. U+200D, which joins several emoji into one, is also a Cf character, so joined emoji such as the family emoji cannot be used in the purpose or the label. The same rules apply when the agent asks through the tool.
- The `key`, `login` and `secret` commands have no option to choose stores. Stores are switched on and off on the input page.
- `--overwrite` lets the link be made when a store selected in advance already holds a value (see [Values that already exist](#values-that-already-exist)). For `login`, it lets the page accept a username that already has a login for that site.
- Never put the value in the command. The command only sends the link; the value goes only into the input page.
- One-time codes cannot be started with a command. The agent sends a one-time code link during a login.

After the command, Hermes replies right away, for example "입력 링크를 보냈습니다(변수 EXA_API_KEY, 프로필 default). 결과는 링크 메시지에 표시됩니다." (Input link sent (variable EXA_API_KEY, profile default). The result will appear in the link message.)
The link message, input page and result that follow are the same as when the agent sends the link.

The CLI has no Slack buttons. In a CLI conversation the same content as the Slack message appears as a text message in the conversation, with the link address on the last line as `입력 페이지 열기: https://...` (open input page).
Open that address in a browser on a device in the tailnet.
When the request ends, the result line appears in the same conversation.

### Choosing the profile to save to

`.env` and the vault are per profile, so a profile to save to is chosen.
By default it is the profile of the conversation the request came from. For example, a request from a conversation running as the `worker` profile saves to `worker`.
There are three ways to change it:

- Agent tool argument: the agent puts a profile name in `target_profile` when it calls `browser_credentials_request`.
- Command option: add `--profile <profile>` to the command.
- The "저장할 프로필" (profile to save to) box on the input page: choose from this computer's Hermes profiles. The box starts with the profile chosen by the two ways above. If you change it, the value is saved to the profile you chose.

The box also lists profiles where this plugin is not installed. If you choose one, the value is still saved to that profile's `.env` or vault. Using a saved value does not need the plugin.

Keychain passwords and one-time codes have no box for choosing a profile. When an API key is saved to the Keychain, the plugin-owned item goes into the keychain file of the profile chosen in the box.

### Unlocking a Bitwarden vault

Hermes can fill logins from a Bitwarden vault, but in a Slack conversation Hermes itself has no field in which to ask for the Bitwarden master password. This plugin asks for it with a one-time link.

- When Hermes says that Bitwarden is locked, the agent calls the tool `browser_credentials_unlock` with `target="bitwarden"`, and a link appears in the conversation. To start the same link yourself, send `!browser-credentials bitwarden-unlock` (`/browser-credentials bitwarden-unlock` in the CLI).
- The page is titled "Bitwarden 잠금 해제" (unlock Bitwarden) and has one field, "마스터 비밀번호" (master password).
- Hermes passes the master password once to the Bitwarden CLI to unlock the vault. Neither the plugin nor Hermes stores the master password anywhere. The page says: "Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Bitwarden 잠금 해제에만 씁니다." (Hermes writes this password down nowhere and uses it only to unlock Bitwarden.)
- After you send, the page says only "비밀번호를 Hermes에 넘겼습니다." (the password was handed to Hermes). Whether the vault opened is reported in the conversation: the agent tells you, and the command posts a line starting with "Bitwarden 금고 잠금 해제 결과:" (Bitwarden vault unlock result).
- One link is one try. If the master password is wrong, the result is `unlock_failed`, and a new link is needed.
- Hermes keeps the vault unlocked until 30 minutes have passed since the unlock or since Hermes last read from it, whichever is later, and every read starts those 30 minutes again: during that time the open vault is the risk, because Hermes can read every item in it, and the lock after those 30 minutes is the protection.
- The unlocked state exists only in the memory of the running Hermes process. It also ends when that process stops, for example at a gateway restart. Within that process, every conversation of the same profile can use the unlocked vault.
- The vault can also lock again before the 30 minutes have passed: when the conversation session that unlocked it ends, Hermes drops that unlock, and the vault is locked for every conversation of the profile. Whether this also happens for a vault unlocked with the `bitwarden-unlock` command was not checked, because it depends on whether the gateway ties the command to a session.
- After the vault locks again, the agent calls the tool again when it next needs the vault, and you get a new link.

**Use a Bitwarden account made only for Hermes.** While the vault is unlocked, the Hermes gateway can take out every item of that Bitwarden account, not only the logins the agent needs. Keep in that account only the logins Hermes should use.

**The first login.** The Bitwarden CLI must be logged in to your Bitwarden account once before it can unlock anything. The plugin does that login with your personal API key.

- Create the personal API key in the Bitwarden web vault under Account settings > Security > Keys. It has two values, `client_id` and `client_secret`.
- The plugin reads the two values from the keychain file of the conversation's profile, under the plugin-owned item names `bitwarden-client-id` and `bitwarden-client-secret` (services `hermes-secure-input.bitwarden-client-id` and `hermes-secure-input.bitwarden-client-secret`).
- If the Bitwarden CLI is not logged in and either value is missing, the tool sends no link and answers `needs_api_key`. The agent then asks for each missing value with an API key request (variable `BW_CLIENTID` or `BW_CLIENTSECRET`) that has only the Keychain store selected and saves under the item name above. Type each value on its page; after both are saved, the agent calls the unlock tool again.
- The `!browser-credentials key` command cannot save these two values under the right names, because it uses the name made from the variable name (`bw-clientid`). Ask the agent instead, for example "log Bitwarden in".
- The two values are given to `bw login` only in that command's environment.
- If your Bitwarden account is not on the default server (bitwarden.com, US), for example on the EU server or a self-hosted server, run `bw config server <server address>` once on the Hermes computer before the first login, for example `bw config server https://vault.bitwarden.eu`. The plugin never sets the server address.

**Bitwarden login state and profiles.** The Bitwarden CLI keeps its login state in one folder.

- By default every Hermes profile of the same macOS user shares one login state, in `~/Library/Application Support/Bitwarden CLI/`.
- It can be separated per profile: run a separate gateway for each profile and add the line `BITWARDENCLI_APPDATA_DIR=<a folder for that profile>` to that profile's `.env`. A test with a fake `bw` showed that both Hermes's and the plugin's `bw` then use that folder.
- Whether this separation works when one gateway runs several profiles together (the standard setup in [Using it in other profiles](#using-it-in-other-profiles)) was not checked.

### Unlocking an Aside vault

Aside's browser cannot fill logins while its vault is locked. Then the agent calls the tool `browser_credentials_unlock` with `target="aside"`. To start it yourself, send `!browser-credentials aside-unlock` (`/browser-credentials aside-unlock` in the CLI).

The tool goes in this order:

1. It checks each vault account on Aside's vault screen. If none is locked, it answers `already_unlocked` and sends no link.
2. For each locked vault account that the setting `aside_password_keychain_item` gives a Keychain item for, it tries that item's value once. If no vault account is left locked, it answers `unlocked` and sends no link.
3. If a vault account is still locked, because the setting is missing or its value is wrong, it sends one link. The page is titled "Aside 금고 잠금 해제" (unlock Aside vault) and has the field "Aside 비밀번호" (Aside password). If two or more vault accounts are locked, you choose one in the box "Aside 금고" (Aside vault).
4. It tries the password you typed once. If Aside does not accept it, the result is `unlock_failed`.

- Neither the plugin nor Hermes stores the password typed on the link, and the plugin never writes it to the Keychain. The page says: "Hermes는 이 비밀번호를 어디에도 적어 두지 않고 Aside 금고 잠금 해제에만 씁니다." (Hermes writes this password down nowhere and uses it only to unlock the Aside vault.)
- The Aside app must be running. If it is not, the result is `unavailable` (reason `aside_not_running`), and you have to open the Aside app yourself.
- How long the vault stays open is set in Aside, not by this plugin. The open state is inside the Aside app, so every conversation and program that uses the same Aside sees the vault open.

**The setting `aside_password_keychain_item`.** It names an entry of the allow list `keychain_items` whose Keychain item holds the Aside password. The value never goes into the configuration file; only the entry's `id` does. The setting has two forms:

- One `id` (a string), for a single vault account. If there are several vault accounts and you give a string, the plugin uses it only for the one vault account connected to the Aside app's first app account (`--account u0` in the Aside CLI). If no vault account is connected to it, the string is not used. To set it per vault account, use the table form.
- A table `{"<vault id>": "<allow-list id>"}`. The vault id is the 8-character id in the tool's results (`vaults[].id`).

A made-up example. The first command writes the whole allow list, as in [Letting the plugin write to an existing Keychain item](#letting-the-plugin-write-to-an-existing-keychain-item-keychain_items):

```bash
hermes config set plugins.entries.browser-credentials.settings.keychain_items '[{"id": "example-aside-password", "service": "example-aside", "account": "example-user", "label": "Aside vault password", "used_by": "the Aside vault unlock of browser-credentials"}]'
hermes config set plugins.entries.browser-credentials.settings.aside_password_keychain_item example-aside-password
```

With two vault accounts, use the table form instead, for example `'{"1a2b3c4d": "example-aside-password", "5e6f7a8b": "example-aside-password-2"}'`. Each `id` in the table must also be an entry of `keychain_items`.

- An `id` that is not in `keychain_items` is not used, and the Hermes log gets the line `browser-credentials: setting aside_password_keychain_item names an id that is not in keychain_items; not used`.
- The plugin never changes this Keychain value by itself. To put the Aside password into it, send a Keychain password request for that entry yourself, for example `!browser-credentials secret example-aside-password`.
- If the item already holds a value, that command makes no request and answers that you must add `--overwrite`. To change the Aside password, send `!browser-credentials secret example-aside-password --overwrite`.
- If the setting is missing, the tool goes straight to the link.
- With this setting, the agent can unlock the Aside vault without asking anyone (see [What it does not protect against](#what-it-does-not-protect-against)).

**Locking the Aside vault.** Ask the agent to lock a vault and it calls `browser_credentials_lock` with `target` `aside` and the vault's id. It locks that one vault only, by the vault extension's own lock message (the one its lock shortcut sends), never "Lock all accounts", and reads the state again afterwards. With more than one vault on the Mac the agent must name which one. A locked Aside vault stops scheduled jobs that use its autofill until it is unlocked again.

### Locking the keychain and Bitwarden

When you ask the agent to lock, it calls the tool `browser_credentials_lock`. The agent calls this tool only when you ask it to lock.

- `target` `keychain`: locks only the keychain file `hermes-<profile>` of the conversation's profile. Before and after, it reads the state with a check that does not unlock the file.
- `target` `bitwarden`: drops the Bitwarden session Hermes holds and runs `bw lock`.
- The result's `status` is one of `locked` (locked by this call), `already_locked`, `no_keychain` (no keychain file), `unavailable` and `failed`. `state_after` is the state read again after locking (`locked`, `unlocked` or `unknown`). `success` is true only when `state_after` is `locked`.
- After the keychain is locked, a command that reads a value of that keychain fails until it is unlocked again. After Bitwarden is locked, `browser_vault` `list` and `fill`, and a login that uses a login kept in Bitwarden, fail until it is unlocked again. To use the store again, call `browser_credentials_unlock`.
- `target` `aside` with `aside_vault`: locks that one Aside vault (see "Locking the Aside vault" above).
- Each lock writes one line to the audit log of the conversation's profile (see [Audit log](#audit-log)).

### Listing what is saved

To see how many credentials are saved, and for which sites, variables and Keychain items, ask the agent (for example "which logins are saved?") or send `!browser-credentials list` (`/browser-credentials list` in the CLI).
The agent calls the tool `browser_credentials_inventory`. The command runs the same code and posts its answer straight into the conversation.
The list only reads. It reads no value, sends no link, and opens no store.

```text
!browser-credentials list [--store <store>]... [--site <host>]
```

- Without options it lists every store of the conversation's profile and the counts of the other profiles. There is no option for another profile.
- `--store` picks stores and can be given more than once. It takes `hermes_vault`, `env`, `keychain` (both Keychain rows: this profile's keychain file and the default keychain), `aside_vault`, and the name of a Hermes login backend that is switched on, for example `bitwarden`.
- `--site` keeps only items on that host or one of its subdomains: `--site example.com` keeps `https://admin.example.com` too, but not `https://badexample.com`. Write a host name with at least one dot, or an `https://` address. Letter case, a trailing dot and the path of an `https://` address do not matter. `--site` can be given only once.
- With `--site`, the stores that have no sites (`.env` and both Keychain rows) and the other profiles are left out.
- Another option gives "list 에는 --store <이름> 과 --site <호스트> 만 쓸 수 있습니다." (list takes only --store <name> and --site <host>) and the usage text. A store name or site that the list does not take gives "stores나 site가 맞지 않아 아무것도 조회하지 않았습니다. …" (nothing was listed because stores or site is not right. …). In both cases nothing is read.

Examples:

```text
!browser-credentials list
!browser-credentials list --site example.com
!browser-credentials list --store env --store keychain
```

What each store shows, for the conversation's profile:

- Hermes vault, and every other Hermes login backend that is switched on (for example Bitwarden): one line per login, with the site, the masked username and "(2차 인증 키 있음)" (2FA key saved) if the login has an authenticator setup key. Only login items are counted. In the command's answer each login line also ends with when it was last used and how often in the last 30 days, and where it may be used (see [Who used a saved login](#who-used-a-saved-login) and [Where a saved login may be used, and approval](#where-a-saved-login-may-be-used-and-approval)).
- `.env`: the names of the variables that have a value and that Hermes treats as secrets (for example names ending in `_KEY` or `_TOKEN`), plus the variables this plugin saved there, marked "(이 플러그인이 저장)" (saved by this plugin). Other variables are not listed.
- This profile's keychain file `hermes-<profile>`: the `service` and `account` of each item. If the file is locked, the list does not open it and shows the same names and count, with "잠겨 있어 열지 않고 이름만 읽었습니다" (locked, so only the names were read, without opening it) on the row's first line. Keychain items have no site address or username (the account of this plugin's items is always `hermes-secure-input`). Temporary items are not listed; they are counted separately (see [Leftover temporary Keychain items](#leftover-temporary-keychain-items)).
- The default keychain (`login` on most Macs): this plugin's own items (`service` starting with `hermes-secure-input.`, for example those saved by 0.1 or 0.2) and the allow-list items, marked "허용 목록 항목" (allow-list item). Other programs' items are only counted, and temporary items are counted separately as in the keychain file. If it is locked, the list does not open it either and shows the names and count.
- The Aside vault: one row per vault account, with its 8-character id, its browser profile names, the number of items and the sites. No usernames.

An answer with made-up data. The English for each kind of line follows the block.

```text
저장된 자격증명 목록(프로필 example-profile)
합계 9개(아래 저장소 줄의 개수를 더한 값). 건수를 모르는 저장소: Bitwarden
Hermes vault 2개, Bitwarden 잠김, .env 2개, 프로필 키체인 hermes-example-profile 1개, 기본 키체인 login 1개, Aside 금고 1a2b3c4d(example-browser) 3개

[Hermes vault] 2개
- https://admin.example.com `le***@example.com` (2차 인증 키 있음)
- https://shop.example.net `ex***`
[Bitwarden] 잠김, 건수 모름. !browser-credentials bitwarden-unlock으로 연 뒤 다시 조회하세요
[.env] 2개
- `EXA_API_KEY` (이 플러그인이 저장)
- `EXAMPLE_TOKEN`
[프로필 키체인 hermes-example-profile] 1개
- `hermes-secure-input.exa-api-key` (계정 `hermes-secure-input`)
남은 임시 키체인 항목 1개(합계에 넣지 않음): browser-credentials README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요.
[기본 키체인 login] 1개, 다른 프로그램 항목 37개는 이름을 보이지 않고 합계에 넣지 않습니다
- `backup-script` (계정 `ba***`, 허용 목록 항목)
[Aside 금고 1a2b3c4d(example-browser)] 3개, 사이트 2곳(한 사이트에 항목이 여럿이거나 주소 없는 항목이 있으면 항목 수와 다릅니다), 아이디는 보이지 않습니다
- example.com
- example.org

다른 프로필(건수만, 합계에 넣지 않음): example-other: Hermes vault 4개, .env 1개, 키체인 파일 있음(건수 모름)

결과에는 값이 없고, 로그인 아이디는 앞 두 글자 뒤를 `***`로 가렸습니다(이메일은 @ 앞부분만).
```

- Line 1: "saved credentials (profile example-profile)". With `--site` it adds ", 사이트 <host>" (site).
- Line 2: "total 9 (the counts of the store rows below added up). Stores with an unknown count: Bitwarden".
- Line 3: one short state per store: "N개" (N items), "잠김" (locked), "없음" (not set up; its block below says why) or "확인 못함" (could not check; its block says "확인하지 못했습니다(사유 …)").
- Then one block per store. "잠김, 건수 모름. !browser-credentials bitwarden-unlock으로 연 뒤 다시 조회하세요" is "locked, count unknown. Open it with !browser-credentials bitwarden-unlock, then list again". "다른 프로그램 항목 37개는 이름을 보이지 않고 합계에 넣지 않습니다" is "the names of 37 items of other programs are not shown, and they are not in the total". "사이트 2곳(…), 아이디는 보이지 않습니다" is "2 sites (the item count differs when a site has several items or an item has no address), usernames are not shown". The line about leftover temporary items says they are not in the total, and to check and delete them with the commands of the section with that Korean name.
- "다른 프로필(건수만, 합계에 넣지 않음)" is "other profiles (counts only, not in the total)": the Hermes vault login count, the `.env` variable count, and "키체인 파일 있음(건수 모름)" (keychain file exists (count unknown)), "없음" (no file) or "확인하지 못함" (could not check).
- The last paragraph is "the result has no values, and login usernames are masked with `***` after their first two characters (for an email address, only the part before the @)".
- In the CLI the open command starts with `/` instead of `!`.

**Locked is not the same as 0.**

- "잠김, 건수 모름" (locked, count unknown): the login vault (for example Bitwarden) was not opened, so the plugin does not know how many items it has. It may hold items. Its name is listed after "건수를 모르는 저장소:" (stores with an unknown count) on line 2.
- A keychain is never "잠김, 건수 모름", even when locked. A locked keychain still gives its item names without the values, so the list shows the names and count without opening it.
- "0개" (0 items): the store was read and holds nothing. "아직 없습니다(0개)" (none yet (0 items)): the keychain file of this profile does not exist yet, so it holds nothing.
- "확인하지 못했습니다(사유 …)" (could not check (reason …)): reading failed, so the count is unknown, as for a locked store. For `store_timeout` the row adds "20초 안에 답이 없음" (no answer within 20 seconds). Each store has its own 20 seconds, and the other profiles together have 30 seconds. A store that fails does not hide the other stores.
- The Aside vault row says "Aside가 없습니다" (no Aside) or "연결된 금고 계정이 없습니다" (no vault account connected) with 0 items. If the setting `aside_vault_enabled` is `false`, it says "설정에서 꺼져 있어 보지 않았습니다" (switched off in the settings, not looked at) with 0 items, and it is not listed as a store with an unknown count.

**What the total counts.** "합계" (total) adds up the counts of the conversation's profile.

- A login saved in two stores (for example the vault and the Aside vault) is counted twice.
- Not counted: stores with an unknown count, other programs' items in the default keychain, leftover temporary Keychain items, and the other profiles.
- The Aside vault count is every active item of that vault account, whatever kind of item it is. That count can differ from the number of sites ("사이트 N곳").
- A store with more than 20 items shows 20 and then "외 N개" (N more), or for the Aside vault "외 N곳" (N more sites). The whole answer is at most 39,000 characters, one Slack message. If it is longer, fewer items per store are shown (10, 5, then none), and if it is still too long the end is cut off with "... 글이 길어 나머지를 줄였습니다." (the text was long, so the rest was shortened).

**Why the list shows what it shows.**

- **Usernames are masked.** The command's answer is posted to Slack and stays on Slack's servers (see [Why not just paste it into Slack](#why-not-just-paste-it-into-slack)). The tool's result goes to the AI model and stays in the conversation's history. So a username shows only its first two characters followed by `***`. To log in, the agent calls `browser_credentials_login`, which types the full username itself; neither the agent nor this list needs the full username.
- **The Aside vault shows no usernames.** Aside keeps them encrypted. The plugin reads only the item ids, their state and the site domains from the vault's item index file (`vault.encrypted.db`, opened read-only, making no file in the vault folder). To find the vault accounts and their browser profile names, it also reads Aside's two `accounts.json` files and runs `aside host profiles --json` once for each Aside app account that has a vault. That command gives only the profile names and whether they are connected, and it does not open the vault screen. It does not open the Aside vault screen, because that screen makes Aside write passwords into its browser cache (see [What it does not protect against](#what-it-does-not-protect-against)), and it does not unlock the vault.
- **Other programs' items in the default keychain are only counted.** They are not this plugin's items, and their names can show which services and accounts you use.
- **Other profiles show only counts.** A profile can belong to another person or another job, so a conversation sees details only of its own profile. The plugin counts another profile's vault logins in a separate process started in that profile's folder, so the conversation's process never loads that profile's vault key. It only checks whether another profile's keychain file exists; it does not open it or ask whether it is locked. To see the details of another profile, run the list in a conversation of that profile.
- **Locked stores are not opened.** An opened store stays open for everything that uses it (see [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault) and [The profile keychain and its password](#the-profile-keychain-and-its-password)). A list should not do that. To count a locked Bitwarden vault, open it with `!browser-credentials bitwarden-unlock`, the command the locked row shows, and list again. Other locked login backends (for example 1Password) show no command; ask the agent to unlock them.
- **Keychains are counted without opening them, locked or not.** macOS's `security dump-keychain` gives the item names (not the values) of a locked keychain too, without a prompt. So the list never opens this profile's keychain file or the default keychain, whether the password is still the first one or was changed, and shows their names and counts whether they are locked or not. Keychain items have no site address or username, so only their names are shown.

**Masking rules.**

- A username keeps its first two characters, followed by `***`. There are always three stars, whatever the length: `example-user` shows as `ex***`.
- An email address is masked only before its last `@`: `lee.example@example.com` shows as `le***@example.com`.
- A username that starts with `@` (nothing before it) is not an email address and follows the first rule: `@example-handle` shows as `@e***`.
- If the part to mask has two characters or fewer, no character is shown: `ab` shows as `***`, and `ab@example.com` as `***@example.com`.
- A phone number follows the same rule: `01012345678` shows as `01***`.
- A Keychain `account` follows the same rule, except the plugin's own account name `hermes-secure-input`, which is shown in full. Keychain `service` names, `.env` variable names and site addresses are not masked.
- In the command's answer, masked usernames, Keychain `service` and `account` names and variable names are put in backticks (`` ` ``), with any backtick inside removed. Without them Slack would read `***` as italics and break `le***@example.com`. The tool description also tells the agent to put masked usernames in backticks when it shows them to you.

A list writes one `inventory` line to the audit log (see [Audit log](#audit-log)).

### Logging in with a saved login

The agent first opens the site's login page with its browser tools (the default browser session), then calls `browser_credentials_login` once. In that one call the plugin types the saved username, moves past a screen that asks only for the username and an account chooser, has Hermes fill the password, and submits. When the next screen asks for a one-time code and the login has an authenticator setup key, it enters the code and submits it too. Then the tool stops and returns `submitted`. The tool does not judge whether the user is signed in: the agent looks at the page and decides, and a box shown after the sign-in (a password expiry notice, "stay signed in" and the like) is also the agent's to answer with that page's own buttons.

- The tool takes two arguments only: `site` (the login page's host, such as `login.example.invalid`, or its address) and `handle` (a saved login's handle). `handle` wins when both are given. It takes no selectors, coordinates or text to type.
- The tool finds the login in Hermes's own list of saved logins, so it uses logins in the Hermes vault and in a password manager connected to Hermes (for example Bitwarden). Logins kept only in the Aside vault are filled by the Aside browser, not by this tool.
- The password and the code go into the page only through Hermes's own `browser_vault` `fill` and `enter_code`. The plugin never reads them. The username is not a secret, so the plugin types it itself; results and logs show it only masked.
- The plugin types the username only on a page whose host is the host of the login's saved address. If the page moves to another host, nothing is typed or pressed there. If the page's address is not a saved address and its host differs too, the call stops with `origin_mismatch`.
- One call has a time limit, the setting `login_timeout_seconds`: 90 seconds by default, a whole number from 20 to 300. Time spent waiting for an [approval](#where-a-saved-login-may-be-used-and-approval) is not counted.
- The tool never empties a field of the page, on any end.
- One call fills the password once. A call that filled the password ends `submitted` even when it then runs out of time or hits an error.

The result has only `success` (true or false), `outcome`, `final_url` (the address after the call, without query, fragment or user info), and for some outcomes in the table below `human_check`, `reason` or `candidates`. It never has screen text, field values or the full username. `success` is true only for `submitted`, and it means "the values were sent", not "signed in". Any other outcome means the password was not submitted. On a site that shows a code screen before the password, a code may have been submitted before that.

| `outcome` | Meaning | What to do |
|---|---|---|
| `submitted` | the password was filled and sent (and the code, when there is a key and a code screen came); it does not mean signed in | look at the page and decide; on a wrong-password message tell the user and do not call again (the account can get locked) |
| `no_login` | no saved login for that site or handle | ask for one with a website login request |
| `ambiguous` | several saved logins for the site; nothing was filled | call again with one handle from `candidates` (each with a masked username) |
| `origin_mismatch` | the page is not the saved site | open the right login page |
| `no_field` | no login field found (for example login fields inside a frame, which are not supported) | a site hint may help (below) |
| `needs_human` | before the password, a person has to act; `human_check` says why: `captcha`, `code_without_key` (a code field, but no authenticator setup key is saved), `unknown` (anything else; a screen with no field, no account tile and no captcha is one, for example a screen waiting for a phone approval). This tool never returns `device_approval` | see [When a login asks for a second factor](#when-a-login-asks-for-a-second-factor); a code goes to a person through `browser_credentials_enter_code`, a phone approval or a captcha through `browser_credentials_human_check` |
| `refused` | this login may not be used here; `reason`: `scope`, `approval_denied`, `approval_timeout`, `store_disabled` or `config_error` | see [Where a saved login may be used, and approval](#where-a-saved-login-may-be-used-and-approval) and [`enabled_stores`](#limiting-the-stores-a-profile-uses-enabled_stores) |
| `timeout` | `login_timeout_seconds` passed before the password | try again, or raise the setting |

**Site hints (`login_hints`).** For a site the tool cannot read, you can give hints in the plugin's settings. They are not tool arguments, so the agent cannot set them. Per site address (`https://host[:port]`) you can give `identifier_selector`, `next_selector`, `submit_selector` (CSS selectors, 1 to 200 characters) and `allow_new_password` (`true` lets the tool use a password field marked `autocomplete="new-password"`). The 0.7.0 hint `success_url_pattern` is not used from 0.8.0; if your settings still have it, the site's other hints keep working. Hermes still picks the field the password goes into. A made-up example:

```bash
hermes config set plugins.entries.browser-credentials.settings.login_hints '{"https://login.example.invalid": {"identifier_selector": "#user", "submit_selector": "button[type=submit]"}}'
```

A wrong site entry is left out with one warning line in the Hermes log that names only the entry number and field. A value that is not a table is ignored with one warning line.

### Who used a saved login

Every time a saved login is about to be filled, whether it succeeds, is refused or fails, the plugin writes one `login_use` line to the audit log of the conversation's profile (see [Audit log](#audit-log)). That covers `browser_credentials_login`, `browser_credentials_enter_code` with a handle, and the agent's own `browser_vault` `fill` or `enter_code` (blocked, or let through where the block is switched off). Scheduled jobs are recorded the same way, with the job's name.

Not recorded: filling a saved payment card or address, `list`, `save_login` and `unlock`; the Aside browser's own autofill; a script reading the Keychain or a vault directly; a person typing in a browser. None of them goes through this plugin.

Where you see it:

- In the answer of `!browser-credentials list`, each login line ends with "마지막 사용 2026-12-06 16:37, 최근 30일 2회" (last used …, 2 times in the last 30 days) or "사용 기록 없음" (no use recorded). Only submitted logins (`submitted`) and the successful (`ok`) lines that 0.7.0 left are counted; the 0.7.0 lines already in the log are read as they are, not rewritten. Lines and logins are matched by store, site and masked username, so two logins of one site with the same masked form show the same counts.
- When the last 30 days have refused attempts, a line at the top says how many and why, for example "거절된 시도 2건(최근 30일): 쓸 수 없는 곳에서 1건, 직접 채우려 해서 막음 1건." (2 refused attempts in the last 30 days: 1 from a place it may not be used, 1 blocked direct fill). If the log started less than 30 days ago, "최근 30일 횟수는 기록을 시작한 2026-12-06부터 셉니다." (the 30-day counts start from when the log began) follows.
- `!browser-credentials log <site>` shows the 20 newest lines for that host and its subdomains: time, result, who asked (a scheduled job's name, or the chat user's id), masked username and the way the login was used. Changes of [places and approval](#where-a-saved-login-may-be-used-and-approval) and [session removals](#remaining-sessions-and-logout) for that site appear in the same list. `!browser-credentials log` without a site shows every site. The answer goes straight to the conversation, not through the model.

If the line cannot be written, the login and its result do not change.

### Where a saved login may be used, and approval

Each saved login can have a list of places where it may be used: chat users and scheduled jobs. A use from any other place is refused before any value is released, with nothing filled. This guards against an agent misled by instructions hidden in a web page that tries to log in somewhere unrelated.

- The places are kept in `<profile folder>/secure-input/login-scopes.json` (owner-only). The file holds no values; a login is found by a hash of its store, site and username.
- A login without places follows the setting `login_scope_default`: `open` (default) means it may be used anywhere, as in 0.6.1; `closed` means it is refused. Any other value counts as `closed`, with a warning line.
- A new login you save to the Hermes vault through this plugin's page gets the chat user who asked for it as its first place (only when the request came with a user id). An overwrite keeps the login's places.
- The check runs for `browser_credentials_login`, `browser_credentials_enter_code` with a handle, and the agent's own `browser_vault` `fill` or `enter_code` where the block is switched off. A refusal ends as `refused` with `reason` `scope`, writes one `login_use` line, and posts one line in the conversation naming only the site. **A call with no conversation, such as a scheduled job, gets no Slack notice**: it shows up only in the log and in the "거절된 시도" (refused attempts) line at the top of `!browser-credentials list` and `!browser-credentials log`.

Commands (they answer straight in the conversation; the agent's tools have no argument that changes places or approval):

```text
!browser-credentials scope
!browser-credentials scope apply
!browser-credentials scope login.example.invalid allow user me
!browser-credentials scope login.example.invalid allow job example-job
!browser-credentials scope login.example.invalid deny user slack:UEXAMPLE1
!browser-credentials scope login.example.invalid clear
!browser-credentials approval login.example.invalid on
```

- `scope` shows each login's places and whether it needs approval, and suggests places for logins that have none: the user who typed the command, and the scheduled jobs the log shows as having used that login. Refused attempts are not suggested. `scope apply` makes all suggestions the places at once.
- `allow` and `deny` add and remove a user (`me`, or `<platform>:<user id>`) or a scheduled job (by name). `clear` makes the login have no places again. When a site has several logins, add `--login <number>`; without it, the command shows the numbered candidates and changes nothing.
- **The setting `owners`** limits who may run the commands that change something (`scope apply`, `allow`, `deny`, `clear`, `approval`) and `logout`. Write it as a list of `"<platform>:<user id>"`, for example `hermes config set plugins.entries.browser-credentials.settings.owners '["slack:UEXAMPLE1"]'`. Without it, anyone who can talk to the profile may. If the value is wrong (not a list, empty, or a wrongly shaped entry), nobody can change, remove or approve, and the commands answer that the setting is wrong. Showing (`scope`, `list`, `log`) is open to everyone.

**Approval.** `!browser-credentials approval <site> on` marks a login as needing approval. Before such a login is used in a conversation, Hermes shows an approval button there with "저장된 로그인 사용 승인: `<host>` 아이디 `<masked username>`" (approve use of saved login).

- The button waits 180 seconds. No answer in time gives `approval_timeout`; declining gives `approval_denied`. One approval covers one call; the next login asks again.
- With `owners` set, the plugin asks only when the person who started the turn is in `owners`; otherwise it refuses with `approval_denied` without asking.
- A scheduled job is never asked: a job written in the login's places passes without approval, any other job is refused.
- **Who can press the button**: anyone who has joined that conversation, as well as the user who started the turn and Hermes admins. Hermes, not the plugin, checks who pressed it, using Hermes's own setting `approvals.approvers` (default `["*"]`, everyone in the conversation). To let only one person approve, narrow `approvals.approvers` to that person. That setting applies to every approval in Hermes, not only to this plugin.

### Remaining sessions and logout

After a login, the site's session stays in browser cookies. `!browser-credentials list` adds a block "남은 세션" (remaining sessions):

- For each site that has a saved login, the number of cookies per Aside browser profile and the latest expiry. Cookie values are not read.
- The cookie files named in the setting `session_files` (files a script saved), with only the file name and the time it was saved.
- If Hermes's own browser keeps a fixed profile folder (Hermes setting `browser.user_data_dir`), the line "쿠키가 보관됩니다" (cookies are kept).
- The list reads Aside's cookie file, so a cookie the browser just received appears only once Aside writes it to that file. In measurements that took from 3 seconds up to 25.7 seconds.

`!browser-credentials logout <site> [--confirm]` removes that site's sessions. It is a command only; no agent tool removes sessions.

- It removes that site's cookies in every Aside browser profile and answers how many it removed per profile. It does not delete saved logins; if logins for that site are still saved, the answer ends with one line giving their count per store.
- A cookie matches the site when its host is the site's host or a subdomain of it, or when it is a domain cookie (starting with a dot) of one of the site's parent domains. So `logout app.example.com` also removes `.example.com` cookies, and the answer then names `example.com` with the count and warns that other sites of the same domain may have to log in again. The preview below shows the same line.
- **Limit**: a site that logs you in through a login provider on another domain (single sign-on) keeps the provider's cookies, which can log you in again without a password. Run `logout` for the provider's site too.
- If `session_files` names a cookie file for that site, `logout` without `--confirm` removes nothing: it shows what would be removed and which scheduled jobs use the file. With `--confirm` it removes the cookies and moves that file to the Trash (`~/.Trash`), never overwriting a file of the same name; the jobs that use it stop working until they log in again.
- With the setting `aside_cookie_logout` set to `false`, Aside cookies are not removed (the list still counts them).
- When `owners` is set, only those users may run `logout`, the preview without `--confirm` included (it shows file and job names). Others get "이 명령으로 지우는 일은 설정 owners 에 적힌 사용자만 할 수 있습니다. 아무것도 지우지 않았습니다." (only users in the owners setting may remove with this command; nothing was removed).
- If another Aside job holds the vault-screen lock for more than 30 seconds, nothing is removed and the answer asks you to try again.

A made-up `session_files` entry. `path` must be absolute (`~` is allowed), and `jobs` may be left out:

```bash
hermes config set plugins.entries.browser-credentials.settings.session_files '[{"id": "example-cookies", "path": "~/example-job/cookies.json", "site": "app.example.invalid", "jobs": ["example-job"]}]'
```

A wrong entry is left out with one warning line that names only its number and field; a second entry with the same `id` is left out.

### Limiting the stores a profile uses (`enabled_stores`)

The setting `enabled_stores` limits the stores that this plugin and Hermes's own login tool may use in a profile. It takes a list of store names: `hermes_vault`, `aside_vault`, `env`, `keychain`, and the names of password manager apps connected to Hermes (for example `bitwarden`, `onepassword`). Hermes's own name for its vault, `local`, is not taken; write `hermes_vault`. Without the setting every store is used, as before. The setting is read again for every request, so no gateway restart is needed.

Example, a team that keeps logins only in the Aside vault:

```bash
hermes config set plugins.entries.browser-credentials.settings.enabled_stores '["aside_vault"]'
```

- A website login request then shows only the Aside vault row, switched on and fixed. If the Aside vault cannot be used on this computer, no request is made; the login is not saved to the Hermes vault instead.
- API key and Keychain password requests make no link and say the request type is switched off in this profile.
- `!browser-credentials list` shows only the Aside vault row, and no other profile's counts.
- Requests that name a store outside the list are refused before a link is made.
- The setting `aside_vault_enabled: false` still switches the Aside vault off, even when `enabled_stores` lists it.

**If this setting has a typo, using saved logins in that profile (scheduled jobs included) stops until the setting is fixed, and the blocking answer names the setting to fix.** A wrong value (not a list, an empty list, or an unknown name) does not fall back to every store. Every request, list, unlock and code tool answers "설정 오류" (setting error) with the name `enabled_stores`, and Hermes's own `browser_vault` `list`, `fill`, `save_login` and `enter_code` are blocked too. A setting written to narrow the stores must not open every store when it is wrong.

**If `hermes_vault` is not in the list, Hermes's own `browser_vault` `list`, `fill`, `save_login` and `enter_code` are blocked even when a password manager app is still in the list, and the logins of the remaining stores are used with `browser_credentials_login` and `browser_credentials_enter_code`.** The plugin cannot tell which store Hermes would use for such a call, so it blocks the call. This block runs whatever the `intercept_core_*` settings say. `browser_credentials_login` and `browser_credentials_enter_code` check the login's store first and refuse a login in a store outside the list with `refused`/`store_disabled` (`config_error` when the setting is wrong).

### When a login asks for a second factor

When a site asks for a person's check during a login, the agent does not stop: it hands the check to a person. Whichever tool of the table below it calls, you first see a capture of that screen in the same conversation (except a screen that shows a password as plain text; see the list below).

| Screen | Tool the agent calls | What you see | Then |
|---|---|---|---|
| A one-time code field (no 2FA key saved) | `browser_credentials_enter_code` | A capture message "코드를 요구하는 화면입니다." (a screen that asks for a code) and the code link under it. Right before the link message's button is "바로 위 화면 캡처를 보고 코드를 입력하세요." (look at the capture right above and type the code) | You type the code on the link page, and Hermes puts it in the code field |
| A phone approval (an app notification, a number to tap, a passkey) | `browser_credentials_human_check` with `check` `device_approval` | The capture and a one-line question the agent wrote | The agent watches for the screen to move on, every 10 seconds for up to 2 minutes. If it does not, it asks in chat whether you approved |
| A captcha, or anything else only a person can do | `browser_credentials_human_check` with `check` `captcha` or `other` | The capture and a one-line question the agent wrote | You reply in chat, and the agent types your answer on the screen |

- The capture before a code link is taken only through `browser_credentials_enter_code`. The Hermes core's `browser_vault` `enter_code` takes no capture, and this plugin blocks it by default (see [Intercepting Hermes's own prompts](#intercepting-hermess-own-prompts-on-by-default-can-be-switched-off)).
- When the code field has no structural mark (no `autocomplete`, `inputmode`, `pattern` or code-like name; only a label such as "인증번호"), the Hermes core does not find it. `browser_credentials_enter_code` then counts the empty text fields on the page (not phone or e-mail fields) in document order and gives each a red outline and a number (1, 2, ...). It reads no label text.
  - With one empty field, it marks that field as the code field and asks Hermes again. The capture the user sees shows the number 1 on that field. The result's `code_field` is `only_empty_field`.
  - With several, it answers `error_type` `pick_code_field` with the count (`fields`). It also saves a screenshot of the numbered page in `capture_file` (`status` `look`; a masked password field may be in it). The agent looks at that image itself and picks the code field's number. Only when no screenshot can be kept (a password shown in plain text) or the image does not tell is the user asked for the number, with `browser_credentials_human_check` (`check` `other`). Calling again with that number in `field` puts the code there (`code_field` `picked`).
  - With none, it answers `no_code_field` with a note to hand the step to the user with `browser_credentials_human_check` (`check` `device_approval` when the page waits for a phone approval or a passkey, else `other`). It never says to stop the login.
- A screen is not captured when an input field marked as a password field (`autocomplete="current-password"` or `"new-password"`, or `data-bc-secret`) shows its value unmasked. The question or the link then goes without a capture. A plain field without such a mark, and a password written as text on the page, are not recognised, so such a screen is captured. A screen with a masked password field (dots) is captured.
- In a conversation that is not Slack (the CLI, Desktop), the plugin cannot post the picture; the agent attaches the capture file to its reply.
- The answer to a captcha goes through chat because it is not a secret. A one-time code never goes through chat, only through the link page.

**Bundled skills.** The plugin ships five skills. A skill is a note for the agent on when to pick which tool and what to do for each result word. All five are listed to the agent while the plugin is enabled; nothing is copied into `~/.hermes/skills/`.

| Skill | What it covers |
|---|---|
| `browser-credentials:human-check` | Logging in with a saved login, and handing a second-factor screen to a person |
| `browser-credentials:saved-credentials` | Answering what is saved and who used a saved login, without values |
| `browser-credentials:credential-save` | Choosing the stores (Bitwarden included) and overwriting when asking for a new credential |
| `browser-credentials:vault-open-lock` | Unlocking the keychain, Bitwarden and the Aside vault, and locking when you ask |
| `browser-credentials:secrets-in-commands` | Passing a stored value to a terminal command. A command that prints the value is blocked before it runs |

## How long a link lives

- A link must be opened within the open limit after it is made. The open limit is 60 seconds by default.
- A link opens only once. It counts as opened when the loaded page sends its first request to the Hermes computer; fetching only the address, as an app does for a link preview, does not use it up. Opening it again shows "이미 열린 링크입니다" (this link was already opened).
- After opening, you have the submit limit to send the value. The submit limit is 5 minutes by default. It counts from when the link is opened and keeps running while saving. The clock on the page turns red for the last 60 seconds (with a submit limit under 120 seconds, for the last half). If it runs out while not saving, the page erases what you typed and changes to "제출 시간이 지났습니다" (submission time is over).
- After you press send, the page says "저장 중입니다. 이 창을 닫지 마세요." (saving, do not close this window). While saving, neither the submit limit nor "요청 거절" (decline request) stops the save. The plugin finishes the save and reports the result in the Slack message and to the agent. A save that succeeds is reported as saved on the page, in the Slack message and to the agent, even if the submit limit ran out while it was running.
- Saving itself has a time limit: 10 seconds for `.env`, 30 seconds for the vault, 120 seconds for the Aside vault, 90 seconds for Bitwarden and 20 seconds for the Keychain, added up over the selected stores. An API key with both its stores (`.env` and Keychain) gets 30 seconds, and a website login with the vault, the Aside vault and Bitwarden gets 240 seconds, so saving takes at most 240 seconds. If saving does not finish in that time, the plugin stops it. If at least one store was saved by then, the result is "일부만 저장했습니다" (only partly saved). If no store was confirmed saved, the request ends as failed: the page says "저장했는지 알 수 없습니다" (cannot tell whether it was saved) and the Slack message starts with "저장 여부를 확인하지 못했습니다." (could not confirm whether it was saved).
- If sending a value fails, you can send again. After 5 failures the request ends.
- When the plugin cannot tell whether a save worked, the request ends at once as failed (see the Troubleshooting entry that starts with "저장했는지 알 수 없습니다"). Otherwise, a failure is when the Hermes computer received what was sent but could not decrypt or save it: the content had the wrong format, decryption failed, none of the selected stores could be saved, or the value looked masked.
- A send where the pre-write check found a store that cannot be written, so nothing was written, does not count as a failure.
- A try that never reached the Hermes computer because of a broken connection does not count either. The page then says "Hermes 구동중인 장비에 연결하지 못했습니다. 연결을 확인하고 다시 보내세요." (could not connect to the device running Hermes; check the connection and send again).
- A site saying the password or code is wrong does not count as a failure. The plugin does not check values against the site.
- At most 3 requests can be open at the same time on one computer, across all profiles.
- When a request ends (saved, partly saved, handed over, expired, cancelled, failed), the server that served its input page stops, and its address is removed from Tailscale Serve. That address never opens again.
- If you missed a link or entered a wrong value, ask the agent again or send the command again. Each time a new link is made.

### Changing the time limits

The two limits are plugin settings:

| Setting | Meaning | Default | Allowed values |
|---|---|---|---|
| `open_timeout_seconds` | seconds to open a link after it is made | 60 | a whole number from 15 to 600 |
| `submit_timeout_seconds` | seconds to send the value after opening | 300 | a whole number from 60 to 3600 |

```bash
hermes config set plugins.entries.browser-credentials.settings.open_timeout_seconds 90
hermes config set plugins.entries.browser-credentials.settings.submit_timeout_seconds 600
```

- A change applies from the next request. No gateway restart is needed. A link already made keeps the limits it was made with.
- The plugin reads these settings from the profile of the conversation the request came from, as in [Using it in other profiles](#using-it-in-other-profiles). For another profile, use `hermes -p <profile> config set ...`.
- To go back to the default, remove the setting, for example `hermes config unset plugins.entries.browser-credentials.settings.open_timeout_seconds`.
- A value that is not a whole number in its range (for example `5`, `90.0`, or `"90"` written in quotes as text in the configuration file) is not used. That setting falls back to its default, the other setting is not affected, and the Hermes log gets one warning line such as `browser-credentials: setting open_timeout_seconds is not an integer from 15 to 600 (got 5); using 60`. Hermes writes warnings to `agent.log` and `errors.log` in the `logs` folder of its home folder (`~/.hermes/logs/` in the standard setup).
- The Slack messages, the agent's result and the input page show each request's own limits. The Korean text writes up to 60 seconds as "N초" (N seconds), whole minutes as "N분" (N minutes) and anything else as "M분 S초": 90 seconds is "1분 30초".
- The agent waits for up to the open limit + the submit limit + 10 seconds + the longest save limit the request type can have, that is the save limit with every store it can use selected, the same whichever stores you actually select: 30 seconds for an API key or a website login without the Aside vault row and the Bitwarden row, 150 seconds for a website login with the Aside vault row, 120 seconds for one with the Bitwarden row, 240 seconds for one with both rows, 20 seconds for a Keychain password, a keychain password change or a keychain unlock, nothing for a one-time code, a Bitwarden unlock or an Aside unlock.

**Hermes's tool call deadline.** Hermes stops a tool call that runs longer than its deadline: the setting `timeouts.tools.sequential_call`, or `timeouts.tools.concurrent_batch` if that is unset, or 420 seconds if both are unset. With the default limits the longest wait is 400 seconds, which fits. A website login with the Aside vault row or the Bitwarden row waits 520, 490 or 610 seconds, which is longer than the 420-second deadline. Even so, with the default settings Hermes does not cut it off, because of the 780 seconds explained below, and the plugin writes no warning. Longer limits can make the wait longer than the time Hermes cuts the call off.

- Hermes does not count time spent waiting for a person toward the deadline, and it counts the plugin's wait as such a wait for up to `approvals.timeout` + 60 seconds (`approvals.timeout` is the Hermes setting for how long Hermes waits for a person's approval, 300 seconds by default). So Hermes cuts the call off at the tool call deadline + `approvals.timeout` + 60 seconds, which is 420 + (300 + 60) = 780 seconds with the default settings.
- When the wait of an agent's request is longer than that sum, the plugin writes one warning line to the Hermes log: `browser-credentials: the wait for this request (<wait> s) is longer than the time Hermes cuts a tool call off (<sum> s: tool call deadline <deadline> s + approvals.timeout + 60 s); raise timeouts.tools.sequential_call or lower the plugin's timeouts`. The plugin does not shorten its limits.
- If the plugin cannot read `approvals.timeout` (when the Hermes core cannot be imported), it compares the wait with the deadline alone and, if the wait is longer, writes the older warning `browser-credentials: the wait for this request (<wait> s) is longer than Hermes's tool call deadline (<deadline> s); raise timeouts.tools.sequential_call or lower the plugin's timeouts`. That warning can appear even for a request that is not cut off.
- If Hermes does cut the call off, the plugin cancels the request within about a second, and the link no longer opens. The agent gets a timeout error instead of the result.
- To give longer limits room, raise the deadline in the same profile, for example `hermes config set timeouts.tools.sequential_call 900`.
- A request started with the `!browser-credentials` command is not a tool call, so this deadline does not apply to it and no warning is written.

## Upgrading from 0.8.x to 0.9.0

0.9.0 renames the plugin from `secure-input` to `browser-credentials`. The two unlock tools became one, `browser_credentials_unlock`, and the tools `browser_credentials_lock` and `browser_credentials_human_check` are new. These names changed. The new features are saving a login to Bitwarden (see [Saving a login to Bitwarden](#saving-a-login-to-bitwarden)), locking (see [Locking the keychain and Bitwarden](#locking-the-keychain-and-bitwarden)), handing second factors to a person (see [When a login asks for a second factor](#when-a-login-asks-for-a-second-factor)) and keeping stored values away from the agent (see [Keeping stored values away from the agent](#keeping-stored-values-away-from-the-agent)).

| What | 0.8.x | 0.9.0 |
|---|---|---|
| Plugin name (`name` in `plugin.yaml`) | `secure-input` | `browser-credentials` |
| Version | 0.8.0 | 0.9.0 |
| Python package folder | `secure_input/` | `browser_credentials/` |
| Tools (7 in 0.8.x, 8 in 0.9.0) | `secure_input_check`, `secure_input_request`, `secure_input_enter_code`, `secure_input_inventory`, `secure_input_login` | `browser_credentials_check`, `browser_credentials_request`, `browser_credentials_enter_code`, `browser_credentials_inventory`, `browser_credentials_login` |
| Unlock tools (two became one) | `secure_input_keychain_unlock`, `secure_input_vault_unlock` | `browser_credentials_unlock` (`target`: `keychain`, `bitwarden`, `aside`) |
| New tools | none | `browser_credentials_lock`, `browser_credentials_human_check` |
| Toolset | `secure_input` | `browser_credentials` |
| Command (Slack and CLI) | `secure-input` | `browser-credentials` |
| Bundled skills (2 in 0.8.x, 5 in 0.9.0) | `secure-input:human-check`, `secure-input:saved-credentials` | `browser-credentials:human-check`, `browser-credentials:saved-credentials`, and the new `browser-credentials:credential-save`, `browser-credentials:vault-open-lock`, `browser-credentials:secrets-in-commands` |
| Settings | `plugins.entries.secure-input.settings` | `plugins.entries.browser-credentials.settings` |
| Environment variables | `SECURE_INPUT_*` | `BROWSER_CREDENTIALS_*` |
| UI package (`ui/package.json`) | `hermes-secure-input-ui` | `hermes-browser-credentials-ui` |
| GitHub repository and download folder | `hermes-secure-input`, `~/hermes-secure-input` | `hermes-browser-credentials`, `~/hermes-browser-credentials` |

Steps (add `-p <profile>` right after `hermes` for another profile, and use that profile's plugin folder):

1. Turn the old name off while its folder is still there (after the folder is gone, Hermes no longer finds a plugin by that name):

   ```bash
   hermes plugins disable secure-input
   ```

2. Remove the symbolic link `~/.hermes/plugins/secure-input` made at install, update the downloaded folder, rename it, and make the link under the new name:

   ```bash
   rm ~/.hermes/plugins/secure-input
   git -C ~/hermes-secure-input pull
   mv ~/hermes-secure-input ~/hermes-browser-credentials
   ln -s ~/hermes-browser-credentials ~/.hermes/plugins/browser-credentials
   ```

3. Put the new name in `plugins.enabled`:

   ```bash
   hermes plugins enable browser-credentials
   ```

4. Move the settings to the new key, then remove the old entry. The first command copies the whole old `settings` mapping in one go:

   ```bash
   hermes config set plugins.entries.browser-credentials.settings "$(hermes config get plugins.entries.secure-input.settings --json --raw)"
   hermes config get plugins.entries.browser-credentials.settings --json --raw
   hermes config unset plugins.entries.secure-input
   ```

   You do not have to move the settings: while there is no `plugins.entries.browser-credentials` entry, the plugin reads `plugins.entries.secure-input.settings`. Once a `browser-credentials` entry exists, even with a single setting, only that entry is read and the old one is ignored entirely; the two are never mixed. So move them all at once with the command above.

5. Environment variables: a `BROWSER_CREDENTIALS_<NAME>` variable is used when set; otherwise the old `SECURE_INPUT_<NAME>` is still read. Rename the lines in the profile's `.env` when convenient.

6. Scheduled jobs: a job that lists its toolsets (`enabled_toolsets`) and names `secure_input` no longer gets this plugin's tools. Find such jobs with the read-only command below (a count of 0 means none), then ask Hermes to update each job's `enabled_toolsets`, replacing `secure_input` with `browser_credentials`:

   ```bash
   grep -c '"secure_input"' ~/.hermes/cron/jobs.json
   ```

7. Restart the gateway (`hermes gateway restart`). Check as in [Install and enable](#install-and-enable): `hermes plugins doctor browser-credentials` and `hermes tools list --platform slack` (`browser_credentials` enabled).

The old command `!secure-input` (`/secure-input` in the CLI) no longer exists: use `!browser-credentials`. The old tool names, the old toolset name and the old skill names are not kept as aliases either; a prompt, skill or script of yours that names them must be updated.

### Names that did not change

These names point at data already on your disk or used by other programs, so 0.9.0 keeps them:

| Name | Why it stays |
|---|---|
| Keychain account `hermes-secure-input` | Saved Keychain items use it, and programs read values with `-a hermes-secure-input`. |
| Keychain service prefix `hermes-secure-input.<name>` | The names of saved Keychain items; programs read values with `-s hermes-secure-input.<name>`. |
| Temporary Keychain item prefix `hermes-secure-input.tmp.` | Leftover temporary items from earlier versions are found by this prefix ([Leftover temporary Keychain items](#leftover-temporary-keychain-items)). |
| Test item prefix `hermes-secure-input-test-` | The plugin's tests and probes find and delete their fake items by it. |
| Profile keychain file `hermes-<profile>.keychain-db` | The file that holds the saved items; its name has no plugin name in it. |
| State folder `<profile folder>/secure-input/` (`keychain-state.json`, `login-scopes.json`, `active/`, `login.lock`) and `~/.hermes/secure-input/` (`placements.json`, `aside.lock`) | The keychain password state, the places each login may be used and the copies record live there. |
| Usage log `<profile folder>/logs/secure-input.jsonl` | Earlier uses of saved logins are kept there and shown by the list and `log` command. |
| Scope key salt `hermes-secure-input/login-scope/v1` | The keys in `login-scopes.json` are hashes made with it; a new salt would lose every saved place. |
| Temporary folder and file prefixes `secure-input-preinput-`, `secure-input-native-leases-` | Short-lived files under the temporary folder; kept with the other names the plugin writes to disk. |

## Upgrading from 0.7.0 to 0.8.0

Update the downloaded folder and restart the gateway as below. The result words of `browser_credentials_login` changed:

- **`ok` and `rejected` are gone; a call that sent the password ends `submitted`.** `submitted` means the values were sent, not that the user is signed in: the agent reads the page and decides. The bundled skill `browser-credentials:human-check` says what to do next.
- **The tool no longer empties the page's password and code fields**, on any end (see [What it does not protect against](#what-it-does-not-protect-against)).
- **The site hint `success_url_pattern` is no longer used.** A site entry that still has it keeps its other hints; you may delete the field.
- Nothing has to be migrated. The usage log keeps its 0.7.0 lines as they are; the list counts the new `submitted` lines together with the old `ok` lines.

## Upgrading from 0.6.x to 0.7.0

Restart the gateway after updating the downloaded folder (`git -C ~/hermes-browser-credentials pull`, then `hermes gateway restart`), so the new tool `browser_credentials_login` and the new commands appear. What changes for you:

- **The agent can no longer fill a saved login with `browser_vault fill` by default.** It calls `browser_credentials_login` instead. Payment cards and addresses are still filled with `browser_vault fill`. To switch the block off, run `hermes config set plugins.entries.browser-credentials.settings.intercept_core_fill false`; the places of each login still apply then (see [Intercepting Hermes's own prompts](#intercepting-hermess-own-prompts-on-by-default-can-be-switched-off)).
- **A login request whose Aside vault row starts switched on checks the vault's lock before the link is made**, so the link appears later, and no link is made while no vault account is open (see [Checking the lock before the link](#saving-a-login-to-the-aside-vault)).
- **A store failure the input page cannot fix now ends the request at once.** Up to 0.6.x the request stayed open and the page asked you to fix the cause and send again. Now the page shows "저장하지 못했습니다" (could not save) and you ask for a new link after fixing the cause. A failed submit while the page stays open is now shown on the Slack link message with its reason and the tries left.
- `!browser-credentials login` now offers the Aside vault row like the agent's request.
- Nothing has to be migrated. With the default `login_scope_default: open`, a login without places may be used anywhere, as before. The new settings below are all optional.

### Settings added in 0.7.0

Every setting goes under `plugins.entries.browser-credentials.settings.<name>` of the conversation's profile and is read again for each call; no gateway restart is needed. The Aside lock check before the link and the failed-submit line on the link message added no setting.

| Setting | Default | With a wrong value |
|---|---|---|
| `intercept_core_fill` | on | anything other than `false` counts as on (no warning) |
| `login_timeout_seconds` | 90 (a whole number from 20 to 300) | 90 is used, with one warning line in the Hermes log |
| `login_hints` | none | a wrong site entry is left out, with one warning line naming only its number and field; a value that is not a table is ignored, with one warning line |
| `login_scope_default` | `open` (`open` or `closed`) | treated as `closed`, with one warning line |
| `owners` | none: anyone who can talk to the profile | nobody can change places or approval, approve, or run `logout`; the commands answer that the setting is wrong |
| `session_files` | none | a wrong entry is left out, with one warning line naming only its number and field; a second entry with the same `id` is left out |
| `enabled_stores` | none: every store | closed: every request, list, unlock and code tool refuses and names `enabled_stores`, and Hermes's own `browser_vault` `list`, `fill`, `save_login` and `enter_code` are blocked |
| `aside_cookie_logout` | on | anything other than `false` counts as on (no warning) |

## Security: the path a value takes

The path a value takes, and who cannot see it on each part of the path:

| Part of the path | Protection | Who cannot see the value here |
|---|---|---|
| Inside the browser of the device you type on | The browser encrypts the value before sending, with a key made fresh for each request (browser-standard WebCrypto, ECDH key exchange and AES-GCM encryption). | Anyone who can see the request after it leaves the device and before the input page server decrypts it |
| From that device to the Hermes computer | Tailscale encrypts the connection between devices ([What is Tailscale?](https://tailscale.com/docs/concepts/what-is-tailscale)); inside it, Tailscale Serve's HTTPS encrypts again. | People on the same Wi-Fi or the same stretch of internet |
| Inside the Hermes computer, from Tailscale Serve to the input page server | After HTTPS ends, the request body still holds only the value the browser encrypted. | Tailscale Serve, and any program logging requests on this stretch |
| The input page server | The server decrypts the value in memory and saves it right away. The value is never written to a log. | People reading the audit log |
| Storage | The value goes into the stores you selected (`.env`, vault, Aside vault, Bitwarden, macOS Keychain). A one-time code is typed into the login page and discarded. A Bitwarden master password or an Aside password is used once to unlock its vault and is not stored. | Who can read stored values is in [What it does not protect against](#what-it-does-not-protect-against). |

What goes to Slack and what does not:

- Goes: the link address, purpose text, type, label, profile to save to, stores, the variable name or site address or Keychain item name (`service`), reasons the agent gave, and the result status. For a plugin-owned item, the Keychain account name (always `hermes-secure-input`) goes too. For an allow-list entry, its `id`, `label` and `used_by` go too. For a save to the Aside vault, the vault's 8-character id and its browser profile names go too. The answer of `!browser-credentials list` also goes: the sites, masked usernames, variable names and Keychain item names of the conversation's profile, and the counts of the other profiles (see [Listing what is saved](#listing-what-is-saved)).
- Does not go: the value (API key, password, authenticator setup key, one-time code, Bitwarden master password, Aside password), the full login username, the full Keychain account name (`account`) of an allow-list entry, and the email address of an Aside vault account. The list shows usernames and allow-list account names only masked (`le***@example.com`). An allow-list entry's full account name appears only on the input page and in this computer's audit log.

What the AI model sees and does not see:

- What this plugin gives the model: the result status, request number (`request_id`, also in the audit log), type, label, profile saved to, the result for each store, the variable name or site address or Keychain item name (`service`), the vault item handle, and guidance sentences (short Korean instructions, such as what to tell you next). The vault item handle is a name that points to a saved login item. For a plugin-owned item it also gives the Keychain account name (always `hermes-secure-input`). For an allow-list entry it gives the entry's `id` and `label` (the tool description also has `used_by`). For the Aside vault it gives each vault account's 8-character id, browser profile names, whether sync is on and how many items it has for the site, and, after an unlock, whether the vault was opened with the Keychain value or the link (`via`). The tool `browser_credentials_inventory` gives the facts of the list command's answer as data, plus each login's username type and the time it was saved (see [Listing what is saved](#listing-what-is-saved)). The tool `browser_credentials_login` gives only `success`, `outcome` and the address after the call without its query, plus `human_check`, `reason` or `candidates` (handles with masked usernames) for some outcomes.
- What this plugin does not give the model: the value, the full login username (the list gives it only masked), the link address, the full Keychain account name (`account`) of an allow-list entry (the list gives it only masked), the Bitwarden session token, and the email address and real id of an Aside vault account.
- However, Hermes itself shows login usernames when it lists saved logins, so the agent can see the usernames saved in the vault. Passwords and authenticator setup keys are not in that list.
- When Hermes fills a login page with a saved login, it types the password into the page directly; the model does not see it.

By default the plugin publishes each link with Tailscale Serve, so only devices that the tailnet's access rules allow to connect to the plugin's port on the Hermes computer (the setting `https_port`, 10000 by default) can reach the input page.
If your tailnet has access rules, they apply to Serve too ([Tailscale Serve docs](https://tailscale.com/docs/features/tailscale-serve)).
The page is published to the internet only if you switch on Tailscale Funnel with the setting `use_funnel` (see [Opening links from outside the tailnet (Tailscale Funnel)](#opening-links-from-outside-the-tailnet-tailscale-funnel)).
Each link address contains an unguessable random string made fresh for each request. If the path of an address does not start with that string, the server answers 404 with "찾을 수 없습니다." (not found).
The plugin adds to and removes from Tailscale Serve only the one address (path) of its own request on the plugin's port. It does not touch other ports or other paths; the one exception is in the Funnel section below.

### The port of the links (`https_port`)

| Setting | Meaning | Default | Allowed values |
|---|---|---|---|
| `https_port` | the Tailscale HTTPS port the links open on | 10000 | a whole number from 1 to 65535 |

**Upgrading from 0.5.x:** from version 0.6.0 the default port is 10000 instead of 443, so link addresses look like `https://<name>:10000/<random>/`. To keep using port 443 as before, put `https_port: 443` in the plugin's settings (`hermes config set plugins.entries.browser-credentials.settings.https_port 443`). If your tailnet's access rules (ACLs) allow only port 443 to the Hermes computer, allow the new port too (see [Who can open a link](#who-can-open-a-link)).

- 10000 is the default because Tailscale Funnel can open only ports 443, 8443 and 10000, and 443 and 8443 are often used by other services already. With 10000, `use_funnel` works without changing the port.
- A change applies from the next request, with no restart. A link already made keeps the port it was made with, and its address is removed from that port when it ends.
- A value that is not a whole number from 1 to 65535 is not used: the plugin uses 10000 and writes one warning line to the Hermes log that names the setting.
- With port 443 the link address has no port (`https://<name>/<random>/`). With any other port the address carries it.
- Before adding its address, the plugin reads `tailscale serve status --json` once. It changes no Tailscale setting to make room. If it cannot read the status, no request is made.
  - If the port has Serve paths that this plugin did not make and Funnel is off there, a Serve request adds its own path next to them. A Funnel request is refused with `funnel_port_in_use` (see the Funnel section below).
  - If the port has Tailscale Funnel on and this plugin did not switch it on, a request is refused with `port_funnel_on`. Adding a path with `tailscale serve` would switch that Funnel off and cut the service using the port off from the internet.
  - If the port is used by a Tailscale Serve TCP forward (not HTTPS), a request is refused with `port_in_use`.
  - For these refusals the agent and the command get "입력 페이지를 띄우지 못했습니다(사유 …)" (could not start the input page (reason …)) with the port number. Choose another port with `https_port`.

### Who can open a link

The input page server does not check which Tailscale account connects. With Serve (the default), the devices that can connect to the input page are the devices that the tailnet's access rules let connect to the plugin's port (`https_port`, 10000 by default) on the Hermes computer. The link address is posted only in the conversation the request came from.

- **A tailnet only you use**: only your own devices can connect.
- **A tailnet several people use (a company or team tailnet)**: another user's device in the same tailnet can also open the link within the open limit if it has the address. To narrow this, use the tailnet's access rules (ACLs).
- **A device shared to you from another tailnet**: Tailscale quarantines shared machines by default, so such a device cannot start a connection to the Hermes computer ([Share your machines with other users](https://tailscale.com/kb/1084/sharing): "A shared machine can receive incoming connections (from the other user's tailnet) but cannot start connections.").
- **The Hermes computer shared to a user of another tailnet**: once that user accepts the share, the user can connect to the Hermes computer as your tailnet's access rules allow ([Share your machines with other users](https://tailscale.com/kb/1084/sharing): "When a user accepts a share, the user can make outbound requests to the shared machine, which will adhere to any access control policies defined in the tailnet that owns the shared machine.").

An example rule for the tailnet policy file, in the syntax of the [Tailscale ACL docs](https://tailscale.com/docs/features/access-control/acls): it lets the user `someone@example.com` connect to port 10000 (the default `https_port`) of the Hermes computer, named `hermes-computer` in the `hosts` section. Put the Tailscale IP address of your Hermes computer in place of `100.100.123.123`.

```json
{
  "acls": [
    {"action": "accept", "src": ["someone@example.com"], "dst": ["hermes-computer:10000"]}
  ],
  "hosts": {"hermes-computer": "100.100.123.123"}
}
```

- ACL rules only allow; anything not allowed is denied. A rule like this narrows access only if no other rule allows more. The default policy of a new tailnet allows every device to reach every other device, so that default allow-all rule has to be removed or narrowed first ([ACL policy examples](https://tailscale.com/docs/reference/examples/acls)).
- Earlier versions of this plugin checked the Tailscale account of each connection, with the settings `allowed_tailscale_logins` and `allow_no_identity_header`. Both settings are gone. If they are still in your configuration they are ignored without a warning, and you can delete them with `hermes config unset plugins.entries.browser-credentials.settings.allowed_tailscale_logins`.

### Opening links from outside the tailnet (Tailscale Funnel)

Use Funnel only if the device you type values on cannot join the tailnet. If it can, keep the default, Serve.

- Switch it on with `hermes config set plugins.entries.browser-credentials.settings.use_funnel true` (default `false`). It applies from the next request, with no restart.
- The Hermes computer needs the `funnel` permission: in the admin console open the Access controls page, expand the Funnel section and select "Add Funnel to policy" ([Tailscale Funnel docs](https://tailscale.com/kb/1223/funnel)). MagicDNS and HTTPS certificates are needed as for Serve.
- Without the permission no request is made. The agent and the command get "입력 페이지를 띄우지 못했습니다(사유 funnel_not_allowed)…" (could not start the input page (reason funnel_not_allowed)…). The plugin does not fall back to Serve.
- **With Funnel, anyone on the internet who has the link address can open it.** What still protects the link: the address contains an unguessable random path, it opens only once, it has the open limit and the submit limit, and the browser encrypts the value before sending.
- The Funnel relay servers do not see the content. Tailscale's docs: "Funnel relay servers do not decrypt the traffic between public devices and your device." The Tailscale on the Hermes computer ends the HTTPS connection, as with Serve.
- The Slack message of a Funnel request has the line "이 링크는 인터넷에서 열립니다(Tailscale Funnel)." (this link opens from the internet).
- Funnel works only on a port that the tailnet policy lets this device open with Funnel; Funnel can usually open only ports 443, 8443 and 10000. If `https_port` is not among the device's Funnel ports, the request is refused with `funnel_not_allowed`, and the note names the port.
- Funnel opens a whole port, not one path. So a Funnel request and a Serve request on the same port are never open at the same time; a request of the other kind on that port is refused with `funnel_mode_conflict`. If the plugin's port on the Hermes computer has a Serve path that this plugin did not make, a Funnel request is refused with `funnel_port_in_use`, because that path would be published too. Funnel on other ports (for example 8443) is not touched.
- When the last Funnel request on a port ends and its path is removed, Tailscale switches Funnel off on that port by itself. If someone added another Serve path on that port during the request, Funnel stays on; the plugin writes a warning line to the Hermes log and tells the agent, and does not switch it off.
- If Funnel is on at the plugin's port and this plugin did not switch it on (for example you use it for another service), a request without Funnel is refused with `port_funnel_on`, because the `tailscale serve` command would switch that Funnel off. Nothing is changed; choose another port with `https_port`.
- On a tailnet that uses Funnel for the first time, public DNS records can take up to 10 minutes to appear (Tailscale docs). That can be longer than the open limit; raise `open_timeout_seconds` for the first try.
- Funnel is in beta at Tailscale and has bandwidth limits.

### Keeping stored values away from the agent

The agent could read a stored value with Hermes's terminal and file tools, and the value would then go to the AI model in the tool result. 0.9.0 narrows this in two layers.

- Blocking: the plugin looks at a tool call before it runs and blocks a call that would put a stored value into the tool result. A blocked call does not run; the agent gets a note that starts with `browser-credentials:` and one word for the reason (`printed`, `var_printed`, `to_file`, `path`, `always`, `unparsed`).
- Masking: when a value the plugin knows appears in a tool result in exactly the same characters, it is replaced with `«redacted:browser-credentials»`. The values the plugin knows are the value of a Keychain read in a command it let through, the value of a `bw get password <id>` in a command it let through (while Hermes holds the Bitwarden vault unlocked), and values of 8 characters or more on `.env` lines whose name holds `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `PASSWD` or `CREDENTIAL`. The plugin keeps these values only in the Hermes process's memory and never writes them to a file (for the shell state file the core terminal tool writes on its own, see [What it does not protect against](#what-it-does-not-protect-against)).

These calls are blocked:

- A command whose output is the value: `security find-generic-password ... -w` (and `-g`), `security dump-keychain -d` (and `-r`, also when bundled with other options such as `-rd` or `-da`), `bw get password <id>`, `bw get item <id> | jq ...`, `bw list items`, `bw export`, `bw serve`.
- A command that prints a variable holding the value: `PW=$(security find-generic-password ... -w); echo "$PW"`. Copying that variable to another one and printing the copy (`Y=$PW; echo "$Y"`) is blocked too.
- A command that turns the value into another form in the same command: `security find-generic-password ... -w | base64`, `| rev`. Every pipe stage after the read is checked, not only the last, so a printing program in the middle (`| rev | col`) is blocked too.
- A command where the program of a pipe stage after the read cannot be told from the command text: a group (`| (cat)`, `| { read v; ...; }`), a compound command (`| if ...; fi`, `| while ...; done`), a program behind a prefix (`| nice rev`, `| env -i /usr/bin/rev`), or a program name in a variable (`| $R`). Such a command is blocked as `unparsed`.
- A command that writes the value to a file: `security find-generic-password ... -w > /tmp/out.txt`. A stage after the read that sends it through `tee` or to standard error (`>&2`) is blocked too, also inside the `$( )` that puts the value in a variable: `X=$(security find-generic-password ... -w | tee /tmp/out.txt)`.
- A command that prints, searches or copies a protected path, and `read_file`, `search_files` or `patch` on one: running `cat` on `~/.hermes/.env` or `~/.hermes/vault/vault.key`, copying a file from the Bitwarden CLI data folder. The protected paths are each profile's and the Hermes home's `.env`, `auth.json` and `vault/`, the Bitwarden CLI data folder, the Aside vault data folders and `~/Library/Keychains/`.
  - Paths are compared without letter case, because on the Mac's default disk `~/.hermes/VAULT/VAULT.KEY` is the same file. Text in `$'...'` quotes is worked out first (`$'\x75'` is `u`), and a character class such as `[[:alpha:]]` counts as any one character.
  - In a protected folder, `find` running a program on each file (`-exec`, `-execdir`, `-ok`, `-okdir`, `-delete`) is blocked. `git` pointed at a protected folder goes through only with the sub-commands that put out no file content: `status`, `rev-parse`, `ls-files`.
- A command that holds one of the read forms above or a protected path inside a form the plugin cannot take apart (`bash -c '...'`, a here-document, `eval`, `xargs`). Any spelling of the protected path counts: `~/`, `~<user>/`, `$HOME`, `${HOME}`, an environment variable (`$HERMES_HOME`), letter case, `.` and `..`, character classes and `*`. Inside such a form, a command that names a folder above a protected path (such as `~/.hermes`) and the protected file by a relative path (a `cd` into `~/.hermes` and then printing `.env` by its bare name) is blocked too, and so is a relative path when the terminal tool's `workdir` is such a folder.
- An `aside`, `browser_exec` or `browser_cdp` call that holds the Aside vault extension's address.

These calls go through, because the value does not come back in the tool result:

```bash
NAME=$(security find-generic-password -s <item> -a <account> -w); other-command "$NAME"
security find-generic-password -s <item> -w | docker login --username <user> --password-stdin example.invalid
export API_KEY="$(security find-generic-password -s <item> -w)" && ./run-job.sh
security find-generic-password -s <item> -w >/dev/null && echo present
ls -la ~/.hermes/vault
grep -c '^NAME=' ~/.hermes/.env
```

- Two settings switch the layers. `intercept_stored_value_reads` turns blocking on and `redact_stored_values` turns masking on. Both are on by default and off only when `false`. Example: `hermes config set plugins.entries.browser-credentials.settings.redact_stored_values false`.
- Blocking is done by the `pre_tool_call` hook, masking by the `transform_terminal_output` and `transform_tool_result` hooks. With `post_tool_call`, the plugin registers four hooks.
- What still goes through is in [What it does not protect against](#what-it-does-not-protect-against). Ordinary commands that are now blocked are in [Troubleshooting](#troubleshooting), under "An ordinary command was blocked with `browser-credentials:`".

## What it does not protect against

Commands that would put a value into a tool result are blocked, and values the plugin knows are masked (see [Keeping stored values away from the agent](#keeping-stored-values-away-from-the-agent)). The following are not.

- Other programs running as the same macOS user can read the Keychain, `.env` and an unlocked vault. This plugin sees only the Hermes agent's tool calls.
- A script file the agent wrote that reads a value and prints it is not stopped. The plugin reads only the command text, not the script file. The value is masked only when the plugin already knows it.
- A value printed in a changed form (base64, reversed, split into characters, hex) is not masked: masking finds only the same characters. Sending the value straight to `base64` or `rev` within one terminal command is blocked, but putting the value in a variable in one call and changing it in the next (`echo "$PW" | base64`, `echo "$PW" | rev`) is not.
- Values of 5 characters or fewer are not masked. Values of 6 or 7 characters are masked only when the characters around them are not letters, digits or `_`, so such a value inside a word (`abc<value>def`) is not masked. Values of 8 characters or more are masked anywhere.
- With the passing form `export API_KEY="$(security find-generic-password ... -w)" && ./run-job.sh` above, Hermes's core terminal tool writes the variables that shell exported to a shell state file (`$TMPDIR/hermes-snap-*.sh`, mode 0600), so the value stays in that file in plain text. The core writes that file to carry the shell state to the next terminal call; the plugin does not write it.
- Values in stores whose values the plugin does not know are not masked: Aside vault values, Bitwarden values while Hermes does not hold the vault unlocked, the value of a Keychain read with a variable in its arguments, and values not read again since the gateway restarted.
- If the masking hook runs past its time or fails, Hermes passes the result on unmasked. If another plugin returns text first from the same hook (`transform_tool_result`), this plugin's masking is not used.
- Asking Aside's own agent (`aside "<a request in words>"`) to read a vault value is not stopped: a request in words cannot be judged.
- A screen capture that shows a masked password field is deliberately not blocked.
- The plugin judges only the command text before it runs. So forms that follow the three principles below go through, and the value comes back in the tool result as it is or in a changed form.
  1. The read word or the path is made while the command runs. Examples: `W=-w; security find-generic-password -s <item> $W`, `C=find-generic; D=-password; security $C$D -s <item> -w`, `G=get; bw $G password <id>`, `cat $(echo $HERMES_HOME/va)ult/vault.key`, a read command joined with `printf` and handed to `eval` or `security -i` (`printf 'find-generic-%s -s <item> -w\n' password | security -i`), a path or command joined from pieces inside `python3 -c` or `execute_code` code.
  2. The command starts from a folder above a protected folder and walks into it. Examples: `find ~/.hermes -name vault.key -exec cat {} \;`, `tar -cf - -C ~/.hermes vault | tar -xOf -`, a `grep -r` or `search_files` that starts from the folder above the Bitwarden CLI data folder. A program that takes a protected path on standard input and opens it itself (`echo <protected path> | cpio -o`) is the same.
  3. A value held in a variable is changed and then printed. When the value passes once through a program that is not a printing program, or through a file, the judge cannot follow it. Examples: `X=$(security find-generic-password ... -w); basename "$X" | rev`, `export X=...; printenv X | base64`, `source ~/.hermes/.env; echo "$<NAME>" | rev`, `security find-generic-password ... -w | cp /dev/stdin <file>; xxd -p <file>`.
- To close these forms too, take the terminal and code execution tools away from that profile, or run Hermes as a macOS user other than the one that owns the stores. Blocking more command text cannot stop a command that is built while it runs.
- Reading a protected file by a relative path after a `cd` into its folder in an earlier call (`cat` on a relative `.env`) goes through. Values in that `.env` that the masking rule above covers are still masked.
- `find <protected folder> | while read f; do cat "$f"; done` goes through.
- A code field with no structural hint (only label text, with no `autocomplete` or name that says it is a code field) is read as a username field by `browser_credentials_login`. Calling `browser_credentials_login` again on that screen can put the username into the code field and submit it. On that screen call `browser_credentials_enter_code` instead (see "When a login asks for a second factor" above).

- Any device that can connect to the input page (see [Who can open a link](#who-can-open-a-link)), or anyone on the internet with Funnel, can open the link first if it has the address, within the open limit. Whoever opens it first cannot see values already saved, but can enter a value of their choosing and have it saved. If you then open the link, you get "이미 열린 링크입니다" (this link was already opened). If you see that without having opened it, ask for a new link and enter the value again.
- Programs running inside the Hermes computer can reach the input page server directly, without going through Tailscale Serve.
- The link button is visible to everyone in that Slack conversation.
- The answer of `!browser-credentials list` is also visible to everyone in that Slack conversation. It shows the sites with saved logins, the first two characters of each username, and the `.env` variable names and Keychain item names of the conversation's profile. Send the command only in a conversation where that is acceptable.
- A `!browser-credentials list` sent while the agent is in the middle of a turn may, if the gateway is set to `steer`, reach the agent as plain text instead of running as a command. Even then the agent can get the list only through the tool `browser_credentials_inventory`, with the same masking. A command sent while the conversation is idle never goes through the model.
- While the Aside app is not running, the list opens the Aside vault index as a file that does not change (SQLite `immutable`), so that it makes no empty side files in the vault folder. If the app starts and writes to the index right after the plugin checked that no side file exists and before it reads, that one list can leave out the item just written or say "확인하지 못했습니다" (could not check). Listing again gives the right count.
- If the computer running Hermes itself is compromised, nothing is protected, because that computer decrypts and saves the values.
- A saved `.env` is a plain text file. The plugin writes it with permissions that let only the owner read and write it, but programs running as the same user on that computer can read the values.
- The vault encrypts all saved items (site address, username, password, authenticator setup key) into one file. In the default setup, the key that decrypts that file is the `vault.key` file in the same folder, so programs running as the same user on this computer can use that key to decrypt and read the vault.
- While a keychain file is unlocked, any program running as the same macOS user can read its items with `security find-generic-password ... -w <keychain file>` without being asked. If Hermes's terminal tool runs that command as it is, the plugin blocks it, but a form that keeps the value in a variable and passes it to another program goes through. A locked file cannot be read this way. Allow-list items in the default keychain can be read the same way while that keychain is unlocked.
- The Keychain cannot tell Hermes profiles apart, because every profile runs as the same macOS user. While profile A's keychain file is unlocked, profile B can read it too. The Keychain's per-item list of allowed programs does not help, because every profile is the same program. After you change the password, the plugin no longer unlocks the file by itself, so once the file locks it stays locked until you unlock it yourself.
- A locked keychain does not hide its item names (`service` and `account`). Any program running as the same macOS user can read the item names of a locked keychain with `security dump-keychain <keychain file>`, though not the values. Listing what is saved counts the keychains this way, without opening them.
- If several people use one Hermes computer, do not give the terminal tool or code execution tools to the profiles other people use. Such a profile then reaches the Keychain only through the plugin's tools, and the plugin unlocks only the keychain file of the profile that made the request. To separate people fully, give each person their own macOS user account.
- An agent that can use the terminal tool can use a Keychain item's value through a variable with the `security` command, and overwrite the item. The same agent can also edit `keychain_items` in the configuration file itself. What the allow list stops is only the agent passing another item's name to this plugin's tool, for example after being misled by text on a web page.
- When you save to an existing Keychain item, its old value cannot be recovered. The plugin keeps no copy of it.
- `browser_credentials_login` marks a one-time code field that has no `autocomplete="one-time-code"` with that mark before it asks Hermes to enter the code, so Hermes recognises it. A field counts as a code field when it is a text input that is not a phone field and meets one of four conditions: `inputmode="numeric"` with a length limit of 4 to 8 characters, a `pattern` that takes digits only, one of 4 or more one-character fields under the same parent, or a `name` or `id` holding the word `otp`, `totp`, `mfa`, `2fa`, `passcode` or `verification`. Label text is not read, so a field labelled only in Korean is marked too when it meets a condition. This was checked on the plugin's test pages, not on real sites. Hermes does not recognise a field that meets none of these conditions (for example the "일회용 번호" (one-time number) field of the Korean portal Naver, labelled only in Korean). The agent then calls `browser_credentials_enter_code`, which numbers the empty fields on the page to settle the code field (see "When a login asks for a second factor" above). The agent does not ask for the code in chat and does not stop the login. Separately, some sites offer other ways to log in, such as logging in with a one-time number or a QR code instead of a password; the description of this plugin's login request tool always tells the agent to use the username-and-password way on such sites. The plugin does not look at the login page to decide which way to log in.
- `browser_credentials_login` does not empty the page's fields, on any end. On a site that stays on the same page after the submit (a wrong password, a password expiry box, a captcha), the password is still in the page's password field while the agent reads and answers that screen with its browser tools. Programs and scripts on that page can read the field as they can during any login; the tool itself never reads the value back and returns none. The agent's own browser tools can read that field as well while it is filled. Hermes and this plugin hide the value in a tool result only when the result contains it exactly as stored. So a script run with the browser tools that reads that field's value backwards gets the value back reversed. This is a limit of the plugin, not something Hermes closes.
- While a Bitwarden vault is unlocked, that is until 30 minutes after the unlock or after Hermes last read from it, whichever is later, every conversation of that profile in the running Hermes process can take any item out of that Bitwarden account (see [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault)).
- The Bitwarden CLI (`bw`) takes values through environment variables. So while `bw login --apikey` runs, the two values of the personal API key (`BW_CLIENTID`, `BW_CLIENTSECRET`) are in that `bw` process's environment, and while `bw unlock` runs, the master password is. Programs running as the same macOS user can see that process's environment during that time (for example with `ps -E`). The command arguments hold no value. The Bitwarden CLI offers no other way, so this plugin cannot prevent it. The Hermes core passes the value to `bw unlock` the same way. Saving a login to Bitwarden is different: the plugin passes the item to save (password included) only on `bw`'s standard input, never in a command argument or an environment variable. During that save the `bw` process's environment holds only the session key (`BW_SESSION`).
- If the setting `aside_password_keychain_item` is set, the agent can unlock the Aside vault without asking anyone, because the plugin reads the Aside password from the Keychain by itself.
- Opening Aside's vault screen makes Aside write the passwords shown on that screen into files of its browser cache (`~/Library/Caches/Aside/<browser profile folder>/Cache/Cache_Data/`) in plain text. The plugin opens that screen to check, unlock and save. Right after each of its own actions, it deletes the cache files that action made.
- Until they are deleted, those files are on the disk. In the measurements (the cache folder checked every 0.2 seconds), a newly entered value was visible for 1.9 to 2.6 seconds from the moment the save statement (one command the plugin sends to Aside; its limit is 45 seconds, and it runs inside the Aside vault save's 120-second limit) typed it (3 additions, 3 changes). When a login is changed, the item's old password was visible for about 17 seconds (3 changes, 17.1 to 17.3 seconds), from the moment the statement opened the vault list until the statement ended and the files were cleaned up. That value is for a login with one item that has the same username. With more such items the old password stays visible longer: with two it was visible for 30.4 seconds (1 change). The plugin cleans up right after the save statement ends, so the upper bound in the code is the save statement's limit of 45 seconds plus the clean-up time (a little over 1 second). Files that Aside writes after the statement was cut off are deleted by a second clean-up after the audit-log wait (up to 30 seconds). The plugin only deletes the files; it does not overwrite the disk blocks they used, so it cannot guarantee that the data is gone from the disk.
- The same cache also holds passwords of items the plugin does not change, while the save statement runs. When the statement opens the vault list, Aside also shows another item, and that item's password goes into the cache too. In the measurements the password of one such item, which was neither a candidate nor the item being changed, was visible for 17.4 to 23.0 seconds (2 additions, 1 refusal).
- To read the site address of an item with the same username, the plugin opens that item, and that item's password also goes into the cache. That item can belong to another site. In the measurements its password was visible for 4.9 to 12.3 seconds (3 times).
- All of these values were deleted when the statement ended. Every time measured is within the upper bound above (the save statement's limit of 45 seconds plus a little over 1 second of clean-up).
- The plugin does not delete cache files that Aside writes at other times, for example while it fills logins by itself, nor cache files that existed before the plugin's action started.
- To check for an existing login, the plugin types the site's host name into the search box of Aside's vault screen. That host name stays in Aside's browsing history. The password and the username are never typed there.
- If the plugin finds the value it saved in a file of Aside's `Sessions` folder, it does not delete that file, because the browser is using it. The result then says "Aside 브라우저의 세션 파일에 이번에 넣은 값이 남아 있을 수 있습니다." (the value you entered may remain in a session file of the Aside browser).
- The places of each login, approval, `owners` and `enabled_stores` stop mistakes and an agent misled by instructions planted in a web page. They do not stop a program running as the same macOS user, such as the agent's terminal tool: it can edit the scope file (`secure-input/login-scopes.json`), the plugin's settings in the configuration file and the audit log, read the stores as described above, and read the cookie files named in `session_files`. If the agent has the terminal tool, these settings are only as strong as your trust in that agent.
- The usage log records only uses that go through this plugin or Hermes's own `browser_vault`. The Aside browser's own autofill, a script reading the Keychain or a vault directly, and a person typing in a browser leave no `login_use` line.
- The approval button can be pressed by anyone who has joined the conversation, unless Hermes's setting `approvals.approvers` is narrowed (see [Where a saved login may be used, and approval](#where-a-saved-login-may-be-used-and-approval)).
- `logout` removes only the cookies that match the site. A login provider on another domain keeps its own cookies (see [Remaining sessions and logout](#remaining-sessions-and-logout)).
- Sending the Slack button message relies on an internal part of the Hermes gateway. If Hermes changes and that part disappears, a plain text message containing the link address is sent instead of the button. The value still does not go to Slack.

## Finding and deleting saved values

To see what is saved and where, start with the list in [Listing what is saved](#listing-what-is-saved): `!browser-credentials list`, or `!browser-credentials list --site example.com` for one site. It shows, per store, the sites, variables and Keychain items of the conversation's profile, and the number of leftover temporary Keychain items. The copies record and the search command below are for what the list does not show: a locked store, the details of another profile, and where a value was saved in the past.
There is no way to delete from every store at once, and the list deletes nothing. Delete in each store separately.

### The copies record

- Location: `~/.hermes/secure-input/placements.json`, one file for all profiles. The plugin writes it with permissions that let only the owner read and write it.
- What is recorded: for each successful save, where each credential was saved. For `.env`, the profile and variable name; for the vault, the profile, site address and item handle (`item_id`); for the Aside vault, the vault's 8-character id and the site address; for the Keychain, `service` and `account`. The time of saving is recorded too.
- What is not recorded: values and login usernames. Stores where saving failed or where it is unknown whether saving worked are not recorded.
- The file records saves. It does not mean the value is still there. Deleting a value the ways below leaves the record in place.

### How to delete from each store

Delete a variable line from `.env` with the command below (for another profile, `hermes -p <profile> config unset ...`). The other lines stay. Restart the gateway afterwards so the running Hermes forgets the value too.

```bash
hermes config unset EXA_API_KEY
hermes gateway restart
```

Delete a vault login item by its handle, an item name starting with `vault_`, shown as `item_id` in the copies record or in the Handle column of `hermes vault list`. Put it in place of `<handle>` below (for another profile, `hermes -p <profile> vault ...`). Deleting prints "Removed <handle>".

```bash
hermes vault list
hermes vault rm <handle>
```

The plugin has no command that deletes from the Aside vault. Find and delete a login it saved there yourself: in the Aside browser, open the Aside vault, search for the site's host name, open the item with that username and delete it. The copies record tells you which vault account (its 8-character id) and which site address to look for.

Delete a Keychain item by its `service` and `account`. For a plugin-owned item, add the profile's keychain file at the end; for an allow-list item or an item saved by an earlier version (0.1 or 0.2), leave the file out (the Mac's default keychain). This command does not print the value.

```bash
security delete-generic-password -s hermes-secure-input.exa-api-key -a hermes-secure-input ~/Library/Keychains/hermes-default.keychain-db
```

To look by hand, find the Keychain items this plugin made (its own items, and the temporary items in [Leftover temporary Keychain items](#leftover-temporary-keychain-items)) with the command below, while the keychain file is unlocked (to unlock it yourself, run `security unlock-keychain ~/Library/Keychains/hermes-default.keychain-db`, which asks for the keychain password in the terminal). Put the profile's name in place of `default`. It shows only each item's `service` name, never the value. Allow-list items keep their own names and are not found this way; the copies record lists them. To find items saved by an earlier version, run it without the file path.

```bash
security dump-keychain ~/Library/Keychains/hermes-default.keychain-db | grep '"svce"<blob>="hermes-secure-input\.'
```

### Leftover temporary Keychain items

The input page and Slack messages point to this section by its Korean name, "남은 임시 키체인 항목".

When changing a Keychain item that already has a value, the plugin first writes the value you entered to a temporary item, reads it back, and then writes the real item. An item that does not exist yet is written directly, without a temporary item.
A temporary item's `service` starts with `hermes-secure-input.tmp.` and its `account` is `hermes-secure-input`.
The plugin deletes the temporary item when saving ends. But if that deletion fails, or saving is stopped for running past its time limit, a temporary item holding the value you entered may be left behind.
In that case the input page (the save-failure notice, the end screen after it, and the completion screen) and the Slack result message add "임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다." (the value you entered may remain in a temporary Keychain item) and tell you to check and delete it with the commands in this section. The plugin does not delete leftover temporary items later.
The Slack result message at the end of a request and the tool result the agent receives describe what all tries of that request left in the Keychain, not just the last try:

- The temporary-item sentence is added if any try left a temporary item, whatever later tries did.
- The sentences saying that an existing item's old value may have changed, or that an item was newly created, are added if any try did that, unless a later try saved to that same Keychain item. In that case they are left out, because the item now holds the value reported as saved.

`!browser-credentials list` tells you whether temporary items are left. When at least one is left in a keychain it could read, it adds the line "남은 임시 키체인 항목 N개(합계에 넣지 않음): browser-credentials README의 '남은 임시 키체인 항목' 절의 명령으로 확인해 지우세요." (N leftover temporary Keychain items (not in the total): check and delete them with the commands of this section) under the row of this profile's keychain file or of the default keychain. It shows only the number. Use the commands below to see the names and delete the items. The list checks a locked keychain too, reading it without opening it. A keychain it failed to read ("확인하지 못했습니다", could not check) is not checked.

Temporary items of plugin-owned items are in the same profile keychain file. See whether temporary items are left with the command below (put the profile's name in place of `default`; for an allow-list item, leave the file path out). If it prints nothing, none are left.

```bash
security dump-keychain ~/Library/Keychains/hermes-default.keychain-db | grep '"svce"<blob>="hermes-secure-input\.tmp\.'
```

If some are left, delete each by putting the name in quotes from the printed line as `service`. The name below is an example.

```bash
security delete-generic-password -s hermes-secure-input.tmp.0123456789ab -a hermes-secure-input ~/Library/Keychains/hermes-default.keychain-db
```

## Audit log

Every time something happens to a request (made, opened, saved and so on), the plugin adds one line to an audit log file.

- Location: `logs/secure-input.jsonl` in the folder of the profile chosen when the request was made (if none was chosen, the profile of the conversation the request came from). For `default` that is `~/.hermes/logs/secure-input.jsonl`; for another profile, `~/.hermes/profiles/<profile name>/logs/secure-input.jsonl`.
- If you choose another profile on the input page, the lines from the save onward are written to the logs of both profiles, with the originally requested profile noted as `requested_profile`.
- The file is created with permissions that let only the owner read and write it.
- What is recorded: time, event type (made, opened, submitted, saving, saved, handed over, expired, cancelled, failed, server cleanup, vault unlock, list), request number, a short identifier standing in for the link address, the requester (agent or user, profile, platform, conversation identifier, the messenger's user ID), purpose text, type, label, profile to save to, the stores selected in advance and the reasons the agent gave, the variable name or site address, the Keychain item name (`service`) and Keychain account name (`account`), and failure reasons. The account name is recorded for allow-list entries too, although it is never sent to Slack or the agent.
- A save line (`saved`) has `detail.stores`, recording per store whether it was saved (`saved`), whether an old value was replaced (`replaced`), and the failure reason (`error`). The Keychain entry in `detail.stores` also records whether an item that existed before was written (`main_touched`), whether a missing item was written and so newly created (`main_created`), and whether a temporary item was left (`tmp_left`). For a partial save, `detail.partial` is `true`.
- The Aside vault entry in `detail.stores` also records whether that save opened the locked vault with the Keychain value (`unlocked_via`: `"keychain"` if it did, otherwise `null`). If the storage process ends without a result (it ran past its limit or died), this field is `null` even if that process opened the vault with the Keychain value, and the audit log then has no record that the vault was opened.
- Every time the unlock tool (`browser_credentials_unlock`) ends with `target` `bitwarden` or `aside`, including when it was started with the commands `bitwarden-unlock` and `aside-unlock`, it writes one vault unlock line (`vault_unlock`) to the log of the conversation's profile. The unlock tool writes no such line for a call whose `target` is neither `bitwarden` nor `aside`. An unlock line's `detail` holds only the target (`target`: `bitwarden` or `aside`), the 8-character Aside vault id (`vault`; `null` for Bitwarden or when it cannot be told), how the vault was opened (`via`: `keychain` if the Keychain value opened it, `link` if the link was used, otherwise `null`), the result word of the tool result (`result`) and the reason (`reason`). The lock tool (`browser_credentials_lock`) writes one line of the same kind for every call whose `target` is `keychain` or `bitwarden`. The lock tool writes no line for a call whose `target` is neither `keychain` nor `bitwarden` (including `aside`; reason `unknown_target`). A lock line's `detail` holds the target (`target`: `keychain` or `bitwarden`), the result word (`result`), the reason (`reason`) and the state after locking (`state_after`); its `vault` and `via` are always `null`. An unlock line's request number is that link request's number if a link was sent; otherwise it is `null`. A lock line's request number is always `null`. Neither line has an identifier standing in for the link address (`null`). Passwords, the vault account's email address and real id, and Keychain item names are not recorded. If the line cannot be written, the tool result does not change.
- Every list (the tool `browser_credentials_inventory` or the command `list`, see [Listing what is saved](#listing-what-is-saved)) writes one list line (`inventory`) to the log of the conversation's profile. A list refused because a store name or site was not right writes one too. A `list` command with an option it does not take writes none. The line's `detail` holds only four fields: how the list was started (`entry`: `tool` or `command`), whether stores or a site were given (`filtered`: `true` or `false`, never the site itself), each store row of the conversation's profile with its name, state and count (`stores`: `store`, `status`, `count`, plus the 8-character `vault` for an Aside vault row; empty for a refused list), and the counts of the other profiles (`other_profiles`: per profile, each store's `count`, and `exists` for the keychain file). Sites, usernames (masked or not), variable names and Keychain item names are not recorded. The line's request number, link identifier, purpose and label are `null`. The requester is the agent for the tool and the user for the command. If the line cannot be written, the result does not change, and the Hermes log gets one warning line.
- A line that ends a request (saved, ended by failure, expired, cancelled) has `detail.keychain_left`, recording what may have been left in the Keychain by this and all earlier tries of the request (`main_touched`, `main_created`, `tmp_left`) and that item's `service`. If none of the three applies, the field is absent. It never contains the Keychain account name. The `keychain_left` in the tool result the agent receives has the same shape.
- Each use of a saved login writes one `login_use` line (see [Who used a saved login](#who-used-a-saved-login)), each change of places or approval one `scope_change` line, and each `logout` one `session_logout` line. These lines hold the site, the masked username, the result and who asked, never a value.
- Never recorded: values or their length, full website login usernames, the link address itself, encryption keys, ciphertext.

## Troubleshooting

Each heading is a symptom; Korean text you see on screen is followed by its translation.

#### The install check does not give the expected result

If `hermes plugins list --user` does not list `browser-credentials`, or `hermes plugins doctor browser-credentials` says "ERROR: Plugin 'browser-credentials' was not found as a path or installed plugin id", check the link: `ls -l ~/.hermes/plugins/` should show a link named exactly `browser-credentials`, with the downloaded folder after the arrow.
If the list shows it as `not enabled`, or `hermes tools list --platform slack` does not list `browser_credentials`, run `hermes plugins enable browser-credentials`.
For another profile, change the link path and `-p` as in [Using it in other profiles](#using-it-in-other-profiles).
For other errors, doctor's `ERROR:` line names the step that failed and the original error (for example `ERROR: Plugin registration failed: No module named ...`). First bring the downloaded folder up to date with `git -C ~/hermes-browser-credentials pull` and run `hermes plugins doctor browser-credentials` again.
If the same error remains, check with `hermes --version` that Hermes is v0.23.3 or newer; v0.23.3 is the version this plugin was tested on (see [Requirements](#requirements)).
If the version is fine and the error remains, run `HERMES_PLUGINS_DEBUG=1 hermes plugins doctor browser-credentials`. This prints an error record starting with `Traceback` above the `ERROR:` line. Its last `File "…", line …` line is the file and line where the error happened, and the line right after it is the original error. Please report those two lines in a GitHub issue.

#### Pressing the button does not open the page, or the page says "Hermes 구동중인 장비에 연결하지 못했습니다" (could not connect to the device running Hermes)

The typing device's Tailscale is off, or the device is in a different tailnet from the Hermes computer. Switch Tailscale on on that device and check it is the same tailnet.
Also check that the Hermes computer is on and that the readiness command in [Requirements](#requirements) shows `"BackendState": "Running"` there.
If your tailnet uses access rules (ACLs), check in the admin console that the typing device may reach the plugin's port (`https_port`, 10000 by default) on the Hermes computer ([Tailscale ACL docs](https://tailscale.com/docs/features/access-control/acls)).
A link whose request has already ended does not open either. That includes a link not opened within the open limit (60 seconds by default); the Slack message then starts with "만료:" (expired). If the page loaded just as the open limit ran out, it shows "열 수 있는 시간이 지났습니다" (the time to open it has passed) and "링크는 만든 뒤 60초 안에 열어야 합니다." (a link must be opened within 60 seconds of being made); once the request has ended, its address is removed from Tailscale Serve, so the browser shows a connection-failure screen or a 404 (not found). Ask for a new link.

#### "이미 열린 링크입니다" (this link was already opened)

The link has already been opened once, perhaps in another window or on another device. If you did not open it, see the first entry of [What it does not protect against](#what-it-does-not-protect-against). Ask for a new link.

#### The agent or the command replies "이미 값이 있어 요청을 만들지 않았습니다: …" (no request was made because a value already exists: …)

A store selected in advance already holds a value, and the request did not allow overwriting. Nothing was changed. To overwrite, add `--overwrite` to the command, or tell the agent that it may overwrite. See [Values that already exist](#values-that-already-exist).

#### A Keychain store fails with `keychain_locked` ("키체인이 잠겨 있고 비밀번호가 바뀌어 스스로 열 수 없음", the keychain is locked and its password was changed, so the plugin cannot unlock it)

The profile's keychain file is locked and its password is no longer the first password. Nothing was written. If the request still has another usable store (for an API key, `.env`), the page stays open: unlock the keychain with `!browser-credentials keychain-unlock`, or ask the agent to unlock it, then send again from the same page, or switch the Keychain store off and send. If the Keychain was the only store the request could use (a Keychain password request), the request ends at once with "저장하지 못했습니다" (could not save); unlock the keychain and ask for a new link. See [The profile keychain and its password](#the-profile-keychain-and-its-password).

#### Under the API key field: "API 키에는 영문, 숫자, 기호, 공백만 넣을 수 있습니다." (API keys may contain only letters, digits, symbols and spaces)

The pasted value contains other characters (for example Korean, full-width characters or an invisible line separator). Copy the key from the service's admin page again and paste it. The page catches this before sending, so it does not count toward the 5 failures.

#### "제출 시간이 지났습니다" (submission time is over) with "값은 링크를 연 뒤 5분 안에 보내야 합니다." (values must be sent within 5 minutes of opening the link; default submit limit)

Nothing was sent within the submit limit (5 minutes by default) after opening. The value went nowhere and the page erased what you typed. The Slack message also changes to a line starting with "만료: 연 뒤 5분 안에 제출되지 않았습니다" (expired: not submitted within 5 minutes of opening). Ask for a new link.

#### "제출 시간이 지났습니다" with "앞서 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다." (the value sent earlier was not saved, and the time ran out without sending again), or the Slack message "만료: 보낸 값은 저장하지 못했고, 다시 보내지 않은 채 제출 시간이 지났습니다"

A value was sent but not saved (the notices "값을 저장하지 못했습니다" (could not save the value), "아무 데도 저장하지 않았습니다" (nothing was saved) or "가려진 값처럼 보여 저장하지 않았습니다" (not saved because it looks masked)), and the submit limit passed without sending again from the same page.
No store was reported as saved. The page erased what was left in the input fields.
If the page or the Slack message carries one of the Keychain sentences — "기존 값이 바뀌었을 수 있습니다" (the existing value may have changed), "새로 만들어졌고 이번에 넣은 값이 들어 있을 수 있습니다" (was newly created and may hold the value you entered), "임시 키체인 항목에 이번에 넣은 값이 남아 있을 수 있습니다" (the value you entered may remain in a temporary Keychain item) — that Keychain item or temporary item may hold this value. If you sent several times from the same page, the sentence may come from an earlier try rather than the last one.
Ask for a new link and save again. Check for and delete temporary items with the commands in [Leftover temporary Keychain items](#leftover-temporary-keychain-items).

#### The Slack message starts with "만료: 저장하는 동안 제출 시간이 지났고 저장하지 못했습니다" (expired: the submission time ran out while saving, and nothing was saved), and the page says "저장했는지 알 수 없습니다" (cannot tell whether it was saved)

The value was sent in time, but saving did not succeed in any selected store, and by the time saving ended the submit limit had passed. The page only says it could not confirm the result, because time was already up when the server answered. The Slack message is right: nothing was saved. If the Slack message carries one of the Keychain sentences above, that Keychain item or temporary item may hold this value. Ask for a new link and save again.

#### The page says "아무 데도 저장하지 않았습니다" (nothing was saved) with a store and a reason

The pre-write check found a selected store that cannot be written right now. Nothing was written, and it does not count as a failure.
If the reason starts with "이 키체인 항목의 접근 허용 목록에 /usr/bin/security가 없어서 Hermes가 이 항목의 값을 바꾸지 않습니다." (Hermes will not change this item because /usr/bin/security is not in its access list), `/usr/bin/security` is missing from that existing item's access list. Items set to "Allow all applications" give this reason too. Check with the check command in [Letting the plugin write to an existing Keychain item](#letting-the-plugin-write-to-an-existing-keychain-item-keychain_items); if it gives `keychain_acl_denied`, ask again under a new name as that section says.
If the reason is "Hermes 구동중인 장비에서 키체인에 접근하지 못했습니다." (the Hermes computer could not reach the Keychain) or "Mac 키체인이 5초 안에 답하지 않았습니다." (the macOS Keychain did not answer within 5 seconds; each `security` command the plugin runs gets 5 seconds), and the item is an allow-list item, check on the Hermes computer that `security default-keychain` prints a path such as `"/Users/<user>/Library/Keychains/login.keychain-db"`. If it does, send again from the same page; if not, the macOS default keychain has to be fixed first (not covered here).
After fixing the cause, send again from the same page. For an API key you can also switch that store off and send.

#### The page title is "일부만 저장했습니다" (only partly saved) and the Slack message starts with "일부만 저장:"

Only some of the selected stores were saved. Values in the saved stores stay. The page and the Slack message show, per store, whether it was saved and why not. How to fill in the rest is in [Saving to several stores](#saving-to-several-stores).

#### The page says "저장했는지 알 수 없습니다" (cannot tell whether it was saved), or the Slack message starts with "저장 여부를 확인하지 못했습니다." (could not confirm whether it was saved)

The page shows "저장했는지 알 수 없습니다" in two situations, and the Slack message tells them apart. If the Slack message starts with "만료: 저장하는 동안 제출 시간이 지났고 저장하지 못했습니다", see the entry above: nothing was saved. If it starts with "저장 여부를 확인하지 못했습니다.", the rest of this entry applies.
The save result could not be confirmed; the value may or may not have been saved. The request ended as failed, so you cannot send again from the same page. Ask for a new link and save again; saving to the same place replaces the value. If the Slack message adds "키체인 항목 `…`의 기존 값이 바뀌었을 수 있습니다." (the existing value of Keychain item `…` may have changed), that item's old value may already be gone.

#### The page says "값을 저장하지 못했습니다" (could not save the value) with a reason for each store

The Hermes computer received the value but could not write it to any selected store. This counts as one of the 5 failures. You can send again from the page.
If the Keychain row says "이 이름의 키체인 항목이 새로 만들어졌고, 이번에 넣은 값이 들어 있을 수 있습니다." (a Keychain item with this name was newly created and may hold the value you entered), the command that writes a missing item succeeded but reading the value back gave something different, so an item with that name now exists in the Keychain. If the write command itself failed, no item is created and this sentence does not appear.
If you send again from the same page and it saves, the item gets the new value. If you switch the Keychain off and save only to another store, the completion screen and the Slack result message repeat the sentence that the item was newly created. If you do not send again, you can delete the item with the Keychain command in [How to delete from each store](#how-to-delete-from-each-store); the plugin does not delete it. After this failure the Slack message stays as it was until the request ends, and then changes to a result line.
If this keeps happening with the vault, check whether the profile already has a vault but has lost only `vault/vault.key` (the `vault` folder is in the profile's folder, for `default` `~/.hermes/vault`). Without `vault.key`, Hermes cannot decrypt the existing vault and refuses to save. If a backup has that profile's `vault/vault.key`, put it back. If not, rename the `vault` folder (for example to `vault.old`) and send again; Hermes then makes a new vault and a new key, and the logins in the old vault have to be entered again.

#### The page says "보내지 못했습니다." (could not send) and "가려진 값처럼 보여 저장하지 않았습니다. 원래 키 전체를 붙여 넣어 주세요." (not saved because it looks masked; paste the whole original key)

The pasted value looks like a masked display such as `***`, `sk-abc...wxyz` or `[REDACTED]`, so Hermes refused to save it (error code `masked_value`). Nothing was written to any store. Copy the whole original key from the service's admin page and send again from the same page. This counts as one of the 5 failures.

#### "시도 횟수를 넘었습니다" (too many attempts)

Sending a value failed 5 times and the request ended. The Slack message changes to a failure line with the reason `too_many_attempts`: for an API key, a login or a Keychain password it starts with "실패: 저장하지 못했습니다" (failed: could not save), and for a one-time code with "실패: 코드를 로그인 페이지로 넘기지 못했습니다" (failed: could not pass the code to the login page).
If a failed try created a Keychain item or wrote to an existing one, the Slack message carries the Keychain sentences above. Check the Slack message for these sentences: it covers all five tries. Ask for a new link.

#### The agent or the command replies "입력 페이지를 띄우지 못했습니다(…)" (could not start the input page (…))

The cause is in the parentheses.

- "tailscale CLI not found": the Tailscale command-line tool was not found. This does not happen if `/Applications/Tailscale.app/Contents/MacOS/Tailscale` exists. If it does not exist and `which tailscale` in a terminal prints a path, put that path in `BROWSER_CREDENTIALS_TAILSCALE_BIN` and restart the gateway, because the gateway process's `PATH` can differ from the terminal's. If `which tailscale` prints nothing either, this computer has no Tailscale command-line tool; install Tailscale with the quickstart in [Requirements](#requirements).
- "tailscale CLI failed to run": the tool the plugin picked could not be started. If you set `BROWSER_CREDENTIALS_TAILSCALE_BIN`, check that a program exists at that path; the plugin uses that path even if nothing is there.
- "MagicDNS off?": switch MagicDNS on.
- "사유 funnel_not_allowed", "사유 funnel_mode_conflict", "사유 funnel_port_in_use": see [Opening links from outside the tailnet (Tailscale Funnel)](#opening-links-from-outside-the-tailnet-tailscale-funnel). For `funnel_mode_conflict`, ask again after the open request ends.
- "사유 port_funnel_on", "사유 port_in_use": the plugin's port is already used by a Funnel this plugin did not switch on, or by a TCP forward. See [The port of the links](#the-port-of-the-links-https_port) and choose another port with `https_port`.
- "serve_add_failed": Tailscale Serve could not publish the address.
  1. Run the Tailscale readiness command in [Requirements](#requirements) and check that this computer's name appears on the line after `"CertDomains"`. If not, enable HTTPS in the admin console's DNS page and ask again.
  2. If the name is there, look at `"BackendState"` in the same output. If it is not `"Running"`, open the Tailscale app on the Hermes computer, log in and ask again.
  3. If it is `"Running"`, run `tailscale serve status`. If that fails, look up the error message in the [Tailscale Serve docs](https://tailscale.com/docs/features/tailscale-serve), fix it and ask again. This README does not cover fixes for individual Tailscale errors.
  4. If that command succeeds but the failure keeps happening, look at Tailscale's error message yourself; the plugin does not write it to the audit log or the Hermes log. Run `tailscale serve --bg --https=10000 --set-path /browser-credentials-test http://127.0.0.1:9/browser-credentials-test` on the Hermes computer to add a test address; the cause of the failure is printed in the terminal. If you set `https_port`, put that port in place of `10000` here and in the removal command below. This test command has the same shape as the one the plugin uses, with only the path and the local port changed. `127.0.0.1:9` is an address with no server behind it; the test only checks whether Serve can add an address. On success it prints "Serve started and running in the background." Afterwards remove the address with `tailscale serve --https=10000 --set-path /browser-credentials-test off` and check that `tailscale serve status` is the same as before the test. If the test command fails, look up its error message in the Tailscale Serve docs, fix it and ask again.
  5. If the test command succeeds but the plugin keeps failing, the `tailscale` in your terminal and the tool the plugin uses may be different programs. The plugin picks the tool in the order given in [Requirements](#requirements) (`BROWSER_CREDENTIALS_TAILSCALE_BIN`, then `/Applications/Tailscale.app/Contents/MacOS/Tailscale`, then `tailscale` from `PATH`). Put the path of the tool picked that way in place of `tailscale` and run the test and removal commands again. The error message printed then is the one the plugin received.

#### "이미 열린 요청이 3개라 새 요청을 만들지 않았습니다" (no new request because 3 requests are already open)

This computer has 3 requests that have not ended. Ask again after an earlier request ends.

#### "프로필을 찾지 못해 요청을 만들지 않았습니다" (no request because the profile was not found)

The folder of the profile given in `--profile` or `target_profile` does not exist. Check profile names with `hermes profile list`.

#### The agent does not know the tool and asks for the password in chat, or Slack says `!browser-credentials` is an unknown command

The plugin is disabled, not installed in that conversation's profile, or the gateway was not restarted. For that profile, check `hermes -p <profile> plugins list --user` and `hermes -p <profile> tools list --platform slack`, and restart the gateway.

#### The agent says `browser_vault` is blocked ("browser-credentials: browser_vault … is blocked here …" or "설정 오류: … `enabled_stores` …")

A message starting with "browser-credentials: browser_vault fill is blocked here for a saved login" is the default block of 0.7.0: the agent should call `browser_credentials_login` (see [Logging in with a saved login](#logging-in-with-a-saved-login)). A message naming `enabled_stores` means that profile's store list leaves out `hermes_vault`, or is wrong. If it says "설정 오류" (setting error), fix the value of `enabled_stores` (see [Limiting the stores a profile uses](#limiting-the-stores-a-profile-uses-enabled_stores)); until then saved logins cannot be used in that profile, scheduled jobs included.

#### A login ends as `refused`, or the conversation gets "… 저장된 로그인을 쓰려는 요청을 막았습니다 …" (blocked a request to use the saved login)

The login may not be used from this conversation or job (`scope`), the approval was declined or not given within 180 seconds (`approval_denied`, `approval_timeout`), or its store is not in `enabled_stores` (`store_disabled`, `config_error`). See the places with `!browser-credentials scope` and the refused attempts with `!browser-credentials log <site>`, then change them as in [Where a saved login may be used, and approval](#where-a-saved-login-may-be-used-and-approval).

#### Slack got a plain text message with the link address instead of a button

The plugin could not send the Slack button message and sent a plain text message instead. The link works the same, and the value does not go to Slack.

#### A Bitwarden or Aside result word

The agent's result, or the command's result line, carries one of these words. Each line says what it means and what to do.

- Bitwarden `needs_api_key`: the Bitwarden CLI has never logged in, and the personal API key is not in this profile's keychain file. No link was sent. Let the agent ask for the two values, as in [Unlocking a Bitwarden vault](#unlocking-a-bitwarden-vault).
- Bitwarden `login_failed`: logging in with the personal API key failed. Check the two key values, and check the server address set with `bw config server`.
- Bitwarden `unlock_failed`: Bitwarden did not accept the master password (reason `bw_rejected`), or the Bitwarden CLI was not logged in (reason `not_logged_in`). For `bw_rejected`, ask for a new link and type the master password again. For `not_logged_in`, ask again: the next call logs in with the personal API key first.
- Bitwarden `bitwarden_locked`: the Bitwarden vault is locked. Before the link, no link was made. At the send, nothing was written to Bitwarden and the request ended at once. The agent calls `browser_credentials_unlock` with `target` `bitwarden` to open the vault, then makes a new request.
- Bitwarden `bw_not_found`: the Bitwarden CLI `bw` was not found on this computer. Install `bw` (see [Requirements](#requirements)), or ask again without the Bitwarden row.
- Bitwarden `bitwarden_backend_off`: the Hermes setting `vault.bitwarden.enabled` turned Bitwarden off. Ask again without the Bitwarden row.
- Bitwarden `exists`, `ambiguous`: these mean the same as the Aside words. The Bitwarden vault has one login item with the same site and username and the request did not allow overwriting, or it has two or more. Nothing was written to Bitwarden.
- Bitwarden `bitwarden_unreachable`, `bw_failed`, `bw_timeout`, `unreadable_result`: `bw sync` failed, a `bw` command failed or ran out of time, or `bw`'s answer could not be read. After `bw_timeout` or `unreadable_result` during a write command, it is not known whether the login was saved; check the Bitwarden vault yourself.
- Aside `vault_locked`: the Aside vault was locked when saving, and the Keychain value of `aside_password_keychain_item` did not open it, or that setting is missing. Nothing was written to the Aside vault. If no other selected store could take the login, the request ended at once. Unlock it (`!browser-credentials aside-unlock`) and ask for a new link.
- Aside `aside_vault_locked` or `aside_vault_state_unknown` (or the reply "Aside 금고가 잠겨 있어 링크를 만들지 않았습니다…"): the check before the link found no open vault account, so no link was made. Unlock it (`!browser-credentials aside-unlock`, or the agent calls `browser_credentials_unlock` with `target` `aside`) and ask again. `aside_busy`: another vault-screen job was still running; ask again a little later.
- Aside `exists`: the chosen vault account already has an item with the same site and username, and the request did not allow overwriting. Nothing was written to the Aside vault. To change that item's password, tell the agent it may overwrite and ask again.
- Aside `ambiguous`: the chosen vault account has two or more items with the same site and username. Nothing was written to the Aside vault. Delete the extra items in the Aside vault and ask again.
- Aside `unknown`: the plugin found no record of this save in the Aside vault in time, so it cannot tell whether the login was saved. Check in the Aside vault yourself.
- Aside `aside_not_running`: the Aside app is not running. Open the Aside app and ask again. The plugin never starts the Aside app.

#### An ordinary command was blocked with `browser-credentials:`

The read guard (see [Keeping stored values away from the agent](#keeping-stored-values-away-from-the-agent)) sometimes blocks a command that prints no value. The blocked command did not run. Change it as below and run it again.

| Blocked command | What to do instead |
|---|---|
| `git commit -m '... security find-generic-password -w ...'` or `echo 'run bw get password x later'`, whose quoted text holds a read command | Put the text in a file and use `git commit -F <file>`. For `echo`, leave that text out. |
| `~/.hermes/.env.example` read with `cat`: a file whose name is a protected file's name with more characters after it | Read it with `read_file`, or set its folder as `workdir` and pass only the bare file name `.env.example` to `cat`. A file such as `.env.bak` can be a copy of the secrets: ask the user before reading it. |
| `cd ~/.hermes && echo vault` | Leave out the `cd`, or do not print a protected file name after it. |
| A here-document (`python3 - <<'EOF'`), `bash -c` or `eval` that names a protected path with `~/` or `$HOME` (for example Python in a here-document that opens `~/.hermes/.env`). Blocked since 0.9.1 | Save that code as a script file and run the file. The plugin does not look inside script files; write the file so it does not print the value. |
| `$PROJECT/.env` read with `cat`, with a variable that is not set where Hermes runs | Write the full path instead of the variable. |
| `git diff --no-index ~/.hermes/.env <other file>`, comparing a protected path | Compare without printing: `shasum <file> <other file>`. |
| A printing program in the middle of the pipe after a read, `security find-generic-password ... -w \| tr -d '\n' \| <program>`, or a stage after the read behind a prefix, `security find-generic-password ... -w \| timeout 5 <program>` | Put the value in a variable first and pass it on: `X=$(security find-generic-password ... -w \| tr -d '\n'); <program> <<< "$X"`. |
| A `git` sub-command other than `status`, `rev-parse` or `ls-files` pointed at a protected folder, such as `git -C ~/.hermes/vault log` | Use only those three sub-commands in a protected folder. |

## Development

Run the tests from the downloaded folder with the Python that comes with Hermes:

```bash
~/.hermes/hermes-agent/.venv/bin/python -m pytest tests -q
```

Running the tests does not open the real keychain files in `~/Library/Keychains`: every test, child processes included, gets its own temporary keychain folder.

Building and testing the input page was checked with Node.js 22 (`node --version` printed `v22.23.1`) and npm 10.9.8; other major versions were not checked. Install Node.js from the [Node.js download page](https://nodejs.org/en/download).
After changing the input page, rebuild it in the `ui/` folder. The build is written to `browser_credentials/static/`; commit that folder along with your change.
Browser tests run with Playwright. The test configuration has two Chromium projects (`chromium-mobile`, `chromium-desktop`) and two WebKit projects. The commands below run only the two Chromium projects. The WebKit projects were not checked, because Playwright WebKit could not handle button clicks on the Mac this plugin was built on.

```bash
cd ui
npm ci
npx playwright install chromium
npm run build
npm run test
npx playwright test --project=chromium-mobile --project=chromium-desktop
```

Two scripts check the path through the real Tailscale Serve and macOS Keychain. Both use only fake values and delete the Keychain items they create.

- `scripts/real_roundtrip_v2.py`: runs six kinds of saves through the real input page server, the save process and `/usr/bin/security`, with a fake Tailscale.
- `scripts/live_tailscale_v2.py`: runs a save through a real Tailscale Serve address. It starts only when nothing is on the plugin's default port (10000); other ports may be in use and are left as they were.

Repository layout:

- `plugin.yaml` and `__init__.py` are what Hermes reads when it loads the plugin.
- `browser_credentials/` holds the agent tools and command registration, the input page server started for each request, Tailscale Serve handling, saving to each store, and the audit log.
- `browser_credentials/static/` is the built input page; its source is in `ui/`.
- `tests/` holds the Python tests; `scripts/` holds the scripts used to check against real Tailscale, macOS Keychain and Slack.
- `docs/` holds the contract between the server and the page (`docs/protocol.md`), notes on how the plugin hooks into Hermes (`docs/integration-notes.md`), and how one-time codes are handled (`docs/otp-code-feasibility.md`).

A Korean version of this README is in [README.ko.md](README.ko.md).

## License

[MIT](LICENSE)
