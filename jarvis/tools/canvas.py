"""Canvas LMS tools. Read-only: Jarvis can look at coursework but can't submit or change anything.

Canvas REST docs: https://canvas.instructure.com/doc/api/
Auth: a personal access token (Canvas -> Account -> Settings -> New Access Token).
"""
import datetime as dt
import html
import os
import re

import requests

from .mock import MOCK_CANVAS


def _mock() -> bool:
    return os.getenv("JARVIS_MOCK") == "1"


def local_time(iso: str | None) -> str | None:
    """Canvas returns UTC. Convert to the machine's local zone so the model doesn't have to."""
    if not iso:
        return None
    t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    return t.strftime("%a %b %d, %I:%M %p %Z")


def _strip_html(s: str | None) -> str:
    s = re.sub(r"<(script|style).*?</\1>", "", s or "", flags=re.S | re.I)
    s = re.sub(r"<br\s*/?>|</p>|</li>", "\n", s, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def _get(path: str, params: dict | list | None = None) -> list | dict:
    """GET a Canvas endpoint, following pagination (Canvas uses the HTTP Link header)."""
    base = os.environ["CANVAS_BASE_URL"].rstrip("/")
    headers = {"Authorization": f"Bearer {os.environ['CANVAS_TOKEN']}"}
    url = f"{base}/api/v1{path}"
    if isinstance(params, dict):
        params = list(params.items())
    params = [("per_page", 50), *(params or [])]
    results: list = []
    for _ in range(20):  # page cap
        r = requests.get(url, headers=headers, params=params, timeout=20)
        if r.status_code == 401:
            raise RuntimeError("Canvas rejected the token (401). Make a new one in Canvas settings.")
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):
            return data
        results.extend(data)
        url = r.links.get("next", {}).get("url")
        params = None  # the "next" URL already carries the query string
        if not url:
            break
    return results


def whoami() -> str:
    return _get("/users/self")["name"]


def list_courses() -> list[dict]:
    if _mock():
        return MOCK_CANVAS["courses"]
    courses = _get("/courses", {"enrollment_state": "active", "include[]": "total_scores"})
    out = []
    for c in courses:
        if c.get("access_restricted_by_date"):
            continue
        enr = (c.get("enrollments") or [{}])[0]
        out.append({"id": c["id"], "name": c.get("name"),
                    "current_score": enr.get("computed_current_score"),
                    "current_grade": enr.get("computed_current_grade")})
    return out


def upcoming_assignments(course_id: int | None = None) -> list[dict]:
    if _mock():
        items = MOCK_CANVAS["assignments"]
        items = [a for a in items if course_id is None or a["course_id"] == course_id]
    else:
        courses = {c["id"]: c["name"] for c in list_courses()}
        ids = [course_id] if course_id else list(courses)
        items = []
        for cid in ids:
            for a in _get(f"/courses/{cid}/assignments",
                          {"bucket": "upcoming", "include[]": "submission", "order_by": "due_at"}):
                sub = a.get("submission") or {}
                items.append({"course_id": cid, "course": courses.get(cid), "assignment_id": a["id"],
                              "name": a.get("name"), "due_at": a.get("due_at"),
                              "points_possible": a.get("points_possible"),
                              "submitted": sub.get("workflow_state") in ("submitted", "graded"),
                              "url": a.get("html_url")})
    items = sorted(items, key=lambda a: a["due_at"] or "9999")
    return [{**a, "due_local": local_time(a["due_at"])} for a in items]


def missing_submissions() -> list[dict]:
    if _mock():
        items = MOCK_CANVAS["missing"]
    else:
        items = [{"course_id": a.get("course_id"), "assignment_id": a.get("id"), "name": a.get("name"),
                  "due_at": a.get("due_at"), "points_possible": a.get("points_possible"),
                  "url": a.get("html_url")}
                 for a in _get("/users/self/missing_submissions")]
    return [{**a, "due_local": local_time(a["due_at"])} for a in items]


def assignment_details(course_id: int, assignment_id: int) -> dict:
    """The assignment's instructions, as plain text."""
    if _mock():
        a = MOCK_CANVAS["details"].get(assignment_id)
        if not a:
            raise ValueError(f"No assignment {assignment_id} in course {course_id}")
        return a
    a = _get(f"/courses/{course_id}/assignments/{assignment_id}")
    return {"name": a.get("name"), "due_local": local_time(a.get("due_at")),
            "points_possible": a.get("points_possible"),
            "submission_types": a.get("submission_types"),
            "instructions": _strip_html(a.get("description"))[:6000], "url": a.get("html_url")}


def announcements(days: int = 7) -> list[dict]:
    if _mock():
        return MOCK_CANVAS["announcements"]
    courses = list_courses()
    if not courses:
        return []
    start = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    params = [("start_date", start), *[("context_codes[]", f"course_{c['id']}") for c in courses]]
    return [{"course": a.get("context_code"), "title": a.get("title"),
             "posted": local_time(a.get("posted_at")), "message": _strip_html(a.get("message"))[:1500]}
            for a in _get("/announcements", params)]
