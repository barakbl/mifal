#!/usr/bin/env bash
# Protect `main`: require a pull request and passing `lint` and `test` checks.
#
# Usage: scripts/protect-main.sh [--dry-run]
#
# Needs an authenticated GitHub CLI with admin rights on the repo. Idempotent:
# it replaces the protection rule on every run. Run it after the CI workflow
# has run once on a PR, so GitHub knows the check names.
set -euo pipefail

dry_run=0
case "${1:-}" in
  "") ;;
  --dry-run) dry_run=1 ;;
  *) echo "usage: $0 [--dry-run]" >&2; exit 2 ;;
esac

read -r -d '' payload <<'JSON' || true
{
  "required_status_checks": { "strict": false, "contexts": ["lint", "test"] },
  "enforce_admins": false,
  "required_pull_request_reviews": null,
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON

if [ "$dry_run" = 1 ]; then
  echo "$payload"
  exit 0
fi

repo=$(gh repo view --json nameWithOwner --jq .nameWithOwner)
echo "Protecting main on $repo"
echo "$payload" | gh api -X PUT "repos/$repo/branches/main/protection" --input -
