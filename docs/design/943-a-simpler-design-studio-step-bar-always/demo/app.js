/* Design Studio, option B: left rail (steps + Finish checklist), cards in the main area, chat drawer on the right. */
(function () {
  'use strict';
  var D = window.DATA;
  var K = window.kit || {};
  var esc = typeof K.esc === 'function' ? K.esc : function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; });
  };

  /* ---------- icons: the kit first, our own strokes as a fallback ---------- */
  function sv(p) { return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + p + '</svg>'; }
  var OWN = {
    check: sv('<path d="M20 6 9 17l-5-5"/>'), x: sv('<path d="M18 6 6 18M6 6l12 12"/>'),
    alert: sv('<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>'),
    chat: sv('<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'),
    'chevron-right': sv('<path d="m9 18 6-6-6-6"/>'), 'chevron-left': sv('<path d="m15 18-6-6 6-6"/>'), 'chevron-down': sv('<path d="m6 9 6 6 6-6"/>'),
    play: sv('<path d="m6 3 14 9-14 9z"/>'), refresh: sv('<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>'),
    sparkles: sv('<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/>'),
    eye: sv('<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'),
    pin: sv('<path d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/>'),
    file: sv('<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h5"/>'),
    clock: sv('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'),
    external: sv('<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'),
    plus: sv('<path d="M12 5v14M5 12h14"/>'), trash: sv('<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/>'),
    undo: sv('<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>'),
    info: sv('<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>'),
    send: sv('<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>'),
    compass: sv('<circle cx="12" cy="12" r="9"/><path d="m16 8-2 6-6 2 2-6z"/>'),
    cursor: sv('<path d="m4 4 7 17 2.5-7.5L21 11z"/>'), ticket: sv('<path d="M3 7h18v3a2 2 0 0 0 0 4v3H3v-3a2 2 0 0 0 0-4z"/>'),
    pause: sv('<path d="M8 5v14M16 5v14"/>'), minimize: sv('<path d="m13 5 7 7-7 7"/><path d="m5 5 7 7-7 7"/>'),
    git: sv('<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><circle cx="18" cy="9" r="2.5"/><path d="M6 8.5v7M18 11.5c0 4-6 3-10 5"/>')
  };
  var KIT_NAME = { chat: 'message-square', alert: 'triangle-alert', external: 'external-link', undo: 'undo-2', file: 'file-text', pin: 'map-pin', minimize: 'chevrons-right', refresh: 'refresh-cw', git: 'git-pull-request' };
  function ic(name) {
    var s = '';
    try { if (window.icons && typeof window.icons.svg === 'function') s = window.icons.svg(KIT_NAME[name] || name) || ''; } catch (e) { s = ''; }
    if (typeof s !== 'string' || s.indexOf('<svg') < 0) s = OWN[name] || '';
    return '<span class="ic" aria-hidden="true">' + s + '</span>';
  }

  /* ---------- screens and states ---------- */
  var SCREENS = [
    ['studio-shell-with-stepper', 'Studio shell with stepper', ['step-not-started', 'step-current', 'step-done', 'step-has-something-missing', 'jump-back-to-a-done-step', 'phone-layout']],
    ['start', 'Start', ['empty', 'filled']],
    ['brief', 'Brief', ['draft', 'approved', 'edited-after-approval', 'question-answered', 'question-designer-decides', 'question-skipped']],
    ['options', 'Options', ['proposing-directions', 'directions-to-edit', 'building-with-progress-and-cost', 'built', 'picked', 'build-failed']],
    ['refine', 'Refine', ['demo-with-inspector', 'changes-list-empty', 'changes-list-with-items', 'applying', 'applied', 'applied-but-unverified', 'job-running-while-you-keep-working', 'demo-did-not-load']],
    ['chat-dock', 'Chat dock', ['empty-with-example-prompts', 'answering', 'answer-with-suggested-change', 'collapsed-to-a-tab', 'bottom-sheet']],
    ['review', 'Review', ['auto-review-running', 'findings-in-the-changes-list', 'per-screen-badge-reviewed-changed-since-', 'another-round-not-needed', 'review-turned-off']],
    ['approve-screens', 'Approve screens', ['grid-with-approve-all', 'screen-reopened-by-a-later-version', 'state-not-reached', 'not-needed']],
    ['finish-checklist', 'Finish checklist', ['all-done', 'some-missing']],
    ['finish-popup', 'Finish popup', ['missing-items-with-inline-fixes', 'use-the-recommended-choices', 'splitting-into-tickets', 'done']],
    ['budget', 'Budget', ['near-the-cap', 'paused-at-the-cap-with-raise-budget']],
    ['first-run-tour', 'First-run tour', ['each-tour-step', 'skipped']],
    ['errors', 'Errors', ['job-failed', 'budget-ran-out', 'demo-did-not-load']]
  ];
  function slug(s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, ''); }
  function findScreen(name) { for (var i = 0; i < SCREENS.length; i++) if (SCREENS[i][0] === name) return SCREENS[i]; return null; }

  var STEP_IDS = D.steps.map(function (s) { return s.id; });
  var STEP_HOME = { brief: 'brief/approved', options: 'options/picked', build: 'options/built', refine: 'refine/changes-list-with-items', approve: 'approve-screens/grid-with-approve-all', finish: 'finish-popup/missing-items-with-inline-fixes' };

  var ui = {};
  function resetUi(screen, state) {
    ui = {
      screen: screen, state: state,
      phone: (screen === 'studio-shell-with-stepper' && state === 'phone-layout') || (screen === 'chat-dock' && state === 'bottom-sheet'),
      chatCollapsed: screen === 'chat-dock' && state === 'collapsed-to-a-tab',
      sheetOpen: screen === 'chat-dock' && state === 'bottom-sheet',
      clOpen: screen === 'finish-checklist',
      chatMode: null, sent: [],
      peek: screen === 'studio-shell-with-stepper' && state === 'step-not-started' ? 'approve' : null,
      tourStep: 0, optTab: 'b', ticks: {}, filter: null, reviewOn: !(screen === 'review' && state === 'review-turned-off'),
      grill: 'full', count: 3
    };
  }

  /* ---------- small builders ---------- */
  function money(n) { return '$' + Number(n).toFixed(2); }
  function go(target, label, cls, icon, id) {
    return '<button type="button" class="btn ' + (cls || '') + '" data-go="' + target + '"' + (id ? ' id="' + id + '"' : '') + '>' + (icon ? ic(icon) : '') + esc(label) + '</button>';
  }
  function btn(label, cls, icon, attrs) { return '<button type="button" class="btn ' + (cls || '') + '" ' + (attrs || '') + '>' + (icon ? ic(icon) : '') + esc(label) + '</button>'; }
  function off(label, why, cls, id) {
    return '<span class="stack-sm"><button type="button" class="btn ' + (cls || '') + '" aria-disabled="true" id="' + id + '" aria-describedby="' + id + '-why">' + esc(label) + '</button>' +
      '<span class="why" id="' + id + '-why">' + ic('info') + esc(why) + '</span></span>';
  }
  function head(eyebrow, title, sub, right) {
    return '<header class="page-head"><div class="stack-sm"><div class="eyebrow">' + esc(eyebrow) + '</div><h1>' + esc(title) + '</h1>' +
      (sub ? '<p class="muted small">' + sub + '</p>' : '') + '</div>' + (right ? '<div class="row">' + right + '</div>' : '') + '</header>';
  }
  function next(text, sub, action, cls) {
    return '<section class="card ' + (cls || 'tinted') + ' next" id="next-action" aria-label="Next action"><div class="grow"><span class="label">Next</span><strong>' + esc(text) + '</strong>' +
      (sub ? '<span class="muted small">' + sub + '</span>' : '') + '</div>' + (action || '') + '</section>';
  }
  function thumb(v) {
    return '<div class="shot v' + v + '" aria-hidden="true"><div class="s-top"><i></i><i></i><i></i></div><div class="s-body"><div class="s-side"><i></i><i></i><i></i><i></i></div>' +
      '<div class="s-main"><i></i><i></i><i></i><i></i><i></i><i></i></div></div></div>';
  }
  var REVIEW_BADGE = {
    reviewed: '<span class="badge accent" title="Reviewed: the last review looked at this screen and nothing changed since">' + ic('eye') + 'Reviewed</span>',
    changed: '<span class="badge danger" title="Changed since the last review: the next automatic review will look at it again">' + ic('refresh') + 'Changed since review</span>',
    clean: '<span class="badge" title="Clean: the review found nothing to change here">' + ic('check') + 'Clean</span>'
  };

  /* ---------- derived numbers ---------- */
  function shotStats() {
    var needed = D.shots.filter(function (s) { return s.needed; });
    var toApprove = needed.filter(function (s) { return s.reached && (!s.approved || s.reopened_by); });
    var noShot = needed.filter(function (s) { return !s.reached; });
    return { needed: needed.length, toApprove: toApprove, noShot: noShot, approved: needed.length - toApprove.length - noShot.length };
  }
  function checklist(preset, qOk) {
    var st = shotStats();
    if (preset === 'all') {
      return [
        { label: 'Brief approved', ok: true, go: 'brief/approved' },
        { label: 'Questions answered or left to the designer', ok: true, go: 'brief/question-answered' },
        { label: 'Screens approved ' + st.needed + '/' + st.needed, ok: true, go: 'approve-screens/grid-with-approve-all' },
        { label: 'Every state has a screenshot', ok: true, go: 'approve-screens/state-not-reached' },
        { label: 'No open changes', ok: true, go: 'refine/applied' }
      ];
    }
    if (preset === 'early') {
      return [
        { label: 'Brief not approved yet', ok: false, go: 'brief/draft', area: 'brief' },
        { label: '1 question open', ok: false, go: 'brief/draft', area: 'brief' },
        { label: 'Screens: build an option first', ok: false, go: 'options/directions-to-edit', area: 'approve' },
        { label: 'States with no screenshot: none yet', ok: true, go: 'options/directions-to-edit' },
        { label: 'No open changes', ok: true, go: 'refine/changes-list-empty' }
      ];
    }
    return [
      { label: 'Brief approved', ok: true, go: 'brief/approved', area: 'brief' },
      { label: qOk ? 'Questions answered or left to the designer' : '1 question skipped', ok: !!qOk, go: 'brief/question-skipped', area: 'brief' },
      { label: 'Screens approved ' + st.approved + '/' + st.needed, ok: false, go: 'approve-screens/grid-with-approve-all', area: 'approve' },
      { label: st.noShot.length + ' state with no screenshot', ok: false, go: 'approve-screens/state-not-reached', area: 'approve' },
      { label: D.changes.length + ' open changes', ok: false, go: 'refine/changes-list-with-items', area: 'refine' }
    ];
  }

  /* ======================================================================
     Views (main area)
     ====================================================================== */
  function viewStart(filled) {
    var idea = filled ? 'Let people save the current board filter as a named search and switch between saved searches from the board header. A saved search can be shared with a link.' : '';
    var skip = ui.grill === 'skip';
    return head('New design', 'Start a design', 'Describe the idea. Everything here can be changed later in the brief.') +
      '<section class="card stack" id="start-form" aria-label="Start a design">' +
      '<label class="field"><span>What do you want to design?</span><textarea id="idea" rows="5" placeholder="For example: let people save a board filter and switch to it from the header">' + esc(idea) + '</textarea>' +
      (filled ? '' : '<span class="muted small">Start with one or two sentences: who it is for and what they can do.</span>') + '</label>' +
      '<div class="field"><span>Questions before the brief</span><div class="choice-cards" role="group" aria-label="Questions before the brief">' +
      '<button type="button" class="choice" id="grill-full" data-grill="full" aria-pressed="' + !skip + '"><strong>Full grill</strong><span class="muted small">4 to 8 questions first. Best for a new feature.</span></button>' +
      '<button type="button" class="choice" id="grill-skip" data-grill="skip" aria-pressed="' + skip + '"><strong>Skip questions</strong><span class="muted small">The designer decides each one. Answer later, up to Finish.</span></button>' +
      '</div></div>' +
      '<div class="field"><span id="count-label">How many design options?</span><div class="row"><div class="seg" role="group" aria-labelledby="count-label">' +
      [1, 2, 3].map(function (n) { return '<button type="button" data-count="' + n + '" aria-pressed="' + (ui.count === n) + '">' + n + '</button>'; }).join('') +
      '</div><span class="muted small">Each option costs about $0.80 to build.</span></div></div>' +
      '<div class="row spread sticky-cta" id="start-cta">' + (filled
        ? '<span class="muted small hide-phone">Writes the brief in about a minute · about $0.15</span>' + go('brief/draft', 'Start brief', 'primary', 'sparkles', 'start-go')
        : '<span class="hide-phone"></span>' + off('Start brief', 'Describe the idea to start.', 'primary', 'start-go')) +
      '</div></section>';
  }

  function questionCard(q, mode, answerId) {
    var badges = {
      open: '<span class="badge danger">Open</span>',
      answered: '<span class="badge accent">' + ic('check') + 'Answered</span>',
      designer: '<span class="badge" title="The designer picks the recommended answer unless you answer before Finish">Designer decides</span>',
      skipped: '<span class="badge danger">Skipped for now</span>'
    };
    var rec = q.options.filter(function (o) { return o.id === q.recommended; })[0];
    var opts = q.options.map(function (o) {
      return '<label class="opt-radio"><input type="radio" name="' + q.id + '" value="' + o.id + '"' + (answerId === o.id ? ' checked' : '') + '>' + esc(o.label) +
        (o.id === q.recommended ? ' <span class="badge xs">Recommended</span>' : '') + '</label>';
    }).join('');
    var foot = {
      open: '<div class="row">' + btn('Designer decides', 'sm', null, 'data-go="brief/question-designer-decides"') + btn('Skip for now', 'sm ghost', null, 'data-go="brief/question-skipped"') + '</div>',
      answered: '<p class="muted small">Answered by you · pick another option to change it.</p>',
      designer: '<p class="muted small">The designer will pick “' + esc(rec.label) + '”. Pick an option above to decide yourself, any time up to Finish.</p>',
      skipped: '<div class="row"><span class="muted small grow">Counted in the Finish checklist. Answer it, or let the designer decide.</span>' + btn('Designer decides', 'sm', null, 'data-go="brief/question-designer-decides"') + '</div>'
    }[mode];
    return '<div class="q" id="question-' + q.id + '"><div class="row spread"><strong class="grow">' + esc(q.question) + '</strong>' + badges[mode] + '</div><div class="opts" role="radiogroup" aria-label="' + esc(q.question) + '">' + opts + '</div>' + foot + '</div>';
  }

  function viewBrief(st, doneLook) {
    var b = D.brief;
    var status = st === 'draft' ? '<span class="badge">Draft</span>' : st === 'edited-after-approval' ? '<span class="badge warn">' + ic('alert') + 'Edited after approval</span>' : '<span class="badge accent">' + ic('check') + 'Approved</span>';
    var q1mode = { draft: 'open', 'question-answered': 'answered', 'question-designer-decides': 'designer', 'question-skipped': 'skipped' }[st] || 'designer';
    var nx;
    if (doneLook) nx = '';
    else if (st === 'draft') nx = next('Approve the brief', '1 question is open: answer it, let the designer decide, or skip it for now.', go('brief/approved', 'Approve brief', 'primary', 'check', 'approve-brief'));
    else if (st === 'edited-after-approval') nx = next('Approve the edit', 'You added 1 line to Goals after approving. The current build (v3) does not have it yet: approve again so the next build uses it.', '<div class="row actions">' + btn('Undo edit', '', 'undo') + go('brief/approved', 'Approve again', 'primary', 'check', 'approve-brief') + '</div>', 'warn');
    else nx = next('Propose design directions', '3 directions, about $0.10. You can edit them before building.', go('options/proposing-directions', 'Propose directions', 'primary', 'sparkles', 'propose'));
    var sections = b.sections.map(function (s) {
      var extra = (st === 'edited-after-approval' && s.h === b.edited.h) ? '<li><span class="added" title="Added after approval">' + esc(b.edited.item) + '</span></li>' : '';
      return '<h3>' + esc(s.h) + '</h3><ul>' + s.items.map(function (i) { return '<li>' + esc(i) + '</li>'; }).join('') + extra + '</ul>';
    }).join('');
    var answerQ1 = q1mode === 'answered' ? 'private' : null;
    return head(doneLook ? 'Step 1 · Done' : 'Step 1 · Brief', b.title, 'Issue #' + b.issue + ' · ' + D.feature.repo, status + (st === 'draft' ? '' : btn('Edit', 'sm', 'file', 'id="edit-brief"'))) +
      (doneLook ? '<div class="banner accent" role="status">' + ic('check') + '<span class="grow">Approved 15 Dec, 09:52. Editing it later re-opens the approval and keeps your builds.</span></div>' : '') +
      nx +
      '<div class="grid-2">' +
      '<section class="card brief-doc" id="brief-doc" aria-label="Brief"><div class="card-head"><h2>' + ic('file') + 'Brief</h2><span class="muted small">v' + (st === 'edited-after-approval' ? '2 (draft)' : '1') + '</span></div>' + sections + '</section>' +
      '<section class="card stack" id="brief-questions" aria-label="Open questions"><div class="card-head"><h2>Questions</h2><span class="muted small">Answer inline, up to Finish</span></div>' +
      questionCard(D.questions[0], q1mode, answerQ1) + questionCard(D.questions[1], 'answered', D.questions[1].answer) + '</section>' +
      '</div>';
  }

  function optCard(o, mode, extraCls) {
    var body = '';
    if (mode === 'edit') {
      body = '<label class="field"><span class="sr-only">Name</span><input type="text" value="' + esc(o.name) + '" aria-label="Direction ' + o.key.toUpperCase() + ' name"></label>' +
        '<label class="field"><span class="sr-only">One sentence</span><textarea rows="3" aria-label="Direction ' + o.key.toUpperCase() + ' sentence">' + esc(o.sentence) + '</textarea></label>' +
        '<div class="row spread"><span class="muted small">About ' + money(o.est_usd) + ' to build</span>' + btn('Remove', 'sm ghost danger', 'trash', 'aria-label="Remove direction ' + o.key.toUpperCase() + '"') + '</div>';
      return '<article class="card opt" id="option-' + o.key + '"><div class="row"><span class="key">' + o.key.toUpperCase() + '</span><strong class="grow">Direction ' + o.key.toUpperCase() + '</strong></div>' + body + '</article>';
    }
    var top = '<div class="row"><span class="key">' + o.key.toUpperCase() + '</span><strong class="grow">' + esc(o.name) + '</strong>';
    if (mode === 'building') {
      var p = o.progress;
      if (p.state === 'waiting') {
        top += '<span class="badge" title="Waiting for a free build slot">' + ic('clock') + 'Waiting</span></div>';
        body = '<p class="muted small">' + esc(o.sentence) + '</p><div class="progress"><span style="width:0%"></span></div><p class="small muted">Waiting for a build slot · ' + p.ahead + ' ahead · cost so far $0.00</p>';
      } else {
        var pct = Math.round(p.done / p.total * 100);
        var finished = p.done === p.total;
        top += finished ? '<span class="badge accent">' + ic('check') + 'Built</span></div>' : '<span class="spinner" role="status" aria-label="Building"></span></div>';
        body = '<p class="muted small">' + esc(o.sentence) + '</p><div class="progress" role="progressbar" aria-valuenow="' + pct + '" aria-valuemin="0" aria-valuemax="100" aria-label="Option ' + o.key.toUpperCase() + ' progress"><span style="width:' + pct + '%"></span></div>' +
          '<div class="kv"><span>' + esc(p.phase) + ' <b>' + p.done + '/' + p.total + '</b></span><span title="Cost so far against the estimate">' + ic('clock') + ' <b>' + money(o.cost_usd) + '</b> of ~' + money(o.est_usd) + '</span></div>' +
          (p.current ? '<p class="small muted break">' + esc(p.current) + '</p>' : '');
      }
    } else if (mode === 'failed') {
      top += '<span class="badge danger">' + ic('alert') + 'Build failed</span></div>';
      body = '<p class="muted small">' + esc(o.sentence) + '</p><div class="shot none">No demo: the build stopped</div><div class="code">' + esc(D.jobFailed.error) + '</div>' +
        '<p class="small muted">Nothing was charged past $0.22. The other options are not affected.</p><div class="row">' + btn('Retry · ~$0.80', 'sm primary', 'refresh', 'id="retry-c"') + btn('Drop this option', 'sm ghost') + '</div>';
    } else {
      var picked = mode === 'picked';
      top += picked ? '<span class="badge solid">' + ic('check') + 'Picked</span></div>' : (mode === 'built-dim' ? '<span class="badge">Not picked</span>' : '') + '<span class="badge" title="Cost of this build">' + money(o.cost_usd == null ? 0.88 : o.cost_usd) + '</span></div>';
      body = '<p class="muted small">' + esc(o.sentence) + '</p>' + thumb(o.key === 'a' ? 1 : o.key === 'b' ? 0 : 2) +
        '<div class="row">' + btn('Open full screen', 'sm', 'external') + (mode === 'built' ? go('options/picked', 'Pick this', 'sm primary', 'check') : picked ? go('refine/changes-list-empty', 'Refine', 'sm primary', 'chevron-right') : '') + '</div>';
    }
    return '<article class="card opt ' + (extraCls || '') + '" id="option-' + o.key + '">' + top + body + '</article>';
  }

  function optTabs(keys) {
    return '<div class="seg opt-tabs" role="tablist" aria-label="Options">' + keys.map(function (k) {
      return '<button type="button" role="tab" data-opttab="' + k + '" aria-pressed="' + (ui.optTab === k) + '" aria-selected="' + (ui.optTab === k) + '">Option ' + k.toUpperCase() + '</button>';
    }).join('') + '</div>';
  }

  function viewOptions(st) {
    var O = D.options;
    var isBuild = st === 'building-with-progress-and-cost' || st === 'built' || st === 'build-failed';
    var eyebrow = isBuild ? 'Step 3 · Build' : 'Step 2 · Options';
    if (st === 'proposing-directions') {
      return head(eyebrow, 'Design directions', 'Each direction is a different layout and interaction model.') +
        next('Wait for the directions', 'About 30 seconds. You can edit, add or remove them before building.', '') +
        '<section class="card" id="proposing" aria-busy="true"><div class="row"><span class="spinner"></span><strong class="grow">Proposing 3 directions from the brief</strong><span class="muted small">0:24 · $0.06</span></div></section>' +
        '<div class="grid-3">' + [1, 2, 3].map(function () { return '<div class="card stack-sm" aria-hidden="true"><div class="skeleton" style="width:40%"></div><div class="skeleton"></div><div class="skeleton" style="width:80%"></div></div>'; }).join('') + '</div>';
    }
    if (st === 'directions-to-edit') {
      return head(eyebrow, 'Design directions', 'Name and one sentence each. The designer builds exactly these.') +
        next('Build 3 options', 'About $2.40 of the $4.82 left in the budget · about 6 minutes.', go('options/building-with-progress-and-cost', 'Build 3 options', 'primary', 'play', 'build-options')) +
        '<div class="grid-3" id="directions">' + O.map(function (o) { return optCard(o, 'edit'); }).join('') + '</div>' +
        '<div class="row">' + off('Add a direction', '3 is the most per design. Remove one to add another.', 'sm', 'add-direction') + '</div>';
    }
    if (st === 'building-with-progress-and-cost') {
      var spent = O.reduce(function (a, o) { return a + (o.cost_usd || 0); }, 0);
      return head(eyebrow, 'Building 3 options', 'You can leave this page: the Build step shows a badge when they are ready.') +
        next('Wait for the builds, or keep reading the brief', 'Option A is ready. B is taking screenshots, C waits for a slot.', go('brief/approved', 'Open the brief', '', 'file')) +
        '<section class="card" id="build-summary"><div class="row spread"><div class="kv"><span>' + ic('clock') + ' Elapsed <b>4:22</b></span><span>Cost so far <b>' + money(spent) + '</b> of ~$2.40</span><span>Run budget <b>' + money(D.budget.spent) + ' / ' + money(D.budget.cap) + '</b></span></div>' + btn('Stop builds', 'sm ghost danger', 'pause') + '</div></section>' +
        '<div class="grid-3">' + O.map(function (o) { return optCard(o, 'building'); }).join('') + '</div>';
    }
    if (st === 'build-failed') {
      return head(eyebrow, 'Options built', '2 of 3 built. Compare them, then pick one.') +
        next('Pick one of the 2 built options', 'Or retry option C first: about $0.80.', '') + optTabs(['a', 'b', 'c']) +
        '<div class="grid-3 opts-built">' + optCard(O[0], 'built', ui.optTab === 'a' ? 'tab-on' : '') + optCard(O[1], 'built', ui.optTab === 'b' ? 'tab-on' : '') + optCard(O[2], 'failed', ui.optTab === 'c' ? 'tab-on' : '') + '</div>';
    }
    if (st === 'built') {
      return head(eyebrow, 'Options built', 'Side by side. Open any of them full screen to click through.') +
        next('Pick one option to refine', 'Nothing is lost: you can come back and pick another until Finish.', '') +
        optTabs(['a', 'b', 'c']) +
        '<div class="grid-3 opts-built">' + O.map(function (o) { return optCard(o, 'built', ui.optTab === o.key ? 'tab-on' : ''); }).join('') + '</div>';
    }
    /* picked */
    return head('Step 2 · Options', 'Options', 'Option B is picked. The others stay here until Finish.') +
      (ui.screen === 'options' ? next('Refine option B', 'Pin comments on the demo or ask the chat for changes.', go('refine/changes-list-empty', 'Go to Refine', 'primary', 'chevron-right', 'go-refine')) : '') +
      '<div class="grid-3">' + O.map(function (o) { return optCard(o, o.key === 'b' ? 'picked' : 'built-dim', o.key === 'b' ? 'picked' : 'dim'); }).join('') + '</div>';
  }

  /* ---------- Refine pieces ---------- */
  function demoFrame(mode) {
    var bar = '<div class="demo-bar"><label class="sr-only" for="demo-screen">Screen</label><select id="demo-screen"><option>Board with saved searches</option><option>Save search dialog</option><option>Manage saved searches</option><option>Share link</option></select>' +
      '<label class="sr-only" for="demo-state">State</label><select id="demo-state"><option>default</option><option>many saved searches</option><option>long name</option></select>' +
      '<span class="grow"></span><span class="badge">' + D.feature.version + '</span>' +
      '<button type="button" class="btn sm' + (mode === 'inspect' ? ' primary' : '') + '" id="inspect-toggle" aria-pressed="' + (mode === 'inspect') + '">' + ic('cursor') + 'Inspect</button>' +
      '<button type="button" class="btn sm icon" id="open-focus" aria-label="Open the focus view" title="Focus view: the demo full screen, with the same chat">' + ic('external') + '</button></div>';
    if (mode === 'error') {
      return '<section class="demo-frame" id="demo-frame" aria-label="Demo">' + bar + '<div class="demo-error" role="alert"><div class="stack-sm" style="justify-items:center;max-width:440px">' +
        '<div class="empty" style="padding:0"><span class="glyph">' + ic('alert') + '</span></div><h2>The demo did not load</h2><p class="muted small">v3 stopped while opening “Board with saved searches”. Your changes list and versions are safe.</p>' +
        '<div class="code">Uncaught TypeError: Cannot read properties of undefined (reading \'filters\')<br>at renderChips (app.js:214)</div>' +
        '<div class="row" style="justify-content:center">' + btn('Reload', 'sm', 'refresh', 'id="demo-reload"') + btn('Restore v2', 'sm', 'undo', 'id="demo-restore"') + btn('Ask the chat to fix it', 'sm primary', 'chat', 'data-chatfix="1"') + '</div></div></div></section>';
    }
    var chipTag = mode === 'inspect' ? ' inspected" data-tag="div#saved-chips' : '';
    return '<section class="demo-frame" id="demo-frame" aria-label="Demo">' + bar + '<div class="demo-canvas">' +
      '<div class="fake-head' + chipTag + '"><strong class="small">Board</strong><span class="fake-chip on">Bugs · assigned to me</span><span class="fake-chip">Release 4.2</span><span class="fake-chip">Design review</span><span class="fake-chip">+ Save search</span></div>' +
      '<div class="fake-cols"><div class="fake-col"><b>To do · 4</b><div class="fake-card">Export fails on Safari</div><div class="fake-card">Empty board copy</div></div>' +
      '<div class="fake-col"><b>Doing · 2</b><div class="fake-card">Drag cards between lanes</div></div><div class="fake-col"><b>Done · 9</b><div class="fake-card">Dark mode toggle</div></div></div>' +
      (mode === 'inspect' ? '<aside class="card inspector" id="inspector" aria-label="Inspector"><div class="row spread"><strong class="small">Inspector</strong><button type="button" class="btn ghost sm icon" aria-label="Close the inspector" title="Close the inspector">' + ic('x') + '</button></div>' +
        '<dl><dt>Element</dt><dd>div#saved-chips</dd><dt>Screen</dt><dd>Board with saved searches</dd><dt>State</dt><dd>default</dd><dt>Size</dt><dd>612 × 34</dd></dl>' +
        '<label class="sr-only" for="pin-text">Comment</label><textarea id="pin-text" rows="2" placeholder="What should change here?"></textarea><div class="row">' + btn('Pin comment', 'sm primary', 'pin', 'id="pin-add"') + btn('Ask chat', 'sm', 'chat', 'data-chatfix="1"') + '</div></aside>' : '') +
      '</div></section>';
  }

  var SRC_ICON = { pin: 'pin', chat: 'chat', review: 'eye', 'brief edit': 'file' };
  function changeRow(c, status, check) {
    var right;
    if (status === 'open') right = '<div class="row">' + btn('Edit', 'sm ghost', null, 'aria-label="Edit change ' + c.id + '"') + '<button type="button" class="btn sm ghost icon" aria-label="Remove change ' + c.id + '" title="Remove">' + ic('trash') + '</button></div>';
    else if (status === 'applying') right = '<span class="badge accent"><span class="spinner"></span>Applying</span>';
    else if (status === 'queued') right = '<span class="badge" title="Added while a job runs: goes into the next Apply">' + ic('clock') + 'Next round</span>';
    else if (status === 'unverified') right = '<span class="badge danger" title="Applied, but the self-check could not confirm it">' + ic('alert') + 'Not verified</span>';
    else right = '<span class="badge accent" title="Self-check passed in ' + Math.round(D.checkPassed.duration_ms / 1000) + ' s: the change was found at its state">' + ic('check') + 'Applied · checked</span>';
    var extra = '';
    if (status === 'unverified') {
      extra = '<div class="code">' + esc(check.error) + '</div><div class="row">' + btn('Check again', 'sm', 'refresh') + btn('It looks right', 'sm') + btn('Reopen', 'sm ghost') + '</div>';
    }
    return '<li class="change' + (status === 'queued' ? ' queued' : '') + '" id="change-' + c.id + '"><span class="src" title="From ' + esc(c.source) + '">' + ic(SRC_ICON[c.source]) + '</span>' +
      '<div class="stack-sm"><span class="where">' + esc(c.where) + ' · from ' + esc(c.source) + '</span><span class="txt">' + esc(c.text) + '</span>' + extra + '</div>' + right + '</li>';
  }

  function changesCard(mode) {
    var C = D.changes;
    var list;
    var foot = '';
    var title = 'Changes';
    if (mode === 'empty') {
      return '<section class="card" id="changes-list" aria-label="Changes"><div class="card-head"><h2>Changes</h2></div>' +
        '<div class="empty"><span class="glyph">' + ic('pin') + '</span><strong>No changes yet</strong><p class="muted small">Pin a comment on the demo with Inspect, ask the chat, or edit the brief. Apply turns them into a new version.</p></div>' +
        '<div class="row spread"><span></span>' + off('Apply', 'Add a change to apply it.', 'primary', 'apply-btn') + '</div></section>';
    }
    if (mode === 'items') {
      list = C.map(function (c) { return changeRow(c, 'open'); }).join('');
      foot = '<div class="row spread"><span class="muted small" title="Estimate from the size of the changes">About $0.40 · 3 minutes · review runs after</span>' + go('refine/applying', 'Apply ' + C.length + ' changes', 'primary', 'play', 'apply-btn') + '</div>';
    } else if (mode === 'applying') {
      list = C.map(function (c) { return changeRow(c, 'applying'); }).join('');
      foot = '<p class="muted small">Keep working: anything you add now goes into the next round.</p>';
    } else if (mode === 'keepworking') {
      list = C.map(function (c) { return changeRow(c, 'applying'); }).join('') +
        changeRow({ id: 'c-122', source: 'pin', where: 'Save search dialog / name taken', text: 'Say which search already uses the name, with a link to it.' }, 'queued');
      foot = '<div class="row spread"><span class="muted small">1 change waits for the next round</span>' + off('Apply 1 change', 'Unlocks when the running job ends (about 1 minute).', '', 'apply-next') + '</div>';
    } else if (mode === 'applied') {
      list = C.map(function (c) { return changeRow(c, 'applied'); }).join('');
      title = 'Changes · applied in v4';
    } else if (mode === 'unverified') {
      list = C.map(function (c, i) { return changeRow(c, i === 2 ? 'unverified' : 'applied', D.checkUnverified); }).join('');
      title = 'Changes · applied in v4';
    } else if (mode === 'findings') {
      var f = [C[2],
        { id: 'c-123', source: 'review', where: 'Board / long name · #saved-chips', text: 'The ellipsis hides the last chip on a 360 px phone; it should scroll.' },
        { id: 'c-124', source: 'review', where: 'Save search dialog / saving', text: 'The Save button gives no feedback while saving; add a spinner and keep the width.' }];
      list = f.map(function (c) { return changeRow(c, 'open'); }).join('');
      title = 'Changes · 3 from review';
      foot = '<div class="row spread"><span class="muted small">Findings are suggestions: remove any you disagree with.</span>' + go('refine/applying', 'Apply 3 changes', 'primary', 'play', 'apply-btn') + '</div>';
    }
    return '<section class="card" id="changes-list" aria-label="Changes"><div class="card-head"><h2>' + esc(title) + '</h2>' +
      (mode === 'items' || mode === 'findings' ? '<span class="count" title="Open changes: counted in the Finish checklist">' + (mode === 'items' ? C.length : 3) + '</span>' : '') + '</div>' +
      '<ul class="list">' + list + '</ul>' + (foot ? '<div style="margin-top:12px">' + foot + '</div>' : '') + '</section>';
  }

  function jobCard(mode) {
    var J = D.job;
    if (mode === 'failed') {
      var F = D.jobFailed;
      return '<section class="card alert" id="job-card" role="alert"><div class="card-head"><h2>' + ic('alert') + 'The job failed</h2><span class="muted small">Apply 4 changes → v4</span></div>' +
        '<p class="small">It stopped at “Rebuild the demo”. v3 is unchanged and your 4 changes are still in the list.</p>' +
        '<div class="kv" style="margin:8px 0"><span>Step <b>' + esc(F.name) + '</b></span><span>Exit code <b>' + F.exit_code + '</b></span><span>After <b>' + Math.round(F.duration_ms / 1000) + ' s</b></span><span>Cost <b>$0.18</b></span></div>' +
        '<div class="code">' + esc(F.error) + '</div><div class="row" style="margin-top:12px">' + btn('Retry · ~$0.20', 'primary sm', 'refresh', 'id="job-retry"') + btn('Ask the chat why', 'sm', 'chat', 'data-chatfix="1"') + btn('Remove the last change and retry', 'sm ghost') + '</div></section>';
    }
    if (mode === 'paused' || mode === 'ranout') {
      var paused = mode === 'paused';
      return '<section class="card alert" id="job-card" role="alert"><div class="card-head"><h2>' + ic(paused ? 'pause' : 'alert') + (paused ? 'Paused at the budget cap' : 'The budget ran out') + '</h2><span class="muted small">' + money(D.budget.cap) + ' of ' + money(D.budget.cap) + '</span></div>' +
        '<p class="small">' + (paused ? 'Apply 4 changes → v4 paused after 22 of 36 screenshots. Raise the budget and it resumes where it stopped; nothing is lost.' : 'The run used its whole budget and the job stopped after “Edit the demo”. Raise the budget, then Apply again: the edits already made are kept.') + '</p>' +
        budgetRaise() + '</section>';
    }
    var compact = mode === 'compact';
    var p = J.progress;
    var steps = J.steps.map(function (s) {
      var mark = s.status === 'done' ? ic('check') : s.status === 'running' ? '<span class="spinner"></span>' : '<span class="ic">' + sv('<circle cx="12" cy="12" r="4"/>') + '</span>';
      return '<li class="' + s.status + '"><span class="st">' + mark + '</span><span class="grow">' + esc(s.name) + '</span>' + (s.detail ? '<span class="muted xs">' + esc(s.detail) + '</span>' : '') + '</li>';
    }).join('');
    if (mode === 'review') {
      steps = '<li class="done"><span class="st">' + ic('check') + '</span><span class="grow">Apply 4 changes → v4</span></li><li class="done"><span class="st">' + ic('check') + '</span><span class="grow">Self-check each change</span></li>' +
        '<li class="running"><span class="st"><span class="spinner"></span></span><span class="grow">Review 16 screenshots</span><span class="muted xs">9 of 16</span></li>';
    }
    var pct = mode === 'review' ? 56 : Math.round(p.done / p.total * 100);
    return '<section class="card" id="job-card" aria-label="Running job"><div class="card-head"><h2><span class="spinner" role="status" aria-label="Running"></span>' + (mode === 'review' ? 'Automatic review of v4' : esc(J.title)) + '</h2>' +
      '<div class="kv"><span>' + ic('clock') + ' <b>' + (mode === 'review' ? '0:42' : J.elapsed) + '</b></span><span title="Cost of this job · run total against its budget"><b>' + money(mode === 'review' ? 0.09 : J.cost_usd) + '</b> · ' + money(D.budget.spent) + ' / ' + money(D.budget.cap) + '</span></div></div>' +
      '<div class="progress" role="progressbar" aria-label="Job progress" aria-valuenow="' + pct + '" aria-valuemin="0" aria-valuemax="100"><span style="width:' + pct + '%"></span></div>' +
      (compact ? '<p class="small muted" style="margin-top:8px">' + esc(p.current) + ' · You can keep pinning and chatting: new changes go to the next round.</p>'
        : '<ul class="job-steps" style="margin-top:12px">' + steps + '</ul>') +
      '<div class="row" style="margin-top:12px">' + btn('Cancel job', 'sm ghost danger', 'x') + '</div></section>';
  }

  function budgetRaise() {
    return '<div class="stack-sm" id="raise-budget" style="margin-top:12px"><span class="small" id="raise-label"><strong>Raise budget</strong></span><div class="row" role="group" aria-labelledby="raise-label">' +
      btn('+ $2.00', 'sm', null, 'data-raise="2"') + btn('+ $5.00', 'sm', null, 'data-raise="5"') +
      '<label class="sr-only" for="raise-custom">New cap in dollars</label><input type="number" id="raise-custom" min="5" step="1" value="8" style="width:90px">' +
      btn('Raise and resume', 'sm primary', 'play', 'id="raise-go"') + '</div><span class="muted xs">This design has used ' + money(D.budget.cap) + '. Typical designs finish under $7.</span></div>';
  }

  function reviewCard(mode) {
    var toggle = '<label class="switch" title="Review runs automatically after each Apply. Finish never needs it."><input type="checkbox" id="review-toggle"' + (ui.reviewOn ? ' checked' : '') + '>Auto review</label>';
    var body;
    if (!ui.reviewOn) {
      body = '<p class="small">Review is off. Applies are not reviewed; Finish never needs a review.</p><p class="muted small">Turn it on to check each new version automatically (about $0.10 per review).</p>' +
        '<div class="row" style="margin-top:8px">' + btn('Review v3 once', 'sm', 'eye') + '</div>';
    } else if (mode === 'running') {
      body = '<div class="row"><span class="spinner"></span><span class="small grow">Reviewing v4 · 9 of 16 screenshots</span></div><p class="muted small" style="margin-top:6px">Findings land in the changes list. You can keep working.</p>';
    } else if (mode === 'not-needed') {
      body = '<div class="banner accent" role="status">' + ic('check') + '<span class="grow"><strong>Another round is not needed.</strong> The review of v4 found nothing that changes the design. 1 note about wording is in the changes list, optional.</span></div>' +
        '<div class="row" style="margin-top:12px">' + go('approve-screens/grid-with-approve-all', 'Approve screens', 'sm primary', 'chevron-right') + btn('Review again anyway', 'sm ghost') + '</div>';
    } else if (mode === 'findings') {
      body = '<div class="banner" role="status">' + ic('info') + '<span class="grow">The review of v4 found 3 things worth changing. <strong>Another round is worth it</strong> if you apply them.</span></div>';
    } else if (mode === 'screens') {
      var rows = [
        ['Board with saved searches', 'changed', 'Changed in v4 after the last review'],
        ['Save search dialog', 'reviewed', 'Reviewed in v4 · 1 finding applied'],
        ['Manage saved searches', 'clean', 'Clean in v4'],
        ['Share link', 'reviewed', 'Reviewed in v3 · no change since']
      ];
      body = '<div class="screen-rows" id="review-screens">' + rows.map(function (r) {
        return '<div class="screen-row"><span class="grow"><strong>' + esc(r[0]) + '</strong><br><span class="muted xs">' + esc(r[2]) + '</span></span>' + REVIEW_BADGE[r[1]] + '</div>';
      }).join('') + '</div><p class="muted small" style="margin-top:8px">1 screen changed since the review: it is reviewed again after the next Apply.</p>';
    } else {
      body = '<p class="small">Runs after each Apply. Last review: v3, 2 findings, both in the changes list.</p>';
    }
    return '<section class="card" id="review-card" aria-label="Review"><div class="card-head"><h2>' + ic('eye') + 'Review</h2>' + toggle + '</div>' + body + '</section>';
  }

  function versionsCard() {
    return '<section class="card" id="versions" aria-label="Versions"><div class="card-head"><h2>Versions</h2></div><ul class="list">' +
      D.versions.slice().reverse().map(function (v, i) {
        return '<li class="row"><span class="badge' + (i === 0 ? ' solid' : '') + '">' + v.id + '</span><span class="grow small break">' + esc(v.note) + '</span>' +
          (i === 0 ? '<span class="muted xs">current</span>' : btn('Compare', 'sm ghost', null, 'aria-label="Compare ' + v.id + ' with v3"') + btn('Restore', 'sm ghost', 'undo', 'aria-label="Restore ' + v.id + '"')) + '</li>';
      }).join('') + '</ul></section>';
  }

  function viewRefine(o) {
    var head1 = head('Step 4 · Refine', 'Option B · Side panel', 'Pin comments on the demo, ask the chat, then Apply. Review runs after each Apply.',
      '<span class="badge" title="Current version">' + D.feature.version + '</span>');
    return head1 + (o.banner || '') + (o.next || '') + (o.job ? jobCard(o.job) : '') + demoFrame(o.demo || 'plain') + changesCard(o.changes || 'items') +
      '<div class="grid-2">' + reviewCard(o.review || 'idle') + versionsCard() + '</div>';
  }

  var REFINE = {
    'demo-with-inspector': function () { return { demo: 'inspect', next: next('Pin what should change, then Apply', 'Inspect is on: click any element of the demo.', go('refine/applying', 'Apply 4 changes', 'primary', 'play')) }; },
    'changes-list-empty': function () { return { changes: 'empty', next: next('Add your first change', 'Turn on Inspect and click the demo, or ask the chat on the right.', btn('Inspect the demo', 'primary', 'cursor', 'data-go="refine/demo-with-inspector"')) }; },
    'changes-list-with-items': function () { return { next: next('Apply 4 changes', 'Makes v4 in about 3 minutes; review runs after.', go('refine/applying', 'Apply 4 changes', 'primary', 'play')) }; },
    'applying': function () { return { job: 'full', changes: 'applying', next: next('Keep working while v4 is made', 'New pins and chat changes go into the next round.', '') }; },
    'applied': function () { return { changes: 'applied', review: 'not-needed', next: next('Approve the screens of v4', 'All 4 changes passed their self-check.', go('approve-screens/grid-with-approve-all', 'Approve screens', 'primary', 'chevron-right')) }; },
    'applied-but-unverified': function () { return { changes: 'unverified', next: next('Look at 1 change that was not verified', 'The self-check could not open its state. Check it yourself, or check again.', btn('Show it', 'primary', 'eye', 'data-scrollto="change-c-120"')) }; },
    'job-running-while-you-keep-working': function () { return { job: 'compact', changes: 'keepworking', demo: 'inspect', next: next('Keep pinning: v4 is being made', 'Your new change waits for the next round.', '') }; },
    'demo-did-not-load': function () { return { demo: 'error', next: next('Get the demo back', 'Restore v2, or ask the chat to fix v3. Your changes are safe.', btn('Restore v2', 'primary', 'undo')) }; }
  };

  function viewApprove(st) {
    var S = shotStats();
    var filters = [['all', 'All ' + D.shots.length], ['todo', 'To approve ' + S.toApprove.length], ['reopened', 'Reopened 1'], ['noshot', 'No screenshot ' + S.noShot.length], ['notneeded', 'Not needed 1']];
    var defFilter = { 'screen-reopened-by-a-later-version': 'reopened', 'state-not-reached': 'noshot', 'not-needed': 'notneeded' }[st] || 'all';
    var f = ui.filter || defFilter;
    var shots = D.shots.filter(function (s) {
      if (f === 'todo') return s.needed && s.reached && (!s.approved || s.reopened_by);
      if (f === 'reopened') return !!s.reopened_by;
      if (f === 'noshot') return s.needed && !s.reached;
      if (f === 'notneeded') return !s.needed;
      return true;
    });
    var ticked = S.toApprove.filter(function (s) { return ui.ticks[s.id] !== false; }).length;
    var banner = '';
    if (st === 'screen-reopened-by-a-later-version') banner = '<div class="banner accent" role="status">' + ic('refresh') + '<span class="grow">v3 changed “Board with saved searches / long name” after you approved it in v2, so it needs your approval again.</span>' + btn('Compare v2 and v3', 'sm') + '</div>';
    if (st === 'state-not-reached') banner = '<div class="banner alert" role="status">' + ic('alert') + '<span class="grow">1 state has no screenshot: it did not open from its link. Fix it in Refine, or override it with a reason.</span></div>';
    if (st === 'not-needed') banner = '<div class="banner" role="status">' + ic('info') + '<span class="grow">States marked “Not needed” are left out of the count and of the tickets.</span></div>';
    var cards = shots.map(function (s) {
      var name = s.screen + ' / ' + s.state;
      var cls = 'card shot-card';
      var status, extra = '';
      var todo = s.needed && s.reached && (!s.approved || s.reopened_by);
      if (!s.needed) { cls += ' not-needed'; status = '<span class="badge">Not needed</span>'; extra = '<p class="muted xs">Covered by “Share link / copied”.</p>' + btn('Mark needed', 'sm ghost'); }
      else if (!s.reached) {
        cls += ' not-reached'; status = '<span class="badge danger">No screenshot</span>';
        extra = '<label class="sr-only" for="override-' + s.id + '">Reason to override</label><input type="text" id="override-' + s.id + '" placeholder="Reason, e.g. needs a real server error">' +
          '<div class="row">' + btn('Override', 'sm') + go('refine/demo-did-not-load', 'Fix in Refine', 'sm ghost') + '</div>';
      }
      else if (s.reopened_by) { cls += ' reopened'; status = '<span class="badge accent" title="Approved in v2, changed in ' + s.reopened_by + '">Reopened by ' + s.reopened_by + '</span>'; }
      else if (s.approved) status = '<span class="badge">' + ic('check') + 'Approved</span>';
      else status = '<span class="badge danger">To approve</span>';
      var tickOn = ui.ticks[s.id] !== false;
      if (todo && !tickOn) cls += ' unticked';
      return '<article class="' + cls + '" id="' + s.id + '">' +
        (s.reached ? thumb(s.variant) : '<div class="shot none">No screenshot<br>The state did not open from its link</div>') +
        (todo ? '<input type="checkbox" class="tick" data-tick="' + s.id + '"' + (tickOn ? ' checked' : '') + ' aria-label="Include ' + esc(name) + ' in Approve all">' : '') +
        '<div class="meta"><span class="name break">' + esc(s.screen) + '</span><span class="muted xs">' + esc(s.state) + ' · ' + s.version + '</span></div>' +
        '<div class="row">' + status + (s.reached && s.needed ? REVIEW_BADGE[s.review] : '') + '</div>' + extra + '</article>';
    }).join('');
    var nextHtml = st === 'grid-with-approve-all' || ui.screen === 'studio-shell-with-stepper'
      ? next('Approve ' + ticked + ' screens', 'Untick any you are not happy with; they stay open and show in the checklist.', '<button type="button" class="btn primary" id="approve-all">' + ic('check') + 'Approve all (' + ticked + ')</button>')
      : next('Approve ' + ticked + ' screens', 'Then Finish.', '<button type="button" class="btn primary" id="approve-all">' + ic('check') + 'Approve all (' + ticked + ')</button>');
    return head('Step 5 · Approve', 'Approve screens', S.approved + ' of ' + S.needed + ' approved · ' + D.feature.version + ' · light, dark and 360 px each') + nextHtml + banner +
      '<div class="filters" role="group" aria-label="Filter screenshots">' + filters.map(function (x) { return '<button type="button" class="chip" data-filter="' + x[0] + '" aria-pressed="' + (f === x[0]) + '">' + esc(x[1]) + '</button>'; }).join('') + '</div>' +
      (cards ? '<div class="shots-grid" id="shots-grid">' + cards + '</div>' : '<div class="empty card"><strong>Nothing here</strong><p class="muted small">No screenshot matches this filter.</p></div>');
  }

  var PEEK = {
    options: 'Here you propose 1 to 3 design directions and edit them before anything is built.',
    build: 'Here the options are built side by side, with live progress and cost against the budget.',
    refine: 'Here you change the demo with pins and the chat, then Apply. Review runs after each Apply.',
    approve: 'Here you see every screenshot of the picked option (light, dark and 360 px) and approve them in one click.'
  };
  function viewPeek(stepId, current) {
    var i = STEP_IDS.indexOf(stepId);
    var s = D.steps[i], prev = D.steps[i - 1], cur = D.steps[STEP_IDS.indexOf(current)];
    return head('Step ' + (i + 1) + ' · Not started', s.label, 'Opens after ' + prev.label + '.') +
      '<section class="card empty" id="peek"><span class="glyph">' + ic('compass') + '</span><h2>' + esc(s.label) + ' opens when ' + esc(prev.label) + ' is done</h2>' +
      '<p class="muted small" style="max-width:460px">' + esc(PEEK[stepId] || '') + ' You can finish early at any time: Finish lists what is missing.</p>' +
      '<div class="row" style="justify-content:center">' + go(STEP_HOME[current] || 'refine/changes-list-with-items', 'Back to ' + cur.label + ' (current)', 'primary', 'chevron-left', 'peek-back') + '</div></section>';
  }

  /* ======================================================================
     Context per screen / state
     ====================================================================== */
  function context() {
    var sc = ui.screen, st = ui.state;
    var c = { view: 'refine', current: 'refine', main: '', overlay: '', preset: 'some', qOk: false, chat: 'thread', mark: '#main-content', banner: '', budget: 'normal', tour: false, toast: '' };
    var refine = function (k) { c.main = viewRefine(REFINE[k]()); };
    switch (sc) {
      case 'studio-shell-with-stepper':
        c.mark = '#app';
        if (st === 'step-not-started') { c.view = 'approve'; }
        else if (st === 'step-done') { c.view = 'brief'; c.main = viewBrief('approved', true); }
        else if (st === 'step-has-something-missing') { c.view = 'approve'; c.current = 'approve'; c.main = viewApprove('grid-with-approve-all'); }
        else if (st === 'jump-back-to-a-done-step') {
          c.view = 'options';
          c.main = '<div class="banner accent" role="status" id="jump-back">' + ic('info') + '<span class="grow">You are looking at <strong>Options</strong>, a done step. Picking another option starts its Refine; your current work stays.</span>' + go('refine/changes-list-with-items', 'Back to Refine', 'sm primary', 'chevron-right') + '</div>' + viewOptions('picked');
        }
        else refine('changes-list-with-items');
        break;
      case 'start':
        c.view = 'brief'; c.current = 'brief'; c.preset = 'start'; c.chat = 'empty'; c.main = viewStart(st === 'filled'); break;
      case 'brief':
        c.view = 'brief';
        c.current = (st === 'draft' || st === 'edited-after-approval') ? 'brief' : 'options';
        c.preset = st === 'draft' ? 'early' : 'some'; c.qOk = st === 'question-answered' || st === 'question-designer-decides';
        c.main = viewBrief(st); break;
      case 'options':
        var build = st === 'building-with-progress-and-cost' || st === 'built' || st === 'build-failed';
        c.view = build ? 'build' : 'options'; c.current = st === 'picked' ? 'refine' : c.view; c.qOk = true;
        c.main = viewOptions(st); break;
      case 'refine': refine(st); break;
      case 'chat-dock':
        c.mark = '#chat-dock';
        c.chat = { 'empty-with-example-prompts': 'empty', answering: 'answering', 'answer-with-suggested-change': 'suggested' }[st] || 'thread';
        refine('demo-with-inspector'); break;
      case 'review':
        var map = {
          'auto-review-running': { job: 'review', review: 'running', changes: 'applied', next: next('Keep working while v4 is reviewed', 'Findings land in the changes list. Finish does not wait for review.', '') },
          'findings-in-the-changes-list': { changes: 'findings', review: 'findings', next: next('Apply the 3 findings, or remove them', 'Another round is worth it: they change the save dialog and the phone header.', go('refine/applying', 'Apply 3 changes', 'primary', 'play')) },
          'per-screen-badge-reviewed-changed-since-': { review: 'screens', changes: 'applied', next: next('Approve the screens', 'All but one screen are reviewed or clean.', go('approve-screens/grid-with-approve-all', 'Approve screens', 'primary', 'chevron-right')) },
          'another-round-not-needed': { review: 'not-needed', changes: 'applied', next: next('Approve the screens', 'Another round is not needed.', go('approve-screens/grid-with-approve-all', 'Approve screens', 'primary', 'chevron-right')) },
          'review-turned-off': { review: 'off', next: next('Apply 4 changes', 'Review is off: Apply makes v4 without a review.', go('refine/applying', 'Apply 4 changes', 'primary', 'play')) }
        }[st];
        c.main = viewRefine(map); break;
      case 'approve-screens':
        c.view = 'approve'; c.current = 'approve'; c.qOk = true; c.main = viewApprove(st); break;
      case 'finish-checklist':
        c.mark = '#finish-checklist';
        if (st === 'all-done') { c.preset = 'all'; c.view = 'approve'; c.current = 'finish'; c.main = viewApproveDone(); }
        else refine('changes-list-with-items');
        break;
      case 'finish-popup':
        c.mark = '#finish-dialog'; c.view = 'finish'; c.current = st === 'done' ? 'finish' : 'approve';
        if (st === 'done' || st === 'splitting-into-tickets') c.preset = 'all';
        c.main = viewApprove('grid-with-approve-all');
        c.overlay = finishDialog(st); break;
      case 'budget':
        if (st === 'near-the-cap') {
          c.budget = 'near';
          c.main = viewRefine({ banner: '<div class="banner alert" role="status" id="budget-near">' + ic('alert') + '<span class="grow"><strong>Near the budget cap:</strong> $0.36 left of $5.00. The next Apply costs about $0.40, so it would pause at the cap.</span>' + btn('Raise budget', 'sm primary', null, 'data-go="budget/paused-at-the-cap-with-raise-budget"') + '</div>',
            next: next('Apply 4 changes', 'About $0.40: raise the budget first so it does not pause.', go('refine/applying', 'Apply 4 changes', 'primary', 'play')) });
        } else {
          c.budget = 'cap';
          c.main = viewRefine({ job: 'paused', changes: 'applying', next: next('Raise the budget to resume', 'The job resumes where it paused.', '') });
        }
        break;
      case 'first-run-tour':
        refine('changes-list-with-items');
        if (st === 'each-tour-step') { c.tour = true; c.mark = '#tour-pop'; }
        else { c.mark = '#app'; c.toast = '<div class="toast" role="status" id="tour-toast">' + ic('compass') + '<span class="grow">Tour skipped. Replay it any time from <strong>Tour</strong> at the top.</span><button type="button" class="btn sm" id="toast-close">OK</button></div>'; }
        break;
      case 'errors':
        if (st === 'job-failed') c.main = viewRefine({ job: 'failed', next: next('Retry the job, or change what failed', 'v3 is safe and still open below.', '') });
        else if (st === 'budget-ran-out') { c.budget = 'cap'; c.main = viewRefine({ job: 'ranout', next: next('Raise the budget, then Apply again', 'Nothing was lost.', '') }); }
        else refine('demo-did-not-load');
        break;
    }
    if (ui.peek && STEP_IDS.indexOf(ui.peek) > STEP_IDS.indexOf(c.current)) {
      c.view = ui.peek; c.main = viewPeek(ui.peek, c.current); c.overlay = '';
    }
    return c;
  }

  function viewApproveDone() {
    var S = shotStats();
    return head('Step 5 · Approve', 'Approve screens', 'All ' + S.needed + ' screens approved · ' + D.feature.version) +
      next('Finish the design', 'Nothing is missing: Finish splits it into build tickets.', go('finish-popup/splitting-into-tickets', 'Finish', 'primary', 'ticket')) +
      '<div class="shots-grid">' + D.shots.filter(function (s) { return s.needed; }).map(function (s) {
        return '<article class="card shot-card">' + thumb(s.variant) + '<div class="meta"><span class="name break">' + esc(s.screen) + '</span><span class="muted xs">' + esc(s.state) + '</span></div><div class="row"><span class="badge">' + ic('check') + 'Approved</span></div></article>';
      }).join('') + '</div>';
  }

  /* ---------- Finish dialog ---------- */
  function finishDialog(st) {
    var S = shotStats();
    var q = D.questions[0];
    var title, sub, body, foot;
    if (st === 'missing-items-with-inline-fixes') {
      title = 'Before you finish: 4 things'; sub = 'Fix each one here, or use the recommended choices.';
      body =
        '<div class="fix blocked" id="fix-job"><div class="fix-title"><span class="spinner"></span>A job is running: Apply 4 changes → v4</div><p class="small muted">Finish starts when it ends (about 1 minute) and you approve its screens.</p></div>' +
        '<div class="fix" id="fix-question"><div class="fix-title">' + ic('alert') + '1 question skipped</div>' + questionCard(q, 'skipped', null) + '</div>' +
        '<div class="fix" id="fix-screens"><div class="fix-title">' + ic('alert') + S.toApprove.length + ' screens to approve</div><ul class="list small">' +
        S.toApprove.map(function (s) { return '<li class="row"><input type="checkbox" checked id="fx-' + s.id + '" aria-label="Approve ' + esc(s.screen + ' / ' + s.state) + '"><label for="fx-' + s.id + '" class="grow">' + esc(s.screen) + ' / ' + esc(s.state) + '</label>' + (s.reopened_by ? '<span class="badge accent">Reopened</span>' : '') + '</li>'; }).join('') +
        '</ul><div class="row">' + btn('Approve ticked', 'sm', 'check') + '</div></div>' +
        '<div class="fix" id="fix-noshot"><div class="fix-title">' + ic('alert') + '1 state with no screenshot</div><p class="small">Manage saved searches / error</p><div class="row"><label class="sr-only" for="fx-reason">Reason</label><input type="text" id="fx-reason" placeholder="Reason to override" class="grow" style="flex:1">' + btn('Override', 'sm') + btn('Coder decides', 'sm ghost') + '</div></div>' +
        '<div class="fix" id="fix-changes"><div class="fix-title">' + ic('alert') + D.changes.length + ' open changes</div><p class="small muted">They are in the running job. Or hand them to the coder as notes.</p><div class="row">' + btn('Coder decides', 'sm') + go('refine/applying', 'Open in Refine', 'sm ghost') + '</div></div>';
      foot = go('refine/changes-list-with-items', 'Not yet', 'ghost') + go('finish-popup/use-the-recommended-choices', 'Use the recommended choices and finish', 'primary', 'sparkles', 'use-recommended');
    } else if (st === 'use-the-recommended-choices') {
      title = 'Use the recommended choices'; sub = 'This is what Finish will decide for you. Nothing else changes.';
      body = '<ul class="list">' +
        '<li class="fix"><div class="fix-title">' + ic('check') + 'Approve ' + S.toApprove.length + ' screens</div><p class="small muted">All unapproved screens, as recommended, including 1 reopened by v3.</p></li>' +
        '<li class="fix"><div class="fix-title">' + ic('check') + '1 question → Designer decides</div><p class="small muted">“' + esc(q.question) + '” → ' + esc(q.options[0].label) + ' (recommended)</p></li>' +
        '<li class="fix"><div class="fix-title">' + ic('check') + '1 state with no screenshot → Coder decides</div><p class="small muted">Manage saved searches / error</p></li>' +
        '<li class="fix"><div class="fix-title">' + ic('check') + D.changes.length + ' open changes → Coder decides</div><p class="small muted">Written into the tickets as notes.</p></li></ul>' +
        '<div class="banner" role="status">' + ic('info') + '<span class="grow">Splitting takes about 2 minutes and costs about $0.25.</span></div>';
      foot = go('finish-popup/missing-items-with-inline-fixes', 'Back', 'ghost', 'chevron-left') + go('finish-popup/splitting-into-tickets', 'Approve ' + S.toApprove.length + ' screens and finish', 'primary', 'check', 'confirm-finish');
    } else if (st === 'splitting-into-tickets') {
      title = 'Splitting into tickets'; sub = 'Each ticket ships something usable, in an order that works alone.';
      body = '<div class="row"><span class="spinner"></span><span class="small grow">Writing tickets · 3 of 5 · 1:04</span><span class="muted small">$0.14</span></div><div class="progress"><span style="width:60%"></span></div>' +
        '<h3>Tickets</h3><ol class="list" id="finish-tickets">' + D.tickets.map(function (t, i) {
          return '<li class="row"><span class="badge' + (i < 3 ? ' accent' : '') + '">' + t.key + '</span><span class="grow small break">' + esc(t.title) + '</span><span class="muted xs">' + (t.blocked_by.length ? 'after ' + t.blocked_by.join(', ') : 'starts first') + ' · ' + t.requirements.length + ' req.</span></li>';
        }).join('') + '</ol>' +
        '<h3>Requirements and owners <span class="muted small">R1 to R' + D.requirements.length + '</span></h3><div class="req-scroll"><table class="req-table"><thead><tr><th>Id</th><th>Requirement</th><th>Owner</th></tr></thead><tbody>' +
        D.requirements.map(function (r) { return '<tr><td>' + r.id + '</td><td>' + esc(r.text) + '</td><td><span class="badge">' + r.owner + '</span></td></tr>'; }).join('') + '</tbody></table></div>' +
        '<label class="switch"><input type="checkbox" checked id="docs-pr">Open a docs PR with the brief, the demo and the screenshots</label>';
      foot = btn('Run in the background', 'ghost');
    } else {
      title = 'Finished'; sub = 'The design is split into 5 tickets under an umbrella issue.';
      var F = D.finish;
      body = '<div class="banner accent" role="status">' + ic('check') + '<span class="grow">T1 starts now; the others start when what they need is merged.</span></div>' +
        '<ul class="list">' +
        '<li class="row"><span class="ic">' + OWN.git + '</span><a href="#" class="grow" id="link-docs-pr">Docs PR #' + F.docs_pr + ': design of saved searches</a></li>' +
        '<li class="row">' + ic('ticket') + '<a href="#" class="grow" id="link-umbrella">Umbrella #' + F.umbrella + ': Saved searches on the board</a></li>' +
        D.tickets.map(function (t, i) { return '<li class="row">' + ic('ticket') + '<a href="#" class="grow break">#' + F.ticket_numbers[i] + ' ' + esc(t.title) + '</a><span class="badge' + (t.start ? ' accent' : '') + '">' + (t.start ? 'Started' : 'Waits for ' + t.blocked_by.join(', ')) + '</span></li>'; }).join('') +
        '</ul>';
      foot = go('refine/applied', 'Close', 'primary');
    }
    return '<div class="overlay" id="finish-overlay"><div class="dialog" role="dialog" aria-modal="true" aria-labelledby="finish-title" id="finish-dialog">' +
      '<div class="dialog-head"><div class="grow stack-sm"><h2 id="finish-title">' + esc(title) + '</h2><p class="muted small">' + esc(sub) + '</p></div>' +
      '<button type="button" class="btn ghost icon" data-go="refine/changes-list-with-items" aria-label="Close" title="Close">' + ic('x') + '</button></div>' +
      '<div class="dialog-body">' + body + '</div><div class="dialog-foot">' + foot + '</div></div></div>';
  }

  /* ---------- shell parts ---------- */
  function topbar(c) {
    var spent = c.budget === 'near' ? D.budget.near : c.budget === 'cap' ? D.budget.cap : D.budget.spent;
    var pct = Math.min(100, Math.round(spent / D.budget.cap * 100));
    var tourHi = ui.screen === 'first-run-tour' && ui.state === 'skipped';
    return '<header class="topbar" id="topbar"><span class="brand"><span class="logo" aria-hidden="true">m</span><span class="hide-phone">mifal</span></span>' +
      '<nav class="crumbs" aria-label="Breadcrumb"><span class="muted hide-phone">Design Studio</span><span class="sep muted">/</span><span class="issue muted">#' + D.feature.issue + '</span><span class="title" id="feature-title" tabindex="0" title="' + esc(D.feature.title) + '">' + esc(D.feature.title) + '</span></nav>' +
      '<div class="right"><button type="button" class="budget-pill' + (c.budget !== 'normal' ? ' near' : '') + '" id="budget-pill" title="Cost of this design against its run budget. Click to raise it." data-go="budget/' + (c.budget === 'normal' ? 'near-the-cap' : 'paused-at-the-cap-with-raise-budget') + '">' +
      '<span>' + money(spent) + ' / ' + money(D.budget.cap) + '</span><span class="bar" aria-hidden="true"><span style="width:' + pct + '%"></span></span></button>' +
      '<button type="button" class="btn sm tour-btn' + (tourHi ? ' highlight' : '') + '" id="tour-btn" data-go="first-run-tour/each-tour-step">' + (tourHi ? '<span class="dot" aria-hidden="true"></span>' : ic('compass')) + '<span>Tour</span></button></div></header>';
  }

  function checklistHtml(c, id) {
    if (c.preset === 'start') {
      return '<section class="checklist" id="' + id + '" aria-label="Finish checklist"><div class="head"><strong class="small">Before Finish</strong><span class="badge">Not started</span></div>' +
        '<p class="muted small">The checklist starts counting once the brief is written.</p>' +
        '<button type="button" class="btn finish-btn" data-go="finish-popup/missing-items-with-inline-fixes">' + ic('ticket') + 'Finish</button></section>';
    }
    var items = checklist(c.preset, c.qOk);
    var missing = items.filter(function (i) { return !i.ok; }).length;
    return '<section class="checklist" id="' + id + '" aria-label="Finish checklist"><div class="head"><strong class="small">Before Finish</strong>' +
      (missing ? '<span class="count" title="' + missing + ' items missing">' + missing + '</span>' : '<span class="badge accent">' + ic('check') + 'All done</span>') + '</div><ul>' +
      items.map(function (i) {
        return i.ok
          ? '<li><span class="cl-item done-item"><span class="ok">' + ic('check') + '</span><span>' + esc(i.label) + '</span><span></span></span></li>'
          : '<li><a href="#screen=' + i.go.split('/')[0] + '&state=' + i.go.split('/')[1] + '" class="cl-item"><span class="miss">' + ic('alert') + '</span><span>' + esc(i.label) + '</span><span class="go">Fix ›</span></a></li>';
      }).join('') + '</ul>' +
      '<button type="button" class="btn ' + (missing ? '' : 'primary ') + 'finish-btn" data-go="' + (missing ? 'finish-popup/missing-items-with-inline-fixes' : 'finish-popup/splitting-into-tickets') + '">' + ic('ticket') + 'Finish' + (missing ? ' · ' + missing + ' to fix' : '') + '</button>' +
      (missing ? '<p class="muted xs">Finish is always open: it lets you fix the rest in one place.</p>' : '') + '</section>';
  }

  function missingFor(c) {
    if (c.preset === 'all') return {};
    var S = shotStats();
    var m = {};
    if (c.preset === 'start') return m;
    /* one list: the same items as the Finish checklist */
    checklist(c.preset, c.qOk).forEach(function (i) { if (!i.ok && i.area) m[i.area] = (m[i.area] || 0) + 1; });
    return m;
  }

  function rail(c) {
    var cur = STEP_IDS.indexOf(c.current);
    var miss = missingFor(c);
    var steps = D.steps.map(function (s, i) {
      var status = i < cur ? 'done' : i === cur ? 'current' : 'not-started';
      var viewing = s.id === c.view && s.id !== c.current;
      var n = miss[s.id] || 0;
      var NOUN = { brief: 'open question', approve: 'to approve', refine: 'open changes' };
      var sub = status === 'done' ? (n ? 'Done · ' + n + ' ' + (NOUN[s.id] || 'missing') : 'Done') : status === 'current' ? s.hint : 'After ' + D.steps[i - 1].label;
      return '<li><button type="button" class="step-btn ' + status + (status === 'done' && n ? ' warn' : '') + (viewing ? ' viewing' : '') + '" id="step-' + s.id + '" data-step="' + s.id + '"' +
        (s.id === c.current ? ' aria-current="step"' : '') + ' aria-label="' + esc(s.label + ': ' + (status === 'not-started' ? 'not started' : status) + (n ? ', ' + n + ' missing' : '')) + '">' +
        '<span class="mark" aria-hidden="true">' + (status === 'done' ? (n ? ic('alert') : ic('check')) : (i + 1)) + '</span><span class="name">' + esc(s.label) + '<span class="sub">' + esc(sub) + '</span></span>' +
        (n ? '<span class="count" title="' + n + ' missing before Finish" aria-hidden="true">' + n + '</span>' : '<span></span>') + '</button></li>';
    }).join('');
    return '<aside class="rail" id="step-rail" aria-label="Steps"><div><div class="rail-label">Steps</div><ol class="steps" id="steps">' + steps + '</ol></div>' +
      checklistHtml(c, 'finish-checklist') + '<div class="rail-foot"><span class="muted xs">Option B · ' + D.feature.version + ' · saved 10:46</span></div></aside>';
  }

  function chat(c) {
    var C = D.chat;
    var mode = ui.chatMode || c.chat;
    var stepLabel = D.steps[STEP_IDS.indexOf(c.view)] ? D.steps[STEP_IDS.indexOf(c.view)].label : 'Refine';
    if (ui.screen === 'start') stepLabel = 'Start';
    var cls = 'chat' + (ui.chatCollapsed ? ' collapsed' : '') + (ui.sheetOpen ? ' sheet-open' : '');
    if (ui.chatCollapsed) {
      return '<aside class="' + cls + '" id="chat-dock" aria-label="Chat"><button type="button" class="chat-tab" id="chat-expand" aria-expanded="false" aria-label="Open chat, 1 new answer">' + ic('chat') + 'Chat<span class="unread" aria-hidden="true"></span></button></aside>';
    }
    var ctx = '<div class="chat-ctx" aria-label="What the chat knows"><span class="badge" title="Current step">' + esc(stepLabel) + '</span>' +
      (c.view === 'refine' || ui.screen === 'chat-dock' ? '<span class="badge" title="Screen and state shown in the demo">' + esc(C.context.screen) + ' / ' + esc(C.context.state) + '</span><span class="badge accent" title="Inspected element">' + esc(C.context.element) + '</span>' : '') + '</div>';
    var body = '';
    if (mode === 'empty') {
      body = '<div class="stack-sm"><strong>Ask about this step</strong><p class="muted small">The chat sees the step, the screen and state in the demo and the element you inspect. It can turn an answer into a change.</p></div>' +
        '<div class="prompts" id="chat-prompts">' + C.prompts.map(function (p) { return '<button type="button" class="prompt" data-prompt="' + esc(p) + '">' + esc(p) + '</button>'; }).join('') + '</div>';
    } else {
      var thread = C.thread.slice();
      if (mode === 'answering' || mode === 'suggested') thread = [thread[0]];
      body = thread.concat(ui.sent).map(function (m) { return '<div class="msg ' + m.role + '">' + esc(m.text) + '</div>'; }).join('');
      if (mode === 'answering') body += '<div class="msg assistant" role="status" aria-label="Answering"><span class="dots"><i></i><i></i><i></i></span></div><div>' + btn('Stop', 'sm ghost', 'x') + '</div>';
      if (mode === 'suggested') {
        body += '<div class="msg assistant">' + esc(C.thread[1].text) + '</div><div class="suggest" id="chat-suggestion"><strong class="small">' + ic('sparkles') + ' Suggested change</strong><p class="small break">' + esc(C.suggestion.text) + '</p>' +
          '<div class="row">' + go('refine/changes-list-with-items', 'Add to changes', 'sm primary', 'plus', 'add-suggestion') + btn('Edit first', 'sm') + '</div><span class="muted xs" title="Estimated cost when applied">About ' + money(C.suggestion.cost) + ' to apply</span></div>';
      }
    }
    return '<aside class="' + cls + '" id="chat-dock" aria-label="Chat"><div class="sheet-grip" aria-hidden="true"></div><div class="chat-head"><h2 class="grow">' + ic('chat') + ' Chat</h2>' +
      '<button type="button" class="btn ghost sm icon hide-phone" id="chat-collapse" aria-label="Collapse the chat to a tab" title="Collapse to a tab">' + ic('minimize') + '</button>' +
      '<button type="button" class="btn ghost sm icon phone-only" id="chat-close" aria-label="Close the chat" title="Close">' + ic('x') + '</button></div>' + ctx +
      '<div class="chat-body" id="chat-body" aria-live="polite">' + body + '</div>' +
      '<form class="chat-input" id="chat-form"><label class="sr-only" for="chat-text">Message</label><textarea id="chat-text" rows="1" placeholder="Ask, or describe a change…"></textarea>' +
      '<button type="submit" class="btn primary icon" aria-label="Send" title="Send">' + ic('send') + '</button></form></aside>';
  }

  function phonebar(c) {
    var items = checklist(c.preset === 'start' ? 'all' : c.preset, c.qOk);
    var missing = c.preset === 'start' ? 0 : items.filter(function (i) { return !i.ok; }).length;
    return (ui.sheetOpen ? '<div class="sheet-scrim" id="sheet-scrim"></div>' : '') +
      '<button type="button" class="btn primary chat-fab" id="chat-fab" aria-label="Open chat">' + ic('chat') + 'Chat</button>' +
      '<div class="cl-sheet' + (ui.clOpen ? ' open' : '') + '" id="cl-sheet">' + checklistHtml(c, 'finish-checklist-phone') + '</div>' +
      '<div class="phonebar" id="phonebar"><button type="button" class="btn grow" id="phone-checklist" aria-expanded="' + ui.clOpen + '" aria-controls="cl-sheet">' +
      (c.preset === 'start' ? 'Checklist' : missing ? '<span class="count">' + missing + '</span> missing' : ic('check') + ' Nothing missing') + ' ' + ic(ui.clOpen ? 'chevron-down' : 'chevron-right') + '</button>' +
      '<button type="button" class="btn primary" id="phone-finish" data-go="' + (missing ? 'finish-popup/missing-items-with-inline-fixes' : 'finish-popup/splitting-into-tickets') + '">' + ic('ticket') + 'Finish</button></div>';
  }

  var TOUR = [
    { sel: ['#step-rail', '#steps'], title: 'Steps on the left', text: 'Where you are, what is done and what is missing. Click a done step to look back at it.' },
    { sel: ['#finish-checklist', '#phone-checklist'], title: 'What is missing', text: 'Always here. Each item links to where you fix it. Finish is never greyed out.' },
    { sel: ['#next-action'], title: 'The one next action', text: 'Every step tells you the single thing to do next.' },
    { sel: ['#chat-dock', '#chat-fab'], title: 'Chat on every step', text: 'It knows the step, screen and element you inspect, and can turn an answer into a change.' }
  ];

  function tourHtml() {
    var t = TOUR[ui.tourStep];
    return '<div class="tour-dim" aria-hidden="true"></div><div class="tour-pop" id="tour-pop" role="dialog" aria-labelledby="tour-title" aria-describedby="tour-text">' +
      '<div class="row spread"><span class="muted xs">' + (ui.tourStep + 1) + ' of ' + TOUR.length + '</span><div class="tour-dots" aria-hidden="true">' + TOUR.map(function (_, i) { return '<i class="' + (i === ui.tourStep ? 'on' : '') + '"></i>'; }).join('') + '</div></div>' +
      '<h2 id="tour-title">' + esc(t.title) + '</h2><p class="small" id="tour-text">' + esc(t.text) + '</p>' +
      '<div class="row spread"><button type="button" class="btn ghost sm" id="tour-skip" data-go="first-run-tour/skipped">Skip tour</button><div class="row">' +
      (ui.tourStep > 0 ? btn('Back', 'sm', null, 'id="tour-back"') : '') +
      (ui.tourStep < TOUR.length - 1 ? btn('Next', 'sm primary', null, 'id="tour-next"') : go('refine/changes-list-with-items', 'Done', 'sm primary', null, 'tour-done')) + '</div></div></div>';
  }

  /* ======================================================================
     Render
     ====================================================================== */
  function render() {
    var c = context();
    var root = document.getElementById('root');
    root.innerHTML = '<div class="app' + (ui.phone ? ' force-phone' : '') + (ui.screen === 'start' ? ' has-cta' : '') + '" id="app">' + topbar(c) +
      '<div class="body">' + rail(c) + '<main class="main" id="main"><div class="main-inner" id="main-content">' + c.main + '</div></main>' + chat(c) + '</div>' +
      phonebar(c) + (c.overlay || '') + (c.tour ? tourHtml() : '') + (c.toast || '') + '</div>';
    var marked = document.querySelector(c.mark) || document.getElementById('app');
    marked.setAttribute('data-screen', ui.screen);
    marked.setAttribute('data-state', ui.state);
    if (c.tour) placeTour();
    var steps = document.getElementById('steps');
    var curBtn = steps && (steps.querySelector('.step-btn.viewing') || steps.querySelector('.step-btn.current'));
    if (steps && curBtn && steps.scrollWidth > steps.clientWidth) {
      steps.scrollLeft = Math.max(0, curBtn.offsetLeft - (steps.clientWidth - curBtn.offsetWidth) / 2);
    }
    syncSwitcher();
  }

  function visible(el) { return el && el.offsetParent !== null && el.getBoundingClientRect().width > 0; }
  function placeTour() {
    var t = TOUR[ui.tourStep];
    var target = null;
    for (var i = 0; i < t.sel.length; i++) { var el = document.querySelector(t.sel[i]); if (visible(el)) { target = el; break; } }
    var pop = document.getElementById('tour-pop');
    var app = document.getElementById('app');
    if (!target || !pop) return;
    target.classList.add('tour-target');
    var a = app.getBoundingClientRect(), r = target.getBoundingClientRect();
    var w = pop.offsetWidth, h = pop.offsetHeight;
    var left = r.right + 12 - a.left, top = r.top - a.top + 12;
    if (left + w > a.width - 12) left = r.left - a.left - w - 12;
    if (left < 12) { left = Math.max(12, Math.min(a.width - w - 12, r.left - a.left)); top = r.bottom - a.top + 12; }
    top = Math.max(60, Math.min(top, a.height - h - 12));
    pop.style.left = left + 'px'; pop.style.top = top + 'px';
  }

  /* ---------- hash ---------- */
  function readHash() {
    var p = new URLSearchParams(location.hash.replace(/^#/, ''));
    var sc = findScreen(slug(p.get('screen'))) ? slug(p.get('screen')) : 'studio-shell-with-stepper';
    var states = findScreen(sc)[2];
    var st = slug(p.get('state'));
    if (states.indexOf(st) < 0) st = sc === 'studio-shell-with-stepper' ? 'step-current' : states[0];
    resetUi(sc, st);
    render();
    var main = document.getElementById('main'); if (main) main.scrollTop = 0;
  }
  function setHash(target) {
    var parts = target.split('/');
    var h = '#screen=' + parts[0] + '&state=' + parts[1];
    if (location.hash === h) readHash(); else location.hash = h;
  }

  /* ---------- events ---------- */
  document.addEventListener('click', function (e) {
    var t = e.target.closest('button, a');
    if (!t) return;
    if (t.getAttribute('aria-disabled') === 'true') { e.preventDefault(); var w = document.getElementById(t.id + '-why'); if (w) w.animate && w.animate([{ opacity: .3 }, { opacity: 1 }], 400); return; }
    if (t.closest('[data-mifal-scaffold]')) return;
    if (t.getAttribute('href') === '#') e.preventDefault();
    if (t.dataset.go) { e.preventDefault(); setHash(t.dataset.go); return; }
    if (t.dataset.step) {
      var id = t.dataset.step, c = context();
      var idx = STEP_IDS.indexOf(id), cur = STEP_IDS.indexOf(c.current);
      if (id === 'finish') { setHash(STEP_HOME.finish); return; }
      if (idx > cur) { ui.peek = id; render(); document.getElementById('main').scrollTop = 0; return; }
      if (idx < cur) {
        setHash(id === 'options' ? 'studio-shell-with-stepper/jump-back-to-a-done-step' : id === 'brief' ? 'studio-shell-with-stepper/step-done' : STEP_HOME[id]);
        return;
      }
      if (ui.peek) { ui.peek = null; render(); return; }
      setHash(STEP_HOME[id]);
      return;
    }
    if (t.id === 'chat-collapse') { ui.chatCollapsed = true; render(); return; }
    if (t.id === 'chat-expand') { ui.chatCollapsed = false; render(); document.getElementById('chat-text').focus(); return; }
    if (t.id === 'chat-fab') { ui.sheetOpen = true; ui.chatCollapsed = false; ui.clOpen = false; render(); return; }
    if (t.id === 'chat-close') { ui.sheetOpen = false; render(); return; }
    if (t.id === 'phone-checklist') { ui.clOpen = !ui.clOpen; render(); return; }
    if (t.id === 'toast-close') { var tt = document.getElementById('tour-toast'); if (tt) tt.remove(); return; }
    if (t.id === 'tour-next') { ui.tourStep++; render(); return; }
    if (t.id === 'tour-back') { ui.tourStep--; render(); return; }
    if (t.id === 'approve-all') { D.shots.forEach(function (s) { if (s.needed && s.reached && ui.ticks[s.id] !== false) { s.approved = true; s.reopened_by = null; } }); ui.filter = null; render(); return; }
    if (t.id === 'inspect-toggle') { setHash(t.getAttribute('aria-pressed') === 'true' ? 'refine/changes-list-with-items' : 'refine/demo-with-inspector'); return; }
    if (t.dataset.filter) { ui.filter = t.dataset.filter; render(); return; }
    if (t.dataset.grill) { ui.grill = t.dataset.grill; render(); return; }
    if (t.dataset.count) { ui.count = Number(t.dataset.count); render(); return; }
    if (t.dataset.opttab) { ui.optTab = t.dataset.opttab; render(); return; }
    if (t.dataset.prompt) { sendChat(t.dataset.prompt); return; }
    if (t.dataset.chatfix) { ui.chatCollapsed = false; ui.sheetOpen = true; sendChat('The demo is broken here, can you fix it?'); return; }
    if (t.dataset.scrollto) { var el = document.getElementById(t.dataset.scrollto); if (el) { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); el.focus && el.setAttribute('tabindex', '-1'); el.focus(); } return; }
    if (t.id === 'sheet-scrim') { ui.sheetOpen = false; render(); }
  });
  document.addEventListener('click', function (e) { if (e.target.id === 'sheet-scrim') { ui.sheetOpen = false; render(); } });
  document.addEventListener('change', function (e) {
    var t = e.target;
    if (t.dataset && t.dataset.tick) { ui.ticks[t.dataset.tick] = t.checked; render(); var again = document.querySelector('[data-tick="' + t.dataset.tick + '"]'); if (again) again.focus(); return; }
    if (t.id === 'review-toggle') { ui.reviewOn = t.checked; render(); var tg = document.getElementById('review-toggle'); if (tg) tg.focus(); }
  });
  document.addEventListener('input', function (e) {
    if (e.target.id === 'idea' && ui.screen === 'start') {
      var filled = e.target.value.trim().length > 0;
      if ((ui.state === 'filled') !== filled) {
        var v = e.target.value;
        ui.state = filled ? 'filled' : 'empty';
        history.replaceState(null, '', '#screen=start&state=' + ui.state);
        render();
        var ta = document.getElementById('idea'); ta.value = v; ta.focus(); ta.setSelectionRange(v.length, v.length);
      }
    }
  });
  document.addEventListener('submit', function (e) {
    if (e.target.id !== 'chat-form') return;
    e.preventDefault();
    var v = document.getElementById('chat-text').value.trim();
    if (v) sendChat(v);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') {
      if (document.getElementById('finish-overlay')) setHash('refine/changes-list-with-items');
      else if (ui.sheetOpen) { ui.sheetOpen = false; render(); }
    }
    if (e.key === 'Enter' && !e.shiftKey && e.target.id === 'chat-text') { e.preventDefault(); var f = document.getElementById('chat-form'); if (f) f.requestSubmit(); }
  });
  var chatTimer = null;
  function sendChat(text) {
    ui.sent = [{ role: 'user', text: text }];
    ui.chatMode = 'thread-answering';
    renderChatAnswering();
    clearTimeout(chatTimer);
    chatTimer = setTimeout(function () {
      ui.sent.push({ role: 'assistant', text: 'Here is what I would change. I added it as a suggestion you can put in the changes list.' });
      ui.chatMode = 'thread-suggested';
      render();
      var b = document.getElementById('chat-body'); if (b) b.scrollTop = b.scrollHeight;
    }, 1400);
  }
  function renderChatAnswering() {
    render();
    var b = document.getElementById('chat-body');
    if (!b) return;
    if (ui.chatMode === 'thread-answering') b.insertAdjacentHTML('beforeend', '<div class="msg assistant" role="status" aria-label="Answering"><span class="dots"><i></i><i></i><i></i></span></div>');
    b.scrollTop = b.scrollHeight;
  }
  window.addEventListener('resize', function () { if (document.getElementById('tour-pop')) placeTour(); });
  window.addEventListener('hashchange', readHash);

  /* ---------- state switcher (scaffold) ---------- */
  var swScreen = document.getElementById('switcher-screen');
  var swState = document.getElementById('switcher-state');
  var swToggle = document.getElementById('switcher-toggle');
  var swPanel = document.getElementById('switcher-panel');
  swScreen.innerHTML = SCREENS.map(function (s) { return '<option value="' + s[0] + '">' + esc(s[1]) + '</option>'; }).join('');
  function fillStates(sc) { swState.innerHTML = findScreen(sc)[2].map(function (s) { return '<option value="' + s + '">' + s + '</option>'; }).join(''); }
  function syncSwitcher() { if (swScreen.value !== ui.screen) { swScreen.value = ui.screen; } fillStates(ui.screen); swState.value = ui.state; }
  swToggle.addEventListener('click', function () { var open = swPanel.hidden; swPanel.hidden = !open; swToggle.setAttribute('aria-expanded', String(open)); });
  swScreen.addEventListener('change', function () { setHash(swScreen.value + '/' + findScreen(swScreen.value)[2][0]); });
  swState.addEventListener('change', function () { setHash(swScreen.value + '/' + swState.value); });

  readHash();
})();
