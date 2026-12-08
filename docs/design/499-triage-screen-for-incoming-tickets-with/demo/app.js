/* Triage demo, option B: card-by-card triage wizard + a filterable list for bulk work. */
(function () {
  'use strict';
  var D = window.TRIAGE_DATA;
  var LOAD = Date.now();
  function now() { return Date.parse(D.now) + (Date.now() - LOAD); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function clone(x) { return JSON.parse(JSON.stringify(x)); }
  function slug(s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, ''); }

  /* ---------- icons (local, stroke 24px) ---------- */
  var P = {
    'arrow-left': 'M19 12H5M12 19l-7-7 7-7', 'arrow-right': 'M5 12h14M12 5l7 7-7 7',
    external: 'M14 3h7v7M10 14 21 3M21 14v5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5',
    undo: 'M9 14 4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3', skip: 'M5 4l10 8-10 8V4zM19 5v14',
    check: 'M20 6 9 17l-5-5', x: 'M18 6 6 18M6 6l12 12',
    bell: 'M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0',
    sparkle: 'M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3zM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z',
    alert: 'M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z',
    clock: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 6v6l4 2', search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3',
    inbox: 'M22 12h-6l-2 3h-4l-2-3H2M5.5 5.1 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.5-6.9A2 2 0 0 0 16.8 4H7.2a2 2 0 0 0-1.7 1.1z',
    refresh: 'M21 12a9 9 0 0 1-15.5 6.2L3 16M3 12a9 9 0 0 1 15.5-6.2L21 8M21 3v5h-5M3 21v-5h5',
    issue: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2z',
    play: 'M6 4l14 8-14 8V4z', layers: 'M12 2 2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5',
    'party': 'M5.8 11.3 2 22l10.7-3.8M4 3h.01M22 8h.01M15 2h.01M22 20h.01M22 2l-2.2.7a2.9 2.9 0 0 0-1.9 3.3c.2 1-.6 2-1.6 2H15',
    sliders: 'M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6'
  };
  function ic(name, cls) {
    return '<svg class="ic ' + (cls || '') + '" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" ' +
      'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="' + P[name] + '"/></svg>';
  }

  /* ---------- helpers ---------- */
  var BOARDS = {}; D.boards.forEach(function (b) { BOARDS[b.id] = b; });
  var PRIO = {}; D.priorities.forEach(function (p) { PRIO[p.id] = p; });
  function key(t) { return t.repo + '#' + t.number; }
  function shortRepo(r) { return r.split('/')[1]; }
  function age(iso) {
    var m = Math.max(0, Math.round((now() - Date.parse(iso)) / 60000));
    if (m < 1) return 'just now';
    if (m < 60) return m + 'm';
    if (m < 1440) return Math.floor(m / 60) + 'h';
    return Math.floor(m / 1440) + 'd';
  }
  function ageMin(iso) { return (now() - Date.parse(iso)) / 60000; }
  function pct(c) { return Math.round(c * 100) + '%'; }
  function confWord(c) { return c >= 0.8 ? 'High' : c >= 0.6 ? 'Medium' : c >= 0.3 ? 'Low' : 'Unlikely'; }
  function byNewest(a, b) { return Date.parse(b.created_at) - Date.parse(a.created_at); }

  /* ---------- app state ---------- */
  var SCREENS = {
    'triage-list': ['default', 'empty', 'loading', 'error', 'many-items', 'ticket-with-no-suggestion'],
    'ticket-detail-triage': ['suggestion-present', 'no-suggestion', 'saving', 'error'],
    'recently-triaged': ['populated', 'empty', 'undo-in-progress-or-failed'],
    'board-view': ['default']
  };
  var SHORT_REASON = { unavailable: 'Haiku unavailable', slow: 'Haiku too slow', unsure: 'Haiku unsure' };
  var MIN_RUNNER = 0.1, SAVE_TIMEOUT_MS = 10000;
  var saveTimer = null;
  var S;
  function reset() {
    S = {
      screen: 'triage-list', tickets: clone(D.tickets).sort(byNewest), recent: clone(D.recent), incoming: clone(D.incoming),
      filters: { repo: 'all', age: 'all', suggestion: 'all', q: '' }, selected: {}, shown: 25, bulkBoard: '',
      loading: false, loadError: false, queue: [], pos: 0, step: 0, draft: null, saving: false, saveError: false,
      history: [], triagedRun: 0, skippedRun: 0, boardQuery: '', bodyOpen: false, switcherOpen: false,
      bellOpen: false, bulkConfirm: false, retried: false
    };
  }
  reset();

  function ticketByKey(k) { for (var i = 0; i < S.tickets.length; i++) if (key(S.tickets[i]) === k) return S.tickets[i]; return null; }
  function current() { return S.queue[S.pos] ? ticketByKey(S.queue[S.pos]) : null; }
  function filtered() {
    var f = S.filters, q = f.q.trim().toLowerCase();
    return S.tickets.filter(function (t) {
      if (f.repo !== 'all' && t.repo !== f.repo) return false;
      var a = ageMin(t.created_at);
      if (f.age === '1h' && a > 60) return false;
      if (f.age === '24h' && a > 1440) return false;
      if (f.age === '7d' && a > 10080) return false;
      if (f.age === 'older' && a <= 10080) return false;
      if (f.suggestion === 'none' && t.suggestion) return false;
      if (f.suggestion === 'has' && !t.suggestion) return false;
      if (q && (t.title + ' ' + t.number + ' ' + t.repo).toLowerCase().indexOf(q) < 0) return false;
      return true;
    });
  }
  function initDraft() {
    var t = current();
    S.draft = t ? { board: t.suggestion ? t.suggestion.board : null, priority: 'normal', labels: t.labels.slice() } : null;
    S.step = 0; S.boardQuery = ''; S.bodyOpen = false; S.saveError = false;
  }
  function settle() { while (S.pos < S.queue.length && !ticketByKey(S.queue[S.pos])) S.pos++; }
  function startQueue(keys, at) {
    S.queue = keys.slice(); S.pos = Math.max(0, at || 0); S.triagedRun = 0; S.skippedRun = 0; S.history = [];
    settle(); initDraft(); go('ticket-detail-triage');
  }

  /* ---------- derived state (what data-state shows) ---------- */
  function derivedState() {
    if (S.screen === 'board-view') return 'default';
    if (S.screen === 'triage-list') {
      if (S.loading) return 'loading';
      if (S.loadError) return 'error';
      if (!S.tickets.length) return 'empty';
      if (S.filters.suggestion === 'none') return 'ticket-with-no-suggestion';
      if (S.tickets.length >= 50) return 'many-items';
      return 'default';
    }
    if (S.screen === 'ticket-detail-triage') {
      var t = current();
      if (!t) return 'done';
      if (S.saving) return 'saving';
      if (S.saveError) return 'error';
      return t.suggestion ? 'suggestion-present' : 'no-suggestion';
    }
    if (!S.recent.length) return 'empty';
    if (S.recent.some(function (r) { return r.undo === 'pending' || r.undo === 'failed'; })) return 'undo-in-progress-or-failed';
    return 'populated';
  }
  function syncHash() {
    var st = derivedState();
    var h = '#screen=' + S.screen + (st !== 'default' && st !== 'done' ? '&state=' + st : '');
    if (location.hash !== h) history.replaceState(null, '', h);
  }

  /* ---------- hash → screen + state ---------- */
  function match(list, want) {
    if (!want) return null;
    for (var i = 0; i < list.length; i++) if (list[i] === want) return list[i];
    var wt = want.split('-'), best = null, bestScore = 0;
    function tok(n) { return n.split('-'); }
    list.forEach(function (n) {
      var nt = tok(n), score = 0;
      if (want.indexOf(n) === 0) score = 100 + nt.length;                       // long brief wording starts with the name
      else if (n.indexOf(want) === 0) score = 80 - nt.length;                   // a short name is the start of ours
      else if (nt.every(function (t) { return wt.indexOf(t) >= 0; })) score = 60 + nt.length; // all our words appear
      else if (wt.every(function (t) { return nt.indexOf(t) >= 0; })) score = 40 - nt.length; // "no suggestion" ⊂ "ticket with no suggestion"
      if (score > bestScore) { bestScore = score; best = n; }
    });
    return best;
  }
  /* keyword fallback: the brief's long state names ("many items with filters and bulk actions", "empty first use") */
  var KEYWORDS = {
    'triage-list': [['many', 'many-items'], ['bulk', 'many-items'], ['filter', 'many-items'], ['no-suggestion', 'ticket-with-no-suggestion'],
      ['without', 'ticket-with-no-suggestion'], ['empty', 'empty'], ['caught', 'empty'], ['load', 'loading'], ['error', 'error'], ['fail', 'error']],
    'ticket-detail-triage': [['no-suggestion', 'no-suggestion'], ['manual', 'no-suggestion'], ['pick', 'no-suggestion'], ['saving', 'saving'],
      ['error', 'error'], ['fail', 'error'], ['suggest', 'suggestion-present']],
    'recently-triaged': [['empty', 'empty'], ['first', 'empty'], ['undo', 'undo-in-progress-or-failed'], ['fail', 'undo-in-progress-or-failed'], ['pending', 'undo-in-progress-or-failed']]
  };
  function keywordState(screen, want) {
    var list = KEYWORDS[screen] || [];
    for (var i = 0; i < list.length; i++) if (want.indexOf(list[i][0]) >= 0) return list[i][1];
    return null;
  }
  function applyHash() {
    var p = {};
    location.hash.replace(/^#/, '').split('&').forEach(function (kv) {
      var i = kv.indexOf('='); if (i > 0) p[decodeURIComponent(kv.slice(0, i))] = slug(decodeURIComponent(kv.slice(i + 1)));
    });
    var screen = match(Object.keys(SCREENS), p.screen) ||
      (p.screen && p.screen.indexOf('ticket') === 0 ? 'ticket-detail-triage' : p.screen && p.screen.indexOf('recent') === 0 ? 'recently-triaged' : p.screen && p.screen.indexOf('board') === 0 ? 'board-view' : 'triage-list');
    var state = match(SCREENS[screen], p.state) || keywordState(screen, p.state || '') || SCREENS[screen][0];
    var open = S.switcherOpen;
    reset();
    S.switcherOpen = open;
    S.screen = screen;
    if (screen === 'triage-list') {
      if (state === 'empty') { S.tickets = []; S.incoming = []; }
      if (state === 'loading') S.loading = true;
      if (state === 'error') S.loadError = true;
      if (state === 'many-items') {
        S.tickets = S.tickets.concat(clone(D.many)).sort(byNewest);
        S.tickets.slice(0, 3).forEach(function (t) { S.selected[key(t)] = true; });
      }
      if (state === 'ticket-with-no-suggestion') S.filters.suggestion = 'none';
    } else if (screen === 'ticket-detail-triage') {
      var keys = S.tickets.map(key), at = 0;
      if (state === 'no-suggestion') at = S.tickets.findIndex(function (t) { return !t.suggestion; });
      S.queue = keys; S.pos = Math.max(0, at); initDraft();
      if (state === 'saving' || state === 'error') {
        S.step = 2; S.draft.priority = 'high';
        if (S.draft.labels.indexOf('regression') < 0) S.draft.labels.push('regression');
        if (state === 'saving') { S.saving = true; armSaveTimeout(); } else { S.saveError = true; S.focusError = true; }
      }
      if (state === 'suggestion-present') { S.history = [{ rec: null, demo: true }]; }
    } else {
      if (state === 'empty') S.recent = [];
      if (state === 'undo-in-progress-or-failed') {
        S.recent[0].undo = 'pending';
        S.recent[1].undo = 'failed'; S.recent[1].undo_error = D.errors.undo.detail;
      }
    }
    render(true);
  }

  /* ---------- rendering: shared ---------- */
  function sugChip(t) {
    if (!t.suggestion) {
      var why = SHORT_REASON[t.suggestion_status] || 'No suggestion';
      return '<span class="chip chip--none" title="' + esc(D.reasons[t.suggestion_status] || '') + '">' + ic('alert') +
        '<span class="chip__txt">No suggestion · ' + esc(why) + '</span></span>';
    }
    var s = t.suggestion;
    return '<span class="chip chip--sug" title="' + esc(BOARDS[s.board].name) + '">' + ic('sparkle') + '<span class="chip__txt">' + esc(BOARDS[s.board].name) +
      '</span> <span class="chip__conf">' + pct(s.confidence) + '</span></span>';
  }
  function meter(c) {
    return '<span class="meter" role="img" aria-label="Confidence ' + pct(c) + '"><span style="width:' + pct(c) + '"></span></span>';
  }
  function labelChips(ls, max) {
    var shown = max && ls.length > max ? ls.slice(0, max) : ls;
    return shown.map(function (l) { return '<span class="tag" title="' + esc(l) + '">' + esc(l) + '</span>'; }).join('') +
      (shown.length < ls.length ? '<span class="tag tag--more" title="' + esc(ls.slice(max).join(', ')) + '">+' + (ls.length - max) + ' more</span>' : '');
  }

  /* ---------- Triage list ---------- */
  function viewList() {
    var st = derivedState();
    var head = '<div class="page-head" id="list-head"><div><h1>Triage</h1><p class="muted">New GitHub issues from your connected repos. ' +
      'Each one has a board suggestion from Haiku; nothing is assigned until you confirm.</p></div>';
    if (st === 'loading') {
      head += '<div class="queue-cta" aria-hidden="true"><span class="skel skel--count"></span><span class="skel skel--cta"></span></div>';
    } else if (st === 'error' || st === 'empty') {
      head += '<div class="queue-cta"><div class="queue-count" id="queue-count"><strong>' + S.tickets.length + '</strong> untriaged' +
        (st === 'error' ? ' <span class="muted">(last loaded)</span>' : '') + '</div></div>';
    }
    if (st === 'default' || st === 'many-items' || st === 'ticket-with-no-suggestion') {
      var n = filtered().length;
      head += '<div class="queue-cta"><div class="queue-count" id="queue-count"><strong>' + S.tickets.length + '</strong> untriaged</div>' +
        '<button class="btn btn--primary btn--lg" id="start-triage" data-action="start"' + (n ? '' : ' disabled') + '>' + ic('play') +
        'Triage ' + (n === S.tickets.length ? 'all ' + n : n + ' filtered') + ' one by one</button></div>';
    }
    head += '</div>';
    var body = '';
    if (st === 'loading') {
      body = '<div class="filters" aria-hidden="true"><span class="skel skel--input"></span><span class="skel skel--select"></span><span class="skel skel--select"></span><span class="skel skel--select"></span></div>' +
        '<div class="list-card" aria-busy="true" aria-label="Loading untriaged issues"><div class="list-head" aria-hidden="true"><span class="skel skel--box"></span><span class="skel skel--short"></span></div>' +
        [1, 2, 3, 4, 5, 6].map(function () {
          return '<div class="row row--skel"><span class="skel skel--box"></span><span class="skel-col"><span class="skel skel--line"></span>' +
            '<span class="skel skel--short"></span></span><span class="skel skel--chip"></span></div>';
        }).join('') + '</div><p class="muted center small" role="status">Loading new issues from 4 repos…</p>';
    } else if (st === 'error') {
      var e = D.errors.list;
      body = '<div class="alert alert--error" role="alert" id="list-error" tabindex="-1">' + ic('alert') + '<div><strong>Couldn’t load untriaged issues</strong>' +
        '<p>' + esc(e.detail) + '</p><p class="muted small">Mifal retries by itself in ' + e.retry_after_s + ' s.' +
        (S.tickets.length ? ' Showing the last loaded list below.' : '') + '</p></div>' +
        '<button class="btn" id="retry-load" data-action="retry-load">' + ic('refresh') + 'Retry now</button></div>' +
        (S.tickets.length ? '<div class="list-card list-card--stale" id="stale-list" aria-label="Last loaded issues"><ul class="rows">' + S.tickets.slice(0, 4).map(function (t) {
          return '<li class="row"><span></span><span class="row__main"><span class="row__title">' + esc(t.title) + '</span><span class="row__meta">' + esc(shortRepo(t.repo)) + ' #' + t.number + '</span></span></li>';
        }).join('') + '</ul></div>' : '');
    } else if (st === 'empty') {
      body = '<section class="empty" id="all-triaged">' + '<div class="empty__ic">' + ic('check') + '</div>' +
        '<h2>All caught up</h2><p class="muted">No untriaged issues in your 4 connected repos. New issues show up here, ' +
        'and you get a notification when they arrive.</p></section>' +
        '<section class="section" id="empty-recent"><div class="section__head"><h2>Recently triaged</h2>' +
        '<a href="#screen=recently-triaged" data-action="nav" data-screen="recently-triaged" class="link">See all</a></div>' +
        recentList(S.recent.slice(0, 4), true) + '</section>';
    } else {
      body = newBanner() + filterBar() + bulkBar() + ticketList();
    }
    return '<div class="page" data-screen="triage-list" data-state="' + st + '" id="screen-triage-list">' + head + body + '</div>';
  }
  function newBanner() {
    if (!S.incoming.length) return '';
    return '<button class="new-banner" id="new-banner" data-action="show-new">' + ic('bell') + S.incoming.length +
      ' new issues arrived · Show them</button>';
  }
  function filterBar() {
    var f = S.filters;
    function opt(v, l, cur) { return '<option value="' + esc(v) + '"' + (v === cur ? ' selected' : '') + '>' + esc(l) + '</option>'; }
    return '<div class="filters" id="filters" role="search">' +
      '<label class="field field--search">' + ic('search') + '<span class="sr-only">Search issues</span>' +
      '<input id="f-q" type="search" placeholder="Search title or #number" value="' + esc(f.q) + '" data-filter="q"></label>' +
      '<label class="field"><span class="field__l">Repo</span><select id="f-repo" data-filter="repo">' + opt('all', 'All repos', f.repo) +
      D.repos.map(function (r) { return opt(r, shortRepo(r), f.repo); }).join('') + '</select></label>' +
      '<label class="field"><span class="field__l">Age</span><select id="f-age" data-filter="age">' + opt('all', 'Any age', f.age) +
      opt('1h', 'Last hour', f.age) + opt('24h', 'Last 24 hours', f.age) + opt('7d', 'Last 7 days', f.age) + opt('older', 'Older than 7 days', f.age) +
      '</select></label>' +
      '<label class="field"><span class="field__l">Suggestion</span><select id="f-sug" data-filter="suggestion">' + opt('all', 'All', f.suggestion) +
      opt('has', 'Has a suggestion', f.suggestion) + opt('none', 'No suggestion', f.suggestion) + '</select></label>' +
      '</div>';
  }
  function selKeys() { return Object.keys(S.selected).filter(function (k) { return S.selected[k] && ticketByKey(k); }); }
  function bulkBar() {
    var ks = selKeys(); if (!ks.length) return '';
    var withSug = ks.filter(function (k) { return ticketByKey(k).suggestion; }).length;
    return '<div class="bulk" id="bulk-bar" role="region" aria-label="Bulk actions"><strong>' + ks.length + ' selected</strong>' +
      '<button class="btn btn--primary" id="bulk-triage" data-action="bulk-triage">' + ic('play') + 'Triage selected</button>' +
      '<label class="field field--inline"><span class="sr-only">Board for selected</span><select id="bulk-board">' +
      '<option value="">Assign board…</option>' + (withSug ? '<option value="__sug"' + (S.bulkBoard === '__sug' ? ' selected' : '') +
      '>Each one’s Haiku pick (' + withSug + ')</option>' : '') +
      D.boards.map(function (b) { return '<option value="' + b.id + '"' + (S.bulkBoard === b.id ? ' selected' : '') + '>' + esc(b.name) + '</option>'; }).join('') +
      '</select></label><button class="btn" id="bulk-apply" data-action="bulk-apply"' + (S.bulkBoard ? '' : ' disabled') + '>Apply</button>' +
      '<button class="btn btn--ghost" id="bulk-clear" data-action="bulk-clear">Clear</button>' + bulkConfirm(ks, withSug) + '</div>';
  }
  function bulkConfirm(ks, withSug) {
    if (!S.bulkConfirm || !S.bulkBoard) return '';
    var each = S.bulkBoard === '__sug', n = each ? withSug : ks.length, skipped = ks.length - n;
    return '<div class="bulk__confirm" id="bulk-confirm" role="alert"><span>Move <strong>' + n + '</strong> issue' + (n === 1 ? '' : 's') + ' to ' +
      (each ? 'their Haiku picks' : esc(BOARDS[S.bulkBoard].name)) + ' at normal priority?' +
      (skipped ? ' ' + skipped + ' with no suggestion will be skipped.' : '') + '</span>' +
      '<button class="btn btn--primary" id="bulk-confirm-yes" data-action="bulk-confirm"' + (n ? '' : ' disabled') + '>Confirm</button>' +
      '<button class="btn" id="bulk-confirm-no" data-action="bulk-cancel">Cancel</button></div>';
  }
  function ticketList() {
    var list = filtered();
    if (!list.length) {
      return '<div class="list-card"><div class="no-match">' + ic('search') + '<p>No issues match these filters.</p>' +
        '<button class="btn" data-action="clear-filters" id="clear-filters">Clear filters</button></div></div>';
    }
    var shown = list.slice(0, S.shown);
    var allSel = shown.every(function (t) { return S.selected[key(t)]; });
    var html = '<div class="list-card" id="ticket-list"><div class="list-head"><label class="check"><input type="checkbox" id="select-all" data-action="select-all"' +
      (allSel ? ' checked' : '') + '><span class="sr-only">Select all shown</span></label><span>' + list.length + ' issue' + (list.length === 1 ? '' : 's') +
      (S.filters.suggestion === 'none' ? ' without a suggestion: pick a board by hand' : '') + '</span><span class="list-head__r">Suggestion</span></div><ul class="rows">';
    shown.forEach(function (t) {
      var k = key(t);
      html += '<li class="row' + (S.selected[k] ? ' row--sel' : '') + (t.suggestion ? '' : ' row--nosug') + '" data-state="' + (t.suggestion ? 'suggestion-present' : 'ticket-with-no-suggestion') + '">' +
        '<label class="check"><input type="checkbox" data-action="select" data-key="' + esc(k) + '" id="sel-' + slug(k) + '"' + (S.selected[k] ? ' checked' : '') +
        '><span class="sr-only">Select ' + esc(t.title) + '</span></label>' +
        '<button class="row__main" data-action="open" data-key="' + esc(k) + '" id="open-' + slug(k) + '">' +
        '<span class="row__title">' + esc(t.title) + '</span><span class="row__meta">' + ic('issue') + esc(shortRepo(t.repo)) + ' #' + t.number +
        ' · ' + ic('clock') + age(t.created_at) + (t.author ? ' · ' + esc(t.author) : '') + '</span></button>' +
        '<span class="row__sug">' + sugChip(t) + '</span></li>';
    });
    html += '</ul>';
    if (list.length > S.shown) html += '<div class="list-foot"><button class="btn" id="show-more" data-action="more">Show ' +
      Math.min(25, list.length - S.shown) + ' more</button><span class="muted small">Showing ' + shown.length + ' of ' + list.length + '</span></div>';
    return html + '</div>';
  }

  /* ---------- Ticket detail / triage (wizard) ---------- */
  var STEPS = ['Board', 'Priority', 'Labels'];
  function viewDetail() {
    var t = current(), st = derivedState();
    var remaining = S.queue.filter(function (k, i) { return i >= S.pos && ticketByKey(k); }).length;
    var top = '<div class="wiz-top" id="wizard-top"><button class="btn btn--ghost" id="back-to-list" data-action="nav" data-screen="triage-list">' +
      ic('arrow-left') + '<span class="hide-sm">Triage list</span></button>';
    if (t) {
      var total = S.queue.length, n = S.pos + 1;
      top += '<div class="progress" id="queue-progress"><span class="progress__t">Ticket <strong>' + n + '</strong> of ' + total +
        ' <span class="muted">· ' + remaining + ' left</span></span><span class="progress__bar" role="progressbar" aria-valuemin="0" aria-valuemax="' + total +
        '" aria-valuenow="' + (n - 1) + '" aria-label="Queue progress"><span style="width:' + Math.round((n - 1) / total * 100) + '%"></span></span></div>';
    } else top += '<span></span>';
    top += '<button class="btn btn--ghost" id="undo-last" data-action="undo-last"' + (S.history.length && !S.saving ? '' : ' disabled') +
      ' title="Undo the last triage (U)">' + ic('undo') + '<span class="hide-sm">Undo last</span></button></div>';

    if (!t) {
      return '<div class="page page--narrow" data-screen="ticket-detail-triage" data-state="done" id="screen-ticket-detail">' + top +
        '<section class="card done" id="queue-done"><div class="empty__ic">' + ic('check') + '</div><h2>Queue done</h2><p class="muted">You triaged ' +
        S.triagedRun + ' and skipped ' + S.skippedRun + '. ' + (S.tickets.length ? S.tickets.length + ' issues are still untriaged.' : 'Nothing is left to triage.') +
        '</p><div class="btn-row"><button class="btn" data-action="nav" data-screen="recently-triaged" id="done-recent">Recently triaged</button>' +
        '<button class="btn btn--primary" data-action="nav" data-screen="triage-list" id="done-list">Back to the list</button></div></section></div>';
    }

    var busy = S.saving;
    var bodyText = t.body ? '<div class="ticket__body' + (S.bodyOpen ? ' is-open' : '') + '" id="ticket-body">' + esc(t.body).replace(/\n/g, '<br>') + '</div>' +
      '<button class="link small' + (t.body.length > 160 ? ' is-long' : '') + '" data-action="toggle-body" id="toggle-body" aria-expanded="' + S.bodyOpen + '">' + (S.bodyOpen ? 'Hide description' : 'Show description') + '</button>'
      : '<p class="muted small ticket__nobody">No description.</p>';
    var ticket = '<article class="ticket" id="ticket" aria-labelledby="ticket-title">' +
      '<div class="ticket__meta"><span class="repo">' + ic('issue') + esc(t.repo) + ' <strong>#' + t.number + '</strong></span>' +
      '<a class="link small" id="issue-link" href="' + esc(t.url) + '" target="_blank" rel="noopener noreferrer">Open on GitHub' + ic('external') + '</a></div>' +
      '<h1 class="ticket__title" id="ticket-title">' + esc(t.title) + '</h1>' +
      '<p class="ticket__sub muted small">' + ic('clock') + 'Opened ' + age(t.created_at) + ' ago by ' + (t.author ? esc(t.author) : 'an unknown author') +
      (t.labels.length ? ' · ' + labelChips(t.labels, 3) : '') + '</p>' + bodyText + '</article>';

    var stepper = '<ol class="stepper" id="stepper">' + STEPS.map(function (name, i) {
      var val = i === 0 ? (S.draft.board ? BOARDS[S.draft.board].name : 'Not chosen') : i === 1 ? PRIO[S.draft.priority].name :
        (S.draft.labels.length ? S.draft.labels.length + ' label' + (S.draft.labels.length > 1 ? 's' : '') : 'None');
      var cls = i === S.step ? 'is-cur' : i < S.step ? 'is-done' : '';
      return '<li><button class="step ' + cls + '" title="' + esc(name + ': ' + val) + '" data-action="goto-step" data-step="' + i + '" id="step-' + slug(name) + '"' + (busy ? ' disabled' : '') +
        (i === S.step ? ' aria-current="step"' : '') + '><span class="step__n">' + (i < S.step ? ic('check') : i + 1) + '</span><span class="step__t">' + name +
        '<span class="step__v">' + esc(val) + '</span></span></button></li>';
    }).join('') + '</ol>';

    var panel = S.step === 0 ? stepBoard(t, busy) : S.step === 1 ? stepPriority(busy) : stepLabels(t, busy);
    var err = S.saveError ? '<div class="alert alert--error" role="alert" id="save-error" tabindex="-1">' + ic('alert') + '<div><strong>Triage not saved</strong><p>' +
      esc(D.errors.save.detail) + ' Check the ' + STEPS[S.step].toLowerCase() + ' step, then retry.</p></div><button class="btn" id="retry-save" data-action="retry-save">' + ic('refresh') + 'Retry</button></div>' : '';
    var last = S.step === 2;
    var canNext = S.step !== 0 || !!S.draft.board;
    var primary = busy ? '<span class="spinner" aria-hidden="true"></span>Saving…' : last ? ic('check') + 'Save &amp; next' :
      S.step === 0 ? ic('check') + 'Accept &amp; save' : 'Next: labels' + ic('arrow-right');
    var actions = '<div class="wiz-actions" id="wizard-actions">' +
      (busy ? '<button class="btn btn--ghost" id="cancel-save" data-action="cancel-save">Cancel</button>' :
        '<button class="btn btn--ghost" id="skip" data-action="skip" title="Skip for now (S)">' + ic('skip') + 'Skip</button>') +
      '<details class="kbd-hint hide-sm muted small"><summary>Keyboard shortcuts</summary><div class="kbd-hint__body"><span><kbd>1</kbd>–<kbd>9</kbd> pick the Nth option on this step</span>' +
      '<span><kbd>Enter</kbd> accept (when no control has focus)</span><span><kbd>S</kbd> skip · <kbd>U</kbd> undo last</span></div></details>' +
      (S.step > 0 ? '<button class="btn" id="prev-step" data-action="prev"' + (busy ? ' disabled' : '') + '>Back</button>' : '') +
      (S.step === 0 ? '<button class="btn" id="next-step" data-action="next"' + (busy || !canNext ? ' disabled' : '') + ' title="Set priority and labels first">Customise</button>' : '') +
      '<button class="btn btn--primary" id="accept-next" data-action="accept"' + (busy || !canNext ? ' disabled' : '') + (busy ? ' aria-busy="true"' : '') + '>' + primary + '</button></div>';

    return '<div class="page page--narrow" data-screen="ticket-detail-triage" data-state="' + st + '" id="screen-ticket-detail">' + top +
      '<section class="card wiz-card' + (busy ? ' is-busy' : '') + '" id="triage-card">' + ticket +
      '<div class="wiz" id="triage-panel">' + stepper + err + panel + '</div>' + actions + '</section></div>';
  }

  function stepBoard(t, busy) {
    var d = S.draft, dis = busy ? ' disabled' : '';
    if (t.suggestion) {
      var s = t.suggestion;
      var ru = s.runner_ups.filter(function (o) { return o.confidence >= MIN_RUNNER; });
      var opts = [{ board: s.board, confidence: s.confidence, top: true }].concat(ru);
      var inOpts = opts.some(function (o) { return o.board === d.board; });
      return '<fieldset class="choices" id="board-choices" data-state="suggestion-present"><legend class="step-q">Which board? <span class="muted">Haiku suggests:</span></legend>' +
        opts.map(function (o, i) {
          var b = BOARDS[o.board];
          return '<label class="choice' + (o.top ? ' choice--top' : '') + (d.board === o.board ? ' is-on' : '') + '" id="choice-' + o.board + '">' +
            '<input type="radio" name="board" value="' + o.board + '" data-action="pick-board"' + (d.board === o.board ? ' checked' : '') + dis + '>' +
            '<span class="choice__k" aria-hidden="true">' + (i + 1) + '</span><span class="choice__main"><span class="choice__t">' + esc(b.name) +
            (o.top ? ' <span class="badge">' + ic('sparkle') + 'Haiku pick</span>' : ' <span class="muted small">runner-up</span>') + '</span>' +
            (o.top ? '<span class="choice__reason">' + esc(s.reason) + '</span>' : '<span class="muted small">' + esc(shortRepo(b.repo)) + '</span>') +
            '</span><span class="choice__conf">' + meter(o.confidence) + '<span class="small">' + pct(o.confidence) +
            ' · ' + confWord(o.confidence) + '</span></span></label>';
        }).join('') +
        '<p class="muted thresh" id="runner-note">Only boards above ' + Math.round(MIN_RUNNER * 100) + '% are listed as runner-ups. When Haiku is unsure it gives no suggestion at all.</p>' +
        '<label class="field other-board' + (!inOpts && d.board ? ' is-on' : '') + '"><span class="field__l">Or another board</span><select id="other-board" data-action="other-board"' + dis + '>' +
        '<option value="">Choose…</option>' + D.boards.filter(function (b) { return !opts.some(function (o) { return o.board === b.id; }); })
          .map(function (b) { return '<option value="' + b.id + '"' + (d.board === b.id ? ' selected' : '') + '>' + esc(b.name) + '</option>'; }).join('') +
        '</select></label></fieldset>';
    }
    var q = S.boardQuery.trim().toLowerCase();
    var list = D.boards.filter(function (b) { return !q || b.name.toLowerCase().indexOf(q) >= 0; });
    // boards for the ticket's own repo first
    list.sort(function (a, b) { return (b.repo === t.repo) - (a.repo === t.repo); });
    return '<div class="nosug" id="no-suggestion" data-state="no-suggestion" role="note">' + ic('alert') + '<div><strong>No suggestion for this issue</strong><p class="small">' +
      esc(D.reasons[t.suggestion_status]) + ' Pick the board yourself.</p></div></div>' +
      '<fieldset class="choices" id="board-manual"><legend class="step-q">Which board?</legend>' +
      '<label class="field field--search">' + ic('search') + '<span class="sr-only">Filter boards</span><input id="board-q" type="search" placeholder="Filter boards" value="' +
      esc(S.boardQuery) + '" data-action="board-q"' + dis + '></label><div class="choice-grid">' +
      (list.length ? list.map(function (b, i) {
        return '<label class="choice choice--compact' + (d.board === b.id ? ' is-on' : '') + '" id="choice-' + b.id + '"><input type="radio" name="board" value="' + b.id +
          '" data-action="pick-board"' + (d.board === b.id ? ' checked' : '') + dis + '>' + (i < 9 ? '<span class="choice__k" aria-hidden="true">' + (i + 1) + '</span>' : '') +
          '<span class="choice__main"><span class="choice__t">' + esc(b.name) + '</span><span class="muted small">' + esc(shortRepo(b.repo)) +
          (b.repo === t.repo ? ' · same repo' : '') + '</span></span></label>';
      }).join('') : '<p class="muted small">No board matches “' + esc(S.boardQuery) + '”.</p>') + '</div></fieldset>';
  }
  function stepPriority(busy) {
    return '<fieldset class="choices" id="priority-choices"><legend class="step-q">How urgent is it?</legend><div class="choice-grid choice-grid--4">' +
      D.priorities.map(function (p, i) {
        return '<label class="choice choice--compact prio prio--' + p.id + (S.draft.priority === p.id ? ' is-on' : '') + '" id="prio-' + p.id + '">' +
          '<input type="radio" name="priority" value="' + p.id + '" data-action="pick-priority"' + (S.draft.priority === p.id ? ' checked' : '') + (busy ? ' disabled' : '') + '>' +
          '<span class="choice__k" aria-hidden="true">' + (i + 1) + '</span><span class="choice__main"><span class="choice__t">' + p.name + '</span><span class="muted small">' + p.hint + '</span></span></label>';
      }).join('') + '</div></fieldset>';
  }
  function stepLabels(t, busy) {
    return '<fieldset class="choices" id="label-choices"><legend class="step-q">Labels <span class="muted">(optional)</span></legend><div class="label-grid">' +
      D.labels.map(function (l, i) {
        var on = S.draft.labels.indexOf(l) >= 0;
        return '<label class="lbl' + (on ? ' is-on' : '') + '" id="label-' + slug(l) + '"><input type="checkbox" value="' + esc(l) + '" data-action="toggle-label"' +
          (on ? ' checked' : '') + (busy ? ' disabled' : '') + '>' + (on ? ic('check') : '') + esc(l) + (t.labels.indexOf(l) >= 0 ? '<span class="lbl__src">GitHub</span>' : '') + '</label>';
      }).join('') + '</div><p class="muted small summary-line" id="triage-summary">Will save: <strong>' + esc(BOARDS[S.draft.board] ? BOARDS[S.draft.board].name : '—') +
      '</strong> · ' + PRIO[S.draft.priority].name + ' priority · ' + (S.draft.labels.length ? esc(S.draft.labels.join(', ')) : 'no labels') + '</p></fieldset>';
  }

  /* ---------- Recently triaged ---------- */
  function recentList(list, compact) {
    if (!list.length) {
      return '<div class="empty empty--small" id="recent-empty" data-state="empty">' + '<div class="empty__ic">' + ic('inbox') + '</div>' +
        '<h2>Nothing triaged yet</h2><p class="muted">Issues you triage show up here. You can undo a triage for ' + D.undo_minutes +
        ' minutes after it.</p><button class="btn btn--primary" data-action="nav" data-screen="triage-list" id="recent-go-list">Go to the triage list</button></div>';
    }
    return '<ul class="rows list-card" id="' + (compact ? 'recent-compact' : 'recent-list') + '">' + list.map(function (r) {
      var k = key(r), left = r.undo_until ? Math.ceil((Date.parse(r.undo_until) - now()) / 60000) : 0;
      var undo;
      if (r.undo === 'pending') undo = '<button class="btn btn--sm" disabled aria-busy="true"><span class="spinner" aria-hidden="true"></span>Undoing…</button>';
      else if (r.undo === 'failed') undo = '<button class="btn btn--sm" data-action="undo-recent" data-key="' + esc(k) + '" id="undo-' + slug(k) + '">' + ic('refresh') + 'Retry undo</button>';
      else if (left > 0) undo = '<button class="btn btn--sm" data-action="undo-recent" data-key="' + esc(k) + '" id="undo-' + slug(k) + '">' + ic('undo') + 'Undo</button>' +
        '<span class="row__left">' + left + ' min left</span>';
      else undo = '<span class="muted xsmall" title="Undo is available for ' + D.undo_minutes + ' minutes">Undo expired</span>';
      return '<li class="row row--recent' + (r.undo === 'failed' ? ' row--failed' : '') + '"' + (r.undo === 'pending' || r.undo === 'failed' ? ' data-state="undo-in-progress-or-failed"' : '') + '>' +
        '<div class="row__main row__main--static"><span class="row__title">' + esc(r.title) + '</span><span class="row__meta">' + ic('issue') +
        esc(shortRepo(r.repo)) + ' #' + r.number + ' · triaged ' + age(r.triaged_at) + ' ago</span>' +
        '<span class="row__result"><span class="chip" title="' + esc(BOARDS[r.board].name) + '">' + ic('layers') + '<span class="chip__txt">' + esc(BOARDS[r.board].name) + '</span></span><span class="chip prio-chip prio--' + r.priority + '">' +
        PRIO[r.priority].name + '</span>' + labelChips(r.labels, 2) + '</span>' +
        (r.undo === 'failed' ? '<p class="row__err" role="alert">' + ic('alert') + '<span>Undo failed. Still assigned to ' + esc(BOARDS[r.board].name) + '. ' + esc(r.undo_error) + '</span></p>' : '') + '</div>' +
        '<div class="row__undo">' + undo + '</div></li>';
    }).join('') + '</ul>';
  }
  function viewRecent() {
    var st = derivedState();
    return '<div class="page" data-screen="recently-triaged" data-state="' + st + '" id="screen-recent">' +
      '<div class="page-head"><div><h1>Recently triaged</h1><p class="muted">Your last triage decisions. Undo puts the issue back in the triage queue ' +
      '(available for ' + D.undo_minutes + ' minutes).</p></div></div>' + recentList(S.recent) + '</div>';
  }

  /* ---------- state switcher ---------- */
  function viewBoard() {
    var cols = [['Backlog', 'Onboarding checklist skips step 3 on Safari', 14], ['Ready', 'Retry webhook deliveries with backoff', 3], ['In progress', 'Export invoices as CSV', 2]];
    return '<div class="page" data-screen="board-view" data-state="default" id="screen-board-view"><div class="page-head"><div><h1>Boards</h1>' +
      '<p class="muted">Mock of the board view. Its header carries the second way into triage.</p></div>' +
      '<button class="btn btn--primary btn--lg" id="board-triage-btn" data-action="nav" data-screen="triage-list">' + ic('inbox') + 'Triage (' + S.tickets.length + ')</button></div>' +
      '<div class="board-cols" id="board-cols">' + cols.map(function (c) {
        return '<section class="board-col"><h2>' + c[0] + '<span class="muted small">' + c[2] + '</span></h2><div class="board-card">' + esc(c[1]) + '</div></section>';
      }).join('') + '</div></div>';
  }
  function bellPop() {
    if (!S.bellOpen) return '';
    var n = S.incoming.length;
    return '<div class="bell-pop" id="bell-popover" role="dialog" aria-label="New issues"><h2>New issues</h2>' +
      (n ? '<ul>' + S.incoming.slice(0, 5).map(function (t) { return '<li>' + esc(t.title) + '<span>' + esc(shortRepo(t.repo)) + ' #' + t.number + '</span></li>'; }).join('') + '</ul>' +
        '<button class="btn btn--primary" id="bell-show" data-action="show-new">Show them (' + n + ')</button>' :
        '<p class="muted small">No new issues since you opened this page.</p>') + '</div>';
  }
  function switcher() {
    var cur = derivedState();
    var out = '<button class="switcher__btn" id="switcher-toggle" data-action="switcher" aria-expanded="' + S.switcherOpen + '" aria-controls="switcher-panel">' +
      ic('sliders') + '<span>States</span></button>';
    if (S.switcherOpen) {
      out += '<nav class="switcher__panel" id="switcher-panel" aria-label="Demo screens and states">' + Object.keys(SCREENS).map(function (s) {
        var title = { 'triage-list': 'Triage list', 'ticket-detail-triage': 'Ticket detail / triage', 'recently-triaged': 'Recently triaged', 'board-view': 'Board view (entry point)' }[s];
        return '<div class="switcher__g"><span class="switcher__h">' + title + '</span>' + SCREENS[s].map(function (st) {
          var on = S.screen === s && cur === st;
          return '<a href="#screen=' + s + (st === 'default' ? '' : '&state=' + st) + '"' + (on ? ' aria-current="true"' : '') + '>' + st.replace(/-/g, ' ') + '</a>';
        }).join('') + '</div>';
      }).join('') + '</nav>';
    }
    return out;
  }

  /* ---------- render ---------- */
  var lastScreen = null;
  function syncBarH() {
    var b = document.getElementById('wizard-actions');
    var h = b && getComputedStyle(b).position === 'fixed' ? Math.ceil(b.getBoundingClientRect().height) : 76;
    document.documentElement.style.setProperty('--bar-h', h + 'px');
  }
  window.addEventListener('resize', syncBarH);
  function render(fromHash) {
    var active = document.activeElement && document.activeElement.id;
    var main = document.getElementById('main');
    main.innerHTML = S.screen === 'triage-list' ? viewList() : S.screen === 'ticket-detail-triage' ? viewDetail() : S.screen === 'board-view' ? viewBoard() : viewRecent();
    document.getElementById('bell-pop').innerHTML = bellPop();
    document.getElementById('bell').setAttribute('aria-expanded', S.bellOpen);
    document.getElementById('state-switcher').innerHTML = switcher();
    var c = document.getElementById('nav-count');
    c.textContent = S.loading || S.loadError ? '' : S.tickets.length; c.hidden = !S.tickets.length || S.loading || S.loadError;
    c.setAttribute('aria-label', S.tickets.length + ' untriaged');
    ['nav-boards', 'nav-triage', 'nav-recent'].forEach(function (id) {
      var el = document.getElementById(id), scr = id === 'nav-boards' ? 'board-view' : id === 'nav-recent' ? 'recently-triaged' : null;
      var on = scr ? S.screen === scr : (S.screen !== 'recently-triaged' && S.screen !== 'board-view');
      if (on) el.setAttribute('aria-current', 'page'); else el.removeAttribute('aria-current');
    });
    var bell = document.getElementById('bell');
    bell.innerHTML = ic('bell') + (S.incoming.length ? '<span class="bell__badge" aria-hidden="true">' + S.incoming.length + '</span>' : '');
    bell.setAttribute('aria-label', S.incoming.length ? S.incoming.length + ' new issues arrived' : 'No new notifications');
    document.body.classList.toggle('on-wizard', S.screen === 'ticket-detail-triage');
    if (S.focusError && document.getElementById('save-error')) {
      S.focusError = false; var ae = document.getElementById('save-error'); ae.focus({ preventScroll: true }); ae.scrollIntoView({ block: 'center' });
    } else if (S.focusNext) {
      S.focusNext = false;
      var nh = document.getElementById('ticket-title') || document.querySelector('#queue-done h2');
      if (nh) { nh.setAttribute('tabindex', '-1'); nh.focus({ preventScroll: true }); window.scrollTo(0, 0); }
    } else if (lastScreen !== S.screen && !fromHash) { main.focus({ preventScroll: true }); window.scrollTo(0, 0); }
    else if (active && document.getElementById(active)) {
      var el = document.getElementById(active); el.focus({ preventScroll: true });
      if (el.tagName === 'INPUT' && el.type === 'search') { var v = el.value.length; try { el.setSelectionRange(v, v); } catch (e) { /* ignore */ } }
    }
    lastScreen = S.screen;
    syncBarH();
    syncHash();
  }
  function go(screen) { S.screen = screen; if (screen === 'triage-list') { S.loading = false; S.loadError = false; } render(); }

  /* ---------- toasts ---------- */
  var toastTimer;
  function toast(msg, undo) {
    var host = document.getElementById('toast-host');
    host.innerHTML = '<div class="toast" id="toast">' + ic('check') + '<span>' + msg + '</span>' +
      (undo ? '<button class="link" data-action="' + undo + '" id="toast-undo">Undo</button>' : '') +
      '<button class="icon-btn" data-action="toast-close" aria-label="Dismiss">' + ic('x') + '</button></div>';
    clearTimeout(toastTimer); toastTimer = setTimeout(function () { host.innerHTML = ''; }, 6000);
  }

  /* ---------- actions ---------- */
  function record(t, d) {
    var at = new Date(now());
    return { repo: t.repo, number: t.number, title: t.title, url: t.url, author: t.author, created_at: t.created_at,
      board: d.board, priority: d.priority, labels: d.labels.slice(), triaged_at: at.toISOString(),
      undo_until: new Date(at.getTime() + D.undo_minutes * 60000).toISOString(), undo: 'idle', undo_error: null, ticket: t };
  }
  function removeTicket(k) { S.tickets = S.tickets.filter(function (x) { return key(x) !== k; }); delete S.selected[k]; }
  function restoreTicket(t) { if (!ticketByKey(key(t))) { S.tickets.push(t); S.tickets.sort(byNewest); } }
  function accept() {
    var t = current(); if (!t || S.saving) return;
    if (S.step === 1) { S.step = 2; render(); return; }
    if (!S.draft.board) return;
    S.saving = true; S.saveError = false; render();
    armSaveTimeout();
    var tok = saveTok;
    setTimeout(function () {
      if (tok !== saveTok || !S.saving) return; // cancelled or timed out
      clearTimeout(saveTimer); S.saving = false;
      var r = record(t, S.draft);
      S.recent.unshift(r); removeTicket(key(t));
      S.history.push({ rec: r, pos: S.pos }); S.triagedRun++;
      S.pos++; settle(); initDraft();
      S.focusNext = true; render();
      var nt = current();
      announce(nt ? 'Saved #' + t.number + '. Now ticket ' + (S.pos + 1) + ' of ' + S.queue.length + ': ' + nt.title : 'Saved #' + t.number + '. Queue done.');
      toast('#' + t.number + ' → <strong>' + esc(BOARDS[r.board].name) + '</strong>, ' + PRIO[r.priority].name.toLowerCase(), 'undo-last');
    }, 700);
  }
  var saveTok = 0;
  function armSaveTimeout() {
    saveTok++; clearTimeout(saveTimer);
    saveTimer = setTimeout(function () {
      if (!S.saving) return;
      saveTok++; S.saving = false; S.saveError = true; S.step = 2; S.focusError = true; render();
    }, SAVE_TIMEOUT_MS);
  }
  function announce(msg) { var el = document.getElementById('sr-live'); el.textContent = ''; setTimeout(function () { el.textContent = msg; }, 50); }
  function undoLast() {
    var h = S.history.pop(); if (!h || S.saving) return;
    if (h.demo) { S.history = []; render(); toast('Nothing to undo in this demo state'); return; }
    S.recent = S.recent.filter(function (r) { return r !== h.rec; });
    restoreTicket(h.rec.ticket); S.pos = h.pos; S.triagedRun = Math.max(0, S.triagedRun - 1);
    S.screen = 'ticket-detail-triage';
    S.draft = { board: h.rec.board, priority: h.rec.priority, labels: h.rec.labels.slice() }; S.step = 0; S.saveError = false;
    render(); toast('Undid the triage of #' + h.rec.number + '. It is back in the queue.');
  }
  function undoRecent(k) {
    var r = S.recent.filter(function (x) { return key(x) === k; })[0]; if (!r) return;
    var failBefore = r.undo === 'failed';
    r.undo = 'pending'; render();
    setTimeout(function () {
      if (failBefore && !r.ticket) { r.undo = 'idle'; }
      S.recent = S.recent.filter(function (x) { return x !== r; });
      restoreTicket(r.ticket || { repo: r.repo, number: r.number, title: r.title, body: '', url: r.url, state: 'open', labels: [],
        author: r.author, created_at: r.created_at, updated_at: r.created_at, suggestion: null, suggestion_status: 'unsure' });
      S.history = S.history.filter(function (h) { return h.rec !== r; });
      render(); toast('#' + r.number + ' is back in the triage queue.');
    }, 900);
  }

  var ACT = {
    nav: function (el, e) { e.preventDefault(); go(el.dataset.screen); },
    start: function () { startQueue(filtered().map(key)); },
    open: function (el) { var ks = filtered().map(key); startQueue(ks, ks.indexOf(el.dataset.key)); },
    'retry-load': function () { S.loadError = false; S.loading = true; render(); setTimeout(function () { S.loading = false; render(); toast('Loaded ' + S.tickets.length + ' untriaged issues.'); }, 900); },
    'show-new': function () {
      S.bellOpen = false;
      if (!S.incoming.length) { toast('No new issues since you opened this page.'); return; }
      var n = S.incoming.length; S.tickets = S.incoming.concat(S.tickets).sort(byNewest); S.incoming = [];
      S.screen = 'triage-list'; S.loading = S.loadError = false; render(); toast(n + ' new issues added to the queue.');
    },
    more: function () { S.shown += 25; render(); },
    'clear-filters': function () { S.filters = { repo: 'all', age: 'all', suggestion: 'all', q: '' }; render(); },
    'bulk-triage': function () { startQueue(filtered().map(key).filter(function (k) { return S.selected[k]; })); },
    'bulk-clear': function () { S.selected = {}; S.bulkBoard = ''; S.bulkConfirm = false; render(); },
    'bulk-apply': function () { S.bulkConfirm = true; render(); var c = document.getElementById('bulk-confirm-yes'); if (c) c.focus(); },
    'bulk-cancel': function () { S.bulkConfirm = false; render(); },
    'bulk-confirm': function () {
      var ks = selKeys(), done = 0, skipped = 0;
      ks.forEach(function (k) {
        var t = ticketByKey(k), b = S.bulkBoard === '__sug' ? (t.suggestion && t.suggestion.board) : S.bulkBoard;
        if (!b) { skipped++; return; }
        S.recent.unshift(record(t, { board: b, priority: 'normal', labels: t.labels })); removeTicket(k); done++;
      });
      S.bulkBoard = ''; S.bulkConfirm = false; render();
      toast(done + ' triaged' + (skipped ? ', ' + skipped + ' skipped: no suggestion' : '') + ' (normal priority). Undo each from Recently triaged.');
    },
    bell: function () { S.bellOpen = !S.bellOpen; render(); },
    'board-view': function (el, e) { e.preventDefault(); go('board-view'); },
    'toggle-body': function () { S.bodyOpen = !S.bodyOpen; render(); },
    'goto-step': function (el) { var i = +el.dataset.step; if (i > 0 && !S.draft.board) return; S.step = i; render(); },
    prev: function () { if (S.step > 0) { S.step--; render(); } },
    accept: accept,
    next: function () { if (S.step < 2 && S.draft.board) { S.step++; render(); } },
    'retry-save': function () { S.step = 2; accept(); },
    'cancel-save': function () { saveTok++; clearTimeout(saveTimer); S.saving = false; render(); toast('Save cancelled. Nothing was changed.'); },
    skip: function () { if (S.saving || !current()) return; S.skippedRun++; S.pos++; settle(); initDraft(); render(); toast('Skipped. It stays in the triage list.'); },
    'undo-last': undoLast,
    'undo-recent': function (el) { undoRecent(el.dataset.key); },
    'toast-close': function () { document.getElementById('toast-host').innerHTML = ''; },
    switcher: function () { S.switcherOpen = !S.switcherOpen; render(); }
  };

  document.addEventListener('click', function (e) {
    if (S.bellOpen && !e.target.closest('.bell-wrap')) { S.bellOpen = false; render(); }
    var link = e.target.closest('.switcher__panel a');
    if (link) { e.preventDefault(); history.replaceState(null, '', link.getAttribute('href')); applyHash(); return; }
    var el = e.target.closest('[data-action]');
    if (!el || el.tagName === 'INPUT' || el.tagName === 'SELECT') return;
    var fn = ACT[el.dataset.action]; if (fn) fn(el, e);
  });
  document.addEventListener('change', function (e) {
    var el = e.target, a = el.dataset.action;
    if (el.dataset.filter) { S.filters[el.dataset.filter] = el.value; S.shown = 25; render(); return; }
    if (el.id === 'bulk-board') { S.bulkBoard = el.value; S.bulkConfirm = false; render(); return; }
    if (a === 'select') { S.selected[el.dataset.key] = el.checked; S.bulkConfirm = false; render(); return; }
    if (a === 'select-all') { S.bulkConfirm = false; filtered().slice(0, S.shown).forEach(function (t) { S.selected[key(t)] = el.checked; }); render(); return; }
    if (a === 'pick-board') { S.draft.board = el.value; el.id = el.id || 'r-board'; render(); focusChecked('board'); return; }
    if (a === 'other-board') { if (el.value) S.draft.board = el.value; render(); return; }
    if (a === 'pick-priority') { S.draft.priority = el.value; render(); focusChecked('priority'); return; }
    if (a === 'toggle-label') {
      var l = el.value, i = S.draft.labels.indexOf(l);
      if (el.checked && i < 0) S.draft.labels.push(l); if (!el.checked && i >= 0) S.draft.labels.splice(i, 1);
      render(); var n = document.querySelector('#label-' + slug(l) + ' input'); if (n) n.focus(); return;
    }
  });
  function focusChecked(name) { var n = document.querySelector('input[name="' + name + '"]:checked'); if (n) n.focus(); }
  document.addEventListener('input', function (e) {
    var el = e.target;
    if (el.dataset.filter === 'q') { S.filters.q = el.value; S.shown = 25; render(); }
    if (el.dataset.action === 'board-q') { S.boardQuery = el.value; render(); }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && (S.switcherOpen || S.bellOpen)) { S.switcherOpen = false; S.bellOpen = false; render(); return; }
    if (S.screen !== 'ticket-detail-triage' || e.metaKey || e.ctrlKey || e.altKey) return;
    var tag = e.target.tagName, typing = (tag === 'INPUT' && (e.target.type === 'search' || e.target.type === 'text')) || tag === 'SELECT' || tag === 'TEXTAREA';
    if (typing) return;
    var t = current(); if (!t || S.saving) return;
    if (/^[1-9]$/.test(e.key)) {
      var inputs = document.querySelectorAll('#triage-panel input[type=radio], #triage-panel input[type=checkbox]');
      var n = inputs[+e.key - 1]; if (n) { e.preventDefault(); n.click(); }
    } else if (e.key === 'Enter' && (tag === 'BODY' || tag === 'MAIN' || (tag === 'INPUT' && (e.target.type === 'radio' || e.target.type === 'checkbox')))) { e.preventDefault(); accept(); }
    else if (e.key === 's' || e.key === 'S') { e.preventDefault(); ACT.skip(); }
    else if (e.key === 'u' || e.key === 'U') { e.preventDefault(); undoLast(); }
  });
  window.addEventListener('hashchange', applyHash);
  applyHash();
})();
