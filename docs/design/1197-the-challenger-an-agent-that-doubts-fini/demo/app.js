/* Challenger demo, option A: kanban board with a drawer. */
(function () {
  'use strict';
  var D = window.MIFAL_DATA;
  var kit = window.kit || {};
  var esc = function (s) { s = s == null ? '' : String(s); return typeof kit.esc === 'function' ? kit.esc(s) : s.replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); };

  var P = {
    mark: '<path d="M12 2.5 21.5 12 12 21.5 2.5 12z"/><path d="M9.8 9.6a2.3 2.3 0 0 1 4.4.9c0 1.6-2.2 2-2.2 3.3"/><path d="M12 16.6h.01"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>', check: '<path d="M20 6 9 17l-5-5"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-4"/>',
    flask: '<path d="M9 3h6M10 3v6L4.5 18.5A2 2 0 0 0 6.2 21.5h11.6a2 2 0 0 0 1.7-3L14 9V3"/><path d="M7 15h10"/>',
    chart: '<path d="M3 3v18h18"/><path d="M7 15v3M12 10v8M17 6v12"/>',
    alert: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', ext: '<path d="M14 4h6v6M10 14 20 4M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
    plus: '<path d="M12 5v14M5 12h14"/>', loader: '<path d="M12 3a9 9 0 1 0 9 9"/>', info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    brain: '<path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 1V5a3 3 0 0 0-3-1z"/><path d="M15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 1"/>',
    runs: '<path d="M4 6h16M4 12h10M4 18h7"/>', gear: '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M4.2 4.2l2.1 2.1M17.7 17.7l2.1 2.1M2 12h3M19 12h3M4.2 19.8l2.1-2.1M17.7 6.3l2.1-2.1"/>',
    user: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>', file: '<path d="M14 3H6a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8z"/><path d="M14 3v5h5"/>',
    ticket: '<path d="M3 8a2 2 0 0 0 0 4v4h18v-4a2 2 0 0 1 0-4V4H3z"/>', eye: '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    dollar: '<path d="M12 2v20M17 6H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>', lock: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>'
  };
  var KIT = { x: 'x', check: 'check', plus: 'plus', ext: 'external-link', alert: 'alert-triangle', clock: 'clock', undo: 'undo-2' };
  function ic(n, cls) {
    var s = '';
    try { if (KIT[n] && window.icons && icons.svg) s = icons.svg(KIT[n]) || ''; } catch (e) { s = ''; }
    if (typeof s === 'string' && s.indexOf('<svg') === 0) return s.replace('<svg', '<svg class="i ' + (cls || '') + '" aria-hidden="true"');
    return '<svg class="i ' + (cls || '') + '" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (P[n] || '') + '</svg>';
  }
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function day(iso) { var d = new Date(iso); return d.getUTCDate() + ' ' + MON[d.getUTCMonth()]; }
  function dt(iso) { var d = new Date(iso); return day(iso) + ', ' + String(d.getUTCHours()).padStart(2, '0') + ':' + String(d.getUTCMinutes()).padStart(2, '0'); }
  function money(n) { return '$' + Number(n).toFixed(2); }
  function daysSince(iso) { return Math.max(0, Math.round((Date.parse('2026-12-20T14:00:00Z') - Date.parse(iso)) / 864e5)); }
  var slug = function (s) { return String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''); };

  var TG = { brain: ['Brain', 'brain'], runs: ['Runs', 'runs'], setup: ['Setup', 'gear'], owner: ['You', 'user'] };
  var COLS = [['new', 'New', 'Not tested yet'], ['testing', 'Testing', 'Check running'], ['your_call', 'Your call', 'Proven, needs you'], ['applied', 'Applied', 'Following through'], ['closed', 'Closed', 'Last 30 days']];
  var OUT = { worked: 'Worked', did_not_work: 'Did not work', dismissed: 'Dismissed', not_proven: 'Not proven', undone: 'Undone' };

  /* ---------- screens and states ---------- */
  var SC = [
    ['challenger-page', 'Challenger page', ['just-turned-on-nothing-to-doubt', 'a-few-challenges', '40-challenges', 'filtered-by-target', 'budget-under-cap-near-cap-at-cap-with-pa', 'phone']],
    ['challenge-card', 'Challenge card', ['new', 'testing', 'your-call', 'applied-by-owner', 'done-by-challenger-with-undo', 'closed-worked-did-not-work-dismissed-not', 'about-the-owner']],
    ['challenge-detail', 'Challenge detail', ['fact-check-holds-flipped-error-running', 'ticket-draft-read-in-full-created-with-p', 'empty-dismiss-reason-refused', 'undone', 'applied-expected-effect-deadline-standin', 'phone']],
    ['rulings', 'Rulings', ['none-yet', 'list', 'pattern-raised-again-because-cases-doubl']],
    ['budget', 'Budget', ['under-cap', 'at-cap']],
    ['run-page-challenger-s-view-panel', 'Run page: Challenger\'s view', ['clean-pass', 'passed-with-rework', 'failed-with-class-and-first-cause-seen-n', 'after-a-look', 'run-from-before-the-feature', 'phone']],
    ['dashboard-challenger-section', 'Dashboard section', ['not-enough-data', 'one-repo', 'all-repos', 'phone']],
    ['daily-recap-and-stand-up-seat', 'Daily recap / stand-up', ['recap-line', 'no-line-when-nothing-to-say', 'stand-up-seat']],
    ['inbox', 'Inbox', ['your-call', 'owner-card', 'retired-note-notice']],
    ['challenge-this', 'Challenge this', ['button', 'dialog', 'new-card-made']],
    ['knowledge-page-additions', 'Knowledge additions', ['holds', 'flipped', 'none', 'retired-with-undo']],
    ['triage-bugs-found-after-merge', 'Triage after merge', ['guess-shown', 'confirmed', 'changed', 'not-a-regression']],
    ['settings-challenger-section', 'Settings', ['on', 'off']],
    ['errors-and-edges', 'Errors and edges', ['look-failed', 'cap-reached-during-a-look', 'fact-check-error-or-timeout', 'github-failed-on-ticket-create', 'undo-no-longer-possible-because-note-cha', 'challenges-dropped-for-missing-evidence']]
  ];
  var VAR = {
    'challenger-page/budget-under-cap-near-cap-at-cap-with-pa': ['at', 'near', 'under'],
    'challenge-detail/fact-check-holds-flipped-error-running': ['flipped', 'holds', 'error', 'running'],
    'challenge-detail/ticket-draft-read-in-full-created-with-p': ['read', 'created'],
    'challenge-detail/applied-expected-effect-deadline-standin': ['standing', 'ended']
  };
  var S = { screen: 'challenger-page', state: 'a-few-challenges', v: null, filter: 'all', col: 'your_call', drawer: null, ui: {} };
  var app = document.getElementById('app');

  function findCh(id) { return D.many.filter(function (c) { return c.id === id; })[0]; }
  function go(screen, state, v) { location.hash = 'screen=' + screen + '&state=' + state + (v ? '&v=' + v : ''); }
  function readHash() {
    var p = {}; location.hash.replace(/^#/, '').split('&').forEach(function (kv) { var a = kv.split('='); if (a[0]) p[a[0]] = decodeURIComponent(a[1] || ''); });
    var sc = SC.filter(function (s) { return s[0] === slug(p.screen || ''); })[0] || SC[0];
    var st = slug(p.state || ''); if (sc[2].indexOf(st) < 0) st = sc[0] === 'challenger-page' ? 'a-few-challenges' : sc[2][0];
    var vs = VAR[sc[0] + '/' + st];
    S.screen = sc[0]; S.state = st; S.v = vs ? (vs.indexOf(p.v) >= 0 ? p.v : vs[0]) : null;
    S.ui = {}; S.drawer = null; S.filter = 'all'; S.col = 'your_call';
    if (S.pendingQ) { S.ui.q = S.pendingQ; S.pendingQ = null; }
    render();
  }

  /* ---------- shared pieces ---------- */
  var NAV = [['Runs', 'run-page-challenger-s-view-panel', 'clean-pass'], ['Manager', 'triage-bugs-found-after-merge', 'guess-shown'], ['Ideas', null], ['Challenger', 'challenger-page', 'a-few-challenges'], ['Knowledge', 'knowledge-page-additions', 'holds'], ['Inbox', 'inbox', 'your-call'], ['Dashboard', 'dashboard-challenger-section', 'one-repo'], ['Daily', 'daily-recap-and-stand-up-seat', 'recap-line'], ['Settings', 'settings-challenger-section', 'on']];
  var SECTION = { 'challenger-page': 'Challenger', 'challenge-card': 'Challenger', 'challenge-detail': 'Challenger', rulings: 'Challenger', budget: 'Challenger', 'errors-and-edges': 'Challenger', 'run-page-challenger-s-view-panel': 'Runs', 'challenge-this': 'Runs', 'triage-bugs-found-after-merge': 'Manager', 'knowledge-page-additions': 'Knowledge', inbox: 'Inbox', 'dashboard-challenger-section': 'Dashboard', 'daily-recap-and-stand-up-seat': 'Daily', 'settings-challenger-section': 'Settings' };
  function topbar() {
    var cur = SECTION[S.screen];
    return '<header class="top" id="topbar"><span class="brand">mifal</span><span class="repo">' + esc(D.repo) + '</span><nav class="nav" aria-label="Main">' + NAV.map(function (n) {
      var href = n[1] ? '#screen=' + n[1] + '&state=' + n[2] : '#';
      return '<a href="' + href + '" id="nav-' + slug(n[0]) + '"' + (cur === n[0] ? ' aria-current="page"' : '') + '>' + (n[0] === 'Challenger' ? ic('mark') : '') + esc(n[0]) + (n[0] === 'Inbox' ? ' <span class="badge" aria-label="3 waiting">3</span>' : '') + '</a>';
    }).join('') + '</nav></header>';
  }
  function frame(inner, phone) {
    var body = topbar() + inner;
    return phone ? '<div class="phone-wrap"><div class="phone" id="phone-frame"><div class="phone-scroll">' + body + '</div></div></div>' : body;
  }
  function tgt(c) { var t = TG[c.target]; return '<span class="tgt">' + ic(t[1]) + t[0] + '</span>'; }
  function ev(c) {
    var f = c.fact_check;
    if (c.evidence.level === 'fact_check' && f) {
      var m = { holds: ['ev-holds', 'check', 'Fact check · holds'], flipped: ['ev-flipped', 'x', 'Fact check · flipped'], error: ['ev-error', 'alert', 'Fact check · error'], running: ['ev-running', 'loader', 'Fact check · running'] }[f.state];
      return '<span class="ev ' + m[0] + '" title="Evidence: a fact check script">' + ic(m[1]) + m[2] + '</span>';
    }
    return '<span class="ev ev-data" title="Evidence: numbers from runs">' + ic('chart') + 'Data' + (c.evidence.n ? ' · n=' + c.evidence.n : '') + '</span>';
  }
  function cost(c) {
    if (!c.cost) return '<span class="cost cost-none">cost not known yet</span>';
    var v = money(c.cost.usd_week).replace('.00', '');
    return c.cost.basis === 'measured' ? '<span class="cost cost-m" title="Cost today, measured from runs">' + v + '/wk</span>' : '<span class="cost cost-e" title="Cost today, estimated: not measured, never added to measured">≈' + v + '/wk est.</span>';
  }
  function outcome(o) { return '<span class="out out-' + o + '">' + (o === 'worked' ? ic('check') : o === 'did_not_work' ? ic('x') : '') + OUT[o] + '</span>'; }

  function card(c, o) {
    o = o || {};
    var foot = '';
    if (c.column === 'your_call') foot = ic('clock') + '<span class="grow">Waiting ' + (function (d) { return d === 1 ? '1 day' : d + ' days'; })(daysSince(c.waiting_since || c.opened_at)) + ' for you</span>';
    else if (c.column === 'applied' && c.done_by === 'challenger') foot = ic('mark') + '<span class="grow">Done by Challenger · Undo until ' + day(c.undo_until) + '</span><button class="btn btn-sm" data-action="undo" data-id="' + c.id + '">' + ic('undo') + 'Undo</button>';
    else if (c.column === 'applied') foot = ic('user') + '<span class="grow">Applied by you' + (c.proposal.ticket ? ' · ' + c.proposal.ticket : '') + (c.follow ? ' · judged ' + day(c.follow.deadline) : '') + '</span>';
    else if (c.column === 'closed') foot = outcome(S.ui.undone && S.ui.undone[c.id] ? 'undone' : c.outcome) + (c.closed_at ? '<span class="grow" style="text-align:right">' + day(c.closed_at) + '</span>' : '');
    else if (c.column === 'testing') foot = ic('flask') + '<span class="grow">' + (c.fact_check ? 'Fact check ran ' + (c.fact_check.last_run_at ? dt(c.fact_check.last_run_at) : '') : 'Pulling data') + '</span>';
    else foot = '<span class="grow">Opened ' + day(c.opened_at) + '</span>';
    if (o.error) foot = '<span class="err grow">' + ic('alert') + esc(o.error) + '</span><button class="btn btn-sm" data-action="toast" data-msg="Look queued again ($1 at most)">Retry</button>';
    var owner = c.target === 'owner' ? '<div class="cases" aria-label="Cases">' + c.cases.map(function (k) { return '<span class="case">' + esc(k.ticket) + '</span>'; }).join('') + '<span class="small muted">' + c.cases.length + ' cases in 30 days</span></div>' : '';
    return '<article class="card' + (c.target === 'owner' ? ' owner' : '') + (S.drawer === c.id || o.sel ? ' sel' : '') + (o.made ? ' new-made' : '') + '" id="card-' + c.id + '" data-action="open" data-id="' + c.id + '" tabindex="0" role="button" aria-label="Open challenge: ' + esc(c.title) + '">' +
      '<div class="card-top">' + tgt(c) + (c.target === 'owner' ? '<span>· about you</span>' : '') + '<span class="cid">' + c.id + '</span></div>' +
      '<h3 class="card-q">' + esc(c.title) + '</h3>' + owner + '<p class="card-prop">' + esc(c.proposal.summary) + '</p>' +
      '<div class="card-meta">' + ev(c) + cost(c) + '</div><div class="card-foot">' + foot + '</div></article>';
  }

  function meter(kind) {
    var b = D.budget, sp = b.spent[kind], pc = Math.min(100, sp / b.cap * 100);
    return '<a class="meter ' + kind + '" id="budget-meter" href="#screen=budget&state=' + (kind === 'at' ? 'at-cap' : 'under-cap') + '" aria-label="Weekly budget: ' + money(sp) + ' of $' + b.cap + '">' +
      '<span class="meter-row"><span>This week</span><span><b>' + money(sp) + '</b> <span class="muted">of $' + b.cap + '</span></span></span>' +
      '<span class="bar"><i style="width:' + pc + '%"></i></span>' +
      '<span class="meter-row muted"><span>' + (kind === 'at' ? 'Paid work stopped' : kind === 'near' ? money(b.cap - sp) + ' left · near the cap' : money(b.cap - sp) + ' left') + '</span><span>Resets ' + b.resets + '</span></span></a>';
  }
  function header(o) {
    var tab = o.tab || 'board';
    return '<div class="ph"><div class="ph-title"><span class="mark">' + ic('mark') + '</span><div><h1>Challenger</h1><p class="ph-sub">Doubts finished work in ' + esc(D.repo) + ' and shows what should change. It never touches a run in flight.</p></div></div>' + meter(o.budget || 'under') +
      '<nav class="ptabs" aria-label="Challenger">' + [['board', 'Board', 'challenger-page', 'a-few-challenges'], ['rulings', 'Rulings', 'rulings', 'list'], ['budget', 'Budget', 'budget', 'under-cap']].map(function (t) {
        return '<a href="#screen=' + t[2] + '&state=' + t[3] + '" id="tab-' + t[0] + '"' + (tab === t[0] ? ' aria-current="page"' : '') + '>' + t[1] + '</a>';
      }).join('') + '</nav></div>';
  }
  function numbers(list) {
    var open = list.filter(function (c) { return c.column !== 'closed'; }).length, wait = list.filter(function (c) { return c.column === 'your_call'; }).length;
    var proven = list.filter(function (c) { return c.column === 'applied' || c.column === 'your_call' || c.outcome === 'worked'; }).length;
    return '<div class="numbers" id="numbers"><span><b>' + open + '</b>open</span><span><b>' + wait + '</b>waiting for you</span><span><b>' + proven + '</b>proven this month</span></div>';
  }
  function filters(list) {
    var f = S.filter;
    var n = function (t) { return list.filter(function (c) { return t === 'all' || c.target === t; }).length; };
    return '<div class="filters" role="group" aria-label="Filter by target" id="filters">' + [['all', 'All'], ['brain', 'Brain'], ['runs', 'Runs'], ['setup', 'Setup'], ['owner', 'You']].map(function (t) {
      return '<button class="chip" id="filter-' + t[0] + '" data-action="filter" data-f="' + t[0] + '" aria-pressed="' + (f === t[0]) + '">' + (t[0] !== 'all' ? ic(TG[t[0]][1]) : '') + t[1] + ' <span class="n">' + n(t[0]) + '</span></button>';
    }).join('') + '<span class="sep"></span><button class="btn btn-sm" id="challenge-this-btn" data-action="dialog">' + ic('plus') + 'Challenge this…</button></div>';
  }
  function board(list, o) {
    o = o || {};
    var shown = list.filter(function (c) { return S.filter === 'all' || c.target === S.filter; });
    var by = {}; COLS.forEach(function (k) { by[k[0]] = shown.filter(function (c) { return c.column === k[0]; }).sort(function (a, b) { return (b.cost ? b.cost.usd_week : 0) - (a.cost ? a.cost.usd_week : 0); }); });
    var tabs = '<div class="coltabs" role="tablist" aria-label="Columns">' + COLS.map(function (k) { return '<button role="tab" id="coltab-' + k[0] + '" data-action="col" data-c="' + k[0] + '" aria-selected="' + (S.col === k[0]) + '">' + k[1] + ' <span class="muted">' + by[k[0]].length + '</span></button>'; }).join('') + '</div>';
    return tabs + '<div class="board" id="board" data-active="' + S.col + '">' + COLS.map(function (k) {
      var cs = by[k[0]], lim = k[0] === 'closed' ? 6 : 99, extra = cs.length - lim;
      return '<section class="col' + (o.hl === k[0] ? ' hl' : '') + '" data-col="' + k[0] + '" id="col-' + k[0] + '" aria-labelledby="colh-' + k[0] + '"><header class="col-h"><h2 id="colh-' + k[0] + '">' + k[1] + '</h2><span class="count">' + cs.length + '</span><span class="hint">' + k[2] + '</span></header>' +
        (cs.length ? cs.slice(0, lim).map(function (c) { return card(c, { error: o.errors && o.errors[c.id], made: o.made === c.id }); }).join('') : '<p class="col-empty">' + (o.empty || 'Nothing here') + '</p>') +
        (extra > 0 ? '<button class="btn btn-ghost btn-sm more">Show ' + extra + ' more</button>' : '') + '</section>';
    }).join('') + '</div>';
  }
  function boardPage(list, o) {
    o = o || {};
    return '<main class="page" id="challenger-main">' + header({ budget: o.budget }) + (o.notice || '') + numbers(list) + filters(list) + board(list, o) + '</main>';
  }

  /* ---------- drawer (challenge detail) ---------- */
  function factBox(c, st) {
    var f = c.fact_check; if (!f) return '';
    st = st || f.state;
    var head = { holds: ['holds', 'check', 'Holds: the claim is still true'], flipped: ['flipped', 'x', 'Flipped: the claim is no longer true'], error: ['', 'alert', 'Error: the check could not answer'], running: ['', 'loader', 'Running now'] }[st];
    var last = st === 'running' ? '<span class="muted">waiting for the script…</span>' : st === 'error' ? '<span class="err">' + esc(f.error || 'Timed out after 60 s.') + '</span>' : esc(st === 'holds' && c.fact_check.state !== 'holds' ? f.expected + ' (exit 0)' : f.last_result);
    return '<section class="sec" id="fact-check"><h3>' + ic('flask') + 'Fact check</h3><div class="box ' + head[0] + '"><strong style="display:flex;gap:6px;align-items:center">' + ic(head[1], st === 'running' ? 'spin' : '') + head[2] + '</strong>' +
      '<div class="code">' + esc(f.script) + '</div><dl class="kv"><dt>Expected</dt><dd>' + esc(f.expected) + '</dd><dt>Last result</dt><dd class="mono">' + last + '</dd><dt>Ran</dt><dd>' + (f.last_run_at ? dt(f.last_run_at) : '—') + (st === 'error' ? ' · exit —' : f.duration_ms ? ' · ' + (f.duration_ms / 1000).toFixed(1) + ' s' : '') + '</dd></dl>' +
      '<div class="row-actions"><button class="btn btn-sm" data-action="toast" data-msg="Fact check queued (free, no model)"' + (st === 'running' ? ' disabled' : '') + '>Run again · free</button>' + (st === 'flipped' ? '<span class="small muted">The Challenger may retire this note alone and will report it with Undo.</span>' : '') + '</div></div></section>';
  }
  function proposal(c, o) {
    var p = c.proposal, h = '<section class="sec" id="proposal"><h3>' + ic('ticket') + 'Proposal</h3>';
    if (p.kind === 'ticket' && p.draft) {
      var read = o.read || S.ui.read, prog = o.created || S.ui.created;
      h += '<div class="draft" id="ticket-draft"><div class="draft-h">' + ic('file') + esc(p.draft.title) + '</div><div class="draft-b' + (read ? ' full' : '') + '" id="draft-body">' + esc(p.draft.body) + '</div><div class="draft-f">' +
        (read ? ic('check') + '<span class="grow">Read in full</span>' : '<span class="grow muted">Read the whole draft before you create it.</span><button class="btn btn-sm" data-action="read">Read in full</button>') + '</div></div>';
      if (prog) {
        var steps = [['Draft saved with ch-' + c.id.slice(3), 1], ['Creating the issue on GitHub', prog >= 2 ? 1 : 0], ['#1203 created and linked to ' + c.id, prog >= 3 ? 1 : 0], ['Follow-through starts when it merges', prog >= 3 ? 1 : 0]];
        if (o.ghFail) steps = [['Draft saved', 1], ['GitHub answered 502 Bad Gateway', -1], ['Not linked yet', 0]];
        h += '<ul class="steps" id="create-progress" aria-live="polite">' + steps.map(function (s) { return '<li class="' + (s[1] === 1 ? 'ok' : s[1] === -1 ? 'bad' : 'wait') + '">' + ic(s[1] === 1 ? 'check' : s[1] === -1 ? 'x' : 'clock') + '<span style="color:var(--foreground)">' + esc(s[0]) + '</span></li>'; }).join('') + '</ul>';
        if (o.ghFail) h += '<div class="notice warn">' + ic('alert') + '<div class="grow">GitHub failed: the ticket was not created. Your draft is kept as it is. <div class="row-actions" style="margin-top:8px"><button class="btn btn-sm btn-primary" data-action="toast" data-msg="Trying GitHub again">Try again</button><button class="btn btn-sm" data-action="toast" data-msg="Draft copied">Copy draft</button></div></div></div>';
      }
    } else if (p.kind === 'setting') {
      h += '<div class="box"><dl class="kv"><dt>Setting</dt><dd class="mono">' + esc(p.setting.name) + '</dd><dt>Now</dt><dd>' + esc(p.setting.from) + '</dd><dt>Proposed</dt><dd class="mono">' + esc(p.setting.to) + '</dd></dl></div>' +
        '<div class="trade" aria-label="The trade"><div><h4>You get</h4>' + esc(p.trade.gain) + '</div><div><h4>You give up</h4>' + esc(p.trade.loss) + '</div></div><p class="small muted">A setup change: you decide each time.</p>';
    } else if (p.kind === 'owner') {
      h += '<div class="box"><p>' + esc(p.summary) + '</p><ul class="facts">' + c.cases.map(function (k) { return '<li><span class="mono">' + esc(k.ticket) + '</span> · ' + day(k.date) + ' · ' + esc(k.note) + '</li>'; }).join('') + '</ul><p class="small muted">If you dismiss, your reason is kept as a ruling and this is not raised again unless the facts change a lot.</p></div>';
    } else {
      h += '<div class="box"><p>' + esc(p.summary) + '</p>' + (p.note ? '<p class="small muted mono">' + esc(p.note) + '</p>' : '') + '</div>';
    }
    return h + '</section>';
  }
  function follow(c, ended) {
    var f = c.follow || D.challenges[11].follow;
    return '<section class="sec" id="follow-through"><h3>' + ic('chart') + 'Follow-through</h3><div class="box"><dl class="kv"><dt>Expected</dt><dd>' + esc(f.expected) + '</dd><dt>Deadline</dt><dd>' + day(f.deadline) + ' 2027</dd><dt>Standing</dt><dd><div class="prog"><span>' + esc(ended ? '2 a week, from 41 runs (measured)' : f.standing) + '</span><span class="bar"><i style="width:' + (ended ? 100 : f.progress * 100) + '%"></i></span></div></dd><dt>End result</dt><dd>' +
      (ended ? outcome('worked') + ' Down to 2 a week. Saves <span class="cost cost-m">$12/wk</span> measured.' : '<span class="muted">Not yet: judged on ' + day(f.deadline) + '.</span>') + '</dd></dl></div></section>';
  }
  function drawer(c, o) {
    o = o || {};
    var undone = o.undone || (S.ui.undone && S.ui.undone[c.id]);
    var accepted = S.ui.accepted === c.id;
    var status = undone ? outcome('undone') : c.column === 'closed' ? outcome(c.outcome) : '<span>' + COLS.filter(function (k) { return k[0] === c.column; })[0][1] + '</span>';
    var banners = '';
    if (undone) banners += '<div class="notice info" id="undone-banner">' + ic('undo') + '<div class="grow"><strong>Undone 20 Dec, 14:02.</strong> The note is back in the brain and goes into prompts again from the next run. The challenge moved to Closed.</div></div>';
    if (o.capHit) banners += '<div class="notice warn" id="cap-hit">' + ic('dollar') + '<div class="grow"><strong>Cap reached during the look.</strong> It stopped at $25.00 with $0.41 of this look spent; the notes so far are kept. Paid work starts again ' + D.budget.resets + '. Fact checks and Undo still work.</div></div>';
    if (o.lookFailed) banners += '<div class="notice warn" id="look-failed">' + ic('alert') + '<div class="grow"><strong>The look failed.</strong> The model timed out after 240 s; $0.31 spent. Nothing changed. <div class="row-actions" style="margin-top:8px"><button class="btn btn-sm" data-action="toast" data-msg="Look queued again ($1 at most)">Try the look again</button></div></div></div>';
    if (accepted) banners += '<div class="notice info">' + ic('check') + '<div class="grow">Accepted. ' + (c.proposal.kind === 'setting' ? 'The setting is changed; follow-through starts now.' : 'Moved to Applied.') + ' <button class="btn btn-ghost btn-sm" data-action="unaccept">Undo</button></div></div>';
    var dz = S.ui.dismiss || o.dismissErr;
    var dismissForm = dz ? '<section class="dismiss" id="dismiss-form"><label class="f" for="dismiss-reason">Why dismiss? <span class="muted small" style="font-weight:400">Required. ' + (c.target === 'owner' ? 'Kept as a ruling.' : 'The Challenger learns from it.') + '</span></label><textarea id="dismiss-reason" placeholder="e.g. The extra plan round is worth it: it catches…"' + ((o.dismissErr || S.ui.dismissErr) ? ' aria-invalid="true" aria-describedby="dismiss-err"' : '') + '>' + esc(S.ui.reason || '') + '</textarea>' +
      ((o.dismissErr || S.ui.dismissErr) ? '<p class="err" id="dismiss-err" role="alert">' + ic('alert') + 'Write a reason. A dismissal without one teaches the Challenger nothing.</p>' : '') +
      '<div class="row-actions"><button class="btn btn-primary btn-sm" data-action="dismiss-submit" data-id="' + c.id + '">Dismiss</button><button class="btn btn-sm" data-action="dismiss-cancel">Cancel</button></div></section>' : '';
    var acts = '';
    if (undone || c.column === 'closed') acts = '<span class="grow small muted">Closed ' + (c.closed_at ? day(c.closed_at) : '20 Dec') + '</span>';
    else if (c.column === 'applied' && c.done_by === 'challenger') acts = o.noUndo ? '<button class="btn" disabled aria-describedby="no-undo">' + ic('undo') + 'Undo</button><span class="grow"></span>' : '<button class="btn btn-primary" id="undo-btn" data-action="undo" data-id="' + c.id + '">' + ic('undo') + 'Undo</button><span class="grow small muted">until ' + day(c.undo_until) + '</span>';
    else if (c.column === 'applied') acts = '<span class="grow small muted">Applied ' + (c.applied_at ? day(c.applied_at) : '') + ' by you</span>';
    else {
      var acc = c.proposal.kind === 'ticket' ? (S.ui.created || o.created ? '' : '<button class="btn btn-primary" id="create-ticket" data-action="create" ' + ((S.ui.read || o.read) ? '' : 'disabled title="Read the draft in full first"') + '>' + ic('ticket') + 'Create ticket</button>') : '<button class="btn btn-primary" id="accept-btn" data-action="accept" data-id="' + c.id + '">' + ic('check') + (c.proposal.kind === 'setting' ? 'Apply setting' : 'Accept') + '</button>';
      acts = (c.column === 'your_call' ? acc : '') + '<button class="btn" id="dismiss-btn" data-action="dismiss-open">Dismiss…</button><button class="btn btn-ghost" id="look-closer" data-action="toast" data-msg="Look queued: $1 at most, ' + money(D.budget.cap - D.budget.spent.under) + ' left this week">' + ic('eye') + 'Look closer</button>';
    }
    return '<div class="scrim" data-action="close"></div><aside class="drawer" id="drawer" role="dialog" aria-modal="true" aria-labelledby="dr-title">' +
      '<header class="dr-h"><div class="dr-top">' + tgt(c) + '<span class="mono">' + c.id + '</span><span>·</span>' + status + '<span class="grow"></span><button class="btn btn-ghost icon-btn" id="drawer-close" data-action="close" aria-label="Close">' + ic('x') + '</button></div>' +
      '<h2 id="dr-title">' + esc(c.title) + '</h2><div class="card-meta">' + ev(o.fcState ? Object.assign({}, c, { fact_check: Object.assign({}, c.fact_check, { state: o.fcState }) }) : c) + cost(c) + '<span class="small muted">Opened ' + day(c.opened_at) + '</span></div></header>' +
      '<div class="dr-body">' + banners + '<section class="sec" id="facts"><h3>' + ic('chart') + 'Evidence</h3><ul class="facts">' + c.facts.map(function (f) { return '<li>' + esc(f) + '</li>'; }).join('') + '</ul>' +
      (c.evidence.source ? '<p class="small muted">From ' + esc(c.evidence.source) + '</p>' : '') + (c.links.length ? '<div class="links">' + c.links.map(function (l) { return '<a class="lnk" href="#">' + ic(l.kind === 'note' ? 'brain' : l.kind === 'pr' || l.kind === 'ticket' ? 'ext' : 'runs') + esc(l.label) + '</a>'; }).join('') + '</div>' : '<p class="small muted">No links: this came from one run.</p>') + '</section>' +
      factBox(c, o.fcState) + proposal(c, o) + '<section class="ugly" id="ugly-line"><h3>The ugly line</h3><p>' + esc(c.ugly) + '</p></section>' +
      ((c.column === 'applied' || o.applied) && !undone ? follow(c, o.ended) : '') +
      (o.noUndo ? '<div class="notice warn" id="no-undo">' + ic('lock') + '<div class="grow"><strong>Undo is no longer possible.</strong> The note was changed on 19 Dec by the librarian (merged brain diff), so putting the old text back would erase that change. <div class="row-actions" style="margin-top:8px"><button class="btn btn-sm">Show the old text</button><button class="btn btn-sm">Open the note</button></div></div></div>' : '') +
      dismissForm + '</div><footer class="dr-f">' + acts + '</footer></aside>';
  }

  /* ---------- views ---------- */
  var few = D.challenges;
  function V_page(st) {
    if (st === 'just-turned-on-nothing-to-doubt') {
      return '<main class="page">' + header({}) + numbers([]) + '<div class="notice info" id="just-on">' + ic('mark') + '<div class="grow"><strong>The Challenger is on.</strong> It looks at each run after it ends and turns doubts into challenges here. Scorecards for the 919 past runs are ready; nothing there is worth doubting yet.</div></div>' + filters([]) + board([], { empty: 'Nothing to doubt yet' }) + '</main>';
    }
    if (st === '40-challenges') return boardPage(D.many, {});
    if (st === 'filtered-by-target') { S.filter = S.ui.f || 'brain'; return boardPage(few, {}); }
    if (st === 'budget-under-cap-near-cap-at-cap-with-pa') {
      var n = S.v === 'at' ? '<div class="notice warn" id="cap-notice">' + ic('dollar') + '<div class="grow"><strong>At the weekly cap of $25.</strong> Paid work (looks, writing fact checks, note rewrites) stopped until ' + D.budget.resets + '. Free work goes on: scorecards, fact check runs and Undo. <a href="#screen=settings-challenger-section&state=on">The cap is a setting</a>; the Challenger never changes it.</div></div>' :
        S.v === 'near' ? '<div class="notice" id="cap-notice">' + ic('dollar') + '<div class="grow">' + money(25 - 22.1) + ' left this week: about 2 more looks. New doubts wait in New until the week resets.</div></div>' : '';
      return boardPage(few, { budget: S.v, notice: n });
    }
    return boardPage(few, {});
  }
  function V_card(st) {
    var map = { 'new': 'new', testing: 'testing', 'your-call': 'your_call', 'applied-by-owner': 'applied', 'done-by-challenger-with-undo': 'applied', 'closed-worked-did-not-work-dismissed-not': 'closed', 'about-the-owner': 'your_call' };
    var col = map[st]; S.col = S.ui.col || col;
    if (st === 'about-the-owner') S.filter = S.ui.f || 'owner';
    var sel = { 'applied-by-owner': 'ch-0137', 'done-by-challenger-with-undo': 'ch-0139', 'about-the-owner': 'ch-0141' }[st];
    return '<main class="page">' + header({}) + numbers(few) + filters(few) + board(few, { hl: col }).replace(sel ? 'id="card-' + sel + '"' : '§', 'id="card-' + sel + '" data-focus="1"') + '</main>';
  }
  function V_detail(st) {
    var o = {}, id = 'ch-0145';
    if (st === 'fact-check-holds-flipped-error-running') { id = { flipped: 'ch-0146', holds: 'ch-0144', error: 'ch-0142', running: 'ch-0148' }[S.v]; }
    if (st === 'ticket-draft-read-in-full-created-with-p') { o.read = true; if (S.v === 'created') o.created = 3; }
    if (st === 'empty-dismiss-reason-refused') { id = 'ch-0143'; o.dismissErr = !S.ui.cancelled; }
    if (st === 'undone') { id = 'ch-0139'; o.undone = true; }
    if (st === 'applied-expected-effect-deadline-standin') { id = 'ch-0137'; o.ended = S.v === 'ended'; }
    if (st === 'phone') { id = 'ch-0143'; }
    S.drawer = S.drawer || id;
    var c = findCh(S.drawer);
    if (S.drawer !== id) o = {};
    return { body: boardPage(few, {}), drawer: drawer(c, o), phone: st === 'phone' };
  }
  function V_rulings(st) {
    var list = st === 'none-yet' ? [] : D.rulings.filter(function (r) { return !(S.ui.revoked || {})[r.id]; });
    var inner = list.length ? '<ul class="list" id="rulings-list">' + list.map(function (r) {
      var again = r.raised_again && st === 'pattern-raised-again-because-cases-doubl';
      return '<li class="item' + (again ? ' focus' : '') + '" id="ruling-' + r.id + '"><div class="item-h"><span class="mono">' + r.id + '</span><span>· from ' + r.from + '</span><span>· kept ' + day(r.kept_at) + '</span><span class="grow"></span><span>' + r.cases_then + ' cases then · ' + r.cases_now + ' now</span></div><h3>' + esc(r.pattern) + '</h3><p>“' + esc(r.reason) + '”</p>' +
        (again ? '<div class="notice warn" style="margin:0">' + ic('alert') + '<div class="grow"><strong>Raised again: the cases more than doubled, from ' + r.cases_then + ' to ' + r.cases_now + ' in 30 days.</strong> Your ruling still holds until you answer. This is the only reason a ruling comes back.</div></div><div class="row-actions"><button class="btn btn-sm btn-primary" data-action="toast" data-msg="Ruling kept; not raised again unless the cases double again">Keep the ruling</button><button class="btn btn-sm" data-action="goto" data-s="challenge-card" data-t="about-the-owner">Look at the 7 cases</button><button class="btn btn-sm btn-ghost btn-danger" data-action="revoke" data-id="' + r.id + '">Revoke</button></div>' :
          '<div class="row-actions"><button class="btn btn-sm btn-ghost btn-danger" data-action="revoke" data-id="' + r.id + '">Revoke</button></div>') + '</li>';
    }).join('') + '</ul>' : '<div class="empty" id="rulings-empty"><span class="mark">' + ic('mark') + '</span><h2>No rulings yet</h2><p>When you dismiss a card about your own decisions, your reason is kept here as a ruling. The Challenger does not raise that pattern again unless its cases double.</p></div>';
    return '<main class="page page-narrow">' + header({ tab: 'rulings' }) + '<p class="small muted" style="margin:14px 0">Your reasons for dismissing owner cards. Revoke one and the pattern can be raised again.</p>' + inner + '</main>';
  }
  function V_budget(st) {
    var at = st === 'at-cap', b = D.budget, sp = at ? 25 : 11.4, max = Math.max.apply(null, b.by_kind.map(function (k) { return k.usd; }));
    var kinds = '<table class="tbl"><thead><tr><th>Kind</th><th class="num">Count</th><th style="width:40%">Share</th><th class="num">Spent</th></tr></thead><tbody>' + b.by_kind.map(function (k) {
      var u = at && k.paid ? k.usd * 25 / 10.9 : k.usd;
      return '<tr><td>' + esc(k.kind) + (k.paid ? '' : ' <span class="small muted">free</span>') + '</td><td class="num">' + k.count + '</td><td><span class="bar"><i style="width:' + (u / (at ? max * 25 / 10.9 : max) * 100) + '%"></i></span></td><td class="num">' + money(u) + '</td></tr>';
    }).join('') + '</tbody></table>';
    var bych = '<table class="tbl"><thead><tr><th>Challenge</th><th class="num">Spent</th></tr></thead><tbody>' + b.by_challenge.map(function (r) { var c = findCh(r.id); return '<tr><td>' + (c ? '<a href="#" data-action="open-detail" data-id="' + r.id + '">' + r.id + '</a> <span class="muted small">' + esc(c.title.slice(0, 60)) + (c.title.length > 60 ? '…' : '') + '</span>' : esc(r.id)) + '</td><td class="num">' + money(at ? r.usd * 25 / 11.4 : r.usd) + '</td></tr>'; }).join('') + '</tbody></table>';
    var ledger = '<div class="tbl-wrap"><table class="tbl"><thead><tr><th>When</th><th>What</th><th>Challenge</th><th class="hide-narrow">Model</th><th class="num">Cost</th></tr></thead><tbody>' +
      (at ? '<tr><td>' + dt('2026-12-20T14:06:00Z') + '</td><td><span class="err">' + ic('alert') + 'Look stopped at cap</span></td><td>ch-0152</td><td class="hide-narrow">Sonnet 5.5</td><td class="num">$0.41</td></tr>' : '') +
      b.ledger.map(function (l) { return '<tr><td>' + dt(l.at) + '</td><td>' + esc(l.kind) + '</td><td class="mono">' + esc(l.ch) + '</td><td class="hide-narrow">' + esc(l.model) + '</td><td class="num">' + money(l.usd) + '</td></tr>'; }).join('') + '</tbody></table></div>';
    var past = '<svg class="chart" viewBox="0 0 400 140" role="img" aria-label="Spend in past weeks against the $25 cap"><line class="grid" x1="0" x2="400" y1="20" y2="20" stroke-dasharray="4 4"/><text class="lbl" x="398" y="14" text-anchor="end">cap $25</text>' + b.past.map(function (w, i) {
      var u = w.usd == null ? sp : w.usd, h = u / 25 * 100, x = 20 + i * 95;
      return '<rect x="' + x + '" y="' + (120 - h) + '" width="56" height="' + h + '" rx="4" style="fill:' + (w.hit || (w.usd == null && at) ? 'var(--destructive)' : 'var(--primary)') + ';opacity:' + (w.usd == null ? 1 : .7) + '"/><text class="lbl" x="' + (x + 28) + '" y="136" text-anchor="middle">' + w.week + (w.usd == null ? ' (now)' : '') + '</text><text class="lbl" x="' + (x + 28) + '" y="' + (114 - h) + '" text-anchor="middle">' + money(u) + '</text>';
    }).join('') + '</svg><p class="small muted">Week of 7 Dec hit the cap on Fri 11 Dec; paid work waited until Monday.</p>';
    return '<main class="page">' + header({ tab: 'budget', budget: at ? 'at' : 'under' }) + '<div style="height:16px"></div>' +
      (at ? '<div class="notice warn" id="cap-notice">' + ic('dollar') + '<div class="grow"><strong>At the cap: $25.00 of $25.</strong> Paid work stopped until ' + b.resets + '. Free work goes on. A look costs at most $1, so the cap is never passed by more than the look in progress, which stops.</div></div>' : '') +
      '<div class="grid2"><div style="display:grid;gap:20px"><section class="panel" id="by-kind"><div class="panel-h"><h2 class="grow">By kind</h2><span class="muted small">' + money(sp) + ' this week</span></div><div class="panel-b">' + kinds + '</div></section>' +
      '<section class="panel" id="ledger"><div class="panel-h"><h2 class="grow">Ledger</h2><span class="muted small">Mon 14 – Sun 20 Dec</span></div><div class="panel-b">' + ledger + '</div></section></div>' +
      '<div style="display:grid;gap:20px"><section class="panel" id="by-challenge"><div class="panel-h"><h2 class="grow">By challenge</h2></div><div class="panel-b">' + bych + '</div></section><section class="panel" id="past-weeks"><div class="panel-h"><h2 class="grow">Past weeks</h2></div><div class="panel-b">' + past + '</div></section></div></div></main>';
  }

  function runShell(inner, o) {
    o = o || {};
    var sc = o.sc;
    return '<main class="page"><p class="small muted"><a href="#">Runs</a> / ' + esc(sc.run) + '</p><div class="ph" style="margin:6px 0 16px"><div><h1>' + esc(sc.title) + '</h1><p class="ph-sub">' + esc(sc.ticket) + ' · run 1 · finished ' + (sc.finished_at ? dt(sc.finished_at) : '18 Nov') + ' · <span class="pill ' + (sc.status === 'failed' ? 'pill-bad' : 'pill-ok') + '">' + sc.status + '</span></p></div>' +
      '<div class="row-actions">' + (o.btnFocus ? '' : '') + '<button class="btn' + (o.btnFocus ? ' btn-primary' : '') + '" id="challenge-run" data-action="dialog">' + ic('mark') + 'Challenge this</button><button class="btn">Open PR</button></div></div>' +
      '<div class="grid2"><section class="panel" id="run-steps"><div class="panel-h"><h2 class="grow">Steps</h2></div><div class="panel-b"><ol class="timeline">' +
      [['Plan', '1 round', ''], ['Code', sc.code_rounds + ' rounds', sc.failed_checks ? 'bad' : ''], ['Checks', sc.failed_checks + ' failed', sc.failed_checks ? 'bad' : ''], ['Review', sc.review_rounds + ' rounds', ''], ['Merge', sc.status === 'failed' ? 'not reached' : 'merged', sc.status === 'failed' ? 'mute' : '']].map(function (s) { return '<li><span class="dot ' + s[2] + '"></span>' + s[0] + '<span class="t">' + s[1] + '</span></li>'; }).join('') + '</ol></div></section>' + inner + '</div></main>';
  }
  function scorecard(sc, kind, extra) {
    var tot = sc.by_role.reduce(function (a, r) { return a + r[1]; }, 0), cols = ['var(--primary)', 'var(--foreground)', 'var(--muted-foreground)', 'var(--destructive)'];
    var verdict = kind === 'clean' ? '<span class="pill pill-ok">' + ic('check') + 'Clean pass</span>' : kind === 'rework' ? '<span class="pill pill-warn">Passed with rework</span><span class="small muted">' + sc.rework_share + '% of the cost was rework</span>' : '<span class="pill pill-bad">' + ic('x') + 'Failed</span><span class="mono small">' + esc(sc.fail_class) + '</span>';
    return '<section class="panel" id="challenger-view" aria-labelledby="cv-title"><div class="panel-h"><span class="mark mark-sm">' + ic('mark') + '</span><h2 class="grow" id="cv-title" style="font-size:15px">Challenger\'s view</h2><span class="small muted">Scorecard · no model · $0.00</span></div><div class="panel-b"><div class="verdict">' + verdict + '</div>' +
      (kind === 'failed' ? '<div class="box"><dl class="kv"><dt>Class</dt><dd class="mono">' + esc(sc.fail_class) + '</dd><dt>First cause</dt><dd class="mono wrap-any">' + esc(sc.first_cause) + '</dd><dt>Seen before</dt><dd><strong>' + sc.seen_before.length + ' times</strong> in 30 days<div class="links" style="margin-top:6px">' + sc.seen_before.map(function (s) { return '<a class="lnk" href="#">' + s.run + ' · ' + s.date + '</a>'; }).join('') + '</div></dd></dl></div>' : '') +
      (kind === 'rework' ? '<div class="box"><dl class="kv"><dt>Rework started</dt><dd>' + esc(sc.rework_start) + '</dd></dl></div>' : '') +
      '<div class="stats">' + [['Plan rounds', sc.plan_rounds], ['Questions', sc.questions, sc.questions_by], ['Code rounds', sc.code_rounds], ['Failed checks', sc.failed_checks], ['Review rounds', sc.review_rounds], ['Serious findings', sc.serious, sc.serious_outcomes], ['Who helped', sc.helped], ['Rework share', sc.rework_share + '%']].map(function (s) {
        return '<div class="stat"><span class="k">' + s[0] + '</span><span class="v"' + (typeof s[1] === 'string' ? ' style="font-size:14px;font-weight:500"' : '') + '>' + esc(s[1]) + '</span>' + (s[2] && s[2] !== '—' ? '<span class="d">' + esc(s[2]) + '</span>' : '') + '</div>';
      }).join('') + '</div><div class="prog"><div class="meter-row"><span class="small">Cost by role</span><b>' + money(sc.cost) + '</b></div><div class="rolebar">' + sc.by_role.map(function (r, i) { return '<i style="width:' + (r[1] / tot * 100) + '%;background:' + cols[i] + '"></i>'; }).join('') + '</div><div class="legend">' + sc.by_role.map(function (r, i) { return '<span style="--c:' + cols[i] + '">' + r[0] + ' ' + money(r[1]) + '</span>'; }).join('') + '</div></div>' + (extra || '') + '</div></section>';
  }
  function V_run(st) {
    var k = { 'clean-pass': 'clean', 'passed-with-rework': 'rework', 'failed-with-class-and-first-cause-seen-n': 'failed', 'after-a-look': 'rework', phone: 'rework' }[st];
    if (st === 'run-from-before-the-feature') {
      var sc0 = { run: '#0874', title: 'Settings: show the model per role', ticket: '#861', status: 'merged', finished_at: '2026-11-18T16:20:00Z', code_rounds: 2, failed_checks: 1, review_rounds: 1 };
      return { body: runShell('<section class="panel" id="challenger-view"><div class="panel-h"><span class="mark mark-sm">' + ic('mark') + '</span><h2 class="grow" style="font-size:15px">Challenger\'s view</h2></div><div class="empty" style="padding:32px 16px"><h2 style="font-size:16px">No scorecard for this run</h2><p>It finished on 18 Nov, before the Challenger was on. A scorecard can be made from its run.json, without a model.</p><button class="btn" data-action="toast" data-msg="Scorecard made from run.json ($0.00)">Make scorecard · free</button></div></section>', { sc: sc0 }) };
    }
    var sc = D.scorecards[k];
    var extra = st === 'after-a-look' ? '<div class="box" id="look-result"><strong style="display:flex;gap:6px;align-items:center">' + ic('eye') + 'The Challenger looked · 19 Dec · $0.62</strong><p class="small">It opened a challenge from this run:</p>' + card(findCh('ch-0145')) + '</div>' : '';
    return { body: runShell(scorecard(sc, k, extra), { sc: sc }), phone: st === 'phone' };
  }
  function chart(series, markers, ghost) {
    var W = 600, H = 180, x = function (i) { return 30 + i * (W - 40) / (series.length - 1); }, y = function (v) { return H - 24 - (v - 45) / 25 * (H - 44); };
    var pts = series.map(function (v, i) { return x(i).toFixed(1) + ',' + y(v).toFixed(1); });
    var grid = [50, 60, 70].map(function (g) { return '<line class="grid" x1="30" x2="' + (W - 10) + '" y1="' + y(g) + '" y2="' + y(g) + '"/><text class="lbl" x="0" y="' + (y(g) + 4) + '">' + g + '%</text>'; }).join('');
    var lbls = [[0, '22 Nov'], [14, '6 Dec'], [28, '20 Dec']].map(function (l) { return '<text class="lbl" x="' + x(l[0]) + '" y="' + (H - 4) + '" text-anchor="' + (l[0] ? l[0] === 28 ? 'end' : 'middle' : 'start') + '">' + l[1] + '</text>'; }).join('');
    if (ghost) return '<svg class="chart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Not enough data yet">' + grid + '<polyline class="ghost" points="' + pts.join(' ') + '"/>' + lbls + '</svg>';
    return '<svg class="chart" id="clean-pass-chart" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Clean pass rate per day, 22 Nov to 20 Dec, with applied changes marked">' + grid + '<polygon class="area" points="' + x(0) + ',' + (H - 24) + ' ' + pts.join(' ') + ' ' + x(series.length - 1) + ',' + (H - 24) + '"/><polyline class="line" points="' + pts.join(' ') + '"/>' +
      markers.map(function (m) { return '<g><title>' + esc(m.id + ': ' + m.label) + '</title><line class="grid" x1="' + x(m.day) + '" x2="' + x(m.day) + '" y1="14" y2="' + (H - 24) + '" stroke-dasharray="3 3"/><path class="mk" d="M' + x(m.day) + ' 6 l6 6 -6 6 -6 -6z"/></g>'; }).join('') + lbls + '</svg>';
  }
  function V_dash(st) {
    var d = D.dashboard, all = st === 'all-repos', none = st === 'not-enough-data';
    var repoSel = '<div class="filters" role="group" aria-label="Repo">' + ['All repos'].concat(D.repos).map(function (r) { var on = all ? r === 'All repos' : none ? r === 'tvil' : r === 'mifal'; return '<button class="chip" aria-pressed="' + on + '">' + r + '</button>'; }).join('') + '<span class="sep"></span><span class="small muted">' + d.range + '</span></div>';
    var body;
    if (none) {
      body = '<div class="panel-b"><div class="lead"><span class="big muted">—</span><span>Clean pass rate</span></div>' + chart(d.clean_pass.series, [], true) + '<div class="notice">' + ic('info') + '<div class="grow"><strong>Not enough data yet.</strong> tvil has 12 finished runs since the Challenger was turned on; the numbers show from 30. Scorecards are being made for each run.</div></div><div class="prog"><span class="small muted">12 of 30 runs</span><span class="bar"><i style="width:40%"></i></span></div></div>';
    } else {
      var own = d.own;
      body = '<div class="panel-b"><div class="lead"><span class="big">' + (all ? 62 : d.clean_pass.now) + '%</span><span><strong>Clean pass rate</strong> <span class="muted small">last 7 days · ' + (all ? 919 : 611) + ' runs</span></span><span class="pill pill-ok">+' + (all ? 8 : 9) + ' pts since 22 Nov</span></div>' + chart(d.clean_pass.series, d.markers) +
        '<div class="legend"><span style="--c:var(--primary)">Clean pass rate</span><span style="--c:var(--foreground)">◆ change applied from a challenge</span></div>' +
        '<div class="stats">' + d.tiles.map(function (t) { return '<div class="stat"><span class="k">' + t.k + '</span><span class="v">' + t.v + (t.unit ? ' <span class="small muted" style="font-weight:400">' + t.unit + '</span>' : '') + '</span><span class="d">' + t.d + '</span></div>'; }).join('') + '</div>' +
        (all ? '<div class="tbl-wrap"><table class="tbl" id="repos-table"><thead><tr><th>Repo</th><th class="num">Runs</th><th class="num">Clean pass</th><th class="num">Rework share</th><th class="num">Cost per merged</th></tr></thead><tbody>' + d.repos.map(function (r) { return '<tr><td>' + r.repo + '</td><td class="num">' + r.runs + '</td><td class="num">' + r.clean + '%</td><td class="num">' + r.rework + '%</td><td class="num">' + money(r.cpm) + '</td></tr>'; }).join('') + '</tbody></table></div>' : '') +
        '<h3 style="display:flex;gap:8px;align-items:center"><span class="mark mark-sm">' + ic('mark') + '</span>The Challenger\'s own numbers</h3><div class="stats">' + [['Opened', own.opened], ['Proven', own.proven], ['Not proven', own.not_proven], ['Accepted', own.accepted], ['Dismissed', own.dismissed], ['Done by itself', own.done_by_itself], ['Undone', own.undone], ['Hit rate', own.hit_rate + '%'], ['Oldest waiting', own.oldest_waiting_days + ' days']].map(function (s) { return '<div class="stat"><span class="k">' + s[0] + '</span><span class="v">' + s[1] + '</span></div>'; }).join('') + '</div>' +
        '<div class="gains"><div class="gain m"><span class="k">Gains measured</span><span class="v">$' + own.gains_measured + '/wk</span><span class="k">from runs after a change</span></div><div class="gain e"><span class="k">Gains estimated</span><span class="v">≈$' + own.gains_estimated + '/wk</span><span class="k">not measured yet · never added to measured</span></div></div></div>';
    }
    var inner = '<main class="page"><div class="ph" style="margin-bottom:16px"><div><h1>Dashboard</h1><p class="ph-sub">How good the work really is, not only whether it ended green.</p></div></div>' + repoSel + '<section class="panel" id="dash-challenger"><div class="panel-h"><span class="mark mark-sm">' + ic('mark') + '</span><h2 class="grow" style="font-size:16px">Challenger</h2><a class="small" href="#screen=challenger-page&state=a-few-challenges">Open the board</a></div>' + body + '</section></main>';
    return { body: inner, phone: st === 'phone' };
  }
  function V_daily(st) {
    var line = '<li class="ch" id="recap-challenger"><span class="mark mark-sm">' + ic('mark') + '</span><span>Clean pass 61% this week (+4). 2 challenges wait for you, oldest 4 days. Retired one untrue note (ch-0139), Undo until 27 Dec.</span></li>';
    var rest = [['M', 'Manager: 31 runs, 27 merged, 2 failed on checks-timeout, 2 need help.'], ['K', 'Knowledge: 3 notes merged, 1 waits for your approval.'], ['I', 'Ideas: 2 new ideas from runs; 1 grew into a ticket draft.']].map(function (r) { return '<li><span class="avatar" style="width:22px;height:22px;font-size:11px">' + r[0] + '</span><span>' + r[1] + '</span></li>'; }).join('');
    var recap = '<section class="panel" id="daily-recap"><div class="panel-h"><h2 class="grow" style="font-size:16px">Recap</h2><span class="small muted">Sun 20 Dec</span></div><div class="panel-b"><ul class="list recap" style="gap:0">' + (st === 'no-line-when-nothing-to-say' ? '' : line) + rest + '</ul>' + (st === 'no-line-when-nothing-to-say' ? '<p class="small muted">The Challenger had nothing to say today, so it has no line.</p>' : '') + '</div></section>';
    if (st === 'stand-up-seat') {
      var three = ['ch-0145', 'ch-0143', 'ch-0141'].map(findCh);
      recap = '<section class="panel" id="stand-up"><div class="panel-h"><h2 class="grow" style="font-size:16px">Stand-up</h2><span class="small muted">Sun 20 Dec · 4 seats</span></div><div class="panel-b" style="gap:0">' +
        [['M', 'Manager', '27 of 31 runs merged. Two failed the same way: checks-timeout in the merge tests.'], ['R', 'Review lead', 'Serious findings were right 8 times out of 10 this week.'], ['L', 'Librarian', 'Three notes merged; one waits for you.']].map(function (s) { return '<div class="seat"><span class="avatar">' + s[0] + '</span><div><strong>' + s[1] + '</strong><p>' + s[2] + '</p></div></div>'; }).join('') +
        '<div class="seat" id="challenger-seat"><span class="mark">' + ic('mark') + '</span><div style="display:grid;gap:10px"><div><strong>Challenger</strong> <span class="small muted">speaks last</span><p>Three you can answer in a minute:</p></div><ol class="list" style="list-style:decimal;padding-left:20px">' + three.map(function (c) { return '<li><div style="display:grid;gap:6px"><a href="#" data-action="open-detail" data-id="' + c.id + '">' + esc(c.title) + '</a><div class="card-meta">' + ev(c) + cost(c) + '</div></div></li>'; }).join('') + '</ol><p class="small muted">Nothing else from me today.</p></div></div></div></section>';
    }
    return '<main class="page page-narrow"><div class="ph" style="margin-bottom:16px"><div><h1>Daily</h1><p class="ph-sub">What happened in ' + esc(D.repo) + ' yesterday.</p></div></div><div class="filters"><a class="chip" href="#screen=daily-recap-and-stand-up-seat&state=recap-line" aria-pressed="' + (st !== 'stand-up-seat') + '" role="button">Recap</a><a class="chip" href="#screen=daily-recap-and-stand-up-seat&state=stand-up-seat" aria-pressed="' + (st === 'stand-up-seat') + '" role="button">Stand-up</a></div>' + recap + '</main>';
  }
  function V_inbox(st) {
    var c1 = findCh('ch-0145'), c2 = findCh('ch-0141'), done = S.ui.inboxUndone;
    var items = {
      'your-call': '<li class="item" id="inbox-your-call"><div class="item-h"><span class="mark mark-sm">' + ic('mark') + '</span><strong style="color:var(--foreground)">Your call</strong><span>· ' + c1.id + '</span><span class="grow"></span><span>waiting 4 days</span></div><h3>' + esc(c1.title) + '</h3><p class="small muted">' + esc(c1.proposal.summary) + '</p><div class="card-meta">' + ev(c1) + cost(c1) + '</div><div class="row-actions"><button class="btn btn-sm btn-primary" data-action="open-detail" data-id="' + c1.id + '">Read and decide</button><button class="btn btn-sm" data-action="open-detail" data-id="' + c1.id + '">Dismiss…</button></div></li>',
      'owner-card': '<li class="item" id="inbox-owner-card"><div class="item-h"><span class="mark mark-sm">' + ic('mark') + '</span><strong style="color:var(--foreground)">About you</strong><span>· ' + c2.id + ' · 1 of at most 3 owner cards</span></div><h3>' + esc(c2.title) + '</h3><div class="cases">' + c2.cases.map(function (k) { return '<span class="case">' + k.ticket + '</span>'; }).join('') + '<span class="small muted">4 cases in 30 days</span></div><p class="small muted">Dismiss with a reason and it becomes a ruling.</p><div class="row-actions"><button class="btn btn-sm btn-primary" data-action="open-detail" data-id="' + c2.id + '">See the cases</button></div></li>',
      'retired-note-notice': '<li class="item" id="inbox-retired-note"><div class="item-h"><span class="mark mark-sm">' + ic('mark') + '</span><strong style="color:var(--foreground)">Note retired by the Challenger</strong><span>· 18 Dec</span></div>' + (done ? '<p>' + ic('undo') + ' Undone. The note “eifo deploys need the VM restarted” is back.</p>' : '<h3>“eifo deploys need the VM restarted”</h3><p class="small">Its fact check flipped: deploy.sh has no restart since the rolling deploy.</p><div class="row-actions"><button class="btn btn-sm" id="inbox-undo" data-action="inbox-undo">' + ic('undo') + 'Undo</button><span class="small muted" style="align-self:center">until 27 Dec</span></div>') + '</li>'
    };
    var order = [st].concat(Object.keys(items).filter(function (k) { return k !== st; }));
    return '<main class="page page-narrow"><div class="ph" style="margin-bottom:16px"><div><h1>Inbox</h1><p class="ph-sub">What needs you, most waiting first.</p></div></div><ul class="list" id="inbox-list">' + order.map(function (k, i) { return i === 0 ? items[k].replace('class="item"', 'class="item focus"') : items[k]; }).join('') +
      '<li class="item"><div class="item-h"><strong style="color:var(--foreground)">Plan question</strong><span>· #1199</span></div><h3>Should the stand-up seat be off by default for new repos?</h3></li></ul></main>';
  }
  function dialog() {
    var e = S.ui.qErr;
    return '<div class="modal" id="challenge-dialog-wrap"><form class="dialog" id="challenge-dialog" role="dialog" aria-modal="true" aria-labelledby="cd-title" novalidate><div class="dialog-h"><span class="mark mark-sm">' + ic('mark') + '</span><h2 class="grow" id="cd-title" style="font-size:17px">Challenge this run</h2><button type="button" class="btn btn-ghost icon-btn" data-action="dialog-close" aria-label="Close">' + ic('x') + '</button></div>' +
      '<label class="f" for="cd-q">Your doubt, as a question<input type="text" id="cd-q" value="' + esc(S.ui.q != null ? S.ui.q : 'Did #1192 need three code rounds?') + '"' + (e ? ' aria-invalid="true" aria-describedby="cd-err"' : '') + '></label>' + (e ? '<p class="err" id="cd-err" role="alert">' + ic('alert') + 'Ask a question: the card title is your doubt.</p>' : '') +
      '<dl class="kv small"><dt>Target</dt><dd>' + ic('runs') + ' Runs · run #1188</dd><dt>Evidence</dt><dd>The run\'s scorecard is attached</dd><dt>Cost</dt><dd>A look costs at most $1 · ' + money(25 - 11.4) + ' left this week</dd></dl>' +
      '<div class="dialog-f"><button type="button" class="btn" data-action="dialog-close">Cancel</button><button type="submit" class="btn btn-primary" id="cd-submit">Make the card</button></div></form></div>';
  }
  function V_this(st) {
    if (st === 'new-card-made') {
      var made = { id: 'ch-0152', repo: 'mifal', target: 'runs', column: 'new', title: S.ui.q || 'Did #1192 need three code rounds?', facts: ['Scorecard of run #1188: 3 code rounds, 2 failed checks.'], evidence: { level: 'data', n: 1, source: 'Run #1188' }, fact_check: null, cost: null, proposal: { kind: 'look', summary: 'Made by you from run #1188. A look is queued.' }, ugly: 'One run proves little.', links: [{ label: 'Run #1188', kind: 'run' }], opened_at: '2026-12-20T14:05:00Z' };
      if (!findCh('ch-0152')) D.many.push(made);
      S.col = 'new';
      return { body: '<main class="page">' + header({}) + '<div class="notice info" id="made-notice">' + ic('check') + '<div class="grow"><strong>Card ch-0152 made</strong> in New, from run #1188. A look is queued ($1 at most).</div></div>' + numbers(few.concat([made])) + filters(few.concat([made])) + board(few.concat([made]), { made: 'ch-0152', hl: 'new' }) + '</main>' };
    }
    var sc = D.scorecards.rework;
    var places = '<section class="panel" id="challenge-this-places" style="margin-top:20px"><div class="panel-h"><h2 class="grow" style="font-size:15px">Also on</h2></div><div class="panel-b" style="gap:0">' + [['Knowledge note', 'poll-with-deadline.md'], ['Reviewers table row', 'security · $0.84 a run'], ['Model setting', 'Coder · Sonnet 5.5 · high']].map(function (p) { return '<div class="note-row"><div><strong>' + p[0] + '</strong><div class="small muted">' + p[1] + '</div></div><button class="btn btn-sm" data-action="dialog">' + ic('mark') + 'Challenge this</button></div>'; }).join('') + '</div></section>';
    return { body: runShell(scorecard(sc, 'rework'), { sc: sc, btnFocus: st === 'button' }).replace('</main>', places + '</main>'), modal: st === 'dialog' };
  }
  function V_know(st) {
    var focus = { holds: 'n-28', flipped: 'n-22', none: 'n-19' }[st];
    var chip = function (n) { return n.fc === 'holds' ? '<span class="ev ev-holds">' + ic('check') + 'Fact check · holds</span>' : n.fc === 'flipped' ? '<span class="ev ev-flipped">' + ic('x') + 'Fact check · flipped</span>' : n.fc === 'running' ? '<span class="ev ev-running">' + ic('loader') + 'Fact check · running</span>' : '<span class="small muted">No fact check</span>'; };
    var rows = D.notes.map(function (n) {
      var f = n.id === focus, more = '';
      if (f && n.fc === 'holds') more = '<div class="box holds" style="grid-column:1/-1"><dl class="kv small"><dt>Checked</dt><dd>' + n.checked + '</dd><dt>Result</dt><dd class="mono wrap-any">' + esc(n.result) + '</dd></dl></div>';
      if (f && n.fc === 'flipped') more = '<div class="notice warn" style="grid-column:1/-1;margin:0">' + ic('x') + '<div class="grow"><strong>The claim is no longer true</strong> (checked ' + n.checked + ': ' + esc(n.result) + '). The Challenger will retire it and tell you, with Undo. <a href="#" data-action="open-detail" data-id="ch-0146">See ch-0146</a></div></div>';
      if (f && !n.fc) more = '<div class="box" style="grid-column:1/-1"><p class="small">No fact check yet: the claim is advice, not a fact a script can test. The Challenger judges it with data instead (<a href="#" data-action="open-detail" data-id="ch-0147">ch-0147</a>).</p></div>';
      return '<div class="note-row' + (f ? ' focus' : '') + '" id="note-' + n.id + '"><div><strong>' + esc(n.title) + '</strong><div class="small muted mono">' + esc(n.path) + ' · in ' + n.reads + ' prompts</div></div><div>' + chip(n) + '</div>' + more + '</div>';
    }).join('');
    var retiredList = (st === 'retired-with-undo' || true) ? D.retired.map(function (r) {
      var und = (S.ui.restored || {})[r.id];
      return '<li class="item' + (st === 'retired-with-undo' && r.id === 'n-17' ? ' focus' : '') + '" id="retired-' + r.id + '"><div class="item-h"><span class="mark mark-sm">' + ic('mark') + '</span><span>Retired by the Challenger · ' + r.at + ' · ' + r.ch + '</span></div><h3>' + esc(r.title) + '</h3><p class="small">' + esc(r.reason) + '</p><div class="row-actions">' + (und ? '<span class="small">' + ic('check') + ' Restored</span>' : '<button class="btn btn-sm" data-action="restore" data-id="' + r.id + '">' + ic('undo') + 'Undo</button><span class="small muted" style="align-self:center">until ' + r.undo_until + '</span>') + '</div></li>';
    }).join('') : '';
    return '<main class="page page-narrow"><div class="ph" style="margin-bottom:16px"><div><h1>Knowledge</h1><p class="ph-sub">Notes the brain puts into prompts.</p></div></div><section class="panel" id="notes"><div class="panel-h"><h2 class="grow" style="font-size:15px">Notes</h2><span class="small muted">' + D.notes.length + ' of 48</span></div><div class="panel-b" style="gap:0;padding-top:4px;padding-bottom:4px">' + rows + '</div></section>' +
      '<div class="section-title"><span class="mark mark-sm">' + ic('mark') + '</span><h2 style="font-size:16px">Retired by the Challenger</h2></div><ul class="list" id="retired-notes">' + retiredList + '</ul></main>';
  }
  function V_triage(st) {
    var t = D.triage, g = t.guess, res = S.ui.tri || st;
    var act = '';
    if (res === 'guess-shown') act = '<div class="row-actions"><button class="btn btn-primary" id="tri-confirm" data-action="tri" data-r="confirmed">' + ic('check') + 'Confirm ' + g.ticket + '</button><button class="btn" id="tri-change" data-action="tri" data-r="changed">Change…</button><button class="btn btn-ghost" id="tri-not" data-action="tri" data-r="not-a-regression">Not a regression</button></div>';
    if (res === 'confirmed') act = '<div class="notice info" style="margin:0">' + ic('check') + '<div class="grow"><strong>Confirmed: ' + g.ticket + ' caused it.</strong> Counted as rework on ' + g.ticket + '\'s scorecard; its run no longer counts as a clean pass. <button class="btn btn-ghost btn-sm" data-action="tri" data-r="guess-shown">Undo</button></div></div>';
    if (res === 'changed') act = '<div class="box"><label class="f" for="tri-pick">Which ticket caused it?<select id="tri-pick"><option>' + g.ticket + ' · ' + esc(g.title) + ' (the guess)</option>' + t.others.map(function (o, i) { return '<option' + (i === 0 ? ' selected' : '') + '>' + o.ticket + ' · ' + esc(o.title) + '</option>'; }).join('') + '</select></label><div class="notice info" style="margin:0">' + ic('check') + '<div class="grow">Changed to <strong>' + t.others[0].ticket + '</strong>. The guess is kept as a miss in the agent\'s hit rate.</div></div></div>';
    if (res === 'not-a-regression') act = '<div class="notice" style="margin:0">' + ic('info') + '<div class="grow"><strong>Marked not a regression.</strong> No scorecard changes; the bug stays a normal ticket. <button class="btn btn-ghost btn-sm" data-action="tri" data-r="guess-shown">Undo</button></div></div>';
    return '<main class="page page-narrow"><div class="ph" style="margin-bottom:16px"><div><h1>Triage</h1><p class="ph-sub">Bugs found after merge. Confirming the cause keeps clean pass honest.</p></div></div><ul class="list"><li class="item focus" id="triage-item"><div class="item-h"><span>Bug ' + t.bug.id + '</span><span>· reported ' + t.bug.reported + '</span></div><h3>' + esc(t.bug.title) + '</h3>' +
      '<div class="box"><strong>Agent\'s guess: ' + g.ticket + ' · ' + esc(g.title) + '</strong><p class="small muted">' + g.pr + ' · merged ' + g.merged + ' · fit ' + g.fit + '</p><ul class="facts small">' + g.why.map(function (w) { return '<li>' + esc(w) + '</li>'; }).join('') + '</ul></div>' + act + '</li></ul></main>';
  }
  function V_settings(st) {
    var on = S.ui.on != null ? S.ui.on : st === 'on', dis = on ? '' : ' disabled';
    return '<main class="page"><div class="ph" style="margin-bottom:16px"><div><h1>Settings</h1><p class="ph-sub">' + esc(D.repo) + '</p></div></div><div class="settings"><nav class="side" aria-label="Settings">' + ['General', 'Models', 'Reviewers', 'Challenger', 'Limits'].map(function (s) { return '<a href="#"' + (s === 'Challenger' ? ' aria-current="page"' : '') + '>' + s + '</a>'; }).join('') + '</nav>' +
      '<section class="panel" id="settings-challenger"><div class="panel-h"><span class="mark mark-sm">' + ic('mark') + '</span><h2 class="grow" style="font-size:16px" id="ch-set-title">Challenger</h2><button class="switch" role="switch" id="challenger-toggle" aria-checked="' + on + '" aria-labelledby="ch-set-title" data-action="toggle-on"></button></div><div class="panel-b" style="gap:0">' +
      (on ? '' : '<div class="notice" style="margin-bottom:8px">' + ic('info') + '<div class="grow"><strong>Off.</strong> No looks and no fact checks. Scorecards are still made for each finished run (no model, free), so the dashboard keeps its numbers.</div></div>') +
      '<div class="' + (on ? '' : 'fieldset-off') + '"><div class="set-row"><div><label for="cap" style="font-weight:500">Weekly cap</label><p class="help">At the cap paid work stops until Monday; free work goes on.</p></div><input type="number" id="cap" value="25" min="0" step="1"' + dis + '></div>' +
      '<div class="set-row"><div><label for="model" style="font-weight:500">Model</label><p class="help">Used for looks and for writing fact checks.</p></div><select id="model"' + dis + '><option>Sonnet 5.5</option><option>Opus 5.5</option><option>Haiku 5.5</option></select></div>' +
      '<div class="set-row"><div><label for="effort" style="font-weight:500">Effort</label></div><select id="effort"' + dis + '><option>Medium</option><option>Low</option><option>High</option></select></div>' +
      '<div class="set-row"><div><strong style="font-weight:500">Limits</strong><p class="help">Only you change these. The Challenger never changes its own budget or limits.</p></div><ul class="facts small" style="padding-left:16px"><li>A look costs at most $1</li><li>At most 3 owner cards open</li><li>Owner pattern: 3 cases in 30 days</li><li>Undo window: 7 days</li></ul></div></div></div></section></div></main>';
  }
  function V_errors(st) {
    if (st === 'challenges-dropped-for-missing-evidence') {
      var n = '<div class="notice" id="dropped-notice">' + ic('info') + '<div class="grow"><strong>3 challenges dropped this week</strong>: their evidence pointed at run steps or notes that do not exist. Code checks every link before a card is made.<details><summary>Show the 3</summary><ul>' + D.dropped.map(function (d) { return '<li><strong>' + esc(d.title) + '</strong><br><span class="small muted">' + esc(d.why) + '</span></li>'; }).join('') + '</ul></details></div></div>';
      return { body: boardPage(few, { notice: n }) };
    }
    if (st === 'look-failed') { S.col = 'new'; return { body: boardPage(few, { errors: { 'ch-0151': 'Look failed: model timed out' } }), drawer: drawer(findCh('ch-0151'), { lookFailed: true }) }; }
    if (st === 'cap-reached-during-a-look') return { body: boardPage(few, { budget: 'at' }), drawer: drawer(findCh('ch-0150'), { capHit: true }) };
    if (st === 'fact-check-error-or-timeout') return { body: boardPage(few, {}), drawer: drawer(findCh('ch-0142'), {}) };
    if (st === 'github-failed-on-ticket-create') return { body: boardPage(few, {}), drawer: drawer(findCh('ch-0145'), { read: true, created: 2, ghFail: true }) };
    return { body: boardPage(few, {}), drawer: drawer(findCh('ch-0139'), { noUndo: true }) };
  }

  /* ---------- render ---------- */
  function render() {
    var st = S.state, r;
    switch (S.screen) {
      case 'challenger-page': r = { body: V_page(st), phone: st === 'phone' }; if (st === 'phone') r.body = V_page('a-few-challenges'); break;
      case 'challenge-card': r = { body: V_card(st) }; break;
      case 'challenge-detail': r = V_detail(st); break;
      case 'rulings': r = { body: V_rulings(st) }; break;
      case 'budget': r = { body: V_budget(st) }; break;
      case 'run-page-challenger-s-view-panel': r = V_run(st); break;
      case 'dashboard-challenger-section': r = V_dash(st); break;
      case 'daily-recap-and-stand-up-seat': r = { body: V_daily(st) }; break;
      case 'inbox': r = { body: V_inbox(st) }; break;
      case 'challenge-this': r = V_this(st); break;
      case 'knowledge-page-additions': r = { body: V_know(st) }; break;
      case 'triage-bugs-found-after-merge': r = { body: V_triage(st) }; break;
      case 'settings-challenger-section': r = { body: V_settings(st) }; break;
      default: r = V_errors(st);
    }
    var dr = r.drawer || (S.drawer && S.screen !== 'challenge-detail' ? drawer(findCh(S.drawer), {}) : '');
    var modal = r.modal || S.ui.dialog ? dialog() : '';
    var had = document.activeElement && document.activeElement.id;
    app.innerHTML = '<div data-screen="' + S.screen + '" data-state="' + st + '"' + (S.v ? ' data-variant="' + S.v + '"' : '') + '>' + frame(r.body + dr + modal, r.phone) + '</div>';
    scaffold();
    var f = app.querySelector('[data-focus]'); if (f) f.scrollIntoView({ block: 'nearest', inline: 'center' });
    if (had && document.getElementById(had)) document.getElementById(had).focus();
    else if (S.ui.focusDrawer && document.getElementById('drawer-close')) { document.getElementById('drawer-close').focus(); S.ui.focusDrawer = false; }
  }
  function scaffold() {
    var nav = document.getElementById('scaffold'), sc = SC.filter(function (s) { return s[0] === S.screen; })[0], vs = VAR[S.screen + '/' + S.state];
    nav.innerHTML = '<span class="lbl">Demo</span><select id="sc-screen" aria-label="Screen">' + SC.map(function (s) { return '<option value="' + s[0] + '"' + (s[0] === S.screen ? ' selected' : '') + '>' + esc(s[1]) + '</option>'; }).join('') + '</select>' +
      '<select id="sc-state" aria-label="State">' + sc[2].map(function (s) { return '<option value="' + s + '"' + (s === S.state ? ' selected' : '') + '>' + s + '</option>'; }).join('') + '</select>' +
      (vs ? vs.map(function (v) { return '<button data-sv="' + v + '" aria-pressed="' + (S.v === v) + '">' + v + '</button>'; }).join('') : '') +
      '<button id="sc-theme" title="Theme">' + (document.documentElement.dataset.theme || 'auto') + '</button>';
  }

  /* ---------- events ---------- */
  function toast(msg) { var t = document.getElementById('toast'); t.textContent = msg; t.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(function () { t.hidden = true; }, 2600); }
  function open(id) { S.drawer = id; S.ui.read = false; S.ui.created = 0; S.ui.dismiss = false; S.ui.dismissErr = false; S.ui.reason = ''; S.ui.focusDrawer = true; render(); }
  function close() { var id = S.drawer; S.drawer = null; if (S.screen === 'challenge-detail' || S.screen === 'errors-and-edges') { go('challenger-page', 'a-few-challenges'); return; } render(); var c = document.getElementById('card-' + id); if (c) c.focus(); }

  document.addEventListener('click', function (e) {
    var sv = e.target.closest('[data-sv]'); if (sv) { go(S.screen, S.state, sv.dataset.sv); return; }
    if (e.target.closest('#sc-theme')) { var h = document.documentElement, n = { auto: 'light', light: 'dark', dark: 'auto' }[h.dataset.theme || 'auto']; if (n === 'auto') delete h.dataset.theme; else h.dataset.theme = n; scaffold(); return; }
    var a = e.target.closest('[data-action]'); if (!a) return;
    var act = a.dataset.action, id = a.dataset.id;
    if (a.tagName === 'A') e.preventDefault();
    if (act === 'open') { if (S.screen === 'challenge-detail' && S.drawer === id) return; open(id); }
    else if (act === 'open-detail') { open(id); }
    else if (act === 'close') close();
    else if (act === 'filter') { S.filter = a.dataset.f; S.ui.f = a.dataset.f; render(); }
    else if (act === 'col') { S.col = a.dataset.c; S.ui.col = a.dataset.c; render(); }
    else if (act === 'toast') toast(a.dataset.msg);
    else if (act === 'goto') go(a.dataset.s, a.dataset.t);
    else if (act === 'read') { S.ui.read = true; render(); }
    else if (act === 'create') { S.ui.created = 1; render(); setTimeout(function () { S.ui.created = 2; render(); }, 700); setTimeout(function () { S.ui.created = 3; render(); toast('Ticket #1203 created'); }, 1600); }
    else if (act === 'accept') { S.ui.accepted = id; render(); toast('Accepted ' + id); }
    else if (act === 'unaccept') { S.ui.accepted = null; render(); }
    else if (act === 'dismiss-open') { S.ui.dismiss = true; render(); var t = document.getElementById('dismiss-reason'); if (t) t.focus(); }
    else if (act === 'dismiss-cancel') { S.ui.dismiss = false; S.ui.dismissErr = false; S.ui.cancelled = true; render(); }
    else if (act === 'dismiss-submit') {
      var ta = document.getElementById('dismiss-reason'); S.ui.reason = ta ? ta.value : '';
      if (!S.ui.reason.trim()) { S.ui.dismiss = true; S.ui.dismissErr = true; render(); document.getElementById('dismiss-reason').focus(); return; }
      var c = findCh(id); c.column = 'closed'; c.outcome = 'dismissed'; c.closed_at = '2026-12-20T14:10:00Z'; S.drawer = null; S.ui.dismiss = false;
      if (S.screen === 'challenge-detail' || S.screen === 'errors-and-edges') go('challenger-page', 'a-few-challenges'); else render();
      toast(c.target === 'owner' ? 'Dismissed. Your reason is kept as a ruling.' : 'Dismissed with your reason.');
    }
    else if (act === 'undo') { S.ui.undone = S.ui.undone || {}; S.ui.undone[id] = true; var u = findCh(id); u.column = 'closed'; render(); toast('Undone: the note is back'); }
    else if (act === 'revoke') { S.ui.revoked = S.ui.revoked || {}; S.ui.revoked[id] = true; render(); toast('Ruling revoked: the pattern can be raised again'); }
    else if (act === 'inbox-undo') { S.ui.inboxUndone = true; render(); }
    else if (act === 'restore') { S.ui.restored = S.ui.restored || {}; S.ui.restored[id] = true; render(); toast('Note restored'); }
    else if (act === 'tri') { S.ui.tri = a.dataset.r; render(); }
    else if (act === 'toggle-on') { S.ui.on = a.getAttribute('aria-checked') !== 'true'; render(); }
    else if (act === 'dialog') { S.ui.dialog = true; S.ui.q = null; S.ui.qErr = false; render(); var q = document.getElementById('cd-q'); if (q) q.focus(); }
    else if (act === 'dialog-close') { S.ui.dialog = false; if (S.screen === 'challenge-this' && S.state === 'dialog') go('challenge-this', 'button'); else render(); }
  });
  document.addEventListener('submit', function (e) {
    if (e.target.id !== 'challenge-dialog') return;
    e.preventDefault();
    var q = document.getElementById('cd-q').value.trim(); S.ui.q = q;
    if (!q) { S.ui.qErr = true; render(); document.getElementById('cd-q').focus(); return; }
    S.pendingQ = q; go('challenge-this', 'new-card-made');
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { if (S.ui.dialog || document.getElementById('challenge-dialog')) { S.ui.dialog = false; if (S.state === 'dialog') go('challenge-this', 'button'); else render(); } else if (S.drawer || document.getElementById('drawer')) close(); }
    var c = e.target.closest && e.target.closest('article.card'); if (c && (e.key === 'Enter' || e.key === ' ') && e.target === c) { e.preventDefault(); open(c.dataset.id); }
  });
  document.addEventListener('change', function (e) {
    if (e.target.id === 'sc-screen') { var s = SC.filter(function (x) { return x[0] === e.target.value; })[0]; go(s[0], s[2][0]); }
    if (e.target.id === 'sc-state') go(S.screen, e.target.value);
  });
  document.addEventListener('input', function (e) { if (e.target.id === 'dismiss-reason') S.ui.reason = e.target.value; });
  window.addEventListener('hashchange', readHash);
  readHash();
})();
