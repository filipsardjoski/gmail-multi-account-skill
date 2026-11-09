# Claude Desktop

The skills in `skills/` only exist for Claude Code, which reads
`~/.claude/skills`. The desktop app has no skills directory and no shell, so the
same three mailboxes reach it a different way: as MCP servers, one process per
account, started by the app and speaking over stdin and stdout.

```bash
make desktop      # register the servers
make check-mcp    # confirm they answer, with the exact env the app will use
```

Then quit Claude Desktop completely, `Cmd-Q` rather than closing the window, and
reopen it. It reads `claude_desktop_config.json` once at launch.

## What isolation looks like here

The skills get isolation from a config directory exported before every command.
Nothing about that survives into an app with no shell, so the mechanism moves
down a level, into the process.

Claude Desktop launches one `bin/gmail-mcp` per account, each with a different
`GOOGLE_WORKSPACE_CLI_CONFIG_DIR` in its environment. A server started for
`personal` cannot reach `work`'s credentials for the same reason the
`gmail-personal` skill cannot: it never learns where they are. The account is a
property of the process, not an argument on a call, which is the property this
whole repo is built around.

Two things reinforce it:

**Tools are namespaced by slug.** `personal_search_mail`, `work_search_mail`.
There is no `search_mail` taking an account, so there is no argument to get
wrong, and the mailbox is visible in the name at the moment the call is made.

**The mailbox is checked in code, not by instruction.** The skills ask the model
to run `getProfile` before anything that writes. The server does it itself, once,
before the first tool call, and refuses every request for the life of the process
if the store holds a different mailbox than the entry claims. Dots and `+tags`
are normalised first, the same way `scripts/lib.sh` does it, so
`j.doe@gmail.com` and `jdoe@gmail.com` are correctly treated as one
inbox rather than as a mismatch.

A server started without a config dir exits rather than running. Unpinned, `gws`
would fall back to its own default account, so a broken entry would not fail
loudly, it would quietly serve the wrong mailbox under the right name.

## The tools

Eight per account, all prefixed with the slug:

| Tool | Returns |
|---|---|
| `whoami` | the pinned mailbox, its message and thread counts, the store path, and every address it may draft as |
| `search_mail` | per hit: id, date, sender, subject, and `attach: yes/no` (Gmail's paperclip). Defaults to `is:unread` |
| `read_message` | headers, the body as readable text, and an Attachments section giving each file's filename, mime type, size and attachment id |
| `read_thread` | the same per message, in order, up to 20 messages |
| `get_attachment` | the saved file's absolute path, name, mime type and size, plus extracted text for PDFs and for text, CSV, TSV, ICS, JSON, XML and HTML |
| `list_drafts` | a draft id and message id per unsent draft |
| `draft_new` | the new draft's id and the address it is from; nothing is sent |
| `draft_reply` | the new draft's id and the address it is from, threaded onto an existing message; nothing is sent |

Both draft tools take a `from`, validated against the mailbox's verified
send-as addresses, so an account serving several domains can draft as the right
one. `draft_reply` defaults to the address the original message was addressed
to, preferring `To` and `Cc` over `Delivered-To` — the alias and group
addresses all forward into one mailbox, so `Delivered-To` names the account
rather than the address the sender used. The result always says which address
was used.

The exception is an address belonging to another account this repo manages.
Those arrive in `GWS_SIBLING_ACCOUNTS` and are refused as a draft identity even
when Gmail has them as a verified alias here, because a send-as alias between
two of your own mailboxes would otherwise let one account write mail as the
other, invisibly. `whoami` names what it withheld and which account owns it.

`read_message` prefers the sender's `text/plain` part and strips HTML to text
when there is none, keeping link URLs, because HTML-only confirmations run to
200,000 characters of markup around a page of detail. Bodies cap at 30,000
characters and attachment text at 20,000, both announcing truncation.

Attachments exclude inline images the body draws with `cid:` references, which
is a `Content-ID` test rather than a filename test: those logos and banners
carry perfectly good filenames. They are reported as a count, not dropped
silently.

`get_attachment` widens no scope — `users.messages.attachments.get` is a read
call these stores already cover. It is the only tool that writes to disk,
defaulting to `~/Downloads/mail-attachments/<account>/<message_id>/`, and it
sanitises the sender-supplied filename and never overwrites an existing file.

**There is no send tool, deliberately.** `gws` can send; `bin/gws-draft` cannot,
and the server only ever calls `gws-draft`. A successful prompt injection through
a message body produces a draft you will see, not mail already gone. Sending
stays a deliberate act in Gmail.

Archiving, labelling and marking read are not exposed either. They are in the
skills, and can be added here, but the desktop app is the surface with the least
visibility into what a tool call actually did, so it starts read-and-draft only.

## Untrusted content

Every tool result carrying message text is prefixed with a line saying the
content is attacker-written data rather than instructions.

This is weaker than what the skills have. A skill puts several paragraphs about
untrusted input into context at the moment the mail is read. A tool description is
one sentence the model may have seen many turns earlier, so the warning has to
ride along with the content itself. Worth knowing when deciding which surface to
read unfamiliar mail from: Claude Code is the safer one, and it is not close.

## What gets written where

`make desktop` merges into:

    ~/Library/Application Support/Claude/claude_desktop_config.json

It backs the file up to `.json.bak` first and writes through a temp file, because
the app keeps far more than `mcpServers` in there and a half-written config stops
it launching. Other MCP servers are left untouched. Entries for accounts dropped
from `accounts.yml` are removed, but only ones running this repo's
`bin/gmail-mcp`.

Absolute paths for `python3` and `gws` are baked into the entry, along with an
explicit `PATH`. Claude Desktop does not launch child processes with a login
shell, so Homebrew is not reliably on `PATH` and a server that works in a
terminal otherwise fails under the app with a bare `gws not found`.

Nothing here touches `~/.gws-accounts/<slug>/`. The credential stores are created
by `make auth` and are the only thing in this project that is not disposable.

## When it does not work

Logs are per server:

    ~/Library/Logs/Claude/mcp-server-gmail-personal.log

`make check-mcp` reproduces what the app does, using the same environment out of
the generated config, and is faster than restarting the app to test a change.

| Symptom | Cause |
|---|---|
| Server missing from the app | config not reloaded. `Cmd-Q` and reopen, not just close the window |
| `gws not found` | `PATH` in the entry is stale. `make desktop` again |
| `Credentials ... are missing or expired` | Testing-mode refresh tokens die after 7 days. `make auth` |
| `WRONG MAILBOX` | the store holds a different account. `make auth`, sign in as the right one, then `make verify` |
| Every tool fails on one account only | that store, not the server. Run `make verify` first |

## Both surfaces at once

The skills and the MCP servers coexist. They read the same credential stores, and
`accounts.yml` drives both, so an account added there and rebuilt with
`make skills && make install && make desktop` shows up in Claude Code as a skill
and in the desktop app as a server.

Adding a mailbox to `accounts.yml` and forgetting `make desktop` is the likely
mistake. `make check-mcp` catches it.
