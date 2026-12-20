/* Fake data for the Challenger demo. Shaped like mifal's types (RunRow, CheckRunResult, Finding).
   Numbers are made up but sized like 919 runs between 22 Nov and 20 Dec 2026. */
(function () {
  'use strict';

  var LONG_PATH = 'server/src/mifal/runtime/merge_manager/stages/wait_for_required_checks_with_deadline_and_backoff_then_retry_on_github_secondary_rate_limit_and_report_back_to_the_attention_list_when_the_required_check_names_changed_between_the_workflow_file_and_the_branch_protection_rules_of_the_default_branch.py';

  var challenges = [
    {
      id: 'ch-0145', repo: 'mifal', target: 'runs', column: 'your_call',
      title: 'Do web tickets need a second code round because the plan skips the type file?',
      facts: [
        '41% of 87 web runs had rework, against 24% of the other 832 runs.',
        'In 29 of 36 web reworks the first failed check was tsc on web/src/lib/api/types.',
        'The plans of those 29 runs never named a file under web/src/lib/api/types.'
      ],
      evidence: { level: 'data', n: 87, source: '919 runs, 22 Nov – 20 Dec' },
      fact_check: null,
      cost: { usd_week: 38.4, basis: 'measured' },
      proposal: {
        kind: 'ticket', summary: 'Planner names the matching type file in every web plan.',
        draft: {
          title: 'Planner: name the matching type file in web plans',
          body: [
            '## Why',
            'Web runs fail tsc in the first code round when the plan leaves out the type file (29 of 36 reworks, 22 Nov – 20 Dec).',
            '## Change',
            '- When a plan touches web/src/routes or web/src/lib/components, the planner looks up the API call it uses and lists the type file under web/src/lib/api/types.',
            '- The plan check fails a web plan that changes an API field without naming its type file.',
            '## Done when',
            '- A test plan that adds a field to a run card names web/src/lib/api/types/board.ts.',
            '- The plan check test covers a plan with and without the type file.',
            '## Not in this ticket',
            '- Server schemas: they already have a check.'
          ].join('\n')
        }
      },
      ugly: 'Plans get longer for every web ticket, also for the 59% that already passed clean.',
      links: [
        { label: 'Run #1171 · round 2', kind: 'run' }, { label: 'Run #1166 · round 2', kind: 'run' },
        { label: 'Run #1158 · round 3', kind: 'run' }, { label: '26 more runs', kind: 'run' }
      ],
      opened_at: '2026-12-16T08:12:00Z', waiting_since: '2026-12-16T09:40:00Z'
    },
    {
      id: 'ch-0143', repo: 'mifal', target: 'setup', column: 'your_call',
      title: 'Does the security reviewer earn its $0.84 a run?',
      facts: [
        'It ran on 412 reviews and raised 9 serious findings.',
        '7 of the 9 were also raised by the main reviewer in the same round.',
        'The 2 it alone found were both in server/src/mifal/auth and both were fixed.'
      ],
      evidence: { level: 'data', n: 412, source: 'Reviews, 22 Nov – 20 Dec' },
      fact_check: null,
      cost: { usd_week: 46.2, basis: 'estimated' },
      proposal: {
        kind: 'setting', summary: 'Run the security reviewer only on diffs under auth/ or that touch .env handling.',
        setting: { name: 'reviewers.security.paths', from: 'every diff', to: 'server/src/mifal/auth/**, **/env*.py' },
        trade: {
          gain: 'About $40 a week less (estimated from 412 reviews; 61 touched those paths).',
          loss: 'It would not have seen 0 of its 2 unique findings, but nothing says the next one is in auth.'
        }
      },
      ugly: 'A security bug outside those paths would reach main with one reviewer fewer looking at it.',
      links: [{ label: 'Reviewers table · security', kind: 'setting' }, { label: 'Finding on PR #1140', kind: 'pr' }, { label: 'Finding on PR #1102', kind: 'pr' }],
      opened_at: '2026-12-17T14:30:00Z', waiting_since: '2026-12-17T15:02:00Z'
    },
    {
      id: 'ch-0141', repo: 'mifal', target: 'owner', column: 'your_call',
      title: 'Do you send plans back for wording more than for what they do?',
      facts: [
        '4 of your 11 plan send-backs in 30 days asked only for wording.',
        'Each added one plan round: $1.12 on average, 9 minutes of waiting.',
        'After the reword, none of the 4 plans changed a step.'
      ],
      evidence: { level: 'data', n: 11, source: 'Your plan answers, 20 Nov – 20 Dec' },
      fact_check: null,
      cost: { usd_week: 1.12, basis: 'measured' },
      cases: [
        { ticket: '#1102', date: '2026-11-24', note: 'Asked to say "step" instead of "stage".' },
        { ticket: '#1131', date: '2026-12-02', note: 'Asked for shorter sentences in Done when.' },
        { ticket: '#1160', date: '2026-12-11', note: 'Asked to drop the word "simply".' },
        { ticket: '#1177', date: '2026-12-15', note: 'Asked to name the page as it is in the app.' }
      ],
      proposal: { kind: 'owner', summary: 'Let the planner apply your past wording answers before it shows you a plan.' },
      ugly: 'You may be right each time: the wording is what makes a ticket readable to someone outside the repo.',
      links: [{ label: 'Plan answers on #1102, #1131, #1160, #1177', kind: 'run' }],
      opened_at: '2026-12-18T07:05:00Z', waiting_since: '2026-12-18T07:05:00Z'
    },
    {
      id: 'ch-0148', repo: 'mifal', target: 'brain', column: 'testing',
      title: 'Is the note "merge checks time out after 20 minutes" still true?',
      facts: [
        'PR #1195 raised the merge check limit to 45 minutes on 19 Dec.',
        'The note went into 31 prompts since then.'
      ],
      evidence: { level: 'fact_check', source: 'Fact check written 20 Dec' },
      fact_check: {
        state: 'running', script: 'grep -n "CHECKS_TIMEOUT" server/src/mifal/merge_manager.py',
        expected: 'CHECKS_TIMEOUT = 20 * 60', last_result: null, last_run_at: '2026-12-20T13:58:00Z',
        exit_code: null, duration_ms: 0, error: null
      },
      cost: { usd_week: 0.9, basis: 'estimated' },
      proposal: { kind: 'retire_note', summary: 'Retire the note if the fact check flips.', note: 'brain/runs/merge-checks-timeout.md' },
      ugly: 'If the check reads the wrong constant, runs lose a warning that still holds for the slow CI of eifo.',
      links: [{ label: 'Note · merge-checks-timeout', kind: 'note' }, { label: 'PR #1195', kind: 'pr' }],
      opened_at: '2026-12-20T13:51:00Z'
    },
    {
      id: 'ch-0146', repo: 'mifal', target: 'brain', column: 'testing',
      title: 'Is "the CLI is a uv tool install and goes stale" still true after #1150?',
      facts: ['#1150 reinstalls the CLI when server/pyproject.toml changes.', 'The note went into 64 prompts in 30 days.'],
      evidence: { level: 'fact_check', source: 'Fact check written 19 Dec' },
      fact_check: {
        state: 'flipped', script: 'diff <(mifal --version --json | jq -r .deps_hash) <(cd server && uv run python -m mifal.deps_hash)',
        expected: 'the two hashes differ after a new dependency', last_result: 'same hash: 4f1c0a9 / 4f1c0a9 (exit 0)',
        last_run_at: '2026-12-20T09:14:00Z', exit_code: 0, duration_ms: 2140, error: null
      },
      cost: { usd_week: 1.6, basis: 'estimated' },
      proposal: { kind: 'retire_note', summary: 'Retire the note: its claim no longer holds.', note: 'brain/setup/cli-separate-env.md' },
      ugly: 'Someone who installed the CLI before #1150 still has the old one and loses the hint.',
      links: [{ label: 'Note · cli-separate-env', kind: 'note' }, { label: 'PR #1150', kind: 'pr' }],
      opened_at: '2026-12-19T16:20:00Z'
    },
    {
      id: 'ch-0144', repo: 'mifal', target: 'brain', column: 'testing',
      title: 'Does the note "run_to_idle needs the stub clock" still match the harness?',
      facts: ['server/tests/engine_stubs.py was changed in #1188.', 'The note went into 22 prompts in 30 days.'],
      evidence: { level: 'fact_check', source: 'Fact check written 18 Dec' },
      fact_check: {
        state: 'holds', script: 'grep -n "def run_to_idle(.*clock" server/tests/engine_stubs.py',
        expected: 'a match with a clock parameter', last_result: '41:def run_to_idle(runtime, *, clock: FakeClock) -> None: (exit 0)',
        last_run_at: '2026-12-20T09:14:00Z', exit_code: 0, duration_ms: 180, error: null
      },
      cost: null,
      proposal: { kind: 'keep', summary: 'Keep the note; check it again when engine_stubs.py changes.' },
      ugly: 'A passing grep says the name is there, not that agents use it right.',
      links: [{ label: 'Note · run-to-idle-clock', kind: 'note' }],
      opened_at: '2026-12-18T11:00:00Z'
    },
    {
      id: 'ch-0142', repo: 'mifal', target: 'brain', column: 'testing',
      title: 'Is "GitHub rate limit resets on the hour" true for the app token?',
      facts: ['The note went into 9 prompts in 30 days.'],
      evidence: { level: 'fact_check', source: 'Fact check written 19 Dec' },
      fact_check: {
        state: 'error', script: 'gh api rate_limit --jq .resources.core.reset',
        expected: 'a reset time on the hour', last_result: null, last_run_at: '2026-12-20T09:15:00Z',
        exit_code: null, duration_ms: 60000, error: 'Timed out after 60 s: gh did not answer.'
      },
      cost: null,
      proposal: { kind: 'retire_note', summary: 'Retire the note if the reset time is not on the hour.' },
      ugly: 'The check needs the network, so it can fail for reasons that say nothing about the note.',
      links: [{ label: 'Note · github-rate-limit', kind: 'note' }],
      opened_at: '2026-12-19T10:40:00Z'
    },
    {
      id: 'ch-0147', repo: 'mifal', target: 'brain', column: 'new',
      title: 'Does the note "poll with a deadline, never sleep" change what agents write?',
      facts: [
        'The note went into 212 prompts in 30 days.',
        'Diffs with time.sleep: 0 of 212 runs with the note, 0 of 64 runs without it.'
      ],
      evidence: { level: 'data', n: 276, source: 'Runs and diffs, 22 Nov – 20 Dec' },
      fact_check: null,
      cost: { usd_week: 3.1, basis: 'estimated' },
      proposal: { kind: 'filler_off', summary: 'Turn the note\'s filler off: CLAUDE.md already says the same.' },
      ugly: 'The zero without the note may come from CLAUDE.md, which every run reads; drop that too and it may not stay zero.',
      links: [{ label: 'Note · poll-with-deadline', kind: 'note' }, { label: 'CLAUDE.md · flaky tests', kind: 'file' }],
      opened_at: '2026-12-20T11:30:00Z'
    },
    {
      id: 'ch-0150', repo: 'mifal', target: 'runs', column: 'new',
      title: 'Why did three merge runs wait on a required check that the workflow file no longer defines, and was the wait in ' + LONG_PATH + ' the reason the queue stalled for 2 h 14 min on 19 Dec?',
      facts: [
        'Runs #1181, #1183 and #1186 each waited 41 to 48 minutes in the merge stage.',
        'The step log names ' + LONG_PATH + '.'
      ],
      evidence: { level: 'data', n: 3, source: 'Merge stages, 19 Dec' },
      fact_check: null,
      cost: { usd_week: 12.0, basis: 'estimated' },
      proposal: { kind: 'ticket', summary: 'Merge stage stops waiting on a check name the workflow file does not define.', draft: { title: 'Merge stage: stop waiting on undefined required checks', body: '## Why\nThree runs waited on a check no workflow defines.\n## Change\n- Compare required check names with the workflow file before waiting.\n## Done when\n- A test with an unknown required check fails fast with the error form.' } },
      ugly: 'Branch protection may name a check on purpose before its workflow lands; failing fast would block those merges.',
      links: [{ label: 'Run #1181', kind: 'run' }, { label: 'Run #1183', kind: 'run' }, { label: 'Run #1186', kind: 'run' }],
      opened_at: '2026-12-20T12:02:00Z'
    },
    {
      id: 'ch-0151', repo: 'mifal', target: 'runs', column: 'new',
      title: 'Did #1190 need four review rounds?',
      facts: ['Run #1190 had four review rounds; the reviewer raised the same finding in rounds 2, 3 and 4.'],
      evidence: { level: 'data', n: 1, source: 'Run #1190' },
      fact_check: null,
      cost: null,
      proposal: { kind: 'look', summary: 'Not sure yet: a look will say whether the finding was right.' },
      ugly: 'One run proves little; the look may cost more than the rounds did.',
      links: [],
      opened_at: '2026-12-20T13:10:00Z'
    },
    {
      id: 'ch-0139', repo: 'mifal', target: 'brain', column: 'applied', done_by: 'challenger',
      title: 'Is "eifo deploys need the VM restarted" still true?',
      facts: ['eifo moved to the rolling deploy in #188 of eifo.', 'The note went into 17 prompts in 30 days.'],
      evidence: { level: 'fact_check', source: 'Fact check written 17 Dec' },
      fact_check: {
        state: 'flipped', script: 'grep -c "systemctl restart" deploy/deploy.sh',
        expected: '1 or more', last_result: '0 (exit 1)', last_run_at: '2026-12-18T06:00:00Z', exit_code: 1, duration_ms: 95, error: null
      },
      cost: { usd_week: 0.8, basis: 'estimated' },
      proposal: { kind: 'retire_note', summary: 'Retired the note: its claim is untrue.', note: 'brain/deploy/eifo-restart-vm.md' },
      ugly: 'If the rolling deploy is ever turned off, the restart is needed again and no note says so.',
      links: [{ label: 'Note · eifo-restart-vm (retired)', kind: 'note' }],
      opened_at: '2026-12-17T09:00:00Z', applied_at: '2026-12-18T06:01:00Z', undo_until: '2026-12-27T06:01:00Z',
      follow: { expected: 'No eifo deploy run asks for a VM restart.', deadline: '2027-01-08', standing: '0 of 6 deploy runs asked (measured)', progress: 0.2, end_result: null }
    },
    {
      id: 'ch-0137', repo: 'mifal', target: 'runs', column: 'applied', done_by: 'owner',
      title: 'Does the flaky-test hunt rerun tests that are already fixed?',
      facts: ['14 reruns a week hit tests whose fix had merged.', 'Each rerun costs $0.40 to $1.90.'],
      evidence: { level: 'data', n: 56, source: 'Flaky reruns, 22 Nov – 15 Dec' },
      fact_check: null,
      cost: { usd_week: 15.8, basis: 'measured' },
      proposal: { kind: 'ticket', summary: 'Skip a flaky test whose fix merged after the failure.', ticket: '#1194', draft: { title: 'Flaky hunt: skip tests fixed after the failure', body: '## Why\n14 reruns a week hit fixed tests.' } },
      ugly: 'A fix that did not really fix it is skipped too, until it fails again.',
      links: [{ label: 'Ticket #1194', kind: 'ticket' }, { label: 'PR #1195', kind: 'pr' }],
      opened_at: '2026-12-12T10:00:00Z', applied_at: '2026-12-15T17:20:00Z',
      follow: { expected: 'Reruns of already-fixed tests drop from 14 to under 3 a week.', deadline: '2027-01-03', standing: '4 this week, from 22 runs (measured)', progress: 0.55, end_result: null }
    },
    {
      id: 'ch-0133', repo: 'mifal', target: 'runs', column: 'closed', outcome: 'worked',
      title: 'Do conflict feedback runs start before main settles?',
      facts: ['9 conflict runs started within 2 minutes of another merge.'],
      evidence: { level: 'data', n: 9 }, fact_check: null, cost: { usd_week: 6.2, basis: 'measured' },
      proposal: { kind: 'ticket', summary: 'Wait 3 minutes after a merge before a conflict run.', ticket: '#1170' },
      ugly: 'Every conflict run now starts 3 minutes later, even alone.', links: [{ label: 'Ticket #1170', kind: 'ticket' }],
      opened_at: '2026-12-01T10:00:00Z', closed_at: '2026-12-14T10:00:00Z', end_result: 'Worked: 1 a week, from 6 (measured, 30 runs).'
    },
    {
      id: 'ch-0130', repo: 'mifal', target: 'setup', column: 'closed', outcome: 'did_not_work',
      title: 'Would Haiku 5.5 do the plan check as well as Sonnet 5.5?',
      facts: ['The plan check flagged the same issues in 40 of 44 sampled plans.'],
      evidence: { level: 'data', n: 44 }, fact_check: null, cost: { usd_week: 9.0, basis: 'estimated' },
      proposal: { kind: 'setting', summary: 'Plan check on Haiku 5.5 for two weeks.' },
      ugly: 'The 4 it missed were the plans with the most steps.', links: [],
      opened_at: '2026-11-28T10:00:00Z', closed_at: '2026-12-12T10:00:00Z', end_result: 'Did not work: missed plans rose from 2 to 7; setting put back.'
    },
    {
      id: 'ch-0128', repo: 'mifal', target: 'brain', column: 'closed', outcome: 'dismissed',
      title: 'Is the note on Hebrew titles in eifo read by runs that never touch titles?',
      facts: ['The note went into 140 prompts; 12 of those runs touched titles.'],
      evidence: { level: 'data', n: 140 }, fact_check: null, cost: { usd_week: 2.4, basis: 'estimated' },
      proposal: { kind: 'filler_off', summary: 'Turn its filler off outside title code.' },
      ugly: 'A run that adds a title field without knowing it is a title would miss it.', links: [],
      opened_at: '2026-12-03T10:00:00Z', closed_at: '2026-12-05T10:00:00Z',
      dismiss_reason: 'Titles show up in places the path does not tell you. Keep it everywhere.'
    },
    {
      id: 'ch-0126', repo: 'mifal', target: 'runs', column: 'closed', outcome: 'not_proven',
      title: 'Do Friday runs fail more often than the rest of the week?',
      facts: ['Friday fail share 11% against 8%, from 131 Friday runs.'],
      evidence: { level: 'data', n: 131 }, fact_check: null, cost: null,
      proposal: { kind: 'look', summary: 'No change: the gap is inside the noise.' },
      ugly: 'Four more Fridays could still show a real gap.', links: [],
      opened_at: '2026-12-06T10:00:00Z', closed_at: '2026-12-09T10:00:00Z', end_result: 'Not proven: the gap is within the noise for 131 runs.'
    }
  ];

  /* Filler to reach 40 challenges (the "40 challenges" state). */
  var fill = [
    ['runs', 'Do runs on stacked umbrellas redo the parent\'s plan?'],
    ['brain', 'Is "tailnet port is 8443" still true?'],
    ['setup', 'Does the checker need high effort on small diffs?'],
    ['runs', 'Do explore runs that end with no idea still cost $2 or more?'],
    ['brain', 'Does the note on launchd PATH still apply after #603?'],
    ['runs', 'Do feedback runs for "stub" repeat the same fix?'],
    ['setup', 'Is the 120 s test timeout too short for the merge tests?'],
    ['brain', 'Is "Ollama GLM drops tools" still true for the new model?'],
    ['runs', 'Do runs that ask 3 or more plan questions end with rework?'],
    ['brain', 'Does the note on skills-hub keys go into runs that never touch it?'],
    ['setup', 'Does the second planner round find anything the first missed?'],
    ['runs', 'Do web runs on Mondays wait longer for review?'],
    ['brain', 'Is "run.json misses merge stages" still true after #268?']
  ];
  var cols = ['new', 'new', 'testing', 'your_call', 'applied', 'closed', 'closed', 'closed'];
  var outcomes = ['worked', 'not_proven', 'dismissed', 'did_not_work'];
  var many = challenges.slice();
  for (var i = 0; many.length < 40; i++) {
    var f = fill[i % fill.length];
    var col = cols[i % cols.length];
    var fc = f[0] === 'brain';
    many.push({
      id: 'ch-0' + (100 + i), repo: 'mifal', target: f[0], column: col,
      title: f[1] + (i >= fill.length ? ' (runs #' + (1040 + i * 3) + '–#' + (1060 + i * 3) + ')' : ''),
      facts: ['Seen in ' + (4 + (i * 7) % 30) + ' runs between 22 Nov and 20 Dec.'],
      evidence: fc ? { level: 'fact_check' } : { level: 'data', n: 4 + (i * 7) % 30 },
      fact_check: fc ? { state: ['holds', 'flipped', 'running'][i % 3], script: 'grep -n …', expected: 'a match', last_result: null } : null,
      cost: i % 4 === 3 ? null : { usd_week: Math.round(((i * 37) % 290) / 10 + 0.6) , basis: i % 2 ? 'estimated' : 'measured' },
      proposal: { kind: fc ? 'retire_note' : 'ticket', summary: fc ? 'Retire the note if the check flips.' : 'A ticket draft once the data holds.' },
      ugly: 'The pattern may come from a few large tickets.', links: [],
      opened_at: '2026-12-' + String(1 + (i % 19)).padStart(2, '0') + 'T10:00:00Z',
      waiting_since: col === 'your_call' ? '2026-12-19T10:00:00Z' : undefined,
      done_by: col === 'applied' ? (i % 2 ? 'challenger' : 'owner') : undefined,
      undo_until: col === 'applied' && i % 2 ? '2026-12-26T10:00:00Z' : undefined,
      outcome: col === 'closed' ? outcomes[i % 4] : undefined
    });
  }

  var rulings = [
    {
      id: 'ru-07', from: 'ch-0122', pattern: 'Plan send-backs for wording',
      reason: 'Wording send-backs are on purpose: tickets are read by people outside the repo.',
      kept_at: '2026-12-02T09:00:00Z', cases_then: 3, cases_now: 7, raised_again: true
    },
    {
      id: 'ru-05', from: 'ch-0128', pattern: 'Hebrew titles note read outside title code',
      reason: 'Titles show up in places the path does not tell you. Keep it everywhere.',
      kept_at: '2026-12-05T10:00:00Z', cases_then: 140, cases_now: 151
    },
    {
      id: 'ru-04', from: 'ch-0109', pattern: 'Merging on Friday evening',
      reason: 'I merge on Fridays because that is when I have time. Not a pattern to fix.',
      kept_at: '2026-11-29T18:00:00Z', cases_then: 4, cases_now: 5
    },
    {
      id: 'ru-02', from: 'ch-0104', pattern: 'Skipping the second review on docs-only PRs',
      reason: 'Docs PRs get the site test; a second review adds nothing.',
      kept_at: '2026-11-25T12:00:00Z', cases_then: 6, cases_now: 6
    }
  ];

  var budget = {
    cap: 25, week_start: '2026-12-14', resets: 'Mon 21 Dec',
    spent: { under: 11.4, near: 22.1, at: 25.0 },
    by_kind: [
      { kind: 'Looks', usd: 7.2, count: 14, paid: true },
      { kind: 'Writing fact checks', usd: 2.6, count: 9, paid: true },
      { kind: 'Note rewrites queued', usd: 1.1, count: 3, paid: true },
      { kind: 'Fact check runs', usd: 0, count: 61, paid: false },
      { kind: 'Scorecards', usd: 0, count: 219, paid: false }
    ],
    by_challenge: [
      { id: 'ch-0145', usd: 2.4 }, { id: 'ch-0143', usd: 1.9 }, { id: 'ch-0150', usd: 1.6 },
      { id: 'ch-0141', usd: 1.2 }, { id: 'ch-0148', usd: 0.9 }, { id: 'ch-0147', usd: 0.7 }, { id: 'other (8)', usd: 2.7 }
    ],
    ledger: [
      { at: '2026-12-20T13:51:00Z', kind: 'Writing fact check', ch: 'ch-0148', model: 'Sonnet 5.5', usd: 0.18 },
      { at: '2026-12-20T13:10:00Z', kind: 'Look', ch: 'ch-0151', model: 'Sonnet 5.5', usd: 0.74 },
      { at: '2026-12-20T12:02:00Z', kind: 'Look', ch: 'ch-0150', model: 'Sonnet 5.5', usd: 0.96 },
      { at: '2026-12-20T11:30:00Z', kind: 'Look', ch: 'ch-0147', model: 'Sonnet 5.5', usd: 0.52 },
      { at: '2026-12-20T09:14:00Z', kind: 'Fact check runs (6)', ch: '—', model: 'no model', usd: 0 },
      { at: '2026-12-19T16:20:00Z', kind: 'Writing fact check', ch: 'ch-0146', model: 'Sonnet 5.5', usd: 0.22 },
      { at: '2026-12-18T07:05:00Z', kind: 'Look', ch: 'ch-0141', model: 'Sonnet 5.5', usd: 0.88 },
      { at: '2026-12-17T14:30:00Z', kind: 'Look', ch: 'ch-0143', model: 'Sonnet 5.5', usd: 0.99 }
    ],
    past: [
      { week: '23 Nov', usd: 14.2, hit: false }, { week: '30 Nov', usd: 21.7, hit: false },
      { week: '7 Dec', usd: 25.0, hit: true, hit_on: 'Fri 11 Dec' }, { week: '14 Dec', usd: null, hit: false }
    ]
  };

  /* Clean pass rate per day, 22 Nov – 20 Dec (29 days). */
  var clean = [52, 54, 51, 55, 53, 56, 54, 55, 57, 53, 56, 58, 55, 57, 56, 59, 57, 58, 60, 57, 59, 61, 58, 60, 62, 60, 61, 63, 61];
  var dashboard = {
    range: '22 Nov – 20 Dec', runs: 919, merged: 702,
    clean_pass: { now: 61, start: 52, series: clean },
    markers: [
      { day: 9, id: 'ch-0118', label: 'Planner asks fewer plan questions (applied 1 Dec)' },
      { day: 19, id: 'ch-0133', label: 'Conflict runs wait for main (applied 11 Dec)' },
      { day: 23, id: 'ch-0137', label: 'Flaky hunt skips fixed tests (applied 15 Dec)' }
    ],
    tiles: [
      { k: 'Rework share', v: '29%', d: '−4 pts since 22 Nov', good: true },
      { k: 'Cost per merged ticket', v: '$3.84', d: '−$0.41 since 22 Nov', good: true },
      { k: 'Brain weight', v: '4.1k', unit: 'tokens a run', d: '9% of input', good: null },
      { k: 'Runs needing help', v: '23', d: '2.5% of 919 runs', good: null }
    ],
    own: {
      opened: 46, proven: 19, not_proven: 8, accepted: 11, dismissed: 6, done_by_itself: 7, undone: 1,
      hit_rate: 41, gains_measured: 61, gains_estimated: 118, oldest_waiting_days: 4
    },
    repos: [
      { repo: 'mifal', runs: 611, clean: 61, rework: 29, cpm: 3.84 },
      { repo: 'eifo', runs: 266, clean: 66, rework: 24, cpm: 2.91 },
      { repo: 'tvil', runs: 42, clean: 48, rework: 37, cpm: 5.12 }
    ]
  };

  var scorecards = {
    clean: {
      run: '#1191', title: 'Homepage: count visits with GoatCounter', ticket: '#1196', status: 'merged', finished_at: '2026-12-20T10:42:00Z',
      plan_rounds: 1, questions: 1, questions_by: 'planner settled 1', code_rounds: 1, failed_checks: 0, review_rounds: 1,
      serious: 0, serious_outcomes: '—', helped: 'nobody', rework_share: 0, cost: 2.14,
      by_role: [['Planner', 0.38], ['Coder', 1.12], ['Reviewers', 0.46], ['Checker', 0.18]]
    },
    rework: {
      run: '#1188', title: 'Measure whether brain notes help', ticket: '#1192', status: 'merged', finished_at: '2026-12-19T22:10:00Z',
      plan_rounds: 2, questions: 3, questions_by: 'you settled 1, planner 2', code_rounds: 3, failed_checks: 2, review_rounds: 2,
      serious: 2, serious_outcomes: '1 fixed, 1 wrong (checker said no)', helped: 'you, once (plan)', rework_share: 38, cost: 9.62,
      by_role: [['Planner', 1.41], ['Coder', 5.20], ['Reviewers', 2.33], ['Checker', 0.68]],
      rework_start: 'Code round 1: tsc failed on web/src/lib/api/types/brain.ts (field missing).'
    },
    failed: {
      run: '#1186', title: 'Merge stage waits for required checks', ticket: '#1183', status: 'failed', finished_at: '2026-12-19T15:30:00Z',
      plan_rounds: 1, questions: 0, questions_by: '—', code_rounds: 2, failed_checks: 3, review_rounds: 0,
      serious: 0, serious_outcomes: '—', helped: 'nobody', rework_share: 64, cost: 6.05,
      by_role: [['Planner', 0.52], ['Coder', 4.90], ['Reviewers', 0], ['Checker', 0.63]],
      fail_class: 'checks-timeout', first_cause: 'tests/test_merge_manager.py::test_checks_running_longer_than_the_old_limit hung after 20 min',
      seen_before: [{ run: '#1181', date: '19 Dec' }, { run: '#1179', date: '18 Dec' }, { run: '#1172', date: '17 Dec' }, { run: '#1164', date: '15 Dec' }, { run: '#1139', date: '9 Dec' }, { run: '#1121', date: '4 Dec' }]
    }
  };

  var notes = [
    { id: 'n-31', title: 'Merge checks time out after 20 minutes', path: 'runs/merge-checks-timeout.md', reads: 31, fc: 'running', checked: '20 Dec, 13:58' },
    { id: 'n-28', title: 'run_to_idle needs the stub clock', path: 'tests/run-to-idle-clock.md', reads: 22, fc: 'holds', checked: '20 Dec, 09:14', result: '41:def run_to_idle(runtime, *, clock: FakeClock) -> None:' },
    { id: 'n-22', title: 'The CLI is a uv tool install and goes stale on new deps', path: 'setup/cli-separate-env.md', reads: 64, fc: 'flipped', checked: '20 Dec, 09:14', result: 'same hash: 4f1c0a9 / 4f1c0a9' },
    { id: 'n-19', title: 'Poll with a deadline, never sleep', path: 'tests/poll-with-deadline.md', reads: 212, fc: null },
    { id: 'n-12', title: 'Never wait with pgrep -f loops', path: 'tests/no-pgrep-loops.md', reads: 188, fc: null }
  ];
  var retired = [
    { id: 'n-17', title: 'eifo deploys need the VM restarted', path: 'deploy/eifo-restart-vm.md', reason: 'Fact check flipped: deploy.sh has no restart since the rolling deploy.', at: '18 Dec', undo_until: '27 Dec', ch: 'ch-0139' },
    { id: 'n-09', title: 'Tailnet UI is on port 8080', path: 'setup/tailnet-port.md', reason: 'Fact check flipped: the service listens on 8443.', at: '12 Dec', undo_until: '21 Dec', ch: 'ch-0112' }
  ];

  var dropped = [
    { title: 'Did review round 2 of run #1179 miss the null check?', why: 'Points at step "review-2" of run #1179, which has one review round.' },
    { title: 'Is the note "deploy keys rotate monthly" stale?', why: 'Points at note deploy/keys-monthly.md, which does not exist.' },
    { title: 'Did run #1204 retry the checker three times?', why: 'Points at run #1204, which does not exist yet.' }
  ];

  var triage = {
    bug: { id: '#1201', title: 'Merge button stays disabled after checks pass', reported: '19 Dec, 21:04', by: 'owner' },
    guess: { ticket: '#1176', title: 'Merge panel: wait for required checks', pr: 'PR #1180', merged: '16 Dec', fit: 'high',
      why: ['PR #1180 changed web/src/lib/merge/state.ts, the file that sets the button state.', 'The bug was first seen on the next merge after #1180.', 'No other merged PR touched the merge panel since 10 Dec.'] },
    others: [{ ticket: '#1169', title: 'Checks list: group by workflow' }, { ticket: '#1158', title: 'Run card: show required checks' }]
  };

  window.MIFAL_DATA = {
    repo: 'mifal', repos: ['mifal', 'eifo', 'tvil'], today: '2026-12-20',
    challenges: challenges, many: many, rulings: rulings, budget: budget, dashboard: dashboard,
    scorecards: scorecards, notes: notes, retired: retired, dropped: dropped, triage: triage,
    error_payload: { error: 'look_failed', detail: 'model timed out after 240 s', cost_usd: 0.31, next: 'retry the look, or close the challenge' }
  };
})();
