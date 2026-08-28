#!/usr/bin/env bash
# Authorise each account in accounts.yml, one at a time.
#
# The failure this guards against: signing into the wrong Google account during
# a consent flow. The credential store becomes whatever mailbox you approved,
# and every later call from that skill silently hits the wrong inbox. So each
# account is announced before its browser opens, and verified after.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ACCOUNTS_DIR="${GWS_ACCOUNTS_DIR:-$HOME/.gws-accounts}"
SCOPES="${GWS_SCOPES:-gmail}"

export GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file

skipped=0

command -v gws >/dev/null 2>&1 || {
  echo "gws not on PATH. brew install googleworkspace-cli" >&2; exit 1; }
command -v jq >/dev/null 2>&1 || {
  echo "jq not on PATH. brew install jq" >&2; exit 1; }

# slug<TAB>email, straight out of the manifest
parse() {
  awk '
    /^[[:space:]]*-[[:space:]]*slug:/ { slug=$0; sub(/.*slug:[[:space:]]*/,"",slug) }
    /^[[:space:]]*email:/ { email=$0; sub(/.*email:[[:space:]]*/,"",email);
                            if (slug != "") { print slug "\t" email; slug="" } }
  ' "$REPO/accounts.yml"
}

while IFS=$'\t' read -r -u 3 slug email; do
  [[ -z "$slug" ]] && continue
  dir="$ACCOUNTS_DIR/$slug"
  mkdir -p "$dir"

  export GOOGLE_WORKSPACE_CLI_CONFIG_DIR="$dir"

  if gws gmail users getProfile --params '{"userId":"me"}' >/dev/null 2>&1; then
    actual="$(gws gmail users getProfile --params '{"userId":"me"}' | jq -r .emailAddress)"
    if [[ "$actual" == "$email" ]]; then
      echo "ok       $slug -> $actual"
      continue
    fi
    echo "MISMATCH $slug holds $actual but should hold $email"
    echo "         re-authorising"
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
  echo "  Scopes:      $SCOPES"
  echo "================================================================"
  read -r -p "Press enter to open the browser, or s to skip: " answer
  if [[ "$answer" == "s" ]]; then
    echo "skipped  $slug, still unauthorised"
    skipped=$((skipped + 1))
    continue
  fi

  gws auth login -s "$SCOPES"

  actual="$(gws gmail users getProfile --params '{"userId":"me"}' | jq -r .emailAddress)"
  if [[ "$actual" != "$email" ]]; then
    echo
    echo "WRONG ACCOUNT. You signed in as $actual, expected $email." >&2
    echo "Clearing this store so it cannot be used by mistake." >&2
    find "$dir" -mindepth 1 ! -name client_secret.json -delete
    exit 1
  fi
  echo "ok       $slug -> $actual"
done 3< <(parse)

echo
if [[ $skipped -gt 0 ]]; then
  echo "Done, but $skipped account(s) were skipped and remain unauthorised."
else
  echo "Done."
fi
echo "Run 'make verify' any time to re-check."
