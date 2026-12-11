"""Publish the Devin review status from a trusted workflow_run event."""
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys

# -I excludes the script directory. Only add this already trusted checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent))

CONTEXT = "devin/principle-review"
SIGNAL = ".github/workflows/pr-signal.yml"
SHA = re.compile(r"[0-9a-f]{40}")
PATH = re.compile(r"(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+")
HUNK = re.compile(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@(?: .*)?")
MAX_BYTES = 48 * 1024


class GateError(Exception):
    """Only fixed diagnostic messages may be used here."""


def require(condition, message):
    if not condition:
        raise GateError(message)


def sha(value):
    require(isinstance(value, str) and SHA.fullmatch(value), "Invalid commit SHA.")
    return value


def github(repo, endpoint, body=None):
    require(re.fullmatch(r"[\w.-]+/[\w.-]+", repo), "Invalid GitHub repository.")
    token = os.environ.get("GITHUB_TOKEN", "")
    require(token and not any(c.isspace() for c in token), "Missing GitHub Actions credential.")
    cmd = ["curl", "--disable", "--silent", "--fail", "--proto", "=https",
           "--connect-timeout", "10", "--max-time", "30", "--max-filesize", "8388608",
           "--header", "@-", "--header", "Accept: application/vnd.github+json",
           "--header", "X-GitHub-Api-Version: 2022-11-28"]
    if body is None:
        cmd.extend(["--retry", "2", "--retry-max-time", "45"])
    else:
        cmd.extend(["--header", "Content-Type: application/json",
                    "--data-binary", json.dumps(body, ensure_ascii=True)])
    cmd.append("https://api.github.com/repos/" + repo + endpoint)
    child_env = {k: v for k, v in os.environ.items()
                 if k not in {"GITHUB_TOKEN", "DEVIN_API_KEY"}}
    proc = subprocess.run(cmd, input=("Authorization: Bearer " + token + "\n").encode(),
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=child_env)
    require(proc.returncode == 0, f"GitHub request failed (curl exit {proc.returncode}).")
    try:
        return json.loads(proc.stdout)
    except ValueError:
        raise GateError("GitHub returned invalid JSON.") from None


def resolve_pr(event, repo, api):
    run = event["workflow_run"]
    require(event["action"] == "completed" and event["repository"]["full_name"] == repo
            and event["repository"]["default_branch"] == "main"
            and run["event"] == "pull_request" and run["status"] == "completed"
            and run["head_repository"]["full_name"] == repo,
            "Only same-repository PR signals targeting main are eligible.")
    require(run["workflow_id"] == api("/actions/workflows/pr-signal.yml")["id"]
            and run["path"].split("@", 1)[0] == SIGNAL,
            "Unexpected source workflow.")
    head = sha(run["head_sha"])
    candidates = run.get("pull_requests") or api(f"/commits/{head}/pulls?per_page=100")
    matches = [p["number"] for p in candidates if p["head"]["sha"] == head
               and p["base"]["ref"] == "main" and p.get("state", "open") == "open"]
    require(len(matches) == 1 and type(matches[0]) is int and matches[0] > 0,
            "No unique open PR is associated with the signal commit.")
    number = matches[0]
    pr = api(f"/pulls/{number}")
    require(pr["number"] == number and pr["state"] == "open"
            and pr["head"]["repo"]["full_name"] == pr["base"]["repo"]["full_name"] == repo
            and pr["head"]["ref"] == run["head_branch"] and pr["head"]["sha"] == head
            and pr["base"]["ref"] == "main"
            and pr["author_association"] in {"MEMBER", "OWNER", "COLLABORATOR"},
            "Stale PR or contributor outside this repository's trust boundary.")
    sha(pr["base"]["sha"])
    return pr


def count_patch(patch):
    """Reject truncated hunks, omitted content and unsupported patch formats."""
    plus = minus = 0
    before = after = None
    for line in patch.removesuffix("\n").split("\n"):
        match = HUNK.fullmatch(line)
        if match:
            require(before in (None, 0) and after in (None, 0), "Incomplete diff hunk.")
            before, after = (int(count) if count is not None else 1 for count in match.groups())
            continue
        require(before is not None, "Missing unified diff hunk.")
        if line == r"\ No newline at end of file":
            continue
        require(line and line[0] in "+- ", "Invalid patch line.")
        if line[0] != "+":
            before -= 1
        if line[0] != "-":
            after -= 1
        plus += line[0] == "+"
        minus += line[0] == "-"
        require(before >= 0 and after >= 0, "Invalid diff hunk size.")
    require(before == after == 0, "Incomplete diff hunk.")
    return plus, minus


def complete_diff(pr, comp):
    require(comp["base_commit"]["sha"] == pr["base"]["sha"]
            and comp["merge_base_commit"]["sha"] == pr["base"]["sha"],
            "The branch must be current with main before review.")
    files = comp.get("files") or []
    require(0 < len(files) == pr["changed_files"] <= 300, "Incomplete or empty PR comparison.")
    parts, paths = [], set()
    plus = minus = 0
    for f in files:
        path, status, patch = f["filename"], f["status"], f.get("patch")
        require(PATH.fullmatch(path) and not {"..", "."}.intersection(path.split("/"))
                and path not in paths, "Unsupported or duplicate file path.")
        paths.add(path)
        require(status in {"added", "removed", "modified"} and isinstance(patch, str)
                and patch and "\x00" not in patch, "Missing patch or unsupported file change.")
        add, delete = count_patch(patch)
        require(add == f["additions"] and delete == f["deletions"] and add + delete > 0,
                "File patch counts do not match the comparison.")
        plus += add
        minus += delete
        old = "/dev/null" if status == "added" else f"a/{path}"
        new = "/dev/null" if status == "removed" else f"b/{path}"
        parts.append(f"diff --git a/{path} b/{path}\n--- {old}\n+++ {new}\n{patch.rstrip(chr(10))}\n")
    require(plus == pr["additions"] and minus == pr["deletions"],
            "The comparison does not cover all PR changes.")
    diff = "".join(parts)
    require(len(diff.encode("utf-8")) <= MAX_BYTES, "Diff exceeds the 48 KiB review limit.")
    return diff


def gate(event, repo, run_url, api, review, write_summary):
    pr = resolve_pr(event, repo, api)
    head, base, number = pr["head"]["sha"], pr["base"]["sha"], pr["number"]

    def publish(state, description):
        api(f"/statuses/{head}", {"context": CONTEXT, "state": state,
                                 "description": description, "target_url": run_url})

    publish("pending", "Waiting for the Devin principle review")
    try:
        require(event["workflow_run"]["conclusion"] == "success", "The PR signal did not succeed.")
        comp = api(f"/compare/{base}...{head}?per_page=1")
        diff = complete_diff(pr, comp)
        result = review(base_sha=base, head_sha=head, diff=diff)
        require(result["base_sha"] == base and result["head_sha"] == head
                and result["verdict"] in {"pass", "fail"}, "Verdict does not match this PR.")
        current = api(f"/pulls/{number}")
        require(current["head"]["sha"] == head and current["base"]["sha"] == base
                and current["base"]["ref"] == "main" and current["state"] == "open",
                "The PR changed during review.")
        passed = result["verdict"] == "pass"
        # Only previously validated file names and line numbers go into public output.
        locations = [(f["path"], f["line"]) for f in result["findings"]]
        require(all(PATH.fullmatch(p) and type(n) is int and n > 0 for p, n in locations)
                and passed == (not locations), "Invalid review evidence.")
        lines = [f"## Devin review for PR #{number}", "", f"Reviewed commit: \x60{head}\x60",
                 "", f"**{'PASS' if passed else 'FAIL'}** — use integer cents throughout monetary calculations."]
        if locations:
            lines.append("")
            lines.extend(f"- Violation at <code>{html.escape(p)}:{n}</code>" for p, n in locations)
        write_summary("\n".join(lines) + "\n")
        description = ("Devin approved the integer-cents principle" if passed
                       else f"Devin found a monetary precision violation at {locations[0][0]}:{locations[0][1]}")
        publish("success" if passed else "failure", description[:140])
        return 0 if passed else 1
    except Exception:
        publish("error", "Review unavailable or incomplete. See the trusted workflow run.")
        raise


def main():
    from review import ReviewError, run_review
    repo = os.environ["GITHUB_REPOSITORY"]
    run_id = os.environ["GITHUB_RUN_ID"]
    require(run_id.isdecimal(), "Invalid workflow run identifier.")
    require(os.environ["GITHUB_EVENT_NAME"] == "workflow_run"
            and os.environ["GITHUB_REF"] == "refs/heads/main", "Unexpected workflow event.")
    run_url = f"https://github.com/{repo}/actions/runs/{run_id}"
    def summary(text):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
            stream.write(text)
    try:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        return gate(event, repo, run_url, lambda path, body=None: github(repo, path, body),
                    run_review, summary)
    except (GateError, ReviewError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Unexpected {type(exc).__name__}. The review remains blocked.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
