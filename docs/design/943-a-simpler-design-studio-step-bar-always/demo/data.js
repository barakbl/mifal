/* Fake data for the Design Studio demo (option B). Shapes follow the repo's types:
   PlannerQuestion / StepReview, StepProgressData, CheckRunResult, FinishTicket / FinishRequest. */
(function () {
  'use strict';

  var LONG_WORD = 'saved-search-filter-chip-overflow-in-the-header-' + 'x'.repeat(60);

  var steps = [
    { id: 'brief', label: 'Brief', hint: 'Write and approve the brief' },
    { id: 'options', label: 'Options', hint: 'Propose design directions' },
    { id: 'build', label: 'Build', hint: 'Build and pick one' },
    { id: 'refine', label: 'Refine', hint: 'Change the demo' },
    { id: 'approve', label: 'Approve', hint: 'Approve the screenshots' },
    { id: 'finish', label: 'Finish', hint: 'Split into tickets' }
  ];

  /* question_items as in StepReview (#622): options plus the recommended one */
  var questions = [
    {
      id: 'q1',
      question: 'Are saved searches private by default, or shared with the whole team?',
      options: [
        { id: 'private', label: 'Private by default, share on demand' },
        { id: 'team', label: 'Shared with the team by default' }
      ],
      recommended: 'private',
      answer: null
    },
    {
      id: 'q2',
      question: 'How many saved searches show in the board header before the rest fold into “More”?',
      options: [
        { id: '3', label: 'Three' },
        { id: '5', label: 'Five' },
        { id: 'all', label: 'All of them, scrolling' }
      ],
      recommended: '5',
      answer: '5'
    }
  ];

  var brief = {
    title: 'Saved searches on the board',
    issue: 412,
    sections: [
      { h: 'Goals', items: ['Save a board filter in two clicks', 'Switch between saved searches from the header', 'Share a search with a link'] },
      { h: 'Screens', items: ['Board with saved searches', 'Save search dialog', 'Manage saved searches'] },
      { h: 'Out of scope', items: ['Alerts when a saved search gets new items'] }
    ],
    edited: { h: 'Goals', item: 'Pin up to five searches to the header', at: '2026-12-15T10:31:00Z' }
  };

  var options = [
    { key: 'a', name: 'Header chips', sentence: 'Saved searches sit as chips in the board header, one click to switch.', cost_usd: 0.84, est_usd: 0.80, status: 'built',
      progress: { state: 'running', ahead: null, phase: 'screenshots', total: 12, done: 12, failed: 0, current: null, failures: [], updated_at: '2026-12-15T10:44:02Z', has_counts: true, running_since: '2026-12-15T10:39:40Z', last_move_at: '2026-12-15T10:44:02Z' } },
    { key: 'b', name: 'Side panel', sentence: 'A collapsible panel left of the board lists searches with counts and owners.', cost_usd: 0.97, est_usd: 0.80, status: 'built',
      progress: { state: 'running', ahead: null, phase: 'screens', total: 12, done: 8, failed: 0, current: 'Rendering “Manage saved searches” (dark)', failures: [], updated_at: '2026-12-15T10:43:51Z', has_counts: true, running_since: '2026-12-15T10:39:41Z', last_move_at: '2026-12-15T10:43:51Z' } },
    { key: 'c', name: 'Command palette', sentence: 'Type “/” to find and run any saved search from the keyboard.', cost_usd: null, est_usd: 0.80, status: 'failed',
      progress: { state: 'waiting', ahead: 1, phase: null, total: null, done: 0, failed: 0, current: null, failures: [], updated_at: null, has_counts: false, running_since: null, last_move_at: null } }
  ];

  /* CheckRunResult-shaped self-checks on each change */
  var changes = [
    { id: 'c-118', source: 'pin', where: 'Board / default · #saved-chips', text: 'Make the active chip stand out more; today it looks like the others.', status: 'open',
      self_check: null },
    { id: 'c-119', source: 'chat', where: 'Save search dialog / filled', text: 'Prefill the name with the current filter, e.g. “Bugs · assigned to me”.', status: 'open',
      self_check: null },
    { id: 'c-120', source: 'review', where: 'Manage saved searches / many', text: 'The list has no empty state when every search is deleted.', status: 'open',
      self_check: null },
    { id: 'c-121', source: 'brief edit', where: 'Brief · Goals', text: 'Pin up to five searches to the header. When a long name like ' + LONG_WORD + ' does not fit, cut it with an ellipsis and show the full name on hover and in the “More” menu, so the header never wraps onto two lines on a 360 px phone.', status: 'open',
      self_check: null }
  ];
  var checkPassed = { name: 'self-check', status: 'passed', exit_code: 0, duration_ms: 18400, error: null };
  var checkUnverified = { name: 'self-check', status: 'unverified', exit_code: null, duration_ms: 30000, error: 'State “Manage saved searches / error” did not open from its link within 30 s.' };

  var job = {
    title: 'Apply 4 changes → v4',
    started_at: '2026-12-15T10:46:12Z',
    elapsed: '1:48',
    cost_usd: 0.41,
    steps: [
      { name: 'Read the changes', status: 'done' },
      { name: 'Edit the demo', status: 'done' },
      { name: 'Take screenshots (light, dark, 360 px)', status: 'running', detail: '22 of 36' },
      { name: 'Self-check each change', status: 'waiting' },
      { name: 'Review', status: 'waiting' }
    ],
    progress: { state: 'running', ahead: null, phase: 'screenshots', total: 36, done: 22, failed: 0, current: 'Manage saved searches / many (dark)', failures: [], updated_at: '2026-12-15T10:47:58Z', has_counts: true, running_since: '2026-12-15T10:46:12Z', last_move_at: '2026-12-15T10:47:58Z' }
  };

  var jobFailed = { name: 'rebuild-demo', status: 'failed', exit_code: 1, duration_ms: 42110,
    error: 'TypeError: Cannot read properties of undefined (reading \'filters\') at app.js:214' };

  var budget = { spent: 3.18, cap: 5.0, near: 4.64 };

  var versions = [
    { id: 'v1', at: '2026-12-15T09:58:00Z', note: 'First build of option B' },
    { id: 'v2', at: '2026-12-15T10:20:00Z', note: '3 changes: chips, dialog prefill, dark contrast' },
    { id: 'v3', at: '2026-12-15T10:44:00Z', note: '2 changes: empty states, phone header' }
  ];

  var SCREEN_STATES = [
    ['Board with saved searches', ['default', 'no saved searches', 'many saved searches', 'long name', 'phone']],
    ['Save search dialog', ['empty', 'filled', 'name taken', 'saving']],
    ['Manage saved searches', ['list', 'empty', 'many', 'error', 'confirm delete']],
    ['Share link', ['copied', 'no access']]
  ];
  var shots = [];
  var reviewCycle = ['reviewed', 'reviewed', 'changed', 'clean'];
  SCREEN_STATES.forEach(function (s, si) {
    s[1].forEach(function (st, i) {
      var n = shots.length;
      shots.push({
        id: 'shot-' + (n + 1),
        screen: s[0], state: st,
        version: n % 5 === 2 ? 'v3' : 'v2',
        approved: n % 4 !== 1,
        review: reviewCycle[(n + si) % 4],
        reached: !(s[0] === 'Manage saved searches' && st === 'error'),
        needed: !(s[0] === 'Share link' && st === 'no access'),
        reopened_by: (s[0] === 'Board with saved searches' && st === 'long name') ? 'v3' : null,
        variant: n % 4
      });
    });
  });

  var tickets = [
    { key: 'T1', title: 'Save the current board filter as a search', body: 'Save dialog and the saved_searches table.', blocked_by: [], workflow: 'dev', start: true, flows: ['save-search'], requirements: [] },
    { key: 'T2', title: 'Saved search chips in the board header', body: 'Chips, active state, “More” overflow.', blocked_by: ['T1'], workflow: 'dev', start: false, flows: ['switch-search'], requirements: [] },
    { key: 'T3', title: 'Manage saved searches page', body: 'Rename, reorder, delete, empty and error states.', blocked_by: ['T1'], workflow: 'dev', start: false, flows: ['manage'], requirements: [] },
    { key: 'T4', title: 'Share a saved search with a link', body: 'Copy link, open as a guest, no-access state.', blocked_by: ['T2'], workflow: 'dev', start: false, flows: ['share'], requirements: [] },
    { key: 'T5', title: 'Phone layout for saved searches', body: 'Header chips scroll; dialog becomes a sheet.', blocked_by: ['T2', 'T3'], workflow: null, start: false, flows: [], requirements: [] }
  ];
  var reqTexts = ['Save the filter in two clicks', 'Name defaults to the filter', 'Names are unique per person', 'Chips show in the header', 'Active chip is marked', 'Long names end with an ellipsis', 'Overflow folds into More', 'Rename from the manage page', 'Delete asks to confirm', 'Empty state explains saving', 'Error state offers retry', 'Copy link button', 'Guests see a no-access page', 'Chips scroll on a phone'];
  var requirements = [];
  for (var r = 1; r <= 70; r++) {
    var t = tickets[(r - 1) % tickets.length];
    t.requirements.push('R' + r);
    requirements.push({ id: 'R' + r, text: reqTexts[(r - 1) % reqTexts.length] + (r > 14 ? ' (' + ['light', 'dark', '360 px', 'desktop', 'keyboard'][r % 5] + ')' : ''), owner: t.key });
  }

  var chat = {
    context: { step: 'Refine', screen: 'Board with saved searches', state: 'default', element: '#saved-chips' },
    prompts: [
      'Why is the active chip hard to see?',
      'Make the save dialog shorter',
      'What is still missing before Finish?',
      'Compare v2 and v3'
    ],
    thread: [
      { role: 'user', text: 'Can the chips scroll instead of folding into More on a phone?' },
      { role: 'assistant', text: 'Yes. On a 360 px screen five chips need about 520 px, so a horizontal scroll with a fade on the right edge keeps them one line. The “More” menu stays on desktop.' }
    ],
    suggestion: { text: 'Board / phone: chips scroll sideways with a fade on the right edge; keep “More” on desktop.', cost: 0.12 }
  };

  window.DATA = {
    feature: { title: 'Saved searches on the board', issue: 412, repo: 'northwind/board', option: 'b', version: 'v3' },
    steps: steps, questions: questions, brief: brief, options: options, changes: changes,
    checkPassed: checkPassed, checkUnverified: checkUnverified, job: job, jobFailed: jobFailed,
    budget: budget, versions: versions, shots: shots, tickets: tickets, requirements: requirements,
    chat: chat,
    finish: { docs_pr: 951, umbrella: 950, ticket_numbers: [952, 953, 954, 955, 956] }
  };
})();
