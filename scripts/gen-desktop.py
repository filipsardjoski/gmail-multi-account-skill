#!/usr/bin/env python3
"""
Register one gmail-mcp server per account in Claude Desktop's config.

The desktop app reads claude_desktop_config.json once at launch and spawns each
entry as a child process. One entry per account, each carrying its own
GOOGLE_WORKSPACE_CLI_CONFIG_DIR, is what gives the desktop app the same
isolation the skills get: the account is a property of the process, not an
argument on a call.

    python3 scripts/gen-desktop.py            merge into the desktop config
    python3 scripts/gen-desktop.py --print    show the entries, write nothing

Merges rather than overwrites. Other MCP servers and every preference in that
file are left exactly as they were, because the app keeps a great deal more
than mcpServers in there and clobbering it would lose real settings.
"""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "accounts.yml"
SERVER = ROOT / "bin" / "gmail-mcp"

ACCOUNTS_DIR = Path(os.environ.get("GWS_ACCOUNTS_DIR", Path.home() / ".gws-accounts"))
DEFAULT_CONFIG = (
    Path.home() / "Library" / "Application Support" / "Claude" /
    "claude_desktop_config.json"
)
CONFIG = Path(os.environ.get("CLAUDE_DESKTOP_CONFIG", DEFAULT_CONFIG))


