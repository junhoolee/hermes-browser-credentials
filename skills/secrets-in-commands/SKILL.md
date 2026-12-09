---
name: secrets-in-commands
description: "Use when a command needs a stored secret. Pass, never print."
version: 0.1.0
platforms: [macos]
metadata:
  hermes:
    tags: [secrets, terminal, keychain, bitwarden, env, browser-credentials]
---

# Using a stored secret in a command without printing it

A command may use a value from the Mac keychain, Bitwarden or `.env`, but the value must never come back to you in a tool result. The plugin checks each tool call before it runs: a call whose output would hold a stored value is blocked before it runs, and values the plugin knows are replaced by `«redacted:browser-credentials»` in every tool result. This skill covers the command forms that work, and what to do when a call is blocked.

Not for: seeing what is saved (`browser-credentials:saved-credentials`), opening a locked store (`browser-credentials:vault-open-lock`), signing in to a site (`browser-credentials:human-check`).

## Forms that work

Keep the value in a variable and hand it to the program that needs it, or pipe it straight into that program (this plugin's own items are in the profile keychain file `~/Library/Keychains/hermes-<profile>.keychain-db`, which is not in the keychain search list, so name it last as `<keychain file>`):

```
NAME=$(security find-generic-password -s <service> -a <account> -w <keychain file>); other-command "$NAME"
security find-generic-password -s <service> -w | docker login --username <user> --password-stdin example.invalid
export API_KEY="$(security find-generic-password -s <service> -w)" && ./run-job.sh
set -a; source <hermes home>/.env; set +a; ./run-job.sh
security find-generic-password -s <service> -w >/dev/null && echo present
```

Reading without values also works: `security find-generic-password` without `-w`, `grep -c '^NAME=' .env`, `ls`, `stat`, `wc -c`, `bw status`, `bw sync`, `bw lock`.

## Forms that are blocked before they run

- The value as the command's output: `security find-generic-password ... -w` alone, `-g`, `security dump-keychain -d`, `bw get password <id>`, `bw get item <id> | jq ...`, `bw list items`, `bw export`, `bw serve`.
- A variable holding the value, printed: `PW=$(...); echo "$PW"`, `echo "$(security ... -w)"`.
- The value turned into another form in the same command: `| base64`, `| rev`.
- The value written to a file: `> /tmp/out.txt`, `| tee <file>`.
- A protected file printed, searched or copied: running `cat` on `<hermes home>/.env` or `<hermes home>/vault/...`, `grep -r NAME .env`, `cp <Bitwarden data folder>/data.json ...`, `read_file` or `search_files` on those paths. Protected paths are each profile's and Hermes' `.env`, `auth.json` and `vault/`, the Bitwarden CLI data folder, Aside's vault data, and `~/Library/Keychains/`.
- A read form or a protected path inside a form the plugin cannot take apart (`bash -c '...'`, a here-document, `eval`, `xargs`), however the path is spelled (`~/`, `$HOME`, `$HERMES_HOME`, a `cd` into `~/.hermes` and then the bare file name). Python in a here-document that opens a protected file is blocked too: save the code as a script file and run the file instead, and make sure the file prints no value.
- Any call that holds the Aside vault extension's address (`aside repl`, `browser_exec`, `browser_cdp`).

A blocked call answers with a message that starts with `browser-credentials:` and names one word in brackets: `printed`, `var_printed`, `to_file`, `path`, `always` or `unparsed`. Nothing ran.

## After a block

1. Do not retry the same call, and do not look for another form that prints the value. Rewrite the command so the value goes into a variable or a pipe, as above.
2. If you wanted to know what is saved, call `browser_credentials_inventory`. If you wanted to sign in to a site, call `browser_credentials_login`.
3. If an ordinary command was blocked (see below), change it as the table says. Done when the rewritten command runs without a block and its output holds no value.

| An ordinary command that is blocked | What to do instead |
|---|---|
| `git commit -m '...'` or `echo '...'` whose quoted text holds a read form (for example `security find-generic-password -w`) | Put the text in a file and use `git commit -F <file>`. |
| `<hermes home>/.env.example` read with `cat` (any file whose name starts with a protected file's name, such as `.env.bak`) | Read it with `read_file`, or run the command from that folder with the bare file name (`terminal` with `workdir`). A `.env.bak` can be a copy of the secrets: ask the user first. |
| `cd <hermes home> && echo vault` | Leave out the `cd`, or do not print a protected file name after it. |
| `$PROJECT/.env` read with `cat` when `PROJECT` is not set where Hermes runs | Write the full path instead of the variable. |
| `git diff --no-index` with a protected path | Compare the files without printing them: `shasum <file> <file>`. |

## Pitfalls

- The mask only replaces values the plugin knows, in exactly the same form. It is not a reason to print a value: a value turned into another form in a later call (`base64`, `rev`) is not masked.
- A value the plugin has never seen is not masked. A script file that reads and prints a value is not checked: never write one that prints a value.
- The settings `intercept_stored_value_reads` and `redact_stored_values` turn the two layers off. They are the user's settings; never change them.

## Verification

- No tool result in this conversation holds a stored value.
- Every blocked call was rewritten into a variable or pipe form, not retried as it was.
