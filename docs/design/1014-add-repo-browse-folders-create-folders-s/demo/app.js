/* Add repo demo, option A: Miller columns + side verdict panel (bottom sheet on phone). */
(function () {
  const D = window.DATA;
  const esc = (window.kit && typeof kit.esc === 'function') ? kit.esc
    : (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = (id) => document.getElementById(id);

  /* ---------- icons: design kit first, small fallback set ---------- */
  const P = {
    folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    'folder-plus': '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M12 10v6M9 13h6"/>',
    'git-branch': '<circle cx="6" cy="6" r="2"/><circle cx="6" cy="18" r="2"/><circle cx="18" cy="8" r="2"/><path d="M6 8v8M18 10c0 4-6 3-10 7"/>',
    'chevron-right': '<path d="m9 6 6 6-6 6"/>', 'chevron-left': '<path d="m15 6-6 6 6 6"/>', 'chevron-down': '<path d="m6 9 6 6 6-6"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>', check: '<path d="m5 12 5 5 9-11"/>',
    'alert-triangle': '<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17h.01"/>',
    lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>', plus: '<path d="M12 5v14M5 12h14"/>',
    github: '<path d="M9 19c-4 1.5-4-2-6-2.5M15 21v-3.5a3 3 0 0 0-.9-2.4c3-.3 6-1.5 6-6.6a5 5 0 0 0-1.4-3.6 4.7 4.7 0 0 0-.1-3.6s-1.1-.3-3.6 1.4a12.4 12.4 0 0 0-6.5 0C6 1 4.9 1.3 4.9 1.3a4.7 4.7 0 0 0-.1 3.6A5 5 0 0 0 3.4 8.5c0 5 3 6.3 6 6.6a3 3 0 0 0-.9 2.4V21"/>',
    home: '<path d="M3 11 12 3l9 8M5 10v10h14V10"/>', 'refresh-cw': '<path d="M20 11a8 8 0 0 0-14.9-3M4 4v4h4M4 13a8 8 0 0 0 14.9 3M20 20v-4h-4"/>',
    shield: '<path d="M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6z"/>', file: '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/>',
    info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>', ban: '<circle cx="12" cy="12" r="9"/><path d="m6 6 12 12"/>',
    'external-link': '<path d="M14 4h6v6M20 4 10 14M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
    sparkles: '<path d="M12 3l2 5 5 2-5 2-2 5-2-5-5-2 5-2z"/>', download: '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h8"/>',
    'more-horizontal':'<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  };
  function ic(name) {
    let s = '';
    try { if (window.icons && typeof icons.svg === 'function') s = icons.svg(name) || ''; } catch (_) { s = ''; }
    if (typeof s !== 'string' || s.indexOf('<svg') < 0) {
      s = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + (P[name] || P.info) + '</svg>';
    }
    return '<span class="ico" aria-hidden="true">' + s + '</span>';
  }

  /* ---------- screens and states ---------- */
  const SCREENS = [
    { id: 'folder-browser', label: 'Folder browser', states: ['loading', 'folder-with-repos-and-plain-folders', 'empty-folder', 'refused', 'unreadable', 'show-hidden-on', 'long-path-with-overflowing-breadcrumbs', 'new-folder-error-name-exists', 'new-folder-error-bad-name'] },
    { id: 'folder-verdict', label: 'Folder verdict', states: ['ready-git-repo-with-github-remote-add', 'empty-or-new-folder-create-a-new-project', 'files-but-no-git-create-after-review', 'git-repo-without-github-remote-create-an', 'inside-another-repo-link-to-the-top-fold', 'already-added-as-x', 'clone-from-github-offered-for-any-folder'] },
    { id: 'new-repo-form', label: 'New repo form', states: ['default', 'name-taken-on-github', 'org-picker', 'starter-files-open', 'public-with-secret-guard-warning'] },
    { id: 'review-and-secret-guard', label: 'Review and secret guard', states: ['clean', 'flagged-files', 'big-file', 'after-adding-to-gitignore', 'public-repo-with-stronger-warning'] },
    { id: 'clone-from-github', label: 'Clone from GitHub', states: ['list-loading', 'search-results', 'no-results', 'pasted-url', 'repo-already-added'] },
    { id: 'progress', label: 'Progress', states: ['running', 'step-failed-with-retry', 'resumed-after-reopening', 'done'] },
    { id: 'kickoff', label: 'Kickoff', states: ['what-are-you-building-prompt', 'new-ticket-flow', 'run-design-backlog-choice'] },
  ];
  const VERDICT_STATE = {
    ready: 'ready-git-repo-with-github-remote-add', empty: 'empty-or-new-folder-create-a-new-project',
    files_no_git: 'files-but-no-git-create-after-review', git_no_remote: 'git-repo-without-github-remote-create-an',
    inside_repo: 'inside-another-repo-link-to-the-top-fold', added: 'already-added-as-x', parent: 'clone-from-github-offered-for-any-folder',
  };
  const slug = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '');

  /* ---------- folder helpers ---------- */
  const parentOf = (p) => { const i = p.lastIndexOf('/'); return i < 0 ? null : p.slice(0, i); };
  const baseOf = (p) => p === '~' ? 'Home' : p.slice(p.lastIndexOf('/') + 1);
  const prefixes = (p) => { const a = p.split('/'); return a.map((_, i) => a.slice(0, i + 1).join('/')); };
  function entryOf(p) { const t = D.tree[parentOf(p)]; return t && t.entries ? t.entries.find((e) => e.display === p) || null : null; }
  function repoAbove(p) { let q = parentOf(p); while (q) { const en = entryOf(q); if (en && en.is_git) return en; q = parentOf(q); } return null; }
  function verdictOf(p) {
    const t = D.tree[p];
    if (t && t.error) return 'unreadable';
    const en = entryOf(p);
    if (en && en.repo_id) return 'added';
    if (en && en.is_git) return en.github_name ? 'ready' : 'git_no_remote';
    if (repoAbove(p)) return 'inside_repo';
    if (!t || (!t.entries.length && !t.files)) return 'empty';
    if (t.files) return 'files_no_git';
    return 'parent';
  }
  function sortEntries(list) {
    return list.filter((e) => S.showHidden || !e.hidden)
      .sort((a, b) => (b.is_git - a.is_git) || a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }));
  }
  const fmtSize = (n) => n >= 1048576 ? (n / 1048576).toFixed(0) + ' MB' : n >= 1024 ? (n / 1024).toFixed(1) + ' KB' : n + ' B';
  function ago(iso) {
    const h = Math.round((Date.parse('2026-12-17T12:00:00Z') - Date.parse(iso)) / 3600000);
    if (h < 24) return h + ' h ago';
    const d = Math.round(h / 24);
    return d === 1 ? 'yesterday' : d + ' days ago';
  }

  /* ---------- state ---------- */
  let S;
  let timers = [];
  function clearTimers() { timers.forEach(clearTimeout); timers = []; }
  function later(fn, ms) { timers.push(setTimeout(fn, ms)); }
  function fresh() {
    return {
      screen: 'folder-browser', state: 'folder-with-repos-and-plain-folders', sel: '~/dev', showHidden: false, loading: false,
      refused: false, pathText: null, pathError: null, suggest: [], suggestIdx: -1, newFolder: null, crumbMenu: false, sheet: 'peek',
      flow: 'empty', target: '~/dev/new-idea',
      form: { owner: D.settings.last_owner, name: 'new-idea', vis: D.settings.last_visibility, desc: '', starterOpen: false, pickerOpen: false, readme: true, gitignore: 'Node', license: 'MIT', check: 'free' },
      review: { set: 'flagged', ignored: false, confirm: false },
      clone: { query: '', loading: false, picked: null, into: 'new' },
      job: { kind: 'create', st: [], failed: -1, resumed: false, copied: false },
      kick: { text: '', chat: D.planner.slice(), column: 'Backlog', choice: 'backlog' },
    };
  }
  function stepsFor(kind) {
    const f = S.form, name = f.name, full = f.owner + '/' + name, folder = S.target;
    const by = (k) => Object.assign({}, D.stepDefs.find((s) => s.key === k));
    const folderStep = Object.assign(by('folder'), { detail: folder });
    const add = Object.assign(by('add'), { detail: 'as ' + name });
    if (kind === 'add') return [folderStep, add];
    if (kind === 'clone') return [folderStep, { key: 'clone', label: 'git clone', detail: S.clone.picked || full }, add];
    const gh = Object.assign(by('gh_create'), { detail: full + ' · ' + f.vis });
    if (kind === 'history') return [folderStep, gh, { key: 'remote', label: 'Add remote', detail: 'origin → github.com/' + full }, Object.assign(by('push'), { detail: 'origin, all branches (48 commits)' }), add];
    if (kind === 'files') return [folderStep, Object.assign(by('git_init')), Object.assign(by('starter'), { detail: '.gitignore (3 entries)' }), gh, Object.assign(by('commit'), { detail: '"Initial commit" · 8 files' }), by('push'), add];
    return [folderStep, by('git_init'), by('starter'), gh, by('commit'), by('push'), add];
  }
  function jobOf(kind, done, mid) { // statuses: `done` done, then `mid` ('running'|'failed'|null), rest pending
    const n = stepsFor(kind).length;
    return Array.from({ length: n }, (_, i) => i < done ? 'done' : i === done && mid ? mid : 'pending');
  }

  function preset(screen, state) {
    clearTimers();
    S = fresh();
    S.screen = screen; S.state = state;
    S.sheet = screen === 'folder-browser' ? 'peek' : 'open';
    const f = S.form;
    switch (screen) {
      case 'folder-browser':
        if (state === 'loading') { S.sel = '~/dev/sandbox'; S.loading = true; }
        if (state === 'empty-folder') S.sel = '~/dev/experiments';
        if (state === 'refused') { S.sel = '~'; S.refused = true; S.pathText = '/etc/nginx'; }
        if (state === 'unreadable') S.sel = '~/dev/locked-vault';
        if (state === 'show-hidden-on') { S.showHidden = true; S.sel = '~/.config'; }
        if (state === 'long-path-with-overflowing-breadcrumbs') S.sel = `~/dev/clients/northwind/2026/q4/${D.longSeg}/backend/services`;
        if (state === 'new-folder-error-name-exists') S.newFolder = { value: 'harbor-api', error: 'exists' };
        if (state === 'new-folder-error-bad-name') S.newFolder = { value: '../billing v2', error: 'bad' };
        break;
      case 'folder-verdict': {
        const sel = { ready: '~/dev/harbor-api', empty: '~/dev/new-idea', files_no_git: '~/dev/recipes-site', git_no_remote: '~/dev/trailmap', inside_repo: '~/dev/budget-bot/src', added: '~/dev/budget-bot', parent: '~/dev' };
        const v = Object.keys(VERDICT_STATE).find((k) => VERDICT_STATE[k] === state);
        S.sel = sel[v];
        break;
      }
      case 'new-repo-form':
        S.sel = S.target = '~/dev/new-idea';
        if (state === 'name-taken-on-github') { f.name = 'budget-bot'; f.check = 'taken'; }
        if (state === 'org-picker') f.pickerOpen = true;
        if (state === 'starter-files-open') f.starterOpen = true;
        if (state === 'public-with-secret-guard-warning') { S.flow = 'files'; S.sel = S.target = '~/dev/recipes-site'; f.name = 'recipes-site'; f.vis = 'public'; f.desc = 'Family recipes, searchable by ingredient.'; }
        break;
      case 'review-and-secret-guard':
        S.flow = 'files'; S.sel = S.target = '~/dev/recipes-site'; f.name = 'recipes-site';
        S.review.set = { clean: 'clean', 'flagged-files': 'flagged', 'big-file': 'big', 'after-adding-to-gitignore': 'all', 'public-repo-with-stronger-warning': 'all' }[state];
        if (state === 'after-adding-to-gitignore') S.review.ignored = true;
        if (state === 'public-repo-with-stronger-warning') f.vis = 'public';
        break;
      case 'clone-from-github':
        S.sel = '~/dev';
        if (state === 'list-loading') S.clone.loading = true;
        if (state === 'search-results') { S.clone.query = 'harbor'; S.clone.picked = 'harbor-tools/harbor-web'; }
        if (state === 'no-results') S.clone.query = 'kubernetes-operator';
        if (state === 'pasted-url') { S.clone.query = 'https://github.com/harbor-tools/tide-tables.git'; S.clone.picked = 'harbor-tools/tide-tables'; }
        if (state === 'repo-already-added') S.clone.picked = 'orenk/budget-bot';
        break;
      case 'progress':
        S.sel = '~/dev/new-idea';
        if (state === 'running') S.job.st = jobOf('create', 3, 'running');
        if (state === 'step-failed-with-retry') { S.job.st = jobOf('create', 5, 'failed'); S.job.failed = 5; }
        if (state === 'resumed-after-reopening') { S.job.st = jobOf('create', 5, 'running'); S.job.resumed = true; }
        if (state === 'done') S.job.st = jobOf('create', 7, null);
        break;
      case 'kickoff':
        S.sel = '~/dev/new-idea';
        if (state === 'new-ticket-flow') S.kick.text = D.planner[0].text;
        if (state === 'run-design-backlog-choice') { S.kick.text = D.planner[0].text; S.kick.choice = 'run'; }
        break;
    }
  }
  function go(screen, state, extra) {
    S.screen = screen; S.state = state; S.sheet = 'open';
    if (extra) extra();
    render();
    const pi = $('panel-inner'); if (pi) { $('panel').scrollTop = 0; const h = pi.querySelector('h2'); if (h) h.focus({ preventScroll: true }); }
  }

  /* ---------- render: topbar ---------- */
  function renderTop() {
    const inp = $('path-input');
    inp.value = S.pathText != null ? S.pathText : S.sel;
    if (document.activeElement !== inp) inp.scrollLeft = inp.scrollWidth; // show the deepest folder
    inp.setAttribute('aria-invalid', S.refused || S.pathError ? 'true' : 'false');
    const sug = $('path-suggest');
    const open = S.suggest.length || S.pathError;
    sug.hidden = !open; inp.setAttribute('aria-expanded', open ? 'true' : 'false');
    sug.innerHTML = S.pathError ? `<li role="option" aria-disabled="true" class="muted">${esc(S.pathError)}</li>`
      : S.suggest.map((p, i) => {
        const cut = p.lastIndexOf('/') + 1;
        return `<li role="option" id="sug-${i}" data-act="open" data-arg="${esc(p)}" aria-selected="${i === S.suggestIdx}">${esc(p.slice(0, cut))}<b>${esc(p.slice(cut))}</b></li>`;
      }).join('');
    inp.setAttribute('aria-activedescendant', S.suggestIdx >= 0 ? 'sug-' + S.suggestIdx : '');

    const ps = prefixes(S.sel);
    const crumb = (p, cur) => `<button type="button" class="crumb" data-act="open" data-arg="${esc(p)}" title="${esc(p)}" ${cur ? 'aria-current="page"' : ''}>${p === '~' ? ic('home') + '<span class="sr-only">Home</span>' : esc(baseOf(p))}</button>`;
    const sep = `<span class="crumb-sep">${ic('chevron-right')}</span>`;
    let parts;
    if (ps.length > 4) {
      const hiddenPs = ps.slice(1, -2);
      parts = [crumb(ps[0]), `<span class="crumb-more"><button type="button" class="crumb" id="crumb-more" data-act="crumb-more" aria-label="${hiddenPs.length} more folders" aria-expanded="${S.crumbMenu}">${ic('more-horizontal')}</button>${S.crumbMenu ? `<div class="crumb-menu" role="menu">${hiddenPs.map((p) => `<button type="button" role="menuitem" data-act="open" data-arg="${esc(p)}" title="${esc(p)}">${esc(baseOf(p))}</button>`).join('')}</div>` : ''}</span>`, crumb(ps[ps.length - 2]), crumb(ps[ps.length - 1], true)];
    } else parts = ps.map((p, i) => crumb(p, i === ps.length - 1));
    $('crumbs').innerHTML = parts.join(sep);

    $('chips').innerHTML = D.shortcuts.map((c) => `<button type="button" role="listitem" class="chip" id="chip-${slug(c.label)}" data-act="open" data-arg="${esc(c.display)}" aria-pressed="${S.sel === c.display && !S.refused}" title="${esc(c.hint || c.display)}">${c.display === '~' ? ic('home') : ic('folder')}${esc(c.label)}</button>`).join('');
    const ht = $('hidden-toggle');
    ht.checked = S.showHidden; ht.defaultChecked = S.showHidden;
    ht.setAttribute('aria-checked', String(S.showHidden));
    const nf = $('new-folder-btn');
    nf.innerHTML = ic('folder-plus') + '<span>New folder</span>';
    nf.setAttribute('aria-label', 'New folder in ' + baseOf(S.sel));
    nf.disabled = S.refused || !!(D.tree[S.sel] && D.tree[S.sel].error);
    $('close-btn').innerHTML = ic('x');
  }

  /* ---------- render: columns ---------- */
  function rowHtml(e, sel, inPath) {
    const sub = e.is_git ? (e.github_name ? esc(e.github_name) : 'git · no GitHub remote') : '';
    const badge = e.repo_id ? `<span class="badge" title="Added to mifal as ${esc(e.repo_id)}">Added</span>` : '';
    return `<button type="button" role="option" class="row${inPath ? ' in-path' : ''}${e.hidden ? ' hidden-entry' : ''}" id="row-${slug(e.display)}" data-act="open" data-arg="${esc(e.display)}" aria-selected="${sel}" title="${esc(e.display)}">
      <span class="row-ico${e.is_git ? ' git' : ''}">${ic(e.is_git ? 'git-branch' : 'folder')}</span>
      <span class="row-main"><span class="row-name">${esc(e.name)}</span>${sub ? `<span class="row-sub">${sub}</span>` : ''}</span>
      ${badge}<span class="row-chev">${ic('chevron-right')}</span></button>`;
  }
  function newFolderHtml() {
    const nf = S.newFolder;
    const msg = nf.error === 'exists' ? `A folder named “${esc(nf.value)}” already exists in ${esc(baseOf(S.sel))}. Nothing was changed.`
      : nf.error === 'bad' ? 'Use a plain name: no “/”, no “..”, not starting with a dot.' : '';
    return `<div class="newfolder" id="new-folder">
      <label class="sr-only" for="new-folder-input">New folder name in ${esc(S.sel)}</label>
      <div class="newfolder-row"><input class="input" id="new-folder-input" aria-label="New folder name" placeholder="Folder name" value="${esc(nf.value)}" aria-invalid="${nf.error ? 'true' : 'false'}" ${nf.error ? 'aria-describedby="nf-err"' : ''} autocomplete="off" autocapitalize="off" autocorrect="off" spellcheck="false">
      <button type="button" class="btn btn-primary btn-sm" data-act="nf-create">Create</button>
      <button type="button" class="icon-btn nf-cancel" data-act="nf-cancel" aria-label="Cancel new folder">${ic('x')}</button></div>
      ${msg ? `<div class="hint err" id="nf-err" role="alert">${ic('alert-triangle')}<span>${msg}</span></div>` : ''}</div>`;
  }
  function renderColumns() {
    const cols = S.refused ? ['~'] : prefixes(S.sel);
    let html = '';
    cols.forEach((p, i) => {
      const isLast = i === cols.length - 1 && !S.refused;
      const next = cols[i + 1];
      const t = D.tree[p] || { entries: [] };
      let body = '';
      if (isLast && S.newFolder) body += newFolderHtml();
      if (isLast && S.loading) body += `<div role="status" class="load-status"><span>Loading folder…</span>${S.slow ? '<span class="slow">Taking longer than usual · <button type="button" class="link" id="retry-load" data-act="retry-load">Retry</button></span>' : ''}</div><div aria-hidden="true">` + [70, 55, 80, 60, 45, 75, 50].map((w) => `<div class="skel" style="width:${w}%"></div>`).join('') + '</div>';
      else if (t.error) {
        body += `<div class="col-error" role="alert"><span class="big-ico">${ic('lock')}</span><strong>Can’t read this folder</strong><span class="muted break">${esc(t.error.detail)}</span><button type="button" class="btn btn-outline btn-sm" data-act="open" data-arg="${esc(parentOf(p))}">Back to ${esc(baseOf(parentOf(p)))}</button></div>`;
      } else {
        const list = sortEntries(t.entries);
        const git = list.filter((e) => e.is_git), plain = list.filter((e) => !e.is_git);
        if (!list.length) {
          body += `<div class="col-empty"><span class="big-ico">${ic('folder')}</span><strong>${t.files ? `${t.files} files, no folders` : 'Empty folder'}</strong><span class="muted">${t.files ? 'Pick it on the right, or make a folder inside.' : 'A good place for a new project.'}</span></div>`;
        } else {
          const r = (e) => rowHtml(e, e.display === S.sel, e.display === next && next !== S.sel);
          if (git.length && plain.length) body += '<div class="col-group">Repos</div>';
          body += git.map(r).join('');
          if (git.length && plain.length) body += '<div class="col-group">Folders</div>';
          body += plain.map(r).join('');
          const hiddenN = t.entries.filter((e) => e.hidden).length;
          if (hiddenN && !S.showHidden) body += `<div class="col-group">${hiddenN} hidden</div>`;
        }
      }
      const cn = t.entries && !t.error && !(isLast && S.loading) ? sortEntries(t.entries).length : null;
      const count = cn == null ? '' : cn + (cn === 1 ? ' item' : ' items');
      html += `<div class="col${isLast ? ' phone-current' : ''}" role="listbox" id="col-${slug(p) || 'home'}" aria-label="${esc(p)}" ${isLast && S.loading ? 'aria-busy="true"' : ''}><div class="col-head"><span class="col-name">${esc(baseOf(p))}</span><span>${count}</span></div>${body}</div>`;
    });
    if (S.refused) {
      html += `<div class="col phone-current" id="col-refused"><div class="col-error" role="alert"><span class="big-ico">${ic('ban')}</span><strong>Outside your home folder</strong><span class="muted break">Browsing is limited to ~.</span><button type="button" class="btn btn-outline btn-sm" data-act="open" data-arg="~">Back to ~</button></div></div>`;
    }
    html += '<div class="col-spacer"></div>';
    $('columns').innerHTML = html;
    const c = $('columns'); c.scrollLeft = c.scrollWidth;

    const par = parentOf(S.sel);
    $('phone-back').innerHTML = S.refused
      ? `<button type="button" class="icon-btn" data-act="open" data-arg="~" aria-label="Back to Home">${ic('chevron-left')}</button><span class="cur">/etc/nginx</span>`
      : par ? `<button type="button" class="icon-btn" data-act="open" data-arg="${esc(par)}" aria-label="Back to ${esc(baseOf(par))}">${ic('chevron-left')}</button><span class="cur" title="${esc(S.sel)}">${esc(baseOf(S.sel))}</span><span class="muted small">${esc(baseOf(par))}</span>`
        : `<span class="row-ico">${ic('home')}</span><span class="cur">Home</span>`;
  }

  /* ---------- render: panel ---------- */
  const head = (title, kicker, back) => `<div class="panel-head">${back ? `<button type="button" class="icon-btn back" data-act="back" data-arg="${back}" aria-label="Back">${ic('chevron-left')}</button>` : ''}<div><div class="panel-kicker">${esc(kicker)}</div><h2 class="panel-title" tabindex="-1">${esc(title)}</h2></div></div>`;
  function folderCard(p) {
    const en = entryOf(p); const git = en && en.is_git;
    return `<div class="folder-card" id="selected-folder"><span class="big-ico${git ? ' git' : ''}">${ic(git ? 'git-branch' : 'folder')}</span><div class="row-main"><strong class="break">${esc(baseOf(p))}</strong><span class="muted small mono break">${esc(p)}</span></div></div>`;
  }
  const cloneOffer = (main) => `<div class="offer${main ? ' main' : ''}" id="offer-clone"><h3>${ic('github')}Clone from GitHub</h3><p>Pick one of your repos or your orgs’ repos, or paste a URL. It is cloned into ${esc(S.sel)} or a new folder in it, then added.</p><div class="actions"><button type="button" class="btn ${main ? 'btn-primary' : 'btn-outline'}" id="clone-btn" data-act="go-clone">${ic('download')}Clone into ${esc(baseOf(S.sel))}…</button></div></div>`;
  const VSHORT = { ready: 'Ready to add', empty: 'Empty · create a new project', files_no_git: 'Files, no git · create after review', git_no_remote: 'Git, no GitHub remote', inside_repo: 'Inside another repo', added: 'Already added', parent: 'Holds folders · clone or pick one', unreadable: 'Can’t read this folder' };

  /* CLI row: the equivalent mifal command, monospace, with a copy button. */
  function cli(cmd) {
    if (!cmd) return '';
    return `<div class="cli" id="cli-hint"><span class="small muted">CLI</span><code class="mono" tabindex="0" aria-label="Equivalent command">${esc(cmd)}</code><button type="button" class="icon-btn" id="cli-copy" data-act="copy-cli" data-arg="${esc(cmd)}" aria-label="Copy command" title="Copy command">${ic('copy')}</button></div>`;
  }
  const visFlag = (v) => v === 'public' ? '--public' : '--private';
  function cliCreate(p) { return `mifal repo add --create ${p} --owner ${D.settings.last_owner} ${visFlag(D.settings.last_visibility)}`; }

  function verdictPanel() {
    const html = verdictBody();
    if (S.refused || S.loading) return html;
    const v = verdictOf(S.sel);
    let cmd = null;
    if (v === 'ready') cmd = 'mifal repo add ' + S.sel;
    else if (v === 'empty' || v === 'files_no_git' || v === 'git_no_remote') cmd = cliCreate(S.sel);
    else if (v === 'parent') cmd = `mifal repo add --clone owner/name ${S.sel}/name`;
    return html + cli(cmd);
  }
  function verdictBody() {
    if (S.refused) return head('Pick a folder under ~', 'Not allowed') + `<div class="note warn" role="alert">${ic('ban')}<p><b>Outside your home folder.</b> Browsing is limited to ~.</p></div>`;
    if (S.loading) return head(baseOf(S.sel), 'Reading folder…') + '<span class="sr-only" role="status">Loading folder…</span><div aria-busy="true" aria-hidden="true">' + [90, 60, 75].map((w) => `<div class="skel" style="width:${w}%"></div>`).join('') + '</div>';
    const v = verdictOf(S.sel), en = entryOf(S.sel), name = baseOf(S.sel), t = D.tree[S.sel] || { entries: [] };
    let h = head(name, 'Selected folder') + folderCard(S.sel);
    if (v === 'unreadable') return h + `<div class="note warn" role="alert">${ic('lock')}<p><b>mifal can’t read this folder.</b> Check its permissions (for example <span class="mono">chmod u+rx</span>) or pick another folder.</p></div>`;
    if (v === 'added') {
      h += `<div class="offer main" id="offer-added"><h3>${ic('check')}Already added as ‘${esc(en.repo_id)}’</h3><p>${esc(en.github_name)} is in mifal. Moving or renaming its folder isn’t done here.</p><div class="actions"><a class="btn btn-primary" href="#screen=folder-verdict&state=already-added-as-x" id="open-repo">Open ${esc(en.repo_id)}${ic('chevron-right')}</a></div></div>`;
      return h + cloneLink();
    }
    if (v === 'inside_repo') {
      const top = repoAbove(S.sel);
      return h + `<div class="offer main" id="offer-top"><h3>${ic('git-branch')}Inside ${esc(top.name)}</h3><p>${esc(name)} is a folder of the repo at <span class="mono">${esc(top.display)}</span>. mifal adds whole repos, from their top folder.</p><div class="actions"><button type="button" class="btn btn-primary" data-act="open" data-arg="${esc(top.display)}" id="go-top">Go to ${esc(top.name)}${ic('chevron-right')}</button></div>${top.repo_id ? `<p class="small">Already added as ‘${esc(top.repo_id)}’.</p>` : ''}</div>` + cloneLink();
    }
    if (v === 'ready') {
      h += `<div class="offer main" id="offer-add"><h3>${ic('check')}Ready to add</h3><p>Git repo on <b>main</b> with GitHub remote <span class="mono">${esc(en.github_name)}</span>.</p>
        <div class="field"><label for="add-name">Name in mifal</label><input class="input" id="add-name" value="${esc(en.name)}"></div>
        <div class="actions"><button type="button" class="btn btn-primary" id="add-btn" data-act="add-ready">Add ${esc(en.name)}</button></div></div>`;
    }
    if (v === 'empty') {
      h += `<div class="offer main" id="offer-create"><h3>${ic('sparkles')}Create a new project</h3><p>${t.entries ? 'This folder is empty.' : 'This folder is new.'} mifal makes the GitHub repo, adds starter files, commits, pushes and adds it, in one go.</p><div class="actions"><button type="button" class="btn btn-primary" id="create-btn" data-act="go-form" data-arg="empty">Create a new project${ic('chevron-right')}</button></div></div>`;
    }
    if (v === 'files_no_git') {
      h += `<div class="offer main" id="offer-review"><h3>${ic('shield')}Create after review</h3><p>${t.files} files and ${t.entries.length} folders, no git yet. You pick the GitHub repo, then see every file git would commit, with likely secrets and big files flagged, before anything is pushed.</p><div class="actions"><button type="button" class="btn btn-primary" id="create-btn" data-act="go-form" data-arg="files">Set up the repo${ic('chevron-right')}</button></div></div>`;
    }
    if (v === 'git_no_remote') {
      h += `<div class="offer main" id="offer-push"><h3>${ic('github')}Create on GitHub and push history</h3><p>Git repo with 48 commits on <b>main</b> and no GitHub remote. mifal creates the repo, adds it as <span class="mono">origin</span>, pushes every branch and adds it.</p><div class="actions"><button type="button" class="btn btn-primary" id="create-btn" data-act="go-form" data-arg="history">Create and push${ic('chevron-right')}</button></div></div>`;
    }
    if (v === 'parent') {
      const repos = t.entries.filter((e) => e.is_git).length;
      h += `<p class="small muted" style="margin:0">${t.entries.filter((e) => !e.hidden).length} folders here, ${repos} of them repos. Pick one on the left, make a new folder, or clone a repo into it.</p>`;
      return h + cloneOffer(true) + `<div class="divider-label">or</div><button type="button" class="btn btn-outline" data-act="new-folder">${ic('folder-plus')}New folder in ${esc(name)}</button>`;
    }
    if (v === 'files_no_git') return h + `<div class="divider-label">or</div>` + cloneOffer(false);
    return h + cloneLink();
  }
  const cloneLink = () => `<div class="clone-link" id="offer-clone"><button type="button" class="link" id="clone-btn" data-act="go-clone">Clone a different repo instead</button></div>`;

  function ownerAvatar(o) { return `<span class="avatar${o.kind === 'org' ? ' org' : ''}" aria-hidden="true">${esc(o.login.slice(0, 2).toUpperCase())}</span>`; }
  function nameHint() {
    const f = S.form, full = f.owner + '/' + f.name;
    if (!f.name) return `<div class="hint err" id="name-hint">${ic('alert-triangle')}<span>Give the repo a name.</span></div>`;
    if (f.check === 'checking') return `<div class="hint" id="name-hint" aria-live="polite">Checking ${esc(full)} on GitHub…</div>`;
    if (f.check === 'bad') return `<div class="hint err" id="name-hint" aria-live="polite">${ic('alert-triangle')}<span>Use letters, digits, “.”, “-” or “_”.</span></div>`;
    if (f.check === 'taken') return `<div class="hint err" id="name-hint" aria-live="polite">${ic('alert-triangle')}<span>${esc(full)} already exists on GitHub. <button type="button" class="link" data-act="use-name" data-arg="${esc(f.name)}-2">Use ${esc(f.name)}-2</button></span></div>`;
    return `<div class="hint ok" id="name-hint" aria-live="polite">${ic('check')}<span>${esc(full)} is free</span></div>`;
  }
  function formPanel() {
    const f = S.form, owner = D.owners.find((o) => o.login === f.owner);
    const flowTitle = { empty: 'New GitHub repo', files: 'GitHub repo for these files', history: 'GitHub repo for this history' }[S.flow];
    const blocked = f.check !== 'free' || !f.name;
    const next = S.flow === 'empty' ? 'Create and push' : S.flow === 'files' ? 'Review files' : 'Create and push';
    return `<div id="new-repo-form" class="panel-inner" style="padding:0">${head(flowTitle, S.target, 'verdict')}
      <div class="field"><span class="field-label" id="owner-label">Owner</span><div class="picker">
        <button type="button" class="picker-btn" id="owner-btn" data-act="picker" aria-haspopup="listbox" aria-expanded="${f.pickerOpen}" aria-labelledby="owner-label owner-btn">${ownerAvatar(owner)}<span style="flex:1">${esc(owner.login)}</span><span class="muted small">${owner.kind === 'org' ? 'organisation' : 'you'}</span>${ic('chevron-down')}</button>
        ${f.pickerOpen ? `<ul class="picker-list" role="listbox" id="owner-list" aria-label="Owner"><li class="grp" role="presentation">You</li>${D.owners.filter((o) => o.kind === 'user').map(optOwner).join('')}<li class="grp" role="presentation">Your organisations</li>${D.owners.filter((o) => o.kind === 'org').map(optOwner).join('')}</ul>` : ''}
      </div></div>
      <div class="field"><label for="repo-name">Repository name</label><div class="namefield" ${f.check === 'taken' || f.check === 'bad' ? 'data-invalid' : ''}><span>${esc(f.owner)}/</span><input id="repo-name" value="${esc(f.name)}" autocomplete="off" spellcheck="false" aria-describedby="name-hint" ${f.check === 'taken' ? 'aria-invalid="true"' : ''}></div>${nameHint()}</div>
      <div class="field"><span class="field-label" id="vis-label">Visibility</span><div class="seg" role="group" aria-labelledby="vis-label">
        <button type="button" id="vis-private" data-act="vis" data-arg="private" aria-pressed="${f.vis === 'private'}">${ic('lock')}Private</button>
        <button type="button" id="vis-public" data-act="vis" data-arg="public" aria-pressed="${f.vis === 'public'}">${ic('globe')}Public</button></div>
        <div class="hint">Starts with your last choice: ${esc(D.settings.last_owner)} · ${esc(D.settings.last_visibility)}.</div></div>
      ${f.vis === 'public' ? `<div class="note warn" id="public-warning" role="status">${ic('shield')}<p><b>Public: anyone can read the code.</b> ${S.flow === 'empty' ? 'Only the starter files are pushed now.' : `The secret guard lists every file in ${esc(baseOf(S.target))} and flags likely secrets before the push; you confirm the list.`}</p></div>` : ''}
      <div class="field"><label for="repo-desc">Description <span class="muted" style="font-weight:400">(optional)</span></label><textarea class="textarea" id="repo-desc" rows="2" placeholder="One line about the project">${esc(f.desc)}</textarea></div>
      <details class="disclosure" id="starter-files" ${f.starterOpen ? 'open' : ''}><summary>Starter files <span class="muted">${starterSummary()}</span></summary>
        <div class="disc-body">
          <label class="check"><input type="checkbox" id="sf-readme" ${f.readme ? 'checked' : ''}><span>README.md <span class="muted">with the name and description</span></span></label>
          <div class="field"><label for="sf-gitignore">.gitignore template</label><select class="select" id="sf-gitignore">${['None', 'Node', 'Python', 'Go', 'Rust', 'Swift'].map((o) => `<option ${o === f.gitignore ? 'selected' : ''}>${o}</option>`).join('')}</select></div>
          <div class="field"><label for="sf-license">License</label><select class="select" id="sf-license">${['None', 'MIT', 'Apache-2.0', 'GPL-3.0', 'BSD-3-Clause'].map((o) => `<option ${o === f.license ? 'selected' : ''}>${o}</option>`).join('')}</select></div>
        </div></details>
      ${cli(`mifal repo add --create ${S.target} --owner ${f.owner} ${visFlag(f.vis)}`)}
      <div class="sticky-actions"><button type="button" class="btn btn-outline" data-act="back" data-arg="verdict">Cancel</button><button type="button" class="btn btn-primary" id="form-next" data-act="form-next" ${blocked ? 'disabled' : ''}>${next}${ic('chevron-right')}</button></div></div>`;
  }
  function optOwner(o) { return `<li role="option" id="owner-${o.login}" data-act="owner" data-arg="${o.login}" aria-selected="${o.login === S.form.owner}" tabindex="0">${ownerAvatar(o)}<span style="flex:1">${esc(o.login)}</span><span class="muted small">${esc(o.name)}</span>${o.login === S.form.owner ? ic('check') : ''}</li>`; }
  function starterSummary() { const f = S.form; return [f.readme && 'README', f.gitignore !== 'None' && '.gitignore ' + f.gitignore, f.license !== 'None' && f.license].filter(Boolean).join(' · ') || 'none'; }

  function reviewFiles() {
    const set = S.review.set;
    return D.reviewFiles.filter((f) => set === 'clean' ? !f.flag : set === 'flagged' ? f.flag !== 'big' : set === 'big' ? f.flag !== 'secret' : true);
  }
  function reviewPanel() {
    const f = S.form, files = reviewFiles(), ign = S.review.ignored;
    const flagged = files.filter((x) => x.flag), secrets = flagged.filter((x) => x.flag === 'secret'), big = flagged.filter((x) => x.flag === 'big');
    const commit = files.filter((x) => !(ign && x.flag));
    const total = commit.reduce((a, x) => a + x.size, 0);
    const pub = f.vis === 'public';
    let notes = '';
    if (pub && flagged.length && !ign) notes += `<div class="note strong" role="alert" id="public-strong">${ic('alert-triangle')}<p><b>${esc(f.owner)}/${esc(f.name)} will be public.</b> Anyone on the internet can read every file below, and a secret stays in the history even if you delete it later. Rotate any key that was ever pushed.</p></div>`;
    if (!flagged.length) notes += `<div class="note info" id="review-clean">${ic('shield')}<p><b>Nothing flagged.</b> No file looks like a secret and none is over 100 MB.</p></div>`;
    else if (ign) notes += `<div class="note info" id="review-ignored" role="status">${ic('check')}<p><b>${flagged.length} files added to .gitignore.</b> They stay on disk; git won’t commit them.</p></div><div class="diff" aria-label=".gitignore changes"><span class="muted">.gitignore</span>\n${flagged.map((x) => `<span class="add">+ ${esc(x.path)}</span>`).join('\n')}</div>`;
    else {
      const parts = [secrets.length && `${secrets.length} file${secrets.length > 1 ? 's look' : ' looks'} like a secret`, big.length && `${big.length} file over 100 MB (GitHub refuses it)`].filter(Boolean).join(' and ');
      notes += `<div class="note warn" id="review-flags" role="status">${ic('alert-triangle')}<div style="display:flex;flex-direction:column;gap:8px"><p><b>${parts}.</b></p><div><button type="button" class="btn btn-outline btn-sm" id="ignore-btn" data-act="ignore">Add ${flagged.length > 1 ? 'them' : 'it'} to .gitignore</button></div></div></div>`;
    }
    const list = files.map((x) => `<div class="file${x.flag && !ign ? ' flagged' : ''}${x.flag && ign ? ' ignored' : ''}"><span class="file-path">${esc(x.path)}</span><span class="file-size">${fmtSize(x.size)}</span>${x.flag ? `<span class="file-reason">${ic(x.flag === 'big' ? 'alert-triangle' : 'shield')}${ign ? 'Ignored · ' : ''}${esc(x.reason)}</span>` : ''}</div>`).join('');
    const needConfirm = true;
    return `<div id="review" class="panel-inner" style="padding:0">${head('Review before the push', `${f.owner}/${f.name} · ${f.vis}`, 'form')}
      ${notes}
      <div class="files" id="file-list"><div class="files-head"><span>${commit.length} files to commit</span><span>${fmtSize(total)}</span></div>${list}</div>
      <label class="check" id="confirm-row"><input type="checkbox" id="review-confirm" ${S.review.confirm ? 'checked' : ''}><span>${pub ? `I checked this list and it is fine for <b>anyone</b> to read.` : `I checked this list. Commit these ${commit.length} files and push.`}</span></label>
      <div class="sticky-actions"><button type="button" class="btn btn-outline" data-act="back" data-arg="form">Back</button><button type="button" class="btn ${pub ? 'btn-danger' : 'btn-primary'}" id="push-btn" data-act="push" ${needConfirm && !S.review.confirm ? 'disabled' : ''}>Commit and push${pub ? ' publicly' : ''}</button></div></div>`;
  }

  function parseRepoRef(q) {
    const m = q.trim().match(/github\.com[/:]([\w.-]+)\/([\w.-]+?)(?:\.git)?\/?$/) || q.trim().match(/^([\w.-]+)\/([\w.-]+)$/);
    return m ? m[1] + '/' + m[2] : null;
  }
  function clonePanel() {
    const c = S.clone, ref = parseRepoRef(c.query);
    let list;
    if (ref) list = D.ghRepos.filter((r) => r.full_name === ref).concat(D.ghRepos.some((r) => r.full_name === ref) ? [] : [{ full_name: ref, private: false, description: 'Not one of yours: cloned as a public repo.', pushed_at: null, repo_id: null }]);
    else { const q = c.query.toLowerCase(); list = D.ghRepos.filter((r) => !q || r.full_name.toLowerCase().includes(q) || (r.description || '').toLowerCase().includes(q)); }
    const picked = D.ghRepos.find((r) => r.full_name === c.picked) || (c.picked && list.find((r) => r.full_name === c.picked));
    let body;
    if (c.loading) body = `<div class="repo-list" aria-busy="true" aria-label="Loading your repos">${[0, 1, 2, 3, 4].map(() => '<div class="repo"><div class="repo-main"><div class="skel" style="margin:4px 0;width:45%"></div><div class="skel" style="margin:4px 0;width:80%"></div></div></div>').join('')}</div>`;
    else if (!list.length) body = `<div class="col-empty" id="clone-empty"><span class="big-ico">${ic('search')}</span><strong>No repo matches “${esc(c.query)}”</strong><span class="muted">Search covers orenk, harbor-tools and lighthouse-labs. Paste a URL or owner/name for any other repo.</span></div>`;
    else body = `${ref ? `<div class="note info" role="status">${ic('github')}<p>Recognised <b>${esc(ref)}</b> from the pasted ${c.query.includes('github.com') ? 'URL' : 'name'}.</p></div>` : ''}<div class="repo-list" role="listbox" aria-label="Your repos, most recently pushed first" id="repo-list">${list.map((r) => `<button type="button" role="option" class="repo" id="repo-${slug(r.full_name)}" data-act="clone-pick" data-arg="${esc(r.full_name)}" aria-selected="${r.full_name === c.picked}"><span class="row-ico">${ic('github')}</span><span class="repo-main"><span class="repo-name">${esc(r.full_name)} <span class="badge neutral">${r.private ? 'Private' : 'Public'}</span>${r.repo_id ? '<span class="badge">Added</span>' : ''}</span>${r.description ? `<span class="repo-desc">${esc(r.description)}</span>` : ''}<span class="repo-meta">${r.pushed_at ? 'Pushed ' + ago(r.pushed_at) : 'Last push unknown'}</span></span></button>`).join('')}</div>`;
    let target = '', blocked = !picked || c.loading;
    if (picked && picked.repo_id) {
      target = `<div class="note info" id="clone-added" role="status">${ic('info')}<p><b>${esc(picked.full_name)} is already added</b> as ‘${esc(picked.repo_id)}’ at <span class="mono">~/dev/${esc(picked.repo_id)}</span>. <a class="link" href="#screen=folder-verdict&state=already-added-as-x">Open it</a></p></div>`;
      blocked = true;
    } else if (picked) {
      const rname = picked.full_name.split('/')[1], dest = S.sel + '/' + rname;
      const exists = (D.tree[S.sel] && D.tree[S.sel].entries || []).some((e) => e.name === rname);
      const selEmpty = verdictOf(S.sel) === 'empty';
      if (exists && c.into === 'new') blocked = true;
      target = `<fieldset class="radio-list" style="border:0;padding:0;margin:0"><legend class="field-label" style="margin-bottom:6px">Clone into</legend>
        <label class="radio"><input type="radio" name="into" value="new" ${c.into === 'new' ? 'checked' : ''}><span>A new folder <span class="mono">${esc(dest)}</span>${exists ? `<span class="sub" style="color:var(--destructive)">That folder already exists. Pick it on the left to add it instead.</span>` : '<span class="sub">Created for you</span>'}</span></label>
        <label class="radio"><input type="radio" name="into" value="here" ${c.into === 'here' ? 'checked' : ''} ${selEmpty ? '' : 'disabled'}><span><span class="mono">${esc(S.sel)}</span> itself<span class="sub">${selEmpty ? 'The folder is empty' : 'Only for an empty folder'}</span></span></label></fieldset>`;
    }
    return `<div id="clone" class="panel-inner" style="padding:0">${head('Clone from GitHub', 'Into ' + S.sel, 'verdict')}
      <div class="search"><label class="sr-only" for="clone-q">Search your repos, or paste a URL or owner/name</label>${ic('search')}<input class="input" id="clone-q" placeholder="Search, or paste a URL or owner/name" value="${esc(c.query)}" autocomplete="off" spellcheck="false"></div>
      ${body}${target}
      ${picked && picked.repo_id ? '' : cli('mifal repo add --clone ' + (picked ? picked.full_name : 'owner/name') + ' ' + (picked ? (c.into === 'here' ? S.sel : S.sel + '/' + picked.full_name.split('/')[1]) : S.sel + '/name'))}
      <div class="sticky-actions"><button type="button" class="btn btn-outline" data-act="back" data-arg="verdict">Cancel</button><button type="button" class="btn btn-primary" id="clone-go" data-act="clone-go" ${blocked ? 'disabled' : ''}>${ic('download')}Clone and add</button></div></div>`;
  }

  const TIMES = ['0.1 s', '0.2 s', '0.3 s', '2.4 s', '0.4 s', '1.9 s', '0.6 s'];
  function progressPanel() {
    const j = S.job, steps = stepsFor(j.kind), f = S.form;
    const done = j.st.every((s) => s === 'done');
    const title = done ? (j.kind === 'clone' ? 'Cloned and added' : `${f.name} is ready`) : j.kind === 'clone' ? 'Cloning ' + (S.clone.picked || '') : j.kind === 'add' ? 'Adding ' + f.name : 'Setting up ' + f.name;
    let top = '';
    if (j.resumed && !done) top = `<div class="note info" id="resumed-note" role="status">${ic('refresh-cw')}<p><b>Picked up where it stopped.</b> This job for <span class="mono">${esc(S.target)}</span> started at 14:02; the dialog closed during Commit. It carries on from Push.</p></div>`;
    if (j.failed >= 0) top = `<div class="note warn" role="alert">${ic('alert-triangle')}<p><b>${esc(steps[j.failed].label)} failed.</b> Nothing was deleted: ${esc(f.owner)}/${esc(f.name)} on GitHub and the local commit are kept.</p></div>`;
    const list = steps.map((s, i) => {
      const st = j.st[i];
      const dot = st === 'done' ? ic('check') : st === 'failed' ? ic('x') : '';
      const err = st === 'failed' ? `<div class="step-error"><pre id="step-error">${esc(D.pushError.detail)}</pre><div class="hint">${esc(D.pushError.next)}</div><div class="actions"><button type="button" class="btn btn-primary btn-sm" id="retry-btn" data-act="retry">${ic('refresh-cw')}Retry from here</button><button type="button" class="btn btn-outline btn-sm" data-act="copy-error">${j.copied ? 'Copied' : 'Copy error'}</button></div></div>` : '';
      return `<li class="step" data-status="${st}" id="step-${s.key}"><span class="step-dot" aria-hidden="true">${dot}</span><span class="step-label">${esc(s.label)}<span class="sr-only"> · ${st}</span></span><span class="step-time">${st === 'done' ? TIMES[i] || '' : st === 'running' ? 'running' : ''}</span><span class="step-detail">${esc(s.detail)}</span>${err}</li>`;
    }).join('');
    let foot = '';
    if (done) {
      const isNew = S.flow === 'empty' && j.kind === 'create';
      foot = `<div class="offer main" id="done-card"><h3>${ic('check')}Added to mifal as ‘${esc(f.name)}’</h3><p class="mono break">${esc(S.target)}</p>${isNew ? `<p>${esc(D.addResult.notes[0])}</p>` : '<p>The explorer is mapping the repo in the background.</p>'}
        <div class="actions">${isNew ? `<button type="button" class="btn btn-primary" id="kickoff-btn" data-act="kickoff">What are you building?${ic('chevron-right')}</button>` : ''}<a class="btn ${isNew ? 'btn-outline' : 'btn-primary'}" href="#screen=folder-browser&state=folder-with-repos-and-plain-folders">Open ${esc(f.name)}</a></div></div>`;
    } else foot = `<p class="small muted" style="margin:0">You can close this. The job is kept per folder: open ${esc(baseOf(S.target))} again to see it or carry on.</p>`;
    return `<div id="progress" class="panel-inner" style="padding:0">${head(title, S.target, null)}${top}<ol class="steps" id="steps" aria-live="polite">${list}</ol>${foot}</div>`;
  }

  function kickoffPanel() {
    const k = S.kick, name = S.form.name, st = S.state;
    const flow = (cur) => `<div class="flow-steps" aria-label="New ticket">${['Describe', 'Planner', 'Board'].map((x, i) => `<span ${i === cur ? 'aria-current="step"' : ''}>${x}</span>`).join('')}</div>`;
    if (st === 'what-are-you-building-prompt') {
      return `<div id="kickoff" class="panel-inner" style="padding:0">${head('What are you building?', name + ' is ready', null)}
        <p class="small muted" style="margin:0">Say it in a sentence or two. The planner turns it into the first ticket for ${esc(name)}.</p>
        <div class="field"><label class="sr-only" for="kick-text">What are you building?</label><textarea class="textarea" id="kick-text" rows="4" placeholder="e.g. A pantry list that suggests recipes from what I have">${esc(k.text)}</textarea></div>
        <div class="sticky-actions"><button type="button" class="btn btn-outline" data-act="close">Later</button><button type="button" class="btn btn-primary" id="kick-next" data-act="kick-next">Plan it${ic('chevron-right')}</button></div></div>`;
    }
    if (st === 'new-ticket-flow') {
      return `<div id="kickoff" class="panel-inner" style="padding:0">${head('New ticket', 'In ' + name, null)}${flow(1)}
        <div class="chat" id="planner-chat" aria-live="polite">${k.chat.map((m) => `<div class="msg ${m.who}"><span class="sr-only">${m.who === 'you' ? 'You' : 'Planner'}: </span>${esc(m.text)}</div>`).join('')}</div>
        <div class="field"><label class="sr-only" for="kick-reply">Reply to the planner</label><textarea class="textarea" id="kick-reply" rows="2" placeholder="Reply to the planner"></textarea></div>
        <div class="actions"><button type="button" class="btn btn-outline btn-sm" id="grill-btn" data-act="grill">${ic('sparkles')}Grill me</button><button type="button" class="btn btn-outline btn-sm" data-act="reply">Send</button></div>
        <div class="ticket" id="ticket-draft"><span class="ticket-id">Draft · ${esc(name)}</span><span class="ticket-title">Pantry list with offline storage</span><span class="small muted">Add, edit and remove spices from the phone; works offline; no recipe matching yet.</span></div>
        <div class="sticky-actions"><button type="button" class="btn btn-outline" data-act="kick-back">Back</button><button type="button" class="btn btn-primary" id="board-btn" data-act="kick-board">To the board${ic('chevron-right')}</button></div></div>`;
    }
    const opt = (v, t, sub) => `<label class="radio"><input type="radio" name="kick-choice" value="${v}" ${k.choice === v ? 'checked' : ''}><span>${t}<span class="sub">${sub}</span></span></label>`;
    return `<div id="kickoff" class="panel-inner" style="padding:0">${head('What next for the ticket?', 'In ' + name, null)}${flow(2)}
      <div class="ticket"><span class="ticket-id">${esc(name)}#1 · Backlog</span><span class="ticket-title">Pantry list with offline storage</span></div>
      <fieldset class="radio-list" style="border:0;padding:0;margin:0" id="kick-choice"><legend class="sr-only">Choose</legend>
        ${opt('run', 'Run now on Development', 'Starts a run with the default workflow.')}
        ${opt('design', 'Open it in Feature design', 'Adds the design workflow to ' + esc(name) + ' first; a new repo only has the default one.')}
        ${opt('backlog', 'Leave it in Backlog', 'Nothing runs. Pick it up from the board later.')}</fieldset>
      <div class="sticky-actions"><button type="button" class="btn btn-outline" data-act="kick-back">Back</button><button type="button" class="btn btn-primary" id="kick-done" data-act="close">${k.choice === 'run' ? 'Run now' : k.choice === 'design' ? 'Open in Feature design' : 'Done'}</button></div></div>`;
  }

  function peekHtml() {
    let name = baseOf(S.sel), sub = S.refused ? 'Outside ~' : S.loading ? 'Reading folder…' : VSHORT[verdictOf(S.sel)];
    const scr = SCREENS.find((s) => s.id === S.screen);
    if (S.refused) { name = S.pathText || name; sub = 'Not allowed'; }
    const inBrowser = ['folder-browser', 'folder-verdict'].includes(S.screen);
    if (!inBrowser) { name = scr.label; sub = S.target; }
    const blocked = inBrowser && (S.refused || S.loading || !!(D.tree[S.sel] && D.tree[S.sel].error));
    return `<div class="peek"><span class="row-ico">${ic(S.refused ? 'ban' : 'folder')}</span><div class="row-main"><span class="row-name">${esc(name)}</span><span class="row-sub">${esc(sub)}</span></div><button type="button" class="btn btn-primary btn-sm" id="peek-open" data-act="sheet-open"${blocked ? ` disabled aria-disabled="true" title="${S.refused ? 'Outside your home folder' : 'Not ready yet'}"` : ''}>Choose</button></div>`;
  }

  function render() {
    const ae = document.activeElement, aid = ae && ae.id, sel = ae && 'selectionStart' in ae ? [ae.selectionStart, ae.selectionEnd] : null;
    const app = $('app');
    app.dataset.view = S.screen;
    renderTop(); renderColumns();
    let inner = '';
    if (S.screen === 'folder-browser' || S.screen === 'folder-verdict') inner = `<div id="verdict" class="panel-inner" style="padding:0">${verdictPanel()}</div>`;
    else if (S.screen === 'new-repo-form') inner = formPanel();
    else if (S.screen === 'review-and-secret-guard') inner = reviewPanel();
    else if (S.screen === 'clone-from-github') inner = clonePanel();
    else if (S.screen === 'progress') inner = progressPanel();
    else inner = kickoffPanel();
    const pi = $('panel-inner');
    const onBrowser = S.screen === 'folder-browser';
    pi.innerHTML = peekHtml() + `<div ${onBrowser ? '' : `data-screen="${S.screen}" data-state="${S.state}"`} id="screen-${S.screen}">${inner}</div>`;
    app.classList.toggle('sheet-open', S.sheet === 'open');
    app.classList.toggle('sheet-peek', S.sheet !== 'open');
    $('sheet-grab').setAttribute('aria-label', S.sheet === 'open' ? 'Collapse' : 'Expand');
    // The browser carries the marks only while it is the current screen; the panel carries the others.
    const b = $('browser');
    if (onBrowser) { b.dataset.screen = 'folder-browser'; b.dataset.state = S.state; } else { b.removeAttribute('data-screen'); b.removeAttribute('data-state'); }
    document.querySelectorAll('#sw-body a').forEach((a) => a.setAttribute('aria-current', a.dataset.key === S.screen + '/' + S.state ? 'true' : 'false'));
    if (aid) { const el = $(aid); if (el && el !== document.activeElement) { el.focus({ preventScroll: true }); if (sel && el.setSelectionRange) try { el.setSelectionRange(sel[0], sel[1]); } catch (_) { /* not text */ } } }
  }

  /* ---------- live job simulation (clicks only; hash links stay still) ---------- */
  function runJob() {
    const j = S.job;
    const i = j.st.findIndex((s) => s !== 'done');
    if (i < 0) { S.state = 'done'; render(); return; }
    j.st[i] = 'running'; S.state = j.resumed ? 'resumed-after-reopening' : 'running'; render();
    later(() => { j.st[i] = 'done'; runJob(); }, 700);
  }
  function startJob(kind) { clearTimers(); S.job = { kind, st: jobOf(kind, 0, null), failed: -1, resumed: false, copied: false }; go('progress', 'running'); runJob(); }

  /* ---------- actions ---------- */
  function openFolder(p) {
    clearTimers();
    if (!p) return;
    Object.assign(S, { sel: p, refused: false, pathText: null, pathError: null, suggest: [], suggestIdx: -1, newFolder: null, crumbMenu: false, loading: true, slow: false, sheet: 'peek' });
    const v = verdictOf(p);
    S.screen = 'folder-browser'; S.state = 'loading';
    render();
    later(() => {
      S.loading = false;
      if (v === 'unreadable') { S.screen = 'folder-browser'; S.state = 'unreadable'; } else { S.screen = 'folder-verdict'; S.state = VERDICT_STATE[v]; }
      render();
    }, 260);
  }
  function createFolder() {
    const nf = S.newFolder, v = nf.value.trim(), t = D.tree[S.sel] || (D.tree[S.sel] = { entries: [] });
    if (!v || v.includes('/') || v.startsWith('.') || v.includes('\\')) { nf.error = 'bad'; S.state = 'new-folder-error-bad-name'; S.screen = 'folder-browser'; render(); return; }
    if (t.entries.some((e) => e.name.toLowerCase() === v.toLowerCase())) { nf.error = 'exists'; S.state = 'new-folder-error-name-exists'; S.screen = 'folder-browser'; render(); return; }
    const disp = S.sel + '/' + v;
    t.entries.push({ name: v, path: D.HOME + disp.slice(1), display: disp, is_git: false, github_name: null, repo_id: null, hidden: false });
    D.tree[disp] = { entries: [] };
    openFolder(disp);
  }
  function pathSuggest(v) {
    S.pathText = v; S.pathError = null;
    let d = v.startsWith(D.HOME) ? '~' + v.slice(D.HOME.length) : v;
    const cut = d.lastIndexOf('/'); if (cut < 0) { S.suggest = []; return; }
    const dir = d.slice(0, cut), pre = d.slice(cut + 1).toLowerCase(), t = D.tree[dir];
    S.suggest = t && t.entries ? t.entries.filter((e) => (S.showHidden || pre.startsWith('.') || !e.hidden) && e.name.toLowerCase().startsWith(pre)).slice(0, 8).map((e) => e.display) : [];
    S.suggestIdx = S.suggest.length ? 0 : -1;
  }
  function pathEnter() {
    if (S.suggestIdx >= 0 && S.suggest[S.suggestIdx] && S.pathText && !S.pathText.endsWith('/') && S.suggest[S.suggestIdx] !== S.pathText) return openFolder(S.suggest[S.suggestIdx]);
    let v = (S.pathText != null ? S.pathText : S.sel).trim().replace(/\/+$/, '') || '~';
    if (v.startsWith(D.HOME)) v = '~' + v.slice(D.HOME.length);
    if (v.startsWith('/') || v.includes('..')) { clearTimers(); preset('folder-browser', 'refused'); S.pathText = v; render(); return; }
    if (D.tree[v] || entryOf(v)) return openFolder(v);
    S.suggest = []; S.pathError = `No folder at ${v}. Make it with New folder in ${baseOf(parentOf(v) || '~')}.`; render();
  }

  document.addEventListener('click', (ev) => {
    const el = ev.target.closest('[data-act]');
    if (!el) { if (S.crumbMenu && !ev.target.closest('.crumb-more')) { S.crumbMenu = false; render(); } return; }
    const a = el.dataset.act, arg = el.dataset.arg;
    const f = S.form;
    switch (a) {
      case 'open': openFolder(arg); break;
      case 'retry-load': openFolder(S.sel); break;
      case 'crumb-more': S.crumbMenu = !S.crumbMenu; render(); break;
      case 'sheet-open': S.sheet = 'open'; if (S.screen === 'folder-browser' && !S.refused && !S.loading && verdictOf(S.sel) !== 'unreadable') { S.screen = 'folder-verdict'; S.state = VERDICT_STATE[verdictOf(S.sel)]; } render(); break;
      case 'new-folder': S.newFolder = { value: '', error: null }; S.sheet = 'peek'; render(); $('new-folder-input') && $('new-folder-input').focus(); break;
      case 'nf-cancel': S.newFolder = null; render(); break;
      case 'nf-create': createFolder(); break;
      case 'go-form': S.flow = arg; S.target = S.sel; Object.assign(f, { name: baseOf(S.sel), check: D.ghRepos.some((r) => r.full_name === f.owner + '/' + baseOf(S.sel)) ? 'taken' : 'free', pickerOpen: false, starterOpen: false }); go('new-repo-form', f.check === 'taken' ? 'name-taken-on-github' : 'default'); break;
      case 'go-clone': clearTimers(); S.target = S.sel; S.clone = { query: '', loading: true, picked: null, into: 'new' }; go('clone-from-github', 'list-loading'); later(() => { S.clone.loading = false; S.state = 'search-results'; render(); }, 600); break;
      case 'back': {
        if (arg === 'verdict') { const v = verdictOf(S.sel); go('folder-verdict', VERDICT_STATE[v] || VERDICT_STATE.parent); }
        else if (arg === 'form') go('new-repo-form', 'default');
        break;
      }
      case 'add-ready': { const en = entryOf(S.sel); f.name = ($('add-name') && $('add-name').value) || en.name; S.target = S.sel; S.flow = 'ready'; startJob('add'); break; }
      case 'picker': f.pickerOpen = !f.pickerOpen; S.state = f.pickerOpen ? 'org-picker' : 'default'; render(); break;
      case 'owner': f.owner = arg; f.pickerOpen = false; f.check = D.ghRepos.some((r) => r.full_name === arg + '/' + f.name) ? 'taken' : 'free'; S.state = f.check === 'taken' ? 'name-taken-on-github' : 'default'; render(); $('owner-btn').focus(); break;
      case 'vis': f.vis = arg; S.state = arg === 'public' ? 'public-with-secret-guard-warning' : 'default'; render(); break;
      case 'use-name': f.name = arg; f.check = 'free'; S.state = 'default'; render(); break;
      case 'form-next':
        if (S.flow === 'empty') startJob('create');
        else if (S.flow === 'history') startJob('history');
        else { S.review = { set: 'all', ignored: false, confirm: false }; go('review-and-secret-guard', f.vis === 'public' ? 'public-repo-with-stronger-warning' : 'flagged-files'); }
        break;
      case 'ignore': S.review.ignored = true; S.state = 'after-adding-to-gitignore'; render(); break;
      case 'push': startJob('files'); break;
      case 'clone-pick': S.clone.picked = arg; S.clone.into = 'new'; S.state = (D.ghRepos.find((r) => r.full_name === arg) || {}).repo_id ? 'repo-already-added' : S.state; render(); break;
      case 'clone-go': { const n = S.clone.picked.split('/'); f.owner = n[0]; f.name = n[1]; S.target = S.clone.into === 'here' ? S.sel : S.sel + '/' + n[1]; S.flow = 'clone'; startJob('clone'); break; }
      case 'retry': { const j = S.job; j.st[j.failed] = 'pending'; j.failed = -1; clearTimers(); runJob(); break; }
      case 'copy-cli': {
        try { navigator.clipboard && navigator.clipboard.writeText(arg); } catch (_) { /* demo */ }
        el.innerHTML = ic('check'); el.setAttribute('aria-label', 'Copied');
        later(() => { if (el.isConnected) { el.innerHTML = ic('copy'); el.setAttribute('aria-label', 'Copy command'); } }, 1500);
        break;
      }
      case 'copy-error': S.job.copied = true; render(); break;
      case 'kickoff': go('kickoff', 'what-are-you-building-prompt'); break;
      case 'kick-next': S.kick.text = ($('kick-text') && $('kick-text').value.trim()) || D.planner[0].text; S.kick.chat = [{ who: 'you', text: S.kick.text }].concat(D.planner.slice(1)); go('kickoff', 'new-ticket-flow'); break;
      case 'grill': S.kick.chat.push({ who: 'planner', text: 'Grill: what happens when the same spice is added twice? And should the list sync between two phones, or stay on one device for now?' }); render(); break;
      case 'reply': { const r = $('kick-reply'); if (r && r.value.trim()) { S.kick.chat.push({ who: 'you', text: r.value.trim() }); render(); } break; }
      case 'kick-board': go('kickoff', 'run-design-backlog-choice'); break;
      case 'kick-back': go('kickoff', S.state === 'run-design-backlog-choice' ? 'new-ticket-flow' : 'what-are-you-building-prompt'); break;
      case 'close': {
        const h = '#screen=folder-browser&state=folder-with-repos-and-plain-folders';
        if (location.hash === h) applyHash(); else location.hash = h;
        break;
      }
    }
  });

  document.addEventListener('input', (ev) => {
    const t = ev.target, f = S && S.form;
    if (t.id === 'path-input') { pathSuggest(t.value); render(); }
    else if (t.id === 'new-folder-input') { S.newFolder.value = t.value; if (S.newFolder.error) { S.newFolder.error = null; render(); } }
    else if (t.id === 'repo-name') {
      f.name = t.value.trim();
      if (!/^[A-Za-z0-9._-]*$/.test(f.name)) { f.check = 'bad'; render(); return; }
      f.check = 'checking'; render(); clearTimers();
      later(() => { f.check = D.ghRepos.some((r) => r.full_name.toLowerCase() === (f.owner + '/' + f.name).toLowerCase()) ? 'taken' : 'free'; S.state = f.check === 'taken' ? 'name-taken-on-github' : 'default'; render(); }, 380);
    }
    else if (t.id === 'repo-desc') f.desc = t.value;
    else if (t.id === 'clone-q') {
      S.clone.query = t.value; const ref = parseRepoRef(t.value);
      if (ref) { S.clone.picked = ref; S.state = 'pasted-url'; } else S.state = 'search-results';
      const q = t.value.toLowerCase();
      if (!ref && q && !D.ghRepos.some((r) => r.full_name.toLowerCase().includes(q) || (r.description || '').toLowerCase().includes(q))) S.state = 'no-results';
      render();
    }
    else if (t.id === 'kick-text') S.kick.text = t.value;
  });
  document.addEventListener('change', (ev) => {
    const t = ev.target, f = S.form;
    if (t.id === 'hidden-toggle') { S.showHidden = t.checked; S.screen = 'folder-browser'; S.state = t.checked ? 'show-hidden-on' : 'folder-with-repos-and-plain-folders'; render(); }
    else if (t.id === 'review-confirm') { S.review.confirm = t.checked; render(); }
    else if (t.id === 'sf-readme') { f.readme = t.checked; render(); }
    else if (t.id === 'sf-gitignore') { f.gitignore = t.value; render(); }
    else if (t.id === 'sf-license') { f.license = t.value; render(); }
    else if (t.name === 'into') { S.clone.into = t.value; render(); }
    else if (t.name === 'kick-choice') { S.kick.choice = t.value; render(); }
  });
  document.addEventListener('toggle', (ev) => { if (ev.target.id === 'starter-files') { S.form.starterOpen = ev.target.open; if (S.screen === 'new-repo-form') S.state = ev.target.open ? 'starter-files-open' : 'default'; } }, true);
  document.addEventListener('keydown', (ev) => {
    const t = ev.target;
    if (t.id === 'path-input') {
      if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') { if (!S.suggest.length) return; ev.preventDefault(); S.suggestIdx = (S.suggestIdx + (ev.key === 'ArrowDown' ? 1 : -1) + S.suggest.length) % S.suggest.length; render(); }
      else if (ev.key === 'Enter') { ev.preventDefault(); pathEnter(); }
      else if (ev.key === 'Tab' && S.suggest.length && S.suggestIdx >= 0) { ev.preventDefault(); pathSuggest(S.suggest[S.suggestIdx] + '/'); render(); }
      else if (ev.key === 'Escape') { S.suggest = []; S.pathText = null; S.pathError = null; render(); }
    } else if (t.id === 'new-folder-input') {
      if (ev.key === 'Enter') { ev.preventDefault(); createFolder(); } else if (ev.key === 'Escape') { S.newFolder = null; render(); }
    } else if (t.closest && t.closest('#owner-list') && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); t.click(); }
    else if (ev.key === 'Escape') {
      if (S.form.pickerOpen) { S.form.pickerOpen = false; render(); } else if (S.crumbMenu) { S.crumbMenu = false; render(); } else if (S.sheet === 'open' && matchMedia('(max-width: 760px)').matches) { S.sheet = 'peek'; render(); }
    }
  });
  $('path-input').addEventListener('blur', (ev) => { ev.target.scrollLeft = ev.target.scrollWidth; });
  $('path-input').addEventListener('blur', () => setTimeout(() => { if (document.activeElement && document.activeElement.id === 'path-input') return; if (S.suggest.length || S.pathError) { S.suggest = []; S.pathError = null; render(); } }, 150));
  $('path-suggest').addEventListener('mousedown', (ev) => ev.preventDefault());
  $('sheet-grab').addEventListener('click', () => { S.sheet = S.sheet === 'open' ? 'peek' : 'open'; render(); });
  $('scrim').addEventListener('click', () => { S.sheet = 'peek'; render(); });

  /* ---------- state switcher (scaffold) ---------- */
  $('sw-body').innerHTML = SCREENS.map((s) => `<h4>${esc(s.label)}</h4>` + s.states.map((st) => `<a href="#screen=${s.id}&state=${st}" data-key="${s.id}/${st}">${esc(st.replace(/-/g, ' '))}</a>`).join('')).join('');
  $('sw-toggle').addEventListener('click', () => { const b = $('sw-body'); b.hidden = !b.hidden; $('sw-toggle').setAttribute('aria-expanded', String(!b.hidden)); });

  /* ---------- hash ---------- */
  function applyHash() {
    const p = new URLSearchParams(location.hash.slice(1));
    const sc = SCREENS.find((s) => s.id === slug(p.get('screen')));
    if (!sc) { preset('folder-browser', 'folder-with-repos-and-plain-folders'); render(); return; }
    const st = slug(p.get('state'));
    preset(sc.id, sc.states.includes(st) ? st : sc.states[0]);
    if (S.loading) later(() => { if (S.loading) { S.slow = true; render(); } }, 5000);
    render();
  }
  window.addEventListener('hashchange', applyHash);
  applyHash();
})();
