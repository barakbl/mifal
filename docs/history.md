# History: migrations that were removed

mifal used to convert old layouts when it opened or added a repo. All registered repos ran these migrations, so
#265 removed the code and its tests. The last commit that still has them is **`ed9dd93`**.

| Migration | What it did |
|---|---|
| Phase-2 per-repo install | Removed `.mifal/.core` and the `.mifal/mifal` launcher, dropped the default `db_path`, moved `server` host/port to the global settings, dropped `runtime:` values equal to the old defaults. |
| Factories to workflows (phase 4) | Turned each `.mifal/factories/<name>/` into a workflow (id = slug of the name, v1 = the factory, the draft kept), activated the previously active one, mapped old runs to `<workflow> v1`, claimed open issues, moved the old folder to `.mifal/.backup/`. |
| Brain (phase 7) | Turned the `mifal-*.md` Claude memory notes into raw brain entries and generated `how-to-run.md`. |
| Knowledge inbox | Turned the items of the old inbox (`.mifal/knowledge/items/`) into raw brain entries, then backed up and deleted the folder. |

## An old layout is refused

When a repo's `.mifal/` still has a `factories/` folder, or old inbox items, mifal does not open it. The repo's
state says so in one sentence and names that commit. Nothing is deleted or rewritten. In your mifal clone, check out
`ed9dd93` once (`git checkout ed9dd93`), start mifal so the repo migrates, then check out your usual branch again.
The phase-2 launcher (`.mifal/.core`, `.mifal/mifal`) is no longer cleaned up; it is harmless and can be deleted by hand.

## What stays

- Run files from before workflows still load (`factory_name` is read as the workflow id, and a run's `factory.yaml`
  is read when `workflow.yaml` is missing), and the old `/factories` and `/f/:name` URLs still redirect.
- `importer.py` (importing a workflow from another repo) is a live feature.
- The phase-6 profile migration and the settings-to-toggles migration (`docs/toggles.md`) are still in the code.

`docs/phase1.md` and `docs/phase2.md` describe the first two phases and are history too.
