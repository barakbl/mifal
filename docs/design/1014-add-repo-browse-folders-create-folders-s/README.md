# Add repo: browse folders, create folders, start a new GitHub project from the dialog

Design of #1014.

- Demo: option `a`, version `v3` (`demo/index.html`; open it in a browser).
- UI review: The v3 changes mostly land: the loading label, the refused wording, the long-path tail, the "Clone a different repo instead" link and the 44px inputs all show correctly in the 360 shots. Two issues remain in the 12 shots I viewed. The CLI command breaks in the middle of a word, and the unreadable state shows the absolute home path. I did not open the other shots, such as desktop and dark.
- UX review: v3 fixes most earlier issues: loading text, plain refusal wording, a clone link in place of the full card, and a wrapped CLI block. Remaining problems are small and visible in the 360 shots: the unreadable state leaks an absolute path, the 'Choose' button is disabled with no visible reason, and the new-folder cancel button is a small target.
- Screenshots: `screenshots/` (`index.json` lists them).
- Flow map: `flows.json` (3 transitions between the screens, each wired by one ticket).
- Spec: `spec.json` (61 requirements `R1`…, each owned by one ticket).
- Brief: `brief.md`.

Tickets made from this design start with `<!-- mifal:design 1014-add-repo-browse-folders-create-folders-s -->`: the dev reviewers check the result against these screenshots. The demo is a reference for layout, flow, states and copy, not code to copy.
