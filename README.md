# Devin pull request review gate

This repository demonstrates one engineering principle. **Keep monetary amounts in integer cents throughout a calculation.** For a concrete example, `9007199254740993` cents becomes `9007199254740992` when converted to a Python float. Converting the result back to an integer loses a cent on a single item.

The [review Playbook](review/playbook.md) asks Devin to trace changed monetary calculations, identify the offending line when precision is lost, and return a verdict for the exact base and head commits. The [fallback Skill](.agents/skills/integer-money-review/SKILL.md) uses the same instructions if the organization cannot create Playbooks.

## How the gate works

A PR to `main` signals a trusted workflow on the default branch. It sends the diff as data, without running the proposed code or giving Devin a GitHub token. A successful Devin review sets the commit status `devin/principle-review` to success on the reviewed head. A finding fails the status. An incomplete review or service error leaves the PR blocked. Requiring this status in the rules for `main` makes the result a merge requirement.

Each demonstration branch implements `line_total_cents(unit_price_cents, quantity)` and tests the same ordinary inputs. Both can pass the example unit tests. The review evaluates the arithmetic used inside the function.

## Replay the direct curl review

The following examples use Bash, Git, Python 3.10+, and curl 8.3+. Supply a short-lived Devin key through the environment and keep shell tracing off. The Playbook creation command creates a new resource once. To reuse an existing Playbook, set `DEVIN_PLAYBOOK_ID` and skip that command.

```bash
set -euo pipefail
set +x
: "${DEVIN_API_KEY:?Set DEVIN_API_KEY in the environment}"
: "${DEVIN_ORG_ID:?Set the Devin organization ID}"

DEVIN_PLAYBOOK_ID="$(
  python -c 'import json, pathlib, subprocess, sys; schema = json.loads(subprocess.check_output([sys.executable, "scripts/review.py", "--schema"])); print(json.dumps({"title": "Review integer monetary arithmetic", "body": pathlib.Path("review/playbook.md").read_text(encoding="utf-8"), "structured_output_schema": schema}))' |
  curl --fail --silent --show-error --variable %DEVIN_API_KEY \
    --expand-header 'Authorization: Bearer {{DEVIN_API_KEY}}' \
    --json @- "https://api.devin.ai/v3/organizations/$DEVIN_ORG_ID/playbooks" |
  python -c 'import json, sys; print(json.load(sys.stdin)["playbook_id"])'
)"
export DEVIN_PLAYBOOK_ID
```

From a local checkout of a demonstration branch, fetch `origin/main` and run the same reviewer used by the Action. It launches the session using curl, waits for completion and validates the response. Exit code 0 means pass, 1 means a principle violation, and 2 means the review could not be verified.

```bash
git fetch origin main
base="$(git merge-base origin/main HEAD)"
head="$(git rev-parse HEAD)"
patch="$(mktemp)"
trap 'rm -f -- "$patch"' EXIT
git diff --no-ext-diff --no-textconv --binary "$base" "$head" -- > "$patch"
python scripts/review.py --base "$base" --head "$head" --diff "$patch"
```

Run `python -m unittest discover -s tests` to check the local tests without contacting Devin.

## Platform setup

Use a GitHub Actions environment named `devin-review` restricted to `main`. The workflow needs the Devin API key as a secret plus the organization and Playbook identifiers. Configure an active ruleset for `main` that requires a PR, an up-to-date branch, and the `devin/principle-review` status from GitHub Actions, with no bypass actors. Revoke the short-lived Devin key after testing. Further PR reviews will need a replacement key.

See [Devin Playbook creation](https://docs.devin.ai/api-reference/v3/playbooks/post-organizations-playbooks), [Devin session creation](https://docs.devin.ai/api-reference/v3/sessions/post-organizations-sessions), and [GitHub required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging).
