#!/usr/bin/env bash
# Shared by auth.sh and verify.sh. Not executable on its own.

# slug<TAB>email, straight out of the manifest.
parse_accounts() {
  awk '
    /^[[:space:]]*-[[:space:]]*slug:/ { slug=$0; sub(/.*slug:[[:space:]]*/,"",slug) }
    /^[[:space:]]*email:/ { email=$0; sub(/.*email:[[:space:]]*/,"",email);
                            if (slug != "") { print slug "\t" email; slug="" } }
  ' "$1"
}

# Reduce an address to the mailbox it actually names, so two spellings of the
# same inbox compare equal.
#
# This exists because the check it feeds is destructive: auth.sh clears a
# credential store when the mailbox that came back is not the one expected. A
# byte comparison would fire on j.doe@gmail.com vs jdoe@gmail.com,
# which are one mailbox, and delete a credential that was correct.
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
