# Devin pull request review gate

This repository demonstrates one engineering principle. **Keep monetary amounts in integer cents throughout a calculation.** For a concrete example, `9007199254740993` cents becomes `9007199254740992` when converted to a Python float. Converting the result back to an integer loses a cent on a single item.

The [review Playbook](review/playbook.md) asks Devin to trace changed monetary calculations, identify the offending line when precision is lost, and return a verdict for the exact base and head commits. The [fallback Skill](.agents/skills/integer-money-review/SKILL.md) uses the same instructions if the organization cannot create Playbooks.

## How the gate works

A PR to `main` signals a trusted workflow on the default branch. It sends the diff as data, without running the proposed code or giving Devin a GitHub token. A successful Devin review sets the commit status `devin/principle-review` to success on the reviewed head. A finding fails the status. An incomplete review or service error leaves the PR blocked. Requiring this status in the rules for `main` makes the result a merge requirement.

The branches `example/line-total-a` and `example/line-total-b` implement `line_total_cents(unit_price_cents, quantity)` and test the same ordinary inputs. Both can pass the example unit tests. The review evaluates the arithmetic inside the function. Automatic paid reviews are limited to same-repository PRs from owners, members, or collaborators. Fork PRs cannot satisfy this gate through the demonstration workflow.

## Replay the direct curl review

The examples use Bash, Git, Python 3.10+, and curl 8.3+. GitHub setup also uses an authenticated `gh` CLI. Supply a short-lived Devin key through the environment and keep shell tracing off. Check the organization's Playbooks endpoint first.

```bash
set -euo pipefail
set +x
: "${DEVIN_API_KEY:?Set DEVIN_API_KEY in the environment}"
: "${DEVIN_ORG_ID:?Set the Devin organization ID}"
curl --silent --show-error --output /dev/null --write-out '%{http_code}\n' \
  --variable %DEVIN_API_KEY --expand-header 'Authorization: Bearer {{DEVIN_API_KEY}}' \
  "https://api.devin.ai/v3/organizations/$DEVIN_ORG_ID/playbooks?first=1"
```

This demo organization returned `410 Gone`. Use these settings for the repository Skill in that case. For a fresh copy, replace the repository slug with the new public repo containing the Skill. The reviewer checks the invoked Skill's name and repository in Devin's session metadata. On a 401 or 403, resolve the credentials or permissions and repeat the check.

```bash
unset DEVIN_PLAYBOOK_ID
export DEVIN_SKILL_NAME=integer-money-review
export DEVIN_SKILL_REPO=crisweber2600/devin-principle-gate-demo
```

On an organization returning 200, reuse an existing `DEVIN_PLAYBOOK_ID` or run this once to create a Playbook.

```bash
unset DEVIN_SKILL_NAME DEVIN_SKILL_REPO
DEVIN_PLAYBOOK_ID="$(
  python -c 'import json, pathlib, subprocess, sys; schema = json.loads(subprocess.check_output([sys.executable, "scripts/review.py", "--schema"])); print(json.dumps({"title": "Review integer monetary arithmetic", "body": pathlib.Path("review/playbook.md").read_text(encoding="utf-8"), "structured_output_schema": schema}))' |
  curl --fail --silent --show-error --variable %DEVIN_API_KEY \
    --expand-header 'Authorization: Bearer {{DEVIN_API_KEY}}' \
    --json @- "https://api.devin.ai/v3/organizations/$DEVIN_ORG_ID/playbooks" |
  python -c 'import json, sys; print(json.load(sys.stdin)["playbook_id"])'
)"
export DEVIN_PLAYBOOK_ID
```

From a trusted checkout of `main`, run the same reviewer used by the Action against one of the PR branches. It launches a session using curl, waits for completion and validates the response. Exit code 0 means pass, 1 means a principle violation, and 2 means the review could not be verified.

