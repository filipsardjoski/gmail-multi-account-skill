#!/usr/bin/env python3
"""
Refuse to publish this repo with real account data in it.

`make check` already asserts that accounts.yml and skills/ are not tracked,
which is the obvious leak: those two files are generated from, or contain, the
real manifest. It says nothing about the far easier mistake, which is writing a
real address into a comment, a docstring, a README table or an example command
while explaining how something works. That is how a public repo ends up naming
the mailboxes it was written to keep private, and a force-push does not
reliably take it back out of a clone someone already made.

Two passes, because one is precise and the other is the one that catches what
you did not think to look for:

  1. The manifest pass. Every address in accounts.yml, plus its dot-stripped
     form, its local part, its domain and the slug, must not appear anywhere.
     No false positives: these strings are, by definition, this user's.

  2. The stray-address pass. Every address-shaped string in the repo must sit
     on a domain reserved for documentation. This is the one that matters,
     because a leak is usually about an address the manifest never knew: a
     send-as alias, a colleague, a customer. A new real domain shows up here
     as a failure rather than as something to notice later.

Scans tracked AND untracked-but-not-ignored files, which is the set a
`git add -A` would publish. Tracked-only would have missed the real case this
was written for, where most of the leak sat in a file not yet added.

    python3 scripts/check-leaks.py          report and exit non-zero on a leak
    python3 scripts/check-leaks.py --list   print what it is looking for

Output names the strings it found, so it can quote a real address back at you.
That is the point, and it is why this is a local check rather than something to
paste into a public issue.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "accounts.yml"

ADDRESS = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Domains reserved for documentation. RFC 2606 keeps .test, .example, .invalid
# and .localhost, plus example.com/net/org, permanently unregistrable, so an
# address on one cannot belong to anybody.
RESERVED_SUFFIXES = (
    ".test", ".example", ".invalid", ".localhost",
    "example.com", "example.net", "example.org",
)

# Example addresses on real domains, which the repo uses deliberately and which
# therefore have to be named one by one. j.doe and jdoe are the pair that
# demonstrates Gmail ignoring dots, so they cannot move to a reserved domain
# without the example ceasing to mean anything. Keep this list short: every
# entry is a hole in the stray-address pass.
ALLOWED_ADDRESSES = {
    "j.doe@gmail.com",
    "jdoe@gmail.com",
    "a.b@gmail.com",   # accounts.example.yml, on why a slug cannot hold a dot
    "a@b.com",
}

# Free-mail domains, which are not identifying on their own. Flagging the bare
# domain would fire on every legitimate mention of Gmail in the prose.
PUBLIC_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com",
    "icloud.com", "me.com", "yahoo.com", "proton.me", "protonmail.com",
}

# Slugs too generic to identify anyone. A real slug like a company or community
# name is identifying and must not ship; "personal" must not fail the build.
GENERIC_SLUGS = {
    "personal", "work", "sacrificial", "main", "test", "home", "primary",
    "business", "school", "other", "alt", "backup",
}

SKIP_SUFFIXES = (
    ".png", ".jpg", ".jpeg", ".gif", ".pdf", ".ico", ".zip", ".gz",
    ".pyc", ".so", ".dylib", ".woff", ".woff2", ".ttf",
)

# Files whose whole purpose is to name a person. A licence that did not carry
# the copyright holder's name would not be a licence, so matching the manifest's
# local part here is correct rather than a leak. The stray-address pass still
# applies, so a real address in one is still reported.
NAME_BEARING = {"LICENSE", "LICENCE", "COPYING", "COPYRIGHT", "AUTHORS", "NOTICE"}


def name_bearing(name):
    stem = os.path.basename(name).split(".", 1)[0].upper()
    return stem in NAME_BEARING


def canon(address):
    """Mirror canon_email() in lib.sh and gmail-mcp: dots and +tags are not
    significant on Gmail, so a leak can be spelled either way."""
    address = address.strip().lower()
    if "@" not in address:
        return address
    local, _, domain = address.rpartition("@")
    if domain in ("gmail.com", "googlemail.com"):
        local = local.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def manifest_secrets():
    """
    The strings that identify this user, from their own manifest.

    Returns a list of (string, why). Absent manifest returns nothing: a fresh
    clone has no accounts.yml, and this check must not fail there.
    """
    if not MANIFEST.exists():
        return []

    secrets = {}
    for line in MANIFEST.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line.startswith("- slug:") or line.startswith("slug:"):
            slug = line.split(":", 1)[1].strip()
            if slug and slug.lower() not in GENERIC_SLUGS and len(slug) >= 4:
                secrets[slug.lower()] = "a slug from accounts.yml"
        elif line.startswith("email:") or line.startswith("- email:"):
            email = line.split(":", 1)[1].strip()
            if not email or "@" not in email:
                continue
            local, _, domain = email.rpartition("@")
            secrets[email.lower()] = "an address from accounts.yml"
            if canon(email) != email.lower():
                secrets[canon(email)] = "an address from accounts.yml, dots removed"
            if len(local) >= 4:
                secrets[local.lower()] = "the local part of an accounts.yml address"
            if domain.lower() not in PUBLIC_DOMAINS:
                secrets[domain.lower()] = "a domain from accounts.yml"
    return sorted(secrets.items())


def publishable_files():
    """
    Everything `git add -A` would stage: tracked, plus untracked and not
    ignored. Ignored files are exactly where the real data is supposed to live,
    so they are not scanned.
    """
    out = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    for name in out.splitlines():
        if not name or name.lower().endswith(SKIP_SUFFIXES):
            continue
        path = ROOT / name
        if path.is_file():
            yield name, path


def reserved(address):
    domain = address.rpartition("@")[2].lower()
    return any(
        domain == suffix.lstrip(".") or domain.endswith(suffix)
        for suffix in RESERVED_SUFFIXES
    )


def main():
    secrets = manifest_secrets()

    if "--list" in sys.argv:
        print("manifest strings that must not appear in a publishable file:")
        for value, why in secrets:
            print(f"  {value}   ({why})")
        print("\nreserved domains an example address may use:")
        for suffix in RESERVED_SUFFIXES:
            print(f"  *{suffix}" if suffix.startswith(".") else f"  {suffix}")
        print("\nexample addresses allowed on real domains:")
        for value in sorted(ALLOWED_ADDRESSES):
            print(f"  {value}")
        return 0

    failures = []
    for name, path in publishable_files():
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # binary or unreadable: nothing quotable in it

        lowered = text.lower()
        lines = text.splitlines()

        # Pass 1: this user's own strings, wherever they appear.
        for value, why in (() if name_bearing(name) else secrets):
            if value not in lowered:
                continue
            for number, line in enumerate(lines, 1):
                if value in line.lower():
                    failures.append((name, number, value, why))

        # Pass 2: any address not on a documentation domain.
        for number, line in enumerate(lines, 1):
            for match in ADDRESS.finditer(line):
                address = match.group()
                if address.lower() in ALLOWED_ADDRESSES or reserved(address):
                    continue
                failures.append((
                    name, number, address,
                    "an address on a domain that is not reserved for examples",
                ))

    if not failures:
        count = sum(1 for _ in publishable_files())
        print(f"no account data in {count} publishable files")
        return 0

    print("FAIL: real account data in files that would be published\n", file=sys.stderr)
    seen = set()
    for name, number, value, why in failures:
        key = (name, number, value)
        if key in seen:
            continue
        seen.add(key)
        print(f"  {name}:{number}", file=sys.stderr)
        print(f"    {value}  — {why}", file=sys.stderr)
    print(
        "\nReplace these with an address on a reserved domain: anything under\n"
        ".test, .example or .invalid, or example.com, example.net or\n"
        "example.org. Real data belongs in accounts.yml, which is gitignored.\n"
        "Run 'python3 scripts/check-leaks.py --list' to see what is allowed.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
