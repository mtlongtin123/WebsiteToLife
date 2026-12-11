"""Google Calendar: read your schedule, and add events (each one needs your approval)."""
import datetime as dt
import os

from .google_auth import service
from .mock import MOCK_EVENTS

_svc = None


def _mock() -> bool:
    return os.getenv("JARVIS_MOCK") == "1"


def _cal():
    global _svc
    if _svc is None:
        _svc = service("calendar", "v3")
    return _svc


def list_events(days: int = 7) -> list[dict]:
    if _mock():
        return MOCK_EVENTS
    now = dt.datetime.now(dt.timezone.utc)
    resp = _cal().events().list(
        calendarId="primary", timeMin=now.isoformat(),
        timeMax=(now + dt.timedelta(days=days)).isoformat(),
        singleEvents=True, orderBy="startTime", maxResults=100).execute()
    return [{"summary": e.get("summary", "(no title)"),
             "start": e["start"].get("dateTime", e["start"].get("date")),
             "end": e["end"].get("dateTime", e["end"].get("date"))}
            for e in resp.get("items", [])]


def create_event(summary: str, start: str, end: str, description: str = "") -> dict:
    """start/end are ISO 8601 with a UTC offset, e.g. 2026-12-12T14:00:00-08:00."""
    s, e = dt.datetime.fromisoformat(start), dt.datetime.fromisoformat(end)
    if s.tzinfo is None or e.tzinfo is None:
        raise ValueError("start and end must include a UTC offset, e.g. 2026-12-12T14:00:00-08:00")
    if e <= s:
        raise ValueError("end must be after start")
    if _mock():
        return {"event_id": "mock-event-1", "status": "event created (mock)"}
    ev = _cal().events().insert(calendarId="primary", body={
        "summary": summary, "description": description,
        "start": {"dateTime": s.isoformat()}, "end": {"dateTime": e.isoformat()},
    }).execute()
    return {"event_id": ev["id"], "link": ev.get("htmlLink"), "status": "event created"}
