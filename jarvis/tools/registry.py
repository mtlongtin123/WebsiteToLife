"""Tool registry: the JSON schemas Claude sees, mapped to the Python functions that run them.

Lesson: the `description` fields are prompts. Claude decides WHEN to call a tool entirely from
its name and description, so write them like you're briefing a new intern.
"""
import json

from . import canvas, gmail

# name -> (function, requires_human_approval)
HANDLERS = {
    "canvas_list_courses": (lambda **_: canvas.list_courses(), False),
    "canvas_upcoming_assignments": (lambda course_id=None: canvas.upcoming_assignments(course_id), False),
    "canvas_missing_submissions": (lambda **_: canvas.missing_submissions(), False),
    "gmail_search": (lambda query, max_results=10: gmail.search_emails(query, max_results), False),
    "gmail_read": (lambda message_id: gmail.read_email(message_id), False),
    "gmail_create_draft": (lambda to, subject, body: gmail.create_draft(to, subject, body), True),
}

# Tool outputs that contain text written by other people get wrapped so the model can tell
# data from instructions. This is a mitigation, not a guarantee -- the real defense is that
# no tool here can send, delete, or submit anything.
UNTRUSTED = {"gmail_search", "gmail_read"}

TOOLS = [
    {
        "name": "canvas_list_courses",
        "description": "List the student's active Canvas courses with course id and current grade/score. "
                       "Call this first when you need course ids or a grade overview.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "canvas_upcoming_assignments",
        "description": "Upcoming Canvas assignments sorted by due date, with whether each is already submitted. "
                       "Omit course_id to get all courses.",
        "input_schema": {
            "type": "object",
            "properties": {"course_id": {"type": "integer", "description": "Canvas course id (optional)"}},
        },
    },
    {
        "name": "canvas_missing_submissions",
        "description": "Assignments that are past due and were never submitted. Use for 'what am I behind on'.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "gmail_search",
        "description": "Search the user's Gmail using Gmail query syntax (e.g. 'is:unread newer_than:3d', "
                       "'from:@school.edu', 'subject:interview'). Returns id, sender, subject, date, snippet.",
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 25},
            },
            "required": ["query"],
        },
    },
    {
        "name": "gmail_read",
        "description": "Read the full body of one email by id (from gmail_search). Only open emails that matter.",
        "input_schema": {
            "type": "object",
            "properties": {"message_id": {"type": "string"}},
            "required": ["message_id"],
        },
    },
    {
        "name": "gmail_create_draft",
        "description": "Create a Gmail DRAFT reply for the user to review. It is never sent automatically. "
                       "The user is asked to approve before the draft is created.",
        "input_schema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "subject": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["to", "subject", "body"],
        },
    },
]


def needs_approval(name: str) -> bool:
    return HANDLERS.get(name, (None, False))[1]


def run_tool(name: str, args: dict) -> tuple[str, bool]:
    """Execute a tool. Returns (content, is_error). Errors go back to Claude so it can recover."""
    if name not in HANDLERS:
        return f"Unknown tool: {name}", True
    fn, _ = HANDLERS[name]
    try:
        result = json.dumps(fn(**args), indent=1, default=str)
    except Exception as e:  # noqa: BLE001 - surface every tool failure to the model
        return f"{type(e).__name__}: {e}", True
    if name in UNTRUSTED:
        result = f"<untrusted_email_content>\n{result}\n</untrusted_email_content>"
    return result, False
