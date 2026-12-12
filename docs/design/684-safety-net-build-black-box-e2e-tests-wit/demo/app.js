/* Safety net: coverage gauges page (option A, gauge dashboard with drawer). */
(function () {
  'use strict';

  var D = window.MIFAL_DATA;
  var kit = window.kit || {};
  var esc = typeof kit.esc === 'function' ? kit.esc : function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };

  /* ---------- icons (stroke, 24 grid) ---------- */
  var P = {
    play: '<path d="M7 5v14l11-7z"/>',
    terminal: '<path d="M4 17l6-5-6-5M12 19h8"/>',
    alert: '<path d="M12 3l10 18H2zM12 10v5M12 18h.01"/>',
    check: '<path d="M5 12l5 5L20 7"/>',
    circle: '<circle cx="12" cy="12" r="8"/>',
    lost: '<circle cx="12" cy="12" r="8"/><path d="M8 12h8"/>',
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    chevron: '<path d="M9 6l6 6-6 6"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    up: '<path d="M12 19V5M6 11l6-6 6 6"/>',
    down: '<path d="M12 5v14M6 13l6 6 6-6"/>',
    refresh: '<path d="M20 11a8 8 0 10-2.3 5.7M20 4v7h-7"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 012-2h8"/>',
    file: '<path d="M14 3H6v18h12V7zM14 3v4h4M9 13h6M9 17h4"/>',
    gauge: '<path d="M4 18a8 8 0 1116 0M12 14l4-5"/>',
    flow: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M7 6.5h.01M10 6.5h.01"/>',
    api: '<path d="M8 4c-2 0-3 1-3 3v2c0 1.5-1 3-2 3 1 0 2 1.5 2 3v2c0 2 1 3 3 3M16 4c2 0 3 1 3 3v2c0 1.5 1 3 2 3-1 0-2 1.5-2 3v2c0 2-1 3-3 3"/>',
    cli: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 10l3 2-3 2M12 15h5"/>',
    sse: '<path d="M5 12a7 7 0 0114 0M8.5 12a3.5 3.5 0 017 0"/><circle cx="12" cy="12" r="1"/><path d="M12 13v7"/>',
    mcp: '<path d="M9 3v5M15 3v5M6 8h12v4a6 6 0 01-12 0zM12 18v3"/>',
    webhook: '<path d="M10 14a4 4 0 105.6 0L12 10.4M14 10a4 4 0 10-5.6 0L12 13.6"/>',
    plugin: '<path d="M10 3h4v3a2 2 0 104 0V3M4 10h3a2 2 0 110 4H4v6h16V10"/>',
    cron: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>'
  };
  function icon(name, cls) {
    return '<span class="ico' + (cls ? ' ' + cls : '') + '" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (P[name] || P.circle) + '</svg></span>';
  }
  document.querySelectorAll('[data-icon]').forEach(function (el) {
    el.outerHTML = icon(el.getAttribute('data-icon'));
  });

  /* ---------- formatting ---------- */
  var NOW = Date.parse(D.now);
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function abs(iso) {
    var d = new Date(iso);
    return d.getUTCDate() + ' ' + MONTHS[d.getUTCMonth()] + ' ' + d.getUTCFullYear() + ', ' + pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes()) + ' UTC';
  }
  function rel(iso) {
    var s = Math.round((NOW - Date.parse(iso)) / 1000);
    if (s < 60) return 'just now';
    if (s < 3600) return Math.round(s / 60) + ' min ago';
    if (s < 86400) return Math.round(s / 3600) + ' h ago';
    var d = Math.round(s / 86400);
    return d === 1 ? 'yesterday' : d + ' days ago';
  }
  function dur(ms) {
    var s = Math.round(ms / 1000), m = Math.floor(s / 60);
    return m ? m + 'm ' + pad(s % 60) + 's' : s + 's';
  }
  function pct(c, t) { return t ? (c / t) * 100 : 0; }
  function fmtPct(v) { return Math.round(v) + '%'; }
  function time(iso, text) { return '<time datetime="' + esc(iso) + '" title="' + esc(abs(iso)) + '">' + esc(text || rel(iso)) + '</time>'; }

  /* ---------- derived numbers ---------- */
  function stats(s) {
    var items = [].concat.apply([], s.use_cases.map(function (u) { return u.items; }));
    var lost = items.filter(function (i) { return i.regressed; });
    var gained = items.filter(function (i) { return i.added; });
    var delta = s.baseline_total == null ? null : pct(s.covered, s.total) - pct(s.baseline_covered, s.baseline_total);
    var gap = s.use_cases.map(function (u) {
      return { uc: u, untested: u.items.filter(function (i) { return !i.tested; }).length };
    }).sort(function (a, b) { return b.untested - a.untested; })[0];
    return { items: items, lost: lost, gained: gained, delta: delta, untested: s.total - s.covered, gap: gap };
  }
  function totals(r) {
    var t = { covered: 0, total: 0, bc: 0, bt: 0, lost: [] };
    r.surfaces.forEach(function (s) {
      t.covered += s.covered; t.total += s.total;
      if (s.baseline_total != null) { t.bc += s.baseline_covered; t.bt += s.baseline_total; }
      stats(s).lost.forEach(function (i) { t.lost.push({ item: i, surface: s }); });
    });
    t.delta = pct(t.covered, t.total) - pct(t.bc, t.bt);
    return t;
  }

  function deltaChip(delta, lost) {
    if (delta === null) return '<span class="chip" title="No baseline for this surface yet">New</span>';
    var v = Math.round(delta * 10) / 10;
    if (v < 0) return '<span class="chip bad" title="Change from the baseline">' + icon('down') + '−' + Math.abs(v).toFixed(1) + ' pts</span>';
    if (lost > 0) return '<span class="chip bad" title="Items that lost their test since the baseline">' + icon('down') + lost + ' lost</span>';
    if (v > 0) return '<span class="chip ok" title="Change from the baseline">' + icon('up') + '+' + v.toFixed(1) + ' pts</span>';
    return '<span class="chip" title="Change from the baseline">No change</span>';
  }

  /* ---------- gauge ---------- */
  function gauge(s, size, bad) {
    var r = 46, c = 2 * Math.PI * r, arc = c * 0.75;
    var p = s.total ? s.covered / s.total : 0;
    var base = '';
    if (s.baseline_total) {
      var bp = s.baseline_covered / s.baseline_total;
      var a = (135 + 270 * bp) * Math.PI / 180;
      var x1 = 60 + Math.cos(a) * 38, y1 = 60 + Math.sin(a) * 38, x2 = 60 + Math.cos(a) * 54, y2 = 60 + Math.sin(a) * 54;
      base = '<line class="base" x1="' + x1.toFixed(1) + '" y1="' + y1.toFixed(1) + '" x2="' + x2.toFixed(1) + '" y2="' + y2.toFixed(1) + '" stroke-width="2" stroke-linecap="round"><title>Baseline ' + fmtPct(bp * 100) + '</title></line>';
    }
    return '<svg class="gauge' + (bad ? ' bad' : '') + '" viewBox="0 0 120 120" role="img" aria-label="' + esc(s.label) + ': ' + s.covered + ' of ' + s.total + ' covered"' + (size ? ' style="width:' + size + 'px;height:' + size + 'px"' : '') + '>' +
      '<circle class="track" cx="60" cy="60" r="' + r + '" fill="none" stroke-width="10" stroke-linecap="round" stroke-dasharray="' + arc.toFixed(1) + ' ' + c.toFixed(1) + '" transform="rotate(135 60 60)"/>' +
      '<circle class="value" cx="60" cy="60" r="' + r + '" fill="none" stroke-width="10" stroke-linecap="round" stroke-dasharray="' + Math.max(0.01, arc * p).toFixed(1) + ' ' + c.toFixed(1) + '" transform="rotate(135 60 60)"/>' +
      base +
      '<text class="pct" x="60" y="62" text-anchor="middle">' + fmtPct(p * 100) + '</text>' +
      '<text class="frac" x="60" y="80" text-anchor="middle">' + s.covered + ' / ' + s.total + '</text>' +
      '</svg>';
  }

  /* ---------- page parts ---------- */
  function summary(r, t) {
    var run = r.run, failed = run.failed > 0;
    var runWhere = run.source === 'ci'
      ? 'CI · ' + esc(run.ticket) + ' run ' + run.seq + (run.sha ? ' · <code>' + esc(run.sha) + '</code>' : '')
      : 'Manual run' + (run.sha ? ' · <code>' + esc(run.sha) + '</code>' : ' · working tree');
    var gateBad = t.lost.length > 0;
    return '<dl class="summary" id="summary">' +
      '<div id="sum-overall"><dt>Overall coverage</dt><dd><span class="big">' + fmtPct(pct(t.covered, t.total)) + '</span>' + deltaChip(t.delta, t.lost.length) +
        '<span class="meta">' + t.covered + ' of ' + t.total + ' items across ' + r.surfaces.length + ' surfaces</span></dd></div>' +
      '<div id="sum-run"><dt>Last run</dt><dd><span class="chip ' + (failed ? 'bad' : 'ok') + '">' + icon(failed ? 'close' : 'check') + run.passed + '/' + run.total + ' passed</span>' +
        '<span>' + time(run.at) + ' · ' + dur(run.duration_ms) + '</span><span class="meta">' + runWhere + '</span></dd></div>' +
      '<div id="sum-baseline"><dt>Baseline</dt><dd><code>' + esc(r.baseline.sha) + '</code><span>' + time(r.baseline.at) + '</span>' +
        '<span class="meta">Set by ' + (r.baseline.updated_by === 'ci' ? 'CI' : 'a maintainer') + ' on merge of ' + esc(r.baseline.ticket) + '</span></dd></div>' +
      '<div id="sum-gate"><dt>CI gate</dt><dd>' + (gateBad
        ? '<span class="chip bad">' + icon('alert') + 'Failing</span><span class="meta">Coverage regressed</span>'
        : '<span class="chip ok">' + icon('check') + 'Passing</span><span class="meta">No item lost its test</span>') + '</dd></div>' +
      '</dl>';
  }

  function lostItem(l) {
    return '<li><span class="tag">' + esc(l.surface.label) + '</span><code>' + esc(l.item.name) + '</code>' +
      '<button type="button" class="link" data-open="' + esc(l.surface.kind) + '" aria-label="Open ' + esc(l.surface.label) + ' details for ' + esc(l.item.name) + '">Details</button></li>';
  }
  function banner(r, t) {
    if (state.accepted) {
      return '<section class="banner accepted" id="baseline-audit" role="status">' + icon('check') +
        '<div class="banner-body"><h2>Baseline reset: ' + t.lost.length + ' lost items accepted</h2>' +
        '<p>Accepted by you · ' + esc(abs(D.now)) + ' · new baseline <code>' + esc(r.run.sha || r.run.id) + '</code>. Reason: “' + esc(state.accepted) + '”. Recorded in the audit log.</p>' +
        '<div class="banner-actions"><button type="button" class="btn btn-outline" id="btn-undo-accept">Undo</button></div></div></section>';
    }
    if (!t.lost.length) return '';
    var shown = t.lost.slice(0, 4), extra = t.lost.slice(4);
    return '<section class="banner" id="regression-banner" role="alert" aria-labelledby="banner-title">' + icon('alert') +
      '<div class="banner-body"><h2 id="banner-title">Coverage regressed: ' + t.lost.length + ' items lost their tests</h2>' +
      '<p>These were covered at baseline <code>' + esc(r.baseline.sha) + '</code> and are not reached by run ' + esc(r.run.id) + '. The CI gate fails ' + esc(r.run.ticket || 'this run') + ' until they are covered again or the drop is accepted.</p>' +
      '<ul id="lost-list">' + shown.map(lostItem).join('') + '</ul>' +
      (extra.length ? '<ul id="lost-more" hidden>' + extra.map(lostItem).join('') + '</ul>' +
        '<button type="button" class="link more" id="btn-more-lost" aria-expanded="false" aria-controls="lost-more" data-n="' + extra.length + '">and ' + extra.length + ' more</button>' : '') +
      '<div class="banner-actions"><button type="button" class="btn btn-primary" id="btn-review-regression">Review all ' + t.lost.length + ' lost items</button>' +
      '<button type="button" class="btn btn-outline" id="btn-accept-baseline">Accept ' + t.lost.length + ' lost items and reset baseline</button></div>' +
      '</div></section>';
  }
  function card(s, open) {
    var st = stats(s), bad = st.lost.length > 0;
    var facts = '<span><strong>' + s.covered + '</strong> of ' + s.total + ' covered</span>' +
      '<span>' + st.untested + ' untested</span>' +
      (bad ? '<span class="lost-fact" title="' + st.lost.length + ' items lost their test since the baseline">' + st.lost.length + ' lost</span>'
        : st.gained.length ? '<span>+' + st.gained.length + ' newly covered</span>' : '');
    var gapText = st.gap && st.gap.untested ? 'Biggest gap: ' + st.gap.uc.name + ' (' + st.gap.untested + ')' : 'Every use case covered';
    return '<button type="button" class="card' + (bad ? ' regressed' : '') + '" id="card-' + esc(s.kind) + '" data-open="' + esc(s.kind) + '" aria-haspopup="dialog" aria-expanded="' + (open ? 'true' : 'false') + '" aria-controls="drawer">' +
      '<span class="card-top">' + icon(s.kind, 'kind-ico') + '<span class="card-title">' + esc(s.label) + '</span>' + deltaChip(st.delta, st.lost.length) + '</span>' +
      '<span class="card-mid">' + gauge(s) + '<span class="card-facts">' + facts + '<span>' + s.use_cases.length + ' use cases</span></span></span>' +
      '<span class="card-foot"><span class="gap" title="' + esc(gapText) + '">' + esc(gapText) + '</span><span class="open">Details' + icon('chevron') + '</span></span>' +
      '</button>';
  }

  function dashboard(r) {
    var t = totals(r);
    return banner(r, t) + summary(r, t) +
      '<section aria-labelledby="gauges-title" id="gauges"><div class="section-head"><h2 id="gauges-title">Coverage by surface</h2>' +
      '<span class="meta">Tick on each gauge marks the baseline</span></div>' +
      '<div class="grid" id="gauge-grid">' + r.surfaces.map(function (s) { return card(s, state.surface === s.kind); }).join('') + '</div></section>';
  }

  function emptyView() {
    return '<section class="panel" id="empty-panel">' + icon('gauge', 'big-ico') +
      '<h2>No e2e run recorded yet</h2>' +
      '<p>Run the black-box suite against a running mifal. The first run records coverage for every flow, endpoint and command, and becomes the baseline that CI compares against.</p>' +
      '<span class="cmd" id="empty-cmd">$ mifal e2e run</span>' +
      '<div class="actions"><button type="button" class="btn btn-primary" id="btn-run-empty">' + icon('play') + 'Run e2e now</button>' +
      '<button type="button" class="btn btn-outline" id="btn-copy-empty">' + icon('copy') + 'Copy command</button></div></section>';
  }

  function errorView() {
    var e = D.errorPayload;
    return '<section class="panel error" id="error-panel" role="alert">' + icon('file', 'big-ico') +
      '<h2>Coverage results are unreadable</h2>' +
      '<p>mifal could not read <code>' + esc(e.path) + '</code>, written by the run that ended ' + time(e.at) + '. The gauges stay hidden until a readable result exists; the CI gate treats this as a failed run.</p>' +
      '<pre id="error-detail">' + esc(e.detail) + '</pre>' +
      '<div class="actions"><button type="button" class="btn btn-primary" id="btn-retry">' + icon('refresh') + 'Retry</button>' +
      '<button type="button" class="btn btn-outline" id="btn-last-good">Show last good run (' + esc(abs(e.last_good.at)) + ')</button></div></section>';
  }

  function loadingView() {
    var cell = '<div><div class="skel" style="height:10px;width:40%"></div><div class="skel" style="height:22px;width:70%;margin-top:8px"></div></div>';
    var sk = '<div class="skel-card"><div class="skel" style="height:18px;width:55%"></div><div class="skel-row"><div class="skel skel-gauge"></div>' +
      '<div style="flex:1;display:grid;gap:8px"><div class="skel" style="height:10px"></div><div class="skel" style="height:10px;width:70%"></div><div class="skel" style="height:10px;width:50%"></div></div></div>' +
      '<div class="skel" style="height:14px;width:80%"></div></div>';
    var cards = ''; for (var n = 0; n < 8; n++) cards += sk;
    return '<div class="run-status" id="run-status" role="status"><span class="spin" aria-hidden="true"></span>' +
      '<span id="run-status-text">Running e2e suite · started 40s ago · 61 of 142 checks done</span>' +
      '<button type="button" class="btn btn-outline" id="btn-cancel-run">Cancel run</button></div>' +
      '<div class="summary" aria-hidden="true">' + cell + cell + cell + cell + '</div>' +
      '<div class="grid" id="gauge-grid" aria-busy="true" aria-hidden="true">' + cards + '</div>';
  }

  /* ---------- dialogs (lost items, accept baseline) ---------- */
  var dlg = null, dlgFocus = null;
  function openDialog(id, html) {
    closeDialog(true);
    dlgFocus = document.activeElement;
    var sc = document.createElement('div'); sc.className = 'modal-scrim'; sc.id = 'dialog-scrim';
    sc.innerHTML = '<div class="modal" id="' + id + '" role="dialog" aria-modal="true" aria-labelledby="modal-title">' + html + '</div>';
    document.body.appendChild(sc); dlg = sc;
    var f = sc.querySelector('[data-autofocus]') || sc.querySelector('textarea, button'); if (f) f.focus();
  }
  function closeDialog(silent) {
    if (!dlg) return;
    dlg.remove(); dlg = null;
    if (!silent && dlgFocus && document.body.contains(dlgFocus)) dlgFocus.focus();
  }
  function lostRows(t) {
    var by = {};
    t.lost.forEach(function (l) { (by[l.surface.kind] = by[l.surface.kind] || { s: l.surface, a: [] }).a.push(l.item); });
    return Object.keys(by).map(function (k) {
      return '<h3 class="group-label">' + esc(by[k].s.label) + ' (' + by[k].a.length + ')</h3><ul class="flat">' +
        by[k].a.map(function (i) { return '<li class="item regressed">' + icon('lost') + '<span><span class="item-name">' + esc(i.name) + '</span>' +
          '<span class="item-sub">Covered at baseline, not reached by this run</span></span></li>'; }).join('') + '</ul>' +
        '<button type="button" class="link" data-open="' + esc(k) + '">View ' + esc(by[k].s.label) + ' details</button>';
    }).join('');
  }
  function reviewDialog() {
    var t = totals(currentReport());
    openDialog('review-dialog', '<div class="modal-head"><h2 id="modal-title">All ' + t.lost.length + ' lost items</h2>' +
      '<button type="button" class="btn btn-ghost" id="modal-close" aria-label="Close">' + icon('close') + '</button></div>' +
      '<div class="modal-body">' + lostRows(t) + '</div>');
  }
  function acceptDialog() {
    var t = totals(currentReport()), r = currentReport();
    openDialog('accept-dialog', '<div class="modal-head"><h2 id="modal-title" tabindex="-1" data-autofocus>Accept ' + t.lost.length + ' lost items and reset baseline?</h2>' +
      '<button type="button" class="btn btn-ghost" id="modal-close" aria-label="Close">' + icon('close') + '</button></div>' +
      '<div class="modal-body"><p class="warn">The CI gate will pass with less coverage. The baseline moves to <code>' + esc(r.run.sha || r.run.id) + '</code> and these items are no longer tracked as regressions. Only maintainers can do this; it is recorded in the audit log and can be undone.</p>' +
      '<p class="who" id="accept-who">' + icon('check') + 'Signed in as a maintainer (you can accept)</p>' +
      '<button type="button" class="link tap" id="btn-toggle-items" aria-expanded="false" aria-controls="accept-items">Show ' + t.lost.length + ' items</button>' +
      '<div id="accept-items" hidden>' + lostRows(t) + '</div>' +
      '<label class="field" for="accept-reason">Reason (required)</label>' +
      '<textarea id="accept-reason" rows="3" placeholder="Why is losing these tests acceptable?" aria-describedby="accept-help"></textarea></div>' +
      '<div class="modal-foot"><span class="help" id="accept-help">Enter a reason to continue</span><button type="button" class="btn btn-outline" id="modal-cancel">Cancel</button>' +
      '<button type="button" class="btn btn-primary" id="btn-confirm-accept" disabled>Accept and reset baseline</button></div>');
  }

  function cancelDialog() {
    openDialog('cancel-dialog', '<div class="modal-head"><h2 id="modal-title">Cancel this run?</h2>' +
      '<button type="button" class="btn btn-ghost" id="modal-close" aria-label="Close">' + icon('close') + '</button></div>' +
      '<div class="modal-body"><p class="warn">61 of 142 checks are done. If you cancel, those results are discarded and the last recorded run stays as it is.</p></div>' +
      '<div class="modal-foot"><button type="button" class="btn btn-primary" id="btn-keep-run" data-autofocus>Keep running</button>' +
      '<button type="button" class="btn btn-outline" id="btn-confirm-cancel">Cancel run</button></div>');
  }

  /* ---------- drawer ---------- */
  var drawer = document.getElementById('drawer'), scrim = document.getElementById('scrim');
  var lastFocus = null;

  function currentReport() {
    return { 'regression-flagged': D.reports.regression, 'many-items': D.reports.many }[state.state] || D.reports.regular;
  }
  function findSurface(kind) {
    return currentReport().surfaces.filter(function (s) { return s.kind === kind; })[0];
  }

  function itemRow(i, ucName) {
    var cls = i.regressed ? 'regressed' : i.tested ? 'tested' : 'untested';
    var ic = i.regressed ? 'lost' : i.tested ? 'check' : 'circle';
    var sub = i.regressed ? 'Covered at baseline, not reached by this run'
      : i.tested ? i.test_id : 'No test reaches it yet';
    if (ucName) sub = ucName + ' · ' + sub;
    var label = i.regressed ? 'Lost since baseline' : i.tested ? 'Tested' : 'Untested';
    return '<li class="item ' + cls + '" id="item-' + esc(i.id) + '">' + icon(ic) +
      '<span><span class="sr-only">' + label + ': </span><span class="item-name">' + esc(i.name) + '</span>' +
      (i.regressed ? '<span class="chip bad">Lost</span>' : i.added ? '<span class="chip ok">New</span>' : '') +
      '<span class="item-sub">' + esc(sub) + '</span></span></li>';
  }

  function match(i) { return !state.query || i.name.toLowerCase().indexOf(state.query.toLowerCase()) !== -1; }

  function drawerBody(s) {
    var st = stats(s);
    if (state.tab === 'untested') {
      var list = st.items.filter(function (i) { return !i.tested && match(i); });
      if (!list.length) return '<p class="none">' + (state.query ? 'No untested item matches “' + esc(state.query) + '”.' : 'Every item on this surface has a test.') + '</p>';
      var lost = list.filter(function (i) { return i.regressed; });
      var rest = list.filter(function (i) { return !i.regressed; });
      var ucOf = {};
      s.use_cases.forEach(function (u) { u.items.forEach(function (i) { ucOf[i.id] = u.name; }); });
      return (lost.length ? '<h3 class="group-label">Lost since baseline (' + lost.length + ')</h3><ul class="flat">' + lost.map(function (i) { return itemRow(i, ucOf[i.id]); }).join('') + '</ul>' : '') +
        (rest.length ? '<h3 class="group-label">Never tested (' + rest.length + ')</h3><ul class="flat">' + rest.map(function (i) { return itemRow(i, ucOf[i.id]); }).join('') + '</ul>' : '');
    }
    var few = s.use_cases.length <= 8;
    var html = s.use_cases.map(function (u) {
      var items = u.items.filter(match);
      if (!items.length) return '';
      var cov = u.items.filter(function (i) { return i.tested; }).length;
      var hasLost = u.items.some(function (i) { return i.regressed; });
      var open = state.query || hasLost || (few && cov < u.items.length);
      return '<details class="uc" id="' + esc(s.kind + '-' + u.id) + '"' + (open ? ' open' : '') + '><summary>' + icon('chevron', 'chev') +
        '<span class="uc-name">' + esc(u.name) + (hasLost ? ' <span class="chip bad">Lost</span>' : '') + '</span>' +
        '<span class="uc-count">' + cov + ' / ' + u.items.length + '</span>' +
        '<span class="bar' + (hasLost ? ' bad' : '') + '" aria-hidden="true"><span style="width:' + pct(cov, u.items.length).toFixed(1) + '%"></span></span></summary>' +
        '<ul class="items">' + items.map(function (i) { return itemRow(i); }).join('') + '</ul></details>';
    }).join('');
    return html || '<p class="none">No item matches “' + esc(state.query) + '”.</p>';
  }

  function renderDrawer() {
    var s = state.surface && findSurface(state.surface);
    if (!s) { closeDrawer(true); return; }
    var st = stats(s), r = currentReport();
    drawer.innerHTML =
      '<div class="drawer-head"><span class="grab" aria-hidden="true"></span>' +
      '<div class="drawer-title-row">' + icon(s.kind) + '<h2 id="drawer-title">' + esc(s.label) + '</h2>' +
      '<button type="button" class="btn btn-ghost" id="drawer-close" aria-label="Close">' + icon('close') + '</button></div>' +
      '<div class="drawer-stats">' + gauge(s, 56, st.lost.length > 0) + '<span><strong>' + s.covered + ' / ' + s.total + '</strong> covered</span>' + deltaChip(st.delta, st.lost.length) +
      (s.baseline_total != null ? '<span>baseline ' + s.baseline_covered + ' / ' + s.baseline_total + '</span>' : '<span>no baseline yet</span>') + '</div>' +
      '<div class="drawer-tools"><div class="seg" role="tablist" aria-label="View">' +
      '<button type="button" role="tab" id="tab-usecases" aria-selected="' + (state.tab !== 'untested') + '" aria-controls="drawer-body">Use cases (' + s.use_cases.length + ')</button>' +
      '<button type="button" role="tab" id="tab-untested" aria-selected="' + (state.tab === 'untested') + '" aria-controls="drawer-body">Untested (' + st.untested + ')</button></div>' +
      '<label class="search">' + icon('search') + '<span class="sr-only">Filter items</span><input id="drawer-search" type="search" placeholder="Filter items" autocomplete="off" value="' + esc(state.query) + '"></label></div></div>' +
      '<div class="drawer-body" id="drawer-body" role="tabpanel">' + drawerBody(s) + '</div>' +
      '<div class="drawer-foot"><span>Run <code>' + esc(r.run.sha || r.run.id) + '</code> vs baseline <code>' + esc(r.baseline.sha) + '</code></span>' +
      '<button type="button" class="btn btn-outline" id="btn-copy-untested">' + icon('copy') + 'Copy untested</button></div>';
    drawer.hidden = false; scrim.hidden = false;
    document.querySelectorAll('.card').forEach(function (c) { c.setAttribute('aria-expanded', String(c.dataset.open === s.kind)); });
  }

  function openDrawer(kind, from) {
    lastFocus = from || document.activeElement;
    state.surface = kind; state.tab = 'usecases'; state.query = '';
    writeHash();
    renderDrawer();
    var b = document.getElementById('drawer-close'); if (b) b.focus();
  }
  function closeDrawer(silent) {
    drawer.hidden = true; scrim.hidden = true; drawer.innerHTML = '';
    var kind = state.surface;
    state.surface = null;
    document.querySelectorAll('.card').forEach(function (c) { c.setAttribute('aria-expanded', 'false'); });
    if (!silent) {
      writeHash();
      var back = (lastFocus && document.body.contains(lastFocus)) ? lastFocus : document.getElementById('card-' + kind);
      if (back) back.focus();
    }
  }

  /* ---------- state + hash ---------- */
  var STATES = ['empty', 'loading', 'error', 'many-items', 'regression-flagged'];
  var state = { accepted: null, state: null, surface: null, tab: 'usecases', query: '' };
  function norm(v) { return String(v || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''); }

  function readHash() {
    var h = {};
    location.hash.replace(/^#/, '').split('&').forEach(function (kv) {
      var p = kv.split('='); if (p[0]) h[decodeURIComponent(p[0])] = decodeURIComponent(p[1] || '');
    });
    var st = norm(h.state);
    var ns = STATES.indexOf(st) !== -1 ? st : null;
    if (ns !== state.state) state.accepted = null;
    state.state = ns;
    state.surface = h.surface ? norm(h.surface) : null;
  }
  function writeHash() {
    var h = '#screen=coverage-gauges-page' + (state.state ? '&state=' + state.state : '') + (state.surface ? '&surface=' + state.surface : '');
    if (location.hash !== h) history.replaceState(null, '', h);
    markSwitcher();
  }

  var page = document.getElementById('page'), content = document.getElementById('content');
  function render() {
    if (state.state) page.setAttribute('data-state', state.state); else page.removeAttribute('data-state');
    content.setAttribute('aria-busy', String(state.state === 'loading'));
    var s = state.state;
    content.innerHTML = s === 'empty' ? emptyView()
      : s === 'loading' ? loadingView()
      : s === 'error' ? errorView()
      : dashboard(currentReport());
    var runBtn = document.getElementById('btn-run');
    runBtn.disabled = s === 'loading';
    runBtn.lastElementChild.textContent = s === 'loading' ? 'Running…' : 'Run e2e now';
    var canDrawer = !s || s === 'many-items' || s === 'regression-flagged';
    if (state.surface && canDrawer) renderDrawer(); else closeDrawer(true);
    markSwitcher();
  }

  function go(st) {
    state.state = st; state.surface = null; state.accepted = null;
    writeHash(); render();
  }

  /* ---------- actions ---------- */
  var toastEl = document.getElementById('toast'), toastT = 0;
  function toast(msg) {
    toastEl.textContent = msg; toastEl.hidden = false;
    clearTimeout(toastT); toastT = setTimeout(function () { toastEl.hidden = true; }, 2600);
  }
  function copy(text, msg) {
    try { if (navigator.clipboard) navigator.clipboard.writeText(text).catch(function () {}); } catch (e) { /* demo */ }
    toast(msg);
  }
  var runT = 0;
  function runNow() {
    go('loading');
    clearTimeout(runT);
    runT = setTimeout(function () { if (state.state === 'loading') { go(null); toast('Run finished: 142/142 passed, no regression'); } }, 1600);
  }

  document.addEventListener('click', function (e) {
    var t = e.target.closest('button, a');
    if (!t) { if (e.target === scrim) closeDrawer(); else if (e.target === dlg) closeDialog(); return; }
    var open = t.getAttribute('data-open');
    if (open) { closeDialog(true); openDrawer(open, t.classList.contains('card') ? t : document.getElementById('card-' + open)); return; }
    switch (t.id) {
      case 'drawer-close': closeDrawer(); break;
      case 'btn-run': case 'btn-run-empty': runNow(); break;
      case 'btn-retry': go('loading'); clearTimeout(runT); runT = setTimeout(function () { if (state.state === 'loading') go(null); }, 1200); break;
      case 'btn-last-good': go(null); toast('Showing the last good run'); break;
      case 'btn-copy-cli': case 'btn-copy-empty': copy('mifal e2e run', 'Copied: mifal e2e run'); break;
      case 'btn-accept-baseline': acceptDialog(); break;
      case 'btn-review-regression': reviewDialog(); break;
      case 'modal-close': case 'modal-cancel': closeDialog(); break;
      case 'btn-confirm-accept':
        var rs = document.getElementById('accept-reason').value.trim();
        if (!rs) break;
        state.accepted = rs; closeDialog(true); render();
        var au = document.getElementById('btn-undo-accept'); if (au) au.focus();
        toast('Baseline reset. Undo is available on the page'); break;
      case 'btn-undo-accept': state.accepted = null; render(); toast('Baseline restored'); break;
      case 'btn-cancel-run': cancelDialog(); break;
      case 'btn-keep-run': closeDialog(); break;
      case 'btn-confirm-cancel': closeDialog(true); clearTimeout(runT); go(null); toast('Run cancelled. 61 partial results discarded'); break;
      case 'btn-toggle-items':
        var ai = document.getElementById('accept-items'), sh = ai.hidden;
        ai.hidden = !sh; t.setAttribute('aria-expanded', String(sh));
        t.textContent = (sh ? 'Hide ' : 'Show ') + totals(currentReport()).lost.length + ' items'; break;
      case 'btn-more-lost':
        var mo = document.getElementById('lost-more'), ex = mo.hidden;
        mo.hidden = !ex; t.setAttribute('aria-expanded', String(ex));
        t.textContent = ex ? 'Show fewer' : 'and ' + t.getAttribute('data-n') + ' more'; break;
      case 'tab-usecases': case 'tab-untested':
        state.tab = t.id === 'tab-untested' ? 'untested' : 'usecases'; renderDrawer();
        var tb = document.getElementById(t.id); if (tb) tb.focus(); break;
      case 'btn-copy-untested':
        var s = findSurface(state.surface);
        var list = stats(s).items.filter(function (i) { return !i.tested; }).map(function (i) { return i.name; });
        copy(list.join('\n'), 'Copied ' + list.length + ' untested items'); break;
      case 'switcher-toggle':
        var l = document.getElementById('switcher-list');
        l.hidden = !l.hidden; t.setAttribute('aria-expanded', String(!l.hidden)); break;
      case 'brand': e.preventDefault(); go(null); break;
    }
  });

  document.addEventListener('input', function (e) {
    if (e.target.id === 'accept-reason') { var ok = !!e.target.value.trim(); document.getElementById('btn-confirm-accept').disabled = !ok; document.getElementById('accept-help').hidden = ok; return; }
    if (e.target.id !== 'drawer-search') return;
    state.query = e.target.value;
    var s = findSurface(state.surface);
    document.getElementById('drawer-body').innerHTML = drawerBody(s);
  });

  document.addEventListener('keydown', function (e) {
    if (dlg) {
      if (e.key === 'Escape') { e.preventDefault(); closeDialog(); return; }
      if (e.key === 'Tab') {
        var df = dlg.querySelectorAll('button:not([disabled]), textarea');
        var d0 = df[0], d1 = df[df.length - 1];
        if (e.shiftKey && document.activeElement === d0) { e.preventDefault(); d1.focus(); }
        else if (!e.shiftKey && document.activeElement === d1) { e.preventDefault(); d0.focus(); }
      }
      return;
    }
    if (drawer.hidden) return;
    if (e.key === 'Escape') { e.preventDefault(); closeDrawer(); return; }
    if (e.key === 'Tab') {
      var f = drawer.querySelectorAll('button, input, summary, [href]');
      if (!f.length) return;
      var first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
      else if (!drawer.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
    }
  });

  function markSwitcher() {
    var cur = location.hash;
    document.querySelectorAll('#switcher-list a').forEach(function (a) {
      if (a.getAttribute('href') === cur) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
  }

  window.addEventListener('hashchange', function () { readHash(); render(); });
  readHash();
  render();
})();
