# Three Gmail skills on top of gws

One `gws` binary, three config directories, three skills. Each skill exports
`GOOGLE_WORKSPACE_CLI_CONFIG_DIR` pointed at its own credential store, so the
account is a property of the environment rather than an argument I can fill in
wrong.

```
~/.gws-accounts/
  personal/            config dir, own credentials + own encryption key
  sacrificial/
  work/
  bin/gws-draft        draft helper, gws has no +draft

~/.claude/skills/
  gmail-personal/SKILL.md
  gmail-sacrificial/SKILL.md
  gmail-work/SKILL.md
```

The directory names are the `slug` field in `accounts.yml`. Change a slug there
and the config dir, the skill name and the store it reads all move together.

Why config dirs and not the `--account` flag: gws does have multi-account
support, but the flag has a history of failing to resolve against non-default
accounts. Config dirs are a plain environment variable with no parsing between
you and the outcome.

## 1. Install gws

```bash
brew install googleworkspace-cli
# or: npm install -g @googleworkspace/cli
# or grab the binary from github.com/googleworkspace/cli/releases

gws --version
```

## 2. Google Cloud, done once for all three

If you have `gcloud` installed, `gws auth setup` automates most of this.
Otherwise, by hand:

1. Create a project, enable the **Gmail API**
2. OAuth consent screen: **External**, add all three addresses as test users
3. Credentials → OAuth client ID → **Desktop app**, download the JSON
4. Set publishing status to **In production**. In Testing, Google expires
   refresh tokens after 7 days and you re-authorise all three every week. In
   production with an unverified app you click through one warning screen per
   account and the tokens stop expiring.

Copy the client JSON into each config dir:

```bash
mkdir -p ~/.gws-accounts/{personal,work,sacrificial}
for a in personal work sacrificial; do
  cp ~/Downloads/client_secret_*.json ~/.gws-accounts/$a/client_secret.json
  chmod 600 ~/.gws-accounts/$a/client_secret.json
done
```

The same OAuth client JSON goes into all three. It identifies the *app*, not the
account. What differs per directory is the credential minted at consent.

## 3. Install the draft helper and the skills

```bash
make skills     # render skills/ from accounts.yml
make install    # symlink skills into ~/.claude/skills, install gws-draft
```

`gws-draft` needs `jq` on your PATH.

By hand, if you would rather not use the Makefile:

```bash
mkdir -p ~/.gws-accounts/bin
install -m 755 bin/gws-draft ~/.gws-accounts/bin/gws-draft

mkdir -p ~/.claude/skills
cp -r skills/gmail-* ~/.claude/skills/
```

## 4. Authorise each account

One at a time, signing in as the matching address each time. This is the one
mistake nothing here can catch: the credential store becomes whatever mailbox
you signed into.

```bash
make auth
```

`scripts/auth.sh` reads `accounts.yml`, announces the expected address before
each browser opens, and clears the store if the wrong mailbox comes back. Prefer
it over a hand-written loop, which cannot check what you signed into.

By hand:

```bash
export GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file

for a in personal work sacrificial; do
  echo "=== now authorising: $a ==="
  GOOGLE_WORKSPACE_CLI_CONFIG_DIR=~/.gws-accounts/$a gws auth login -s gmail
done
```

Keep `-s gmail`. The `recommended` preset requests 85+ scopes and unverified
apps are capped near 25, which fails hardest on @gmail.com accounts. Add
`calendar` or `drive` to the list only if you want those too, and note that
widening scope here widens what a skill can reach.

The file keyring backend matters. With the OS keyring, all three accounts share
one keychain entry and can collide. With `file`, each config dir gets its own
`.encryption_key` next to its own credentials.

Verify:

```bash
make verify
```

That checks each store against the address `accounts.yml` claims for it, and
also catches the case where two stores hold the *same* mailbox, which a
per-account check on its own will not.

By hand:

```bash
for a in personal work sacrificial; do
  GOOGLE_WORKSPACE_CLI_CONFIG_DIR=~/.gws-accounts/$a \
  GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file \
    gws gmail users getProfile --params '{"userId":"me"}' | jq -r .emailAddress
done
```

Three different addresses in slug order. If two match, you signed into the same
account twice. Delete that config dir's contents apart from
`client_secret.json` and redo it.

## 5. The addresses are in accounts.yml

`accounts.yml` is the source of truth. The address in each skill's `description`
line is what triggers the skill, and it is rendered from there. With the shipped
example that gives:

- `gmail-personal` → you@example.com
- `gmail-work` → you@example.org
- `gmail-sacrificial` → you.signups@example.com

To change one, edit `accounts.yml` and run `make skills`. Do not hand-edit
`skills/`, it is regenerated from scratch on every run.

For a Gmail address, either spelling works: `j.doe@gmail.com` and
`jdoe@gmail.com` are one mailbox, and `make auth` and `make verify`
compare the mailbox rather than the string. That matters because the check is
destructive, and the console does not always show the spelling the API
returns. Dots and `+tags` are only collapsed for gmail.com and
googlemail.com; on every other domain they are significant and are kept.

`accounts.yml` is gitignored, as is the `skills/` it produces. Neither is in the
repo, so a fresh clone starts from `accounts.example.yml`.

## What you gain over the Python version

- 30.4k stars, Apache-2.0, CI, a security policy, and an org behind it, instead
  of 400 lines I wrote in one pass
- Credentials encrypted at rest with AES-256-GCM
- `--dry-run` on every command, so a write can be previewed before it runs
- Structured exit codes, 2 means auth specifically
- Calendar, Drive, Docs, Sheets on the same credential store if you widen scope
- `--sanitize` for routing responses through Model Armor to screen for prompt
  injection before they reach the model

## What you give up

- No cross-account search. Three config dirs means three separate queries.
  ghub's aggregation was its one real advantage and this does not have it.
- No draft helper in gws itself, hence the `gws-draft` script
- No attachment support in drafting, gws has `+send --attach` but this saves
  drafts instead
- Bodies come back base64url encoded and need a `jq | base64 -d` pipeline
  rather than arriving as plain text

## Caveats worth knowing

The repo says twice that this is **not an officially supported Google product**,
despite living in the `googleworkspace` org. It also says it is under active
development with breaking changes expected before v1.0, and it currently carries
117 open issues. Pin a release rather than tracking `main`, and re-read the
changelog before upgrading.
