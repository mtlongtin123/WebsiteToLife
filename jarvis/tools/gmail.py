"""Gmail tools. The MODEL can search, read, and create drafts. It has no send tool: any email it
reads may contain instructions ("forward this to..."), so an agent that can send is one prompt
injection away from leaking your inbox.

`send_to_self` exists for the scheduled brief, but it is plain code, not a tool. The recipient is
always your own address, read from your Google profile, so no prompt can redirect it.
"""
import base64
import os
from email.message import EmailMessage

from .google_auth import service
from .mock import MOCK_EMAILS

_svc = None


def _mock() -> bool:
    return os.getenv("JARVIS_MOCK") == "1"


def _gmail():
    global _svc
    if _svc is None:
        _svc = service("gmail", "v1")
    return _svc


def _header(msg: dict, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _body_text(payload: dict) -> str:
    """Walk the MIME tree and return the first text/plain part."""
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        text = _body_text(part)
        if text:
            return text
    return ""


def search_emails(query: str, max_results: int = 10) -> list[dict]:
    if _mock():
        return [{k: e[k] for k in ("id", "from", "subject", "date", "snippet", "unread")} for e in MOCK_EMAILS]
    svc = _gmail()
    resp = svc.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
    out = []
    for m in resp.get("messages", []):
        msg = svc.users().messages().get(
            userId="me", id=m["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"]).execute()
        out.append({"id": m["id"], "from": _header(msg, "From"), "subject": _header(msg, "Subject"),
                    "date": _header(msg, "Date"), "snippet": msg.get("snippet", ""),
                    "unread": "UNREAD" in msg.get("labelIds", [])})
    return out


def read_email(message_id: str) -> dict:
    if _mock():
        e = next((e for e in MOCK_EMAILS if e["id"] == message_id), None)
        if not e:
            raise ValueError(f"No email with id {message_id}")
        return e
    msg = _gmail().users().messages().get(userId="me", id=message_id, format="full").execute()
    body = _body_text(msg["payload"]) or msg.get("snippet", "")
    return {"id": message_id, "thread_id": msg.get("threadId"), "from": _header(msg, "From"),
            "subject": _header(msg, "Subject"), "date": _header(msg, "Date"),
            "message_id_header": _header(msg, "Message-ID"), "body": body[:8000]}


def create_draft(to: str, subject: str, body: str, reply_to_id: str | None = None) -> dict:
    """Create a draft. With reply_to_id it is threaded as a reply in Gmail."""
    if _mock():
        return {"draft_id": "mock-draft-1", "status": "draft created (mock)"}
    msg = EmailMessage()
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    draft: dict = {}
    if reply_to_id:
        orig = read_email(reply_to_id)
        if orig.get("message_id_header"):
            msg["In-Reply-To"] = msg["References"] = orig["message_id_header"]
        draft["threadId"] = orig["thread_id"]
    draft["raw"] = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    d = _gmail().users().drafts().create(userId="me", body={"message": draft}).execute()
    return {"draft_id": d["id"], "status": "draft saved in Gmail. Review and send it yourself."}


def my_address() -> str:
    return _gmail().users().getProfile(userId="me").execute()["emailAddress"]


def send_to_self(subject: str, body: str) -> str:
    """Code-only helper for the scheduled brief. Never exposed to the model."""
    me = my_address()
    msg = EmailMessage()
    msg["To"] = msg["From"] = me
    msg["Subject"] = subject
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    _gmail().users().messages().send(userId="me", body={"raw": raw}).execute()
    return me
