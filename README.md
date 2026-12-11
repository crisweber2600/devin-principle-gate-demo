# Devin pull request review gate

This repository demonstrates one engineering principle. **Keep monetary amounts in integer cents throughout a calculation.** For a concrete example, `9007199254740993` cents becomes `9007199254740992` when converted to a Python float. Converting the result back to an integer loses a cent on a single item.

The [review Playbook](review/playbook.md) asks Devin to trace changed monetary calculations, identify the offending line when precision is lost, and return a verdict for the exact base and head commits. The [fallback Skill](.agents/skills/integer-money-review/SKILL.md) uses the same instructions if the organization cannot create Playbooks.

## How the gate works

A PR to `main` signals a trusted workflow on the default branch. It sends the diff as data, without running the proposed code or giving Devin a GitHub token. A successful Devin review sets the commit status `devin/principle-review` to success on the reviewed head. A finding fails the status. An incomplete review or service error leaves the PR blocked. Requiring this status in the rules for `main` makes the result a merge requirement.

The branches `example/line-total-a` and `example/line-total-b` implement `line_total_cents(unit_price_cents, quantity)` and test the same ordinary inputs. Both can pass the example unit tests. The review evaluates the arithmetic inside the function. Automatic paid reviews are limited to same-repository PRs from owners, members, or collaborators. Fork PRs cannot satisfy this gate through the demonstration workflow.

## Replay the direct curl review

The examples use Bash, Git, Python 3.10+, and curl 8.3+. The GitHub setup uses its REST API and PyNaCl for secret encryption. Supply a short-lived Devin key through the environment and keep shell tracing off. Check the organization's Playbooks endpoint first.

```bash
set -euo pipefail
set +x
: "${DEVIN_API_KEY:?Set DEVIN_API_KEY in the environment}"
: "${DEVIN_ORG_ID:?Set the Devin organization ID}"
curl --disable --silent --show-error --output /dev/null --write-out '%{http_code}\n' \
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
  curl --disable --fail --silent --show-error --variable %DEVIN_API_KEY \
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

Run the blocks below in the same Bash shell. Export a GitHub token that can create and administer the new repository, and configure Git credentials for pushing its branches. The setup uses the `DEVIN_API_KEY` and `DEVIN_ORG_ID` from the previous section. Install PyNaCl in your active Python environment with `python -m pip install PyNaCl`.

```bash
set -euo pipefail
set +x
: "${GITHUB_TOKEN:?Export GITHUB_TOKEN for api.github.com}"
: "${DEVIN_API_KEY:?Export DEVIN_API_KEY}"
: "${DEVIN_ORG_ID:?Export DEVIN_ORG_ID}"

github_api() {
  local method="$1" path="$2"
  shift 2
  curl --disable --fail --silent --show-error --proto '=https' \
    --variable %GITHUB_TOKEN --expand-header 'Authorization: Bearer {{GITHUB_TOKEN}}' \
    --header 'Accept: application/vnd.github+json' --header 'X-GitHub-Api-Version: 2022-11-28' \
    --request "$method" "$@" "https://api.github.com$path"
}
json_field() {
  python -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"
}
json_fields() {
  python -c 'import json, sys; print(json.dumps(dict(zip(sys.argv[1::2], sys.argv[2::2], strict=True))))' "$@"
}
```

Choose an unused repository name. GitHub returns the new repository's full name, which subsequent API requests use.

```bash
src=crisweber2600/devin-principle-gate-demo
name=devin-gate-replay
git clone "https://github.com/$src.git" "$name"
cd "$name"
repo="$(python -c 'import json,sys; print(json.dumps({"name":sys.argv[1],"private":False}))' "$name" |
  github_api POST /user/repos --json @- | json_field full_name)"
api="/repos/$repo"
git remote add demo "https://github.com/$repo.git"
git push demo main
github_api PATCH "$api" --json '{"default_branch":"main"}' >/dev/null

env_api="$api/environments/devin-review"
github_api PUT "$env_api" \
  --json '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' >/dev/null
github_api POST "$env_api/deployment-branch-policies" --json '{"name":"main","type":"branch"}' >/dev/null
```

Fetch the environment's public key and encrypt the Devin credential locally. GitHub receives the sealed value and its key ID.

```bash
github_api GET "$env_api/secrets/public-key" | python -c '
import base64, json, os, sys
from nacl.public import PublicKey, SealedBox
key = json.load(sys.stdin)
box = SealedBox(PublicKey(base64.b64decode(key["key"])))
sealed = box.encrypt(os.environ["DEVIN_API_KEY"].encode())
print(json.dumps({"encrypted_value": base64.b64encode(sealed).decode(), "key_id": key["key_id"]}))
' | github_api PUT "$env_api/secrets/DEVIN_API_KEY" --json @- >/dev/null

