#!/usr/bin/env bash
# Install generated skills and the draft helper.
#
# Symlinks by default, so a `git pull` plus `make skills` updates what Claude
# loads without reinstalling. Pass --copy for real files instead.
#
# Never touches ~/.gws-accounts/<slug>/ credential stores. Those are created by
# `make auth` and are the only thing here that is not disposable.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
ACCOUNTS_DIR="${GWS_ACCOUNTS_DIR:-$HOME/.gws-accounts}"
MODE="link"

[[ "${1:-}" == "--copy" ]] && MODE="copy"

if [[ ! -d "$REPO/skills" ]] || [[ -z "$(ls -A "$REPO/skills" 2>/dev/null)" ]]; then
  echo "skills/ is empty. Run 'make skills' first." >&2
  exit 1
fi

mkdir -p "$SKILLS_DIR" "$ACCOUNTS_DIR/bin"

echo "Installing skills to $SKILLS_DIR ($MODE)"
for src in "$REPO"/skills/*/; do
  name="$(basename "$src")"
  dest="$SKILLS_DIR/$name"

  if [[ -e "$dest" && ! -L "$dest" ]]; then
    echo "  $name: refusing to replace a real directory, remove it first" >&2
    continue
  fi

  rm -f "$dest"
  if [[ "$MODE" == "link" ]]; then
    ln -s "${src%/}" "$dest"
  else
    cp -r "${src%/}" "$dest"
  fi
  echo "  $name"
done

# Remove skills this repo installed previously that accounts.yml no longer
# defines. Renaming a slug otherwise leaves the old skill in place, pointing at
# a config dir that no longer exists, and Claude would still load it. Only
# symlinks resolving into this repo's skills/ are touched; anything else in
# ~/.claude/skills, including a same-named real directory, is left alone.
for existing in "$SKILLS_DIR"/gmail-*; do
  [[ -L "$existing" ]] || continue
  target="$(readlink "$existing")"
  [[ "$target" == "$REPO/skills/"* ]] || continue
  [[ -d "$target" ]] && continue
  echo "  removing $(basename "$existing"), no longer in accounts.yml"
  rm -f "$existing"
done

echo "Installing gws-draft to $ACCOUNTS_DIR/bin"
install -m 755 "$REPO/bin/gws-draft" "$ACCOUNTS_DIR/bin/gws-draft"

missing=()
command -v gws >/dev/null 2>&1 || missing+=("gws")
command -v jq  >/dev/null 2>&1 || missing+=("jq")

if [[ ${#missing[@]} -gt 0 ]]; then
  echo
  echo "Missing from PATH: ${missing[*]}"
  for m in "${missing[@]}"; do
    case "$m" in
      gws) echo "  gws: brew install googleworkspace-cli" ;;
      jq)  echo "  jq:  brew install jq" ;;
    esac
  done
fi

echo
echo "Next: make auth"
