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

## Claude Desktop

The steps above cover Claude Code, which loads skills from `~/.claude/skills`.
The desktop app has no skills directory, so the same mailboxes reach it as MCP
servers instead, one process per account:

```bash
make desktop      # register one server per account
make check-mcp    # confirm each answers, with the env the app will use
```

Then quit Claude Desktop with `Cmd-Q` and reopen it. Isolation works the same
way, one config dir per process rather than per skill, and tools are namespaced
by slug (`personal_search_mail`, `work_search_mail`) so the account is still
never an argument. Read and draft only, no send tool. See
[docs/desktop.md](docs/desktop.md).

Each account exposes the same tools, and each description states what it
returns:

| tool | returns |
| --- | --- |
| `<slug>_whoami` | the pinned mailbox, its message and thread counts, the store path |
| `<slug>_search_mail` | per hit: id, date, sender, subject, and `attach: yes/no` (Gmail's paperclip) |
| `<slug>_read_message` | headers, the body as readable text, and an Attachments section with each file's filename, mime type, size and attachment id |
| `<slug>_read_thread` | the same per message, in order, up to 20 messages |
| `<slug>_get_attachment` | the saved file's absolute path, name, mime type and size, plus the extracted text for PDFs and for text, CSV, TSV, ICS, JSON, XML and HTML |
| `<slug>_list_drafts` | a draft id and message id per unsent draft |
| `<slug>_draft_new`, `<slug>_draft_reply` | the new draft's id and the address it is from; nothing is ever sent |
| `<slug>_list_events`, `<slug>_get_event`, `<slug>_list_calendars` | read calendar events and calendars, only when the manifest sets `calendar: true` |
| `<slug>_create_event`, `<slug>_update_event`, `<slug>_delete_event` | write events, same condition; no invitation email unless `send_updates` asks for one |

Two things about bodies and attachments are worth knowing, because they are
where mail of this kind is most awkward:

- **HTML-only mail is stripped to text.** `read_message` prefers the sender's
  `text/plain` part and, when there is none, converts the HTML to text with
  link URLs kept. Airline confirmations are the reason: one in the test mailbox
  is 202,000 characters of CSS and nested tables around about 1,700 characters
  of flight detail, and the alternative on offer was a 300-character snippet
  that left the details out. Bodies are capped at 30,000 characters,
  attachment text at 20,000, and both say so when they truncate.
- **Inline images are not listed as attachments.** The parts that carry a
  logo, spacer or banner have real filenames and real attachment ids, so a
  filename test keeps every one of them; what marks them is the `Content-ID`
  the HTML draws with `<img src="cid:...">`. They are counted in the output
  rather than hidden, so "no attachments" and "eight logos were left out" read
  differently.

### Drafting as the right address

A mailbox is not one address. A Workspace account can answer for several
domains at once — a personal address and a shared `contact@` on each, plus
whatever long-form aliases have accumulated — and before this, every draft went
out as whichever address Gmail had marked default, with nothing in the result
saying so. A reply to a sponsor who wrote to the conference domain was signed
by the main one, silently.

So `whoami` now lists the addresses the mailbox may draft as, and both draft
tools take a `from`:

- Validated against `settings.sendAs`, which is the authority on what Google
  will accept, and the source of the display name each address should present
  (`"Events" <contact@events.test>`). An unverified alias is not offered,
  because a draft from one cannot be sent. Rejection lists the valid addresses.
- A bare domain or name resolves when it names exactly one address, so `from:
  "events"` is ambiguous and says which two it means rather than guessing.
- `draft_reply` defaults to the address the message was **addressed** to, so a
  thread a sponsor sent to `contact@events.test` is answered by that address.
  `To` and `Cc` are consulted before `Delivered-To`, and that order matters:
  group and alias addresses all forward into the one mailbox, so `Delivered-To`
  is the underlying account on every message and trusting it reproduces exactly
  the wrong-identity bug this fixes.
- The result always names the address used and why, so a wrong guess is visible
  rather than silent.

One address a mailbox is verified for is still refused: another mailbox managed
by this same repo. Gmail lets an account add any address it can prove it
controls as a verified send-as alias, and people do that between their own
accounts, so one account's credentials end up authorised to write mail under
another's address. Credential isolation does not stop it — that boundary is
about which store a process can read, and this is a different one — and it only
became reachable when drafting gained `from`.

So `gen-desktop.py` passes each server the other accounts' addresses as
`GWS_SIBLING_ACCOUNTS`, and the server drops them: not listed by `whoami`, not
resolvable from `from`, and never chosen as a reply's default. `whoami` says
which address it withheld and which account owns it, rather than omitting it
silently, and the refusal points at the tools that can legitimately draft it.
Matching is canonical, so a dotted respelling of the same Gmail mailbox is
refused too.

This is the one thing a server learns about any account but its own, and it is
a deliberate trade: knowing the sibling addresses is what lets it decline to
impersonate them. No store path and no credential is passed, and the generated
desktop config already names every mailbox in its own entry.

`From` is built by [bin/gws-draft](bin/gws-draft), which encodes only the
display-name phrase per RFC 2047 and strips CR and LF from both parts: a
newline in a header value splices arbitrary headers into the message, and a
`Bcc:` hidden in a display name would add a recipient that never appeared in
the text you reviewed.

This is still draft-only. There is no send tool.

`get_attachment` adds no scope. `users.messages.attachments.get` is a read
call, already covered by the grant these stores hold, and there is still no
tool that sends, deletes or modifies mail. It is the one tool that writes to
disk, under `~/Downloads/mail-attachments/<account>/<message_id>/` by default,
and it sanitises the sender-supplied filename and never overwrites an existing
file.

PDF text extraction is implemented in [bin/mailparts.py](bin/mailparts.py),
stdlib only, for the reason the rest of this repo has no dependencies: a venv
that a GUI-launched child process has to find on `PATH` is a worse problem than
two hundred lines of Flate, object streams and ToUnicode CMaps. Scanned PDFs
have no text layer and are reported as such rather than as empty.

Before `make auth` you need a Google Cloud project with an OAuth client, and,
if you are setting up more than one mailbox, an IAM grant so the other accounts
may use that project. Both are in [docs/setup.md](docs/setup.md), along with
what publishing status actually costs you. Read it first: the second account
will authorise and then fail without that grant, and the error does not say
why.

## Adding another account

Edit `accounts.yml`, then:

```bash
make skills && make install && make auth && make desktop
```

`skills/` is generated. Do not hand-edit it, `make skills` overwrites it. Change
`templates/skill.md.tmpl` to alter every skill at once.

Slugs allow lowercase letters, digits and single hyphens only. The generator
rejects anything else, because Claude's skill loader rejects dots and
underscores in skill names.

## Calendar

Off by default. Set `calendar: true` on an account in `accounts.yml` and that
account's store is authorised for `calendar.readonly` and `calendar.events` as
well. Its skill gains a Calendar section (`+agenda`, `events list`, `events
get`, `events insert`, `events patch`, `events delete`), and its desktop MCP
server gains `list_events`, `get_event`, `list_calendars`, `create_event`,
`update_event` and `delete_event`.

`calendar.events` writes events and nothing else: no sharing, no access
changes, no deleting a calendar. Every write defaults to `sendUpdates: none`,
so an event with attendees lands on the calendar without anyone being emailed;
invitations go out only when the caller asks for them. That keeps the worst an
injected instruction can do to an event on your own calendar, not mail sent in
your name.

`make auth` widens an existing store rather than skipping it: a store that
holds the right mailbox but a narrower grant than the manifest asks for is
re-consented with the full list, and the others are left alone. `make verify`
shows the grant per account and fails on one that is short.

Calendar reaches everything on that account, not just the skill, which is why
it is per account and opt-in.

## Layout

```
accounts.example.yml       committed template, copy it to accounts.yml
accounts.yml               your mailboxes, one entry each. Gitignored.
templates/skill.md.tmpl    the skill body, shared by all accounts
templates/calendar.md.tmpl the Calendar section, added for accounts with calendar: true
scripts/gen-skills.py      renders skills/ from the two above
scripts/install.sh         symlinks skills, installs gws-draft
scripts/auth.sh            guided per-account OAuth with verification
scripts/verify.sh          checks every store against its claimed mailbox
scripts/gen-desktop.py     registers one MCP server per account with Claude Desktop
scripts/check-mcp.py       drives each server the way the desktop app will
bin/gws-draft              saves drafts, since gws has send but no draft
bin/gmail-mcp              one account over MCP stdio, for the desktop app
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
