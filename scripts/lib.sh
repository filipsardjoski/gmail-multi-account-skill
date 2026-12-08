#!/usr/bin/env bash
# Shared by auth.sh and verify.sh. Not executable on its own.

# slug<TAB>email<TAB>calendar, straight out of the manifest. The third column
# is "true" or "false". Always read all three: `read -r slug email` would fold
# the flag into email.
#
# The record is emitted when the next entry starts or the file ends, not on the
# email line, because calendar may come after email and defaults to false when
# absent.
parse_accounts() {
  awk '
    function emit() {
      if (slug != "") {
        if (cal != "true") cal = "false"
        print slug "\t" email "\t" cal
      }
      slug = ""; email = ""; cal = ""
    }
    /^[[:space:]]*-[[:space:]]*slug:/ { emit(); slug=$0; sub(/.*slug:[[:space:]]*/,"",slug) }
    /^[[:space:]]*email:/    { email=$0; sub(/.*email:[[:space:]]*/,"",email) }
    /^[[:space:]]*calendar:/ { cal=$0; sub(/.*calendar:[[:space:]]*/,"",cal); cal=tolower(cal);
                               if (cal == "yes" || cal == "on") cal = "true" }
    END { emit() }
  ' "$1" | sed 's/[[:space:]]*#.*$//'
}

GMAIL_SCOPE="https://www.googleapis.com/auth/gmail.modify"
CALENDAR_SCOPE="https://www.googleapis.com/auth/calendar.readonly"
CALENDAR_EVENTS_SCOPE="https://www.googleapis.com/auth/calendar.events"

# The scopes an account's store must hold, space-separated, given the calendar
# column from parse_accounts. Mirrors scopes_for() in gen-skills.py; the two
# must agree or auth.sh asks for one thing and the skill documents another.
required_scopes() {
  local scopes="$GMAIL_SCOPE"
  [[ "${1:-false}" == "true" ]] && scopes="$scopes $CALENDAR_SCOPE $CALENDAR_EVENTS_SCOPE"
  printf '%s' "$scopes"
}

# The scopes a store actually holds, one per line. Empty when the store is
# missing, unauthorised, or gws cannot read it. Empty means "unknown", and
# callers must not treat it as "holds nothing".
granted_scopes() {
  GOOGLE_WORKSPACE_CLI_CONFIG_DIR="$1" gws auth status 2>/dev/null \
    | grep -v '^Using keyring backend' | sed -n '/^{/,/^}/p' \
    | jq -r '.scopes[]? // empty' 2>/dev/null || true
}

# Of the required scopes (arg 1, space-separated), those not present in the
# granted list (arg 2, newline-separated). Space-separated, empty if none.
missing_scopes() {
  local required="$1" granted="$2" missing="" s
  for s in $required; do
    if ! printf '%s\n' "$granted" | grep -qx "$s"; then
      missing="${missing:+$missing }$s"
    fi
  done
  printf '%s' "$missing"
}

# Short names for a scope list, for the verify table: gmail, gmail+calendar+events.
scope_names() {
  local out="" s
  for s in $1; do
    case "$s" in
      "$GMAIL_SCOPE")    out="${out:+$out+}gmail" ;;
      "$CALENDAR_SCOPE") out="${out:+$out+}calendar" ;;
      "$CALENDAR_EVENTS_SCOPE") out="${out:+$out+}events" ;;
      *)                 out="${out:+$out+}${s##*/}" ;;
    esac
  done
  printf '%s' "$out"
}

# Reduce an address to the mailbox it actually names, so two spellings of the
# same inbox compare equal.
#
# This exists because the check it feeds is destructive: auth.sh clears a
# credential store when the mailbox that came back is not the one expected. A
# byte comparison would fire on j.doe@gmail.com vs jdoe@gmail.com, which are
# one mailbox, and delete a credential that was correct.
#
# Gmail ignores dots in the local part, ignores everything after a +, and treats
# googlemail.com as gmail.com. Other domains get only a lowercase: dots and plus
# signs are significant there, and collapsing them would make two genuinely
# different mailboxes compare equal, which is the failure this is guarding.
canon_email() {
  local e local_part domain
  e="$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')"
  local_part="${e%@*}"
  domain="${e##*@}"
  case "$domain" in
    gmail.com|googlemail.com)
      local_part="${local_part%%+*}"
      local_part="${local_part//./}"
      domain="gmail.com"
      ;;
  esac
  printf '%s@%s' "$local_part" "$domain"
}

# gws sends the OAuth client's project_id as the quota project on every API
# call, so an account that is not a principal on that project is refused even
# though its OAuth consent succeeded. The account that owns the project works,
# which makes this read as a problem with the mailbox rather than with IAM.
#
# project_id cannot simply be removed from client_secret.json: gws requires the
# field and rejects the file without it, which breaks token refresh.
quota_project_denied() {
  printf '%s' "$1" | grep -q 'serviceusage.services.use\|does not have required permission to use project'
}

report_quota_project_denied() {
  local slug="$1" email="$2" dir="$3" project
  project="$(jq -r '.installed.project_id // .web.project_id // "YOUR_PROJECT"' "$dir/client_secret.json" 2>/dev/null)"
  echo                                                                        >&2
  echo "BLOCKED  $slug is authenticated, but cannot call the API."            >&2
  echo "         $email is not a principal on project $project."              >&2
  echo                                                                        >&2
  echo "         Grant it Service Usage Consumer:"                            >&2
  echo "           https://console.cloud.google.com/iam-admin/iam?project=$project" >&2
  echo "           principal:  $email"                                        >&2
  echo "           role:       roles/serviceusage.serviceUsageConsumer"       >&2
  echo                                                                        >&2
  echo "         Propagation takes a few minutes. Credentials are kept, so"   >&2
  echo "         re-running make auth only re-checks."                        >&2
}

# gws writes a JSON object and then, on failure, a plain-text error line after
# it, plus a keyring banner before it. jq parses the object and then exits 5 on
# the trailing text, which under `set -e` kills the caller. Isolate the object.
profile_json() {
  printf '%s' "$1" | grep -v '^Using keyring backend' | sed -n '/^{/,/^}/p'
}

# emailAddress out of a getProfile response, or empty if it cannot be read.
# Empty means "could not determine", never "different mailbox": callers must not
# treat it as a mismatch, because the destructive path keys off mismatch.
profile_email() {
  profile_json "$1" | jq -r '.emailAddress // empty' 2>/dev/null || true
}

