#!/usr/bin/env python3
"""
Render skills/ from accounts.yml and templates/skill.md.tmpl.

Adding a fourth mailbox is an edit to accounts.yml and `make skills`.

Deliberately has no third-party dependencies. The accounts.yml subset used
here is simple enough to parse directly, which keeps `make skills` runnable
on a clean checkout with nothing installed.
"""

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "accounts.yml"
TEMPLATE = ROOT / "templates" / "skill.md.tmpl"
OUT = ROOT / "skills"

SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
REQUIRED = ("slug", "email", "role", "hint")


def parse_manifest(text):
    """Minimal reader for the flat list-of-maps in accounts.yml."""
    accounts, current = [], None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip() or line.strip() == "accounts:":
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            if current:
                accounts.append(current)
            current = {}
            stripped = stripped[2:]
        if current is None or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        current[key.strip()] = value.strip()
    if current:
        accounts.append(current)
    return accounts


def validate(accounts):
    errors = []
    seen = set()
    for i, a in enumerate(accounts, 1):
        for field in REQUIRED:
            if not a.get(field):
                errors.append(f"account {i}: missing '{field}'")
        slug = a.get("slug", "")
        if slug and not SLUG_RE.match(slug):
            errors.append(
                f"account {i}: slug {slug!r} is invalid. Skill names allow "
                "lowercase letters, digits and single hyphens only, so dots "
                "and underscores must be rewritten."
            )
        if slug in seen:
            errors.append(f"account {i}: duplicate slug {slug!r}")
        seen.add(slug)
        email = a.get("email", "")
        if email and "@" not in email:
            errors.append(f"account {i}: {email!r} is not an email address")
    return errors


def render(template, account):
    out = template
    fields = dict(account, skill=f"gmail-{account['slug']}")
    for key, value in fields.items():
        out = out.replace("{{%s}}" % key, value)
    leftover = re.findall(r"\{\{(\w+)\}\}", out)
    if leftover:
        sys.exit(f"template has unfilled placeholders: {sorted(set(leftover))}")
    return out


def main():
    if not MANIFEST.exists():
        sys.exit(
            f"missing {MANIFEST}\n\n"
            "accounts.yml is gitignored, so a fresh clone has none. It holds real\n"
            "addresses and stays on your machine. Start from the example:\n\n"
            "    cp accounts.example.yml accounts.yml\n"
            "    $EDITOR accounts.yml\n"
        )

    accounts = parse_manifest(MANIFEST.read_text())
    if not accounts:
        sys.exit("accounts.yml has no accounts")

    errors = validate(accounts)
    if errors:
        print("accounts.yml is not valid:", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        sys.exit(3)

    template = TEMPLATE.read_text()

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    for account in accounts:
        skill = f"gmail-{account['slug']}"
        folder = OUT / skill
        folder.mkdir()
        (folder / "SKILL.md").write_text(render(template, account))
        print(f"  {skill:<28} {account['email']}")

    print(f"\n{len(accounts)} skills written to {OUT}")


if __name__ == "__main__":
    main()
