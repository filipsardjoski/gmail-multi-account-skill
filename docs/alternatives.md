# Alternatives considered

Written down so a future decision to switch starts from evidence rather than
from scratch. Evaluated August 2026.

## Native Google Workspace connector

Anthropic's own docs state that Claude can only access Gmail, Calendar and Drive
data for the one Google account connected. A second sign-in replaces the first.

Switching means Settings, Connectors, Google, Disconnect, reconnect. Roughly a
minute, and because Gmail, Calendar and Drive share one connection, an inbox
switch also swaps which Drive and Calendar are visible.

Rejected: no way to hold three at once, and the switch is too slow to do
mid-task.

## Consolidating into one inbox

Forward the other two accounts into a hub, add both as Send mail as addresses.
One connection sees everything. No third-party code, nothing to maintain.

Rejected: search gets muddier, and labels or threads living only in the other
accounts stay unreachable. Still the right answer for anyone who does not want
to run local tooling.

## Gmail delegation

Works for Workspace domains you control. Delegated inboxes appear inside the
primary account, so one connection reaches all of them.

Rejected: two of the three accounts are consumer @gmail.com, which delegation
does not cover.

## dmorrill/gmail-mcp-multi

One server, unlimited accounts, account specified per tool call with friendly
aliases. The per-call argument design is safer than most: a wrong alias reaches
nothing rather than the wrong mailbox.

Rejected in favour of gws, which has the same isolation property via config dirs
plus an organisation behind it.

## tszaks/ghub

The most capable of the MCP options. Aggregates reads and searches across all
enabled accounts and merges results with the source account indicated. Built-in
OAuth onboarding through MCP tools. Attachments on send and draft. Label create
and delete.

Rejected, but it is the closest call here. Three reasons:

1. The account is an optional parameter on reads. Omit it and every account is
   hit. That is the exact failure mode this repo exists to avoid.
2. `begin_account_auth` accepts OAuth credentials inline as a tool parameter,
   putting the client secret through the model's context and into conversation
   logs. The `credentials_path` variant avoids this.
3. Requires `gmail.send` in the consent screen, so no read-and-draft-only mode.
   `delete_drafts` permanently deletes.

Repo health at time of writing: 2 stars against 7 forks, 29 commits, single
author. README clone URL and issues link both point at the pre-rename
`gmail-multi-inbox-mcp`. An unexplained `vendor/ocr` directory.

**Worth revisiting if cross-account search becomes important.** It can be run
three times with separate `GMAILMCPCONFIG_DIR` values to get isolation, at the
cost of the aggregation that was its main advantage.

## googleworkspace/cli (chosen)

Apache-2.0, Rust, 30.4k stars, CI, a security policy, credentials encrypted at
rest with AES-256-GCM. Covers all of Workspace, not just Gmail. `--dry-run` on
every command. Structured exit codes. Ships 100+ agent skills of its own.

Known problems, accepted:

- States twice that it is not an officially supported Google product, despite
  living in the `googleworkspace` org
- Under active development, breaking changes expected before v1.0, 117 open
  issues at time of writing. Pin a release rather than tracking main.
- The `--account` flag has a history of failing to resolve against non-default
  accounts, which is why this repo uses config directories instead
- No draft helper, hence `bin/gws-draft`
- Testing-mode scope cap near 25 breaks the `recommended` preset on @gmail.com
  accounts, hence the explicit `--scopes` URL rather than a preset

## Rejected outright

Community multi-account servers with unclear provenance, and any option
requiring mail tokens to live on a hosted box. Three mailboxes including a work
account is too much blast radius for code nobody has read.
