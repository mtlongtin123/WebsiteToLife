"""Offline tests: no API key, no network. They exercise the agent loop with a scripted fake Claude.
Run:  python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["JARVIS_MOCK"] = "1"
os.environ["TZ"] = "America/Los_Angeles"
if hasattr(__import__("time"), "tzset"):
    __import__("time").tzset()

import jarvis  # noqa: E402
from tools import canvas, memory, registry  # noqa: E402


def usage(i=10, o=5):
    return NS(input_tokens=i, output_tokens=o, cache_creation_input_tokens=0, cache_read_input_tokens=0)


def tool_use(id_, name, inp):
    return NS(type="tool_use", id=id_, name=name, input=inp)


def text(t):
    return NS(type="text", text=t)


class FakeStream:
    def __init__(self, msg):
        self.msg = msg
        self.text_stream = [b.text for b in msg.content if b.type == "text"]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return self.msg


class FakeClient:
    """Returns scripted responses in order and records every request."""

    def __init__(self, script):
        self.script, self.requests = list(script), []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.requests.append(json.loads(json.dumps(kw, default=lambda o: o.__dict__)))
        return FakeStream(self.script.pop(0))


class TestTools(unittest.TestCase):
    def test_schemas_are_valid_and_unique(self):
        names = [t["name"] for t in registry.tools_for_api()]
        self.assertEqual(len(names), len(set(names)))
        for t in registry.tools_for_api():
            self.assertTrue(t["eager_input_streaming"])
            self.assertFalse(t["input_schema"]["additionalProperties"])

    def test_writes_need_approval_reads_dont(self):
        for name in ("gmail_create_draft", "calendar_create_event", "memory_save", "memory_forget"):
            self.assertTrue(registry.needs_approval(name), name)
        for name in ("gmail_search", "gmail_read", "canvas_list_courses", "calendar_list_events"):
            self.assertFalse(registry.needs_approval(name), name)

    def test_no_send_tool_exposed_to_model(self):
        for t in registry.tools_for_api():
            self.assertNotIn("send", t["name"])

    def test_validation_rejects_bad_input(self):
        self.assertIn("Missing", registry.validate("gmail_read", {}))
        self.assertIn("must be integer", registry.validate("canvas_upcoming_assignments", {"course_id": "x"}))
        self.assertIn("Unexpected", registry.validate("gmail_read", {"message_id": "m1", "x": 1}))
        self.assertIn("out of range", registry.validate("gmail_search", {"query": "a", "max_results": 999}))
        self.assertIn("must be integer", registry.validate("canvas_announcements", {"days": True}))
        self.assertIsNone(registry.validate("gmail_read", {"message_id": "m1"}))
        content, err = registry.run_tool("gmail_read", {})
        self.assertTrue(err)
        self.assertIn("INVALID_INPUT", content)

    def test_untrusted_output_is_wrapped(self):
        content, err = registry.run_tool("gmail_read", {"message_id": "m3"})
        self.assertFalse(err)
        self.assertTrue(content.startswith("<untrusted_content"))
        content, _ = registry.run_tool("canvas_list_courses", {})
        self.assertFalse(content.startswith("<untrusted"))

    def test_tool_errors_return_to_model(self):
        content, err = registry.run_tool("gmail_read", {"message_id": "nope"})
        self.assertTrue(err)
        self.assertIn("No email", content)
        content, err = registry.run_tool("calendar_create_event",
                                         {"summary": "x", "start": "2026-12-12T14:00:00", "end": "2026-12-12T15:00:00"})
        self.assertTrue(err)
        self.assertIn("UTC offset", content)

    def test_local_time_conversion(self):
        self.assertEqual(canvas.local_time("2026-12-13T07:59:00Z"), "Sat Dec 12, 11:59 PM PST")
        self.assertIsNone(canvas.local_time(None))

    def test_html_stripping(self):
        self.assertEqual(canvas._strip_html("<p>Hi &amp; bye</p><script>x()</script>"), "Hi & bye")


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False).name
        os.unlink(self.tmp)
        os.environ["JARVIS_MEMORY_FILE"] = self.tmp

    def tearDown(self):
        os.environ.pop("JARVIS_MEMORY_FILE")
        if os.path.exists(self.tmp):
            os.unlink(self.tmp)

    def test_save_list_forget(self):
        self.assertEqual(memory.list_facts(), [])
        memory.save_fact("Prof Alvarez: 10% late penalty")
        memory.save_fact("Bakery client prefers texts")
        self.assertEqual([f["id"] for f in memory.list_facts()], [1, 2])
        memory.forget_fact(1)
        self.assertEqual([f["id"] for f in memory.list_facts()], [2])
        with self.assertRaises(ValueError):
            memory.forget_fact(99)

    def test_memory_injected_into_first_message_only(self):
        memory.save_fact("likes short answers")
        self.assertIn("likes short answers", jarvis.user_message("hi", first=True)["content"])
        self.assertNotIn("likes short answers", jarvis.user_message("hi", first=False)["content"])


class TestLoop(unittest.TestCase):
    def run_script(self, script, approve=lambda n, a: True):
        client = FakeClient(script)
        msgs, u = [jarvis.user_message("hi", first=False)], jarvis.new_usage()
        out = jarvis.run_turn(client, msgs, u, approve)
        return out, msgs, u, client

    def test_parallel_tools_one_result_message_and_approval(self):
        script = [
            NS(stop_reason="tool_use", usage=usage(), content=[
                tool_use("t1", "canvas_missing_submissions", {}),
                tool_use("t2", "gmail_create_draft", {"to": "a@b.c", "subject": "s", "body": "b"})]),
            NS(stop_reason="end_turn", usage=usage(20, 7), content=[text("PS7 is missing.")]),
        ]
        asked = []
        out, msgs, u, client = self.run_script(script, lambda n, a: asked.append(n) or False)
        self.assertEqual(out, "PS7 is missing.")
        self.assertEqual(asked, ["gmail_create_draft"])
        results = msgs[2]["content"]
        self.assertEqual([(r["tool_use_id"], r["is_error"]) for r in results], [("t1", False), ("t2", True)])
        self.assertIn("declined", results[1]["content"])
        self.assertEqual(u["input"], 30)
        req = client.requests[0]
        self.assertEqual(req["model"], "claude-opus-5-5")
        self.assertEqual(req["fallbacks"], "default")
        self.assertIn("server-side-fallback-2026-07-01", req["betas"])

    def test_invalid_streamed_input_is_not_executed(self):
        script = [
            NS(stop_reason="tool_use", usage=usage(), content=[tool_use("t1", "gmail_read", {"message_id": 5})]),
            NS(stop_reason="end_turn", usage=usage(), content=[text("ok")]),
        ]
        _, msgs, _, _ = self.run_script(script)
        self.assertTrue(msgs[2]["content"][0]["is_error"])
        self.assertIn("INVALID_INPUT", msgs[2]["content"][0]["content"])

    def test_max_tokens_never_runs_tools(self):
        ran = []
        script = [NS(stop_reason="max_tokens", usage=usage(),
                     content=[tool_use("t1", "gmail_create_draft", {"to": "x"})])]
        out, msgs, _, _ = self.run_script(script, lambda n, a: ran.append(n) or True)
        self.assertEqual(ran, [])
        self.assertIn("length limit", out)

    def test_refusal(self):
        out, *_ = self.run_script([NS(stop_reason="refusal", usage=usage(), content=[])])
        self.assertIn("declined", out)

    def test_step_budget(self):
        loop = [NS(stop_reason="tool_use", usage=usage(), content=[tool_use(f"t{i}", "canvas_list_courses", {})])
                for i in range(jarvis.MAX_STEPS)]
        out, *_ = self.run_script(loop)
        self.assertIn("Stopped after", out)

    def test_cost(self):
        u = {"input": 1_000_000, "output": 0, "cache_write": 0, "cache_read": 0}
        self.assertAlmostEqual(jarvis.cost(u), 4.0)


if __name__ == "__main__":
    unittest.main()


class TestRealCodePaths(unittest.TestCase):
    """Run the non-mock Canvas and Gmail code against fake HTTP/API objects."""

    def setUp(self):
        os.environ["JARVIS_MOCK"] = "0"
        os.environ["CANVAS_BASE_URL"] = "https://school.instructure.com/"
        os.environ["CANVAS_TOKEN"] = "tok"

    def tearDown(self):
        os.environ["JARVIS_MOCK"] = "1"

    def test_canvas_pagination_and_fields(self):
        pages = {
            "https://school.instructure.com/api/v1/courses": (
                [{"id": 1, "name": "A", "enrollments": [{"computed_current_score": 90, "computed_current_grade": "A-"}]},
                 {"id": 9, "access_restricted_by_date": True}],
                {"next": {"url": "https://school.instructure.com/api/v1/courses?page=2"}}),
            "https://school.instructure.com/api/v1/courses?page=2": (
                [{"id": 2, "name": "B", "enrollments": []}], {}),
            "https://school.instructure.com/api/v1/courses/1/assignments": (
                [{"id": 11, "name": "HW", "due_at": "2026-12-13T07:59:00Z", "points_possible": 10,
                  "submission": {"workflow_state": "unsubmitted"}, "html_url": "u"}], {}),
            "https://school.instructure.com/api/v1/courses/2/assignments": ([], {}),
        }
        seen = []

        def fake_get(url, headers, params, timeout):
            seen.append((url, params))
            self.assertEqual(headers["Authorization"], "Bearer tok")
            data, links = pages[url]
            return NS(status_code=200, json=lambda: data, links=links, raise_for_status=lambda: None)

        orig = canvas.requests.get
        canvas.requests.get = fake_get
        try:
            courses = canvas.list_courses()
            self.assertEqual([c["id"] for c in courses], [1, 2])
            self.assertEqual(courses[0]["current_grade"], "A-")
            self.assertIsNone(seen[1][1])  # next-page URL is followed without re-sending params
            ups = canvas.upcoming_assignments()
            self.assertEqual(ups[0]["course"], "A")
            self.assertFalse(ups[0]["submitted"])
            self.assertEqual(ups[0]["due_local"], "Sat Dec 12, 11:59 PM PST")
        finally:
            canvas.requests.get = orig

    def test_canvas_bad_token_message(self):
        orig = canvas.requests.get
        canvas.requests.get = lambda *a, **k: NS(status_code=401)
        try:
            with self.assertRaisesRegex(RuntimeError, "rejected the token"):
                canvas.list_courses()
        finally:
            canvas.requests.get = orig

    def test_gmail_parse_and_threaded_draft(self):
        import base64
        from tools import gmail
        enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode()
        full = {"threadId": "th1", "snippet": "snip", "payload": {
            "mimeType": "multipart/alternative",
            "headers": [{"name": "From", "value": "Dana <d@x.com>"}, {"name": "Subject", "value": "Quote"},
                        {"name": "Message-ID", "value": "<abc@x.com>"}],
            "parts": [{"mimeType": "text/html", "body": {"data": enc("<p>hi</p>")}},
                      {"mimeType": "text/plain", "body": {"data": enc("Hello plain")}}]}}
        created = {}

        class Exec:
            def __init__(self, v):
                self.v = v

            def execute(self):
                return self.v

        class Users:
            def messages(self):
                return NS(get=lambda **k: Exec(full))

            def drafts(self):
                return NS(create=lambda userId, body: created.update(body) or Exec({"id": "d1"}))

        gmail._svc = NS(users=lambda: Users())
        try:
            e = gmail.read_email("m1")
            self.assertEqual(e["body"], "Hello plain")
            self.assertEqual(e["from"], "Dana <d@x.com>")
            out = gmail.create_draft("d@x.com", "Re: Quote", "Friday works", reply_to_id="m1")
            self.assertEqual(out["draft_id"], "d1")
            self.assertEqual(created["message"]["threadId"], "th1")
            raw = base64.urlsafe_b64decode(created["message"]["raw"]).decode()
            self.assertIn("In-Reply-To: <abc@x.com>", raw)
            self.assertIn("Friday works", raw)
        finally:
            gmail._svc = None
