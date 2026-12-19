/* Ideas · Maturity board (option E). State-driven: every screen/state is a function of S. */
(function () {
  'use strict';
  const D = window.DATA;
  const $ = (s, r) => (r || document).querySelector(s);

  /* ---------- helpers ---------- */
  const ownEsc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let esc = ownEsc;
  try { if (window.kit && typeof kit.esc === 'function' && kit.esc('<b>') === '&lt;b&gt;') esc = (s) => kit.esc(String(s == null ? '' : s)); } catch (e) { /* keep own */ }

  const PATHS = {
    plus: '<path d="M12 5v14M5 12h14"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    back: '<path d="m15 18-6-6 6-6"/>',
    right: '<path d="m9 18 6-6-6-6"/>',
    sparkles: '<path d="M12 3l1.8 4.7 4.7 1.8-4.7 1.8L12 16l-1.8-4.7-4.7-1.8 4.7-1.8z"/><path d="M19 15l.7 1.8 1.8.7-1.8.7L19 20l-.7-1.8-1.8-.7 1.8-.7z"/>',
    bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>',
    flame: '<path d="M12 3c1 3 4 4.5 4 8.5a4 4 0 0 1-8 0c0-1.6.7-2.6 1.5-3.5.3 1.5 1 2 1.8 2.3C11 8 11 5.5 12 3z"/><path d="M12 21a6 6 0 0 0 6-6"/>',
    shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="m9 12 2 2 4-4"/>',
    chat: '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/>',
    check: '<path d="m5 12 5 5L20 7"/>',
    alert: '<circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16.5v.01"/>',
    clip: '<path d="M21 11.5 12.5 20a5 5 0 0 1-7-7L14 4.5a3.3 3.3 0 0 1 4.7 4.7L10.2 17.7a1.7 1.7 0 0 1-2.4-2.4L15.5 7.6"/>',
    pen: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',
    link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    ticket: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="2.5"/>',
    brain: '<path d="M9 4a3 3 0 0 0-3 3 3 3 0 0 0-2 5 3 3 0 0 0 2 5 3 3 0 0 0 6 0V4.5A2.5 2.5 0 0 0 9 4z"/><path d="M15 4a3 3 0 0 1 3 3 3 3 0 0 1 2 5 3 3 0 0 1-2 5 3 3 0 0 1-6 0"/>',
    trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/>',
    history: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 2"/>',
    send: '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
    terminal: '<path d="m4 17 6-5-6-5M12 19h8"/>',
    play: '<path d="M7 4v16l13-8z"/>',
    upload: '<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="m21 17-5-5L5 20"/>',
    file: '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    inbox: '<path d="M3 13h5l1 3h6l1-3h5"/><path d="M5 5h14l2 8v6H3v-6z"/>',
    github: '<path d="M9 19c-4 1.5-4-2-6-2.5M15 21v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12 12 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21"/>',
    grip: '<circle cx="9" cy="6" r="1"/><circle cx="15" cy="6" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="9" cy="18" r="1"/><circle cx="15" cy="18" r="1"/>',
    archive: '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11h14V8M10 12h4"/>',
    refresh: '<path d="M21 12a9 9 0 1 1-2.6-6.4L21 8"/><path d="M21 3v5h-5"/>',
    diff: '<path d="M6 3v12M18 9v12M3 6h6M15 18h6"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/>',
    phone: '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
  };
  function ic(name) {
    let svg = PATHS[name] ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" focusable="false">' + PATHS[name] + '</svg>' : '';
    if (!svg && window.icons && typeof icons.svg === 'function') { try { svg = icons.svg(name) || ''; } catch (e) { svg = ''; } }
    return '<span class="ico" aria-hidden="true">' + svg + '</span>';
  }

  const NOW = Date.parse('2026-12-19T10:00:00Z');
  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const fdate = (iso) => { const d = new Date(iso); return d.getUTCDate() + ' ' + MONTHS[d.getUTCMonth()]; };
  const ftime = (iso) => { const d = new Date(iso); return fdate(iso) + ', ' + String(d.getUTCHours()).padStart(2, '0') + ':' + String(d.getUTCMinutes()).padStart(2, '0'); };
  function age(iso) {
    const m = Math.max(1, Math.round((NOW - Date.parse(iso)) / 60000));
    if (m < 60) return m + ' min';
    if (m < 1440) return Math.round(m / 60) + ' h';
    if (m < 1440 * 30) return Math.round(m / 1440) + ' d';
    return fdate(iso);
  }
  const usd = (n) => '$' + Number(n).toFixed(2);
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

  const TINT = { feature: 'yellow', ui: 'pink', architecture: 'blue', research: 'green', bug: 'orange', infra: 'violet', app: 'teal' };
  const tint = (i) => (i.tags && i.tags.length && TINT[i.tags[0]]) || 'yellow';
  const TILTS = [-1.6, 0.9, -0.5, 1.4, -1.1, 0.4, 1.8, -0.8];
  const tilt = (id) => { let h = 0; for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0; return TILTS[h % TILTS.length]; };
  const MAT = Object.fromEntries(D.MATURITIES.map((m) => [m.id, m]));
  const SRC = {
    page: { ico: 'bulb', label: 'Ideas page' }, header: { ico: 'plus', label: 'Quick add' }, telegram: { ico: 'send', label: 'Telegram' },
    run: { ico: 'play', label: 'A run' }, claude: { ico: 'terminal', label: 'Claude skill' }, surprise: { ico: 'sparkles', label: 'Surprise me' },
    follow_up: { ico: 'inbox', label: 'Follow-up' },
  };

  /* ---------- the brief, by version (showcase idea) ---------- */
  const SHOW = 'idea_01JF5R2K';
  const full = D.ideas[0].brief;
  const BRIEFS = {
    1: { problem: 'Repeat shoppers rebuild the same cart every week. 38% of repeat orders in November had 5 or more identical items.', who: 'Repeat shoppers.', shape: 'A button that copies an old order into the cart.', scope: '', questions: ['What about out-of-stock items?', 'Web, the app or both?', 'Keep the old quantities?'], risks: [] },
    2: { problem: full.problem, who: full.who, shape: full.shape, scope: 'In: Order history on web, out-of-stock handling. Out: subscriptions, scheduled reorders, reorder from email.', questions: full.questions, risks: [full.risks[0]] },
    3: { problem: full.problem, who: full.who, shape: full.shape, scope: 'In: Order history on web, out-of-stock handling. Out: subscriptions, scheduled reorders, reorder from email.', questions: full.questions, risks: full.risks },
    4: full,
  };
  const CHANGED = { 2: ['who', 'shape', 'scope', 'questions', 'risks'], 3: ['risks'], 4: ['scope'] };
  const VMETA = Object.fromEntries(D.showcaseVersions.map((v) => [v.version, v]));
  const SECTIONS = [['problem', 'Problem'], ['who', 'Who it is for'], ['shape', 'Shape of a solution'], ['scope', 'Scope'], ['questions', 'Open questions'], ['risks', 'Risks']];

  /* ---------- state ---------- */
  let S;
  function base() {
    return {
      mark: { screen: 'ideas-page', state: 'a-few-ideas' }, view: 'board', phone: false,
      ideas: clone(D.ideas), q: '', tags: [], group: 'maturity', expanded: {}, ask: null,
      capture: { text: '', phase: null }, quickadd: null, toast: null, deleted: null, highlight: null,
      detailId: SHOW, tab: 'grill', grill: { phase: 'pick', depth: 'normal', pick: 1 }, review: { phase: 'idle', checked: ['f1', 'f3', 'f4'] },
      chat: { phase: 'empty', messages: [] }, brief: { mode: 'view', version: 3, focus: false, from: 2, to: 3 }, files: { mode: null },
      overlay: null, surprise: null, triage: null, note: '',
    };
  }
  const find = (id) => S.ideas.find((i) => i.id === id) || D.many.find((i) => i.id === id);
  function newIdea(title, extra) {
    return Object.assign({ id: 'idea_new' + Date.now().toString(36), repo: D.REPO, title, maturity: 'spark', status: 'active', ready_suggested: false, tags: [], source: { kind: 'page' },
      notes: [{ at: new Date(NOW).toISOString(), text: title, via: 'page' }], brief: null, brief_versions: [], files: [], sketch: false, links: [], ticket: null, tickets: [], closed: null, costs: [], total_cost_usd: 0,
      created_at: new Date(NOW).toISOString(), updated_at: new Date(NOW).toISOString() }, extra || {});
  }
  const det = (id, more) => (s) => { s.view = 'detail'; s.detailId = id; if (more) more(s); };
  const sp = (phase, more) => (s) => { s.surprise = Object.assign({ phase, round: 1, cards: {}, focus: '' }, clone(more || {})); s.overlay = 'surprise'; };
  const tr = (phase, mode) => (s) => { det(SHOW)(s); find(SHOW).maturity = 'ready'; s.triage = { phase, mode: mode || 'one', tab: phase === 'preview' ? 'preview' : 'write' }; s.overlay = 'triage'; };

  const ROUTES = {
    'ideas-page': {
      'empty': (s) => { s.ideas = []; },
      'a-few-ideas': () => {},
      '200-ideas': (s) => { s.ideas = clone(D.ideas.concat(D.many)); },
      'filtered-or-grouped-by-maturity-status-a': (s) => { s.tags = ['feature']; s.group = 'status'; },
      'search-results': (s) => { s.q = 'checkout'; },
      'no-matches': (s) => { s.q = 'pet insurance'; },
      'ask-answering': (s) => { s.ask = { q: D.ask.q, phase: 'answering' }; },
      'ask-with-links': (s) => { s.ask = { q: D.ask.q, phase: 'done' }; },
      'phone': (s) => { s.phone = true; },
    },
    'quick-capture': {
      'page-box': (s) => { s.capture = { text: 'Let shoppers pause a subscription for a week', phase: null }; s.focus = '#capture-input'; },
      'header-quick-add-from-another-page': (s) => { s.view = 'followups'; s.quickadd = { text: 'Retry button on failed payouts', phase: 'open' }; },
      'saved-with-suggested-tags': (s) => { const n = newIdea('Let shoppers pause a subscription for a week', { id: 'idea_01JF6Q0P', tags: ['feature'] }); s.ideas.unshift(n); s.highlight = n.id; s.capture = { text: '', phase: 'saved', id: n.id, suggested: ['feature', 'app', 'ui'] }; },
      'error': (s) => { s.capture = { text: 'Let shoppers pause a subscription for a week', phase: 'error' }; },
    },
    'idea-detail': {
      'spark': det('idea_01JF4M8A'),
      'shaping': det(SHOW),
      'ready-suggested': det(SHOW, (s) => { const i = find(SHOW); i.ready_suggested = true; i.status = 'needs_you'; }),
      'in-work-123': det('idea_01JETT3B'),
      'split-into-several-tickets': det('idea_01JES9WX'),
      'closed': det('idea_01JEM5GQ'),
      'deleted-with-undo': (s) => { const i = find('idea_01JF2BKC'); s.deleted = { idea: i, idx: s.ideas.indexOf(i) }; s.ideas = s.ideas.filter((x) => x !== i); s.toast = { kind: 'undo', text: 'Deleted “' + i.title + '”' }; },
      'captured-elsewhere-telegram-a-run-claude': det('idea_01JF3LNG'),
      'phone': det(SHOW, (s) => { s.phone = true; }),
    },
    'the-brief': {
      'first-version': det(SHOW, (s) => { s.brief = { mode: 'view', version: 1, focus: true }; find(SHOW).brief_versions = D.showcaseVersions.slice(3); }),
      'updated-after-a-grill': det(SHOW, (s) => { s.brief = { mode: 'view', version: 2, focus: true, showChanges: true }; find(SHOW).brief_versions = D.showcaseVersions.slice(2); s.grill.phase = 'done'; }),
      'version-history-and-compare': det(SHOW, (s) => { s.brief = { mode: 'history', version: 3, focus: true, from: 2, to: 3 }; }),
      'edited-by-you': det(SHOW, (s) => { s.brief = { mode: 'view', version: 4, focus: true, showChanges: true }; find(SHOW).brief_versions = D.showcaseVersions.slice(0); }),
    },
    'grill-me': {
      'picking-depth': det(SHOW, (s) => { s.tab = 'grill'; s.grill.phase = 'pick'; }),
      'a-question': det(SHOW, (s) => { s.tab = 'grill'; s.grill.phase = 'question'; }),
      'done-brief-updated': det(SHOW, (s) => { s.tab = 'grill'; s.grill.phase = 'done'; s.brief = { mode: 'view', version: 2, showChanges: true }; find(SHOW).brief_versions = D.showcaseVersions.slice(2); }),
      'failed': det(SHOW, (s) => { s.tab = 'grill'; s.grill.phase = 'failed'; }),
    },
    'review': {
      'running': det(SHOW, (s) => { s.tab = 'review'; s.review.phase = 'running'; }),
      'findings': det(SHOW, (s) => { s.tab = 'review'; s.review.phase = 'findings'; s.brief.version = 2; find(SHOW).brief_versions = D.showcaseVersions.slice(2); }),
      'findings-applied-to-the-brief': det(SHOW, (s) => { s.tab = 'review'; s.review.phase = 'applied'; s.brief = { mode: 'view', version: 3, showChanges: true }; }),
      'failed': det(SHOW, (s) => { s.tab = 'review'; s.review.phase = 'failed'; }),
    },
    'chat': {
      'empty-with-example-prompts': det(SHOW, (s) => { s.tab = 'chat'; s.chat = { phase: 'empty', messages: [] }; }),
      'answering': det(SHOW, (s) => { s.tab = 'chat'; s.chat = { phase: 'answering', messages: clone(D.chat.messages.slice(0, 3)) }; }),
      'proposed-brief-edit-to-accept-or-reject': det(SHOW, (s) => { s.tab = 'chat'; s.chat = { phase: 'proposal', messages: clone(D.chat.messages.slice(0, 3)) }; }),
      'failed': det(SHOW, (s) => { s.tab = 'chat'; s.chat = { phase: 'failed', messages: clone(D.chat.messages.slice(0, 3)) }; }),
    },
    'files-and-sketch': {
      'upload': det(SHOW, (s) => { s.files.mode = 'upload'; s.focusSel = '#sec-files'; }),
      'image-preview': det(SHOW, (s) => { s.overlay = 'lightbox'; s.lightbox = 0; }),
      'whiteboard-open': det(SHOW, (s) => { s.overlay = 'whiteboard'; s.ai = false; }),
      'ai-drawing-on-the-whiteboard': det(SHOW, (s) => { s.overlay = 'whiteboard'; s.ai = true; }),
      'upload-too-large': det(SHOW, (s) => { s.files.mode = 'toolarge'; s.focusSel = '#sec-files'; }),
    },
    'surprise-me': {
      'the-button-with-an-optional-focus-box-so': sp('start', { focus: 'something for onboarding' }),
      'thinking': sp('thinking'),
      'three-cards-small-medium-bold': sp('cards'),
      'a-card-s-evidence-opened': sp('cards', { cards: { c2: { evidence: true } } }),
      'idea-the-card-kept-as-a-spark-idea': sp('cards', { cards: { c1: { kept: true } } }),
      'idea-run-the-idea-saved-its-ticket-on-th': sp('cards', { cards: { c2: { run: 'running' } } }),
      'idea-run-queued': sp('cards', { cards: { c2: { run: 'queued' } } }),
      'not-this-the-card-saved-as-a-closed-idea': sp('cards', { cards: { c3: { notthis: 'done', reason: 'Too big before the holidays; ask again in February.' } } }),
      '3-more': sp('cards', { round: 2, cards: { c1: { kept: true } } }),
      'nothing-new-to-suggest': sp('nothing'),
      'failed': sp('failed'),
      'phone': (s) => { sp('cards')(s); s.phone = true; },
    },
    'move-to-triage': {
      'issue-preview': tr('preview', 'one'),
      'one-ticket': tr('write', 'one'),
      'open-questions-answer-ask-me-when-it-run': (s) => { tr('write', 'one')(s); s.triage.qopen = true; s.triage.q = D.triage.questions.map((x, k) => ({ id: x.id, choice: ['answer', 'ask', 'coder'][k], answer: k === 0 ? 'Skip them and list them under the cart.' : '', constraint: k === 2 ? 'Same placement as the Cancel button' : '' })); },
      'several-tickets': tr('write', 'several'),
      'created': tr('created', 'several'),
      'github-failed': tr('failed', 'one'),
    },
  };
  const LABELS = {
    'ideas-page': 'Ideas page', 'quick-capture': 'Quick capture', 'idea-detail': 'Idea detail', 'the-brief': 'The brief', 'grill-me': 'Grill me',
    'review': 'Review', 'chat': 'Chat', 'files-and-sketch': 'Files and sketch', 'surprise-me': 'Surprise me', 'move-to-triage': 'Move to Triage',
  };

  function go(screen, state) {
    const scr = ROUTES[screen] ? screen : 'ideas-page';
    const st = ROUTES[scr][state] ? state : scr === 'ideas-page' ? 'a-few-ideas' : Object.keys(ROUTES[scr])[0];
    S = base();
    S.mark = { screen: scr, state: st };
    ROUTES[scr][st](S);
    if (S.toast && S.toast.kind === 'undo') startUndoTimer();
    render();
    window.scrollTo(0, 0);
    const pane = $('#frame'); if (pane) pane.scrollTop = 0;
    requestAnimationFrame(() => {
      if (S.focus) { const el = $(S.focus); if (el) { el.focus(); el.setSelectionRange && el.setSelectionRange(el.value.length, el.value.length); } }
      /* the page stays at the top, so the sticky header never lands mid-page */
    });
  }
  function applyHash() {
    const p = new URLSearchParams(location.hash.replace(/^#/, ''));
    const norm = (v) => slug(v || '');
    go(norm(p.get('screen')) || 'ideas-page', norm(p.get('state')));
  }

  /* ---------- rendering ---------- */
  function render() {
    const frame = $('#frame');
    frame.classList.toggle('phone', !!S.phone);
    document.body.classList.toggle('has-phone', !!S.phone);
    const app = $('#app');
    app.setAttribute('data-screen', S.mark.screen);
    app.setAttribute('data-state', S.mark.state);
    document.querySelectorAll('#mainnav a').forEach((a) => {
      const on = (a.dataset.nav === 'ideas' && S.view !== 'followups') || (a.dataset.nav === 'followups' && S.view === 'followups');
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    app.innerHTML = S.view === 'detail' ? detailPage(find(S.detailId)) : S.view === 'followups' ? followupsPage() : ideasPage();
    $('#topbar').classList.toggle('qa-open', !!S.quickadd);
    $('#quickadd-pop').innerHTML = quickAdd();
    $('#quickadd-btn').setAttribute('aria-expanded', S.quickadd ? 'true' : 'false');
    $('#overlay-root').innerHTML = (S.quickadd ? '<div class="scrim qa-scrim" data-act="qa-close"></div>' : '') + overlay();
    $('#toast-root').innerHTML = toast();
    renderSwitcher();
  }

  /* ----- Ideas page ----- */
  function ideasPage() {
    const n = S.ideas.length;
    return '<section class="ideas' + (S.filtersOpen ? ' fopen' : '') + '" id="ideas-page"><div class="ideas-inner">' +
      '<div class="ideas-head">' +
        '<div class="ideas-title"><div><h1>Ideas</h1><p class="sub">' + (n ? n + ' ideas in ' + esc(D.REPO) + ' · kept in mifal until you move one to Triage' : 'Ideas for ' + esc(D.REPO) + ' · kept in mifal until you move one to Triage') + '</p></div>' +
        '<button type="button" class="btn btn-surprise" id="surprise-btn" data-act="surprise-open" aria-label="Surprise me: get three new idea suggestions" title="Surprise me: get three new idea suggestions">' + ic('sparkles') + '<span>Surprise me</span></button></div>' +
        captureBox() + toolbar() + askPanel() +
      '</div><div id="board-wrap">' + boardWrap() + '</div></div></section>';
  }
  function captureBox() {
    const c = S.capture;
    let msg = '';
    if (c.phase === 'saved') {
      const i = find(c.id);
      msg = '<div class="capture-msg ok" id="capture-saved" role="status">' + ic('check') + '<div><strong>Saved to Spark.</strong> <span class="muted">Suggested tags, tap to keep:</span> <span class="chips inline">' +
        c.suggested.map((t) => '<button type="button" class="chip tag-chip t-' + (TINT[t] || 'yellow') + '" aria-pressed="' + (i && i.tags.includes(t)) + '" data-act="toggle-tag" data-id="' + esc(c.id) + '" data-tag="' + esc(t) + '">' + (i && i.tags.includes(t) ? ic('check') : ic('plus')) + esc(t) + '</button>').join('') +
        '</span> <button type="button" class="linkish" data-act="open" data-id="' + esc(c.id) + '">Open idea</button></div><button type="button" class="icon-btn" data-act="capture-dismiss" aria-label="Dismiss">' + ic('x') + '</button></div>';
    } else if (c.phase === 'error') {
      msg = '<div class="capture-msg err" id="capture-error" role="alert">' + ic('alert') + '<div>' + esc(D.errors.capture) + '</div><button type="button" class="btn btn-outline btn-sm" data-act="capture-retry">Try again</button></div>';
    }
    return '<form class="capture" id="capture-form" data-form="capture" autocomplete="off">' +
      '<span class="capture-pad" aria-hidden="true">' + ic('bulb') + '</span>' +
      '<label for="capture-input" class="sr-only">New idea, one line is enough</label>' +
      '<input id="capture-input" class="capture-input' + (c.phase === 'error' ? ' is-invalid' : '') + '" placeholder="Drop an idea…" value="' + esc(c.text) + '" maxlength="500"' + (c.phase === 'error' ? ' aria-invalid="true" aria-describedby="capture-error"' : '') + '>' +
      '<kbd class="hide-narrow">Enter</kbd><button type="submit" class="btn btn-primary btn-sm" id="capture-save">Save</button></form>' + msg;
  }
  function tagsInUse() {
    const m = {};
    S.ideas.forEach((i) => i.tags.forEach((t) => { m[t] = (m[t] || 0) + 1; }));
    const order = D.STARTER_TAGS.filter((t) => m[t]).concat(Object.keys(m).filter((t) => !D.STARTER_TAGS.includes(t)));
    return order.map((t) => [t, m[t]]);
  }
  function toolbar() {
    if (!S.ideas.length) return '';
    return '<div class="toolbar">' +
      '<div class="field field-search">' + ic('search') + '<label for="search" class="sr-only">Search ideas</label><input id="search" type="search" placeholder="Search notes, briefs and tags" value="' + esc(S.q) + '"></div>' +
      '<button type="button" class="btn btn-outline filter-toggle" data-act="toggle-filters" aria-expanded="' + !!S.filtersOpen + '" aria-controls="filters">' + ic('search') + 'Filters' + (S.tags.length ? ' · ' + S.tags.length : '') + '</button>' +
      '<form class="field field-ask" data-form="ask" id="ask-form">' + ic('brain') + '<label for="ask-input" class="sr-only">Ask your ideas</label><input id="ask-input" placeholder="Ask your ideas… “what did I decide about GraphQL?”" value="' + esc(S.ask ? S.ask.q : '') + '"><button type="submit" class="btn btn-outline btn-sm">Ask</button></form>' +
      '</div><div class="filters" id="filters"><div class="chips" role="group" aria-label="Filter by tag">' +
      tagsInUse().map(([t, n]) => '<button type="button" class="chip tag-chip t-' + (TINT[t] || 'yellow') + '" aria-pressed="' + S.tags.includes(t) + '" data-act="filter-tag" data-tag="' + esc(t) + '">#' + esc(t) + ' <span class="chip-n">' + n + '</span></button>').join('') +
      (S.tags.length ? '<button type="button" class="linkish" data-act="clear-tags">Clear</button>' : '') +
      '</div><label class="group-by" for="group">Group by <select id="group">' + [['maturity', 'Maturity'], ['status', 'Status'], ['tag', 'Tag']].map(([v, l]) => '<option value="' + v + '"' + (S.group === v ? ' selected' : '') + '>' + l + '</option>').join('') + '</select></label></div>';
  }
  function askPanel() {
    const a = S.ask;
    if (!a) return '';
    if (a.phase === 'answering') {
      return '<div class="ask-panel" id="ask-panel" aria-live="polite"><div class="ask-q">' + ic('brain') + '<span>“' + esc(a.q) + '”</span></div>' +
        '<p class="ask-a">' + esc(D.ask.answer.slice(0, 92)) + '<span class="caret" aria-hidden="true"></span></p>' +
        '<div class="ask-meta"><span class="spinner" aria-hidden="true"></span>Reading ' + S.ideas.length + ' ideas: titles, notes, briefs and tags…<button type="button" class="linkish" data-act="ask-close">Stop</button></div></div>';
    }
    return '<div class="ask-panel" id="ask-panel"><div class="ask-q">' + ic('brain') + '<span>“' + esc(a.q) + '”</span><button type="button" class="icon-btn" data-act="ask-close" aria-label="Close answer">' + ic('x') + '</button></div>' +
      '<p class="ask-a">' + esc(D.ask.answer) + '</p><div class="ask-links">' + D.ask.links.map((id) => { const i = find(id); return '<button type="button" class="mini-note t-' + tint(i) + '" data-act="open" data-id="' + esc(id) + '"><span class="mini-mat">' + MAT[i.maturity].label + '</span>' + esc(i.title) + '</button>'; }).join('') +
      '</div><div class="ask-meta">' + usd(D.ask.cost) + ' · answered from ' + S.ideas.length + ' ideas · Ask runs only when you ask</div></div>';
  }
  function matches(i) {
    if (S.tags.length && !S.tags.every((t) => i.tags.includes(t))) return false;
    if (!S.q.trim()) return true;
    const q = S.q.trim().toLowerCase();
    const hay = [i.title, i.tags.join(' '), (i.notes || []).map((n) => n.text).join(' '), i.brief ? Object.values(i.brief).flat().join(' ') : ''].join(' ').toLowerCase();
    return hay.includes(q);
  }
  function hl(text) {
    const t = esc(text);
    const q = S.q.trim();
    if (!q) return t;
    const re = new RegExp('(' + esc(q).replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ')', 'ig');
    return t.replace(re, '<mark>$1</mark>');
  }
  function groups(list) {
    if (S.group === 'status') return D.STATUSES.map((g) => ({ id: g.id, label: g.label, hint: { active: 'Moving along', needs_you: 'Waiting for your call', parked: 'On hold, not closed' }[g.id], items: list.filter((i) => i.status === g.id && i.maturity !== 'closed') })).concat([{ id: 'closed', label: 'Closed', hint: 'Kept and searchable', items: list.filter((i) => i.maturity === 'closed') }]);
    if (S.group === 'tag') {
      const tags = tagsInUse().map(([t]) => t);
      return tags.map((t) => ({ id: 'tag-' + t, label: '#' + t, tint: TINT[t], items: list.filter((i) => i.tags.includes(t)) })).concat([{ id: 'tag-none', label: 'No tag', items: list.filter((i) => !i.tags.length) }]).filter((g) => g.items.length);
    }
    return D.MATURITIES.map((m) => ({ id: m.id, label: m.label, hint: m.hint, items: list.filter((i) => i.maturity === m.id), drop: true }));
  }
  function boardWrap() {
    if (!S.ideas.length) return emptyBoard();
    const list = S.ideas.filter(matches);
    let summary = '';
    if (S.q.trim() || S.tags.length) {
      summary = '<p class="result-line" id="result-line" role="status">' + (list.length ? '<strong>' + list.length + '</strong> ' + (list.length === 1 ? 'idea matches' : 'ideas match') : 'No idea matches') +
        (S.q.trim() ? ' “' + esc(S.q.trim()) + '” in titles, notes, briefs and tags' : '') + (S.tags.length ? ' · tagged ' + S.tags.map((t) => '#' + esc(t)).join(' + ') : '') +
        (S.group !== 'maturity' ? ' · grouped by ' + S.group : '') + ' <button type="button" class="linkish" data-act="clear-all">Clear</button></p>';
    }
    if (!list.length) {
      return '<div class="nomatch" id="no-matches" role="status"><div class="nomatch-note">' + ic('search') + '<h2>Nothing matches “' + esc(S.q.trim() || S.tags.join(', ')) + '”</h2><p>Search looks at words in titles, notes, briefs and tags, closed ideas included. Try fewer words, or keep it as a new idea.</p>' +
        '<div class="row-gap"><button type="button" class="btn btn-primary btn-sm" data-act="capture-query">' + ic('plus') + 'Save “' + esc(S.q.trim()) + '” as an idea</button><button type="button" class="btn btn-outline btn-sm" data-act="ask-query">' + ic('brain') + 'Ask instead</button><button type="button" class="btn btn-ghost btn-sm" data-act="clear-all">Clear search</button></div></div></div>';
    }
    const gs = groups(list);
    const activeCol = gs.some((g) => g.id === S.col) ? S.col : gs[0].id;
    gs.forEach((g) => { g.active = g.id === activeCol; });
    const tabs = '<div class="col-tabs" role="tablist" aria-label="Columns">' + gs.map((g) => '<button type="button" role="tab" class="col-tab" data-act="col-jump" data-col="' + g.id + '" aria-selected="' + g.active + '">' + esc(g.label) + ' <span>' + g.items.length + '</span></button>').join('') + '</div>';
    return summary + tabs + '<div class="board" id="board" data-group="' + S.group + '">' + gs.map(column).join('') + '</div>' +
      (S.group === 'maturity' ? '<p class="board-hint hide-narrow">Drag a note to move it. Keyboard: focus a note, then Alt + ← / →. Dropping on In work opens Move to Triage.</p>' : '<p class="board-hint hide-narrow">Drag works when grouped by maturity.</p>');
  }
  function column(g) {
    const cap = S.expanded[g.id] ? 9999 : 40;
    const shown = g.items.slice(0, cap);
    const more = g.items.length - shown.length;
    return '<section class="col col-' + g.id + (g.active ? ' is-active' : '') + (g.tint ? ' col-t-' + g.tint : '') + '" id="col-' + g.id + '" aria-labelledby="colh-' + g.id + '">' +
      '<header class="col-head"><span class="col-dot" aria-hidden="true"></span><h2 id="colh-' + g.id + '">' + esc(g.label) + '</h2><span class="col-count">' + g.items.length + '</span></header>' +
      (g.hint ? '<p class="col-hint">' + esc(g.hint) + '</p>' : '') +
      '<div class="col-body"' + (g.drop ? ' data-drop="' + g.id + '"' : '') + '>' +
      (shown.length ? shown.map(note).join('') : '<div class="col-empty">' + (g.drop ? 'Drop a note here' : 'Nothing here') + '</div>') +
      (more > 0 ? '<button type="button" class="btn btn-ghost btn-sm col-more" data-act="col-more" data-col="' + g.id + '">Show ' + more + ' more</button>' : '') +
      '</div></section>';
  }
  function note(i) {
    const foot = [];
    if (i.source && i.source.kind !== 'page') foot.push('<span class="nf" role="img" aria-label="Captured from ' + esc(SRC[i.source.kind].label) + '" title="Captured from ' + esc(SRC[i.source.kind].label) + '">' + ic(SRC[i.source.kind].ico) + '</span>');
    if (i.files && i.files.length) foot.push('<span class="nf" role="img" aria-label="' + i.files.length + ' files" title="' + i.files.length + ' files">' + ic('clip') + i.files.length + '</span>');
    if (i.sketch) foot.push('<span class="nf" role="img" aria-label="Has a sketch" title="Has a sketch">' + ic('pen') + '</span>');
    if (i.ticket) foot.push('<span class="nf nf-ticket">#' + i.ticket.number + ' · ' + esc(i.ticket.column) + '</span>');
    if (i.tickets && i.tickets.length) foot.push('<span class="nf nf-ticket">' + i.tickets.length + ' tickets</span>');
    if (i.total_cost_usd > 0) foot.push('<span class="nf">' + usd(i.total_cost_usd) + '</span>');
    const drag = S.group === 'maturity';
    return '<article class="note t-' + tint(i) + (i.ready_suggested ? ' is-suggest' : '') + (S.highlight === i.id ? ' is-new' : '') + (i.maturity === 'closed' ? ' is-closed' : '') + '" id="note-' + esc(i.id) + '" data-id="' + esc(i.id) + '" tabindex="0" role="button"' + (drag ? ' draggable="true"' : '') +
      ' aria-label="' + esc(i.title.slice(0, 120)) + ', ' + MAT[i.maturity].label + '" style="--tilt:' + tilt(i.id) + 'deg">' +
      '<span class="tape" aria-hidden="true"></span>' +
      (i.ready_suggested ? '<span class="note-flag">' + ic('sparkles') + 'Ready?</span>' : '') +
      '<h3 class="note-title" title="' + esc(i.title) + '">' + hl(i.title) + '</h3>' +
      (i.tags.length ? '<p class="note-tags">' + i.tags.map((t) => '<span>#' + hl(t) + '</span>').join('') + '</p>' : '') +
      '<div class="note-foot">' + foot.join('') + '<span class="nf nf-age">' + age(i.created_at) + '</span></div></article>';
  }
  function emptyBoard() {
    return '<div class="board board-empty" id="board">' + D.MATURITIES.map((m, k) => '<section class="col col-' + m.id + '" id="col-' + m.id + '"><header class="col-head"><span class="col-dot" aria-hidden="true"></span><h2>' + m.label + '</h2><span class="col-count">0</span></header><p class="col-hint">' + m.hint + '</p><div class="col-body">' +
      (k === 0 ? '<div class="note note-ghost t-yellow" style="--tilt:-1.2deg"><span class="tape" aria-hidden="true"></span><h3 class="note-title">Your first idea lands here</h3><p class="ghost-p">Type one line in the box above and press Enter. Or send it to the mifal bot on Telegram, or run <code>mifal idea add</code>.</p></div>' +
        '<button type="button" class="btn btn-outline btn-sm ghost-surprise" data-act="surprise-open">' + ic('sparkles') + 'No idea yet? Surprise me</button>' : '<div class="col-empty">' + (k === 4 ? 'Closed ideas stay searchable' : '') + '</div>') +
      '</div></section>').join('') + '</div>';
  }

  /* ----- another page (header quick add) ----- */
  function followupsPage() {
    const rows = [
      ['F-44', 'Reviewer: the coupon form has no loading state', 'run #121 · 2 h'],
      ['F-43', 'Checkout tests take 9 minutes; split the Safari job', 'run #119 · 1 d'],
      ['F-41', 'Refund email says “order” where it means “parcel”', 'run #117 · 3 d'],
    ];
    return '<section class="followups" id="followups-page"><h1>Follow-ups</h1><p class="sub">Things runs left for later in ' + esc(D.REPO) + '.</p><ul class="fu-list">' +
      rows.map((r) => '<li class="fu-row"><span class="fu-id">' + r[0] + '</span><span class="fu-t">' + esc(r[1]) + '<small>' + r[2] + '</small></span><button type="button" class="btn btn-ghost btn-sm" data-act="save-fu" data-t="' + esc(r[1]) + '">' + ic('bulb') + 'Save as idea</button></li>').join('') + '</ul></section>';
  }
  function quickAdd() {
    const q = S.quickadd;
    if (!q) return '';
    if (q.phase === 'saved') {
      return '<div class="qa-pop" role="dialog" aria-label="Quick add idea" id="quickadd"><p class="qa-ok">' + ic('check') + '<span><strong>Saved to Ideas · Spark</strong><br><span class="muted">Suggested: #feature #infra</span></span></p><div class="row-gap"><button type="button" class="btn btn-outline btn-sm" data-act="qa-open">Open idea</button><button type="button" class="btn btn-ghost btn-sm" data-act="qa-close">Done</button></div></div>';
    }
    return '<form class="qa-pop" role="dialog" aria-label="Quick add idea" id="quickadd" data-form="quickadd"><label for="qa-input" class="qa-lab">' + ic('bulb') + 'New idea for ' + esc(D.REPO) + '</label>' +
      '<input id="qa-input" class="input" value="' + esc(q.text) + '" placeholder="One line is enough" autocomplete="off"><div class="qa-foot"><span class="muted">Enter saves · Esc closes</span><button type="submit" class="btn btn-primary btn-sm">Save idea</button></div></form>';
  }

  /* ----- Idea detail ----- */
  function stepper(i) {
    const idx = D.MATURITIES.findIndex((m) => m.id === i.maturity);
    return '<ol class="stepper" aria-label="Maturity">' + D.MATURITIES.map((m, k) => '<li><button type="button" class="step' + (k < idx ? ' done' : '') + (k === idx ? ' current' : '') + (m.id === 'ready' && i.ready_suggested ? ' suggest' : '') + '" data-act="set-mat" data-mat="' + m.id + '"' + (k === idx ? ' aria-current="step"' : '') + '>' + m.label + '</button></li>').join('') + '</ol>';
  }
  function banners(i) {
    const out = [];
    if (i.ready_suggested) {
      out.push('<div class="banner banner-suggest" id="ready-banner">' + ic('sparkles') + '<div><strong>This looks Ready.</strong> The brief covers the problem, who it is for, a shape, scope and risks; review found no blocker. One open question is left (quantities), which a run can decide. <span class="muted">You confirm it; nothing moves by itself.</span></div><div class="row-gap"><button type="button" class="btn btn-primary btn-sm" data-act="confirm-ready">Mark Ready</button><button type="button" class="btn btn-ghost btn-sm" data-act="dismiss-ready">Not yet</button></div></div>');
    }
    if (i.ticket) {
      const steps = [['ticket', 'Ticket'], ['queued', 'Queued'], ['running', 'Running'], ['pr', 'PR'], ['merged', 'Merged']];
      const at = steps.findIndex((s) => s[0] === i.ticket.step);
      out.push('<div class="banner banner-work" id="ticket-banner">' + ic('ticket') + '<div class="bw-main"><strong>In work → <a href="#" class="tk">#' + i.ticket.number + '</a></strong> <span class="muted">on Development · ' + esc(i.ticket.column) + (i.ticket.pr ? ' · PR #' + i.ticket.pr + ' waits for your review' : '') + '</span>' +
        '<ol class="progress">' + steps.map((s, k) => '<li class="' + (k < at ? 'done' : k === at ? 'now' : '') + '">' + s[1] + '</li>').join('') + '</ol></div><a href="#" class="btn btn-outline btn-sm">Open on Board</a></div>');
    }
    if (i.tickets && i.tickets.length) {
      out.push('<div class="banner banner-work" id="tickets-banner">' + ic('ticket') + '<div class="bw-main"><strong>Split into ' + i.tickets.length + ' tickets</strong> <span class="muted">under umbrella #140 · 1 of 3 merged</span><ul class="split-list">' +
        i.tickets.map((t) => '<li><a href="#" class="tk">#' + t.number + '</a> ' + esc(t.title) + ' <span class="pill pill-' + t.step + '">' + esc(t.column) + '</span></li>').join('') + '</ul></div></div>');
    }
    if (i.closed) {
      out.push('<div class="banner banner-closed" id="closed-banner">' + ic('archive') + '<div><strong>Closed on ' + fdate(i.closed.at) + '.</strong> ' + esc(i.closed.reason) + ' <span class="muted">Closed ideas stay searchable' + (i.source.kind === 'surprise' ? ', and Surprise me will not propose this again' : '') + '.</span></div><button type="button" class="btn btn-outline btn-sm" data-act="reopen">Reopen</button></div>');
    }
    if (i.source && !['page', 'header'].includes(i.source.kind) && i.source.kind !== 'telegram' || (i.source && i.source.kind === 'telegram' && S.mark.screen === 'idea-detail' && S.mark.state.startsWith('captured'))) {
      const s = SRC[i.source.kind];
      out.push('<div class="banner banner-source" id="source-banner">' + ic(s.ico) + '<div><strong>Captured from ' + esc(s.label) + '</strong> <span class="muted">· ' + esc(i.source.detail || '') + '</span>' +
        (i.source.kind === 'run' ? '<br><span class="muted">Saved by the Coder when </span><a href="#" class="tk">run ' + esc(i.source.ref) + '</a><span class="muted"> hit this. The text is kept as written.</span>' : '') + '</div></div>');
    }
    return out.join('');
  }
  function detailPage(i) {
    if (!i) return '<p class="pad">This idea no longer exists.</p>';
    const ready = i.maturity === 'ready' || i.ready_suggested;
    return '<section class="detail" id="idea-detail">' +
      '<div class="detail-head">' +
        '<button type="button" class="link-back" id="back-to-board" data-act="back">' + ic('back') + 'Ideas</button>' +
        '<div class="dh-row"><div class="dh-main"><div class="dh-title"><span class="swatch t-' + tint(i) + '" aria-hidden="true"></span><h1 id="idea-title">' + esc(i.title) + '</h1></div>' +
        '<div class="dh-meta">' + stepper(i) +
          '<span class="chip chip-status s-' + i.status + '">' + esc(D.STATUSES.find((s) => s.id === i.status).label) + '</span>' +
          '<span class="chips inline">' + i.tags.map((t) => '<span class="chip tag-chip t-' + (TINT[t] || 'yellow') + '">#' + esc(t) + '</span>').join('') + '<button type="button" class="chip chip-add" data-act="noop" aria-label="Add tag">' + ic('plus') + 'tag</button></span>' +
          '<span class="chip chip-cost" id="idea-cost" title="' + esc((i.costs || []).map((c) => c.kind + ' ' + usd(c.usd)).join(' · ') || 'No AI spend yet') + '">' + usd(i.total_cost_usd) + ' total</span>' +
        '</div></div>' +
        '<div class="dh-right"><div class="dh-actions detail-actions">' +
          (i.maturity === 'closed' ? '' : i.ticket || (i.tickets && i.tickets.length) ? '' : '<button type="button" class="btn ' + (ready ? 'btn-primary' : 'btn-quiet') + '" id="move-triage-btn" data-act="triage-open" aria-describedby="triage-help">' + ic('github') + 'Move to Triage</button>') +
          (i.maturity !== 'closed' ? '<button type="button" class="icon-btn bordered" data-act="close-idea" aria-label="Close idea" title="Close idea">' + ic('archive') + '</button>' : '') +
          '<button type="button" class="icon-btn bordered danger" id="delete-btn" data-act="delete" aria-label="Delete idea" title="Delete permanently">' + ic('trash') + '</button>' +
        '</div>' + (i.maturity === 'closed' || i.ticket || (i.tickets && i.tickets.length) ? '' : '<p class="dh-help" id="triage-help">' + (ready ? 'Creates a GitHub issue from the brief.' : 'Creates a GitHub issue from the brief. Best once the idea is Ready.') + '</p>') + '</div></div>' +
        '<div class="jump-bar" id="jump-bar" role="group" aria-label="Jump to the AI tools"><button type="button" class="btn btn-outline btn-sm" data-act="jump-ai" data-tab="grill">' + ic('flame') + 'Grill me</button><button type="button" class="btn btn-outline btn-sm" data-act="jump-ai" data-tab="review">' + ic('shield') + 'Review</button><button type="button" class="btn btn-outline btn-sm" data-act="jump-ai" data-tab="chat">' + ic('chat') + 'Chat</button></div>' +
        banners(i) +
      '</div>' +
      '<div class="panes"><div class="pane-left" id="pane-brief">' + notesSec(i) + briefSec(i) + filesSec(i) + linksSec(i) + '</div>' +
      '<aside class="pane-right" id="pane-ai" aria-label="Grill, Review and Chat">' + aiPane(i) + '</aside></div></section>';
  }
  function notesSec(i) {
    return '<section class="sec" id="sec-notes"><div class="sec-head"><h2>Notes</h2><span class="muted small">kept as written</span></div><div class="notes-stack">' +
      (i.notes.length ? i.notes : [{ at: i.created_at, text: i.title, via: SRC[i.source.kind].label }]).map((n, k) => '<div class="paper t-' + tint(i) + '" style="--tilt:' + TILTS[(k + 3) % 8] * 0.5 + 'deg"><p>' + esc(n.text) + '</p><small>' + ftime(n.at) + ' · ' + esc(n.via) + '</small></div>').join('') +
      '</div><form class="add-note" data-form="note"><label for="note-input" class="sr-only">Add a note</label><input id="note-input" class="input" placeholder="Add a note…" autocomplete="off"><button type="submit" class="btn btn-outline btn-sm">Add</button></form></section>';
  }
  function briefFor(i) {
    if (i.id === SHOW) return BRIEFS[S.brief.version] || BRIEFS[3];
    return i.brief;
  }
  function briefSec(i) {
    const b = briefFor(i);
    const isShow = i.id === SHOW;
    const v = isShow ? S.brief.version : (b ? 1 : 0);
    const meta = isShow ? VMETA[v] : null;
    const head = '<div class="sec-head"><h2>The brief</h2>' +
      (b ? '<span class="vpill' + (meta && meta.by === 'you' ? ' by-you' : '') + '" id="brief-version">v' + v + (meta ? ' · ' + fdate(meta.date) + ' · ' + esc({ ai: 'first version', grill: 'after a grill', review: 'review applied', you: 'edited by you' }[meta.by]) : '') + '</span>' : '') +
      '<span class="grow"></span>' + (b ? '<button type="button" class="btn btn-ghost btn-sm" id="brief-history-btn" data-act="brief-history" aria-pressed="' + (S.brief.mode === 'history') + '">' + ic('history') + 'History</button><button type="button" class="btn btn-ghost btn-sm" id="brief-edit-btn" data-act="brief-edit">' + ic('pen') + 'Edit</button>' : '') + '</div>';
    if (!b) {
      return '<section class="sec" id="sec-brief">' + head + '<div class="brief-empty"><p><strong>No brief yet.</strong> It is a one-line Spark. A brief appears when you grill, review or chat about it, or write one yourself.</p><div class="row-gap"><button type="button" class="btn btn-primary btn-sm" data-act="tab" data-tab="grill">' + ic('flame') + 'Grill me</button><button type="button" class="btn btn-outline btn-sm" data-act="brief-write">Write it myself</button></div></div></section>';
    }
    if (S.brief.mode === 'history' && isShow) return '<section class="sec focus-ring-soft" id="sec-brief">' + head + historyView(i) + '</section>';
    if (S.brief.mode === 'edit' && isShow) {
      return '<section class="sec" id="sec-brief">' + head + '<form class="brief-edit" data-form="brief-edit">' + SECTIONS.map(([k, l]) => '<label class="fl" for="be-' + k + '">' + l + '</label><textarea id="be-' + k + '" class="input" rows="' + (k === 'problem' || k === 'shape' ? 3 : 2) + '">' + esc([].concat(b[k] || '').join('\n')) + '</textarea>').join('') +
        '<div class="row-gap end"><button type="button" class="btn btn-ghost btn-sm" data-act="brief-cancel">Cancel</button><button type="submit" class="btn btn-primary btn-sm">Save as v' + (Object.keys(VMETA).length >= v + 1 ? v + 1 : 4) + '</button></div></form></section>';
    }
    const changed = S.brief.showChanges && CHANGED[v] ? CHANGED[v] : [];
    const notice = changed.length && meta ? '<p class="brief-notice' + (meta.by === 'you' ? ' by-you' : '') + '">' + ic(meta.by === 'you' ? 'pen' : meta.by === 'grill' ? 'flame' : 'shield') + esc(meta.msg) + ' · <button type="button" class="linkish" data-act="brief-history">Compare with v' + (v - 1) + '</button></p>' : '';
    const filled = SECTIONS.map(([k, l]) => {
      const val = b[k];
      const empty = !val || (Array.isArray(val) && !val.length);
      const body = empty ? '<p class="muted">Not covered yet.</p>' : Array.isArray(val) ? '<ul>' + val.map((x) => '<li>' + esc(x) + '</li>').join('') + '</ul>' : '<p>' + esc(val) + '</p>';
      return '<div class="bsec' + (changed.includes(k) ? ' changed' : '') + '"><h3>' + l + (changed.includes(k) ? '<span class="chg">' + (meta.by === 'you' ? 'edited' : 'updated') + '</span>' : '') + '</h3>' + body + '</div>';
    }).join('');
    return '<section class="sec' + (S.brief.focus ? ' focus-ring-soft' : '') + '" id="sec-brief">' + head + notice + '<div class="brief-body">' + filled + '</div></section>';
  }
  function historyView(i) {
    const vs = D.showcaseVersions;
    const a = S.brief.from, b = S.brief.to;
    const diff = VMETA[b].diff.split('\n').map((l) => '<div class="dl ' + (l[0] === '+' ? 'add' : l[0] === '-' ? 'del' : '') + '"><span aria-hidden="true">' + esc(l[0]) + '</span>' + esc(l.slice(2)) + '</div>').join('');
    return '<div class="history" id="brief-history"><ol class="vlist" aria-label="Versions">' + vs.map((v) => '<li><button type="button" class="vrow' + (v.version === b ? ' on' : '') + (v.version === a ? ' from' : '') + '" data-act="pick-version" data-v="' + v.version + '"><strong>v' + v.version + '</strong><span>' + esc(v.msg) + '</span><small>' + ftime(v.date) + '</small></button></li>').join('') + '</ol>' +
      '<div class="compare"><div class="compare-head">' + ic('diff') + 'Compare <strong>v' + a + '</strong> → <strong>v' + b + '</strong><span class="grow"></span></div><div class="compare-actions"><button type="button" class="btn btn-outline btn-sm" data-act="brief-restore">Restore v' + a + '</button><button type="button" class="btn btn-primary btn-sm" data-act="brief-close-history">Done</button></div><div class="diff">' + diff + '</div></div></div>';
  }
  function thumb(f, k) {
    return '<button type="button" class="thumb tone-' + (f.tone || 'a') + '" data-act="lightbox" data-k="' + k + '" aria-label="Preview ' + esc(f.name) + '" title="' + esc(f.name) + '"><span class="wire" aria-hidden="true"><i></i><i></i><i></i><b></b></span><span class="thumb-name"><span class="tn">' + esc(f.name) + '</span></span></button>';
  }
  function filesSec(i) {
    const imgs = i.files.filter((f) => f.kind === 'image');
    const docs = i.files.filter((f) => f.kind !== 'image');
    const m = S.files.mode;
    let status = '';
    if (m === 'upload') status = '<div class="up-row" id="upload-progress">' + ic('image') + '<div class="up-main"><span>checkout-sketch-photo.jpg <span class="muted">· 3.1 MB</span></span><span class="bar"><span style="width:64%"></span></span></div><span class="muted small">64%</span><button type="button" class="icon-btn" data-act="noop" aria-label="Cancel upload">' + ic('x') + '</button></div>';
    if (m === 'toolarge') status = '<div class="up-row err" id="upload-error" role="alert">' + ic('alert') + '<div class="up-main">' + esc(D.errors.upload) + '</div><button type="button" class="icon-btn" data-act="files-clear" aria-label="Dismiss">' + ic('x') + '</button></div>';
    return '<section class="sec" id="sec-files"><div class="sec-head"><h2>Files and sketch</h2><span class="muted small">stored on this machine</span></div>' +
      '<div class="files-grid">' + imgs.map(thumb).join('') +
      (i.sketch || i.id === SHOW ? '<button type="button" class="thumb sketch-tile" id="open-whiteboard" data-act="whiteboard">' + sketchSvg(false) + '<span class="thumb-name" title="Sketch · 7 shapes">' + ic('pen') + '<span class="tn">Sketch · 7 shapes</span></span></button>' : '<button type="button" class="thumb sketch-tile empty" data-act="whiteboard">' + ic('pen') + '<span class="thumb-name"><span class="tn">Open whiteboard</span></span></button>') +
      '</div>' +
      (docs.length ? '<ul class="doc-list">' + docs.map((f) => '<li>' + ic('file') + '<span>' + esc(f.name) + '</span><span class="muted small">' + esc(f.size) + '</span></li>').join('') + '</ul>' : '') +
      status +
      '<label class="dropzone' + (m === 'upload' ? ' is-over' : '') + '" for="file-input">' + ic('upload') + '<span><strong>Drop images or files</strong>, or click to attach · up to 25 MB each</span><input id="file-input" type="file" class="sr-only" multiple></label></section>';
  }
  function linksSec(i) {
    const L = { ticket: 'ticket', brain: 'brain', idea: 'bulb', url: 'globe' };
    return '<section class="sec" id="sec-links"><div class="sec-head"><h2>Links</h2><span class="grow"></span><button type="button" class="btn btn-ghost btn-sm" data-act="noop">' + ic('plus') + 'Link</button></div>' +
      (i.links.length ? '<ul class="link-list">' + i.links.map((l) => '<li>' + ic(L[l.kind]) + '<a href="#" ' + (l.kind === 'idea' ? 'data-act="open" data-id="' + esc(l.ref) + '"' : '') + '>' + esc(l.title) + '</a><span class="muted small">' + esc(l.ref) + (l.state ? ' · ' + l.state : '') + '</span></li>').join('') + '</ul>' : '<p class="muted small">URLs, tickets, brain notes and other ideas you link show here.</p>') + '</section>';
  }

  /* ----- right pane: Grill / Review / Chat ----- */
  function aiPane(i) {
    const tabs = [['grill', 'Grill me', 'flame', '$0.82'], ['review', 'Review', 'shield', '$0.54'], ['chat', 'Chat', 'chat', '$0.21']];
    const spent = i.id === SHOW;
    return '<div class="ai-tabs" role="tablist" aria-label="AI tools">' + tabs.map(([id, l, icn, c]) => '<button type="button" role="tab" id="tab-' + id + '" class="ai-tab" aria-selected="' + (S.tab === id) + '" aria-controls="panel-ai" data-act="tab" data-tab="' + id + '">' + ic(icn) + l + (spent ? '<small>' + c + '</small>' : '') + '</button>').join('') +
      '</div><div class="ai-panel" id="panel-ai" role="tabpanel" aria-labelledby="tab-' + S.tab + '">' + (S.tab === 'grill' ? grillPanel(i) : S.tab === 'review' ? reviewPanel(i) : chatPanel(i)) + '</div>';
  }
  function grillPanel() {
    const g = S.grill, G = D.grill;
    if (g.phase === 'pick') {
      return '<div class="ai-intro"><h3>Grill me</h3><p>The feature grill asks you hard questions about this idea. Your answers update the brief as a new version.</p></div>' +
        '<fieldset class="depths" id="grill-depth"><legend class="sr-only">Depth</legend>' + G.depths.map((d) => '<label class="depth' + (g.depth === d.id ? ' on' : '') + '"><input type="radio" name="depth" value="' + d.id + '"' + (g.depth === d.id ? ' checked' : '') + ' data-act="depth"><span class="d-l">' + d.label + '</span><span class="d-q">' + d.q + '</span><span class="d-c">' + d.usd + '</span></label>').join('') +
        '</fieldset><button type="button" class="btn btn-primary block" id="grill-start" data-act="grill-start">' + ic('flame') + 'Start ' + g.depth + ' grill · ' + G.depths.find((d) => d.id === g.depth).usd + '</button><p class="muted small center">Runs only when you click. Stop any time; answers so far are kept.</p>';
    }
    if (g.phase === 'question') {
      const q = G.question;
      return '<div class="qprog"><span>Question ' + q.n + ' of ' + q.of + '</span><span class="muted">' + usd(0.24) + ' so far</span></div><div class="bar"><span style="width:' + (q.n - 1) / q.of * 100 + '%"></span></div>' +
        '<details class="answered"><summary>' + G.answered.length + ' answered</summary><ul>' + G.answered.map((a) => '<li><strong>' + esc(a.q) + '</strong><br>' + esc(a.a) + '</li>').join('') + '</ul></details>' +
        '<form class="question" id="grill-question" data-form="grill-answer"><h3>' + esc(q.text) + '</h3><p class="why">' + esc(q.why) + '</p><fieldset><legend class="sr-only">Answer</legend>' +
        q.options.map((o, k) => '<label class="opt' + (g.pick === k ? ' on' : '') + '"><input type="radio" name="opt" value="' + k + '"' + (g.pick === k ? ' checked' : '') + ' data-act="pick-opt">' + esc(o) + (k === q.recommended ? '<span class="rec">suggested</span>' : '') + '</label>').join('') +
        '</fieldset><label for="grill-own" class="fl">Or in your own words</label><textarea id="grill-own" class="input" rows="2" placeholder="Swap, but never for a pricier product"></textarea>' +
        '<div class="row-gap end"><button type="button" class="btn btn-ghost btn-sm" data-act="grill-stop">Stop and keep answers</button><button type="button" class="btn btn-outline btn-sm" data-act="grill-skip">Skip</button><button type="submit" class="btn btn-primary btn-sm">Answer</button></div></form>';
    }
    if (g.phase === 'done') {
      return '<div class="result ok" id="grill-done">' + ic('check') + '<div><h3>Brief updated to v2</h3><p>8 answers · normal grill · ' + usd(0.82) + '</p></div></div><ul class="changes"><li><strong>Shape</strong> now says what happens to out-of-stock items (swap in the closest match).</li><li><strong>Who</strong>: app shoppers first.</li><li><strong>Scope</strong> names what is out: subscriptions, scheduled reorders.</li><li><strong>Risks</strong>: price changes since the old order.</li></ul>' +
        '<div class="row-gap"><button type="button" class="btn btn-outline btn-sm" data-act="brief-history">' + ic('diff') + 'Compare v1 → v2</button><button type="button" class="btn btn-ghost btn-sm" data-act="grill-again">Grill again</button></div>';
    }
    return '<div class="result err" id="grill-failed" role="alert">' + ic('alert') + '<div><h3>The grill stopped</h3><p>' + esc(D.errors.grill) + '</p></div></div><div class="row-gap"><button type="button" class="btn btn-primary btn-sm" data-act="grill-resume">Resume at question 4</button><button type="button" class="btn btn-ghost btn-sm" data-act="grill-again">Start over</button></div>';
  }
  function reviewPanel() {
    const r = S.review, R = D.review;
    if (r.phase === 'idle') {
      return '<div class="ai-intro"><h3>Review</h3><p>A critic judges value, risks and rough effort, flags overlap with code, tickets, brain notes and other ideas, and says what is missing.</p></div><button type="button" class="btn btn-primary block" id="review-start" data-act="review-start">' + ic('shield') + 'Run review · ~$0.50</button>';
    }
    if (r.phase === 'running') {
      const steps = [['Reading the brief and 3 files', 1], ['Searching code and 12 open tickets', 1], ['Checking 38 brain notes and 18 ideas', 0], ['Writing findings', -1]];
      return '<div class="running" id="review-running" aria-live="polite"><h3>Reviewing…</h3><ol class="steps">' + steps.map(([t, s]) => '<li class="' + (s === 1 ? 'done' : s === 0 ? 'now' : '') + '">' + (s === 1 ? ic('check') : s === 0 ? '<span class="spinner" aria-hidden="true"></span>' : '<span class="dot" aria-hidden="true"></span>') + t + '</li>').join('') + '</ol><p class="muted small">' + usd(0.31) + ' so far · usually under a minute</p><button type="button" class="btn btn-ghost btn-sm" data-act="review-cancel">Cancel</button></div>';
    }
    if (r.phase === 'failed') {
      return '<div class="result err" id="review-failed" role="alert">' + ic('alert') + '<div><h3>Review failed</h3><p>' + esc(D.errors.review) + '</p></div></div><button type="button" class="btn btn-primary btn-sm" data-act="review-start">Try again · ~$0.50</button>';
    }
    const applied = r.phase === 'applied';
    const score = (k, o) => '<div class="score sc-' + slug(o.level) + '"><span class="sc-k">' + k + '</span><strong>' + esc(o.level) + '</strong><small>' + esc(o.why) + '</small></div>';
    return (applied ? '<div class="result ok" id="review-applied">' + ic('check') + '<div><h3>Applied to the brief: v3</h3><p>3 findings added to Risks and Open questions. Linked #98.</p></div></div>' : '') +
      '<div class="scores">' + score('Value', R.value) + score('Effort', R.effort) + score('Risk', R.risk) + '</div>' +
      '<form id="review-findings" data-form="review-apply"><ul class="findings">' + R.findings.map((f) => {
        const on = r.checked.includes(f.id);
        return '<li class="finding fk-' + f.kind + (applied && on ? ' applied' : '') + '"><label class="f-check"><input type="checkbox" data-act="finding" data-f="' + f.id + '"' + (on ? ' checked' : '') + (applied ? ' disabled' : '') + '><span class="sr-only">Add to brief</span></label><div><span class="f-kind">' + { overlap: 'Overlap', code: 'In the code', missing: 'Missing' }[f.kind] + '</span><strong>' + esc(f.title) + '</strong><p>' + esc(f.body) + '</p>' +
          (f.action ? '<button type="button" class="linkish" data-act="noop">' + ic('link') + (applied && f.id === 'f1' ? 'Linked' : 'Link them') + '</button>' : '') + (applied && on ? '<span class="applied-tag">' + ic('check') + 'in v3</span>' : '') + '</div></li>';
      }).join('') + '</ul>' +
      (applied ? '<button type="button" class="btn btn-ghost btn-sm" data-act="review-start">Review again · ~$0.50</button>' : '<div class="row-gap end"><span class="muted small grow">' + usd(R.cost) + ' · ' + new Date(NOW).toISOString().slice(0, 10) + '</span><button type="submit" class="btn btn-primary btn-sm" id="apply-findings">Apply ' + r.checked.length + ' to the brief</button></div>') + '</form>';
  }
  function chatPanel() {
    const c = S.chat, C = D.chat;
    const msgs = c.messages.map((m) => '<div class="msg ' + m.role + '"><p>' + esc(m.text) + '</p>' + (m.cost ? '<small>' + usd(m.cost) + '</small>' : '') + '</div>').join('');
    let tail = '';
    if (c.phase === 'empty' && !c.messages.length) {
      tail = '<div class="chat-empty" id="chat-empty"><p>' + ic('chat') + 'One chat for this idea. It knows the brief, the files and ' + esc(D.REPO) + '. It can propose brief edits; you accept or reject them.</p><div class="prompts">' + C.examples.map((e) => '<button type="button" class="prompt" data-act="prompt" data-t="' + esc(e) + '">' + esc(e) + '</button>').join('') + '</div></div>';
    } else if (c.phase === 'answering') {
      tail = '<div class="msg assistant typing" aria-live="polite"><p><span class="dots" aria-label="Answering"><i></i><i></i><i></i></span> Reading the brief and src/cart…</p></div>';
    } else if (c.phase === 'proposal') {
      const p = C.proposal;
      tail = '<div class="msg assistant"><p>Here is a smaller scope that fits one run. The app button becomes a second ticket.</p><small>' + usd(p.cost) + '</small></div>' +
        '<div class="proposal" id="chat-proposal"><div class="prop-head">' + ic('pen') + 'Proposed edit to <strong>' + p.section + '</strong></div><div class="diff"><div class="dl del"><span aria-hidden="true">-</span>' + esc(p.before) + '</div><div class="dl add"><span aria-hidden="true">+</span>' + esc(p.after) + '</div></div>' +
        '<div class="row-gap end"><button type="button" class="btn btn-ghost btn-sm" data-act="prop-reject">Reject</button><button type="button" class="btn btn-primary btn-sm" data-act="prop-accept">' + ic('check') + 'Accept as v4</button></div></div>';
    } else if (c.phase === 'failed') {
      tail = '<div class="msg assistant err" role="alert"><p>' + ic('alert') + esc(D.errors.chat) + '</p><button type="button" class="btn btn-outline btn-sm" data-act="chat-retry">' + ic('refresh') + 'Retry</button></div>';
    } else if (c.phase === 'accepted') {
      tail = '<p class="sys">' + ic('check') + 'Edit accepted · brief is now v4</p>';
    } else if (c.phase === 'rejected') {
      tail = '<p class="sys">Edit rejected · the brief is unchanged</p>';
    }
    return '<div class="chat" id="chat"><div class="chat-log" id="chat-log">' + msgs + tail + '</div><form class="composer" data-form="chat"><label for="chat-input" class="sr-only">Message</label><textarea id="chat-input" class="input" rows="1" placeholder="Ask about this idea…"></textarea><button type="submit" class="btn btn-primary icon-only" aria-label="Send">' + ic('send') + '</button></form><p class="muted small">Each answer shows its cost · ' + usd(0.21) + ' in this chat</p></div>';
  }

  /* ----- overlays ----- */
  function overlay() {
    if (S.overlay === 'surprise') return modal('surprise-dialog', 'Surprise me', surprise(), 'wide');
    if (S.overlay === 'triage') return modal('triage-dialog', 'Move to Triage', triage(), 'wide');
    if (S.overlay === 'whiteboard') return whiteboard();
    if (S.overlay === 'lightbox') return lightbox();
    return '';
  }
  function modal(id, title, body, size) {
    return '<div class="scrim" data-act="close-overlay"></div><div class="modal ' + (size || '') + '" role="dialog" aria-modal="true" aria-labelledby="' + id + '-t" id="' + id + '"><header class="modal-head"><h2 id="' + id + '-t">' + esc(title) + '</h2><button type="button" class="icon-btn" data-act="close-overlay" aria-label="Close">' + ic('x') + '</button></header>' + body + '</div>';
  }
  function surprise() {
    const s = S.surprise, X = D.surprise;
    const sub = '<p class="modal-sub">Three new features for ' + esc(D.REPO) + ', grounded in the repo: code, docs, brain notes, open tickets, follow-ups, ideas, failed runs and recent merges. It skips what is open and what you turned down.</p>';
    if (s.phase === 'start') {
      return '<div class="modal-body" id="surprise-start">' + sub + '<form class="sp-start" data-form="surprise-go"><label for="sp-focus" class="fl">Focus <span class="muted">(optional)</span></label><input id="sp-focus" class="input" value="' + esc(s.focus) + '" placeholder="something for onboarding">' +
        '<ul class="sp-facts"><li>' + ic('sparkles') + 'One call proposes a small polish, a medium feature and a bold bet</li><li>' + ic('shield') + 'A separate critic writes each card\'s risk and the good, the bad and the ugly</li><li>' + ic('archive') + 'Skips 4 ideas you closed and 12 open tickets</li></ul>' +
        '<div class="row-gap end"><span class="muted small grow">Expected cost ~$0.60 a round · runs only now</span><button type="submit" class="btn btn-surprise" id="surprise-go">' + ic('sparkles') + 'Surprise me · ~$0.60</button></div></form></div>';
    }
    if (s.phase === 'thinking') {
      return '<div class="modal-body" id="surprise-thinking" aria-live="polite">' + sub + '<ol class="steps steps-row"><li class="done">' + ic('check') + 'Read 214 files, 38 brain notes, 12 tickets, 6 failed runs</li><li class="now"><span class="spinner" aria-hidden="true"></span>Proposing three features</li><li><span class="dot" aria-hidden="true"></span>Critic grades each card</li></ol>' +
        '<div class="scards">' + ['small', 'medium', 'bold'].map((z) => '<div class="scard skeleton s-' + z + '"><span class="sk w40"></span><span class="sk w90 h2"></span><span class="sk w100"></span><span class="sk w80"></span><span class="sk w60"></span></div>').join('') + '</div><p class="muted small">' + usd(0.18) + ' so far</p></div>';
    }
    if (s.phase === 'nothing') {
      return '<div class="modal-body center-col" id="surprise-nothing">' + ic('sparkles') + '<h3>Nothing new to suggest right now</h3><p class="muted">Everything worth building that I found is already an open ticket, an idea on your board, or something you turned down. Try a focus, or come back after the next merges.</p><form class="sp-start inline" data-form="surprise-go"><label for="sp-focus2" class="sr-only">Focus</label><input id="sp-focus2" class="input" placeholder="Try a focus: admin, performance, onboarding…"><button type="submit" class="btn btn-outline btn-sm">Try with focus · ~$0.60</button></form><p class="muted small">' + usd(0.38) + ' spent on this round</p></div>';
    }
    if (s.phase === 'failed') {
      return '<div class="modal-body" id="surprise-failed"><div class="result err" role="alert">' + ic('alert') + '<div><h3>Surprise me failed</h3><p>' + esc(D.errors.surprise) + '</p></div></div><div class="row-gap end"><button type="button" class="btn btn-ghost btn-sm" data-act="close-overlay">Close</button><button type="button" class="btn btn-primary btn-sm" data-act="surprise-run">Try again · ~$0.60</button></div></div>';
    }
    const cards = s.round === 2 ? X.round2 : X.round1;
    const prev = s.round === 2 ? '<div class="prev-round">Round 1 · 3 cards · 1 kept as Spark (“' + esc(X.round1[0].title) + '”) · ' + usd(X.cost) + '</div>' : '';
    return '<div class="modal-body" id="surprise-cards">' + (s.focus ? '' : '') + prev + '<div class="scards">' + cards.map((c) => scard(c, s.cards[c.id] || {})).join('') + '</div>' +
      '<footer class="sp-foot"><span class="muted small">' + (s.round === 2 ? '2 rounds · ' + usd(X.cost * 2) : 'This round ' + usd(X.cost) + ' (proposal $0.41 + critic $0.21)') + '</span><button type="button" class="btn btn-outline btn-sm" id="surprise-more" data-act="surprise-more">' + ic('refresh') + '3 more · ~$0.60</button></footer></div>';
  }
  function scard(c, st) {
    const sizeL = { small: 'Small polish', medium: 'Medium feature', bold: 'Bold bet' }[c.size];
    const EV = { follow_up: 'inbox', brain: 'brain', file: 'file', run: 'play', ticket: 'ticket', idea: 'bulb', merge: 'github' };
    let foot;
    if (st.kept) foot = '<div class="stamp ok">' + ic('check') + '<span><strong>Kept as a Spark idea</strong><br><span class="muted">Its card is the first brief · source: Surprise me</span></span><button type="button" class="linkish" data-act="open" data-id="idea_01JF6AB2">Open</button></div>';
    else if (st.run === 'running') foot = '<div class="stamp run">' + ic('play') + '<span><strong>In work → <a href="#" class="tk">#123</a> · running</strong><br><span class="muted">Ticket drafted with acceptance criteria, on ' + c.board + '. The merge follows the board\'s autonomy.</span></span></div>';
    else if (st.run === 'queued') foot = '<div class="stamp queued">' + ic('history') + '<span><strong>Saved · <a href="#" class="tk">#123</a> queued</strong><br><span class="muted">' + c.board + ' is at its run limit (2 of 2). It starts when a run finishes.</span></span></div>';
    else if (st.notthis === 'done') foot = '<div class="stamp closed">' + ic('archive') + '<span><strong>Saved as a Closed idea</strong><br><span class="muted">“' + esc(st.reason || 'No reason given') + '” · not proposed again</span></span><button type="button" class="linkish" data-act="card-undo" data-c="' + c.id + '">Undo</button></div>';
    else if (st.notthis === 'ask') foot = '<form class="notthis" data-form="notthis" data-c="' + c.id + '"><label for="nt-' + c.id + '" class="fl">Why not? <span class="muted">(optional)</span></label><input id="nt-' + c.id + '" class="input" placeholder="Too big before the holidays"><div class="row-gap end"><button type="button" class="btn btn-ghost btn-sm" data-act="card-undo" data-c="' + c.id + '">Back</button><button type="submit" class="btn btn-outline btn-sm">Save as Closed</button></div></form>';
    else foot = '<div class="sc-actions"><button type="button" class="btn btn-outline btn-sm" data-act="card-keep" data-c="' + c.id + '">' + ic('bulb') + 'Idea</button><button type="button" class="btn btn-primary btn-sm" data-act="card-run" data-c="' + c.id + '">' + ic('play') + 'Idea + run · ' + c.board + ' · ~$' + c.runUsd + '</button></div><button type="button" class="linkish notthis-btn" data-act="card-not" data-c="' + c.id + '">Not this</button>';
    const done = st.kept || st.run || st.notthis === 'done';
    return '<article class="scard s-' + c.size + (done ? ' is-done' : '') + '" id="card-' + c.id + '"><div class="sc-top"><span class="size">' + sizeL + '</span><span class="risk r-' + c.risk + '">' + c.risk + ' risk</span></div>' +
      '<h3>' + esc(c.title) + '</h3><p><strong>Problem.</strong> ' + esc(c.problem) + '</p><p><strong>Shape.</strong> ' + esc(c.shape) + '</p>' +
      '<div class="critic"><p class="critic-l">' + ic('shield') + 'Critic · ' + esc(c.riskWhy) + '</p><dl class="gbu"><div class="g"><dt>Good</dt><dd>' + esc(c.good) + '</dd></div><div class="b"><dt>Bad</dt><dd>' + esc(c.bad) + '</dd></div><div class="u"><dt>Ugly</dt><dd>' + esc(c.ugly) + '</dd></div></dl></div>' +
      '<button type="button" class="ev-toggle" data-act="card-ev" data-c="' + c.id + '" aria-expanded="' + !!st.evidence + '">' + ic('right') + 'Evidence · ' + c.evidence.length + '</button>' +
      (st.evidence ? '<ul class="ev-list">' + c.evidence.map((e) => '<li>' + ic(EV[e.kind] || 'link') + '<span><strong>' + esc(e.ref) + '</strong> ' + esc(e.title) + '</span></li>').join('') + '</ul>' : '') +
      '<div class="sc-foot">' + foot + '</div></article>';
  }
  function triage() {
    const t = S.triage, T = D.triage;
    const seg = '<div class="seg" role="radiogroup" aria-label="Tickets"><button type="button" role="radio" aria-checked="' + (t.mode === 'one') + '" data-act="tr-mode" data-m="one">One ticket</button><button type="button" role="radio" aria-checked="' + (t.mode === 'several') + '" data-act="tr-mode" data-m="several">Several tickets <span class="muted">(AI split: 3)</span></button></div>';
    const sub = '<p class="modal-sub">GitHub issues in ' + esc(D.REPO) + ' from the brief, with images attached and a link back to the idea. Nothing leaves mifal until you click Create.</p>';
    if (t.phase === 'created') {
      const several = t.mode === 'several';
      return '<div class="modal-body" id="triage-created"><div class="result ok">' + ic('check') + '<div><h3>' + (several ? '3 issues created on Triage' : 'Issue #151 created on Triage') + '</h3><p>The idea is now In work → ' + (several ? '#151, #152, #153 under umbrella #150' : '#151') + '. Images attached; each issue links back here.</p></div></div>' +
        '<ul class="created-list">' + (several ? T.several.map((x, k) => '<li><a href="#" class="tk">#' + T.created[k] + '</a> ' + esc(x.title) + ' <span class="pill">Triage</span></li>').join('') : '<li><a href="#" class="tk">#151</a> ' + esc(T.one[0].title) + ' <span class="pill">Triage</span></li>') + '</ul>' +
        '<div class="row-gap end"><button type="button" class="btn btn-ghost btn-sm" data-act="close-overlay">Back to the idea</button><a href="#" class="btn btn-primary btn-sm">' + ic('github') + 'Open Triage</a></div></div>';
    }
    let body;
    if (t.mode === 'several') {
      body = '<ol class="tr-list" id="triage-several">' + T.several.map((x, k) => '<li class="tr-item"><span class="tr-n">' + (k + 1) + '</span><div class="tr-main"><label class="sr-only" for="tr-t' + k + '">Title</label><input id="tr-t' + k + '" class="input" value="' + esc(x.title) + '"><div class="tr-meta">' + x.labels.map((l) => '<span class="chip tag-chip t-' + (TINT[l] || 'yellow') + '">' + esc(l) + '</span>').join('') + '<span class="muted small">' + x.board + ' · 3 acceptance criteria' + (k === 0 ? '' : ' · blocked by ' + (k === 1 ? '#1' : '#1, #2')) + '</span></div></div></li>').join('') + '</ol><p class="muted small">An umbrella issue links the three, in this order.</p>';
    } else {
      const x = T.one[0];
      const tabs = '<div class="tabs-sm" role="tablist"><button type="button" role="tab" aria-selected="' + (t.tab === 'write') + '" data-act="tr-tab" data-t="write">Write</button><button type="button" role="tab" aria-selected="' + (t.tab === 'preview') + '" data-act="tr-tab" data-t="preview">Preview</button></div>';
      body = '<div class="tr-one" id="triage-one"><label for="tr-title" class="fl">Title</label><input id="tr-title" class="input" value="' + esc(x.title) + '"><div class="tr-meta">' + x.labels.map((l) => '<span class="chip tag-chip t-' + TINT[l] + '">' + l + '</span>').join('') + '<span class="muted small">→ Triage, then ' + x.board + '</span></div>' + tabs +
        (t.tab === 'preview' ? '<div class="md-preview" id="issue-preview">' + mdLite(x.body) + '<div class="att">' + ic('image') + 'order-history-mock.png ' + ic('image') + 'reorder-flow.png</div></div>' : '<label for="tr-body" class="sr-only">Body</label><textarea id="tr-body" class="input mono tr-body" rows="6">' + esc(x.body) + '</textarea>') + '</div>';
    }
    if (!t.q) t.q = T.questions.map((x) => ({ id: x.id, choice: x.choice, answer: '', constraint: '' }));
    const CH = [['answer', 'Answer'], ['ask', 'Ask me'], ['coder', 'Coder decides'], ['skip', 'Drop this question']];
    const nAsk0 = t.q.filter((q) => q.choice === 'ask').length, nDrop = t.q.filter((q) => q.choice === 'skip').length;
    const qsum = '<button type="button" class="tr-qtoggle" id="tr-q-toggle" data-act="tr-qtoggle" aria-expanded="' + (!!t.qopen) + '" aria-controls="tr-qbody">' + '<span class="tr-chev" aria-hidden="true"></span>' + '<span class="tr-qtitle">' + T.questions.length + ' open questions</span><span class="muted small tr-qcount">' + nAsk0 + ' ask me' + (nDrop ? ' · ' + nDrop + ' dropped' : '') + '</span><span class="tr-qaction small">' + (t.qopen ? 'Hide' : 'Review') + '</span></button>';
    const qs = '<section class="tr-qs" id="triage-questions" aria-labelledby="tr-q-h"><h3 id="tr-q-h" class="tr-q-h">' + qsum + '</h3>' +
      '<div id="tr-qbody"' + (t.qopen ? '' : ' hidden') + '><p class="muted small">The issue text never settles an open question. The run asks the ones left open whatever the board\'s autonomy, and saves how each was answered. “Drop this question” only removes it from the issue: the brief itself is not changed.</p>' +
      '<ul class="tr-qlist">' + T.questions.map((x, k) => {
        const q = t.q[k];
        const seg2 = '<fieldset class="seg seg-radio"><legend class="sr-only">How to handle question ' + (k + 1) + '</legend>' + CH.map((c) => '<label class="seg-opt"><input type="radio" name="tr-qc' + k + '" id="tr-qc' + k + '-' + c[0] + '" value="' + c[0] + '"' + (q.choice === c[0] ? ' checked' : '') + ' data-act="tr-q" data-k="' + k + '" data-c="' + c[0] + '"><span>' + c[1] + (c[0] === 'ask' ? ' <span class="muted">(default)</span>' : '') + '</span></label>').join('') + '</fieldset>';
        const more = q.choice === 'answer' ? '<label class="sr-only" for="tr-a' + k + '">Your answer</label><textarea id="tr-a' + k + '" class="input" rows="2" data-qf="answer" data-k="' + k + '" placeholder="Your answer. It goes under ## Answers and the Coder treats it as decided.">' + esc(q.answer) + '</textarea>'
          : q.choice === 'coder' ? '<label class="sr-only" for="tr-c' + k + '">Constraint (optional)</label><input id="tr-c' + k + '" class="input" data-qf="constraint" data-k="' + k + '" value="' + esc(q.constraint) + '" placeholder="Optional constraint, e.g. keep it consistent with the Design Studio">'
          : q.choice === 'skip' ? '<p class="muted small">Left out of the issue: not listed under ## Open questions and the run never asks it. The brief is not changed.</p>'
          : '<p class="muted small">Stays under ## Open questions. The run asks you.</p>';
        return '<li class="tr-q" id="tr-q' + (k + 1) + '"><p class="tr-q-t"><span class="tr-n">' + (k + 1) + '</span>' + esc(x.text) + '</p>' + seg2 + more + '</li>';
      }).join('') + '</ul></div></section>';
    const err = t.phase === 'failed' ? '<div class="result err compact" id="triage-failed" role="alert" tabindex="-1">' + ic('alert') + '<div><h3>GitHub failed</h3><p>' + esc(D.errors.github) + '</p></div></div>' : '';
    const nAsk = t.q.filter((q) => q.choice === 'ask').length, nOpen = t.q.length;
    const sum = '<p class="tr-sum muted small" id="triage-summary">' + nOpen + ' open · ' + nAsk + ' ask me</p>';
    return '<div class="modal-body">' + sub + err + seg + body + qs + '<div class="row-gap end sticky-foot">' + sum + '<button type="button" class="btn btn-ghost btn-sm" data-act="close-overlay">Cancel</button><button type="button" class="btn btn-primary btn-sm" id="triage-create" data-act="tr-create">' + ic('github') + (t.phase === 'failed' ? 'Try again' : t.mode === 'several' ? 'Create 3 issues' : 'Create issue') + '</button></div></div>';
  }
  function mdLite(md) {
    return md.split('\n\n').map((b) => {
      if (b.startsWith('## ')) return '<h4>' + esc(b.slice(3)) + '</h4>';
      if (b.startsWith('- [ ]')) return '<ul class="tasks">' + b.split('\n').map((l) => '<li><input type="checkbox" disabled aria-label="task"> ' + esc(l.slice(6)) + '</li>').join('') + '</ul>';
      return '<p>' + esc(b).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/\[(.+?)\]\((.+?)\)/g, '<a href="#">$1</a>').replace(/\n/g, '<br>') + '</p>';
    }).join('');
  }
  function sketchSvg(big, ai) {
    return '<svg class="sketch' + (ai ? ' ai' : '') + '" viewBox="0 0 400 240" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">' +
      '<rect x="20" y="24" width="110" height="64" rx="10"/><text x="38" y="61" font-size="14" fill="currentColor" stroke="none">Order history</text>' +
      '<rect x="160" y="24" width="96" height="64" rx="10"/><text x="182" y="61" font-size="14" fill="currentColor" stroke="none">Reorder</text>' +
      '<path d="M130 56h28m-8-6 8 6-8 6"/>' +
      '<rect x="160" y="140" width="96" height="64" rx="10" class="' + (ai ? 'draw' : '') + '"/><text x="190" y="177" font-size="14" fill="currentColor" stroke="none" class="' + (ai ? 'fade' : '') + '">Cart</text>' +
      '<path d="M208 88v50m-6-8 6 8 6-8" class="' + (ai ? 'draw d2' : '') + '"/>' +
      '<path d="M256 172h44m-8-6 8 6-8 6" class="' + (ai ? 'draw d3' : '') + '"/><rect x="300" y="140" width="84" height="64" rx="32" class="' + (ai ? 'draw d3' : '') + '"/><text x="312" y="170" font-size="12" fill="currentColor" stroke="none" class="' + (ai ? 'fade d3' : '') + '">out of stock</text><text x="322" y="186" font-size="12" fill="currentColor" stroke="none" class="' + (ai ? 'fade d3' : '') + '">→ swap</text>' +
      (big ? '<path d="M40 150c20-20 50 10 70-10" class="scribble"/>' : '') + '</svg>';
  }
  function whiteboard() {
    const ai = S.ai;
    return '<div class="wb" role="dialog" aria-modal="true" aria-labelledby="wb-title" id="whiteboard"><header class="wb-head"><h2 id="wb-title">' + ic('pen') + 'Whiteboard · One-tap reorder</h2><div class="wb-tools" role="toolbar" aria-label="Tools">' +
      ['Select', 'Rectangle', 'Arrow', 'Text', 'Pen'].map((t, k) => '<button type="button" class="tool' + (k === 0 ? ' on' : '') + '" aria-pressed="' + (k === 0) + '">' + t + '</button>').join('') +
      '</div><span class="grow"></span>' + (ai ? '' : '<button type="button" class="btn btn-outline btn-sm" data-act="wb-ai">' + ic('sparkles') + 'Draw it for me · ~$0.05</button>') + '<button type="button" class="btn btn-primary btn-sm" data-act="close-overlay">Save and close</button></header>' +
      '<div class="wb-canvas">' + sketchSvg(true, ai) + (ai ? '<div class="wb-ai" id="ai-drawing" aria-live="polite"><span class="spinner" aria-hidden="true"></span><span><strong>Claude is drawing</strong> the out-of-stock branch from the brief… <span class="muted">' + usd(0.04) + '</span></span><button type="button" class="linkish" data-act="wb-stop">Stop</button></div>' : '') + '</div></div>';
  }
  function lightbox() {
    const f = find(SHOW).files.filter((x) => x.kind === 'image');
    const k = S.lightbox || 0;
    return '<div class="scrim dark" data-act="close-overlay"></div><div class="lightbox" role="dialog" aria-modal="true" aria-label="Image preview" id="image-preview"><div class="lb-img tone-' + f[k].tone + '"><span class="wire big" aria-hidden="true"><i></i><i></i><i></i><b></b></span></div><div class="lb-bar"><span>' + esc(f[k].name) + ' <span class="muted">· ' + f[k].size + ' · ' + (k + 1) + ' of ' + f.length + '</span></span><span class="grow"></span><button type="button" class="btn btn-ghost btn-sm" data-act="lb-next">Next</button><button type="button" class="icon-btn" data-act="close-overlay" aria-label="Close preview">' + ic('x') + '</button></div></div>';
  }
  function toast() {
    const t = S.toast;
    if (!t) return '';
    return '<div class="toast" id="toast" role="status"><span>' + esc(t.text) + '</span>' + (t.kind.startsWith('undo') ? (t.open ? '<button type="button" class="btn btn-sm toast-btn" data-act="toast-open">Open idea</button>' : '') + '<button type="button" class="btn btn-sm toast-btn" id="undo-btn" data-act="' + t.kind + '">' + ic('undo') + 'Undo</button><span class="toast-bar" aria-hidden="true"></span>' : '') + '<button type="button" class="icon-btn" data-act="toast-close" aria-label="Dismiss">' + ic('x') + '</button></div>';
  }

  /* ---------- state switcher (scaffold) ---------- */
  function renderSwitcher() {
    const p = $('#switcher-panel');
    p.innerHTML = Object.keys(ROUTES).map((scr) => '<div class="sw-group"><div class="sw-h">' + LABELS[scr] + '</div>' + Object.keys(ROUTES[scr]).map((st) => '<a href="#screen=' + scr + '&amp;state=' + st + '"' + (S.mark.screen === scr && S.mark.state === st ? ' aria-current="true"' : '') + '>' + st.replace(/-/g, ' ') + '</a>').join('') + '</div>').join('');
  }

  /* ---------- actions ---------- */
  let undoTimer = null, timers = [];
  const later = (ms, fn) => { timers.push(setTimeout(fn, ms)); };
  function startUndoTimer() { clearTimeout(undoTimer); undoTimer = setTimeout(() => { if (S.toast && S.toast.kind.startsWith('undo')) { S.toast = null; S.deleted = null; render(); } }, 8000); }
  function toastMsg(text) { S.toast = { kind: 'info', text }; render(); clearTimeout(undoTimer); undoTimer = setTimeout(() => { S.toast = null; render(); }, 3500); }
  function openIdea(id) {
    S.view = 'detail'; S.detailId = id; S.overlay = null; S.quickadd = null; S.ask = S.ask;
    S.tab = 'grill'; S.grill = { phase: 'pick', depth: 'normal', pick: 1 }; S.review.phase = 'idle'; S.chat = { phase: 'empty', messages: [] }; S.brief = { mode: 'view', version: 3, from: 2, to: 3 }; S.files = { mode: null };
    S.mark = { screen: 'idea-detail', state: { spark: 'spark', shaping: 'shaping', ready: 'ready-suggested', in_work: 'in-work-123', closed: 'closed' }[find(id).maturity] };
    S.phone = S.phone; render(); window.scrollTo(0, 0); $('#frame').scrollTop = 0;
    requestAnimationFrame(() => { const h = $('#idea-title'); if (h) { h.setAttribute('tabindex', '-1'); h.focus({ preventScroll: true }); } });
  }
  function moveIdea(id, mat) {
    const i = find(id); if (!i || i.maturity === mat) return;
    if (mat === 'in_work') { S.detailId = id; S.triage = { phase: 'write', mode: 'one', tab: 'preview' }; S.overlay = 'triage'; render(); return; }
    const from = i.maturity; i.maturity = mat; i.ready_suggested = false;
    if (mat === 'closed') i.closed = { at: new Date(NOW).toISOString(), reason: 'Closed from the board.' };
    S.lastMove = { id, from }; S.highlight = id;
    S.toast = { kind: 'undo-move', text: '“' + i.title.slice(0, 48) + (i.title.length > 48 ? '…' : '') + '” → ' + MAT[mat].label };
    startUndoTimer();
    render();
    const n = document.getElementById('note-' + id); if (n) n.focus();
  }
  const ACT = {
    'open': (el) => openIdea(el.dataset.id),
    'back': () => { S.view = 'board'; S.mark = { screen: 'ideas-page', state: 'a-few-ideas' }; S.overlay = null; render(); const n = document.getElementById('note-' + S.detailId); if (n) n.focus(); },
    'noop': () => {},
    'surprise-open': () => { S.surprise = { phase: 'start', round: 1, cards: {}, focus: '' }; S.overlay = 'surprise'; render(); const f = $('#sp-focus'); if (f) f.focus(); },
    'surprise-run': () => runSurprise(),
    'surprise-more': () => { S.surprise.phase = 'thinking'; render(); later(1400, () => { S.surprise.phase = 'cards'; S.surprise.round = 2; S.surprise.cards = {}; render(); }); },
    'card-ev': (el) => { const c = S.surprise.cards[el.dataset.c] = S.surprise.cards[el.dataset.c] || {}; c.evidence = !c.evidence; render(); },
    'card-keep': (el) => { cardSt(el).kept = true; render(); },
    'card-run': (el) => { cardSt(el).run = 'running'; render(); },
    'card-not': (el) => { cardSt(el).notthis = 'ask'; render(); const f = $('#nt-' + el.dataset.c); if (f) f.focus(); },
    'card-undo': (el) => { S.surprise.cards[el.dataset.c] = {}; render(); },
    'close-overlay': () => { S.overlay = null; render(); },
    'triage-open': () => { S.triage = { phase: 'write', mode: 'one', tab: 'preview' }; S.overlay = 'triage'; render(); },
    'tr-mode': (el) => { S.triage.mode = el.dataset.m; if (S.triage.phase !== 'failed') S.triage.phase = 'write'; render(); },
    'tr-q': (el) => { S.triage.q[+el.dataset.k].choice = el.dataset.c; render(); const f = $('#tr-qc' + el.dataset.k + '-' + el.dataset.c); if (f) f.focus(); },
    'tr-qtoggle': () => { S.triage.qopen = !S.triage.qopen; render(); const f = $('#tr-q-toggle'); if (f) f.focus(); },
    'tr-jump':(el, e) => { if (e) e.preventDefault(); const s = $('#triage-questions'); if (s) { s.scrollIntoView({ block: 'start' }); const r = s.querySelector('input[type=radio]:checked'); if (r) r.focus({ preventScroll: true }); } },
    'tr-tab': (el) => { S.triage.tab = el.dataset.t; render(); },
    'tr-create': () => { const b = $('#triage-create'); b.disabled = true; b.textContent = 'Creating…'; later(900, () => { S.triage.phase = 'created'; const i = find(S.detailId); i.maturity = 'in_work'; i.ready_suggested = false; if (S.triage.mode === 'one') i.ticket = { number: 151, state: 'open', column: 'Triage', step: 'ticket' }; else i.tickets = D.triage.several.map((x, k) => ({ number: D.triage.created[k], title: x.title, state: 'open', column: 'Triage', step: 'ticket' })); render(); }); },
    'filter-tag': (el) => { const t = el.dataset.tag; S.tags = S.tags.includes(t) ? S.tags.filter((x) => x !== t) : S.tags.concat(t); render(); },
    'clear-tags': () => { S.tags = []; render(); },
    'clear-all': () => { S.tags = []; S.q = ''; S.group = 'maturity'; render(); },
    'col-more': (el) => { S.expanded[el.dataset.col] = true; refreshBoard(); },
    'col-jump': (el) => { S.col = el.dataset.col; refreshBoard(); const t = document.querySelector('.col-tab[aria-selected="true"]'); if (t) t.focus({ preventScroll: true }); },
    'toggle-filters': () => { S.filtersOpen = !S.filtersOpen; render(); const b = $('.filter-toggle'); if (b) b.focus(); },
    'jump-ai': (el) => { S.tab = el.dataset.tab; render(); const p = $('#pane-ai'); if (p) p.scrollIntoView({ behavior: 'smooth', block: 'start' }); const t = $('#tab-' + S.tab); if (t) t.focus({ preventScroll: true }); },
    'undo-qa': () => { const id = S.qaUndo; S.ideas = S.ideas.filter((x) => x.id !== id); S.quickadd = null; S.toast = null; render(); },
    'toast-open': () => { const id = S.toast && S.toast.open; S.toast = null; if (id) openIdea(id); },
    'ask-close': () => { S.ask = null; render(); },
    'ask-query': () => { S.ask = { q: S.q, phase: 'answering' }; S.q = ''; render(); later(1500, () => { if (S.ask) { S.ask.phase = 'done'; render(); } }); },
    'capture-query': () => { const n = newIdea(S.q.trim()); S.ideas.unshift(n); S.q = ''; S.highlight = n.id; S.capture = { text: '', phase: 'saved', id: n.id, suggested: ['feature', 'research'] }; render(); },
    'capture-dismiss': () => { S.capture = { text: '', phase: null }; render(); },
    'capture-retry': () => { S.capture.text = $('#capture-input').value; saveCapture(true); },
    'toggle-tag': (el) => { const i = find(el.dataset.id); const t = el.dataset.tag; i.tags = i.tags.includes(t) ? i.tags.filter((x) => x !== t) : i.tags.concat(t); render(); },
    'qa-open': () => { const id = S.quickadd.id; S.quickadd = null; openIdea(id); },
    'qa-close': () => { S.quickadd = null; render(); $('#quickadd-btn').focus(); },
    'save-fu': (el) => { S.ideas.unshift(newIdea(el.dataset.t, { source: { kind: 'follow_up', detail: 'Save as idea on a follow-up' } })); toastMsg('Saved as an idea (Spark) with a link to the follow-up'); },
    'undo': () => { if (S.deleted) { S.ideas.splice(S.deleted.idx, 0, S.deleted.idea); S.highlight = S.deleted.idea.id; S.deleted = null; } S.toast = null; render(); },
    'undo-move': () => {},
    'toast-close': () => { S.toast = null; render(); },
    'delete': () => { const i = find(S.detailId); S.deleted = { idea: i, idx: S.ideas.indexOf(i) }; S.ideas = S.ideas.filter((x) => x !== i); S.view = 'board'; S.mark = { screen: 'idea-detail', state: 'deleted-with-undo' }; S.toast = { kind: 'undo', text: 'Deleted “' + i.title.slice(0, 60) + '”' }; startUndoTimer(); render(); },
    'close-idea': () => { const i = find(S.detailId); i.maturity = 'closed'; i.ticket = null; i.closed = { at: new Date(NOW).toISOString(), reason: 'Closed by you.' }; render(); },
    'reopen': () => { const i = find(S.detailId); i.maturity = i.brief ? 'shaping' : 'spark'; i.closed = null; render(); toastMsg('Reopened as ' + MAT[i.maturity].label); },
    'set-mat': (el) => { const i = find(S.detailId); if (el.dataset.mat === 'in_work') { ACT['triage-open'](); return; } i.maturity = el.dataset.mat; i.ready_suggested = false; if (i.maturity !== 'closed') i.closed = null; else i.closed = { at: new Date(NOW).toISOString(), reason: 'Closed by you.' }; render(); },
    'confirm-ready': () => { const i = find(S.detailId); i.maturity = 'ready'; i.ready_suggested = false; i.status = 'active'; render(); toastMsg('Marked Ready. Move it to Triage when you want tickets.'); },
    'dismiss-ready': () => { const i = find(S.detailId); i.ready_suggested = false; i.status = 'active'; render(); },
    'tab': (el) => { S.tab = el.dataset.tab; render(); const t = $('#tab-' + S.tab); if (t) t.focus(); },
    'depth': (el) => { S.grill.depth = el.value; render(); },
    'pick-opt': (el) => { S.grill.pick = Number(el.value); render(); },
    'grill-start': () => { S.grill.phase = 'question'; render(); },
    'grill-skip': () => toastMsg('Skipped. Next question…'),
    'grill-stop': () => { S.grill.phase = 'done'; S.brief = { mode: 'view', version: 2, showChanges: true }; render(); },
    'grill-again': () => { S.grill.phase = 'pick'; render(); },
    'grill-resume': () => { S.grill.phase = 'question'; render(); },
    'review-start': () => { S.review.phase = 'running'; render(); later(1600, () => { if (S.review.phase === 'running') { S.review.phase = 'findings'; render(); } }); },
    'review-cancel': () => { S.review.phase = 'idle'; render(); },
    'finding': (el) => { const f = el.dataset.f; S.review.checked = el.checked ? S.review.checked.concat(f) : S.review.checked.filter((x) => x !== f); const b = $('#apply-findings'); if (b) b.textContent = 'Apply ' + S.review.checked.length + ' to the brief'; },
    'prompt': (el) => sendChat(el.dataset.t),
    'prop-accept': () => { S.chat.phase = 'accepted'; S.brief = { mode: 'view', version: 4, showChanges: true }; render(); },
    'prop-reject': () => { S.chat.phase = 'rejected'; render(); },
    'chat-retry': () => { S.chat.phase = 'answering'; render(); later(1400, () => { S.chat.phase = 'proposal'; render(); }); },
    'brief-history': () => { const v = S.brief.version; S.brief = { mode: 'history', version: v, from: Math.max(1, v - 1), to: Math.max(2, v) }; render(); $('#sec-brief').scrollIntoView({ block: 'start', behavior: 'smooth' }); },
    'brief-close-history': () => { S.brief.mode = 'view'; render(); },
    'brief-restore': () => { S.brief = { mode: 'view', version: S.brief.from, showChanges: false }; render(); toastMsg('Restored as a new version. Nothing is lost.'); },
    'pick-version': (el) => { const v = Number(el.dataset.v); if (v === 1) { S.brief.from = 1; S.brief.to = 2; } else { S.brief.to = v; S.brief.from = v - 1; } render(); },
    'brief-edit': () => { if (S.detailId !== SHOW) { toastMsg('Editing opens here'); return; } S.brief.mode = 'edit'; render(); const t = $('#be-problem'); if (t) t.focus(); },
    'brief-write': () => toastMsg('A blank brief opens for you to write'),
    'brief-cancel': () => { S.brief.mode = 'view'; render(); },
    'whiteboard': () => { S.overlay = 'whiteboard'; S.ai = false; render(); },
    'wb-ai': () => { S.ai = true; render(); later(2600, () => { if (S.overlay === 'whiteboard') { S.ai = false; render(); } }); },
    'wb-stop': () => { S.ai = false; render(); },
    'lightbox': (el) => { S.overlay = 'lightbox'; S.lightbox = Number(el.dataset.k); render(); },
    'lb-next': () => { S.lightbox = (S.lightbox + 1) % 2; render(); },
    'files-clear': () => { S.files.mode = null; render(); },
  };
  ACT['undo-move'] = () => { const m = S.lastMove; if (m) { const i = find(m.id); i.maturity = m.from; if (m.from !== 'closed') i.closed = null; } S.toast = null; render(); };
  function cardSt(el) { return (S.surprise.cards[el.dataset.c] = S.surprise.cards[el.dataset.c] || {}); }
  function runSurprise(focus) {
    S.surprise = { phase: 'thinking', round: 1, cards: {}, focus: focus || '' }; render();
    later(1800, () => { if (S.surprise && S.surprise.phase === 'thinking') { S.surprise.phase = 'cards'; render(); } });
  }
  function sendChat(text) {
    if (!text.trim()) return;
    S.chat.messages.push({ role: 'user', text: text.trim() });
    S.chat.phase = 'answering'; render();
    later(1500, () => {
      if (/smaller|scope|one run/i.test(text)) { S.chat.phase = 'proposal'; }
      else { S.chat.messages.push({ role: 'assistant', text: 'From the brief and src/cart: start with the web button only. It needs the new api/orders/reorder.ts endpoint and a change in src/cart/add.ts to re-price items. That fits one run; the app button can follow.', cost: 0.06 }); S.chat.phase = 'idle'; }
      render(); const l = $('#chat-log'); if (l) l.scrollTop = l.scrollHeight;
    });
  }
  function saveCapture(retry) {
    const text = (S.capture.text || '').trim();
    if (!text) return;
    if (!retry && S.mark.screen === 'quick-capture' && S.mark.state === 'error') { S.capture.phase = 'error'; render(); return; }
    const n = newIdea(text, { tags: [] });
    S.ideas.unshift(n); S.highlight = n.id;
    S.capture = { text: '', phase: 'saved', id: n.id, suggested: /bug|fix|broken|error/i.test(text) ? ['bug', 'infra'] : ['feature', 'ui'] };
    render(); const f = $('#capture-input'); if (f) f.focus();
  }
  function refreshBoard() { const w = $('#board-wrap'); if (w) w.innerHTML = boardWrap(); }

  /* ---------- events ---------- */
  document.addEventListener('click', (e) => {
    const a = e.target.closest('[data-act]');
    if (a && ACT[a.dataset.act]) {
      if (a.dataset.act === 'depth' || a.dataset.act === 'pick-opt' || a.dataset.act === 'finding') return; // handled on change
      if (a.tagName === 'A' || a.tagName === 'BUTTON') e.preventDefault();
      ACT[a.dataset.act](a);
      return;
    }
    const n = e.target.closest('.note[data-id]');
    if (n && !n.classList.contains('note-ghost')) { openIdea(n.dataset.id); return; }
    const nav = e.target.closest('#mainnav a');
    if (nav) { e.preventDefault(); if (nav.dataset.nav === 'ideas') { S.view = 'board'; render(); } else if (nav.dataset.nav === 'followups') { S.view = 'followups'; S.quickadd = null; render(); } else toastMsg(nav.textContent + ' is another mifal page'); return; }
    if (e.target.closest('#quickadd-btn')) { S.quickadd = S.quickadd ? null : { text: '', phase: 'open' }; render(); const f = $('#qa-input'); if (f) f.focus(); return; }
    if (S.quickadd && !e.target.closest('#quickadd') ) { S.quickadd = null; render(); }
    if (e.target.closest('a[href="#"]')) e.preventDefault();
  });
  document.addEventListener('change', (e) => {
    const a = e.target.closest('[data-act]');
    if (a && ['depth', 'pick-opt', 'finding'].includes(a.dataset.act)) { ACT[a.dataset.act](a); return; }
    if (e.target.id === 'group') { S.group = e.target.value; render(); }
    if (e.target.id === 'file-input' && e.target.files.length) { const big = [...e.target.files].some((f) => f.size > 25 * 1024 * 1024); S.files.mode = big ? 'toolarge' : 'upload'; render(); }
  });
  document.addEventListener('input', (e) => {
    if (e.target.id === 'search') { S.q = e.target.value; refreshBoard(); }
    if (e.target.id === 'capture-input') S.capture.text = e.target.value;
    if (e.target.dataset && e.target.dataset.qf && S.triage && S.triage.q) S.triage.q[+e.target.dataset.k][e.target.dataset.qf] = e.target.value;
  });
  document.addEventListener('submit', (e) => {
    const f = e.target.closest('[data-form]'); if (!f) return;
    e.preventDefault();
    const k = f.dataset.form;
    if (k === 'capture') { S.capture.text = $('#capture-input').value; saveCapture(false); }
    else if (k === 'ask') { const q = $('#ask-input').value.trim(); if (!q) return; S.ask = { q, phase: 'answering' }; render(); later(1500, () => { if (S.ask) { S.ask.phase = 'done'; render(); } }); }
    else if (k === 'quickadd') { const v = $('#qa-input').value.trim(); if (!v) return; const n = newIdea(v, { source: { kind: 'header', detail: 'quick add on ' + (S.view === 'followups' ? 'Follow-ups' : 'Ideas') } }); S.ideas.unshift(n); S.quickadd = { phase: 'saved', id: n.id }; S.qaUndo = n.id; S.toast = { kind: 'undo-qa', open: n.id, text: 'Saved to Spark' }; startUndoTimer(); render(); const d = $('#quickadd .btn'); if (d) d.focus(); }
    else if (k === 'note') { const v = $('#note-input').value.trim(); if (!v) return; find(S.detailId).notes.push({ at: new Date(NOW).toISOString(), text: v, via: 'page' }); render(); $('#note-input').focus(); }
    else if (k === 'surprise-go') { const inp = f.querySelector('input'); runSurprise(inp ? inp.value : ''); }
    else if (k === 'notthis') { const c = f.dataset.c; const v = f.querySelector('input').value.trim(); S.surprise.cards[c] = { notthis: 'done', reason: v }; render(); }
    else if (k === 'grill-answer') { S.grill.phase = 'done'; S.brief = { mode: 'view', version: 2, showChanges: true }; render(); }
    else if (k === 'review-apply') { S.review.phase = 'applied'; S.brief = { mode: 'view', version: 3, showChanges: true }; render(); }
    else if (k === 'chat') { const t = $('#chat-input'); sendChat(t.value); }
    else if (k === 'brief-edit') { S.brief = { mode: 'view', version: 4, showChanges: true }; render(); }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (S.overlay) { S.overlay = null; render(); return; }
      if (S.quickadd) { S.quickadd = null; render(); $('#quickadd-btn').focus(); return; }
    }
    if (e.key === 'Tab' && S.quickadd) {
      const pop = $('#quickadd');
      const f = pop ? [...pop.querySelectorAll('button, input')].filter((x) => !x.disabled) : [];
      if (f.length) {
        const first = f[0], last = f[f.length - 1];
        if (e.shiftKey && (document.activeElement === first || !pop.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && (document.activeElement === last || !pop.contains(document.activeElement))) { e.preventDefault(); first.focus(); }
      }
    }
    const n = e.target.closest && e.target.closest('.note[data-id]');
    if (n && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openIdea(n.dataset.id); return; }
    if (n && e.altKey && (e.key === 'ArrowRight' || e.key === 'ArrowLeft') && S.group === 'maturity') {
      e.preventDefault();
      const i = find(n.dataset.id); const k = D.MATURITIES.findIndex((m) => m.id === i.maturity) + (e.key === 'ArrowRight' ? 1 : -1);
      if (k >= 0 && k < D.MATURITIES.length) moveIdea(i.id, D.MATURITIES[k].id);
    }
    if (e.target.id === 'chat-input' && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(e.target.value); }
  });
  /* drag and drop between columns */
  let dragId = null;
  document.addEventListener('dragstart', (e) => { const n = e.target.closest && e.target.closest('.note[draggable="true"]'); if (!n) return; dragId = n.dataset.id; n.classList.add('dragging'); e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', dragId); });
  document.addEventListener('dragend', (e) => { const n = e.target.closest && e.target.closest('.note'); if (n) n.classList.remove('dragging'); document.querySelectorAll('.drop-over').forEach((x) => x.classList.remove('drop-over')); dragId = null; });
  document.addEventListener('dragover', (e) => { const z = e.target.closest && e.target.closest('[data-drop]'); if (!z || !dragId) return; e.preventDefault(); document.querySelectorAll('.drop-over').forEach((x) => x !== z && x.classList.remove('drop-over')); z.classList.add('drop-over'); });
  document.addEventListener('drop', (e) => { const z = e.target.closest && e.target.closest('[data-drop]'); if (!z || !dragId) return; e.preventDefault(); const id = dragId; dragId = null; moveIdea(id, z.dataset.drop); });

  /* switcher */
  $('#switcher-toggle').addEventListener('click', () => { const p = $('#switcher-panel'); p.hidden = !p.hidden; $('#switcher-toggle').setAttribute('aria-expanded', String(!p.hidden)); });
  $('#switcher-panel').addEventListener('click', (e) => { const a = e.target.closest('a'); if (!a) return; if (a.getAttribute('href') === location.hash) { e.preventDefault(); applyHash(); } });
  window.addEventListener('hashchange', () => { timers.forEach(clearTimeout); timers = []; applyHash(); });

  applyHash();
})();
