/* Brain Map, option C: cluster overview, then drill into boxes; a full-width note page and Ask slide over the map. */
(function () {
  'use strict';
  const D = window.BRAIN;
  const T0 = Date.UTC(2026, 11, 14, 12);
  const daysAgo = (d) => (d ? Math.floor((T0 - Date.parse(d)) / 864e5) : null);
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------------------------------------------------------------- helpers (design kit first) */
  function ownEsc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }
  function esc(s) {
    const v = String(s == null ? '' : s);
    try { if (window.kit && typeof kit.esc === 'function') { const r = kit.esc(v); if (typeof r === 'string') return r; } } catch (e) { /* fall back */ }
    return ownEsc(v);
  }
  const P = {
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', x: '<path d="M18 6 6 18M6 6l12 12"/>',
    filter: '<path d="M3 5h18M6 12h12M10 19h4"/>', plus: '<path d="M12 5v14M5 12h14"/>', minus: '<path d="M5 12h14"/>',
    maximize: '<path d="M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3M16 21h3a2 2 0 0 0 2-2v-3"/>',
    'chevron-right': '<path d="m9 18 6-6-6-6"/>', 'chevron-down': '<path d="m6 9 6 6 6-6"/>', 'arrow-left': '<path d="M19 12H5M12 19l-7-7 7-7"/>',
    'external-link': '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    'refresh-cw': '<path d="M21 12a9 9 0 0 1-15 6.7L3 16M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M3 21v-5h5"/>',
    'message-circle': '<path d="M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.4A8 8 0 1 1 21 12z"/>',
    sparkles: '<path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/>', check: '<path d="M20 6 9 17l-5-5"/>',
    'alert-triangle': '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
    layers: '<path d="m12 2 10 5-10 5L2 7z"/><path d="m2 17 10 5 10-5M2 12l10 5 10-5"/>',
    globe: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20"/>',
    play: '<path d="m6 4 14 8-14 8z"/>', ruler: '<path d="M3 17 17 3l4 4L7 21z"/><path d="m7 13 2 2M10 10l2 2M13 7l2 2"/>',
    scale: '<path d="M12 3v18M5 7h14M5 7l-3 7a3 3 0 0 0 6 0zM19 7l-3 7a3 3 0 0 0 6 0z"/>', hash: '<path d="M4 9h16M4 15h16M10 3 8 21M16 3l-2 18"/>',
    home: '<path d="m3 10 9-7 9 7v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    'file-text': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h6"/>',
    send: '<path d="M22 2 11 13M22 2l-7 20-4-9-9-4z"/>', clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>', eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/>', folder: '<path d="M3 6a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    'git-commit': '<circle cx="12" cy="12" r="3"/><path d="M3 12h6M15 12h6"/>', 'maximize-2': '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/>',
    'minimize-2': '<path d="M4 14h6v6M20 10h-6V4M14 10l7-7M3 21l7-7"/>', dot: '<circle cx="12" cy="12" r="3"/>',
  };
  function ic(name, cls) {
    let s = '';
    try { if (window.icons && typeof icons.svg === 'function') { const r = icons.svg(name); if (typeof r === 'string' && r.indexOf('<svg') >= 0) s = r; } } catch (e) { /* fall back */ }
    if (!s) s = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (P[name] || P.dot) + '</svg>';
    return '<span class="ic ' + (cls || '') + '" aria-hidden="true">' + s + '</span>';
  }
  const slugId = (id) => id.replace(/[^a-z0-9]+/gi, '-');
  const fmtDate = (d) => { if (!d) return '—'; const t = new Date(d); return t.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }); };
  const fmtWhen = (d) => { if (!d) return 'never'; const n = daysAgo(d); return n <= 0 ? 'today' : n === 1 ? 'yesterday' : n < 30 ? n + ' days ago' : fmtDate(d); };
  const money = (v) => '$' + v.toFixed(2);

  /* ---------------------------------------------------------------- model */
  const CLUSTERS = [
    { key: 'how-to-run', type: 'howto', label: 'How to run', icon: 'play' },
    { key: 'gotchas', type: 'gotcha', label: 'Gotchas', icon: 'alert-triangle' },
    { key: 'conventions', type: 'convention', label: 'Conventions', icon: 'ruler' },
    { key: 'decisions', type: 'decision', label: 'Decisions', icon: 'scale' },
    { key: 'topics', type: 'topic', label: 'Topics', icon: 'hash' },
  ];
  const TYPE_LABEL = { hub: 'Hub', howto: 'How to run', gotcha: 'Gotcha', convention: 'Convention', decision: 'Decision', topic: 'Topic' };
  const CLUSTER_OF = Object.fromEntries(CLUSTERS.map((c) => [c.type, c]));
  const HEALTH = [
    { key: 'stale', label: 'stale', long: 'Stale or queued for re-check', hint: 'verified more than 90 days ago, or waiting for a re-check' },
    { key: 'pending', label: 'pending', long: 'Pending in the diff', hint: 'changed in the pending diff, waiting for approval' },
    { key: 'broken', label: 'broken', long: 'Broken link', hint: 'links to a note that does not exist' },
    { key: 'never', label: 'never opened', long: 'Never opened', hint: 'shown to agents but never opened or cited' },
    { key: 'new', label: 'new', long: 'New (last 7 days)', hint: 'added or changed in the last 7 days' },
  ];
  const byId = new Map(D.notes.map((n) => [n.id, n]));
  D.notes.forEach((n) => {
    n.h = {
      stale: !!(n.stale || n.recheck_pending), pending: !!n.pending, broken: n.broken.length > 0,
      never: n.type !== 'hub' && n.opened === 0 && n.cited === 0 && n.inlined === 0 && n.shown > 0,
      new: daysAgo(n.updated) <= 7,
    };
  });
  const repoNotesCache = new Map();
  function repoNotes(repo) {
    if (!repoNotesCache.has(repo)) repoNotesCache.set(repo, D.notes.filter((n) => n.repos.includes(repo)));
    return repoNotesCache.get(repo);
  }

  /* ---------------------------------------------------------------- state */
  let S;
  function defaults() {
    return {
      scope: 'repo', repo: 'acme/app', drill: null, dataset: 'ok', view: 'overview',
      cam: { x: 0, y: 0, k: 0.5 }, camTarget: null,
      search: '', searchIdx: 0, searchOpen: false,
      f: { types: new Set(), health: new Set(), repos: new Set() },
      edges: { source: false, paths: false, together: false },
      focus: null, hops: 1, page: null, ask: null, menu: null, legend: false, spot: null,
      forcePhone: false, phoneSearch: false, sheetFull: false, rechecked: new Set(), chat: {}, sent: new Set(),
      mark: { screen: 'map-one-repo', state: 'default-view' },
    };
  }
  S = defaults();
  const curRepo = () => (S.scope === 'repo' ? S.repo : S.drill);
  const isWholeOverview = () => S.scope === 'whole' && !S.drill;
  const isPhone = () => S.forcePhone || window.innerWidth <= 640;
  function scopeNotes() { return isWholeOverview() ? D.notes.filter((n) => n.repos.some((r) => r !== 'acme/new-service')) : repoNotes(curRepo()); }
  function passesNonHealth(n) {
    if (n.type === 'hub') return true;
    if (S.f.types.size && !S.f.types.has(n.type)) return false;
    if (S.scope === 'whole' && S.f.repos.size && !n.repos.some((r) => S.f.repos.has(r))) return false;
    return true;
  }
  function passes(n) {
    if (!passesNonHealth(n)) return false;
    if (S.f.health.size && n.type !== 'hub') return [...S.f.health].some((k) => n.h[k]);
    if (S.f.health.size && n.type === 'hub') return false;
    return true;
  }
  const filtersOn = () => S.f.types.size + S.f.health.size + S.f.repos.size > 0;
  function searchMatches() {
    const q = S.search.trim().toLowerCase();
    if (!q) return [];
    return scopeNotes().filter((n) => passes(n) && (n.title.toLowerCase().includes(q) || n.summary.toLowerCase().includes(q) || n.id.toLowerCase().includes(q)));
  }
  function healthCounts(notes) {
    const c = { stale: 0, pending: 0, broken: 0, never: 0, new: 0 };
    notes.forEach((n) => { if (passesNonHealth(n)) HEALTH.forEach((h) => { if (n.h[h.key]) c[h.key]++; }); });
    return c;
  }

  /* edges: [[links]] + derived relations */
  const edgeCache = new Map();
  function edgesFor(key, notes) {
    if (edgeCache.has(key)) return edgeCache.get(key);
    const ids = new Set(notes.map((n) => n.id));
    const E = [];
    const seen = new Set();
    notes.forEach((n) => n.links.forEach((t) => { if (ids.has(t)) E.push({ a: n.id, b: t, kind: 'link' }); }));
    function group(fn, kind) {
      const m = new Map();
      notes.forEach((n) => fn(n).forEach((k) => { if (!m.has(k)) m.set(k, []); m.get(k).push(n.id); }));
      m.forEach((arr, label) => {
        for (let i = 1; i < arr.length; i++) {
          const pk = kind + [arr[i - 1], arr[i]].sort().join('|');
          if (!seen.has(pk)) { seen.add(pk); E.push({ a: arr[i - 1], b: arr[i], kind, label }); }
        }
      });
    }
    group((n) => n.sources, 'source');
    group((n) => n.paths, 'paths');
    D.together.forEach(([a, b, w]) => { if (a !== b && ids.has(a) && ids.has(b)) E.push({ a, b, kind: 'together', w }); });
    const adj = new Map();
    E.forEach((e) => {
      if (!adj.has(e.a)) adj.set(e.a, new Set());
      if (!adj.has(e.b)) adj.set(e.b, new Set());
      adj.get(e.a).add(e.b); adj.get(e.b).add(e.a);
    });
    const out = { E, adj };
    edgeCache.set(key, out);
    return out;
  }
  function relationsOf(id) {
    const n = byId.get(id);
    const { E } = edgesFor('rel:' + n._repo, repoNotes(n._repo));
    const rel = { source: [], paths: [], together: [] };
    E.forEach((e) => {
      if (e.kind === 'link') return;
      const other = e.a === id ? e.b : e.b === id ? e.a : null;
      if (other) rel[e.kind].push({ id: other, w: e.w, label: e.label });
    });
    return rel;
  }

  /* layout: hub in the middle, one grid region per type around it */
  const layoutCache = new Map();
  const posKey = (repo) => 'mifal.brainMap.positions.' + repo;
  function loadPos(repo) { try { return JSON.parse(localStorage.getItem(posKey(repo)) || '{}'); } catch (e) { return {}; } }
  function savePos(repo, id, x, y) { try { const p = loadPos(repo); p[id] = [Math.round(x), Math.round(y)]; localStorage.setItem(posKey(repo), JSON.stringify(p)); } catch (e) { /* private mode */ } }
  function layoutFor(repo) {
    if (layoutCache.has(repo)) return layoutCache.get(repo);
    const notes = repoNotes(repo);
    const hub = notes.find((n) => n.type === 'hub');
    const use = (n) => n.opened + n.cited;
    const maxUse = Math.max(1, ...notes.filter((n) => n.type !== 'hub').map(use));
    const size = (n) => { const u = Math.log1p(use(n)) / Math.log1p(maxUse); return { w: Math.round(150 + 84 * u), h: Math.round(60 + 26 * u) }; };
    const CW = 260, CH = 122;
    const regions = CLUSTERS.map((c) => {
      const ns = notes.filter((n) => n.type === c.type).sort((a, b) => use(b) - use(a));
      const cols = Math.max(1, Math.ceil(Math.sqrt(ns.length * 1.8)));
      const rows = Math.max(1, Math.ceil(ns.length / cols));
      return Object.assign({}, c, { notes: ns, cols, rows, w: cols * CW + 48, h: rows * CH + 56 });
    }).filter((r) => r.notes.length);
    const hubRect = { x: -150, y: -60, w: 300, h: 120 };
    const N = regions.length;
    const overlaps = (a, b) => a.x < b.x + b.w + 60 && b.x < a.x + a.w + 60 && a.y < b.y + b.h + 60 && b.y < a.y + a.h + 60;
    let d = 380;
    for (let it = 0; it < 80; it++) {
      regions.forEach((r, i) => {
        const ang = (-90 + (i * 360) / N) * Math.PI / 180;
        const cx = Math.cos(ang) * d * 1.45, cy = Math.sin(ang) * d;
        r.x = Math.round(cx - r.w / 2); r.y = Math.round(cy - r.h / 2);
      });
      let bad = regions.some((r) => overlaps(r, hubRect));
      for (let i = 0; i < N && !bad; i++) for (let j = i + 1; j < N && !bad; j++) if (overlaps(regions[i], regions[j])) bad = true;
      if (!bad) break;
      d *= 1.08;
    }
    const pos = {};
    if (hub) pos[hub.id] = { x: -130, y: -48, w: 260, h: 96 };
    regions.forEach((r) => r.notes.forEach((n, i) => {
      const s = size(n); const col = i % r.cols, row = Math.floor(i / r.cols);
      pos[n.id] = { x: r.x + 24 + col * CW + (CW - s.w) / 2, y: r.y + 40 + row * CH + (CH - s.h) / 2, w: s.w, h: s.h };
    }));
    const saved = loadPos(repo);
    Object.keys(saved).forEach((id) => { if (pos[id]) { pos[id].x = saved[id][0]; pos[id].y = saved[id][1]; } });
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    regions.concat([hubRect]).forEach((r) => { x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y); x1 = Math.max(x1, r.x + r.w); y1 = Math.max(y1, r.y + r.h); });
    const L = { regions, pos, hub, bounds: { x: x0, y: y0, w: x1 - x0, h: y1 - y0 } };
    layoutCache.set(repo, L);
    return L;
  }

  /* ---------------------------------------------------------------- DOM shell */
  const app = document.getElementById('app');
  app.innerHTML =
    '<div id="header"></div>' +
    '<div class="stage" id="stage">' +
    '  <div class="canvas" id="map-canvas" tabindex="0" aria-label="Brain map canvas. Drag to pan, scroll or pinch to zoom."></div>' +
    '  <div class="hud" id="hud"></div>' +
    '  <div id="overlay"></div>' +
    '</div>' +
    '<div class="toasts" id="toasts" role="status" aria-live="polite"></div>';
  const header = document.getElementById('header');
  const canvas = document.getElementById('map-canvas');
  const hud = document.getElementById('hud');
  const overlay = document.getElementById('overlay');
  let canvasKey = '';
  let world = null;

  function toast(msg) {
    const t = document.createElement('div');
    t.className = 'toast'; t.textContent = msg;
    document.getElementById('toasts').appendChild(t);
    setTimeout(() => t.classList.add('out'), 2600);
    setTimeout(() => t.remove(), 3000);
  }

  /* ---------------------------------------------------------------- header */
  function repoOptions(withWhole) {
    let h = '';
    if (withWhole) h += '<option value="__whole"' + (S.scope === 'whole' ? ' selected' : '') + '>Whole brain (all repos)</option>';
    D.repos.forEach((r) => { h += '<option value="' + esc(r) + '"' + (S.scope === 'repo' && S.repo === r ? ' selected' : '') + '>' + esc(r) + '</option>'; });
    return h;
  }
  function edgeChip(kind, label, sample) {
    const always = kind === 'link';
    const on = always || S.edges[kind];
    return '<button type="button" class="chip edge-chip' + (on ? ' on' : '') + '" id="edge-' + kind + '" data-act="edge" data-kind="' + kind + '" aria-pressed="' + on + '"' + (always ? ' aria-disabled="true" title="[[links]] are always drawn"' : '') + '>' +
      '<svg class="line-sample ls-' + kind + '" viewBox="0 0 28 8" width="28" height="8" aria-hidden="true"><path d="M1 4H27"/></svg>' + esc(label) + (always ? '<span class="sr-only"> (always on)</span>' : '') + '</button>';
  }
  const EDGE_KINDS = [['link', 'Links'], ['source', 'Same run'], ['paths', 'Same code paths'], ['together', 'Used together']];
  function filterCount() { return S.f.types.size + S.f.health.size + S.f.repos.size; }

  function headerDesktop() {
    const fc = filterCount();
    return '<header class="appbar">' +
      '<div class="appbar-title"><h1>Knowledge</h1>' +
      '<nav class="tabs" aria-label="Knowledge views"><a href="#" data-act="noop-tab" data-label="Note list">Notes</a><a href="#" aria-current="page" data-act="toast" data-msg="You are on the Map">Map</a><a href="#" data-act="noop-tab" data-label="Pending diff">Pending diff <span class="count">' + D.pendingCount + '</span></a></nav></div>' +
      '</header>' +
      '<div class="toolbar" role="toolbar" aria-label="Map tools">' +
      '<div class="scope"><label class="sr-only" for="repo-select">Repo</label><select id="repo-select" class="select"' + (S.scope === 'whole' ? ' disabled' : '') + '>' + repoOptions(false) + '</select>' +
      '<button type="button" class="switch" id="whole-toggle" role="switch" aria-checked="' + (S.scope === 'whole') + '" data-act="whole">' + ic('globe') + '<span>Whole brain</span><span class="knob" aria-hidden="true"></span></button></div>' +
      '<div class="search-wrap"><label class="sr-only" for="map-search">Search notes</label>' + ic('search', 'search-ic') +
      '<input id="map-search" class="input" type="search" placeholder="Search notes…" autocomplete="off" value="' + esc(S.search) + '" aria-controls="search-results" aria-expanded="' + !!(S.searchOpen && S.search) + '">' +
      (S.search ? '' : '<kbd class="kbd">/</kbd>') + searchDropdown() + '</div>' +
      '<div class="pop-anchor"><button type="button" class="btn outline" id="filters-btn" data-act="menu" data-menu="filters" aria-expanded="' + (S.menu === 'filters') + '" aria-haspopup="dialog">' + ic('filter') + 'Filters' + (fc ? '<span class="badge">' + fc + '</span>' : '') + '</button>' + (S.menu === 'filters' ? filtersMenu() : '') + '</div>' +
      '<div class="edge-chips" role="group" aria-label="Edges">' + EDGE_KINDS.map((k) => edgeChip(k[0], k[1])).join('') + '</div>' +
      '<div class="pop-anchor edges-compact"><button type="button" class="btn outline" id="edges-btn" data-act="menu" data-menu="edges" aria-expanded="' + (S.menu === 'edges') + '">' + ic('layers') + 'Edges</button>' + (S.menu === 'edges' ? edgesMenu() : '') + '</div>' +
      '</div>';
  }
  function headerPhone() {
    const fc = filterCount();
    let h = '<header class="ptop">';
    if (S.phoneSearch) {
      h += '<div class="ptop-row"><div class="search-wrap grow"><label class="sr-only" for="map-search">Search notes</label>' + ic('search', 'search-ic') +
        '<input id="map-search" class="input" type="search" placeholder="Search notes…" autocomplete="off" value="' + esc(S.search) + '" aria-controls="search-results">' + searchDropdown() + '</div>' +
        '<button type="button" class="btn ghost" data-act="phone-search-close">Cancel</button></div>';
    } else {
      h += '<div class="ptop-row"><button type="button" class="icon-btn" data-act="noop-tab" data-label="Knowledge" aria-label="Back to Knowledge">' + ic('arrow-left') + '</button>' +
        '<div class="ptop-title"><span class="eyebrow">Knowledge · Map</span><label class="sr-only" for="repo-select">Scope</label><select id="repo-select" class="select bare">' + repoOptions(true) + '</select></div>' +
        '<button type="button" class="icon-btn" id="p-search-btn" data-act="phone-search" aria-label="Search notes">' + ic('search') + '</button>' +
        '<button type="button" class="icon-btn" id="p-filter-btn" data-act="menu" data-menu="filters" aria-expanded="' + (S.menu === 'filters') + '" aria-label="Filters' + (fc ? ', ' + fc + ' on' : '') + '">' + ic('filter') + (fc ? '<span class="dot-badge">' + fc + '</span>' : '') + '</button>' +
        '<button type="button" class="icon-btn" id="p-edges-btn" data-act="menu" data-menu="edges" aria-expanded="' + (S.menu === 'edges') + '" aria-label="Edges">' + ic('layers') + '</button></div>';
    }
    if (S.phoneSearch && filtersOn()) h += '<div class="chip-row">' + activeFilterChips() + '</div>';
    if (S.dataset !== 'error') h += '<div class="strip-row" id="health-strip-phone">' + stripInner() + '</div>';
    h += '</header>';
    if (S.menu === 'filters') h += '<div class="phone-menu" role="dialog" aria-label="Filters">' + filtersMenu(true) + '</div>';
    if (S.menu === 'edges') h += '<div class="phone-menu" role="dialog" aria-label="Edges">' + edgesMenu(true) + '</div>';
    return h;
  }
  function searchDropdown() {
    if (!S.searchOpen || !S.search.trim()) return '';
    const m = searchMatches();
    if (!m.length) {
      return '<div class="dropdown search-results" id="search-results" role="listbox" aria-label="Search results"><div class="empty-mini"><strong>No notes match “' + esc(S.search) + '”</strong>' +
        '<span>' + (filtersOn() ? 'Filters are on: they may hide the note.' : 'Try another word, or search every repo.') + '</span>' +
        '<div class="row">' + (filtersOn() ? '<button type="button" class="btn small outline" data-act="clear-filters">Clear filters</button>' : '') +
        (S.scope === 'repo' ? '<button type="button" class="btn small outline" data-act="whole-search">Search the whole brain</button>' : '') + '</div></div></div>';
    }
    const q = S.search.trim();
    const hl = (t) => { const i = t.toLowerCase().indexOf(q.toLowerCase()); return i < 0 ? esc(t) : esc(t.slice(0, i)) + '<mark>' + esc(t.slice(i, i + q.length)) + '</mark>' + esc(t.slice(i + q.length)); };
    return '<div class="dropdown search-results" id="search-results" role="listbox" aria-label="Search results"><div class="sr-head">' + m.length + ' match' + (m.length > 1 ? 'es' : '') + ' · ↑↓ to move, Enter to fly</div>' +
      m.slice(0, 8).map((n, i) => '<button type="button" role="option" class="sr-item' + (i === S.searchIdx ? ' active' : '') + '" aria-selected="' + (i === S.searchIdx) + '" data-act="fly-note" data-id="' + esc(n.id) + '"><span class="tdot t-' + n.type + '"></span><span class="sr-title">' + hl(n.title) + '</span><span class="sr-meta">' + esc(TYPE_LABEL[n.type]) + (S.scope === 'whole' ? ' · ' + esc(n._repo) : '') + '</span></button>').join('') +
      (m.length > 8 ? '<div class="sr-more">+' + (m.length - 8) + ' more highlighted on the map</div>' : '') + '</div>';
  }
  function filtersMenu(phone) {
    const notes = scopeNotes();
    const shown = notes.filter((n) => n.type !== 'hub' && passes(n)).length;
    const total = notes.filter((n) => n.type !== 'hub').length;
    const box = (group, key, label, extra) => {
      const on = S.f[group].has(key);
      return '<label class="check"><input type="checkbox" data-act="filter" data-group="' + group + '" data-key="' + esc(key) + '"' + (on ? ' checked' : '') + '>' + (extra || '') + '<span>' + esc(label) + '</span></label>';
    };
    return '<div class="' + (phone ? 'menu-body' : 'popover filters-pop') + '" id="filters-menu" role="dialog" aria-label="Filters">' +
      '<div class="pop-sec"><h3>Type</h3><div class="checks">' + CLUSTERS.map((c) => box('types', c.type, c.label, '<span class="tdot t-' + c.type + '"></span>')).join('') + '</div></div>' +
      '<div class="pop-sec"><h3>Health <span class="muted">· any of</span></h3><div class="checks">' + HEALTH.map((h) => box('health', h.key, h.long, healthMark(h.key))).join('') + '</div></div>' +
      '<div class="pop-sec"><h3>Repo</h3>' + (S.scope === 'whole' ? '<div class="checks">' + D.repos.filter((r) => r !== 'acme/new-service').map((r) => box('repos', r, r)).join('') + '</div>' : '<p class="muted small">Turn on Whole brain to filter by repo.</p>') + '</div>' +
      '<div class="pop-foot"><span class="muted small">Showing ' + shown + ' of ' + total + ' notes</span><button type="button" class="btn small ghost" data-act="clear-filters"' + (filtersOn() ? '' : ' disabled') + '>Clear all</button>' + (phone ? '<button type="button" class="btn small primary" data-act="close-menu">Done</button>' : '') + '</div></div>';
  }
  function edgesMenu(phone) {
    const desc = { link: 'Arrows from the linking note. Always on.', source: 'Notes from the same source run.', paths: 'Notes that cite the same code paths.', together: 'Opened in the same step; thicker = more often.' };
    return '<div class="' + (phone ? 'menu-body' : 'popover edges-pop') + '" id="edges-menu" role="dialog" aria-label="Edges">' +
      EDGE_KINDS.map(([k, l]) => {
        const on = k === 'link' || S.edges[k];
        return '<button type="button" class="edge-row" data-act="edge" data-kind="' + k + '" role="switch" aria-checked="' + on + '"' + (k === 'link' ? ' aria-disabled="true"' : '') + '>' +
          '<svg class="line-sample ls-' + k + '" viewBox="0 0 36 10" width="36" height="10" aria-hidden="true"><path d="M1 5H35"/></svg>' +
          '<span class="er-text"><strong>' + esc(l) + '</strong><span class="muted small">' + esc(desc[k]) + '</span></span><span class="switch-ui' + (on ? ' on' : '') + '" aria-hidden="true"></span></button>';
      }).join('') + '<p class="muted small pad">In focus mode every kind shows for the focused note.</p>' + (phone ? '<div class="pop-foot"><span></span><button type="button" class="btn small primary" data-act="close-menu">Done</button></div>' : '') + '</div>';
  }
  function healthMark(k) {
    return '<span class="hmark hm-' + k + '" aria-hidden="true">' + (k === 'new' ? 'N' : '') + '</span>';
  }
  function activeFilterChips() {
    let h = '';
    S.f.types.forEach((t) => { h += '<button type="button" class="chip removable" data-act="unfilter" data-group="types" data-key="' + t + '" aria-label="Remove filter ' + esc(TYPE_LABEL[t]) + '"><span class="tdot t-' + t + '"></span>' + esc(TYPE_LABEL[t]) + ic('x') + '</button>'; });
    S.f.health.forEach((k) => { const hh = HEALTH.find((x) => x.key === k); h += '<button type="button" class="chip removable active" data-act="unfilter" data-group="health" data-key="' + k + '" aria-label="Remove filter ' + esc(hh.long) + '">' + healthMark(k) + esc(hh.long) + ic('x') + '</button>'; });
    S.f.repos.forEach((r) => { h += '<button type="button" class="chip removable" data-act="unfilter" data-group="repos" data-key="' + esc(r) + '" aria-label="Remove filter ' + esc(r) + '">' + esc(r) + ic('x') + '</button>'; });
    return h;
  }
  function stripInner() {
    if (S.dataset === 'error') return '';
    if (S.dataset !== 'ok') return '<span class="strip-label">Health</span><span class="skel-chip"></span><span class="skel-chip"></span>';
    const notes = scopeNotes();
    const real = notes.filter((n) => n.type !== 'hub');
    if (!real.length) return '<span class="strip-label">Health</span><span class="muted small">No notes yet</span>';
    const c = healthCounts(notes);
    const issues = c.stale + c.pending + c.broken + c.never;
    let h = '<span class="strip-label">' + (isWholeOverview() ? 'Whole brain' : esc(curRepo())) + '</span>';
    if (!issues && !S.f.health.size) {
      h += '<span class="all-ok">' + ic('check') + 'All ' + real.filter(passesNonHealth).length + ' notes healthy</span>';
    } else {
      HEALTH.forEach((hh) => {
        if (hh.key === 'new') return;
        const on = S.f.health.has(hh.key);
        if (!c[hh.key] && !on) return;
        h += '<button type="button" class="chip hchip' + (on ? ' active' : '') + '" id="health-' + hh.key + '" data-act="health" data-key="' + hh.key + '" aria-pressed="' + on + '" title="' + esc(c[hh.key] + ' ' + hh.hint) + '">' + healthMark(hh.key) + '<strong>' + c[hh.key] + '</strong> ' + esc(hh.label) + (on ? ic('x') : '') + '</button>';
      });
    }
    const onNew = S.f.health.has('new');
    if (c.new || onNew) h += '<span class="strip-sep" aria-hidden="true"></span><button type="button" class="chip hchip' + (onNew ? ' active' : '') + '" id="health-new" data-act="health" data-key="new" aria-pressed="' + onNew + '" title="Changed in the last 7 days">' + healthMark('new') + '<strong>' + c.new + '</strong> new' + (onNew ? ic('x') : '') + '</button>';
    if (S.f.health.size > 1) h += '<span class="muted small or-note">any of these</span>';
    return h;
  }

  /* ---------------------------------------------------------------- canvas: overview (bubbles) */
  function clusterItems(repo) {
    const notes = repoNotes(repo);
    const hub = notes.find((n) => n.type === 'hub');
    const items = CLUSTERS.map((c) => {
      const ns = notes.filter((n) => n.type === c.type);
      return { key: c.key, label: c.label, icon: c.icon, type: c.type, notes: ns };
    });
    // aggregate [[links]] between clusters (and to the hub)
    const of = (id) => { const n = byId.get(id); return n.type === 'hub' ? 'hub' : CLUSTER_OF[n.type].key; };
    const agg = new Map();
    notes.forEach((n) => n.links.forEach((t) => {
      const tn = byId.get(t); if (!tn || !tn.repos.includes(repo)) return;
      const a = of(n.id), b = of(t); if (a === b) return;
      const k = [a, b].sort().join('|'); agg.set(k, (agg.get(k) || 0) + 1);
    }));
    return { center: { kind: 'hub', note: hub, label: '_hub', title: repo }, items, agg };
  }
  function repoItems() {
    const repos = D.repos.filter((r) => r !== 'acme/new-service');
    const shared = D.notes.filter((n) => n.type === 'topic' && n.repos.length > 1);
    const items = repos.map((r) => ({ key: r, label: r, icon: 'folder', type: 'repo', notes: repoNotes(r).filter((n) => n.type !== 'hub') }));
    const agg = new Map();
    repos.forEach((r) => { const c = shared.filter((t) => t.repos.includes(r)).length; if (c) agg.set(['center', r].sort().join('|'), c); });
    return { center: { kind: 'shared', notes: shared, label: 'Shared topics', title: shared.length + ' topics in more than one repo' }, items, agg };
  }
  function bubbleHealth(ns) {
    const c = { stale: 0, broken: 0, pending: 0, never: 0, new: 0 };
    ns.forEach((n) => HEALTH.forEach((h) => { if (n.h[h.key]) c[h.key]++; }));
    const parts = [];
    if (c.stale) parts.push('<span class="bh" title="' + c.stale + ' stale or queued"><i class="hd hd-stale"></i>' + c.stale + '<span class="bh-t"> stale</span></span>');
    if (c.broken) parts.push('<span class="bh" title="' + c.broken + ' broken link"><i class="hd hd-broken"></i>' + c.broken + '<span class="bh-t"> broken</span></span>');
    if (c.pending) parts.push('<span class="bh" title="' + c.pending + ' pending in the diff"><i class="hd hd-pending"></i>' + c.pending + '<span class="bh-t"> pending</span></span>');
    if (c.never) parts.push('<span class="bh" title="' + c.never + ' never opened"><i class="hd hd-never"></i>' + c.never + '<span class="bh-t"> unopened</span></span>');
    if (!parts.length && ns.length) parts.push('<span class="bh ok" title="All healthy">' + ic('check') + 'healthy</span>');
    return { html: parts.join(''), c };
  }
  function renderOverview() {
    const W = canvas.clientWidth, H = canvas.clientHeight;
    const phone = isPhone();
    const whole = isWholeOverview();
    const repo = curRepo();
    const data = whole ? repoItems() : clusterItems(repo);
    const empty = !whole && data.items.every((i) => !i.notes.length);
    const top = phone ? 12 : 104, bottom = (phone ? 76 : 56) + (empty ? (phone ? 150 : 90) : 0);
    const cx = W / 2, cy = top + (H - top - bottom) / 2;
    const s = clamp(Math.min(W / 1100, (H - top - bottom) / 640), 0.62, 1.05);
    const sizes = data.items.map((it) => (!whole && !it.notes.length) ? (phone ? 68 : 84) : Math.round(clamp((60 + 17 * Math.log2(1 + it.notes.length)) * s, phone ? 92 : 112, phone ? 118 : 190)));
    const csize = Math.round((phone ? 108 : 150) * Math.max(s, 0.8));
    const maxD = Math.max(...sizes);
    let ry = Math.max((H - top - bottom) / 2 - maxD / 2 - 4, csize * 0.75);
    let rx = Math.max(W / 2 - maxD / 2 - (phone ? 20 : 12), csize * 0.75);
    rx = Math.min(rx, ry * 1.9);
    const N = data.items.length;
    const pts = data.items.map((it, i) => { const a = (-90 + (i * 360) / N) * Math.PI / 180; return { x: cx + Math.cos(a) * rx, y: cy + Math.sin(a) * ry }; });
    const at = (k) => (k === 'hub' || k === 'center' ? { x: cx, y: cy } : pts[data.items.findIndex((i) => i.key === k)]);
    let svg = '<svg class="ov-edges" width="' + W + '" height="' + H + '" aria-hidden="true">';
    data.agg.forEach((count, k) => {
      const [a, b] = k.split('|'); const pa = at(a), pb = at(b); if (!pa || !pb) return;
      svg += '<line x1="' + pa.x + '" y1="' + pa.y + '" x2="' + pb.x + '" y2="' + pb.y + '" style="stroke-width:' + (1 + Math.log2(1 + count) * 1.4).toFixed(1) + 'px"/>';
      if (!phone) svg += '<text x="' + ((pa.x + pb.x) / 2) + '" y="' + ((pa.y + pb.y) / 2 - 4) + '">' + count + '</text>';
    });
    svg += '</svg>';
    let h = '<div class="overview' + (empty ? ' is-empty' : '') + '" id="overview">' + svg;
    // center
    const c = data.center;
    if (c.kind === 'hub') {
      h += '<button type="button" class="bubble center t-hub" id="cluster-hub" data-act="open-hub" style="left:' + (cx - csize / 2) + 'px;top:' + (cy - csize / 2) + 'px;width:' + csize + 'px;height:' + csize + 'px" aria-label="Hub of ' + esc(repo) + '. Open the hub note">' +
        ic('home', 'b-icon') + '<span class="b-label">_hub</span><span class="b-repo" title="' + esc(repo) + '">' + esc(repo) + '</span>' +
        '<span class="b-sub">' + repoNotes(repo).filter((n) => n.type !== 'hub').length + ' notes</span></button>';
    } else {
      const sm = c.notes.filter(passes).length;
      h += '<button type="button" class="bubble center t-topic" id="cluster-shared" data-act="toast" data-msg="Shared topics live in topics/: open a repo to see them in place" style="left:' + (cx - csize / 2) + 'px;top:' + (cy - csize / 2) + 'px;width:' + csize + 'px;height:' + csize + 'px" aria-label="' + esc(c.title) + '">' +
        ic('hash', 'b-icon') + '<span class="b-label">Shared topics</span><span class="b-count">' + (filtersOn() ? sm + '<small>/' + c.notes.length + '</small>' : c.notes.length) + '</span></button>';
    }
    data.items.forEach((it, i) => {
      const d = sizes[i], p = pts[i];
      const match = it.notes.filter(passes).length;
      const total = it.notes.length;
      const bh = bubbleHealth(it.notes.filter(passesNonHealth));
      const q = S.search.trim() ? it.notes.filter((n) => searchMatches().includes(n)).length : 0;
      const mute = !total || (filtersOn() && !match);
      h += '<button type="button" class="bubble ' + (it.type === 'repo' ? 'repo' : 't-' + it.type) + (mute ? ' muted' : '') + (total ? '' : ' ghost') + '" id="cluster-' + slugId(it.key) + '" data-act="' + (whole ? 'drill' : 'zoom-cluster') + '" data-key="' + esc(it.key) + '"' + (total ? '' : ' disabled') +
        ' style="left:' + (p.x - d / 2) + 'px;top:' + (p.y - d / 2) + 'px;width:' + d + 'px;height:' + d + 'px" aria-label="' + esc(it.label) + ', ' + total + ' notes. ' + (total ? 'Zoom in' : 'Empty') + '">' +
        ic(it.icon, 'b-icon') + '<span class="b-label" title="' + esc(it.label) + '">' + esc(it.label) + '</span>' +
        (total ? '<span class="b-count">' + (filtersOn() ? match + '<small>/' + total + '</small>' : total) + '</span>' : '') +
        (total ? '<span class="b-health">' + bh.html + '</span>' : '') +
        (q ? '<span class="b-match">' + q + ' match' + (q > 1 ? 'es' : '') + '</span>' : '') +
        (whole && repoNotes(it.key).length > 200 ? '<span class="b-sub">5 clusters</span>' : '') + '</button>';
    });
    if (empty) {
      h += '<div class="empty-card card" id="empty-brain" role="status"><h2>No notes yet</h2><p class="empty-repo mono">' + esc(repo) + '</p>' +
        '<p>The librarian writes notes after runs on this repo finish, and they show up here once you approve the pending diff. The hub was created when the repo was added.</p>' +
        '<div class="row"><button type="button" class="btn primary" data-act="noop-tab" data-label="Board">Start a run</button><button type="button" class="btn outline" data-act="noop-tab" data-label="How the brain learns">How the brain learns</button></div></div>';
    } else if (!phone) {
      h += '<p class="ov-hint">' + (whole ? 'Tap a repo to open its clusters' : 'Tap a cluster to zoom into its notes · scroll to zoom') + '</p>';
    }
    h += '</div>';
    canvas.innerHTML = h;
    world = null;
  }

  /* ---------------------------------------------------------------- canvas: boxes (world) */
  function boxHtml(n, p) {
    const cls = ['box', 't-' + n.type];
    Object.keys(n.h).forEach((k) => { if (n.h[k]) cls.push('h-' + k); });
    const marks = (n.h.stale ? '<i class="hd hd-stale" title="' + (n.recheck_pending ? 'Queued for re-check' : 'Stale: verified ' + daysAgo(n.verified) + ' days ago') + '"></i>' : '') +
      (n.h.broken ? '<i class="hd hd-broken" title="Broken link"></i>' : '') + (n.h.new ? '<span class="new-badge">New</span>' : '');
    const label = n.title + ', ' + TYPE_LABEL[n.type] + '. Opened ' + n.opened + ', cited ' + n.cited + '.' +
      HEALTH.filter((h) => n.h[h.key]).map((h) => ' ' + h.long + '.').join('');
    return '<button type="button" class="' + cls.join(' ') + '" data-id="' + esc(n.id) + '" id="box-' + slugId(n.id) + '" style="left:' + p.x + 'px;top:' + p.y + 'px;width:' + p.w + 'px;height:' + p.h + 'px" aria-label="' + esc(label) + '">' +
      '<span class="box-top"><span class="box-type">' + esc(n.type === 'hub' ? '_hub' : (n.kind || TYPE_LABEL[n.type])) + '</span><span class="box-marks">' + marks + '</span></span>' +
      '<span class="box-title">' + esc(n.title) + '</span><span class="box-sum">' + esc(n.summary) + '</span>' +
      '<span class="box-meta">' + ic('eye') + n.opened + ' opened · ' + n.cited + ' cited</span></button>';
  }
  function regionBadges(ns) {
    const st = ns.filter((n) => n.h && n.h.stale).length, br = ns.filter((n) => n.h && n.h.broken).length;
    return (st ? '<span class="rl-h" title="' + st + ' stale"><i class="hd hd-stale"></i>' + st + '</span>' : '') + (br ? '<span class="rl-h" title="' + br + ' broken"><i class="hd hd-broken"></i>' + br + '</span>' : '');
  }
  /* keep region labels inside the viewport and apart from each other (halo + stagger) */
  function placeLabels() {
    if (!world) return;
    const labels = Array.from(world.querySelectorAll('.region-label'));
    const cr = canvas.getBoundingClientRect();
    const sc = lod(S.cam.k) === 'lod-read' ? 1 : Math.max(1, 1 / S.cam.k);
    labels.forEach((l) => { l.style.setProperty('--sx', '0px'); l.style.setProperty('--stg', '0'); });
    labels.forEach((l) => {
      const r = l.getBoundingClientRect();
      let d = 0;
      if (r.left < cr.left + 8) d = cr.left + 8 - r.left; else if (r.right > cr.right - 8) d = cr.right - 8 - r.right;
      if (d) l.style.setProperty('--sx', (d / (S.cam.k * sc)).toFixed(1) + 'px');
    });
    const placed = [];
    labels.sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left).forEach((l) => {
      const hits = (r, q) => r.left < q.right + 2 && r.right > q.left - 2 && r.top < q.bottom + 2 && r.bottom > q.top - 2;
      const others = labels.filter((o) => o !== l && o.parentElement).map((o) => o.parentElement.getBoundingClientRect());
      let best = 0, bestScore = Infinity;
      for (let lvl = 0; lvl < 6; lvl++) {
        l.style.setProperty('--stg', String(lvl));
        const r = l.getBoundingClientRect();
        const score = placed.filter((p) => hits(r, p)).length * 2 + others.filter((o) => hits(r, o)).length;
        if (score < bestScore) { bestScore = score; best = lvl; }
        if (!score) break;
      }
      l.style.setProperty('--stg', String(best));
      placed.push(l.getBoundingClientRect());
    });
  }
  function renderWorld() {
    const repo = curRepo();
    const L = layoutFor(repo);
    let h = '<div class="world" id="world">';
    L.regions.forEach((r) => {
      h += '<div class="region t-' + r.type + '" id="region-' + r.key + '" style="left:' + r.x + 'px;top:' + r.y + 'px;width:' + r.w + 'px;height:' + r.h + 'px"><button type="button" class="region-label" data-act="fly-region" data-key="' + r.key + '">' + ic(r.icon) + esc(r.label) + ' <span class="muted">' + r.notes.length + '</span>' + regionBadges(r.notes) + '</button></div>';
    });
    h += '<svg class="edges" id="edges" width="1" height="1" aria-hidden="true"></svg>';
    repoNotes(repo).forEach((n) => { if (L.pos[n.id]) h += boxHtml(n, L.pos[n.id]); });
    h += '</div>';
    canvas.innerHTML = h;
    world = document.getElementById('world');
  }
  function focusSet() {
    if (!S.focus) return null;
    const { adj } = edgesFor('repo:' + curRepo(), repoNotes(curRepo()));
    const set = new Set([S.focus]);
    const ring1 = adj.get(S.focus) || new Set();
    ring1.forEach((x) => set.add(x));
    if (S.hops === 2) ring1.forEach((x) => (adj.get(x) || new Set()).forEach((y) => set.add(y)));
    return { set, ring1 };
  }
  function renderEdges() {
    const svg = document.getElementById('edges');
    if (!svg) return;
    const repo = curRepo();
    const L = layoutFor(repo);
    const { E } = edgesFor('repo:' + repo, repoNotes(repo));
    const fs = focusSet();
    const visible = E.filter((e) => {
      if (fs) {
        if (!fs.set.has(e.a) || !fs.set.has(e.b)) return false;
        if (e.a === S.focus || e.b === S.focus) return true; // every kind for the focused note
        if (S.hops === 2 && (fs.ring1.has(e.a) || fs.ring1.has(e.b))) return e.kind === 'link' || S.edges[e.kind];
        return false;
      }
      return e.kind === 'link' || S.edges[e.kind];
    });
    const off = { link: 0.06, source: 0.16, paths: -0.16, together: -0.05 };
    let out = '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="11" markerHeight="11" orient="auto"><path d="M0 0L10 5L0 10z"/></marker>' +
      '<marker id="arr-on" viewBox="0 0 10 10" refX="9" refY="5" markerUnits="userSpaceOnUse" markerWidth="13" markerHeight="13" orient="auto"><path d="M0 0L10 5L0 10z"/></marker></defs>';
    const passing = new Set(repoNotes(repo).filter(passes).map((n) => n.id));
    visible.forEach((e) => {
      const a = L.pos[e.a], b = L.pos[e.b]; if (!a || !b) return;
      const ax = a.x + a.w / 2, ay = a.y + a.h / 2, bx = b.x + b.w / 2, by = b.y + b.h / 2;
      const dx = bx - ax, dy = by - ay, len = Math.hypot(dx, dy) || 1;
      const qx = (ax + bx) / 2 - dy * off[e.kind], qy = (ay + by) / 2 + dx * off[e.kind];
      let ex = bx, ey = by;
      if (e.kind === 'link') { // stop at the target box edge
        const vx = bx - qx, vy = by - qy;
        const t = Math.min((b.w / 2 + 3) / (Math.abs(vx) || 1e-6), (b.h / 2 + 3) / (Math.abs(vy) || 1e-6));
        ex = bx - vx * t; ey = by - vy * t;
      }
      const hot = fs && (e.a === S.focus || e.b === S.focus);
      const faded = filtersOn() && !(passing.has(e.a) && passing.has(e.b));
      const w = e.kind === 'together' ? (2 + Math.min(8, e.w * 0.6)).toFixed(1) : null;
      out += '<path class="e e-' + e.kind + (hot ? ' hot' : '') + (faded ? ' faded' : '') + '" d="M' + ax.toFixed(1) + ' ' + ay.toFixed(1) + 'Q' + qx.toFixed(1) + ' ' + qy.toFixed(1) + ' ' + ex.toFixed(1) + ' ' + ey.toFixed(1) + '"' +
        (w ? ' style="stroke-width:' + w + 'px"' : '') + (e.kind === 'link' ? ' marker-end="url(#' + (hot ? 'arr-on' : 'arr') + ')"' : '') + '/>';
      void len;
    });
    svg.innerHTML = out;
  }
  function applyBoxClasses() {
    if (!world) return;
    const fs = focusSet();
    const matches = new Set(searchMatches().map((n) => n.id));
    const searching = !!S.search.trim();
    world.classList.toggle('focusing', !!fs);
    world.classList.toggle('searching', searching && matches.size > 0);
    world.classList.toggle('filtering', filtersOn());
    world.querySelectorAll('.box').forEach((el) => {
      const id = el.dataset.id; const n = byId.get(id);
      el.classList.toggle('out', !passes(n));
      el.classList.toggle('in', !!fs && fs.set.has(id));
      el.classList.toggle('ring1', !!fs && fs.ring1.has(id));
      el.classList.toggle('focus', S.focus === id);
      el.classList.toggle('match', matches.has(id));
      el.classList.toggle('spot', S.spot === id);
      el.setAttribute('aria-pressed', String(S.focus === id));
    });
  }

  /* camera */
  function viewTopPad() { return isPhone() ? 8 : 100; }
  function fitCam(rect, pad, maxK) {
    const W = canvas.clientWidth, H = canvas.clientHeight, top = viewTopPad(), bottom = isPhone() ? 70 : 24;
    const k = clamp(Math.min((W - 2 * pad) / rect.w, (H - top - bottom - 2 * pad) / rect.h), 0.04, maxK || 1.6);
    return { k, x: W / 2 - (rect.x + rect.w / 2) * k, y: top + (H - top - bottom) / 2 - (rect.y + rect.h / 2) * k };
  }
  function noteCam(id, k) {
    const p = layoutFor(curRepo()).pos[id]; if (!p) return S.cam;
    const W = canvas.clientWidth, H = canvas.clientHeight, top = viewTopPad();
    const kk = k || Math.max(S.cam.k, 0.95);
    return { k: kk, x: W / 2 - (p.x + p.w / 2) * kk, y: top + (H - top - (isPhone() ? 70 : 24)) / 2 - (p.y + p.h / 2) * kk };
  }
  function fitAllK() { return fitCam(layoutFor(curRepo()).bounds, 24).k; }
  function lod(k) { return k < 0.42 ? 'lod-dots' : k < 0.95 ? 'lod-title' : 'lod-read'; }
  let lastCrumbKey = '';
  function applyCamera(animate) {
    if (!world) return;
    const c = S.cam;
    world.style.transition = animate && !reduceMotion ? 'transform .5s cubic-bezier(.2,.75,.2,1)' : 'none';
    world.style.transform = 'translate(' + c.x.toFixed(1) + 'px,' + c.y.toFixed(1) + 'px) scale(' + c.k.toFixed(4) + ')';
    world.style.setProperty('--ik', (1 / c.k).toFixed(4));
    canvas.classList.remove('lod-dots', 'lod-title', 'lod-read');
    canvas.classList.add(lod(c.k));
    const z = document.getElementById('zoom-level'); if (z) z.textContent = Math.round(c.k * 100) + '%';
    const key = currentCluster() + '|' + S.focus;
    if (key !== lastCrumbKey) { lastCrumbKey = key; const cr = document.getElementById('map-crumbs'); if (cr) cr.outerHTML = crumbsHtml(); }
    placeLabels();
    const hint = document.getElementById('lod-hint'); if (hint) hint.hidden = lod(c.k) !== 'lod-dots';
  }
  function setCam(c, animate) { S.cam = c; applyCamera(animate); }
  function currentCluster() {
    if (!world || S.view !== 'boxes') return '';
    const W = canvas.clientWidth, H = canvas.clientHeight; const c = S.cam;
    if (c.k < fitAllK() * 1.35) return '';
    const wx = (W / 2 - c.x) / c.k, wy = (H / 2 - c.y) / c.k;
    const r = layoutFor(curRepo()).regions.find((r) => wx >= r.x && wx <= r.x + r.w && wy >= r.y && wy <= r.y + r.h);
    return r ? r.key : '';
  }
  function resolveCamTarget() {
    const t = S.camTarget; S.camTarget = null;
    if (!t || !world) return;
    const L = layoutFor(curRepo());
    if (t.type === 'fitAll') S.cam = fitCam(L.bounds, 24);
    else if (t.type === 'region') { const r = L.regions.find((x) => x.key === t.key); if (r) { S.cam = fitCam(r, 24, t.maxK || 1.25); if (t.minK && S.cam.k < t.minK) S.cam = { k: t.minK, x: 12 - r.x * t.minK, y: viewTopPad() + 36 - r.y * t.minK }; } }
    else if (t.type === 'note') S.cam = noteCam(t.id, t.k);
  }
  function zoomAt(px, py, f) {
    const c = S.cam; const k = clamp(c.k * f, 0.04, 2.4);
    setCam({ k, x: px - (px - c.x) * (k / c.k), y: py - (py - c.y) * (k / c.k) });
    if (S.view === 'boxes' && k < fitAllK() * 0.72 && f < 1 && !(S.scope === 'whole' && repoNotes(curRepo()).length <= 12)) goOverview();
  }

  /* ---------------------------------------------------------------- HUD: crumbs, strip, zoom, legend, focus bar */
  function crumbsHtml() {
    const parts = [];
    if (S.scope === 'whole') parts.push(S.drill ? '<button type="button" class="crumb" data-act="whole-root">' + ic('globe') + 'Whole brain</button>' : '<span class="crumb current">' + ic('globe') + 'Whole brain</span>');
    if (!isWholeOverview()) {
      const atRoot = S.view === 'overview';
      parts.push(atRoot && !S.focus ? '<span class="crumb current">' + esc(curRepo()) + '</span>' : '<button type="button" class="crumb" data-act="overview">' + esc(curRepo()) + '</button>');
      const cl = S.focus ? (byId.get(S.focus).type === 'hub' ? '' : CLUSTER_OF[byId.get(S.focus).type].key) : currentCluster();
      if (S.view === 'boxes' && cl) { const c = CLUSTERS.find((x) => x.key === cl); parts.push(S.focus ? '<button type="button" class="crumb" data-act="exit-focus">' + esc(c.label) + '</button>' : '<span class="crumb current">' + esc(c.label) + '</span>'); }
      else if (S.view === 'boxes' && !S.focus) parts.push('<span class="crumb current">All clusters</span>');
      if (S.focus) parts.push('<span class="crumb current focus-crumb" title="' + esc(byId.get(S.focus).title) + '">' + ic('target') + esc(byId.get(S.focus).title) + '</span>');
    }
    return '<nav class="crumbs" id="map-crumbs" aria-label="Map location">' + parts.join('<span class="crumb-sep" aria-hidden="true">' + ic('chevron-right') + '</span>') + '</nav>';
  }
  function renderHud() {
    const phone = isPhone();
    let h = '';
    if (S.dataset === 'ok') h += crumbsHtml();
    if (!phone && S.dataset !== 'error') h += '<div class="strip" id="health-strip" role="group" aria-label="Health summary">' + stripInner() + '</div>';
    if (!phone && filtersOn() && S.f.types.size + S.f.repos.size) h += '<div class="chip-row hud-filters">' + activeFilterChips().replace(/chip removable active[^"]*"/g, 'chip removable"') + '</div>';
    if (S.dataset === 'ok' && filtersOn()) {
      const all = isWholeOverview() ? scopeNotes() : repoNotes(curRepo()).filter((n) => n.type !== 'hub');
      h += '<div class="filter-line" id="filter-line" role="status"><strong>' + all.filter(passes).length + ' of ' + all.length + ' notes shown</strong><button type="button" class="link-btn" data-act="clear-filters">Clear filter</button></div>';
    }
    if (S.dataset === 'ok') {
      h += '<div class="zoomctl" role="group" aria-label="Zoom"><button type="button" class="icon-btn" id="zoom-out" data-act="zoom-out" aria-label="Zoom out">' + ic('minus') + '</button>' +
        '<span class="zoom-level" id="zoom-level">' + (S.view === 'boxes' ? Math.round(S.cam.k * 100) + '%' : 'Clusters') + '</span>' +
        '<button type="button" class="icon-btn" id="zoom-in" data-act="zoom-in" aria-label="Zoom in"' + (isWholeOverview() ? ' disabled title="Tap a repo to zoom in"' : '') + '>' + ic('plus') + '</button>' +
        '<button type="button" class="icon-btn" id="fit-screen" data-act="fit" aria-label="Fit to screen" title="Fit to screen (F)">' + ic('maximize') + '</button></div>';
      h += '<button type="button" class="btn outline small legend-btn" id="legend-btn" data-act="legend" aria-expanded="' + S.legend + '">' + ic('info') + 'Legend</button>';
      if (S.legend) h += legendHtml();
    }
    if (S.view === 'boxes' && S.dataset === 'ok') {
      const n = repoNotes(curRepo()).length;
      h += '<div class="lod-hint" id="lod-hint"' + (lod(S.cam.k) === 'lod-dots' ? '' : ' hidden') + '>' + n + ' notes · zoom in to read titles</div>';
    }
    if (S.focus && S.view === 'boxes' && !(phone && S.page)) {
      const n = byId.get(S.focus);
      const fs = focusSet();
      h += '<div class="focusbar" id="focus-bar" role="group" aria-label="Focus mode">' +
        '<span class="fb-title"><span class="tdot t-' + n.type + '"></span>' + esc(n.title) + '</span>' +
        '<span class="muted small fb-count">' + (fs.set.size - 1) + ' neighbours</span>' +
        '<div class="seg" role="radiogroup" aria-label="Hops"><button type="button" role="radio" aria-checked="' + (S.hops === 1) + '" data-act="hops" data-n="1">1 hop</button><button type="button" role="radio" aria-checked="' + (S.hops === 2) + '" data-act="hops" data-n="2">2 hops</button></div>' +
        '<button type="button" class="btn primary small" data-act="open-page" data-id="' + esc(n.id) + '" id="open-note">' + ic('file-text') + 'Open note</button>' +
        '<button type="button" class="icon-btn" data-act="exit-focus" aria-label="Exit focus (Esc)">' + ic('x') + '</button></div>';
    }
    if (S.dataset === 'loading') h += '<div class="state-card" role="status" aria-live="polite" aria-busy="true"><span class="spinner" aria-hidden="true"></span>Loading the brain map for ' + esc(curRepo()) + '…</div>';
    if (S.dataset === 'error') {
      const e = D.errorPayload;
      h += '<div class="state-card error card" role="alert" id="map-error"><div class="err-head">' + ic('alert-triangle') + '<strong>Could not load the brain map</strong></div><p>' + esc(e.detail) + '</p><code class="mono small">' + e.status + ' ' + esc(e.error) + ' · ' + esc(e.request_id) + '</code><div class="row"><button type="button" class="btn primary" data-act="retry">' + ic('refresh-cw') + 'Retry</button><button type="button" class="btn outline" data-act="noop-tab" data-label="Note list">Open the note list</button></div></div>';
    }
    hud.innerHTML = h;
  }
  function legendHtml() {
    return '<div class="legend card" id="legend" role="dialog" aria-label="Legend">' +
      '<div class="lg-sec"><h3>Colour = type</h3>' + CLUSTERS.map((c) => '<span class="lg-item"><span class="tdot t-' + c.type + '"></span>' + c.label + '</span>').join('') + '</div>' +
      '<div class="lg-sec"><h3>Size = how much agents use it</h3><span class="lg-item"><span class="lg-size s1"></span><span class="lg-size s2"></span><span class="lg-size s3"></span>opened + cited</span></div>' +
      '<div class="lg-sec"><h3>Health</h3>' +
      '<span class="lg-item"><span class="lg-box h-never"></span>Faded: never opened</span>' +
      '<span class="lg-item"><i class="hd hd-stale"></i>Round amber dot: stale or queued for re-check</span>' +
      '<span class="lg-item"><i class="hd hd-broken"></i>Red diamond: broken link</span>' +
      '<span class="lg-item"><span class="lg-box h-pending"></span>Dashed: pending in the diff</span>' +
      '<span class="lg-item"><span class="new-badge">New</span>Changed in the last 7 days</span></div>' +
      '<div class="lg-sec"><h3>Edges</h3>' + EDGE_KINDS.map(([k, l]) => '<span class="lg-item"><svg class="line-sample ls-' + k + '" viewBox="0 0 28 8" width="28" height="8" aria-hidden="true"><path d="M1 4H27"/></svg>' + l + '</span>').join('') + '</div>' +
      '<div class="lg-foot muted small">Box positions are saved in this browser, per repo. <button type="button" class="link-btn" data-act="reset-layout">Reset layout</button></div></div>';
  }

  /* ---------------------------------------------------------------- note page / sheet / ask */
  function md(src) {
    const body = src.replace(/^---[\s\S]*?---\n/, '');
    const inline = (t) => esc(t).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\[\[([^\]]+)\]\]/g, '<button type="button" class="wikilink" data-act="wikilink" data-ref="$1">$1</button>');
    const out = []; let list = false, code = false, buf = [];
    body.split('\n').forEach((line) => {
      if (line.startsWith('```')) { if (code) { out.push('<pre><code>' + esc(buf.join('\n')) + '</code></pre>'); buf = []; } code = !code; return; }
      if (code) { buf.push(line); return; }
      if (/^- /.test(line)) { if (!list) { out.push('<ul>'); list = true; } out.push('<li>' + inline(line.slice(2)) + '</li>'); return; }
      if (list) { out.push('</ul>'); list = false; }
      const m = line.match(/^(#{1,3}) (.*)/);
      if (m) out.push('<h' + (m[1].length + 2) + '>' + inline(m[2]) + '</h' + (m[1].length + 2) + '>');
      else if (line.trim()) out.push('<p>' + inline(line) + '</p>');
    });
    if (list) out.push('</ul>');
    return out.join('');
  }
  function defaultBody(n) {
    return '# ' + n.title + '\n\n' + n.summary + '\n\n' + (n.why ? '## Why\n' + n.why + '\n\n' : '') + (n.evidence.length ? '## Evidence\n' + n.evidence.map((e) => '- ' + e).join('\n') + '\n\n' : '') +
      (n.links.length ? '## See also\n' + n.links.map((l) => '- [[' + l.split('/').pop() + ']]').join('\n') : '');
  }
  function healthBadges(n) {
    const b = [];
    if (n.h.stale) b.push('<span class="hbadge warn">' + healthMark('stale') + (n.recheck_pending ? 'Queued for re-check' : 'Stale · verified ' + daysAgo(n.verified) + ' days ago') + '</span>');
    if (n.h.pending) b.push('<span class="hbadge pend">' + healthMark('pending') + 'Pending: ' + n.pending + ' in the diff</span>');
    if (n.h.broken) b.push('<span class="hbadge bad">' + healthMark('broken') + n.broken.length + ' broken link</span>');
    if (n.h.never) b.push('<span class="hbadge">' + healthMark('never') + 'Never opened</span>');
    if (n.h.new) b.push('<span class="hbadge new"><span class="new-badge">New</span>Changed ' + fmtWhen(n.updated) + '</span>');
    if (!b.length) b.push('<span class="hbadge ok">' + ic('check') + 'Healthy</span>');
    return b.join('');
  }
  function noteRef(id, extra) {
    const n = byId.get(id);
    if (!n) return '<span class="nref broken">' + esc(id) + '</span>';
    return '<button type="button" class="nref" data-act="goto-note" data-id="' + esc(id) + '"><span class="tdot t-' + n.type + '"></span><span class="nref-title">' + esc(n.title) + '</span>' + (extra ? '<span class="muted small">' + extra + '</span>' : '') + ic('chevron-right') + '</button>';
  }
  function tabOverview(n) {
    const first = n.history[n.history.length - 1];
    const fact = (k, v) => '<div class="fact"><dt>' + k + '</dt><dd>' + v + '</dd></div>';
    let h = '<p class="lede">' + (n.summary ? esc(n.summary) : '<span class="muted">No summary yet.</span>') + '</p>';
    h += '<div class="why-grid"><div class="card soft"><h4>Why it was added</h4><p>' + (n.why ? esc(n.why) : '<span class="muted">The librarian gave no reason.</span>') + '</p>' + (n.trigger ? '<span class="pill">trigger: ' + esc(n.trigger) + '</span>' : '') + '</div>' +
      '<div class="card soft"><h4>What it solves</h4><p>' + (n.solves ? esc(n.solves) : '<span class="muted">Not stated.</span>') + '</p>' + (n.runs ? '<span class="pill">reported by ' + n.runs + ' run' + (n.runs > 1 ? 's' : '') + '</span>' : '') + '</div></div>';
    h += '<dl class="facts">' + fact('Added', fmtDate(first && first.date)) + fact('Updated', fmtDate(n.updated)) +
      fact('Verified', n.verified ? fmtDate(n.verified) + (n.stale ? ' <span class="warn-text">(' + daysAgo(n.verified) + ' days)</span>' : '') : '<span class="muted">never</span>') +
      fact('Last confirmed', n.last_confirmed ? fmtDate(n.last_confirmed) + (n.confirmed_commit ? ' · <code>' + esc(n.confirmed_commit) + '</code>' : '') : '<span class="muted">—</span>') +
      fact('Kind', n.kind ? esc(n.kind) : '<span class="muted">unclassified</span>') + fact('Visible to', n.team ? 'Team' : 'Only you') +
      fact('Last used', fmtWhen(n.last_used)) + fact('Repos', n.repos.map(esc).join(', ')) + '</dl>';
    h += '<section class="sec" id="sources"><h4>Sources <span class="muted">· raw runs</span></h4><div class="chips">' + n.sources.map((s) => '<button type="button" class="chip mono" data-act="toast" data-msg="Opening raw/' + esc(s) + '.md">' + ic('file-text') + esc(s) + '</button>').join('') + '</div></section>';
    if (n.evidence.length) h += '<section class="sec"><h4>Evidence</h4><ul class="evidence">' + n.evidence.map((e) => '<li class="mono">' + esc(e) + '</li>').join('') + '</ul></section>';
    h += '<section class="sec"><h4>Code paths cited</h4>' + (n.paths.length ? '<ul class="paths">' + n.paths.map((p) => '<li class="mono">' + ic('file-text') + esc(p) + '</li>').join('') + '</ul>' : '<p class="muted small">This note cites no code paths.</p>') + '</section>';
    h += '<section class="sec"><h4>Note text</h4><div class="note-preview prose">' + md((n.body_md || defaultBody(n)).split('\n').slice(0, 14).join('\n')) + '</div><button type="button" class="btn outline small" data-act="full-text">' + ic('file-text') + 'Read the full note</button></section>';
    return h;
  }
  function tabUsage(n) {
    const tile = (k, v, sub) => '<div class="tile"><span class="tile-k">' + k + '</span><span class="tile-v">' + v + '</span><span class="muted small">' + sub + '</span></div>';
    let h = '<div class="tiles">' + tile('Shown', n.shown, 'in briefings') + tile('Opened', n.opened, 'read in full') + tile('Cited', n.cited, 'in a step result') + tile('Inlined', n.inlined, 'pasted in a prompt') + '</div>';
    h += '<p class="muted small">Last used ' + fmtWhen(n.last_used) + (n.last_used ? ' (' + fmtDate(n.last_used) + ')' : '') + ' · from the steps’ brain.json</p>';
    if (!n.uses.length) return h + '<div class="empty-mini block"><strong>No agent has opened this note yet</strong><span>It was shown ' + n.shown + ' times in briefings. If it stays unopened it may need a clearer title.</span></div>';
    h += '<div class="table-wrap"><table class="uses"><thead><tr><th>Ticket</th><th>Run · step</th><th>Agent</th><th>How</th><th>When</th></tr></thead><tbody>' +
      n.uses.map((u) => '<tr><td><button type="button" class="link-btn" data-act="toast" data-msg="Opening ticket ' + esc(u.ticket) + '">' + esc(u.ticket) + '</button></td><td class="mono">' + esc(u.run) + ' · ' + esc(u.step) + '</td><td>' + esc(u.role) + '</td><td><span class="pill how-' + u.how + '">' + u.how + '</span></td><td>' + fmtWhen(u.at) + '</td></tr>').join('') + '</tbody></table></div>';
    return h;
  }
  function diffHtml(d) {
    return '<pre class="diff">' + d.split('\n').map((l) => '<span class="' + (l.startsWith('@@') ? 'dh' : l.startsWith('+') ? 'da' : l.startsWith('-') ? 'dd' : '') + '">' + esc(l) + '</span>').join('\n') + '</pre>';
  }
  function tabHistory(n) {
    let h = '<section class="sec"><h4>Re-check results</h4>';
    h += n.rechecks.length ? '<ul class="rechecks">' + n.rechecks.map((r) => '<li><span class="pill rc-' + r.result + '">' + r.result + '</span><span>' + fmtDate(r.date) + ' · <code>' + esc(r.commit) + '</code></span><span class="muted small">' + esc(r.note) + '</span></li>').join('') + '</ul>' : '<p class="muted small">Never re-checked.</p>';
    h += '</section><section class="sec"><h4>Versions <span class="muted">· git</span></h4><ol class="timeline">' +
      n.history.map((v, i) => '<li><div class="tl-head">' + ic('git-commit') + '<code>' + esc(v.commit) + '</code><span>' + fmtDate(v.date) + '</span></div><p>' + esc(v.msg) + '</p><details' + (i === 0 ? ' open' : '') + '><summary>Diff</summary>' + diffHtml(v.diff) + '</details></li>').join('') + '</ol></section>';
    h += '<section class="sec"><h4>log.md</h4><ul class="log mono">' + n.log.map((l) => '<li>' + esc(l) + '</li>').join('') + '</ul></section>';
    return h;
  }
  function tabLinks(n) {
    const inbound = D.notes.filter((m) => m.links.includes(n.id));
    const rel = relationsOf(n.id);
    const list = (arr, fn) => (arr.length ? '<div class="nrefs">' + arr.map(fn).join('') + '</div>' : '<p class="muted small">None.</p>');
    let h = '<section class="sec"><h4>' + ic('link') + 'Links out <span class="muted">' + n.links.length + '</span></h4>' + list(n.links, (id) => noteRef(id)) + '</section>';
    h += '<section class="sec"><h4>Links in <span class="muted">' + inbound.length + '</span></h4>' + list(inbound, (m) => noteRef(m.id)) + '</section>';
    if (n.broken.length || n.ambiguous.length) h += '<section class="sec"><h4 class="bad-text">Broken or ambiguous</h4><ul class="paths">' + n.broken.map((b) => '<li class="mono">' + healthMark('broken') + esc(b) + ' <span class="muted small">no such note</span></li>').join('') + n.ambiguous.map((b) => '<li class="mono">' + esc(b) + ' <span class="muted small">matches 2 notes</span></li>').join('') + '</ul></section>';
    h += '<section class="sec"><h4><svg class="line-sample ls-together" viewBox="0 0 28 8" width="28" height="8" aria-hidden="true"><path d="M1 4H27"/></svg>Used together</h4>' + list(rel.together.sort((a, b) => b.w - a.w), (r) => noteRef(r.id, r.w + '× together')) + '</section>';
    h += '<section class="sec"><h4><svg class="line-sample ls-source" viewBox="0 0 28 8" width="28" height="8" aria-hidden="true"><path d="M1 4H27"/></svg>Same source run</h4>' + list(rel.source, (r) => noteRef(r.id, esc(r.label))) + '</section>';
    h += '<section class="sec"><h4><svg class="line-sample ls-paths" viewBox="0 0 28 8" width="28" height="8" aria-hidden="true"><path d="M1 4H27"/></svg>Same code paths</h4>' + list(rel.paths, (r) => noteRef(r.id, esc(r.label))) + '</section>';
    return h;
  }
  function pageInner(phone) {
    const p = S.page;
    if (p.mode === 'loading') {
      return '<div class="page-pad" role="status" aria-label="Loading note"><div class="skel w40"></div><div class="skel h28 w80"></div><div class="skel w60"></div><div class="skel-row"><div class="skel h20 w20"></div><div class="skel h20 w20"></div><div class="skel h20 w20"></div></div><div class="skel h90"></div><div class="skel w90"></div><div class="skel w70"></div></div>';
    }
    if (p.mode === 'notfound') {
      return '<div class="page-pad"><div class="empty-big" id="note-not-found">' + ic('file-text', 'big') + '<h2>This note is not in the vault anymore</h2><p class="mono small">' + esc(p.id) + '</p><p>It may have been retired or renamed in a recent merge of the pending diff. The link that brought you here is out of date.</p>' +
        '<div class="row"><button type="button" class="btn primary" data-act="close-page">Back to the map</button><button type="button" class="btn outline" data-act="search-for" data-q="vite">Search for similar notes</button></div></div></div>';
    }
    const n = byId.get(p.id);
    const cl = n.type === 'hub' ? 'Hub' : CLUSTER_OF[n.type].label;
    const queued = S.rechecked.has(n.id);
    const actions = '<a class="btn outline small" href="' + esc(n.obsidian_url) + '" data-act="obsidian" id="open-obsidian">' + ic('external-link') + 'Open in Obsidian</a>' +
      '<button type="button" class="btn outline small" data-act="sources" id="open-sources">' + ic('folder') + 'Sources (' + n.sources.length + ')</button>' +
      '<button type="button" class="btn outline small" data-act="recheck" id="recheck-now"' + (queued ? ' disabled' : '') + '>' + ic(queued ? 'check' : 'refresh-cw') + (queued ? 'Re-check queued' : 'Re-check now') + '</button>' +
      '<button type="button" class="btn primary small" data-act="ask" id="ask-btn" aria-pressed="' + !!S.ask + '">' + ic('sparkles') + 'Ask about this note</button>';
    const tabs = [['overview', 'Overview'], ['usage', 'Usage'], ['history', 'History'], ['links', 'Links']];
    let h = '<div class="note-head"><div class="note-kicker"><span class="type-pill t-' + n.type + '"><span class="tdot t-' + n.type + '"></span>' + esc(TYPE_LABEL[n.type]) + (n.kind ? ' · ' + esc(n.kind) : '') + '</span><span class="muted small">' + esc(n._repo) + ' › ' + esc(cl) + '</span></div>' +
      '<h2 class="note-title" id="note-title">' + esc(n.title) + '</h2><p class="note-path mono">' + esc(n.path) + '</p><div class="hbadges">' + healthBadges(n) + '</div>' +
      '<div class="page-actions' + (phone ? ' scroll-x' : '') + '">' + actions + '</div></div>';
    if (queued) h += '<div class="banner info" role="status" id="recheck-banner">' + ic('clock') + '<div><strong>Re-check queued</strong> · 2nd in the librarian queue. It checks the note against <code>main</code> and the result (confirmed, rewrite or retire) lands in History. A rewrite goes to the pending diff.</div></div>';
    else if (n.recheck_pending) h += '<div class="banner warn" role="status">' + ic('clock') + '<div><strong>Queued for re-check</strong> · a merge touched the code this note cites. Re-check now to run it sooner.</div></div>';
    if (n.pending) h += '<div class="banner pend">' + healthMark('pending') + '<div><strong>Pending in the diff</strong> · this note is ' + n.pending + ' by the librarian and waits for approval. <button type="button" class="link-btn" data-act="noop-tab" data-label="Pending diff">Review in the pending diff</button></div></div>';
    if (p.full) {
      h += '<div class="full-head"><button type="button" class="btn ghost small" data-act="full-text-close">' + ic('arrow-left') + 'Back to Overview</button><span class="muted small">Rendered from ' + esc(n.path) + '</span></div><article class="prose full-text" id="full-note-text">' + md(n.body_md || defaultBody(n)) + '</article>';
    } else {
      h += '<div class="tabs-row" role="tablist" aria-label="Note sections">' + tabs.map(([k, l]) => '<button type="button" role="tab" id="tab-' + k + '" aria-selected="' + (p.tab === k) + '" aria-controls="tabpanel" data-act="tab" data-tab="' + k + '">' + l + (k === 'usage' ? ' <span class="count">' + (n.opened + n.cited) + '</span>' : k === 'links' ? ' <span class="count">' + (n.links.length + n.backlinks) + '</span>' : '') + '</button>').join('') + '</div>';
      h += '<div class="tabpanel" id="tabpanel" role="tabpanel" aria-labelledby="tab-' + p.tab + '">' + ({ overview: tabOverview, usage: tabUsage, history: tabHistory, links: tabLinks }[p.tab])(n) + '</div>';
    }
    return '<div class="page-pad">' + h + '</div>';
  }
  function chatFor(id) {
    if (!S.chat[id]) S.chat[id] = [];
    return S.chat[id];
  }
  function askHtml(phone) {
    const n = byId.get(S.page.id);
    const msgs = chatFor(n.id);
    const total = msgs.reduce((a, m) => a + (m.cost_usd || 0), 0);
    let log = '';
    if (!msgs.length) {
      log = '<div class="ask-empty"><span class="ask-orb">' + ic('sparkles') + '</span><h3>Ask about “' + esc(n.title.length > 60 ? n.title.slice(0, 58) + '…' : n.title) + '”</h3><p class="muted small">The agent has the note, its ' + n.sources.length + ' source run' + (n.sources.length > 1 ? 's' : '') + ', its usage and the ' + n.paths.length + ' code file' + (n.paths.length === 1 ? '' : 's') + ' it cites. It reads only; a fix it proposes goes to the pending diff.</p>' +
        '<div class="suggest">' + ['Is this still true on main?', 'Which runs relied on it?', 'What code does it cite, and has it changed?'].map((q) => '<button type="button" class="chip" data-act="ask-suggest" data-q="' + esc(q) + '">' + esc(q) + '</button>').join('') + '</div></div>';
    } else {
      log = msgs.map((m, i) => {
        if (m.role === 'user') return '<div class="msg user"><div class="bubble-msg">' + esc(m.content) + '</div></div>';
        if (m.typing) return '<div class="msg bot" aria-busy="true"><div class="bubble-msg typing"><span class="dots"><i></i><i></i><i></i></span><span class="muted small">Reading the note, ' + esc(n.paths[0] || 'its sources') + ' and the step logs…</span></div></div>';
        if (m.error) return '<div class="msg bot"><div class="bubble-msg err" role="alert">' + ic('alert-triangle') + '<div>' + esc(m.content) + '<div class="row"><button type="button" class="btn small outline" data-act="ask-retry" data-i="' + i + '">' + ic('refresh-cw') + 'Retry</button></div></div></div></div>';
        let b = '<div class="msg bot"><div class="bubble-msg prose">' + md(m.content) + '</div>';
        if (m.proposal) {
          const sent = S.sent.has(n.id);
          b += '<div class="proposal card" id="propose-fix"><div class="pr-head">' + ic('sparkles') + '<strong>Proposed fix</strong><span class="muted small">for this note</span></div><p>' + esc(m.proposal.title) + '</p>' + diffHtml(m.proposal.diff) +
            '<div class="row">' + (sent ? '<span class="pill ok">' + ic('check') + 'Sent to the pending diff · waits for approval</span>' : '<button type="button" class="btn primary small" data-act="propose" id="propose-btn">Propose fix → pending diff</button><button type="button" class="btn ghost small" data-act="toast" data-msg="Proposal dismissed">Dismiss</button>') + '</div></div>';
        }
        b += '<div class="msg-meta">' + ic('sparkles') + 'Answer cost ' + money(m.cost_usd) + '</div></div>';
        return b;
      }).join('');
    }
    const busy = msgs.some((m) => m.typing);
    return '<aside class="ask" id="ask-panel" aria-label="Ask about this note"><header class="ask-head"><div><strong>' + ic('sparkles') + 'Ask about this note</strong><span class="muted small">Read-only · chats are kept with this note</span></div>' +
      '<button type="button" class="icon-btn" data-act="close-ask" aria-label="Close Ask">' + ic(phone ? 'arrow-left' : 'x') + '</button></header>' +
      '<div class="ask-log" id="ask-log" aria-live="polite">' + log + '</div>' +
      '<form class="ask-form" id="ask-form"><label class="sr-only" for="ask-input">Your question</label><textarea id="ask-input" class="input" rows="2" placeholder="Ask about this note…"' + (busy ? ' disabled' : '') + '></textarea>' +
      '<button type="submit" class="btn primary icon-only" aria-label="Send"' + (busy ? ' disabled' : '') + '>' + ic('send') + '</button></form>' +
      '<p class="ask-foot muted small">' + (msgs.length ? 'This chat so far: ' + money(total) : 'Each answer shows its cost') + '</p></aside>';
  }
  function renderOverlay() {
    const phone = isPhone();
    if (!S.page) { overlay.innerHTML = ''; return; }
    if (phone) {
      overlay.innerHTML = '<div class="scrim" data-act="close-page"></div><section class="sheet' + (S.sheetFull || S.ask ? ' full' : '') + '" id="note-sheet" role="dialog" aria-modal="true" aria-labelledby="note-title">' +
        '<div class="sheet-bar"><button type="button" class="handle" data-act="sheet-toggle" aria-label="' + (S.sheetFull ? 'Collapse' : 'Expand') + ' the note"><span></span></button><button type="button" class="icon-btn" data-act="close-page" aria-label="Close note">' + ic('x') + '</button></div>' +
        (S.ask ? askHtml(true) : '<div class="sheet-body">' + pageInner(true) + '</div>') + '</section>';
    } else {
      const n = byId.get(S.page.id);
      const crumbs = '<span>' + esc(curRepo() || (n && n._repo)) + '</span>' + (n ? ic('chevron-right') + '<span>' + esc(n.type === 'hub' ? 'Hub' : CLUSTER_OF[n.type].label) + '</span>' : '');
      overlay.innerHTML = '<section class="page' + (S.ask ? ' with-ask' : '') + '" id="note-page" role="dialog" aria-labelledby="note-title">' +
        '<header class="page-top"><button type="button" class="btn ghost small" data-act="close-page" id="back-to-map">' + ic('arrow-left') + 'Back to map</button><nav class="page-crumbs muted small" aria-label="Note location">' + crumbs + '</nav><span class="muted small kbd-hint">Esc to close</span></header>' +
        '<div class="page-grid"><div class="page-main" id="page-main">' + pageInner(false) + '</div>' + (S.ask ? askHtml(false) : '') + '</div></section>';
    }
    const log = document.getElementById('ask-log'); if (log) log.scrollTop = log.scrollHeight;
  }

  /* ---------------------------------------------------------------- render */
  function render() {
    const phone = isPhone();
    document.documentElement.classList.toggle('force-phone', S.forcePhone);
    app.classList.toggle('phone', phone);
    app.dataset.screen = S.mark.screen; app.dataset.state = S.mark.state;
    const ae = document.activeElement; const aeId = ae && ae.id; const sel = ae && 'selectionStart' in ae ? [ae.selectionStart, ae.selectionEnd] : null;
    header.innerHTML = phone ? headerPhone() : headerDesktop();
    // canvas
    const key = [S.dataset, S.scope, curRepo(), S.view, phone].join('|');
    if (key !== canvasKey || S.view === 'overview') {
      canvasKey = key;
      if (S.dataset === 'loading') canvas.innerHTML = '<div class="overview loading" aria-hidden="true">' + [0, 1, 2, 3, 4, 5].map((i) => '<span class="skel-bubble b' + i + '"></span>').join('') + '</div>';
      else if (S.dataset === 'error') canvas.innerHTML = '<div class="overview"></div>';
      else if (S.view === 'overview') renderOverview();
      else renderWorld();
      if (S.view !== 'boxes') world = null;
    }
    canvas.classList.toggle('is-boxes', !!world);
    if (world) { resolveCamTarget(); renderEdges(); applyBoxClasses(); }
    renderHud();
    lastCrumbKey = '';
    if (world) applyCamera(false);
    renderOverlay();
    if (aeId) { const el = document.getElementById(aeId); if (el && el !== document.activeElement) { el.focus(); if (sel && 'setSelectionRange' in el) try { el.setSelectionRange(sel[0], sel[1]); } catch (e) { /* ignore */ } } }
  }

  /* ---------------------------------------------------------------- actions */
  function goOverview() { S.view = 'overview'; S.focus = null; render(); }
  function zoomIntoCluster(key) {
    S.view = 'boxes'; S.focus = null; S.camTarget = { type: 'fitAll' };
    render();
    const r = layoutFor(curRepo()).regions.find((x) => x.key === key);
    requestAnimationFrame(() => requestAnimationFrame(() => { setCam(fitCam(r, 24, 1.15), true); }));
  }
  function enterBoxes() { S.view = 'boxes'; S.camTarget = { type: 'fitAll' }; render(); }
  function select(id) {
    if (S.focus === id) { openPage(id); return; }
    S.focus = id; S.spot = null;
    render();
    setCam(noteCam(id, Math.max(S.cam.k, 0.7)), true);
    if (isPhone()) openPage(id);
  }
  function openPage(id, tab) {
    S.page = { id, tab: tab || 'overview', full: false, mode: byId.has(id) ? null : 'notfound' };
    S.ask = null; S.sheetFull = false;
    if (S.view === 'boxes' && byId.has(id)) S.focus = id;
    render();
    const t = document.getElementById(isPhone() ? 'note-sheet' : 'back-to-map'); if (t) t.focus({ preventScroll: true });
  }
  function closePage() { S.page = null; S.ask = null; render(); const b = document.getElementById('box-' + slugId(S.focus || '')); if (b) b.focus({ preventScroll: true }); }
  function flyToNote(id) {
    const n = byId.get(id); if (!n) return;
    if (S.scope === 'whole' && !n.repos.includes(S.drill || '')) { S.drill = n._repo; }
    if (S.scope === 'repo' && !n.repos.includes(S.repo)) S.repo = n._repo;
    S.view = 'boxes'; S.searchOpen = false; S.page = null;
    if (!world) { S.camTarget = { type: 'note', id, k: 1 }; render(); } else { render(); setCam(noteCam(id, 1), true); }
    S.spot = id; applyBoxClasses();
  }
  function askSend(q) {
    const id = S.page.id; const msgs = chatFor(id);
    msgs.push({ role: 'user', content: q }, { role: 'assistant', typing: true });
    render();
    setTimeout(() => {
      const i = msgs.findIndex((m) => m.typing); if (i < 0) return;
      const n = byId.get(id); const c = D.chats[id];
      msgs[i] = { role: 'assistant', content: c && /still true/i.test(q) ? c.answer : 'Based on the note, its ' + n.sources.length + ' source run(s) and the cited code (' + (n.paths.join(', ') || 'none') + '): ' + n.summary + '\n\nIt was opened ' + n.opened + ' times and cited ' + n.cited + ' times; the last use was ' + fmtWhen(n.last_used) + '.', cost_usd: 0.02 + (q.length % 4) / 100 };
      if (S.page && S.page.id === id) render();
    }, 1400);
  }

  const handlers = {
    'noop-tab': (el) => toast(el.dataset.label + ' is outside this demo'),
    toast: (el) => toast(el.dataset.msg),
    whole: () => { S.scope = S.scope === 'whole' ? 'repo' : 'whole'; S.drill = null; S.view = 'overview'; S.focus = null; S.f.repos.clear(); render(); },
    'whole-root': () => { S.drill = null; S.view = 'overview'; S.focus = null; render(); },
    'whole-search': () => { S.scope = 'whole'; S.drill = null; S.view = 'overview'; render(); },
    overview: () => goOverview(),
    'zoom-cluster': (el) => zoomIntoCluster(el.dataset.key),
    drill: (el) => { S.drill = el.dataset.key; S.focus = null; if (repoNotes(S.drill).length <= 12) enterBoxes(); else { S.view = 'overview'; render(); } },
    'open-hub': () => { const hub = repoNotes(curRepo()).find((n) => n.type === 'hub'); S.view = 'boxes'; S.focus = hub.id; S.camTarget = { type: 'note', id: hub.id, k: 0.8 }; render(); },
    'fly-region': (el) => { const r = layoutFor(curRepo()).regions.find((x) => x.key === el.dataset.key); S.focus = null; render(); setCam(fitCam(r, 24, 1.15), true); },
    'zoom-in': () => { if (S.view === 'overview') { if (!isWholeOverview()) enterBoxes(); return; } zoomAt(canvas.clientWidth / 2, canvas.clientHeight / 2, 1.3); },
    'zoom-out': () => { if (S.view === 'overview') return; zoomAt(canvas.clientWidth / 2, canvas.clientHeight / 2, 1 / 1.3); },
    fit: () => { if (S.view === 'boxes') setCam(fitCam(layoutFor(curRepo()).bounds, 24), true); else render(); },
    legend: () => { S.legend = !S.legend; renderHud(); applyCamera(false); },
    'reset-layout': () => { try { localStorage.removeItem(posKey(curRepo())); } catch (e) { /* ignore */ } layoutCache.delete(curRepo()); canvasKey = ''; render(); toast('Layout reset to auto'); },
    edge: (el) => { const k = el.dataset.kind; if (k === 'link') { toast('[[links]] are always drawn'); return; } S.edges[k] = !S.edges[k]; render(); },
    menu: (el) => { S.menu = S.menu === el.dataset.menu ? null : el.dataset.menu; render(); },
    'close-menu': () => { S.menu = null; render(); },
    health: (el) => { const k = el.dataset.key; if (S.f.health.has(k)) S.f.health.delete(k); else S.f.health.add(k); if (S.view === 'overview' && !isWholeOverview()) { S.view = 'boxes'; S.camTarget = { type: 'fitAll' }; } render(); },
    unfilter: (el) => { S.f[el.dataset.group].delete(el.dataset.key); render(); },
    'clear-filters': () => { S.f.types.clear(); S.f.health.clear(); S.f.repos.clear(); render(); },
    'fly-note': (el) => flyToNote(el.dataset.id),
    'exit-focus': () => { S.focus = null; render(); },
    hops: (el) => { S.hops = +el.dataset.n; render(); },
    'open-page': (el) => openPage(el.dataset.id),
    'goto-note': (el) => { const id = el.dataset.id; const n = byId.get(id); if (n && n._repo !== curRepo() && !n.repos.includes(curRepo())) { if (S.scope === 'repo') S.repo = n._repo; else S.drill = n._repo; } S.view = 'boxes'; S.focus = id; S.camTarget = { type: 'note', id, k: 0.9 }; openPage(id); },
    wikilink: (el) => { const ref = el.dataset.ref; const n = D.notes.find((m) => m.id.endsWith('/' + ref)); if (n) handlers['goto-note']({ dataset: { id: n.id } }); else toast('[[' + ref + ']] is a broken link'); },
    'close-page': () => closePage(),
    tab: (el) => { S.page.tab = el.dataset.tab; S.page.full = false; renderOverlay(); const t = document.getElementById('tab-' + el.dataset.tab); if (t) t.focus(); },
    'full-text': () => { S.page.full = true; renderOverlay(); },
    'full-text-close': () => { S.page.full = false; renderOverlay(); },
    obsidian: () => toast('Opening in Obsidian…'),
    sources: () => { S.page.tab = 'overview'; S.page.full = false; renderOverlay(); const s = document.getElementById('sources'); if (s) s.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'center' }); },
    recheck: () => { S.rechecked.add(S.page.id); renderOverlay(); toast('Re-check queued'); },
    ask: () => { S.ask = S.ask ? null : { open: true }; renderOverlay(); const i = document.getElementById('ask-input'); if (i) i.focus(); },
    'close-ask': () => { S.ask = null; renderOverlay(); },
    'ask-suggest': (el) => askSend(el.dataset.q),
    'ask-retry': (el) => { const msgs = chatFor(S.page.id); msgs.splice(+el.dataset.i, 1); const lastQ = [...msgs].reverse().find((m) => m.role === 'user'); msgs.splice(msgs.lastIndexOf(lastQ), 1); askSend(lastQ ? lastQ.content : 'Is this still true on main?'); },
    propose: () => { S.sent.add(S.page.id); renderOverlay(); toast('Sent to the pending diff: it waits for approval'); },
    'sheet-toggle': () => { S.sheetFull = !S.sheetFull; renderOverlay(); },
    'phone-search': () => { S.phoneSearch = true; S.menu = null; render(); const i = document.getElementById('map-search'); if (i) i.focus(); },
    'phone-search-close': () => { S.phoneSearch = false; S.search = ''; S.searchOpen = false; render(); },
    'search-for': (el) => { S.page = null; S.search = el.dataset.q; S.searchOpen = true; if (isPhone()) S.phoneSearch = true; render(); },
    retry: () => { S.dataset = 'loading'; render(); setTimeout(() => { S.dataset = 'ok'; canvasKey = ''; render(); }, 900); },
  };

  document.addEventListener('click', (e) => {
    const el = e.target.closest('[data-act]');
    if (S.menu && !e.target.closest('.popover, .phone-menu, [data-menu]')) { S.menu = null; if (!el) { render(); return; } }
    if (S.searchOpen && !e.target.closest('.search-wrap')) { S.searchOpen = false; if (!el) { render(); return; } }
    if (!el || el.closest('[data-mifal-scaffold]')) return;
    const act = el.dataset.act;
    if (act === 'filter' || el.tagName === 'INPUT') return;
    if (el.tagName === 'A') e.preventDefault();
    if (handlers[act]) handlers[act](el, e);
  });
  document.addEventListener('change', (e) => {
    const t = e.target;
    if (t.id === 'repo-select') {
      if (t.value === '__whole') { S.scope = 'whole'; S.drill = null; } else { S.scope = 'repo'; S.repo = t.value; }
      S.view = 'overview'; S.focus = null; S.page = null; render(); return;
    }
    if (t.dataset && t.dataset.act === 'filter') {
      const set = S.f[t.dataset.group];
      if (t.checked) set.add(t.dataset.key); else set.delete(t.dataset.key);
      render();
    }
  });
  let searchTimer = 0;
  document.addEventListener('input', (e) => {
    if (e.target.id !== 'map-search') return;
    S.search = e.target.value; S.searchOpen = true; S.searchIdx = 0;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      const m = searchMatches();
      if (m.length && S.search.trim().length >= 2) {
        if (S.view !== 'boxes') { S.view = 'boxes'; S.camTarget = { type: 'note', id: m[0].id, k: 0.9 }; render(); }
        else { render(); setCam(noteCam(m[0].id, Math.max(S.cam.k, 0.8)), true); }
      } else render();
    }, 320);
    render();
  });
  document.addEventListener('submit', (e) => {
    if (e.target.id !== 'ask-form') return;
    e.preventDefault();
    const i = document.getElementById('ask-input'); const q = i.value.trim(); if (!q) return;
    askSend(q);
  });
  document.addEventListener('keydown', (e) => {
    const tag = (e.target.tagName || '').toLowerCase();
    if (e.target.id === 'map-search') {
      const m = searchMatches();
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); S.searchIdx = clamp(S.searchIdx + (e.key === 'ArrowDown' ? 1 : -1), 0, Math.min(7, m.length - 1)); render(); }
      else if (e.key === 'Enter' && m[S.searchIdx]) { e.preventDefault(); flyToNote(m[S.searchIdx].id); }
      else if (e.key === 'Escape') { S.searchOpen = false; render(); }
      return;
    }
    if (e.target.id === 'ask-input' && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); document.getElementById('ask-form').requestSubmit(); return; }
    if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
    if (e.key === 'Escape') {
      if (S.menu) S.menu = null; else if (S.ask) S.ask = null; else if (S.page) { closePage(); return; } else if (S.focus) S.focus = null; else if (S.view === 'boxes' && S.scope !== 'whole') S.view = 'overview'; else return;
      render();
    } else if (e.key === '/') { e.preventDefault(); if (isPhone()) handlers['phone-search'](); else { const i = document.getElementById('map-search'); if (i) i.focus(); } }
    else if ((e.key === 'f' || e.key === 'F') && !S.page) handlers.fit();
    else if ((e.key === '+' || e.key === '=') && !S.page) handlers['zoom-in']();
    else if (e.key === '-' && !S.page) handlers['zoom-out']();
  });

  /* pan, zoom, drag boxes, pinch */
  const ptrs = new Map(); let drag = null; let pinch = null; let wheelAcc = 0;
  canvas.addEventListener('pointerdown', (e) => {
    if (!world || e.button > 0) return;
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (ptrs.size === 2) {
      const [a, b] = [...ptrs.values()];
      pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: S.cam.k, cam: Object.assign({}, S.cam) }; drag = null; return;
    }
    const box = e.target.closest('.box');
    const label = e.target.closest('.region-label');
    if (label) return;
    if (box) { const p = layoutFor(curRepo()).pos[box.dataset.id]; drag = { type: 'box', el: box, id: box.dataset.id, sx: e.clientX, sy: e.clientY, ox: p.x, oy: p.y, moved: false }; }
    else drag = { type: 'pan', sx: e.clientX, sy: e.clientY, cx: S.cam.x, cy: S.cam.y, moved: false };
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener('pointermove', (e) => {
    if (!ptrs.has(e.pointerId)) return;
    ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && ptrs.size === 2) {
      const [a, b] = [...ptrs.values()]; const r = canvas.getBoundingClientRect();
      const d = Math.hypot(a.x - b.x, a.y - b.y); const mx = (a.x + b.x) / 2 - r.left, my = (a.y + b.y) / 2 - r.top;
      const f = (pinch.k * d / pinch.d) / S.cam.k; zoomAt(mx, my, f); return;
    }
    if (!drag) return;
    const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
    if (!drag.moved && Math.hypot(dx, dy) < 5) return;
    drag.moved = true;
    if (drag.type === 'pan') { canvas.classList.add('panning'); setCam({ k: S.cam.k, x: drag.cx + dx, y: drag.cy + dy }); }
    else {
      const p = layoutFor(curRepo()).pos[drag.id];
      p.x = drag.ox + dx / S.cam.k; p.y = drag.oy + dy / S.cam.k;
      drag.el.style.left = p.x + 'px'; drag.el.style.top = p.y + 'px'; drag.el.classList.add('dragging');
      renderEdges();
    }
  });
  function endPtr(e) {
    ptrs.delete(e.pointerId);
    if (ptrs.size < 2) pinch = null;
    if (!drag) return;
    const d = drag; drag = null; canvas.classList.remove('panning');
    if (d.type === 'box') {
      d.el.classList.remove('dragging');
      if (d.moved) { const p = layoutFor(curRepo()).pos[d.id]; savePos(curRepo(), d.id, p.x, p.y); }
      else if (e.type === 'pointerup') select(d.id);
    } else if (!d.moved && e.type === 'pointerup' && S.focus && !e.target.closest('.box')) { S.focus = null; render(); }
  }
  canvas.addEventListener('pointerup', endPtr);
  canvas.addEventListener('pointercancel', endPtr);
  canvas.addEventListener('click', (e) => { const box = e.target.closest('.box'); if (box && e.detail === 0) select(box.dataset.id); });
  canvas.addEventListener('dblclick', (e) => { const box = e.target.closest('.box'); if (box) openPage(box.dataset.id); });
  canvas.addEventListener('wheel', (e) => {
    if (S.dataset !== 'ok') return;
    e.preventDefault();
    const r = canvas.getBoundingClientRect();
    if (!world) {
      if (isWholeOverview() || S.page) return;
      wheelAcc += e.deltaY < 0 ? -e.deltaY : -wheelAcc;
      if (wheelAcc > 160) { wheelAcc = 0; enterBoxes(); }
      return;
    }
    const f = Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016));
    zoomAt(e.clientX - r.left, e.clientY - r.top, f);
  }, { passive: false });
  canvas.addEventListener('keydown', (e) => {
    if (!world || e.target !== canvas) return;
    const step = 60;
    const m = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] }[e.key];
    if (m) { e.preventDefault(); setCam({ k: S.cam.k, x: S.cam.x + m[0], y: S.cam.y + m[1] }); }
  });
  let rz = 0;
  window.addEventListener('resize', () => { clearTimeout(rz); rz = setTimeout(() => { canvasKey = ''; render(); }, 120); });

  /* ---------------------------------------------------------------- screens and states (hash) */
  const FEAT = 'repos/acme/app/gotchas/uv-sync-stale-lock';
  const appN = (r) => 'repos/acme/app/' + r;
  const boxes = (t) => { S.view = 'boxes'; S.camTarget = t || { type: 'fitAll' }; };
  const page = (tab, extra) => { boxes({ type: 'note', id: FEAT, k: 0.9 }); S.focus = FEAT; S.page = Object.assign({ id: FEAT, tab: tab || 'overview', full: false, mode: null }, extra || {}); };
  const ask = (st) => {
    page('overview'); S.ask = { open: true };
    const c = D.chats[FEAT]; const msgs = chatFor(FEAT);
    if (st === 'asking') msgs.push({ role: 'user', content: c.question }, { role: 'assistant', typing: true });
    if (st === 'answered' || st === 'proposal') msgs.push({ role: 'user', content: c.question }, { role: 'assistant', content: c.answer, cost_usd: c.cost_usd });
    if (st === 'proposal') msgs.push({ role: 'user', content: c.followup }, { role: 'assistant', content: c.proposal.answer, cost_usd: c.proposal.cost_usd, proposal: c.proposal });
    if (st === 'error') msgs.push({ role: 'user', content: c.question }, { role: 'assistant', error: true, content: c.error });
  };
  const healthSpot = (id) => { boxes({ type: 'note', id, k: 1.15 }); S.spot = id; S.legend = true; };
  const SETUPS = {
    'map-one-repo': {
      'default-view': () => {},
      'zoomed-out-all-clusters': () => boxes(),
      'zoomed-in-readable-boxes': () => boxes({ type: 'region', key: 'gotchas', maxK: 1.15, minK: 0.95 }),
      'empty-brain': () => { S.repo = 'acme/new-service'; },
      'a-repo-with-300-notes': () => { S.repo = 'acme/monolith'; boxes(); },
      loading: () => { S.dataset = 'loading'; },
      error: () => { S.dataset = 'error'; },
      'all-healthy': () => { S.repo = 'acme/billing'; },
    },
    'health-summary-strip': {
      'counts-shown': () => {},
      'filter-active': () => { S.f.health.add('stale'); boxes(); },
      'all-healthy': () => { S.repo = 'acme/billing'; boxes(); },
      'phone-scrollable-chip-row-under-the-top-': () => { S.forcePhone = true; },
    },
    'whole-brain': {
      'several-repos': () => { S.scope = 'whole'; },
      'a-repo-with-few-notes': () => { S.scope = 'whole'; S.drill = 'acme/docs-site'; boxes(); },
      'a-repo-with-300-notes': () => { S.scope = 'whole'; S.drill = 'acme/monolith'; },
    },
    'search-and-filters': {
      'matches-highlighted': () => { S.search = 'sqlite'; S.searchOpen = true; boxes({ type: 'note', id: appN('gotchas/sqlite-locked-in-tests'), k: 0.62 }); },
      'no-matches': () => { S.search = 'kubernetes'; S.searchOpen = true; },
      'filters-applied': () => { S.f.health.add('never'); S.menu = 'filters'; boxes(); },
    },
    'focus-mode': {
      '1-hop': () => { boxes({ type: 'note', id: FEAT, k: 0.55 }); S.focus = FEAT; S.hops = 1; },
      '2-hops': () => { boxes({ type: 'note', id: FEAT, k: 0.42 }); S.focus = FEAT; S.hops = 2; },
    },
    'edge-toggles': {
      'links-only': () => boxes(),
      'links-used-together': () => { S.edges.together = true; boxes(); },
      'all-on': () => { S.edges.together = S.edges.source = S.edges.paths = true; boxes(); },
    },
    'side-panel': {
      overview: () => page('overview'),
      usage: () => page('usage'),
      history: () => page('history'),
      links: () => page('links'),
      'full-note-text': () => page('overview', { full: true }),
      loading: () => page('overview', { mode: 'loading' }),
      're-check-queued': () => { page('overview'); S.rechecked.add(FEAT); },
      'note-not-found': () => { boxes(); S.page = { id: D.missingNoteId, tab: 'overview', full: false, mode: 'notfound' }; },
    },
    'ask-about-this-note': {
      empty: () => ask('empty'), asking: () => ask('asking'), answered: () => ask('answered'),
      'propose-fix-offered': () => ask('proposal'), error: () => ask('error'),
    },
    'note-health-on-boxes': {
      stale: () => healthSpot(FEAT),
      pending: () => healthSpot(appN('gotchas/flaky-websocket-test')),
      'broken-link': () => healthSpot(appN('gotchas/sqlite-locked-in-tests')),
      'never-opened': () => healthSpot(appN('gotchas/pnpm-store-mismatch')),
      new: () => healthSpot(appN('gotchas/playwright-port-in-use')),
    },
    phone: {
      map: () => { S.forcePhone = true; boxes({ type: 'region', key: 'gotchas', maxK: 0.9 }); },
      'bottom-sheet': () => { S.forcePhone = true; page('overview'); },
      'top-bar-with-search-and-filters': () => { S.forcePhone = true; S.phoneSearch = true; S.search = 'test'; S.searchOpen = true; S.f.types.add('gotcha'); boxes({ type: 'region', key: 'gotchas', maxK: 0.8 }); },
      'edges-menu': () => { S.forcePhone = true; S.menu = 'edges'; S.edges.together = true; boxes({ type: 'region', key: 'gotchas', maxK: 0.8 }); },
    },
  };
  const LABELS = {
    'map-one-repo': 'Map, one repo', 'health-summary-strip': 'Health summary strip', 'whole-brain': 'Whole brain', 'search-and-filters': 'Search and filters',
    'focus-mode': 'Focus mode', 'edge-toggles': 'Edge toggles', 'side-panel': 'Side panel', 'ask-about-this-note': 'Ask about this note', 'note-health-on-boxes': 'Note health on boxes', phone: 'Phone',
  };
  const norm = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-');
  function applyHash() {
    const p = new URLSearchParams(location.hash.replace(/^#/, ''));
    let screen = norm(p.get('screen') || 'map-one-repo'); let state = norm(p.get('state') || '');
    if (!SETUPS[screen]) screen = 'map-one-repo';
    const states = Object.keys(SETUPS[screen]);
    if (!SETUPS[screen][state]) {
      const s2 = state.replace(/-+$/, '');
      state = states.find((k) => k.replace(/-+$/, '') === s2 || (s2 && (k.startsWith(s2) || s2.startsWith(k.replace(/-+$/, ''))))) || states[0];
    }
    const keepChat = {};
    S = defaults();
    Object.assign(S.chat, keepChat);
    S.mark = { screen, state };
    canvasKey = '';
    SETUPS[screen][state]();
    render();
    if (sw) sw.querySelectorAll('a').forEach((a) => a.setAttribute('aria-current', String(a.dataset.s === screen && a.dataset.t === state)));
  }

  /* state switcher (scaffold: hidden in screenshots) */
  let sw = null;
  function buildSwitcher() {
    sw = document.createElement('div');
    sw.className = 'mifal-switcher';
    sw.setAttribute('data-mifal-scaffold', '');
    let h = '<button type="button" class="sw-toggle" id="sw-toggle" aria-expanded="false">States</button><nav class="sw-panel" id="sw-panel" hidden aria-label="Demo screens and states">';
    Object.keys(SETUPS).forEach((s) => {
      h += '<div class="sw-group"><h4>' + LABELS[s] + '</h4>' + Object.keys(SETUPS[s]).map((t) => '<a href="#screen=' + s + '&state=' + t + '" data-s="' + s + '" data-t="' + t + '">' + t.replace(/-+$/, '').replace(/-/g, ' ') + '</a>').join('') + '</div>';
    });
    h += '</nav>';
    sw.innerHTML = h;
    document.body.appendChild(sw);
    const btn = sw.querySelector('#sw-toggle'), panel = sw.querySelector('#sw-panel');
    btn.addEventListener('click', () => { panel.hidden = !panel.hidden; btn.setAttribute('aria-expanded', String(!panel.hidden)); });
  }
  buildSwitcher();
  window.addEventListener('hashchange', applyHash);
  applyHash();
})();
