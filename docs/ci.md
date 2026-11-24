# CI and branch protection

`.github/workflows/ci.yml` runs on every pull request into `main` (and manually).

| Job | Runs | Locally |
|---|---|---|
| `lint` | web lint and typecheck | `cd web && npm run lint && npm run typecheck` |
| `test` | server pytest, web vitest | `cd server && env -u MIFAL_BIND_HOST uv run pytest -q -n auto`, then `cd web && npm test` |

Python has no linter configured, and e2e (Playwright) is not part of CI.

## Protecting main

Branch protection is GitHub repo state, so it is applied by a script:

```
scripts/protect-main.sh --dry-run   # print the rule
scripts/protect-main.sh             # apply it (needs repo admin)
```

The rule blocks direct pushes and force pushes, forbids deleting `main`, and
requires the `lint` and `test` checks to pass before merge.

Assumptions: no approving review is required (single maintainer), and admins
may bypass (`enforce_admins: false`). Edit the JSON in the script to change that.

Required check names must match the job names. GitHub only offers a check for
selection after it has run once, so run the script after the first CI run.
Branch protection may be unavailable on private repos on a free plan.
