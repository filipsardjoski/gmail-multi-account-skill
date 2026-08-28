#!/usr/bin/env python3
"""
Multi-account Gmail CLI backing the gmail-* Claude skills.

One OAuth client, one token file per account, selected with --account.
Every account lives in its own token file, so there is no way for a call
against one account to touch another.

Layout:
  ~/.gmail-skills/
    gmail.py              this file
    credentials.json      OAuth client (Desktop app) shared by all accounts
    tokens/<account>.json per-account refresh token, created by `auth`
    .venv/                python environment
"""

import argparse
import base64
import json
import os
import re
import sys
from email.message import EmailMessage
from pathlib import Path

try:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
except ImportError:
    sys.exit(
        "Missing dependencies. Run:\n"
        "  ~/.gmail-skills/.venv/bin/pip install -r ~/.gmail-skills/requirements.txt"
    )

HOME = Path(os.environ.get("GMAIL_SKILLS_HOME", Path.home() / ".gmail-skills"))
CREDENTIALS = HOME / "credentials.json"
TOKENS = HOME / "tokens"

READ_SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"

ACCOUNT_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*$")


# ---------------------------------------------------------------- auth

def token_path(account):
    if not ACCOUNT_RE.match(account):
        sys.exit(f"Invalid account slug: {account!r}")
    return TOKENS / f"{account}.json"


def load_credentials(account, interactive=False, allow_send=False):
    path = token_path(account)
    scopes = READ_SCOPES + ([SEND_SCOPE] if allow_send else [])
    creds = None

    if path.exists():
        creds = Credentials.from_authorized_user_file(str(path))

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            path.write_text(creds.to_json())
            return creds
        except Exception as exc:
            if not interactive:
                sys.exit(
                    f"Token refresh failed for {account}: {exc}\n"
                    f"Re-authorise with: gmail.py auth --account {account}"
                )

    if not interactive:
        sys.exit(
            f"No usable token for account {account!r}.\n"
            f"Run: gmail.py auth --account {account}"
        )

    if not CREDENTIALS.exists():
        sys.exit(f"OAuth client missing at {CREDENTIALS}. See README.")

    TOKENS.mkdir(parents=True, exist_ok=True)
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), scopes)
    creds = flow.run_local_server(port=0, prompt="consent")
    path.write_text(creds.to_json())
    os.chmod(path, 0o600)
    return creds


def service(account, interactive=False, allow_send=False):
    creds = load_credentials(account, interactive, allow_send)
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


# ------------------------------------------------------------- helpers

def out(obj):
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def headers_of(msg):
    got = {}
    for h in msg.get("payload", {}).get("headers", []):
        got[h["name"].lower()] = h["value"]
    return got


