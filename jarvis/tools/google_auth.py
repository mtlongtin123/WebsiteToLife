"""One Google sign-in shared by Gmail and Calendar.

Local use: credentials.json (OAuth Desktop client) -> browser sign-in -> token.json.
Headless use (cron / GitHub Actions): put the contents of token.json in the GOOGLE_TOKEN_JSON
environment variable. The refresh token inside it keeps working without a browser.
"""
import json
import os
import sys

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",   # drafts, plus code-only email-to-self
    "https://www.googleapis.com/auth/calendar.events",  # read events, create study blocks
]
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN_PATH = os.path.join(HERE, "token.json")
CLIENT_PATH = os.path.join(HERE, "credentials.json")
_creds = None


def get_credentials():
    global _creds
    if _creds and _creds.valid:
        return _creds
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    creds = None
    if os.getenv("GOOGLE_TOKEN_JSON"):
        creds = Credentials.from_authorized_user_info(json.loads(os.environ["GOOGLE_TOKEN_JSON"]), SCOPES)
    elif os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)

    # A token from an older version of Jarvis may lack newer scopes (e.g. Calendar): sign in again.
    if creds and not creds.has_scopes(SCOPES):
        creds = None

    if creds and not creds.valid and creds.expired and creds.refresh_token:
        creds.refresh(Request())

    if not creds or not creds.valid:
        if not sys.stdin.isatty() or os.getenv("GOOGLE_TOKEN_JSON"):
            raise RuntimeError("Google sign-in needed. Run `python jarvis.py --doctor` on your own computer.")
        if not os.path.exists(CLIENT_PATH):
            raise RuntimeError("credentials.json not found. See README -> Connect Gmail and Calendar.")
        from google_auth_oauthlib.flow import InstalledAppFlow
        creds = InstalledAppFlow.from_client_secrets_file(CLIENT_PATH, SCOPES).run_local_server(port=0)

    if not os.getenv("GOOGLE_TOKEN_JSON"):
        with open(TOKEN_PATH, "w") as f:
            f.write(creds.to_json())
    _creds = creds
    return creds


def service(name: str, version: str):
    from googleapiclient.discovery import build
    return build(name, version, credentials=get_credentials(), cache_discovery=False)