```bash
git fetch origin
branch=example/line-total-a
head="$(git rev-parse "origin/$branch")"
base="$(git merge-base origin/main "$head")"
patch="$(mktemp)"
trap 'rm -f -- "$patch"' EXIT
git diff --no-ext-diff --no-textconv --binary "$base" "$head" -- > "$patch"
python scripts/review.py --base "$base" --head "$head" --diff "$patch"
```

Run `python -m unittest discover -s tests` to check the local tests without contacting Devin.

## Recreate the GitHub demo

Use an unused repository name under your account. The following commands copy the source and the two example branches. Run the environment setup before opening the PRs.

```bash
src=crisweber2600/devin-principle-gate-demo
repo="$(gh api user --jq .login)/devin-gate-replay"
git clone "https://github.com/$src.git" devin-gate-replay && cd devin-gate-replay
gh repo create "$repo" --public
git remote add demo "https://github.com/$repo.git"
git push demo main
gh api -X PATCH "repos/$repo" -f default_branch=main --silent
env_api="repos/$repo/environments/devin-review"
printf '%s' '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' |
  gh api -X PUT "$env_api" --input - --silent
gh api -X POST "$env_api/deployment-branch-policies" -f name=main -f type=branch --silent
printf '%s' "$DEVIN_API_KEY" | gh secret set DEVIN_API_KEY --repo "$repo" --env devin-review
gh variable set DEVIN_ORG_ID --body "$DEVIN_ORG_ID" --repo "$repo" --env devin-review
if [[ -n "${DEVIN_PLAYBOOK_ID:-}" ]]; then
  gh variable set DEVIN_PLAYBOOK_ID --body "$DEVIN_PLAYBOOK_ID" --repo "$repo" --env devin-review
else
  gh variable set DEVIN_SKILL_NAME --body integer-money-review --repo "$repo" --env devin-review
  gh variable set DEVIN_SKILL_REPO --body "$repo" --repo "$repo" --env devin-review
fi
```

Require the gate on `main` and bind it to the GitHub Actions app. Both PRs start from the same baseline. Leave them open to inspect GitHub's merge decision.

```bash
app_id="$(gh api apps/github-actions --jq .id)"
gh api -X POST "repos/$repo/rulesets" --input - --silent <<JSON
{
  "name":"Require Devin review","target":"branch","enforcement":"active","bypass_actors":[],
  "conditions":{"ref_name":{"include":["refs/heads/main"],"exclude":[]}},
  "rules":[
    {"type":"pull_request","parameters":{"required_approving_review_count":0,
      "dismiss_stale_reviews_on_push":false,"require_code_owner_review":false,
      "require_last_push_approval":false,"required_review_thread_resolution":false}},
    {"type":"required_status_checks","parameters":{"strict_required_status_checks_policy":true,
      "required_status_checks":[{"context":"devin/principle-review","integration_id":$app_id}]}}
  ]
}
JSON
for suffix in a b; do
  branch="example/line-total-$suffix"
  git push demo "refs/remotes/origin/$branch:refs/heads/$branch"
  gh pr create --repo "$repo" --base main --head "$branch" \
    --title "Add line total calculation ($suffix)" --body "Implement line_total_cents and add example tests."
done
gh api "repos/$repo/rules/branches/main" --jq '.[].type'
gh pr list --repo "$repo" --json number,headRefName,mergeStateStatus,url
```

To retry after restoring credentials or credits, identify the **Run Devin principle review** run for the PR using its job log or session link. Rerun that trusted workflow, then check the PR head status and merge state.

```bash
gh run list --repo "$repo" --workflow devin-review.yml --json databaseId,createdAt,url,conclusion
: "${RUN_ID:?Set RUN_ID to the selected trusted run ID}"
gh run rerun "$RUN_ID" --repo "$repo"
gh run watch "$RUN_ID" --repo "$repo"
```

Revoke the short-lived Devin key after testing. Future PRs need a replacement key to pass.

See [Devin Playbook creation](https://docs.devin.ai/api-reference/v3/playbooks/post-organizations-playbooks), [Devin session creation](https://docs.devin.ai/api-reference/v3/sessions/post-organizations-sessions), and [GitHub required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging).
