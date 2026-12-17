# Add repo: browse folders, create folders, start a new GitHub project from the dialog

<!-- has-ui: true -->

## Goals
- Point at any folder under ~ from desktop or phone and end with a working mifal repo
- Cover an existing repo, a folder with no git, an empty folder, a folder created in the dialog, and a clone of a GitHub repo
- Offer the fix for a folder that is not ready instead of an error
- Create a GitHub repo, make the first commit, push and add to mifal from one flow
- Keep CLI parity with mifal repo add --create and --clone

## Users
- mifal owner on desktop
- mifal owner on phone over the tailnet

## Screens
- **Folder browser**: Server-side browsing of ~, one folder at a time, with breadcrumbs, shortcut chips, an editable path bar, a Show hidden toggle and a New folder input. Git repos are marked with their GitHub name and sorted first. Added repos are marked and link to their repo.
  - loading
  - folder with repos and plain folders
  - empty folder
  - refused (outside ~)
  - unreadable
  - Show hidden on
  - long path with overflowing breadcrumbs
  - New folder error: name exists
  - New folder error: bad name
- **Folder verdict**: Shows the right offer for the chosen folder.
  - ready git repo with GitHub remote: Add
  - empty or new folder: Create a new project
  - files but no git: Create after review
  - git repo without GitHub remote: create and push history
  - inside another repo: link to the top folder
  - already added as 'x'
  - Clone from GitHub offered for any folder
- **New repo form**: Owner, name with a live free check, private/public, description and starter files (README, .gitignore template, license). Starts with the last used owner and visibility.
  - default
  - name taken on GitHub
  - org picker
  - starter files open
  - public with secret-guard warning
- **Review and secret guard**: Lists the files git would commit, flags likely secrets and files over 100 MB, offers to add them to .gitignore, and needs confirmation before the push.
  - clean
  - flagged files
  - big file
  - after adding to .gitignore
  - public repo with stronger warning
- **Clone from GitHub**: Searchable list of your repos and your orgs' repos, most recently pushed first. Accepts a pasted URL or owner/name. Clones into the chosen folder or a new folder in it.
  - list loading
  - search results
  - no results
  - pasted URL
  - repo already added
- **Progress**: Step list with live status: folder, git init, starter files, gh repo create, commit, push, add to mifal. A failed step shows its error and Retry from here. Nothing is deleted.
  - running
  - step failed with Retry
  - resumed after reopening
  - done
- **Kickoff**: After a new empty project, asks "What are you building?", opens the New ticket flow in the new repo, then offers run now on Development, open in Feature design, or leave in Backlog.
  - What are you building? prompt
  - New ticket flow (planner chat, Grill me, board step)
  - run / design / backlog choice

## Data shown
- Folder entries: name, path, is_git, GitHub name, repo_id if added
- Breadcrumbs, parent and shortcuts (Home, last repo folder, parents of other repos)
- Folder verdict (ready, empty, files_no_git, git_no_remote, inside_repo, added)
- GitHub owners (user and orgs), name availability, repo search results with last push
- Files to be committed with secret and size flags
- Job steps with status and error
- Last owner, visibility and parent folder

## Constraints
- Browsing and folder creation are refused outside ~ by the server with 403, after resolving symlinks, not just hidden in the UI
- POST /api/fs/mkdir returns 409 if the name exists and never overwrites
- Hidden folders only behind the Show hidden toggle
- Must work on phone and desktop, in light and dark
- The browser runs on the server because the native picker can't return a full path
- The path box stays an editable address bar with the current autocomplete
- Create and clone run as a resumable job stored per folder, with progress on the bus, retry from the failed step, and no deletion
- New empty repos get no explorer; it runs after the first merged PR
- A new repo gets only the default workflow, so Open it in Feature design needs a design workflow seeded when chosen, or the choice hidden
- GitHub access goes through the gh transport, with a fake for --fake and tests
- CLI: --json with schema, --dry-run, shared exit codes, error: ... next: ... form, regenerated public/agents/cli.md and run SKILL.md
- The studio designs the UI; Finish creates the dev tickets, including the server part
- Last owner, visibility and parent folder are stored in GlobalSettings

## Out of scope
- Deleting GitHub repos (no rollback)
- Browsing outside ~
- Repos on hosts other than GitHub
- Moving or renaming an added repo's folder

## Open questions
- ResponsiveModal or a full /add page: the studio tries both and picks after seeing them
- For Open it in Feature design: seed a design workflow when chosen, or hide the choice?

## Answers
- ResponsiveModal or a full /add page: the studio tries both and picks after seeing them → Coder decides
- For Open it in Feature design: seed a design workflow when chosen, or hide the choice? → Coder decides

## Decided
- Decided: The refused state shows the raw status code and technical wording ('403 · Outside your home folder'). The message exposes the absolute home path. The footer line is truncated ('can't be …') and the disabled Choose button gives no reason. — rejected: approved as is
- Decided: The unreadable state prints the raw OS error with the absolute home path: "Permission denied: '/Users/orenk/dev/locked-vault'". An earlier round fixed the same leak and the technical wording in the refused state. This state still shows both. — rejected: approved as is
- Decided: On the New folder error shots the Cancel X is 30px, and the Create button and input are only 44px under the coarse-pointer media query. The 360 shots show the X well under 44px, so the earlier touch-target finding is not fully fixed here. The rule `.nf-cancel` is declared again later in the file, so the 30px size may win. — rejected: approved as is
- Decided: The CLI command in the verdict sheet breaks in the middle of a word because of `word-break: break-all`. In the shot it reads `~/dev/n` and then `ew-idea --owner orenk --private`. This is hard to read, and it is easy to misread when copying by eye. — rejected: approved as is
