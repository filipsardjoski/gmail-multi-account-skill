#!/usr/bin/env bash
# Confirm every config dir holds the mailbox its skill claims.
#
# Run after auth, after any re-auth, and any time a skill returns mail that
# looks like it came from the wrong place.

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib.sh
source "$REPO/scripts/lib.sh"
ACCOUNTS_DIR="${GWS_ACCOUNTS_DIR:-$HOME/.gws-accounts}"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"

export GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file

fail=0


printf '%-24s %-32s %-16s %s\n' SLUG EXPECTED SCOPES ACTUAL
printf '%-24s %-32s %-16s %s\n' ------------------------ -------------------------------- ---------------- ------

row() { printf '%-24s %-32s %-16s %s\n' "$@"; }

seen_emails=""

while IFS=$'\t' read -r slug email cal; do
  [[ -z "$slug" ]] && continue
  dir="$ACCOUNTS_DIR/$slug"
  required="$(required_scopes "$cal")"
  want="$(scope_names "$required")"

  if [[ ! -d "$dir" ]]; then
    row "$slug" "$email" "$want" "NO CONFIG DIR"
    fail=1; continue
  fi

  actual="$(GOOGLE_WORKSPACE_CLI_CONFIG_DIR="$dir" \
    gws gmail users getProfile --params '{"userId":"me"}' 2>/dev/null \
    | jq -r '.emailAddress // empty')"

  if [[ -z "$actual" ]]; then
    row "$slug" "$email" "$want" "NOT AUTHORISED"
    fail=1; continue
  fi

  if [[ "$(canon_email "$actual")" != "$(canon_email "$email")" ]]; then
    row "$slug" "$email" "$want" "$actual  <-- MISMATCH"
    fail=1; continue
  fi

  canon="$(canon_email "$actual")"
  case " $seen_emails " in
    *" $canon "*)
      row "$slug" "$email" "$want" "$actual  <-- DUPLICATE"
      fail=1; continue ;;
  esac
  seen_emails="$seen_emails $canon"

  # The mailbox is right; is the grant wide enough? A store authorised before
  # calendar was switched on holds the mailbox and still 403s on every calendar
  # call, which from inside a skill looks like a broken account.
  missing="$(missing_scopes "$required" "$(granted_scopes "$dir")")"
  if [[ -n "$missing" ]]; then
    row "$slug" "$email" "MISSING $(scope_names "$missing")" "$actual  <-- run make auth"
    fail=1; continue
  fi

  if [[ ! -e "$SKILLS_DIR/gmail-$slug" ]]; then
    row "$slug" "$email" "$want" "$actual  (skill not installed)"
    fail=1; continue
  fi

  row "$slug" "$email" "$want" "$actual"
done < <(parse_accounts "$REPO/accounts.yml")

echo
if [[ $fail -eq 0 ]]; then
  echo "All accounts verified."
else
  echo "Problems found. See docs/setup.md." >&2
fi
exit $fail
