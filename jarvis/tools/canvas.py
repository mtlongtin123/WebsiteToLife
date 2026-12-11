"""Canvas LMS tools. Read-only: Jarvis can look at coursework but never submit or change anything.

Canvas REST docs: https://canvas.instructure.com/doc/api/
Auth: a personal access token (Canvas -> Account -> Settings -> New Access Token).
"""
import os

import requests

from .mock import MOCK_CANVAS


def _mock() -> bool:
    return os.getenv("JARVIS_MOCK") == "1"


def _get(path: str, params: dict | None = None) -> list | dict:
    """GET a Canvas endpoint, following pagination (Canvas uses the HTTP Link header)."""
    base = os.environ["CANVAS_BASE_URL"].rstrip("/")
    headers = {"Authorization": f"Bearer {os.environ['CANVAS_TOKEN']}"}
    url = f"{base}/api/v1{path}"
    params = {"per_page": 50, **(params or {})}
    results: list = []
    while url:
        r = requests.get(url, headers=headers, params=params, timeout=20)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):
            return data
        results.extend(data)
        url = r.links.get("next", {}).get("url")
        params = None  # the "next" URL already carries the query string
    return results


def list_courses() -> list[dict]:
    """Active courses with the student's current score."""
    if _mock():
        return MOCK_CANVAS["courses"]
    courses = _get("/courses", {"enrollment_state": "active", "include[]": "total_scores"})
    out = []
    for c in courses:
        enr = (c.get("enrollments") or [{}])[0]
        out.append({
            "id": c["id"],
            "name": c.get("name"),
            "current_score": enr.get("computed_current_score"),
            "current_grade": enr.get("computed_current_grade"),
        })
    return out


def upcoming_assignments(course_id: int | None = None) -> list[dict]:
    """Upcoming assignments (one course, or all active courses) with submission status."""
    if _mock():
        items = MOCK_CANVAS["assignments"]
        return [a for a in items if course_id is None or a["course_id"] == course_id]
    course_ids = [course_id] if course_id else [c["id"] for c in list_courses()]
    out = []
    for cid in course_ids:
        for a in _get(f"/courses/{cid}/assignments",
                      {"bucket": "upcoming", "include[]": "submission", "order_by": "due_at"}):
            sub = a.get("submission") or {}
            out.append({
                "course_id": cid,
                "name": a.get("name"),
                "due_at": a.get("due_at"),
                "points_possible": a.get("points_possible"),
                "submitted": sub.get("workflow_state") in ("submitted", "graded"),
                "url": a.get("html_url"),
            })
    return sorted(out, key=lambda a: a["due_at"] or "9999")


def missing_submissions() -> list[dict]:
    """Assignments that are past due and not submitted."""
    if _mock():
        return MOCK_CANVAS["missing"]
    return [
        {"course_id": a.get("course_id"), "name": a.get("name"),
         "due_at": a.get("due_at"), "url": a.get("html_url")}
        for a in _get("/users/self/missing_submissions")
    ]
