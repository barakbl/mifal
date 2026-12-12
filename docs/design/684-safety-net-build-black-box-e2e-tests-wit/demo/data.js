/* Fake data for the Safety net demo. Shaped like a coverage report the e2e suite would write
   (.mifal/e2e/coverage.json): the last run (like SmokeLastRun), the baseline, and per-surface use cases.
   Item prefixes in the compact lists below:
     "+" tested now and at baseline   "*" tested now, new since baseline
     "-" untested now and at baseline "!" untested now, tested at baseline (a regression)          */
(function () {
  'use strict';

  var KIND_DIR = { flow: 'web/e2e', api: 'e2e/api', cli: 'e2e/cli', sse: 'e2e/api', mcp: 'e2e/mcp', webhook: 'e2e/api', plugin: 'e2e/cli', cron: 'e2e/api' };

  function slug(s) { return s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60); }

  function testId(kind, uc, name) {
    if (kind === 'flow') return KIND_DIR.flow + '/' + slug(uc) + '.spec.ts › ' + name.replace(/^f\d+\s*·\s*/, '');
    return KIND_DIR[kind] + '/test_' + slug(uc).replace(/-/g, '_') + '.py::test_' + slug(name).replace(/-/g, '_').slice(0, 48);
  }

  function surface(kind, label, addedSinceBaseline, useCases) {
    var ucs = useCases.map(function (u) {
      var items = u[2].map(function (raw, i) {
        var mark = raw.charAt(0), name = raw.slice(1);
        var tested = mark === '+' || mark === '*';
        return {
          id: kind + '-' + u[0] + '-' + (i + 1),
          name: name,
          tested: tested,
          was_tested: mark === '+' || mark === '!',
          regressed: mark === '!',
          added: mark === '*',
          test_id: tested ? testId(kind, u[1], name) : null
        };
      });
      return { id: 'uc-' + u[0], name: u[1], items: items };
    });
    var all = [].concat.apply([], ucs.map(function (u) { return u.items; }));
    var covered = all.filter(function (x) { return x.tested; }).length;
    var baseCovered = all.filter(function (x) { return x.was_tested; }).length;
    return {
      kind: kind,
      label: label,
      covered: covered,
      total: all.length,
      baseline_covered: addedSinceBaseline === null ? null : baseCovered,
      baseline_total: addedSinceBaseline === null ? null : all.length - addedSinceBaseline,
      use_cases: ucs
    };
  }

  /* ---------- the regular report ---------- */
  function flows(regress) {
    var r = function (s) { return regress ? '!' + s.slice(1) : s; };
    return surface('flow', 'Browser flows', 1, [
      ['daily', 'Daily', ['+f1 · Start a daily from the repo crumb', '+f2 · Follow a live daily to its result', '*f3 · Decide on an action item', '-f4 · Open a past daily from history']],
      ['tickets', 'Tickets', ['+f5 · Create a ticket from the board', '+f6 · Move a ticket to Ready', r('+f7 · Retry a failed run'), '-f8 · Close a ticket with a reason']],
      ['design', 'Design studio', ['+f9 · Pick a design option', '+f10 · Pin a comment on a region', '-f11 · Send a change request', '-f12 · Compare two options side by side']],
      ['merge', 'Merge queue', ['+f13 · Approve a merge', r('+f14 · Rebase a stacked ticket'), '-f15 · Unblock a stuck merge stage']],
      ['inbox', 'Inbox', ['+f16 · Answer a question from the inbox', '+f17 · Snooze an inbox item']],
      ['settings', 'Settings', ['+f18 · Add a repo', '-f19 · Change the check slots', '+f20 · Toggle dark theme']]
    ]);
  }

  function api(regress) {
    var r = function (s) { return regress ? '!' + s.slice(1) : s; };
    return surface('api', 'API endpoints', 2, [
      ['tickets', 'Tickets', ['+GET /api/tickets', '+POST /api/tickets', '+GET /api/tickets/{id}', '+PATCH /api/tickets/{id}', r('+POST /api/tickets/{id}/retry'), '-POST /api/tickets/{id}/close', '+GET /api/tickets/{id}/runs']],
      ['runs', 'Runs', ['+GET /api/runs/{ticket}/{seq}', '+GET /api/runs/{ticket}/{seq}/log', '-POST /api/runs/{ticket}/{seq}/stop', '*GET /api/runs/{ticket}/{seq}/trace']],
      ['merge', 'Merge queue', ['+GET /api/merge/queue', r('+POST /api/merge/{ticket}/approve'), r('+POST /api/merge/{ticket}/rebase'), '-POST /api/merge/{ticket}/skip-stage', '-GET /api/merge/{ticket}/outcomes']],
      ['daily', 'Daily', ['+POST /api/daily/start', '+GET /api/daily/{id}', '+GET /api/daily/history', '*POST /api/daily/{id}/items/{item}/decide']],
      ['design', 'Design studio', ['+GET /api/design/{ticket}/options', '+POST /api/design/{ticket}/pins', '-POST /api/design/{ticket}/change', '-GET /api/design-kit/kit.js', '-GET /api/design-kit/icons.js']],
      ['prod', 'Prod deploy', ['+GET /api/prod/releases', '-POST /api/prod/deploy', '-POST /api/prod/rollback', '+GET /api/prod/smoke/last']],
      ['brain', 'Brain', ['+GET /api/brain/search', '-POST /api/brain/approve', '-GET /api/brain/diff']],
      ['dashboard', 'Dashboard', ['+GET /api/dashboard/time-report', '+GET /api/dashboard/throughput']]
    ]);
  }

  function cli() {
    return surface('cli', 'CLI commands', 0, [
      ['run', 'Runs', ['+mifal run <ticket>', '+mifal status', '+mifal logs <ticket>', '-mifal stop <ticket>']],
      ['repo', 'Repos', ['+mifal repo add <path>', '+mifal repo list', '-mifal repo remove <name>']],
      ['brain', 'Brain', ['+mifal brain search <query>', '-mifal brain approve', '-mifal brain rebuild']],
      ['service', 'Service', ['+mifal serve', '+mifal doctor', '-mifal service install', '-mifal service restart']],
      ['e2e', 'Safety net', ['+mifal e2e run', '+mifal e2e report', '-mifal e2e baseline accept']]
    ]);
  }

  function sse() {
    return surface('sse', 'Live streams', null, [
      ['board', 'Board', ['*GET /api/events/board', '-GET /api/events/inbox']],
      ['runs', 'Runs', ['*GET /api/events/runs/{ticket}', '*GET /api/events/daily/{id}', '-GET /api/events/merge']]
    ]);
  }

  var baseline = { sha: '868ffd7', at: '2026-12-10T09:41:12Z', updated_by: 'ci', ticket: '#668' };

  var regular = {
    run: { id: '20261212T170412Z', source: 'ci', at: '2026-12-12T17:04:12Z', ok: true, passed: 142, failed: 0, total: 142, duration_ms: 412300, sha: '519c147', ticket: '#686', seq: 2 },
    baseline: baseline,
    surfaces: [flows(false), api(false), cli(), sse()]
  };

  var regression = {
    run: { id: '684/1', source: 'ci', at: '2026-12-12T17:12:48Z', ok: false, passed: 137, failed: 0, total: 137, duration_ms: 398710, sha: 'c4e91a0', ticket: '#684', seq: 1 },
    baseline: baseline,
    surfaces: [flows(true), api(true), cli(), sse()]
  };

  /* ---------- many surfaces and use cases ---------- */
  var LONG = 'GET /api/design/{ticket}/options/{option}/versions/{version}/files/' +
    'screenshots_light_desktop_and_dark_mobile_with_every_state_of_the_coverage_gauges_page_including_empty_loading_error_many_items_and_regression_flagged_rendered_through_the_hash_links_so_that_nothing_in_the_brief_is_missing_from_the_review_and_the_reviewers_can_pin_comments_to_any_region_they_like_v2';

  var apiMany = api(false);
  var extraApi = surface('api', 'API endpoints', 6, [
    ['repos', 'Repos', ['+GET /api/repos', '+POST /api/repos', '-DELETE /api/repos/{name}', '+GET /api/repos/{name}/profile', '-POST /api/repos/{name}/env/repair']],
    ['checks', 'Checks', ['+GET /api/checks', '-POST /api/checks/{id}/run', '-GET /api/checks/{id}/result', '*GET /api/checks/slots']],
    ['studio', 'Studio trace', ['+GET /api/studio/{job}/trace', '-GET /api/studio/{job}/counts']],
    ['triage', 'Triage', ['+GET /api/triage', '-POST /api/triage/{id}/suggest', '-POST /api/triage/{id}/accept']],
    ['longtext', 'Design files', ['-' + LONG, '+GET /api/design/{ticket}/options/{option}']]
  ]);
  apiMany.use_cases = apiMany.use_cases.concat(extraApi.use_cases);
  apiMany.covered += extraApi.covered; apiMany.total += extraApi.total;
  apiMany.baseline_covered += extraApi.baseline_covered; apiMany.baseline_total += extraApi.baseline_total;

  var many = {
    run: { id: '20261212T163015Z', source: 'manual', at: '2026-12-12T16:30:15Z', ok: true, passed: 311, failed: 0, total: 311, duration_ms: 1184200, sha: null, ticket: null, seq: null },
    baseline: baseline,
    surfaces: [
      flows(false), apiMany, cli(), sse(),
      surface('mcp', 'MCP tools', 1, [
        ['brain', 'Brain plugin', ['+brain.search', '+brain.read', '-brain.propose', '*brain.links']],
        ['board', 'Board tools', ['+board.list', '-board.move', '-board.comment']]
      ]),
      surface('webhook', 'Webhooks', 0, [
        ['github', 'GitHub', ['+pull_request.opened', '+pull_request.closed', '-check_suite.completed', '-push', '+issue_comment.created']]
      ]),
      surface('plugin', 'Plugin commands', 0, [
        ['claude', 'Claude Code plugin', ['+/mifal-brain:brain', '-/mifal:ticket', '-/mifal:daily']]
      ]),
      surface('cron', 'Scheduled jobs', null, [
        ['daily', 'Daily', ['-daily.open (09:00)', '-daily.summarise (18:00)']],
        ['upkeep', 'Upkeep', ['-runtime.prune (03:00)', '-brain.librarian (hourly)']]
      ])
    ]
  };

  window.MIFAL_DATA = {
    now: '2026-12-12T17:20:00Z',
    reports: { regular: regular, regression: regression, many: many },
    errorPayload: {
      error: 'results_unreadable',
      path: '.mifal/e2e/coverage.json',
      detail: "JSONDecodeError: Expecting ',' delimiter: line 412 column 7 (char 18342)",
      at: '2026-12-12T17:06:55Z',
      last_good: { id: '20261211T221830Z', at: '2026-12-11T22:18:30Z' }
    }
  };
})();