def load_generator():
    """
    Reuse gen-skills.py's manifest parser and validator rather than writing a
    second one. Two parsers for one file drift, and the failure that drift
    produces is a desktop entry pointing at a mailbox the skills do not have.
    The hyphen in the filename means it cannot be imported by name.
    """
    spec = importlib.util.spec_from_file_location(
        "gen_skills", ROOT / "scripts" / "gen-skills.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def which(name):
    path = shutil.which(name)
    if path:
        return path
    sys.exit(
        f"{name} is not on PATH. Install it with 'brew install "
        f"googleworkspace-cli jq' and run this again."
    )


def build_path(*binaries):
    """
    Claude Desktop launches child processes with a login-shell PATH that does
    not reliably include Homebrew, so a server that works in a terminal fails
    under the app with a bare 'gws not found'. Pin the directories the binaries
    actually live in, plus the system ones.
    """
    dirs = []
    for binary in binaries:
        d = str(Path(binary).parent)
        if d not in dirs:
            dirs.append(d)
    for d in ("/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"):
        if d not in dirs:
            dirs.append(d)
    return ":".join(dirs)


def entries(accounts):
    gen = load_generator()
    gws_bin = which("gws")
    # jq is not used by the server — it builds its own MIME and talks to gws
    # directly — but it is still what the skills' gws-draft runs on, and a
    # setup missing it should hear about it here rather than at 2am.
    jq_bin = which("jq")
    path = build_path(gws_bin, jq_bin)

    out = {}
    for account in accounts:
        slug = account["slug"]
        env = {
            "GOOGLE_WORKSPACE_CLI_CONFIG_DIR": str(ACCOUNTS_DIR / slug),
            "GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND": "file",
            "GWS_ACCOUNT_EMAIL": account["email"],
            "GWS_ACCOUNT_SLUG": slug,
            "GWS_BIN": gws_bin,
            "PATH": path,
        }
        # Present only when the manifest says so. The server keys its calendar
        # tools off this, so an account without the flag never lists them and
        # a store without the scope is never asked for events.
        if gen.wants_calendar(account):
            env["GWS_CALENDAR"] = "1"

        # The other mailboxes this repo manages, so this server can refuse to
        # draft as one of them.
        #
        # Gmail lets an account add any address it can prove it controls as a
        # verified send-as alias, and people do exactly that between their own
        # mailboxes. The result is that one account's credentials are
        # authorised to author mail as another's address, which the per-account
        # isolation here was never designed to stop: that isolation is about
        # credentials, and this is a different boundary. It only became
        # reachable when drafting gained a from parameter, so the refusal
        # belongs with it.
        #
        # This is the one thing a server learns about accounts other than its
        # own, and it is a deliberate trade: knowing the sibling addresses is
        # what lets it decline to impersonate them. It learns no store path and
        # no credential, and the generated config file already names every
        # mailbox in its own entry, so nothing here is new to anyone who can
        # read that file.
        siblings = " ".join(
            f"{other['slug']}={other['email']}"
            for other in accounts
            if other["slug"] != slug
        )
        # Always written, empty included. An absent key then means the config
        # predates this guard, which the server can say out loud instead of
        # starting up with the guard quietly doing nothing.
        env["GWS_SIBLING_ACCOUNTS"] = siblings
        out[f"gmail-{slug}"] = {
            "command": sys.executable,
            "args": [str(SERVER)],
            "env": env,
        }
    return out


def read_config():
    if not CONFIG.exists():
        return {}
    try:
        return json.loads(CONFIG.read_text())
    except ValueError as exc:
        sys.exit(
            f"{CONFIG} is not valid JSON ({exc}).\n"
            "Claude Desktop wrote it, so fix it in the app or repair it by hand "
            "before running this. Refusing to overwrite a file that may hold "
            "settings this script cannot reconstruct."
        )


def merge(config, wanted):
    servers = config.setdefault("mcpServers", {})

    # Drop entries this script wrote for accounts that no longer exist.
    # Renaming a slug otherwise leaves a server pointing at a config dir that is
    # gone, and the app would keep launching it and keep showing the failure.
    # Only entries running this repo's bin/gmail-mcp are touched; anything else
    # in mcpServers, including a same-named server someone added by hand, is
    # left alone.
    stale = [
        name for name, entry in servers.items()
        if name.startswith("gmail-")
        and name not in wanted
        and str(SERVER) in (entry.get("args") or [])
    ]
    for name in stale:
        del servers[name]

    servers.update(wanted)
    return stale


def write_config(config):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)

    if CONFIG.exists():
        backup = CONFIG.with_suffix(".json.bak")
        shutil.copy2(CONFIG, backup)
        print(f"  backed up  {backup}")

    # Write and rename, so an interrupted run cannot leave the app with a
    # half-written config it will refuse to start with.
    fd, tmp = tempfile.mkstemp(dir=str(CONFIG.parent), suffix=".json")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(config, fh, indent=2)
            fh.write("\n")
        os.replace(tmp, CONFIG)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def main():
    print_only = "--print" in sys.argv[1:]

    if not MANIFEST.exists():
        sys.exit(
            f"missing {MANIFEST}\n\n"
            "    cp accounts.example.yml accounts.yml\n"
            "    $EDITOR accounts.yml\n"
        )
    if not SERVER.exists():
        sys.exit(f"missing {SERVER}")

    gen = load_generator()
    accounts = gen.parse_manifest(MANIFEST.read_text())
    if not accounts:
        sys.exit("accounts.yml has no accounts")

    errors = gen.validate(accounts)
    if errors:
        print("accounts.yml is not valid:", file=sys.stderr)
        for e in errors:
            print(f"  {e}", file=sys.stderr)
        sys.exit(3)

    wanted = entries(accounts)

    if print_only:
        print(json.dumps({"mcpServers": wanted}, indent=2))
        return

    config = read_config()
    stale = merge(config, wanted)
    write_config(config)

    print(f"Registered in {CONFIG}")
    for account in accounts:
        slug = account["slug"]
        store = ACCOUNTS_DIR / slug
        note = "" if store.is_dir() else "   (no credential store yet, run 'make auth')"
        extra = "   gmail + calendar" if gen.wants_calendar(account) else ""
        print(f"  gmail-{slug:<22} {account['email']}{extra}{note}")
    for name in stale:
        print(f"  removed {name}, no longer in accounts.yml")

    others = [n for n in config.get("mcpServers", {}) if n not in wanted]
    if others:
        print(f"\nLeft alone: {', '.join(sorted(others))}")

    print("\nQuit Claude Desktop completely and reopen it to pick these up.")


if __name__ == "__main__":
    main()
