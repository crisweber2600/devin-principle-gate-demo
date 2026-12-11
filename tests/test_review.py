import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import review


BASE, HEAD = "a" * 40, "b" * 40
DIFF = """diff --git a/money.py b/money.py
--- a/money.py
+++ b/money.py
@@ -2,2 +2,3 @@
 # prices
-def total(): ...
+def total(unit, count):
+    return int(float(unit) * count)
"""
ENV = {"DEVIN_ORG_ID": "org-test", "DEVIN_API_KEY": "test-only",
       "DEVIN_PLAYBOOK_ID": "playbook-test"}
CREATED = {"session_id": "session123", "url": "https://app.devin.ai/sessions/session123"}


def output(verdict="pass"):
    findings = [] if verdict == "pass" else [
        {"path": "money.py", "line": 4, "reason": "float(unit) can lose a cent."}
    ]
    return {"verdict": verdict, "findings": findings, "base_sha": BASE, "head_sha": HEAD}


def finished(verdict="pass"):
    return {"session_id": "devin-session123", "status": "running", "status_detail": "finished",
            "playbook_id": "playbook-test", "structured_output": output(verdict)}


def run_session(session, env=ENV):
    with patch.dict(os.environ, env, clear=True), \
            patch.object(review, "request", side_effect=[CREATED, session]) as request, \
            contextlib.redirect_stderr(io.StringIO()):
        report = review.run_review(base_sha=BASE, head_sha=HEAD, diff=DIFF)
        return report, request


class ReviewTests(unittest.TestCase):
    def test_both_verdicts_and_request_contract(self):
        for verdict in ("pass", "fail"):
            with self.subTest(verdict=verdict):
                report, request = run_session(finished(verdict))
                self.assertEqual(report["verdict"], verdict)
                self.assertEqual(request.call_args_list[1].args[0].split("/")[-1],
                                 "devin-session123")
                payload = request.call_args_list[0].args[1]
                self.assertEqual(payload["playbook_id"], ENV["DEVIN_PLAYBOOK_ID"])
                self.assertTrue(payload["structured_output_required"])
                self.assertEqual(payload["structured_output_schema"], review.SCHEMA)

    def test_rejects_stale_or_inconsistent_verdicts(self):
        for revision in ({"head_sha": BASE}, {"base_sha": HEAD}, {"verdict": "fail"},
                         {"verdict": "approve"}, {"findings": output("fail")["findings"]},
                         {"findings": None}, {"extra": True}):
            with self.subTest(revision=revision), self.assertRaises(review.ReviewError):
                review.verdict_for({**output(), **revision}, BASE, HEAD, set())

    def test_finding_requires_added_head_line_and_readable_reason(self):
        changes = review.added_lines(DIFF)
        self.assertEqual(changes, {("money.py", 3), ("money.py", 4)})
        for revision in ({"line": 2}, {"line": True}, {"path": "other.py"},
                         {"reason": " "}, {"reason": "a\nb"}):
            value = output("fail")
            value["findings"][0].update(revision)
            with self.subTest(revision=revision), self.assertRaises(review.ReviewError):
                review.verdict_for(value, BASE, HEAD, changes)

    def test_rejects_incomplete_and_wrong_session(self):
        for revision in ({"playbook_id": "other"}, {"session_id": "other"},
                         {"structured_output": None}, {"status": "exit", "status_detail": None},
                         {"status": "error"}, {"status_detail": "waiting_for_user"},
                         {"status_detail": "waiting_for_approval"}):
            with self.subTest(revision=revision), self.assertRaises(review.ReviewError):
                run_session({**finished(), **revision})

    def test_verifies_invocation_on_skill_fallback(self):
        env = {**ENV, "DEVIN_PLAYBOOK_ID": "", "DEVIN_SKILL_NAME": "money-review",
               "DEVIN_SKILL_REPO": "github.com/demo/repo"}
        invocation = {"repo_origin": "https://github.com/demo/repo.git", "skill_name": "money-review",
                      "skill_rel_path": ".agents/skills/money-review/SKILL.md"}
        session = {**finished(), "skills": [invocation]}
        report, request = run_session(session, env)
        self.assertEqual(report["verdict"], "pass")
        self.assertNotIn("playbook_id", request.call_args_list[0].args[1])
        with self.assertRaises(review.ReviewError):
            run_session({**session, "skills": [{**invocation, "repo_origin": "other/repo"}]}, env)

    def test_billing_quota_error_is_identified_without_echoing_private_detail(self):
        problems = [
            ({"error_code": "billing_restricted", "detail": "Secret text. Error: out_of_quota"}, True),
            ({"error_code": "access_denied", "detail": "Secret text. Error: out_of_quota"}, False),
            ({"error_code": "billing_restricted", "detail": "Secret text."}, False),
        ]
        for problem, identifies_quota in problems:
            response = json.dumps(problem).encode() + b"\n403"
            with self.subTest(problem=problem), \
                    patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, response, b"")), \
                    self.assertRaises(review.ReviewError) as caught:
                review.request("https://api.devin.ai/v3/organizations/test/sessions", {"prompt": "x"})
            self.assertEqual("out of quota" in str(caught.exception), identifies_quota)
            self.assertNotIn("Secret text", str(caught.exception))

    def test_session_create_is_not_retried_and_errors_exclude_response_body(self):
        error = subprocess.CompletedProcess([], 0, b'{"secret":"do-not-log"}\n503', b"")
        with patch.object(subprocess, "run", return_value=error) as curl, \
                self.assertRaises(review.ReviewError) as caught:
            review.request("https://api.devin.ai/v3/organizations/test/sessions", {"prompt": "x"})
        self.assertEqual(curl.call_count, 1)
        self.assertNotIn("do-not-log", str(caught.exception))
        self.assertEqual(json.loads(curl.call_args.kwargs["input"]), {"prompt": "x"})
        args = curl.call_args.args[0]
        self.assertIn("%DEVIN_API_KEY", args)
        self.assertNotIn("test-only", args)


if __name__ == "__main__":
    unittest.main()
