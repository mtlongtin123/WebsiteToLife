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
