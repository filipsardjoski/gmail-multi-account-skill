#!/usr/bin/env bash
# Confirm every config dir holds the mailbox its skill claims.
#
# Run after auth, after any re-auth, and any time a skill returns mail that
# looks like it came from the wrong place.

set -uo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACCOUNTS_DIR="${GWS_ACCOUNTS_DIR:-$HOME/.gws-accounts}"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"

export GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file

fail=0

parse() {
  awk '
    /^[[:space:]]*-[[:space:]]*slug:/ { slug=$0; sub(/.*slug:[[:space:]]*/,"",slug) }
    /^[[:space:]]*email:/ { email=$0; sub(/.*email:[[:space:]]*/,"",email);
                            if (slug != "") { print slug "\t" email; slug="" } }
  ' "$REPO/accounts.yml"
}

printf '%-24s %-32s %s\n' SLUG EXPECTED ACTUAL
printf '%-24s %-32s %s\n' ------------------------ -------------------------------- ------

seen_emails=""

while IFS=$'\t' read -r slug email; do
  [[ -z "$slug" ]] && continue
  dir="$ACCOUNTS_DIR/$slug"

  if [[ ! -d "$dir" ]]; then
    printf '%-24s %-32s %s\n' "$slug" "$email" "NO CONFIG DIR"
    fail=1; continue
  fi

  actual="$(GOOGLE_WORKSPACE_CLI_CONFIG_DIR="$dir" \
    gws gmail users getProfile --params '{"userId":"me"}' 2>/dev/null \
    | jq -r '.emailAddress // empty')"

  if [[ -z "$actual" ]]; then
    printf '%-24s %-32s %s\n' "$slug" "$email" "NOT AUTHORISED"
    fail=1; continue
  fi

  if [[ "$actual" != "$email" ]]; then
    printf '%-24s %-32s %s\n' "$slug" "$email" "$actual  <-- MISMATCH"
    fail=1; continue
  fi

  case " $seen_emails " in
    *" $actual "*)
      printf '%-24s %-32s %s\n' "$slug" "$email" "$actual  <-- DUPLICATE"
      fail=1; continue ;;
  esac
  seen_emails="$seen_emails $actual"

  if [[ ! -e "$SKILLS_DIR/gmail-$slug" ]]; then
    printf '%-24s %-32s %s\n' "$slug" "$email" "$actual  (skill not installed)"
    fail=1; continue
  fi

  printf '%-24s %-32s %s\n' "$slug" "$email" "$actual"
done < <(parse)

echo
if [[ $fail -eq 0 ]]; then
  echo "All accounts verified."
else
  echo "Problems found. See docs/setup.md." >&2
fi
exit $fail
