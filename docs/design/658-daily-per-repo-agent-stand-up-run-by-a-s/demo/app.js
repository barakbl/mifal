/* Daily demo, option B: a chat room with a participant strip and a side drawer. */
(function () {
  'use strict';
  var D = window.DAILY_DATA;
  var esc = (window.kit && typeof window.kit.esc === 'function') ? window.kit.esc : function (s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  };

  /* ---------- icons (stroke, 24 viewBox) ---------- */
  var P = {
    code: '<path d="m8 8-4 4 4 4M16 8l4 4-4 4"/>',
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    list: '<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/>',
    compass: '<circle cx="12" cy="12" r="9"/><path d="m15.5 8.5-2 5-5 2 2-5z"/>',
    pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
    flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
    send: '<path d="M5 12h13M12 5l7 7-7 7"/>',
    panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/>',
    close: '<path d="M6 6l12 12M18 6 6 18"/>',
    back: '<path d="M15 6l-6 6 6 6"/>',
    more: '<circle cx="5" cy="12" r="1.2"/><circle cx="12" cy="12" r="1.2"/><circle cx="19" cy="12" r="1.2"/>',
    check: '<path d="m5 12 5 5 9-10"/>',
    alert: '<path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17h.01"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    wifi: '<path d="M2 9a15 15 0 0 1 20 0M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 19.5h.01"/>',
    play: '<path d="M7 5v14l12-7z"/>',
    history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 8v4l3 2"/>',
    retry: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/>',
    skip: '<path d="M5 5l9 7-9 7zM18 5v14"/>',
    ticket: '<path d="M3 8a2 2 0 0 0 0 4v4h18v-4a2 2 0 0 1 0-4V4H3z" transform="translate(0 2)"/>',
    users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18 14.5a6.5 6.5 0 0 1 3.5 5.5"/>',
    gauge: '<path d="M4 18a8 8 0 1 1 16 0"/><path d="m12 14 4-5"/>',
    door: '<path d="M14 4h5v16h-5M10 8l-4 4 4 4M6 12h11"/>'
  };
  function ic(name, cls) {
    return '<svg class="ic ' + (cls || '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + (P[name] || '') + '</svg>';
  }
  var ROLE_ICON = { coder: 'code', reviewer: 'eye', planner: 'list', explorer: 'compass', designer: 'pen' };

  /* ---------- screens and states ---------- */
  var SCREENS = [
    { key: 'daily-start', label: 'Daily start (repo page)', def: 'ready', states: ['ready', 'no-active-agents', 'daily-already-running', 'loading-participants', 'error-starting'] },
    { key: 'live-daily', label: 'Live daily', def: 'agent-speaking', states: ['starting', 'agent-speaking', 'waiting-for-replies', 'agent-failed-or-timed-out', 'disconnected-reconnecting', 'many-agents-and-long-transcript'] },
    { key: 'daily-result', label: 'Daily result', def: 'done', states: ['generating-summary', 'done', 'error-generating-summary'] },
    { key: 'daily-history', label: 'Daily history', def: 'list', states: ['list', 'empty', 'loading', 'many-items', 'error'] }
  ];
  function slug(s) { return String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, ''); }
  function matchKey(keys, wanted) {
    if (!wanted) return null;
    for (var i = 0; i < keys.length; i++) if (keys[i] === wanted) return keys[i];
    for (i = 0; i < keys.length; i++) if (wanted.indexOf(keys[i] + '-') === 0 || keys[i].indexOf(wanted + '-') === 0) return keys[i];
    return null;
  }
  function human(s) { return s.replace(/-/g, ' ').replace(/^./, function (c) { return c.toUpperCase(); }); }

  var S = {
    screen: 'daily-start', state: 'ready',
    drawer: false, tab: 'summary', openedPast: null,
    extra: [], typing: [], proposals: {}, timers: [], checked: {}, tickets: {}, dialog: null, menu: false, draft: ''
  };

  function clearTimers() { S.timers.forEach(clearTimeout); S.timers = []; }
  function later(fn, ms) { S.timers.push(setTimeout(fn, ms)); }

  function defaultsFor(screen, state) {
    S.extra = []; S.typing = []; S.openedPast = null; S.proposals = {}; S.checked = {}; S.tickets = {}; S.dialog = null; S.menu = false;
    if (screen === 'daily-result') { S.drawer = true; S.tab = 'summary'; }
    else if (screen === 'daily-history') { S.drawer = true; S.tab = 'history'; }
    else { S.drawer = false; S.tab = 'summary'; }
  }

  function go(screen, state, opts) {
    clearTimers();
    var sc = SCREENS.filter(function (x) { return x.key === screen; })[0] || SCREENS[0];
    S.screen = sc.key;
    S.state = sc.states.indexOf(state) >= 0 ? state : sc.def;
    if (!opts || !opts.keep) defaultsFor(S.screen, S.state);
    var h = '#screen=' + S.screen + '&state=' + S.state;
    if (location.hash !== h) history.replaceState(null, '', h);
    render();
  }

  function applyHash() {
    var p = new URLSearchParams(location.hash.replace(/^#/, ''));
    var scKey = matchKey(SCREENS.map(function (x) { return x.key; }), slug(p.get('screen'))) || 'daily-start';
    var sc = SCREENS.filter(function (x) { return x.key === scKey; })[0];
    var st = matchKey(sc.states, slug(p.get('state'))) || sc.def;
    go(scKey, st);
  }

  /* ---------- people ---------- */
  function roster() {
    return S.screen === 'live-daily' && S.state === 'many-agents-and-long-transcript' ? D.manyParticipants : D.participants;
  }
  function person(id) {
    if (id === 'sm') return { id: 'sm', kind: 'sm', name: 'Scrum master', short: 'Scrum master', sub: 'Runs the daily' };
    if (D.humans[id]) { var h = D.humans[id]; return { id: id, kind: 'human', name: h.name, short: h.name, sub: h.role_label, initials: h.initials }; }
    var all = D.manyParticipants;
    for (var i = 0; i < all.length; i++) if (all[i].id === id) {
      var a = all[i], role = a.agent.role || a.agent.name;
      return { id: id, kind: 'agent', role: role, name: human(role), short: human(role), ticket: a.run.ticket, run: a.run, agent: a.agent };
    }
    return { id: id, kind: 'agent', name: id, short: id };
  }
  function avatar(p, size) {
    var cls = 'av is-' + p.kind + (size ? ' av--' + size : '');
    var inner = p.kind === 'sm' ? ic('flag') : p.kind === 'human' ? esc(p.initials || p.name.slice(0, 2)) : ic(ROLE_ICON[p.role] || 'code');
    return '<span class="' + cls + '" aria-hidden="true">' + inner + '</span>';
  }

  /* ---------- formatting ---------- */
  var DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  function t(iso) { return iso ? iso.slice(11, 16) : ''; }
  function dshort(iso) { var d = new Date(iso); return DAYS[d.getUTCDay()] + ' ' + d.getUTCDate() + ' ' + MONTHS[d.getUTCMonth()]; }
  function mins(ms) { return Math.round(ms / 60000) + ' min'; }
  function mentions(text) {
    return esc(text).replace(/@([a-z]+-\d+)/g, function (_, id) {
      var p = person(id);
      return '<span class="mention" title="' + esc(p.name + (p.ticket ? ' · #' + p.ticket : '')) + '">@' + esc(p.name) + (p.ticket ? ' #' + esc(p.ticket) : '') + '</span>';
    });
  }

  /* ---------- per-state model ---------- */
  function liveModel() {
    var T = D.transcript, st = S.state, msgs, statuses = {}, typing = [], streaming = null, banner = null;
    var ids = roster().map(function (p) { return p.id; });
    ids.forEach(function (id) { statuses[id] = 'waiting'; });
    function reported(list) { list.forEach(function (id) { statuses[id] = 'reported'; }); }
    if (S.screen === 'daily-result') {
      msgs = T.opening.concat(T.closing);
      ids.forEach(function (id) { statuses[id] = 'reported'; });
      return { msgs: msgs, statuses: statuses, typing: [], streaming: null, smStatus: 'done' };
    }
    if (st === 'starting') {
      ids.forEach(function (id, i) { statuses[id] = i < 3 ? 'joined' : 'joining'; });
      return { msgs: [], statuses: statuses, typing: [], streaming: null, starting: true, smStatus: 'speaking' };
    }
    msgs = T.opening.slice();
    reported(['coder-651', 'reviewer-649', 'planner-658']);
    var smStatus = 'listening';
    if (st === 'agent-speaking') {
      statuses['explorer-655'] = 'speaking';
      streaming = { from: 'explorer-655', text: T.explorerStreaming };
    } else if (st === 'waiting-for-replies') {
      msgs = msgs.slice(0, 10).concat(T.waitingTail);
      statuses['coder-651'] = 'thinking'; statuses['coder-647'] = 'thinking';
      typing = ['coder-651', 'coder-647'];
    } else if (st === 'agent-failed-or-timed-out') {
      msgs = msgs.concat(T.failedTail);
      statuses['explorer-655'] = 'failed'; statuses['coder-647'] = 'reported';
      smStatus = 'speaking';
    } else if (st === 'disconnected-reconnecting') {
      statuses['explorer-655'] = 'speaking';
      streaming = { from: 'explorer-655', text: T.explorerStreaming.slice(0, 58), frozen: true };
      banner = 'offline';
    } else if (st === 'many-agents-and-long-transcript') {
      msgs = T.long.slice();
      ids.forEach(function (id) { statuses[id] = 'reported'; });
      statuses['planner-622'] = 'speaking';
      streaming = { from: 'planner-622', at: '2026-12-11T09:58:00Z', text: 'Split the librarian into a reader and a writer. The writer is' };
    }
    return { msgs: msgs.concat(S.extra), statuses: statuses, typing: typing.concat(S.typing), streaming: streaming, banner: banner, smStatus: smStatus };
  }

  var STATUS_LABEL = { reported: 'Reported', speaking: 'Speaking', thinking: 'Replying…', waiting: 'Up later', failed: 'No answer', joined: 'Joined', joining: 'Joining…', lobby: 'Will join', listening: 'Listening', done: 'Done' };

  /* ---------- header ---------- */
  function header(model) {
    var badge = '', right = '', title = 'Daily';
    function bd(cls, id, inner, text) { return '<span class="badge ' + cls + '" id="' + id + '" title="' + esc(text) + '" aria-label="' + esc(text) + '">' + inner + '<span class="badge__t">' + esc(text) + '</span></span>'; }
    var sc = S.screen, st = S.state;
    if (sc === 'live-daily') {
      if (st === 'disconnected-reconnecting') badge = bd('badge--warn', 'live-badge', ic('wifi'), 'Reconnecting');
      else if (st === 'starting') badge = bd('badge--live', 'live-badge', '<span class="pulse"></span>', 'Starting');
      else badge = bd('badge--live', 'live-badge', '<span class="pulse"></span>', 'Live · ' + (st === 'many-agents-and-long-transcript' ? '27' : '8') + ' min');
      if (st !== 'starting') {
        right += '<button type="button" class="btn btn--ghost btn--sm hide-sm" id="leave-daily" title="Leave the room. The daily keeps running.">' + ic('back') + 'Leave</button>' +
          '<button type="button" class="btn btn--outline btn--sm hide-sm" id="end-daily">' + ic('door') + 'End daily</button>' +
          '<div class="menu show-sm"><button type="button" class="btn btn--outline btn--icon" id="daily-menu" aria-haspopup="menu" aria-expanded="' + S.menu + '" aria-label="Daily actions: leave or end">' + ic('more') + '</button>' +
          (S.menu ? '<div class="menu__list" role="menu"><button type="button" role="menuitem" class="menu__item" id="leave-daily-m">' + ic('back') + '<span>Leave<small>The daily keeps running</small></span></button>' +
            '<button type="button" role="menuitem" class="menu__item" id="end-daily-m">' + ic('door') + '<span>End daily<small>Writes the summary now</small></span></button></div>' : '') + '</div>';
      }
    } else if (sc === 'daily-result') {
      badge = bd('', 'live-badge', ic('check'), 'Ended · 14 min');
    } else if (sc === 'daily-history' && S.openedPast) {
      badge = bd('', 'readonly-badge', ic('history'), 'Read-only');
    }
    var usage = '<span class="usage hide-sm" id="usage-chip" title="Dailies share the 5-hour Claude usage limit with runs">' + ic('gauge') +
      '<span>Usage ' + D.usage.used_pct + '%</span><span class="usage__bar" aria-hidden="true"><span style="width:' + D.usage.used_pct + '%"></span></span></span>';
    var drawerLabel = S.drawer ? 'Close panel' : 'Open panel: summary, action items, past dailies';
    right += '<button type="button" class="btn btn--outline btn--icon-sm" id="drawer-toggle" aria-controls="drawer" aria-expanded="' + S.drawer + '" aria-label="' + drawerLabel + '">' + ic('panel') + '<span class="hide-sm">Panel</span></button>';
    return '<header class="bar" id="topbar">' +
      '<div class="bar__title"><a class="crumb" href="#screen=daily-start&state=ready" id="crumb-repo" title="barakbl/mifal">barakbl/mifal</a><span class="crumb-sep" aria-hidden="true">/</span>' +
      '<h1 class="bar__h">' + title + '</h1>' + badge + '</div>' +
      '<div class="bar__actions">' + usage + right + '</div></header>';
  }

  /* ---------- participant strip ---------- */
  function strip(model, mode) {
    var list = roster();
    var humans = mode === 'lobby' ? [] : ['me', 'dana'];
    if (mode === 'lobby' && S.state === 'no-active-agents') list = [];
    if (mode === 'lobby' && S.state === 'loading-participants') {
      var sk = '';
      for (var i = 0; i < 5; i++) sk += '<li class="chip chip--skeleton" aria-hidden="true"><span class="av sk"></span><span class="sk sk--line"></span></li>';
      return '<div class="strip" id="participants" aria-busy="true"><ul class="strip__list" aria-label="Loading participants">' + sk + '</ul></div>';
    }
    var DOT = { reported: 'check', failed: 'alert', waiting: 'clock', joining: 'clock', joined: 'check' };
    function chip(id, status) {
      var p = person(id);
      return '<li><button type="button" class="chip chip--' + status + '" data-jump="' + esc(id) + '" id="chip-' + esc(id) + '" aria-label="' + esc(p.name + (p.ticket ? ' on #' + p.ticket : '') + ': ' + (STATUS_LABEL[status] || status)) + '">' +
        '<span class="chip__av">' + avatar(p) + '<span class="chip__dot" aria-hidden="true">' + (DOT[status] ? ic(DOT[status]) : '') + '</span></span>' +
        '<span class="chip__text"><span class="chip__name">' + esc(p.short) + '</span><span class="chip__sub">' + (p.ticket ? '#' + esc(p.ticket) + ' · ' + esc(STATUS_LABEL[status] || status) : esc(p.sub || '')) + '</span></span></button></li>';
    }
    var html = chip('sm', mode === 'lobby' ? 'lobby' : (model.smStatus || 'listening'));
    if (list.length) html += '<li class="strip__sep" aria-hidden="true"></li>';
    list.forEach(function (a) { html += chip(a.id, mode === 'lobby' ? (S.state === 'daily-already-running' ? (['coder-651', 'reviewer-649', 'planner-658'].indexOf(a.id) >= 0 ? 'reported' : 'waiting') : 'lobby') : (model.statuses[a.id] || 'waiting')); });
    if (humans.length) { html += '<li class="strip__sep" aria-hidden="true"></li>'; humans.forEach(function (h) { html += chip(h, 'listening'); }); }
    var count = mode === 'lobby' ? list.length + ' agent' + (list.length === 1 ? '' : 's') + ' would join' : list.length + ' agents · ' + humans.length + ' people';
    var total = list.length + 1 + humans.length;
    return '<div class="strip" id="participants"><ul class="strip__list" aria-label="Participants (' + esc(count) + ')">' + html + '</ul><span class="strip__count" aria-hidden="true">' + ic('users') + esc(count) + '</span>' +
      '<span class="strip__n" title="' + esc(total + ' in the room: ' + count) + '" aria-hidden="true">' + ic('users') + total + '</span></div>';
  }

  /* ---------- messages ---------- */
  function msgHead(p, at, extra) {
    return '<div class="msg__head"><span class="msg__name">' + esc(p.name) + '</span>' + (p.ticket ? '<span class="tag">#' + esc(p.ticket) + '</span>' : '') +
      (p.kind === 'sm' ? '<span class="tag tag--accent">Scrum master</span>' : '') + (extra || '') + '<time class="msg__time" datetime="' + esc(at) + '">' + t(at) + '</time></div>';
  }
  function reportBody(r) {
    function sec(label, items, cls) {
      if (!items.length) return '<div class="rep rep--' + cls + '"><span class="rep__k">' + label + '</span><p class="rep__none">None</p></div>';
      return '<div class="rep rep--' + cls + '"><span class="rep__k">' + label + '</span><ul>' + items.map(function (x) { return '<li>' + mentions(x) + '</li>'; }).join('') + '</ul></div>';
    }
    return sec('Done', r.done, 'done') + sec('Next', r.next, 'next') + sec('Blockers', r.blockers, 'block');
  }
  function message(m) {
    if (m.kind === 'system') return '<li class="sys" id="msg-' + esc(m.id) + '"><span>' + esc(m.content) + '</span></li>';
    var p = person(m.from), mine = m.from === 'me';
    var cls = 'msg' + (mine ? ' msg--mine' : '') + (p.kind === 'sm' ? ' msg--sm' : '') + (p.kind === 'human' && !mine ? ' msg--human' : '');
    var body;
    if (m.kind === 'report') body = '<div class="bubble bubble--report"><span class="bubble__label">Report</span>' + reportBody(m.report) + '</div>';
    else if (m.kind === 'failed') {
      cls += ' msg--failed';
      var fp = person(m.from), fn = fp.name + ' #' + fp.ticket;
      body = '<div class="bubble bubble--failed" role="status"><p class="failed__t">' + ic('clock') + 'No answer yet</p><p>' + esc(m.content) + '</p>' +
        '<div class="row"><button type="button" class="btn btn--primary btn--sm" data-act="retry-agent" id="retry-agent">' + ic('retry') + 'Ask again</button>' +
        '<button type="button" class="btn btn--outline btn--sm" data-act="skip-agent" id="skip-agent">' + ic('skip') + 'Skip for today</button></div>' +
        '<p class="failed__help"><b>Ask again</b> asks ' + esc(fn) + ' once more and waits another 90 s. <b>Skip</b> leaves ' + esc(fn) + ' out of today’s summary; the daily goes on.</p></div>';
    } else body = '<div class="bubble"><p>' + mentions(m.content) + '</p></div>' + (m.queued ? '<span class="msg__queued">' + ic('clock') + 'Queued · sends when reconnected</span>' : '');
    return '<li class="' + cls + '" id="msg-' + esc(m.id) + '" data-from="' + esc(m.from) + '">' + (mine ? '' : avatar(p)) +
      '<div class="msg__col">' + (mine ? '<div class="msg__head msg__head--mine"><time class="msg__time" datetime="' + esc(m.at) + '">' + t(m.at) + '</time><span class="msg__name">You</span></div>' : msgHead(p, m.at)) + body + '</div></li>';
  }
  function typingRow(id) {
    var p = person(id);
    return '<li class="msg msg--typing" data-from="' + esc(id) + '">' + avatar(p) + '<div class="msg__col">' + msgHead(p, '2026-12-11T09:38:00Z', '<span class="msg__state">is replying</span>') +
      '<div class="bubble bubble--typing" aria-label="' + esc(p.name) + ' is replying"><span class="dots"><i></i><i></i><i></i></span></div></div></li>';
  }
  function streamingRow(s) {
    var p = person(s.from);
    return '<li class="msg msg--speaking" data-from="' + esc(s.from) + '" id="msg-speaking">' + avatar(p) + '<div class="msg__col">' +
      msgHead(p, s.at || '2026-12-11T09:37:00Z', '<span class="msg__state">' + (s.frozen ? 'paused while offline' : 'speaking') + '</span>') +
      '<div class="bubble bubble--stream' + (s.frozen ? ' is-frozen' : '') + '"><p>' + esc(s.text) + (s.frozen ? '' : '<span class="caret" aria-hidden="true"></span>') + '</p></div></div></li>';
  }
  function startingCard() {
    var list = roster();
    var rows = list.map(function (a, i) {
      var p = person(a.id), ok = i < 3;
      return '<li class="join ' + (ok ? 'is-ok' : '') + '">' + avatar(p, 'sm') + '<span class="join__n">' + esc(p.name) + ' <span class="tag">#' + esc(p.ticket) + '</span></span>' +
        '<span class="join__s">' + (ok ? ic('check') + 'Joined' : '<span class="spin" aria-hidden="true"></span><span class="join__t">Reading run state…</span>') + '</span></li>';
    }).join('');
    return '<li class="msg msg--sm" id="msg-starting">' + avatar(person('sm')) + '<div class="msg__col">' + msgHead(person('sm'), '2026-12-11T09:30:00Z') +
      '<div class="bubble"><p>Gathering the agents with an active ticket or run in barakbl/mifal. I’ll open the floor once everyone has read their run state.</p>' +
      '<ul class="joins" aria-label="Joining: 3 of 5 ready">' + rows + '</ul></div></div></li>';
  }

  /* ---------- composer ---------- */
  function composer(model) {
    var sc = S.screen, st = S.state;
    if (sc === 'daily-result') {
      return '<div class="composer composer--ended" id="composer"><p>' + ic('check') + 'The daily has ended. Its summary and action items are in the panel.</p>' +
        '<button type="button" class="btn btn--outline btn--sm" id="open-summary">Open summary</button></div>';
    }
    if (sc === 'daily-history') {
      return S.openedPast ? '<div class="composer composer--ended" id="composer"><p>' + ic('history') + 'A past daily is read-only.</p><button type="button" class="btn btn--outline btn--sm" id="back-to-list">All dailies</button></div>' : '';
    }
    var starting = st === 'starting', offline = st === 'disconnected-reconnecting', paused = starting || offline;
    var hint = starting ? 'Posting opens once everyone has joined. You can write your message now; it is kept.' :
      offline ? 'You’re offline. Messages you send are queued and go out when the connection is back.' :
      'Type @ to address an agent. Enter sends, Shift+Enter adds a line.';
    var ph = starting ? 'Posting opens once everyone has joined' : offline ? 'Offline: your message will send when reconnected' : 'Ask the scrum master or an agent…';
    var sendLabel = starting ? 'Send (available once everyone has joined)' : offline ? 'Queue message (sends when reconnected)' : 'Send';
    return '<form class="composer" id="composer" novalidate>' +
      '<label class="sr-only" for="composer-input">Message to the daily</label>' +
      '<div class="composer__box' + (paused ? ' is-paused' : '') + '"><textarea id="composer-input" rows="1" placeholder="' + esc(ph) + '" aria-describedby="composer-hint">' + esc(S.draft) + '</textarea>' +
      '<button type="submit" class="btn btn--primary btn--send' + (starting ? ' is-off' : '') + '" id="composer-send" aria-label="' + esc(sendLabel) + '"' + (starting ? ' aria-disabled="true"' : '') + '>' + ic('send') + '</button></div>' +
      '<p class="composer__hint' + (paused ? ' is-reason' : '') + '" id="composer-hint">' + esc(hint) + '</p></form>';
  }

  /* ---------- lobby (Daily start) ---------- */
  function lobby() {
    var st = S.state, list = D.participants, card;
    var rows = list.map(function (a) {
      var p = person(a.id), r = a.run;
      var runText = r.wait_reason === 'usage_limit' ? 'Paused for the usage limit until ' + t(r.wait_until) : r.status === 'waiting' ? 'Waiting at ' + (r.waiting_step || 'a step') : 'Running: ' + (r.current[0] || r.kind);
      return '<li class="prow">' + avatar(p, 'sm') + '<div class="prow__t"><span class="prow__n">' + esc(p.name) + ' <span class="tag">#' + esc(r.ticket) + '</span></span>' +
        '<span class="prow__s">' + esc(r.issue.title) + '</span></div><span class="prow__run run--' + esc(r.status) + '">' + esc(runText) + '</span></li>';
    }).join('');
    var lead = '<div class="lobby__hero">' + avatar(person('sm'), 'lg') + '<h2 id="lobby-title">Today’s daily</h2>';
    if (st === 'ready' || st === 'error-starting') {
      card = lead + '<p class="lobby__p">The scrum master asks each agent with an active ticket or run what moved, what’s next and what blocks it. You can ask questions while it runs.</p></div>' +
        (st === 'error-starting' ? '<div class="alert" role="alert" id="start-error">' + ic('alert') + '<div><p class="alert__t">Couldn’t start the daily</p><p>' + esc(D.errors.start.message) + '</p></div></div>' : '') +
        '<div class="lobby__cta"><button type="button" class="btn btn--primary btn--lg" id="start-daily">' + ic(st === 'error-starting' ? 'retry' : 'play') + (st === 'error-starting' ? 'Try again' : 'Start daily') + '</button>' +
        '<p class="lobby__note">' + ic('gauge') + 'Uses the shared 5-hour Claude limit (' + D.usage.used_pct + '% used, resets ' + t(D.usage.resets_at) + ').</p></div>' +
        '<h3 class="lobby__h">Who takes part <span class="muted">· ' + list.length + ' agents</span></h3><ul class="plist" id="participant-list">' + rows + '</ul>';
    } else if (st === 'no-active-agents') {
      card = lead + '<p class="lobby__p">No agent has an active ticket or run in barakbl/mifal, so there is no one to report.</p></div>' +
        '<div class="lobby__cta"><button type="button" class="btn btn--primary btn--lg" id="start-daily" disabled aria-describedby="start-why">' + ic('play') + 'Start daily</button>' +
        '<p class="lobby__note" id="start-why">' + ic('alert') + 'A daily needs at least one agent with an active ticket or run. Start a run from the board, then come back.</p></div>' +
        '<div class="empty" id="participant-list"><p>Nobody would join right now.</p></div>';
    } else if (st === 'daily-already-running') {
      card = lead + '<p class="lobby__p">A daily is already running in this repo. Join it to follow along and post questions.</p></div>' +
        '<div class="running" id="running-daily"><span class="badge badge--live"><span class="pulse"></span>Live</span><div><p class="running__t">Started 09:30 by Dana K. · 7 min</p><p class="running__s">3 of 5 agents reported · 2 people in the room</p></div></div>' +
        '<div class="lobby__cta"><button type="button" class="btn btn--primary btn--lg" id="join-daily">' + ic('door') + 'Join daily</button></div>' +
        '<h3 class="lobby__h">In the daily <span class="muted">· ' + list.length + ' agents</span></h3><ul class="plist" id="participant-list">' + rows + '</ul>';
    } else {
      var sk = '';
      for (var i = 0; i < 4; i++) sk += '<li class="prow" aria-hidden="true"><span class="av av--sm sk"></span><div class="prow__t"><span class="sk sk--line"></span><span class="sk sk--line sk--short"></span></div></li>';
      card = lead + '<p class="lobby__p">Finding the agents with an active ticket or run…</p></div>' +
        '<div class="lobby__cta"><button type="button" class="btn btn--primary btn--lg" id="start-daily" disabled>' + ic('play') + 'Start daily</button>' +
        '<p class="lobby__note" role="status"><span class="spin" aria-hidden="true"></span>Loading participants</p></div>' +
        '<h3 class="lobby__h">Who takes part</h3><ul class="plist" id="participant-list" aria-busy="true">' + sk + '</ul>';
    }
    var pastLink = '<button type="button" class="linkbtn" id="open-history">' + ic('history') + 'Past dailies <span class="muted">· last on ' + dshort(D.past[0].started_at) + '</span></button>';
    return '<div class="stream stream--lobby" id="stream"><section class="lobby" aria-labelledby="lobby-title">' + card + '<div class="lobby__foot">' + pastLink + '</div></section></div>';
  }

  /* ---------- drawer ---------- */
  function drawer(model) {
    var tabs = [['summary', 'Summary'], ['actions', 'Action items'], ['history', 'Past dailies']];
    var tabHtml = tabs.map(function (x) {
      return '<button type="button" role="tab" class="tab" id="tab-' + x[0] + '" aria-selected="' + (S.tab === x[0]) + '" aria-controls="drawer-body" tabindex="' + (S.tab === x[0] ? 0 : -1) + '" data-tab="' + x[0] + '">' + x[1] + '</button>';
    }).join('');
    var body;
    if (S.screen === 'daily-history' && S.openedPast && S.tab !== 'history') body = pastDetail();
    else if (S.tab === 'history') body = historyList();
    else if (S.tab === 'actions') body = actionsPanel();
    else body = summaryPanel(model);
    return '<aside class="drawer" id="drawer" aria-label="Daily panel"' + (S.drawer ? '' : ' hidden') + '>' +
      '<div class="drawer__head"><div class="tabs" role="tablist" aria-label="Panel sections">' + tabHtml + '</div>' +
      '<button type="button" class="btn btn--ghost btn--icon" id="drawer-close" aria-label="' + (S.screen === 'daily-result' ? 'Close panel and read the transcript' : 'Close panel') + '" title="Close panel">' + ic('close') + '</button></div>' +
      '<div class="drawer__body" id="drawer-body" role="tabpanel" aria-labelledby="tab-' + S.tab + '">' + body + '</div></aside>';
  }

  function summaryPanel(model) {
    if (S.screen === 'daily-result') return '<div class="panel panel--back">' + repoBack() + '</div>' + summaryBody(model);
    return summaryBody(model);
  }
  function repoBack() {
    return '<button type="button" class="linkbtn linkbtn--back" id="back-to-repo" aria-label="Back to barakbl/mifal, the repo page">' + ic('back') + 'Back to barakbl/mifal</button>';
  }
  function summaryBody(model) {
    var sc = S.screen, st = S.state;
    if (sc === 'daily-result' && st === 'generating-summary') {
      return '<div class="panel" data-part="summary-generating"><h2 class="panel__h">Summary</h2><p class="muted" role="status"><span class="spin" aria-hidden="true"></span>The scrum master is writing the summary and action items…</p>' +
        '<div class="sk-block" aria-hidden="true"><span class="sk sk--line"></span><span class="sk sk--line"></span><span class="sk sk--line sk--short"></span></div>' +
        '<div class="sk-block" aria-hidden="true"><span class="sk sk--line"></span><span class="sk sk--line sk--short"></span></div></div>';
    }
    if (sc === 'daily-result' && st === 'error-generating-summary') {
      return '<div class="panel"><h2 class="panel__h">Summary</h2><div class="alert" role="alert" id="summary-error">' + ic('alert') + '<div><p class="alert__t">Couldn’t write the summary</p><p>' + esc(D.errors.summary.message) + '</p></div></div>' +
        '<div class="row"><button type="button" class="btn btn--primary" id="retry-summary">' + ic('retry') + 'Try again</button><button type="button" class="btn btn--outline" id="read-transcript" aria-label="Close this panel and read the transcript">Read the transcript</button></div><p class="muted help">“Read the transcript” closes this panel and shows the daily’s messages behind it.</p></div>';
    }
    if (sc === 'daily-result') return fullSummary(D.summary, 'Thu 11 Dec · 09:30 · 14 min · 5 agents');
    if (sc === 'daily-start' || sc === 'daily-history') {
      return '<div class="panel"><h2 class="panel__h">Summary</h2><p class="muted">The summary of a daily appears here once it ends. Open a past daily to read its summary.</p></div>';
    }
    var reportedN = Object.keys(model.statuses).filter(function (k) { return model.statuses[k] === 'reported'; }).length;
    var total = Object.keys(model.statuses).length;
    return '<div class="panel"><h2 class="panel__h">So far</h2><p class="muted">The scrum master writes the summary when the daily ends.</p>' +
      '<div class="stats"><div class="stat"><span class="stat__v">' + reportedN + '/' + total + '</span><span class="stat__k">reported</span></div>' +
      '<div class="stat"><span class="stat__v">' + (S.state === 'starting' ? 0 : 2) + '</span><span class="stat__k">blockers raised</span></div>' +
      '<div class="stat"><span class="stat__v">' + (S.state === 'starting' ? 0 : 2) + '</span><span class="stat__k">draft actions</span></div></div>' +
      (S.state === 'starting' ? '' : '<h3 class="panel__sub">Blockers raised</h3><ul class="blist"><li>' + ic('check', 'ok') + '<span><s>SSH Apply disabled</s> · answered by You</span></li><li>' + ic('alert', 'warn') + '<span>#658 waits on a design pick</span></li></ul>') + '</div>';
  }

  function fullSummary(sum, meta) {
    var per = sum.per_agent.map(function (x) {
      var p = person(x.id);
      return '<li>' + avatar(p, 'xs') + '<span><b>' + esc(p.name) + ' #' + esc(p.ticket) + '</b> ' + esc(x.line) + '</span></li>';
    }).join('');
    return '<div class="panel" id="summary"><p class="panel__meta">' + esc(meta) + '</p><h2 class="panel__h">Summary</h2><p class="lead">' + esc(sum.headline) + '</p>' +
      '<h3 class="panel__sub">Per agent</h3><ul class="per">' + per + '</ul>' +
      '<h3 class="panel__sub">Still blocked</h3><ul class="blist">' + sum.blockers.map(function (b) { return '<li>' + ic('alert', 'warn') + '<span>' + esc(b) + '</span></li>'; }).join('') + '</ul>' +
      '<h3 class="panel__sub">Action items <span class="muted">· ' + D.actionItems.length + '</span></h3>' + actionList() + '</div>';
  }

  function actionList() {
    return '<p class="act__help">' + ic('check') + '<span>Tick “Mark as done” to tick an item off. That only updates this list and is saved with the daily. A ticket is created only when you approve one.</span></p>' +
      '<ul class="actions" id="action-items">' + D.actionItems.map(function (a) {
      var p = person(a.owner), extra = '';
      var st = S.proposals[a.id] || a.state, done = !!S.checked[a.id];
      var prop = a.proposal || { title: a.text.length > 70 ? a.text.slice(0, 67) + '…' : a.text, body: 'Action item from the daily of Thu 11 Dec: ' + a.text };
      if (st === 'opened') extra = '<p class="act__ok">' + ic('check') + 'Opened as #' + S.tickets[a.id] + ' in the Backlog</p>';
      else if (st === 'proposed') extra = '<div class="proposal"><p class="proposal__k">' + ic('ticket') + 'Proposed ticket · needs your approval</p><p class="proposal__t">' + esc(prop.title) + '</p><p class="proposal__b">' + esc(prop.body) + '</p>' +
        '<div class="row"><button type="button" class="btn btn--primary btn--sm" data-open-ticket="' + a.id + '">Approve and open ticket</button><button type="button" class="btn btn--ghost btn--sm" data-keep-text="' + a.id + '">' + (a.proposal ? 'Keep as text' : 'Cancel') + '</button></div>' +
        '<p class="proposal__n">Nothing is created until you confirm.</p></div>';
      else extra = '<div class="row"><button type="button" class="btn btn--outline btn--sm" data-create-ticket="' + a.id + '">' + ic('ticket') + 'Create ticket…</button></div>';
      return '<li class="act' + (done ? ' is-done' : '') + '" id="action-' + a.id + '"><button type="button" class="act__check" role="checkbox" aria-checked="' + done + '" data-check="' + a.id + '" aria-label="Mark as done: ' + esc(a.text) + '"><span class="act__box">' + (done ? ic('check') : '') + '</span></button><div class="act__t"><p class="act__x">' + mentions(a.text) + '</p>' +
        '<p class="act__o">' + avatar(p, 'xs') + esc(p.name + (p.ticket ? ' #' + p.ticket : '')) + (a.ticket ? ' · on #' + esc(a.ticket) : '') + '</p>' +
        (done ? '<p class="act__ok">' + ic('check') + 'Marked as done · saved</p>' : '') + extra + '</div></li>';
    }).join('') + '</ul>';
  }

  function actionsPanel() {
    if (S.screen === 'daily-result' && S.state !== 'done') {
      return '<div class="panel"><h2 class="panel__h">Action items</h2><p class="muted">' + (S.state === 'generating-summary' ? '<span class="spin" aria-hidden="true"></span>Written with the summary…' : 'Not available: the summary failed. Try again from the Summary tab.') + '</p></div>';
    }
    if (S.screen === 'daily-result') return '<div class="panel panel--back">' + repoBack() + '</div><div class="panel"><h2 class="panel__h">Action items</h2>' + actionList() + '</div>';
    if (S.screen === 'live-daily' && S.state !== 'starting') {
      return '<div class="panel"><h2 class="panel__h">Draft action items</h2><p class="muted">Collected as the daily goes. The final list comes with the summary.</p>' +
        '<ul class="actions"><li class="act"><span class="act__box" aria-hidden="true"></span><div class="act__t"><p>Pick a design option for #658</p><p class="act__o">' + avatar(person('me'), 'xs') + 'You</p></div></li>' +
        '<li class="act"><span class="act__box" aria-hidden="true"></span><div class="act__t"><p>Approve #649 once the tests are green</p><p class="act__o">' + avatar(person('reviewer-649'), 'xs') + 'Reviewer #649</p></div></li></ul></div>';
    }
    return '<div class="panel"><h2 class="panel__h">Action items</h2><p class="muted">No action items yet.</p></div>';
  }

  function statusBadge(s) {
    if (s === 'done') return '<span class="badge badge--sm badge--ok">' + ic('check') + 'Done</span>';
    if (s === 'ended_by_user') return '<span class="badge badge--sm badge--warn">' + ic('door') + 'Ended early</span>';
    return '<span class="badge badge--sm badge--err">' + ic('alert') + 'No summary</span>';
  }

  function historyList() {
    var st = S.screen === 'daily-history' ? S.state : 'list';
    var head = '<h2 class="panel__h">Past dailies <span class="muted">· barakbl/mifal</span></h2>';
    if (st === 'loading') {
      var sk = '';
      for (var i = 0; i < 8; i++) sk += '<li class="hrow hrow--sk" aria-hidden="true"><span class="sk sk--line sk--mid"></span><span class="sk sk--line"></span><span class="sk sk--line sk--short"></span></li>';
      return '<div class="panel">' + head + '<p class="muted" role="status"><span class="spin" aria-hidden="true"></span>Loading past dailies…</p><ul class="hlist" aria-busy="true">' + sk + '</ul></div>';
    }
    if (st === 'error') {
      return '<div class="panel">' + head + '<div class="alert" role="alert" id="history-error">' + ic('alert') + '<div><p class="alert__t">Couldn’t load past dailies</p><p>' + esc(D.errors.history.message) + '</p><p class="muted">Error ' + D.errors.history.status + '</p></div></div>' +
        '<button type="button" class="btn btn--outline" id="retry-history">' + ic('retry') + 'Try again</button></div>';
    }
    if (st === 'empty') {
      return '<div class="panel">' + head + '<div class="empty" id="history-empty">' + ic('history', 'empty__ic') + '<p class="empty__t">No dailies yet</p><p class="muted">Every daily you start is saved here with its transcript, summary and action items.</p>' +
        '<button type="button" class="btn btn--primary" id="history-start">' + ic('play') + 'Start the first daily</button></div></div>';
    }
    var items = st === 'many-items' ? D.manyPast : D.past, month = '', html = '';
    items.forEach(function (d) {
      var dt = new Date(d.started_at), mk = MONTHS_LONG[dt.getUTCMonth()] + ' ' + dt.getUTCFullYear();
      if (mk !== month) { if (month) html += '</ul>'; month = mk; html += '<h3 class="hmonth">' + mk + '</h3><ul class="hlist">'; }
      html += '<li><button type="button" class="hrow' + (S.openedPast === d.id ? ' is-open' : '') + '" data-past="' + esc(d.id) + '" id="past-' + esc(d.id) + '">' +
        '<span class="hrow__top"><span class="hrow__d">' + dshort(d.started_at) + ' · ' + t(d.started_at) + '</span>' + statusBadge(d.status) + '</span>' +
        '<span class="hrow__h"' + (d.headline ? ' title="' + esc(d.headline) + '"' : '') + '>' + (d.headline ? esc(d.headline) :'<span class="muted">The summary failed; the transcript is saved.</span>') + '</span>' +
        '<span class="hrow__m">' + ic('clock') + mins(d.duration_ms) + '<span aria-hidden="true">·</span>' + d.participant_count + ' agents<span aria-hidden="true">·</span>' + d.action_item_count + ' action items</span></button></li>';
    });
    html += '</ul>';
    return '<div class="panel">' + head + '<p class="muted">' + items.length + ' saved</p>' + html + '</div>';
  }

  function pastById(id) { return D.past.concat(D.manyPast).filter(function (d) { return d.id === id; })[0]; }
  function pastDetail() {
    var d = pastById(S.openedPast);
    var back = '<button type="button" class="linkbtn" id="back-to-list">' + ic('back') + 'All past dailies</button>';
    var meta = dshort(d.started_at) + ' · ' + t(d.started_at) + ' · ' + mins(d.duration_ms) + ' · ' + d.participant_count + ' agents · started by ' + d.started_by;
    if (d.status === 'summary_failed') return '<div class="panel">' + back + '<p class="panel__meta">' + esc(meta) + '</p><h2 class="panel__h">Summary</h2><div class="alert" role="alert">' + ic('alert') + '<div><p class="alert__t">No summary for this daily</p><p>The scrum master failed while writing it. The transcript is on the left.</p></div></div></div>';
    var sum = { headline: d.headline, per_agent: D.summary.per_agent.slice(0, Math.min(5, d.participant_count)), blockers: D.summary.blockers.slice(0, 1) };
    return '<div class="panel">' + back + '</div>' + fullSummary(sum, meta);
  }

  /* ---------- main ---------- */
  function endDialog(model) {
    var open = Object.keys(model.statuses).filter(function (k) { return model.statuses[k] !== 'reported'; });
    var names = open.map(function (k) { var p = person(k); return p.name + ' #' + p.ticket; });
    var body = open.length
      ? '<p>' + open.length + ' agent' + (open.length === 1 ? ' has' : 's have') + ' not reported yet (' + esc(names.join(', ')) + '). Their reports are left out of the summary. The transcript so far is saved, and the scrum master writes the summary and action items from what was said.</p>'
      : '<p>Everyone has reported. The scrum master writes the summary and action items now.</p>';
    return '<div class="modal" data-mifal-modal><div class="modal__card" role="alertdialog" aria-modal="true" aria-labelledby="end-title" aria-describedby="end-desc" id="end-dialog">' +
      '<h2 id="end-title">End the daily for everyone?</h2><div id="end-desc">' + body +
      '<p class="muted">Only want to step out? Use <b>Leave</b> instead: the daily keeps running without you.</p></div>' +
      '<div class="row modal__actions"><button type="button" class="btn btn--outline" id="end-cancel">Keep going</button><button type="button" class="btn btn--primary" id="end-confirm">' + ic('door') + 'End daily</button></div></div></div>';
  }

  function render(keepScroll) {
    var app = document.getElementById('app');
    var oldBody = document.getElementById('drawer-body'), oldTop = oldBody ? oldBody.scrollTop : 0;
    var sc = S.screen, st = S.state, model = (sc === 'live-daily' || sc === 'daily-result') ? liveModel() : { statuses: {}, msgs: [] };
    var main;
    var isRoom = sc === 'live-daily' || sc === 'daily-result' || (sc === 'daily-history' && S.openedPast);
    if (isRoom) {
      var msgs = model.msgs, items = '';
      if (sc === 'daily-history') msgs = D.transcript.opening.concat(D.transcript.closing);
      if (sc === 'live-daily' && st === 'starting') items = '<li class="sys"><span>Daily started by You · 09:30</span></li>' + startingCard();
      if (sc === 'daily-history') { var pd = pastById(S.openedPast); items += '<li class="sys sys--strong"><span>' + ic('history') + 'Daily of ' + dshort(pd.started_at) + ' · read-only</span></li>'; }
      items += msgs.map(message).join('');
      if (model.streaming) items += streamingRow(model.streaming);
      (model.typing || []).forEach(function (id) { items += typingRow(id); });
      if (sc === 'daily-result' && st === 'generating-summary') items += '<li class="sys"><span><span class="spin" aria-hidden="true"></span>Writing the summary…</span></li>';
      var banner = model.banner === 'offline' ? '<div class="netbar" role="status" id="reconnect-banner">' + ic('wifi') + '<p><b>Connection lost.</b> Reconnecting in 4 s (attempt 2). The daily keeps running; you’ll catch up on what you missed.</p><button type="button" class="btn btn--outline btn--sm" id="reconnect-now">Retry now</button></div>' : '';
      main = strip(model, sc === 'daily-history' ? 'lobby' : 'room') + banner +
        '<div class="stream" id="stream" tabindex="-1"><ol class="msgs" id="transcript" aria-label="Transcript" aria-live="polite">' + items + '</ol></div>' + composer(model);
    } else if (sc === 'daily-history') {
      main = strip(model, 'lobby') + '<div class="stream stream--lobby" id="stream"><div class="placeholder">' + ic('history', 'empty__ic') + '<p>Open a past daily from the panel to read its transcript, summary and action items.</p>' +
        '<button type="button" class="btn btn--outline" id="back-to-start">' + ic('back') + 'Back to today</button></div></div>';
    } else {
      main = strip(model, 'lobby') + lobby();
    }
    app.innerHTML = '<div class="shell' + (S.drawer ? ' has-drawer' : '') + '" data-screen="' + sc + '"><div class="shell__state" data-state="' + st + '">' +
      header(model) + '<div class="layout"><main class="room" id="room">' + main + '</main>' + drawer(model) + '</div></div></div>' +
      (S.dialog === 'end' && sc === 'live-daily' ? endDialog(model) : '');
    if (keepScroll) { var nb = document.getElementById('drawer-body'); if (nb) nb.scrollTop = oldTop; }
    var stream = document.getElementById('stream');
    if (stream && isRoom && !(sc === 'daily-history')) stream.scrollTop = stream.scrollHeight;
    renderSwitcher();
  }

  /* ---------- interactions ---------- */
  function toast(msg) {
    var el = document.getElementById('toast');
    el.textContent = msg; el.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(function () { el.hidden = true; }, 2600);
  }
  function setDrawer(open, tab) {
    S.drawer = open; if (tab) S.tab = tab; render();
    var target = document.getElementById(open ? 'tab-' + S.tab : 'drawer-toggle');
    if (target) target.focus();
  }
  function now() { var d = new Date(); return '2026-12-11T09:' + String(37 + S.extra.length).padStart(2, '0') + ':00Z'; }

  function send(text) {
    S.draft = '';
    var offline = S.screen === 'live-daily' && S.state === 'disconnected-reconnecting';
    S.extra.push({ id: 'u' + Date.now(), from: 'me', kind: 'message', role: 'user', at: now(), content: text, queued: offline });
    if (offline) { render(); toast('Queued. It will send when you’re reconnected.'); return; }
    var addressed = (text.match(/@([a-z]+-\d+)/) || [])[1];
    var who = addressed && person(addressed).kind === 'agent' ? addressed : 'sm';
    S.typing = [who]; render();
    later(function () {
      S.typing = [];
      var reply = who === 'sm' ? 'Noted. I’ll add it to the action items and bring it up in the summary.' : 'On it: I’ll check my run and answer before the daily ends.';
      S.extra.push({ id: 'r' + Date.now(), from: who, kind: 'reply', role: 'assistant', at: now(), content: reply });
      render();
    }, 1400);
  }

  document.addEventListener('click', function (e) {
    var el = e.target.closest('button, a');
    if (!el) return;
    var id = el.id;
    if (el.matches('#crumb-repo')) { e.preventDefault(); go('daily-start', 'ready'); return; }
    if (id === 'daily-menu') { S.menu = !S.menu; render(); var mb = document.getElementById(S.menu ? 'leave-daily-m' : 'daily-menu'); if (mb) mb.focus(); return; }
    if (S.menu && !el.closest('.menu')) { S.menu = false; render(); }
    if (id === 'end-daily' || id === 'end-daily-m') {
      S.menu = false; S.dialog = 'end'; render();
      var cb = document.getElementById('end-cancel'); if (cb) cb.focus();
      return;
    }
    if (id === 'end-cancel') { S.dialog = null; render(); var eb = document.getElementById('end-daily') || document.getElementById('daily-menu'); if (eb) eb.focus(); return; }
    if (id === 'end-confirm') {
      S.dialog = null;
      go('daily-result', 'generating-summary');
      later(function () { go('daily-result', 'done'); }, 1800);
      return;
    }
    if (id === 'leave-daily' || id === 'leave-daily-m') {
      S.menu = false; go('daily-start', 'daily-already-running');
      toast('You left the daily. It keeps running; join it again any time.');
      return;
    }
    if (id === 'back-to-repo') return go('daily-start', 'ready');
    if (id === 'drawer-toggle') return setDrawer(!S.drawer);
    if (id === 'drawer-close') return setDrawer(false);
    if (el.dataset.tab) { S.tab = el.dataset.tab; render(); document.getElementById('tab-' + S.tab).focus(); return; }
    if (id === 'start-daily' || id === 'history-start') {
      go('live-daily', 'starting');
      later(function () { go('live-daily', 'agent-speaking'); }, 2200);
      return;
    }
    if (id === 'join-daily') return go('live-daily', 'agent-speaking');
    if (id === 'open-history') return go('daily-history', 'list');
    if (id === 'back-to-start') return go('daily-start', 'ready');
    if (id === 'open-summary') return setDrawer(true, 'summary');
    if (id === 'read-transcript') { S.drawer = false; render(); return; }
    if (id === 'retry-summary') { go('daily-result', 'generating-summary'); later(function () { go('daily-result', 'done'); }, 1800); return; }
    if (id === 'retry-history') { go('daily-history', 'loading'); later(function () { go('daily-history', 'list'); }, 1200); return; }
    if (id === 'reconnect-now') {
      S.extra.forEach(function (x) { x.queued = false; });
      toast(S.extra.length ? 'Reconnected. Your queued message was sent.' : 'Reconnected. You’re caught up.');
      return go('live-daily', 'agent-speaking', { keep: true });
    }
    if (id === 'retry-agent') { toast('Asked Explorer #655 again. Waiting up to 90 s.'); return; }
    if (id === 'skip-agent') { toast('Explorer #655 is left out of today’s summary.'); return; }
    if (id === 'back-to-list') { S.openedPast = null; S.tab = 'history'; S.drawer = true; render(); return; }
    if (el.dataset.past) {
      S.openedPast = el.dataset.past; S.tab = 'summary';
      if (window.matchMedia('(max-width: 819px)').matches) S.drawer = false;
      render(); return;
    }
    if (el.dataset.check) {
      var ck = el.dataset.check; S.checked[ck] = !S.checked[ck]; render(true);
      var nc = document.querySelector('[data-check="' + ck + '"]'); if (nc) nc.focus();
      toast(S.checked[ck] ? 'Saved: marked as done.' : 'Saved: marked as not done.'); return;
    }
    if (el.dataset.createTicket) {
      var ct = el.dataset.createTicket; S.proposals[ct] = 'proposed'; render(true);
      var np = document.querySelector('[data-open-ticket="' + ct + '"]'); if (np) np.focus(); return;
    }
    if (el.dataset.openTicket) {
      var ot = el.dataset.openTicket, num = 659 + Object.keys(S.tickets).length;
      S.tickets[ot] = num; S.proposals[ot] = 'opened'; render(true); toast('Ticket #' + num + ' opened in the Backlog.'); return;
    }
    if (el.dataset.keepText) { S.proposals[el.dataset.keepText] = 'kept'; render(true); return; }
    if (el.dataset.jump) {
      var nodes = document.querySelectorAll('[data-from="' + el.dataset.jump + '"]');
      var target = nodes[nodes.length - 1];
      if (target) { target.scrollIntoView({ block: 'center', behavior: 'smooth' }); target.classList.add('is-flash'); setTimeout(function () { target.classList.remove('is-flash'); }, 1200); }
      else toast(person(el.dataset.jump).name + ' hasn’t spoken yet.');
    }
  });

  document.addEventListener('submit', function (e) {
    if (e.target.id !== 'composer') return;
    e.preventDefault();
    var ta = document.getElementById('composer-input'), v = ta.value.trim();
    if (!v) { ta.focus(); return; }
    if (S.state === 'starting' && S.screen === 'live-daily') { S.draft = ta.value; toast('Posting opens once everyone has joined. Your draft is kept.'); ta.focus(); return; }
    send(v);
    var nta = document.getElementById('composer-input'); if (nta) nta.focus();
  });
  document.addEventListener('keydown', function (e) {
    if (e.target.id === 'composer-input' && e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault(); document.getElementById('composer').requestSubmit();
    }
    if (e.key === 'Escape' && S.dialog) { S.dialog = null; render(); return; }
    if (e.key === 'Escape' && S.menu) { S.menu = false; render(); return; }
    if (e.key === 'Escape' && S.drawer && window.matchMedia('(max-width: 819px)').matches) setDrawer(false);
    if (e.target.getAttribute && e.target.getAttribute('role') === 'tab' && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
      var order = ['summary', 'actions', 'history'], i = order.indexOf(S.tab);
      S.tab = order[(i + (e.key === 'ArrowRight' ? 1 : 2)) % 3]; render(); document.getElementById('tab-' + S.tab).focus();
    }
  });
  document.addEventListener('input', function (e) {
    if (e.target.id === 'composer-input') { S.draft = e.target.value; e.target.style.height = 'auto'; e.target.style.height = Math.min(e.target.scrollHeight, 160) + 'px'; }
  });

  /* ---------- state switcher (scaffold) ---------- */
  function renderSwitcher() {
    var panel = document.getElementById('scaffold-panel');
    panel.innerHTML = SCREENS.map(function (sc) {
      return '<div class="scaffold__grp"><p>' + esc(sc.label) + '</p>' + sc.states.map(function (st) {
        var on = sc.key === S.screen && st === S.state;
        return '<a href="#screen=' + sc.key + '&state=' + st + '"' + (on ? ' aria-current="true"' : '') + '>' + esc(human(st)) + '</a>';
      }).join('') + '</div>';
    }).join('');
  }
  document.getElementById('scaffold-toggle').addEventListener('click', function () {
    var p = document.getElementById('scaffold-panel'), open = p.hidden;
    p.hidden = !open; this.setAttribute('aria-expanded', String(open));
  });
  window.addEventListener('hashchange', applyHash);
  applyHash();
})();
