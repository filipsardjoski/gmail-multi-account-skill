#!/usr/bin/env python3
"""
Drive each gmail-mcp server the way Claude Desktop will, and report what
answers.

verify.sh checks that each credential store holds the mailbox it claims. This
checks the layer above: that the server actually starts under the environment
written into claude_desktop_config.json, completes an MCP handshake, lists its
tools, and reaches the right inbox. Those are different failures. A store can be
perfectly authorised while the desktop entry has the wrong PATH and every tool
comes back 'gws not found'.

Uses the exact env the generator writes, so a pass here means the desktop app
will work, not merely that a terminal does.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HANDSHAKE_TIMEOUT = 20   # seconds for initialize + tools/list
CALL_TIMEOUT = 60        # a live API call


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Server:
    """One server process, spoken to over stdio."""

    def __init__(self, entry):
        self.proc = subprocess.Popen(
            [entry["command"], *entry["args"]],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=entry["env"],
            bufsize=1,
        )
        self.next_id = 0

    def call(self, method, params=None, timeout=CALL_TIMEOUT):
        self.next_id += 1
        request = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            request["params"] = params

        self.proc.stdin.write(json.dumps(request) + "\n")
        self.proc.stdin.flush()

        # A server that died on startup leaves stdout at EOF, which readline
        # returns as '' immediately rather than blocking. Report its stderr,
        # which is where the reason will be.
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError(self._death())
        return json.loads(line)

    def _death(self):
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        err = (self.proc.stderr.read() or "").strip().splitlines()
        return err[-1] if err else "server exited without output"

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def check(slug, entry, calendar):
    """Returns (ok, detail). calendar: whether the manifest enables it."""
    server = Server(entry)
    try:
        init = server.call(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "check-mcp", "version": "1.0.0"},
            },
            timeout=HANDSHAKE_TIMEOUT,
        )
        if "error" in init:
            return False, f"initialize failed: {init['error']}"

        listed = server.call("tools/list", timeout=HANDSHAKE_TIMEOUT)
        tools = [t["name"] for t in listed.get("result", {}).get("tools", [])]
        if not tools:
            return False, "no tools"

        # Every tool must carry the slug. If it does not, two servers could
        # expose the same tool name and the account stops being visible at the
        # point of the call, which is the property this design turns on.
        stray = [t for t in tools if not t.startswith(f"{slug}_")]
        if stray:
            return False, f"tools not namespaced: {stray}"

        # The mail tools are not optional, unlike calendar. A server missing
        # one of these is running an older bin/gmail-mcp than this checkout,
        # which in the desktop app means Claude was never restarted after an
        # update and is still talking to the previous process.
        required = [
            f"{slug}_{name}" for name in (
                "whoami", "search_mail", "read_message", "read_thread",
                "get_attachment", "list_drafts", "draft_new", "draft_reply",
            )
        ]
        absent = [t for t in required if t not in tools]
        if absent:
            return False, (
                f"missing tools {absent}; restart Claude Desktop so it "
                f"relaunches bin/gmail-mcp"
            )

        # Calendar tools must track the manifest exactly. Listed without the
        # flag, the model would call them into a store that 403s; missing with
        # it, the desktop config was generated before the flag was set.
        has_calendar = f"{slug}_list_events" in tools
        if calendar and not has_calendar:
            return False, "calendar enabled but no list_events tool, rerun make desktop"
        if has_calendar and not calendar:
            return False, "list_events listed but calendar is off, rerun make desktop"
        if f"{slug}_draft_forward" not in tools:
            return False, (
                "no draft_forward tool; restart Claude Desktop so it "
                "relaunches the updated bin/gmail-mcp"
            )
        if calendar and f"{slug}_create_event" not in tools:
            return False, (
                "calendar enabled but no create_event tool; restart Claude "
                "Desktop so it relaunches the updated bin/gmail-mcp"
            )

        called = server.call(
            "tools/call", {"name": f"{slug}_whoami", "arguments": {}}
        )
        result = called.get("result", {})
        text = " ".join(
            c.get("text", "") for c in result.get("content", [])
        ).strip()
        if result.get("isError"):
            return False, text.splitlines()[0] if text else "whoami failed"

        mailbox = next(
            (
                line.split(":", 1)[1].strip()
                for line in text.splitlines()
                if line.startswith("mailbox:")
            ),
            "",
        )
        kind = "gmail + calendar" if calendar else "gmail"
        return True, f"{mailbox}   {len(tools)} tools, {kind}"
    except Exception as exc:
        return False, str(exc)
    finally:
        server.close()


def main():
    gen = load("gen_desktop", "gen-desktop.py")

    manifest = ROOT / "accounts.yml"
    if not manifest.exists():
        sys.exit(f"missing {manifest}")

    skills = load("gen_skills", "gen-skills.py")
    accounts = skills.parse_manifest(manifest.read_text())
    entries = gen.entries(accounts)

    print(f"{'SERVER':<24} {'EXPECTED':<32} RESULT")
    print(f"{'-' * 24} {'-' * 32} {'-' * 40}")

    failed = 0
    for account in accounts:
        slug = account["slug"]
        name = f"gmail-{slug}"
        ok, detail = check(slug, entries[name], skills.wants_calendar(account))
        if not ok:
            failed += 1
        print(f"{name:<24} {account['email']:<32} {'' if ok else 'FAIL  '}{detail}")

    print()
    if failed:
        print(f"{failed} server(s) failed. See docs/desktop.md.", file=sys.stderr)
    else:
        print("All servers answered. Restart Claude Desktop to pick up changes.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
