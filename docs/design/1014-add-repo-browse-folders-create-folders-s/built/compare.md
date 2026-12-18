# Built vs design: Add repo on desktop (#1056)

Built shots: `built/<viewport>-<theme>/<screen>--<state>.png`, made by `web/e2e/add-repo-workspace.spec.ts` (1280×800 and 360, light and dark).
Design shots: `screenshots/<viewport>-<theme>/` with the same names.
Cross-check, done in the run that wrote the final shots: for R1–R16 the built desktop shot (light, 1280×800) was opened next to the design's shot of the same state, and each line below says what holds and what differs. Dark: R10 was opened next to the design's dark shot (same layout, theme colours only); the other dark shots were not opened one by one. 360: the R10 shot was opened (the phone layout is #1021's, unchanged); the other 360 shots were not compared with the design's phone sheet.

## Differences that hold in every state

- **Data.** The built shots run on real folders under the home folder of the e2e run: the folder in them is `mifal-e2e-add-workspace` where the design has `dev`, and the Home column lists only that folder (the spec filters the home listing, so no name from the machine's own home is in a shot). Names, counts ("9 folders here, 3 of them repos") and the GitHub names follow that seed, not the design's.
- **Colours.** The app's own theme: the primary buttons are dark and the highlight is the brand violet; the design draws both blue. The deepest selection is filled in the brand colour and the others are grey, as in the design.
- **Shortcut chips.** "Home" and the last-repo-folder chip come from the server and are labelled with the folder (`~/mifal-e2e-add-wor…`); the design names them "Last repo folder", "clients", "work".
- **The address bar** shows the focus ring (the shot is taken with it focused).
- **Phone (360).** Unchanged from #1021, as this ticket requires. It differs from the design's 360 sheet (for example the design's "Ready to add" sheet has the Name field and a "Clone a different repo instead" link; the built sheet has the Add button and the CLI block). That is #1021's build, not this ticket's.

## States

- R1 loading: matches. The Home and parent columns stay, the selected entry is filled, a "Loading folder…" column and skeleton lines follow, and the panel reads "READING FOLDER… sandbox" with skeletons. Differs: the "New folder" button is greyed while the folder loads, with a hint "Wait for the folder to load" (the design keeps it enabled). It is enabled again as soon as the folder has loaded or failed.
- R2 folder with repos and plain folders: matches in layout: Repos (branch icon, name, GitHub name or "git · no GitHub remote", "Added" badge), Folders, "N hidden". Differs: the panel shows "Create after review" above the Clone card, because the server calls a folder with files "files but no git"; the design shows only the Clone card for this folder. The CLI line is `--create …`, the design's is `--clone owner/name …`.
- R3 empty folder: matches. "Empty folder" and "A good place for a new project." are in the middle of its column, "0 ITEMS" in the header, and the panel offers "Create a new project". Differs: the CLI block sits inside the offer card (the design puts it below, with `--owner … --private`), and "Clone a different repo instead" is below the card in the text colour, not a blue link.
- R4 refused: matches. A home column, an "Outside your home folder" column with "Back to ~", "NOT ALLOWED · Pick a folder under ~" and the warning card on the right, and the red address bar. "New folder" stays enabled (it creates in the home folder). Differs: "Back to ~" is a neutral outline button, the design's is red.
- R5 unreadable: matches. The path through `dev` shows the dev column with the locked folder filled, an unreadable column with a lock and "Back to …", and the warning card in the panel. Differs on purpose: the wording is #1021's plain text ("Check its permissions or pick another folder") without the `chmod` hint and without the absolute path that the design shows. "New folder" stays enabled and creates in the folder above (here the seed folder); "Back to …" names that folder.
- R6 Show hidden on: matches: the switch is on, `.hidden-cache` appears in italics, the counts change ("10 items") and the "N hidden" lines go. Differs: the panel is as in R2 (Create after review, then Clone), not the Clone card alone.
- R7 long path with overflowing breadcrumbs: matches in the breadcrumbs ("home › … › backend › services"), the long path in the address bar and in the folder card, and the CLI block wrapping at spaces. Differs on purpose: the columns scroll sideways and show the deepest one (the issue asks for this); the design's shot shows the first four columns cut off at the panel. The built path has 9 columns, so the first ones are scrolled out of view.
- R8 New folder error, name exists: matches: the New folder row sits at the top of the folder's column with the red input and the one-line error under it. Differs: the row is not in a grey box and the error has no warning icon (the design has both), and the panel is as in R2.
- R9 New folder error, bad name: matches, same as R8, with the plain "Use a plain name: no "/", no "..", not starting with a dot." line. Differs as in R8: no grey box, no warning icon.
- R10 ready git repo with GitHub remote: matches: three columns, the repo filled in the second, "Ready to add" with the GitHub name, the "Name in mifal" field, "Add harbor-api", the CLI block and "Clone a different repo instead". Differs: the text has no branch ("Git repo with GitHub remote …"; the design says "on main", the verdict does not carry the branch), and the offer keeps the "Explore now" checkbox of the old form (default on), which the design's shot does not show.
- R11 empty or new folder: matches: "Create a new project" outlined in the brand colour, the CLI block, "Clone a different repo instead". Differs: the CLI line has no `--owner … --private` suffix (the verdict does not know the owner), and the empty column's header counts "0 ITEMS".
- R12 files but no git: matches in the offer ("Create after review", button, CLI) and the Clone card below it with the "or" and "New folder in …" row. Differs: the Clone card says "Clone into recipes-site…" with a dark primary button where the design has an outline button; the design's explanatory line says "11 files and 3 folders", the built one is the generic text.
- R13 git repo without a GitHub remote: matches: "Create on GitHub and push history", "Create and push", the CLI block and "Clone a different repo instead". Differs: the body text has no commit count or branch ("A git repo with no GitHub remote …").
- R14 inside another repo: matches: the repo's top folder is named, "Go to harbor-api" is the primary button, and the folder is selected in its column. Differs: the "Already added as …" line only shows when the top repo is added (here it is not); the design's example is inside an added repo.
- R15 already added as 'x': matches: "Already added as ‘budget-bot’", "Open budget-bot", "Clone a different repo instead", the "Added" badge in the column. Differs: the card text is "orenk/budget-bot is in mifal." without the design's second sentence ("Moving or renaming its folder isn’t done here.").
- R16 Clone from GitHub offered for any folder: matches: the "Clone from GitHub" card with "Clone into <folder>…", "or", "New folder in <folder>", and the CLI block. Differs: it sits below "Create after review" (the design's folder has only the Clone card, since its folder was not "files but no git"), and the CLI block is the create command. For every other verdict the Clone link "Clone a different repo instead" is shown (checked by the second R16 test).


## Other widths

- 768×800 (the narrowest desktop width): the second row keeps "New folder" inside the window; the shortcut chips scroll sideways in their own group and the breadcrumbs wrap. Checked by the e2e test "the controls row stays usable at 768 px"; there is no design shot at this width.

# Built vs design: create, review, clone, progress and kickoff in the right panel (#1057)

Built shots: `built/<viewport>-<theme>/<screen>--<state>.png`, made by `web/e2e/add-repo-create.spec.ts` and `web/e2e/add-repo-kickoff.spec.ts` (1280×800 and 360, light and dark). R17–R31 are compared with `screenshots/<viewport>-<theme>/` (same names); R32–R38 have no design shot, so they are compared with the demo (`demo/index.html`, option a v3) opened in Playwright at the same size: its shots are `built/demo/<viewport>-<screen>--<state>.png` (light).
Cross-check, done in the run that wrote the shots: the desktop light shots of R17, R23, R28, R33 and R36 were opened next to the design shot or the demo shot of the same state; the other states, the dark shots and the 360 shots were not opened one by one (the 360 flow is the existing modal, with the new heading/footer markup, checked on R23 only).
The differences that hold in every state of #1056 (data, colours, shortcut chips) hold here too. On desktop every shot shows the columns on the left with the folder highlighted, and the step in the right panel with the back chevron, small-caps context line, title and footer actions (the e2e tests assert `folder-columns` and `step-panel` are visible).

## Other differences that hold in every panel state

- **Colour of the primary action and the chosen row** follow the app's theme (dark button, violet highlight), not the design's blue.
- **Back chevron** is on the form, Review and Clone; Progress and Kickoff have none (the job and the prompt belong to the folder; Later / Open repo leave).

## New repo form (R17–R21)

- R17 default: matches the design's order (Owner, name with `owner/` prefix and "is free", Private / Public, "Starts with your last choice", Description, Starter files, CLI block, Cancel + "Create and push ›" at the bottom right). Differs: the Owner avatar shows initials of the owner (HA) and the label is "organisation" because the shot's last-used owner is an org; Description is a one-line input where the design has a taller box; the Starter files row shows "README" only, because the default has no .gitignore or licence (the design shot shows them set).
- R18 name taken: same layout; the "already exists on GitHub" line with "Use name-2" replaces the "is free" line, and Create and push is disabled. No design difference found at the layout level.
- R19 org picker: the owner list opens under the select, inside the panel. Same structure as the design.
- R20 starter files open: the row expands in place with README, .gitignore and licence; the summary line follows the choices.
- R21 public with warning: the warning card sits between Visibility and Description.

## Review and secret guard (R22–R26)

- R22 clean: header "ORG/NAME · PRIVATE" + "Review before the push", note "Nothing flagged", the table headed "N files to commit · size", the confirmation row, Back + "Commit and push" at the bottom right (disabled until the box is ticked).
- R23 flagged: secret banner "2 files look like a secret." with "Add them to .gitignore"; flagged rows tinted, each with its reason line and an "Add to .gitignore" link. Differs: the hint "Tick the box above to continue." is shown in the body, above the footer.
- R24 big file: the banner names the file over 100 MB; Commit and push stays disabled with the hint.
- R25 after .gitignore: the banner changes to "N files added to .gitignore", the flagged rows leave the table.
- R26 public, stronger warning: the red "will be public" banner above the secret banner; the push button is destructive-coloured and says "Commit and push publicly".

## Clone from GitHub (R27–R31)

- R27 list loading: search field and skeleton rows in the panel.
- R28 search results: search field, result rows with visibility badge, description and "Pushed N ago", the chosen row marked by a left bar; "Clone into" as two radio cards; CLI block; Cancel + "Clone and add". Differs: the design's rows share one bordered list and the CLI block is cut at the footer in the design (here it wraps); times read "2 d ago" where the design says "17 h ago".
- R29 no results: dashed empty card with the search wording; Clone and add disabled.
- R30 pasted URL: the "Recognised owner/name from the pasted URL" note over a single row.
- R31 already added: the row carries the Added badge and the note "is already added" with "Open it"; Clone and add disabled.

## Progress (R32–R35), against the demo

- R32 running: panel header with the folder path and "Setting up <name>"; the step list with a spinner on the running step. Differs from the demo: no timing per step and no connector line between the steps; step details are mifal's own wording ("Make the folder", "Start git") where the demo shows the git commands.
- R33 step failed: the warning note, the failed step with the git error in a red box, "Copy error" + "Retry from here" in the footer (the demo puts them under the error, in the body).
- R34 resumed: the note "Picked up where it stopped." above the list.
- R35 done: the "Added to mifal as …" card; the footer holds "What are you building?" and "Open <name>" (the demo has them in the card).

## Kickoff (R36–R38), against the demo

- R36 prompt: "<name> IS READY" / "What are you building?", the sentence, a text area, Later + "Plan it ›" in the footer. Same as the demo apart from the footer sitting at the bottom of the panel, where the demo puts the buttons under the text area.
- R37 New ticket flow and R38 run / design / backlog choice: these steps are the New ticket dialog (planner chat, Grill me, board step) over the workspace, as before (#1023); they are not drawn in the right panel. The demo draws them inside the panel. **Difference:** the dialog, not the panel. The Feature-design-hidden state (`kickoff--design-hidden`) is an extra shot.


## Phone (360): differences, named

Opened side by side with `screenshots/360-light/`: R17 (new-repo-form--default) and, earlier, R23. The other 360 states and all dark shots were **not** opened one by one; the structural differences below come from the shared step frame, so they hold for every create, review, clone, progress and kickoff state on the phone, and the per-state lines above that describe desktop shots are **not compared** at 360 or in dark unless named here.

- **Container**: the design is a bottom sheet with a grabber, a back chevron and the small-caps context line ABOVE the title ("~/DEV/NEW-IDEA", then "New GitHub repo"). Built keeps the existing modal: a centred "Create a repo" heading with its description, then the step title with the context line BELOW it. No back chevron on the phone (the footer has Cancel / Back).
- **Footer**: the design pins Cancel and the primary action side by side at the bottom of the sheet. Built stacks them (primary first, Cancel below) at the end of the scrolling body, so on a short phone they are below the fold.
- **Owner**: the label says "organisation" for an org and "you" only for the user; the design's shot has the user's own account.
- **Fields**: Description is a one-line input (the design has a taller box); the Starter files row is a collapsible with a chevron and shows "README" only when nothing else is set (the design shows "README · .gitignore Node · MIT"); the "is free" line is green where the design's is blue (theme colour).
- **CLI block**: in the flow it sits above the actions; in the design it is cut off by the pinned footer.
- Progress and Kickoff on the phone: compared with the demo's 360 shots (`built/demo/360-*.png`) for structure only; the footer order on Progress is Copy error before Retry, and the done buttons sit in the stacked footer.

## R37 and R38 on desktop: not in the right panel

The kickoff's New ticket flow (planner chat, Grill me, board step, and the run / design / backlog choice) still opens the existing New ticket dialog over the workspace, as in #1023. Its chat needs about 1000 px and its board step about 1200 px; the panel is 480 px, so drawing it there needs a re-layout of the 1,400-line `NewTicketDialog`, which is a separate ticket. The acceptance criterion "every screen of R17–R38 shows in the right panel" is therefore **not met for R37 and R38**; this is declared as a deviation in the hand-over, not only here.

## Columns while Progress or Kickoff is open

The job and the prompt belong to the folder, so the columns, shortcut chips, breadcrumbs and address bar are locked (inert, dimmed) while they show; a click cannot move the highlight. Covered by `FolderWorkspace.test.tsx` ("a locked workspace …").

## Phone (360): differences, state by state (#1057)

The phone keeps #1021's modal (full-width sheet from the top, centred heading), as the ticket says. The 360 design and built shots were opened side by side for R17, R23 and R28 (light); the same layout code renders every other state, so the lines for them are inferred from those three and from the e2e run, and the dark shots differ in theme colours only (not opened one by one).

Differences that hold in every phone state (R17–R31):
- **Header.** The design is a bottom sheet with a grab handle, a back chevron, the small-caps context line above the title ("INTO ~/DEV", "ORENK/RECIPES-SITE · PRIVATE") and the page dimmed behind it. The built one is a modal with the centred "Add repo"-style heading and subtitle, and the context line plus title under it ("Review before the push" with "orenk/recipes-site · private" below).
- **Footer.** The design pins Cancel / Back and the primary action side by side at the bottom. The built footer is at the end of the scrolling body, with the primary full width above Cancel.
- **Colours.** The warning banner is amber in the built shot where the design's is red; the primary is dark, the highlight violet.
- **Data.** Names, sizes and times follow the e2e seed (R23: "7 files · 129 B" where the design has "10 files · 441.9 KB"; R28: "2 d ago" and two rows, the design has three).

Per state:
- R17–R21 (form): the differences above; Description is one line; Starter files summary shows "README" only (R17 opened).
- R22–R26 (review): R23 opened: the design's flagged rows carry a red reason line only, the built ones have an amber reason line and an "Add to .gitignore" link on each row; the built file list is longer on screen because it sits above a "I checked this list" row and the hint "Tick the box above to continue." R22, R24, R25 and R26 not opened; same structure.
- R27–R31 (clone): R28 opened: the design's rows share one bordered list and the chosen row has a blue-tinted fill plus a left bar; built rows are separate cards with a left bar only, the design shows three rows and the built two. "Clone into" radio cards match; the built CLI block is shown between the cards and the button where the design omits it. R27, R29, R30 and R31 not opened.
- R32–R38: compared with the demo only at desktop; the demo's 360 shots in `built/demo/` were produced but not opened next to the built ones.

## R37 and R38: still the New ticket dialog (not in the right panel)

R37 (planner chat, Grill me, board step) and R38 (run / design / backlog) open in the existing New ticket dialog over the workspace on desktop, as before. The planner chat needs ~1000 px and the board step ~1200 px, the panel is 480 px; drawing them there is a re-layout of `NewTicketDialog` (1,377 lines) and is out of this ticket's size. The e2e tests R36–R38 pass and their shots are in `built/`. This is a declared deviation: the acceptance criterion "every screen of R17–R38 shows in the right panel" is met for R17–R36 only. The owner has to narrow the criterion or open a follow-up ticket for the `NewTicketDialog` re-layout; this run cannot create issues.

## Run on the final code

`npx playwright test e2e/add-repo-create.spec.ts e2e/add-repo-kickoff.spec.ts --project=desktop-chromium` → 27 passed.
