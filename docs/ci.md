# CI and branch protection

`.github/workflows/ci.yml` runs on every pull request into `main`, on every push to `main`, and manually.

A run on `main` is never cancelled by a newer push (each push has its own concurrency group); runs for a pull request
are cancelled when a newer commit arrives. **Cost: every merge now costs one more CI run**, the one on the merge
commit. mifal reads that result to pause merging while `main` is red (`docs/merge-stage.md`, "Red main").

| Job | Runs | Locally |
|---|---|---|
| `lint` | web lint and typecheck | `cd web && npm run lint && npm run typecheck` |
| `test` | server pytest (one in-job retry, `-m "not quarantine"`, JUnit artifact `server-junit`), web vitest | `cd server && env -u MIFAL_BIND_HOST uv run pytest -q -n auto`, then `cd web && npm test` |
| `quarantine` | the tests marked `@pytest.mark.quarantine` (`continue-on-error`, not required; artifact `quarantine-junit`) | `cd server && uv run pytest -m quarantine` |

Server tests retry once inside CI (`--reruns 1`); local runs and mifal's Tests step do not. mifal reads the JUnit
report and records every retried test as a flake (`docs/flaky-tests.md`). Web tests have no retries.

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