create_variable() {
  json_fields name "$1" value "$2" | github_api POST "$env_api/variables" --json @- >/dev/null
}
create_variable DEVIN_ORG_ID "$DEVIN_ORG_ID"
if [[ -n "${DEVIN_PLAYBOOK_ID:-}" ]]; then
  create_variable DEVIN_PLAYBOOK_ID "$DEVIN_PLAYBOOK_ID"
else
  create_variable DEVIN_SKILL_NAME integer-money-review
  create_variable DEVIN_SKILL_REPO "$repo"
fi
```

Require the GitHub Actions status on `main`, push both examples, and open their PRs.

```bash
app_id="$(github_api GET /apps/github-actions | json_field id)"
github_api POST "$api/rulesets" --json @- >/dev/null <<JSON
{
  "name":"Require Devin review","target":"branch","enforcement":"active","bypass_actors":[],
  "conditions":{"ref_name":{"include":["refs/heads/main"],"exclude":[]}},
  "rules":[
    {"type":"pull_request","parameters":{"required_approving_review_count":0,
      "dismiss_stale_reviews_on_push":false,"require_code_owner_review":false,
      "require_last_push_approval":false,"required_review_thread_resolution":false}},
    {"type":"required_status_checks","parameters":{"strict_required_status_checks_policy":true,
      "required_status_checks":[{"context":"devin/principle-review","integration_id":$app_id}]}},
    {"type":"non_fast_forward"},{"type":"deletion"}
  ]
}
JSON
for suffix in a b; do
  branch="example/line-total-$suffix"
  git switch --create "$branch" "origin/$branch"
  git merge --no-edit main
  git push demo "$branch"
  json_fields head "$branch" base main title "Add line total calculation ($suffix)" \
    body "Implement line_total_cents and add example tests." |
    github_api POST "$api/pulls" --json @- | json_field html_url
done
git switch main
```

Check the active rules, each PR's merge state, and its required status on the current commit. On this fresh repository, the example PRs are numbered 1 and 2. The status can be pending while Devin reviews the change.

```bash
github_api GET "$api/rules/branches/main" | python -m json.tool
for number in 1 2; do
  pr="$(github_api GET "$api/pulls/$number")"
  head_sha="$(python -c 'import json,sys; print(json.load(sys.stdin)["head"]["sha"])' <<<"$pr")"
  printf 'PR #%s merge state: %s\n' "$number" "$(json_field mergeable_state <<<"$pr")"
  github_api GET "$api/commits/$head_sha/status" | python -c '
import json, sys
for status in json.load(sys.stdin)["statuses"]:
    if status["context"] == "devin/principle-review":
        print(status["state"], status["description"], status["target_url"])
'
done
```

To retry a review after restoring credentials or credits, match the required status's `target_url` to a run below. Rerun that workflow and poll until the new attempt completes. Then check the PR state again.

```bash
github_api GET "$api/actions/workflows/devin-review.yml/runs?per_page=20" | python -c '
import json, sys
for run in json.load(sys.stdin)["workflow_runs"]:
    print(run["id"], run["status"], run["conclusion"], run["html_url"])
'
: "${RUN_ID:?Set RUN_ID from the required status URL}"
run_api="$api/actions/runs/$RUN_ID"
attempt="$(github_api GET "$run_api" | json_field run_attempt)"
github_api POST "$run_api/rerun" >/dev/null
while true; do
  run="$(github_api GET "$run_api")"
  if (( $(json_field run_attempt <<<"$run") > attempt )) &&
     [[ "$(json_field status <<<"$run")" == completed ]]; then
    json_field conclusion <<<"$run"
    break
  fi
  sleep 10
done
```

Revoke the short-lived Devin key after testing. Future PRs need a replacement key to pass.

See [Devin Playbook creation](https://docs.devin.ai/api-reference/v3/playbooks/post-organizations-playbooks), [Devin session creation](https://docs.devin.ai/api-reference/v3/sessions/post-organizations-sessions), [GitHub Actions secrets](https://docs.github.com/en/rest/actions/secrets), and [GitHub required status checks](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging).
