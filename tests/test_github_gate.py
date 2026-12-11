import sys
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from github_gate import CONTEXT, SIGNAL, GateError, count_patch, gate


class GitHubGateTests(unittest.TestCase):
    def setUp(self):
        self.repo = "demo/principle"
        self.head, self.base = "a" * 40, "b" * 40
        self.pr = {
            "number": 1, "state": "open", "author_association": "OWNER", "changed_files": 1,
            "additions": 2, "deletions": 0, "head": {"sha": self.head, "ref": "branch",
            "repo": {"full_name": self.repo}}, "base": {"sha": self.base, "ref": "main",
            "repo": {"full_name": self.repo}}}
        self.run = {"event": "pull_request", "status": "completed", "conclusion": "success",
                    "head_repository": {"full_name": self.repo}, "workflow_id": 12, "path": SIGNAL,
                    "head_sha": self.head, "head_branch": "branch", "pull_requests": [self.pr]}
        self.event = {"action": "completed", "repository": {"full_name": self.repo,
                      "default_branch": "main"}, "workflow_run": self.run}
        self.comp = {"base_commit": {"sha": self.base}, "merge_base_commit": {"sha": self.base},
                     "files": [{"filename": "money.py", "status": "added",
                                "patch": "@@ -0,0 +1,2 @@\n+def total(a, b):\n+    return a * b",
                                "additions": 2, "deletions": 0}]}
        self.result = {"base_sha": self.base, "head_sha": self.head, "verdict": "pass", "findings": []}
        self.review = Mock(return_value=self.result)
        self.summary = Mock()
        self.statuses = []

    def api(self, path, body=None):
        if path == "/actions/workflows/pr-signal.yml":
            return {"id": 12}
        if path == "/pulls/1":
            return deepcopy(self.pr)
        if path == f"/commits/{self.head}/pulls?per_page=100":
            return [self.pr]
        if path == f"/compare/{self.base}...{self.head}?per_page=1":
            return self.comp
        if path == f"/statuses/{self.head}":
            self.assertEqual(body["context"], CONTEXT)
            self.statuses.append(body["state"])
            return {}
        self.fail("Unexpected endpoint " + path)

    def invoke(self):
        return gate(self.event, self.repo, "https://github.com/demo/principle/actions/runs/1",
                    self.api, self.review, self.summary)

    def test_complete_review_passes(self):
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(self.statuses, ["pending", "success"])
        self.assertIn("+++ b/money.py", self.review.call_args.kwargs["diff"])

    def test_empty_event_pr_list_is_resolved_via_github(self):
        self.run["pull_requests"] = []
        self.assertEqual(self.invoke(), 0)

    def test_violation_is_failure_with_location(self):
        self.result.update(verdict="fail", findings=[{"path": "money.py", "line": 2, "reason": "untrusted text"}])
        self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.statuses, ["pending", "failure"])
        self.assertIn("money.py:2", self.summary.call_args.args[0])
        self.assertNotIn("untrusted text", self.summary.call_args.args[0])

    def test_truncated_patch_cannot_pass(self):
        self.comp["files"][0]["patch"] = "@@ -0,0 +1,2 @@\n+first"
        with self.assertRaises(GateError):
            self.invoke()
        self.review.assert_not_called()
        self.assertEqual(self.statuses, ["pending", "error"])

    def test_missing_file_cannot_pass(self):
        self.pr["changed_files"] = 2
        with self.assertRaises(GateError):
            self.invoke()
        self.review.assert_not_called()

    def test_outdated_branch_cannot_pass(self):
        self.comp["merge_base_commit"]["sha"] = "c" * 40
        with self.assertRaises(GateError):
            self.invoke()
        self.review.assert_not_called()

    def test_wrong_workflow_and_forks_never_spend(self):
        for key, value in (("workflow_id", 99), ("head_repository", {"full_name": "fork/demo"})):
            with self.subTest(key=key):
                old = self.run[key]
                self.run[key] = value
                with self.assertRaises(GateError):
                    self.invoke()
                self.run[key] = old
        self.review.assert_not_called()
        self.assertEqual(self.statuses, [])

    def test_changed_head_never_gets_old_verdict(self):
        def advance_head(**kwargs):
            self.pr["head"]["sha"] = "d" * 40
            return self.result
        self.review.side_effect = advance_head
        with self.assertRaises(GateError):
            self.invoke()
        self.assertEqual(self.statuses, ["pending", "error"])

    def test_missing_verdict_is_an_infrastructure_error(self):
        self.review.side_effect = RuntimeError("test exception")
        with self.assertRaises(RuntimeError):
            self.invoke()
        self.assertEqual(self.statuses, ["pending", "error"])

    def test_multi_hunk_and_no_newline_markers(self):
        self.assertEqual(count_patch("@@ -1 +1 @@\n-a\n+b\n@@ -7,2 +7,2 @@ f\n c\n-d\n+e\n"
                                     "\\ No newline at end of file"), (2, 2))


if __name__ == "__main__":
    unittest.main()
