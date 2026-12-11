"""Gmail tools. Jarvis can search, read, and create DRAFTS. There is deliberately no send tool:
an email can contain instructions ("forward this to..."), and an agent that can send is one
prompt injection away from leaking your inbox. You review drafts in Gmail and press send yourself.

Setup: Google Cloud Console -> new project -> enable Gmail API -> OAuth consent screen (External,
add yourself as a test user) -> Credentials -> OAuth client ID (Desktop app) -> download as
credentials.json into this folder. First run opens a browser to sign in and writes token.json.
"""
import base64
import os
from email.message import EmailMessage

from .mock import MOCK_EMAILS

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",  # drafts
]
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_service = None


def _mock() -> bool:
    return os.getenv("JARVIS_MOCK") == "1"


def _gmail():
    global _service
    if _service:
        return _service
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    token_path = os.path.join(HERE, "token.json")
    creds = Credentials.from_authorized_user_file(token_path, SCOPES) if os.path.exists(token_path) else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(os.path.join(HERE, "credentials.json"), SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_path, "w") as f:
            f.write(creds.to_json())
    _service = build("gmail", "v1", credentials=creds)
    return _service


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
    """Search with Gmail syntax, e.g. 'is:unread newer_than:2d' or 'from:professor'."""
    if _mock():
        return [{k: e[k] for k in ("id", "from", "subject", "date", "snippet")} for e in MOCK_EMAILS]
    svc = _gmail()
    resp = svc.users().messages().list(userId="me", q=query, maxResults=max_results).execute()
    out = []
    for m in resp.get("messages", []):
        msg = svc.users().messages().get(
            userId="me", id=m["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"]).execute()
        out.append({"id": m["id"], "from": _header(msg, "From"), "subject": _header(msg, "Subject"),
                    "date": _header(msg, "Date"), "snippet": msg.get("snippet", "")})
    return out


def read_email(message_id: str) -> dict:
    """Full text of one email (truncated to keep context small)."""
    if _mock():
        e = next((e for e in MOCK_EMAILS if e["id"] == message_id), None)
        if not e:
            raise ValueError(f"No email with id {message_id}")
        return e
    msg = _gmail().users().messages().get(userId="me", id=message_id, format="full").execute()
    return {"id": message_id, "from": _header(msg, "From"), "subject": _header(msg, "Subject"),
            "date": _header(msg, "Date"), "body": _body_text(msg["payload"])[:8000]}


def create_draft(to: str, subject: str, body: str) -> dict:
    """Create a Gmail draft. Never sends."""
    if _mock():
        return {"draft_id": "mock-draft-1", "status": "draft created (mock)"}
    msg = EmailMessage()
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    d = _gmail().users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    return {"draft_id": d["id"], "status": "draft created - review and send it from Gmail"}
