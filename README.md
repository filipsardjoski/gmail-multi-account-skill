# gmail-multi-account-skill

One Claude skill per Gmail account, so you name the mailbox instead of passing
it as an argument something could get wrong.

You define the accounts. With the shipped `accounts.example.yml` you get:

```
gmail-personal      you@example.com
gmail-work          you@example.org
gmail-sacrificial   you.signups@example.com
```

Three is just the example. One entry in `accounts.yml` is one skill.

Built on [gws](https://github.com/googleworkspace/cli), one binary pointed at a
separate config directory per account.

## The problem

Claude's built-in Google Workspace connector holds one Google account at a time.
Connecting a second replaces the first, and since Gmail, Calendar and Drive
share one connection, switching inboxes also swaps which Drive and Calendar are
visible.

The obvious fix is a multi-account MCP server. Most take the account as a
parameter on every tool call, and several default to aggregating across all
accounts when the parameter is omitted. That trades one problem for a worse one:
a wrong string sends mail from the wrong address.

## The approach

Each skill exports `GOOGLE_WORKSPACE_CLI_CONFIG_DIR` pointed at its own
credential store before any command runs. The account is a property of the
environment, not an argument. `gmail-work` cannot reach `gmail-personal`'s
credentials, because it never learns where they are.

```
~/.gws-accounts/
  personal/            client_secret.json, encrypted credentials, own key
  work/
  sacrificial/
  bin/gws-draft
```

The directory names are the `slug` field in `accounts.yml`.

The cost is no cross-account search. N stores means N queries. If
searching them all at once matters more than isolation, this is the wrong
design and you want an aggregating MCP server instead. See
[docs/alternatives.md](docs/alternatives.md).

## Setup

```bash
git clone <this-repo> ~/Developer/gmail-multi-account-skill
cd ~/Developer/gmail-multi-account-skill

brew install googleworkspace-cli jq

cp accounts.example.yml accounts.yml
$EDITOR accounts.yml   # your slugs and addresses. Gitignored, stays local.

make skills     # render skills/ from accounts.yml
make install    # symlink into ~/.claude/skills
make auth       # authorise each account, one at a time
make verify     # confirm each store holds the mailbox it claims
```

Before `make auth` you need a Google Cloud project with an OAuth client, and,
if you are setting up more than one mailbox, an IAM grant so the other accounts
may use that project. Both are in [docs/setup.md](docs/setup.md), along with
what publishing status actually costs you. Read it first: the second account
will authorise and then fail without that grant, and the error does not say
why.

## Adding another account

Edit `accounts.yml`, then:

```bash
make skills && make install && make auth
```

`skills/` is generated. Do not hand-edit it, `make skills` overwrites it. Change
`templates/skill.md.tmpl` to alter every skill at once.

Slugs allow lowercase letters, digits and single hyphens only. The generator
rejects anything else, because Claude's skill loader rejects dots and
underscores in skill names.

## Layout

```
accounts.example.yml       committed template, copy it to accounts.yml
accounts.yml               your mailboxes, one entry each. Gitignored.
templates/skill.md.tmpl    the skill body, shared by all accounts
scripts/gen-skills.py      renders skills/ from the two above
scripts/install.sh         symlinks skills, installs gws-draft
scripts/auth.sh            guided per-account OAuth with verification
scripts/verify.sh          checks every store against its claimed mailbox
bin/gws-draft              saves drafts, since gws has send but no draft
skills/                    generated, gitignored. Rebuild with `make skills`.
alternatives/python-cli/   standalone Python implementation, no gws needed
docs/                      setup, security, and why not the other options
```

## What is yours and what is shared

Anything naming a real mailbox stays out of the repo. Committed files carry an
`.example` suffix; the real one sits beside it and is gitignored.

| Committed | Yours, gitignored | How it appears |
|---|---|---|
| `accounts.example.yml` | `accounts.yml` | `cp accounts.example.yml accounts.yml` |
| — | `skills/` | `make skills` |
| — | `~/.gws-accounts/<slug>/` | `make auth` |

A fresh clone has none of the right-hand column, and that is the point: cloning
this gets you the machinery, never anyone's mail or credentials.

Credentials never enter the working tree at all. They live in
`~/.gws-accounts/<slug>/`, encrypted at rest, one store per account.
`.gitignore` also blocks `client_secret*.json`, `credentials.json`,
`token.json`, `.encryption_key` and `.env` as a second line of defence. If one
of those ever shows up in `git status`, something copied a credential into the
tree, and the fix is to find out what rather than to add an exception.

**You bring your own OAuth client.** This repo ships no credentials and no
shared Google Cloud project. Each user creates their own, so nobody's mail
passes through anyone else's project, and there is no shared quota, no shared
consent screen and no user cap to run into. It is more setup than a hosted
service would be, and it is the reason this can be published at all.

## Design notes

**Drafts, not sends.** gws ships `+send`, `+reply`, `+reply-all` and `+forward`,
all of which put mail on the wire. The skills use `bin/gws-draft` instead, which
writes to `users.drafts.create`. Sending is a separate explicit command.

**File keyring backend.** `GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file` gives each
config dir its own `.encryption_key`. With the OS keyring the three accounts
share one entry and can collide.

**Narrow scopes, requested by URL.** `make auth` passes
`https://www.googleapis.com/auth/gmail.modify` to `--scopes`. It deliberately
avoids `-s gmail`: that flag filters an interactive picker rather than selecting
scopes, and the picker opens with **Cloud Platform pre-selected**, so anyone who
presses enter grants broad Cloud access alongside Gmail. Passing scope URLs
means a keystroke cannot widen what was granted. `gmail.modify` covers read,
search, compose, draft and label, and cannot permanently delete.

**Email is untrusted input.** Message bodies are attacker-controlled. Each skill
says so explicitly. See [docs/security.md](docs/security.md).

## Next steps

**Packaging as a Claude Code plugin.** Today this is a clone-and-run repo. A
plugin would make it `/plugin install`-able, but it cannot simply ship the
mailbox skills: those are generated from your `accounts.yml` and name your
addresses. What a plugin can ship is the setup skill that walks you through
producing them, with `make skills` still doing the generation locally. Not built
yet.

**Cross-account search** is not planned. It is the thing this design gives up on
purpose, and adding it would mean one process holding every credential at once.
See [docs/alternatives.md](docs/alternatives.md).

## Fallback

`alternatives/python-cli/` is a standalone implementation with no gws
dependency. gws is under active development and warns of breaking changes before
v1.0, so this exists in case an upgrade breaks the main path.

## License

MIT
