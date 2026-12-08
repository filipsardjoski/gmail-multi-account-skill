#!/usr/bin/env bash
# Authorise each account in accounts.yml, one at a time.
#
# The failure this guards against: signing into the wrong Google account during
# a consent flow. The credential store becomes whatever mailbox you approved,
# and every later call from that skill silently hits the wrong inbox. So each
# account is announced before its browser opens, and verified after.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/lib.sh
source "$REPO/scripts/lib.sh"
ACCOUNTS_DIR="${GWS_ACCOUNTS_DIR:-$HOME/.gws-accounts}"
# Explicit scope URLs, not -s/--services. The service picker is interactive
# and arrives with Cloud Platform pre-selected, so -s gmail grants
# cloud-platform to anyone who presses enter. --scopes skips the picker.
#
# The list is per account: gmail.modify, plus calendar.readonly and
# calendar.events when the manifest says `calendar: true`. GWS_SCOPES, space-separated, overrides it for
# every account.

export GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file

skipped=0
blocked=0

command -v gws >/dev/null 2>&1 || {
  echo "gws not on PATH. brew install googleworkspace-cli" >&2; exit 1; }
command -v jq >/dev/null 2>&1 || {
  echo "jq not on PATH. brew install jq" >&2; exit 1; }

# slug<TAB>email, straight out of the manifest

while IFS=$'\t' read -r -u 3 slug email cal; do
  [[ -z "$slug" ]] && continue
  dir="$ACCOUNTS_DIR/$slug"
  mkdir -p "$dir"
  scopes="${GWS_SCOPES:-$(required_scopes "$cal")}"

  export GOOGLE_WORKSPACE_CLI_CONFIG_DIR="$dir"

  profile="$(gws gmail users getProfile --params '{"userId":"me"}' 2>&1 || true)"

  if quota_project_denied "$profile"; then
    report_quota_project_denied "$slug" "$email" "$dir"
    blocked=$((blocked + 1))
    continue
  fi

  actual="$(profile_email "$profile")"
  if [[ -n "$actual" ]]; then
    if [[ "$(canon_email "$actual")" == "$(canon_email "$email")" ]]; then
      # Right mailbox. Still re-consent if the grant is narrower than the
      # manifest now asks for; otherwise a store authorised before
      # `calendar: true` was set would be skipped here forever and every
      # calendar call from the skill would 403.
      missing="$(missing_scopes "$scopes" "$(granted_scopes "$dir")")"
      if [[ -z "$missing" ]]; then
        echo "ok       $slug -> $actual ($(scope_names "$scopes"))"
        continue
      fi
      echo "WIDEN    $slug -> $actual is missing $(scope_names "$missing")"
      echo "         re-authorising with the full list"
    else
      echo "MISMATCH $slug holds $actual but should hold $email"
      echo "         re-authorising"
    fi
  fi

  if [[ ! -f "$dir/client_secret.json" ]]; then
    echo "missing  $dir/client_secret.json" >&2
    echo "         copy your OAuth client JSON there, see docs/setup.md" >&2
    continue
  fi

  echo
  echo "================================================================"
  echo "  Sign in as:  $email"
  echo "  Config dir:  $dir"
  echo "  Scopes:      $(scope_names "$scopes")"
  for s in $scopes; do echo "               $s"; done
  echo "================================================================"
  read -r -p "Press enter to open the browser, or s to skip: " answer
  if [[ "$answer" == "s" ]]; then
    echo "skipped  $slug, still unauthorised"
    skipped=$((skipped + 1))
    continue
  fi

  # gws takes the list comma-separated.
  gws auth login --scopes "${scopes// /,}"

  profile="$(gws gmail users getProfile --params '{"userId":"me"}' 2>&1 || true)"

  if quota_project_denied "$profile"; then
    report_quota_project_denied "$slug" "$email" "$dir"
    blocked=$((blocked + 1))
    continue
  fi

  actual="$(profile_email "$profile")"

  # An unreadable response is not evidence of the wrong mailbox. Only a positive
  # identification that disagrees justifies clearing the store below.
  if [[ -z "$actual" ]]; then
    echo                                                                    >&2
    echo "UNVERIFIED $slug signed in, but the mailbox could not be read."   >&2
    printf '%s\n' "$profile" | grep -v '^Using keyring backend' | head -6 | sed 's/^/         /' >&2
    echo "         Leaving this store alone. Run make verify once resolved." >&2
    blocked=$((blocked + 1))
    continue
  fi

  if [[ "$(canon_email "$actual")" != "$(canon_email "$email")" ]]; then
    echo
    echo "WRONG ACCOUNT. You signed in as $actual, expected $email." >&2
    echo "Clearing this store so it cannot be used by mistake." >&2
    find "$dir" -mindepth 1 ! -name client_secret.json -delete
    exit 1
  fi
  missing="$(missing_scopes "$scopes" "$(granted_scopes "$dir")")"
  if [[ -n "$missing" ]]; then
    # Consent went through for the right mailbox but the token does not
    # carry everything asked for. Google lets a user untick a scope on the
    # consent screen, so this is a real outcome, not a bug to hide.
    echo "PARTIAL  $slug -> $actual, but $(scope_names "$missing") was not granted." >&2
    echo "         Run make auth again and leave every box ticked."           >&2
    blocked=$((blocked + 1))
    continue
  fi
  echo "ok       $slug -> $actual ($(scope_names "$scopes"))"
done 3< <(parse_accounts "$REPO/accounts.yml")

echo
if [[ $blocked -gt 0 ]]; then
  echo "$blocked account(s) need a Service Usage Consumer grant, see above."
fi
if [[ $skipped -gt 0 ]]; then
  echo "Done, but $skipped account(s) were skipped and remain unauthorised."
else
  echo "Done."
fi
echo "Run 'make verify' any time to re-check."
