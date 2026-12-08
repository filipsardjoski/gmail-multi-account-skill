# Three Gmail skills on top of gws

One `gws` binary, one config directory per account, one skill per account. Each skill exports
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

## 2. Google Cloud, done once for every account

If you have `gcloud` installed, `gws auth setup` automates the project and
client. It cannot set publishing status, which is console only.

By hand, in the [Google Auth Platform](https://console.cloud.google.com/auth/overview)
console, signed in as the account that should own the project:

1. Create a project and enable the **Gmail API**.
2. **Branding**: app name, user support email, developer contact email. Leave
   the app logo empty; uploading one forces the app into verification.
3. **Audience**: user type **External**.
4. **Clients** → Create client → **Desktop app** → download the JSON.
5. **Data access**: leave the scope list empty. `gws` requests scopes at login.
   Declaring Gmail's restricted scopes here starts a verification requirement
   you do not need in order to reach your own mailboxes.

Then choose a publishing status. This is the one decision here with a real cost
either way, and it is worth reading both before picking.

### Testing

Add each address under **Audience → Test users**. They can authorise straight
away. The app stays unverified, so consent shows a warning screen you click
through once per account.

The cost: for apps in Testing that use restricted scopes, and Gmail's are
restricted, Google expires refresh tokens after **seven days**. You re-run
`make auth` weekly. It is guided and takes under a minute, but it does not stop.

### In production

Refresh tokens stop expiring. Getting there is not a toggle. **Publish app**
stays greyed out until the consent screen is complete, and for an External app
that means an **Authorized domain** you have proven you own, plus a live
**application home page** and **privacy policy** at real URLs on that domain.
A domain, verified in Search Console, and two pages that actually resolve.

If you already have a domain, it is an hour of work once. If you do not,
Testing plus weekly re-auth is the honest answer. Nothing else in this repo
changes: `make auth` and `make verify` behave identically under either status,
and neither reads the publishing status.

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

## 4. Let the other accounts use the project

Skip this only if you are setting up a single mailbox, and that mailbox owns the
Cloud project.

gws sends the OAuth client's `project_id` as the quota project on every API
call. Google then requires the calling account to hold
`serviceusage.services.use` on that project. The account that created the
project has it implicitly. Every other account does not, so it authorises
successfully and the very next call fails:

```
error[api]: Caller does not have required permission to use project <project>.
Grant the caller the roles/serviceusage.serviceUsageConsumer role...
```

This is easy to misread, because consent worked and only one of your accounts
is broken. It is not a problem with that mailbox.

Signed in as the account that **owns the project**, at
`https://console.cloud.google.com/iam-admin/iam?project=<your-project>`:

1. **Grant access**
2. **New principals**: every address in `accounts.yml` except the project owner
3. **Role**: filter for `Service Usage` and pick **Service Usage Consumer**
4. Save, and allow a few minutes to propagate

Do this as the project owner, not as the account being granted. An account that
is not yet a principal cannot open the project's IAM page at all, which sends
you round in a circle.

The role permits using this project's enabled APIs and quota. It grants no
access to mail and no path from one credential store to another, so it does not
weaken the isolation the rest of this repo is built on.

`make auth` detects this error, names the account and project, prints the grant
needed, and carries on to the next account rather than aborting.

## 5. Authorise each account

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
  GOOGLE_WORKSPACE_CLI_CONFIG_DIR=~/.gws-accounts/$a \\
    gws auth login --scopes https://www.googleapis.com/auth/gmail.modify
done
```

Pass scope URLs explicitly, not `-s gmail`. `-s` only filters an interactive
picker, and that picker opens with **Cloud Platform pre-selected**, so anyone
who presses enter grants `cloud-platform` alongside Gmail. That is broad access
to the Cloud project, and nothing here needs it. `--scopes` skips the picker.

`gmail.modify` covers read, search, compose, draft and label, and deliberately
cannot permanently delete. Widening this widens what every skill on that account
can reach, so add `calendar` or `drive` only if you actually want them.

### Calendar

Per account, in `accounts.yml`:

```yaml
  - slug: work
    email: you@example.org
    role: Work account, Google Workspace
    hint: colleagues, customers, support, partners
    calendar: true
```

Then `make skills && make install && make auth`. That account is asked for
`gmail.modify` plus `https://www.googleapis.com/auth/calendar.readonly` and
`https://www.googleapis.com/auth/calendar.events`. The consent screen appears
again for that account only, listing all three. Leave every
box ticked: a scope you untick is reported as `PARTIAL` and the run does not
count it as done.

The grant reads everything and writes events: create, patch and delete.
It cannot share a calendar, change its access list or delete it, which would
need the full `calendar` scope. Writes default to `sendUpdates: none`, so no
invitation mail goes out unless asked for.

The Google Calendar API must be enabled on the Cloud project that owns your
OAuth client, or every calendar call fails with "API not enabled":
https://console.cloud.google.com/apis/library/calendar-json.googleapis.com

`make auth` compares the store's grant with the manifest on every run, so
switching the flag on later is one `make auth`, not a `gws auth logout` and a
fresh login. Switching it off does not shrink an existing grant; run
`gws auth logout` on that store and `make auth` again if that matters.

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

## 6. The addresses are in accounts.yml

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
- Calendar on the same credential store, read plus event writes, with `calendar: true`;
  Drive, Docs, Sheets the same way if you widen the scope list yourself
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