def plain_body(payload):
    """Depth-first search for the best text part."""
    mime = payload.get("mimeType", "")
    data = payload.get("body", {}).get("data")

    if mime == "text/plain" and data:
        return base64.urlsafe_b64decode(data).decode("utf-8", "replace")

    for part in payload.get("parts", []) or []:
        found = plain_body(part)
        if found:
            return found

    if mime == "text/html" and data:
        html = base64.urlsafe_b64decode(data).decode("utf-8", "replace")
        text = re.sub(r"<br\s*/?>", "\n", html)
        text = re.sub(r"</p>", "\n\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        return re.sub(r"\n{3,}", "\n\n", text).strip()

    return ""


def summarise(msg):
    h = headers_of(msg)
    return {
        "id": msg["id"],
        "thread_id": msg.get("threadId"),
        "from": h.get("from", ""),
        "to": h.get("to", ""),
        "subject": h.get("subject", "(no subject)"),
        "date": h.get("date", ""),
        "unread": "UNREAD" in msg.get("labelIds", []),
        "snippet": msg.get("snippet", ""),
    }


def build_mime(to, subject, body, cc=None, bcc=None, sender=None,
               in_reply_to=None, references=None):
    m = EmailMessage()
    m["To"] = to
    m["Subject"] = subject
    if cc:
        m["Cc"] = cc
    if bcc:
        m["Bcc"] = bcc
    if sender:
        m["From"] = sender
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = references or in_reply_to
    m.set_content(body)
    return {"raw": base64.urlsafe_b64encode(m.as_bytes()).decode()}


# ------------------------------------------------------------ commands

def cmd_auth(svc_args, args):
    creds = load_credentials(args.account, interactive=True,
                             allow_send=args.allow_send)
    svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
    profile = svc.users().getProfile(userId="me").execute()
    out({
        "authorised": profile["emailAddress"],
        "account": args.account,
        "send_enabled": args.allow_send,
        "token": str(token_path(args.account)),
    })


def cmd_whoami(svc, args):
    p = svc.users().getProfile(userId="me").execute()
    out({
        "account": args.account,
        "email": p["emailAddress"],
        "messages_total": p.get("messagesTotal"),
        "threads_total": p.get("threadsTotal"),
    })


def cmd_list(svc, args):
    res = svc.users().messages().list(
        userId="me", q=args.query, maxResults=args.limit,
        labelIds=args.label or None,
    ).execute()

    ids = [m["id"] for m in res.get("messages", [])]
    rows = []
    for mid in ids:
        msg = svc.users().messages().get(
            userId="me", id=mid, format="metadata",
            metadataHeaders=["From", "To", "Subject", "Date"],
        ).execute()
        rows.append(summarise(msg))
    out({"account": args.account, "query": args.query,
         "count": len(rows), "messages": rows})


def cmd_read(svc, args):
    msg = svc.users().messages().get(
        userId="me", id=args.id, format="full").execute()
    data = summarise(msg)
    data["body"] = plain_body(msg.get("payload", {}))
    data["labels"] = msg.get("labelIds", [])
    out(data)


def cmd_thread(svc, args):
    th = svc.users().threads().get(
        userId="me", id=args.id, format="full").execute()
    msgs = []
    for m in th.get("messages", []):
        d = summarise(m)
        d["body"] = plain_body(m.get("payload", {}))
        msgs.append(d)
    out({"account": args.account, "thread_id": args.id,
         "count": len(msgs), "messages": msgs})


def cmd_draft(svc, args):
    body = args.body
    if args.body_file:
        body = Path(args.body_file).read_text()
    msg = build_mime(args.to, args.subject, body, args.cc, args.bcc)
    d = svc.users().drafts().create(
        userId="me", body={"message": msg}).execute()
    out({"account": args.account, "draft_id": d["id"],
         "message_id": d["message"]["id"],
         "status": "draft saved, not sent"})


def cmd_reply(svc, args):
    body = args.body
    if args.body_file:
        body = Path(args.body_file).read_text()

    orig = svc.users().messages().get(
        userId="me", id=args.to_message, format="metadata",
        metadataHeaders=["From", "To", "Cc", "Subject", "Message-ID"],
    ).execute()
    h = headers_of(orig)

    subject = h.get("subject", "")
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    recipient = args.to or h.get("from", "")
    msg = build_mime(recipient, subject, body, cc=args.cc,
                     in_reply_to=h.get("message-id"))
    msg["threadId"] = orig["threadId"]

    d = svc.users().drafts().create(
        userId="me", body={"message": msg}).execute()
    out({"account": args.account, "draft_id": d["id"],
         "thread_id": orig["threadId"], "to": recipient,
         "subject": subject, "status": "reply draft saved, not sent"})


def cmd_send(svc, args):
    if not args.confirm:
        sys.exit("Refusing to send without --confirm.")
    try:
        if args.draft_id:
            r = svc.users().drafts().send(
                userId="me", body={"id": args.draft_id}).execute()
        else:
            body = args.body
            if args.body_file:
                body = Path(args.body_file).read_text()
            msg = build_mime(args.to, args.subject, body, args.cc, args.bcc)
            r = svc.users().messages().send(userId="me", body=msg).execute()
    except HttpError as exc:
        if exc.resp.status in (401, 403):
            sys.exit(
                "Send was refused. This token was probably authorised without "
                "the send scope. Re-run:\n"
                f"  gmail.py auth --account {args.account} --allow-send"
            )
        raise
    out({"account": args.account, "sent_id": r["id"], "status": "sent"})


def cmd_drafts(svc, args):
    res = svc.users().drafts().list(
        userId="me", maxResults=args.limit).execute()
    rows = []
    for d in res.get("drafts", []):
        m = svc.users().messages().get(
            userId="me", id=d["message"]["id"], format="metadata",
            metadataHeaders=["To", "Subject"],
        ).execute()
        h = headers_of(m)
        rows.append({"draft_id": d["id"], "to": h.get("to", ""),
                     "subject": h.get("subject", "(no subject)")})
    out({"account": args.account, "count": len(rows), "drafts": rows})


def cmd_modify(svc, args):
    body = {}
    if args.add:
        body["addLabelIds"] = args.add
    if args.remove:
        body["removeLabelIds"] = args.remove
    r = svc.users().messages().modify(
        userId="me", id=args.id, body=body).execute()
    out({"account": args.account, "id": r["id"],
         "labels": r.get("labelIds", [])})


def cmd_archive(svc, args):
    r = svc.users().messages().modify(
        userId="me", id=args.id,
        body={"removeLabelIds": ["INBOX"]}).execute()
    out({"account": args.account, "id": r["id"], "status": "archived"})


def cmd_labels(svc, args):
    res = svc.users().labels().list(userId="me").execute()
    rows = [{"id": l["id"], "name": l["name"], "type": l.get("type")}
            for l in res.get("labels", [])]
    out({"account": args.account, "count": len(rows), "labels": rows})


# --------------------------------------------------------------- entry

def main():
    p = argparse.ArgumentParser(prog="gmail.py")
    p.add_argument("--account", required=True,
                   help="account slug, e.g. personal")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("auth", help="authorise this account")
    a.add_argument("--allow-send", action="store_true",
                   help="also request the send scope")
    a.set_defaults(fn=cmd_auth, needs_service=False)

    w = sub.add_parser("whoami")
    w.set_defaults(fn=cmd_whoami, needs_service=True)

    l = sub.add_parser("list", help="search messages")
    l.add_argument("--query", default="", help="Gmail search syntax")
    l.add_argument("--limit", type=int, default=10)
    l.add_argument("--label", action="append")
    l.set_defaults(fn=cmd_list, needs_service=True)

    r = sub.add_parser("read", help="full message with body")
    r.add_argument("--id", required=True)
    r.set_defaults(fn=cmd_read, needs_service=True)

    t = sub.add_parser("thread", help="whole thread with bodies")
    t.add_argument("--id", required=True)
    t.set_defaults(fn=cmd_thread, needs_service=True)

    d = sub.add_parser("draft", help="save a new draft")
    d.add_argument("--to", required=True)
    d.add_argument("--subject", required=True)
    d.add_argument("--body")
    d.add_argument("--body-file")
    d.add_argument("--cc")
    d.add_argument("--bcc")
    d.set_defaults(fn=cmd_draft, needs_service=True)

    rp = sub.add_parser("reply", help="save a reply draft in a thread")
    rp.add_argument("--to-message", required=True,
                    help="message id being replied to")
    rp.add_argument("--body")
    rp.add_argument("--body-file")
    rp.add_argument("--to", help="override recipient")
    rp.add_argument("--cc")
    rp.set_defaults(fn=cmd_reply, needs_service=True)

    s = sub.add_parser("send", help="send (requires --confirm)")
    s.add_argument("--draft-id")
    s.add_argument("--to")
    s.add_argument("--subject")
    s.add_argument("--body")
    s.add_argument("--body-file")
    s.add_argument("--cc")
    s.add_argument("--bcc")
    s.add_argument("--confirm", action="store_true")
    s.set_defaults(fn=cmd_send, needs_service=True)

    dl = sub.add_parser("drafts", help="list saved drafts")
    dl.add_argument("--limit", type=int, default=20)
    dl.set_defaults(fn=cmd_drafts, needs_service=True)

    m = sub.add_parser("modify", help="add or remove labels")
    m.add_argument("--id", required=True)
    m.add_argument("--add", action="append")
    m.add_argument("--remove", action="append")
    m.set_defaults(fn=cmd_modify, needs_service=True)

    ar = sub.add_parser("archive")
    ar.add_argument("--id", required=True)
    ar.set_defaults(fn=cmd_archive, needs_service=True)

    lb = sub.add_parser("labels")
    lb.set_defaults(fn=cmd_labels, needs_service=True)

    args = p.parse_args()

    if not args.needs_service:
        args.fn(None, args)
        return

    try:
        args.fn(service(args.account), args)
    except HttpError as exc:
        sys.exit(f"Gmail API error ({exc.resp.status}): {exc}")


if __name__ == "__main__":
    main()
