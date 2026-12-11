/* Fake data for the Daily demo. Shapes follow mifal's own types:
   AgentSummary (agents.ts), RunSummary (board.ts), RunChatMessage (chat.ts), OpenTicketAction (chat.py).
   Nothing here is real data. */
(function () {
  'use strict';

  var repo = { full_name: 'barakbl/mifal', default_branch: 'main' };
  var usage = { used_pct: 62, resets_at: '2026-12-11T13:40:00Z' };

  function agent(role, description, model) {
    return { file: 'agent-' + role + '.md', name: role, description: description, model: model, role: role };
  }
  var AG = {
    planner: agent('planner', 'Turns a ticket into a brief and a plan.', 'claude-opus-5-5'),
    coder: agent('coder', 'Writes the change and its tests.', 'claude-opus-5-5'),
    reviewer: agent('reviewer', 'Reviews the diff against the brief.', 'claude-sonnet-5-5'),
    explorer: agent('explorer', 'Reads the repo and answers questions about it.', 'claude-haiku-5-5'),
    designer: agent('designer', 'Builds clickable demos from a brief.', 'claude-opus-5-5')
  };

  function run(ticket, seq, kind, status, title, extra) {
    var r = {
      ticket: String(ticket), seq: seq, kind: kind, status: status,
      workflow_id: 'default', workflow_version: 3,
      issue: { number: ticket, title: title },
      created_at: '2026-12-11T07:58:12Z', started_at: '2026-12-11T08:02:40Z',
      finished_at: null, duration_ms: null, cost_usd: 2.18, error: null, pr: null,
      current: [], risk: null, waiting_step: null, wait_reason: null, wait_until: null, waited_ms: 0
    };
    for (var k in extra) r[k] = extra[k];
    return r;
  }

  /* Every agent with an active ticket or run in the repo. */
  var participants = [
    { id: 'coder-651', agent: AG.coder, run: run(651, 2, 'build', 'running', 'Mark stubs orphaned when the ticket they wait on closes unmerged', { current: ['coder'], cost_usd: 3.42 }) },
    { id: 'reviewer-649', agent: AG.reviewer, run: run(649, 1, 'build', 'running', 'SSH host-detail fields in the wizard', { current: ['reviewer'], cost_usd: 1.07 }) },
    { id: 'planner-658', agent: AG.planner, run: run(658, 1, 'build', 'waiting', 'Daily: per-repo agent stand-up run by a scrum master', { waiting_step: 'User reviews', cost_usd: 0.84 }) },
    { id: 'explorer-655', agent: AG.explorer, run: run(655, 1, 'build', 'running', 'Find where merge stages are written', { current: ['explorer'], cost_usd: 0.31 }) },
    { id: 'coder-647', agent: AG.coder, run: run(647, 3, 'build', 'waiting', 'Retry the push when the remote rejects a stale ref', { wait_reason: 'usage_limit', wait_until: '2026-12-11T13:40:00Z', cost_usd: 4.96 }) }
  ];

  var extraTitles = [
    [640, 'designer', 'Settings page for webhook secrets'],
    [636, 'coder', 'Show the cost of each step in the run timeline'],
    [633, 'reviewer', 'Flaky test guard: name the leaked thread'],
    [629, 'coder', 'Keep the inbox scroll position across reloads'],
    [626, 'explorer', 'Map which checks run on stacked umbrellas'],
    [622, 'planner', 'Split the brain librarian into read and write roles'],
    [618, 'coder', 'Usage-limit banner on the board']
  ];
  var manyParticipants = participants.concat(extraTitles.map(function (t, i) {
    return { id: t[1] + '-' + t[0], agent: AG[t[1]], run: run(t[0], 1 + (i % 3), 'build', i % 4 === 3 ? 'waiting' : 'running', t[2], { current: [t[1]] }) };
  }));

  var humans = {
    me: { id: 'me', name: 'You', initials: 'YO', role_label: 'Maintainer' },
    dana: { id: 'dana', name: 'Dana K.', initials: 'DK', role_label: 'Maintainer' }
  };
  var scrumMaster = {
    id: 'sm', agent: { file: 'agent-scrum-master.md', name: 'scrum-master', description: 'Runs the daily: asks each agent for its report, follows up and writes the summary.', model: 'claude-sonnet-5-5', role: null }
  };

  /* Transcript messages. `role`/`content` mirror RunChatMessage; `from`, `kind`, `at` and `report` are daily-specific. */
  function m(id, from, kind, at, content, report) {
    var role = from === 'me' || from === 'dana' ? 'user' : 'assistant';
    var msg = { id: id, from: from, kind: kind, role: role, at: '2026-12-11T' + at + ':00Z', content: content || '' };
    if (report) msg.report = report;
    return msg;
  }

  var opening = [
    m('m1', 'system', 'system', '09:30', 'Daily started by You · 5 agents, 2 people'),
    m('m2', 'sm', 'prompt', '09:30', 'Morning. Five agents have active work in barakbl/mifal. One at a time: what moved since yesterday, what is next, and what blocks you. @coder-651, you first.'),
    m('m3', 'coder-651', 'report', '09:31', '', {
      done: ['Orphan detection for stubs whose ticket closed without merging', 'Owner prompt with three choices: turn into a ticket, re-point, drop'],
      next: ['Tests for re-pointing a stub to another ticket', 'Open the PR once the step 04 checks pass'],
      blockers: []
    }),
    m('m4', 'sm', 'prompt', '09:32', 'Thanks. @reviewer-649, your turn.'),
    m('m5', 'reviewer-649', 'report', '09:32', '', {
      done: ['Reviewed the SSH host-detail fields in the wizard (#648)'],
      next: ['Second pass on #649 after the Coder’s fixes'],
      blockers: ['Apply stays disabled for SSH drafts. Is that intended until the #638 follow-up lands?']
    }),
    m('m6', 'me', 'message', '09:34', '@reviewer-649 yes, keep Apply disabled for SSH drafts for now. That is intended.'),
    m('m7', 'reviewer-649', 'reply', '09:34', 'Got it. I’ll drop that blocker and approve once the tests are green.'),
    m('m8', 'sm', 'prompt', '09:35', '@planner-658, you’re next.'),
    m('m9', 'planner-658', 'report', '09:35', '', {
      done: ['Brief for the Daily feature approved', 'Three design directions are being built'],
      next: ['Collect the design pick at User reviews'],
      blockers: ['Waiting on a maintainer to pick a design option']
    }),
    m('m10', 'dana', 'message', '09:36', 'I’ll look at the design options right after this.'),
    m('m11', 'sm', 'prompt', '09:36', '@explorer-655, go ahead.')
  ];

  var explorerStreaming = 'Mapped where run state is written. The runtime writes run.json after each step, but the merge stages only land in';

  var explorerReport = m('m12', 'explorer-655', 'report', '09:38', '', {
    done: ['Mapped where run state is written: run.json after each step', 'Found that merge stages are only kept in memory'],
    next: ['Write down the three call sites that would need to persist merge stages'],
    blockers: []
  });

  var waitingTail = [
    m('w1', 'me', 'message', '09:37', '@coder-651 @coder-647 will either of you touch runtime/merge.py today? I want to avoid a conflict.'),
    m('w2', 'sm', 'reply', '09:37', 'Asked both. Waiting for their replies before we move on.')
  ];

  var failedTail = [
    m('f1', 'explorer-655', 'failed', '09:38', 'Did not answer within 90 s. Its run is mid-step (explorer, 41 min) and may be busy.'),
    m('f2', 'sm', 'prompt', '09:38', 'I’ll come back to @explorer-655 at the end. @coder-647, your turn.'),
    m('f3', 'coder-647', 'report', '09:39', '', {
      done: ['Retry on a stale-ref push rejection, with a backoff of 2, 4 and 8 s'],
      next: ['Resume after the usage-limit pause'],
      blockers: ['Paused for the 5-hour Claude usage limit until 13:40']
    })
  ];

  var closing = [
    explorerReport,
    m('c1', 'sm', 'prompt', '09:39', '@coder-647, last one.'),
    failedTail[2],
    m('c2', 'me', 'message', '09:41', '@coder-651 @coder-647 please agree on who edits runtime/merge.py before 13:40.'),
    m('c3', 'coder-651', 'reply', '09:42', 'I’ll take it. @coder-647 can rebase on mine after the pause.'),
    m('c4', 'sm', 'prompt', '09:43', 'That’s everyone. One blocker cleared, one waiting on a maintainer, four action items. Writing the summary now.'),
    m('c5', 'system', 'system', '09:44', 'Daily ended by the scrum master · 14 min')
  ];

  /* A long transcript for 12 agents, with one report holding a 300+ character word. */
  var longWord = 'tests/test_orphan_stubs.py::TestOrphanStubs::test_repoint_keeps_owner_prompt_after_closed_unmerged_ticket_and_reopened_parent_umbrella_with_stacked_subtickets_and_stale_refs_from_the_previous_merge_attempt_while_usage_limit_pause_is_active_and_the_runtime_restarts_mid_stage_without_losing_the_waiting_step_or_the_wait_until_timestamp_written_by_the_scheduler';
  var longTranscript = opening.slice(0, 5).concat([
    m('l1', 'sm', 'prompt', '09:33', '@coder-651, one more thing: which test is failing on CI?'),
    m('l2', 'coder-651', 'reply', '09:33', 'This one, only under --chaos-delay 0.3: ' + longWord)
  ], opening.slice(5, 11), [explorerReport], extraTitles.filter(function (t) { return t[0] !== 622; }).map(function (t, i) {
    return m('lr' + i, t[1] + '-' + t[0], 'report', '09:' + (40 + i * 2), '', {
      done: ['Progress on “' + t[2] + '”'],
      next: [i % 2 ? 'Open the PR' : 'Finish the tests'],
      blockers: i === 2 ? ['Needs a review slot today'] : []
    });
  }), [
    m('l9', 'dana', 'message', '09:55', 'Can @reviewer-633 take the review slot after lunch?'),
    m('l10', 'reviewer-633', 'reply', '09:55', 'Yes, 13:00 works.'),
    m('l11', 'sm', 'prompt', '09:56', '@designer-640, you’ve been quiet: anything blocking the settings page?'),
    m('l12', 'designer-640', 'reply', '09:56', 'No blockers. Two options are ready to compare.'),
    m('l13', 'sm', 'prompt', '09:57', '@planner-622, last one.')
  ]);

  var actionItems = [
    { id: 'a1', text: 'Pick a design option for #658', owner: 'me', ticket: '658', proposal: null, state: 'text' },
    { id: 'a2', text: 'Approve #649 once the tests are green; Apply stays disabled for SSH drafts', owner: 'reviewer-649', ticket: '649', proposal: null, state: 'text' },
    { id: 'a3', text: 'Coder #651 edits runtime/merge.py; #647 rebases on it after the 13:40 reset', owner: 'coder-651', ticket: '651', proposal: null, state: 'text' },
    {
      id: 'a4', text: 'Persist merge stages in run.json so a restart mid-stage resumes', owner: 'explorer-655', ticket: null, state: 'proposed',
      proposal: { type: 'open_ticket', title: 'Persist merge stages in run.json', body: 'run.json misses merge stages, so a restart mid-stage leaves the run stuck. The explorer found three call sites in runtime/merge.py that need to write the stage.' }
    }
  ];

  var summary = {
    headline: 'Five agents reported. One blocker cleared, one waits on a maintainer, one run is paused for the usage limit.',
    per_agent: [
      { id: 'coder-651', line: 'Orphan-stub detection done; tests for re-pointing next.' },
      { id: 'reviewer-649', line: 'Will approve #649 once green; SSH Apply stays disabled on purpose.' },
      { id: 'planner-658', line: 'Waiting on a design pick at User reviews.' },
      { id: 'explorer-655', line: 'Merge stages are kept only in memory; three call sites found.' },
      { id: 'coder-647', line: 'Push retry done; paused for the usage limit until 13:40.' }
    ],
    blockers: ['#658 waits on a maintainer to pick a design option', '#647 is paused for the 5-hour usage limit until 13:40']
  };

  var errors = {
    start: { code: 'usage_limit', message: 'The 5-hour Claude usage limit is at 100% until 13:40, so the scrum master cannot start. Agents keep their runs; try again after the reset.' },
    summary: { code: 'summarizer_failed', message: 'The scrum master exited with code 1 after 45 s while writing the summary. The transcript is saved.' },
    history: { status: 502, message: 'Could not read the saved dailies for barakbl/mifal (.mifal/dailies/ is not readable).' }
  };

  /* Past dailies. status: done | ended_by_user | summary_failed */
  var pastBase = [
    { started_at: '2026-12-10T09:30:00Z', duration_ms: 11 * 60000, status: 'done', n: 4, items: 3, by: 'You' },
    { started_at: '2026-12-09T09:32:00Z', duration_ms: 16 * 60000, status: 'done', n: 6, items: 5, by: 'Dana K.' },
    { started_at: '2026-12-08T10:05:00Z', duration_ms: 4 * 60000, status: 'ended_by_user', n: 3, items: 1, by: 'You' },
    { started_at: '2026-12-07T09:30:00Z', duration_ms: 9 * 60000, status: 'summary_failed', n: 5, items: 0, by: 'You' },
    { started_at: '2026-12-04T09:41:00Z', duration_ms: 13 * 60000, status: 'done', n: 5, items: 4, by: 'You' },
    { started_at: '2026-12-03T09:30:00Z', duration_ms: 8 * 60000, status: 'done', n: 2, items: 2, by: 'Dana K.' },
    { started_at: '2026-12-02T14:12:00Z', duration_ms: 21 * 60000, status: 'done', n: 9, items: 7, by: 'You' }
  ];
  var HEADLINES = [
    '{n} agents reported. The stale-ref push fix shipped; the merge-stage persistence ticket moved to the Backlog.',
    'Reviewer #633 asked for a second pass on the flaky-test guard; {n} agents reported and nobody was blocked.',
    '{n} agents reported. Usage-limit banner design agreed; the board change waits on a maintainer to pick an option.',
    'Two coders touched the same file, so they agreed on an edit order. {n} agents reported.',
    'The explorer mapped the checks that run on stacked umbrellas; the planner split the work into {n} sub-tickets.',
    'Settings page for webhook secrets is in review; {n} agents reported and one run is paused for the usage limit.'
  ];
  function pastItem(b, i) {
    var d = b.started_at;
    return {
      id: 'daily-' + d.slice(0, 10).replace(/-/g, '') + '-' + d.slice(11, 16).replace(':', ''),
      started_at: d,
      finished_at: new Date(Date.parse(d) + b.duration_ms).toISOString(),
      duration_ms: b.duration_ms,
      status: b.status,
      participant_count: b.n,
      action_item_count: b.items,
      started_by: b.by,
      headline: b.status === 'summary_failed' ? null : (i === 0
        ? 'Four agents reported. #645 merged; #647 hit a stale ref on push and will retry with backoff.'
        : HEADLINES[i % HEADLINES.length].replace('{n}', b.n))
    };
  }
  var past = pastBase.map(pastItem);
  var manyPast = [];
  var offset = 0;
  for (var i = 0; i < 64; i++) {
    var day = Date.parse('2026-12-10T09:30:00Z') - offset * 86400000;
    offset += i % 5 === 4 ? 3 : 1;
    var st = i % 11 === 6 ? 'summary_failed' : (i % 7 === 3 ? 'ended_by_user' : 'done');
    manyPast.push(pastItem({ started_at: new Date(day).toISOString().slice(0, 19) + 'Z', duration_ms: (6 + (i * 7) % 15) * 60000, status: st, n: 2 + (i * 3) % 8, items: (i * 5) % 6, by: i % 3 ? 'You' : 'Dana K.' }, i));
  }

  window.DAILY_DATA = {
    repo: repo, usage: usage, scrumMaster: scrumMaster, humans: humans,
    participants: participants, manyParticipants: manyParticipants,
    transcript: {
      opening: opening, explorerStreaming: explorerStreaming, explorerReport: explorerReport,
      waitingTail: waitingTail, failedTail: failedTail, closing: closing, long: longTranscript
    },
    summary: summary, actionItems: actionItems, errors: errors,
    past: past, manyPast: manyPast
  };
})();
