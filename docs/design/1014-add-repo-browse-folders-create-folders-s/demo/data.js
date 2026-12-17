/* Fake data for the Add repo demo. Shaped like PathEntry, AddRepoResult and the job steps.
   Nothing here is real: names, owners and repos are invented. */
(function () {
  const HOME = '/Users/orenk';
  const e = (name, rel, extra) => Object.assign({
    name, path: HOME + '/' + rel, display: '~/' + rel, is_git: false, github_name: null, repo_id: null, hidden: name.startsWith('.'),
  }, extra || {});

  const sandbox = [];
  const words = ['alpha', 'bench', 'canvas', 'delta', 'ember', 'fjord', 'grove', 'harbor', 'iris', 'juniper'];
  for (let i = 0; i < 62; i++) sandbox.push(e(`${words[i % 10]}-${String(i + 1).padStart(2, '0')}`, `dev/sandbox/${words[i % 10]}-${String(i + 1).padStart(2, '0')}`));

  const longSeg = 'migration-from-legacy-billing-system-to-the-new-invoicing-pipeline-phase-two';

  /** path (display) -> { entries | error } */
  const tree = {
    '~': { entries: [
      e('dev', 'dev'), e('work', 'work'), e('Desktop', 'Desktop'), e('Documents', 'Documents'), e('Downloads', 'Downloads'),
      e('notes', 'notes', { is_git: true, github_name: 'orenk/notes', repo_id: null }),
      e('.config', '.config'), e('.ssh', '.ssh'), e('.local', '.local'),
    ] },
    '~/dev': { entries: [
      e('budget-bot', 'dev/budget-bot', { is_git: true, github_name: 'orenk/budget-bot', repo_id: 'budget-bot' }),
      e('harbor-api', 'dev/harbor-api', { is_git: true, github_name: 'harbor-tools/harbor-api' }),
      e('trailmap', 'dev/trailmap', { is_git: true }),
      e('clients', 'dev/clients'), e('experiments', 'dev/experiments'), e('locked-vault', 'dev/locked-vault'),
      e('new-idea', 'dev/new-idea'), e('recipes-site', 'dev/recipes-site'), e('sandbox', 'dev/sandbox'),
      e('.cache', 'dev/.cache'),
    ] },
    '~/dev/budget-bot': { entries: [e('docs', 'dev/budget-bot/docs'), e('src', 'dev/budget-bot/src'), e('tests', 'dev/budget-bot/tests')] },
    '~/dev/budget-bot/src': { entries: [e('handlers', 'dev/budget-bot/src/handlers'), e('models', 'dev/budget-bot/src/models')] },
    '~/dev/harbor-api': { entries: [e('cmd', 'dev/harbor-api/cmd'), e('internal', 'dev/harbor-api/internal'), e('migrations', 'dev/harbor-api/migrations')] },
    '~/dev/trailmap': { entries: [e('app', 'dev/trailmap/app'), e('public', 'dev/trailmap/public')] },
    '~/dev/new-idea': { entries: [] },
    '~/dev/recipes-site': { entries: [e('assets', 'dev/recipes-site/assets'), e('config', 'dev/recipes-site/config'), e('pages', 'dev/recipes-site/pages')], files: 11 },
    '~/dev/experiments': { entries: [] },
    '~/dev/sandbox': { entries: sandbox },
    '~/dev/locked-vault': { error: { status: 500, code: 'unreadable', detail: "Permission denied: '/Users/orenk/dev/locked-vault'" } },
    '~/dev/clients': { entries: [e('northwind', 'dev/clients/northwind'), e('acme-portal', 'dev/clients/acme-portal', { is_git: true, github_name: 'lighthouse-labs/acme-portal', repo_id: 'acme-portal' })] },
    '~/dev/clients/northwind': { entries: [e('2026', 'dev/clients/northwind/2026')] },
    '~/dev/clients/northwind/2026': { entries: [e('q4', 'dev/clients/northwind/2026/q4')] },
    '~/dev/clients/northwind/2026/q4': { entries: [e(longSeg, `dev/clients/northwind/2026/q4/${longSeg}`)] },
    [`~/dev/clients/northwind/2026/q4/${longSeg}`]: { entries: [e('backend', `dev/clients/northwind/2026/q4/${longSeg}/backend`)] },
    [`~/dev/clients/northwind/2026/q4/${longSeg}/backend`]: { entries: [e('services', `dev/clients/northwind/2026/q4/${longSeg}/backend/services`), e('scripts', `dev/clients/northwind/2026/q4/${longSeg}/backend/scripts`)] },
    [`~/dev/clients/northwind/2026/q4/${longSeg}/backend/services`]: { entries: [] },
    '~/work': { entries: [
      e('ledger-sync', 'work/ledger-sync', { is_git: true, github_name: 'harbor-tools/ledger-sync', repo_id: 'ledger-sync' }),
      e('ops-runbooks', 'work/ops-runbooks', { is_git: true, github_name: 'harbor-tools/ops-runbooks', repo_id: 'ops-runbooks' }),
      e('archive', 'work/archive'),
    ] },
    '~/work/archive': { entries: [] },
    '~/Desktop': { entries: [] }, '~/Documents': { entries: [e('taxes-2026', 'Documents/taxes-2026')], files: 34 },
    '~/Downloads': { entries: [], files: 212 },
    '~/notes': { entries: [e('daily', 'notes/daily')] },
    '~/.ssh': { entries: [] }, '~/.local': { entries: [e('share', '.local/share')] },
    '~/dev/.cache': { entries: [] },
    '~/.config': { entries: [e('gh', '.config/gh'), e('mifal', '.config/mifal')] },
  };

  const refused = { status: 403, code: 'outside_home', detail: "'/etc/nginx' is outside your home folder (/Users/orenk). Browsing is limited to ~." };

  const shortcuts = [
    { label: 'Home', display: '~' },
    { label: 'Last repo folder', display: '~/dev' },
    { label: 'clients', display: '~/dev/clients', hint: 'parent of acme-portal' },
    { label: 'work', display: '~/work', hint: 'parent of 2 repos' },
  ];

  const owners = [
    { login: 'orenk', kind: 'user', name: 'Oren K.' },
    { login: 'harbor-tools', kind: 'org', name: 'Harbor Tools' },
    { login: 'lighthouse-labs', kind: 'org', name: 'Lighthouse Labs' },
  ];

  const settings = { last_owner: 'orenk', last_visibility: 'private', last_parent: '~/dev' };

  const longWord = 'Internaltoolingmonorepoforthelighthouselabsdesignsystemtokensiconsandreactcomponentswithstorybookvisualregressionsnapshotsandautomatedreleasenotesgeneratedfromconventionalcommitsacrosseverypackageintheworkspaceincludingthelegacyangularwrappersthatarestillusedbythebillingdashboardandtheinternaladminconsoleuntiltheq3migrationlands';

  const ghRepos = [
    { full_name: 'orenk/budget-bot', private: true, description: 'Telegram bot that sorts card spending into envelopes.', pushed_at: '2026-12-17T08:41:00Z', repo_id: 'budget-bot' },
    { full_name: 'harbor-tools/harbor-api', private: true, description: 'Booking API for marina berths.', pushed_at: '2026-12-16T19:05:00Z', repo_id: null },
    { full_name: 'lighthouse-labs/acme-portal', private: true, description: 'Customer portal for the Acme pilot.', pushed_at: '2026-12-15T11:30:00Z', repo_id: 'acme-portal' },
    { full_name: 'harbor-tools/harbor-web', private: false, description: 'Public site and berth map.', pushed_at: '2026-12-14T16:22:00Z', repo_id: null },
    { full_name: 'orenk/dotfiles', private: false, description: null, pushed_at: '2026-12-10T07:58:00Z', repo_id: null },
    { full_name: 'lighthouse-labs/design-system', private: true, description: longWord, pushed_at: '2026-12-08T13:10:00Z', repo_id: null },
    { full_name: 'orenk/notes', private: true, description: 'Markdown notes, synced.', pushed_at: '2026-11-29T21:47:00Z', repo_id: null },
    { full_name: 'harbor-tools/tide-tables', private: false, description: 'Tide predictions as a tiny JSON API.', pushed_at: '2026-11-21T10:03:00Z', repo_id: null },
  ];

  const reviewFiles = [
    { path: 'README.md', size: 2140 },
    { path: 'package.json', size: 1302 },
    { path: 'pages/index.html', size: 8120 },
    { path: 'pages/recipe.html', size: 6400 },
    { path: 'assets/css/site.css', size: 14200 },
    { path: 'assets/js/search.js', size: 5230 },
    { path: 'assets/img/hero.jpg', size: 412000 },
    { path: '.env', size: 214, flag: 'secret', reason: 'STRIPE_SECRET_KEY=sk_live_… looks like a live API key' },
    { path: 'config/firebase-adminsdk.json', size: 2310, flag: 'secret', reason: 'Contains "private_key": a service account key' },
    { path: 'config/site.yaml', size: 640 },
    { path: 'assets/video/intro-cut-final.mov', size: 224395264, flag: 'big', reason: '214 MB: GitHub refuses files over 100 MB' },
  ];

  const stepDefs = [
    { key: 'folder', label: 'Folder', detail: '~/dev/new-idea' },
    { key: 'git_init', label: 'git init', detail: 'branch main' },
    { key: 'starter', label: 'Starter files', detail: 'README.md, .gitignore (Node), LICENSE (MIT)' },
    { key: 'gh_create', label: 'gh repo create', detail: 'orenk/new-idea · private' },
    { key: 'commit', label: 'Commit', detail: '"Initial commit" · 3 files' },
    { key: 'push', label: 'Push', detail: 'origin main' },
    { key: 'add', label: 'Add to mifal', detail: 'as new-idea' },
  ];

  const pushError = {
    status: 502, code: 'push_failed',
    detail: "remote: Permission to orenk/new-idea.git denied to orenk.\nfatal: unable to access 'https://github.com/orenk/new-idea.git/': The requested URL returned error: 403",
    next: 'Run gh auth refresh -s repo, then Retry from here. Nothing was deleted.',
  };

  const addResult = { repo: { id: 'new-idea', name: 'new-idea', path: HOME + '/dev/new-idea' }, explore_run: null, notes: ['No explorer yet: it runs after the first merged PR.'] };

  const planner = [
    { who: 'you', text: 'A small app to track which spices I have at home and suggest recipes from recipes-site that use them.' },
    { who: 'planner', text: 'Got it. First ticket: a pantry list you can add to from your phone, stored locally. Recipe matching comes after. Should it work offline?' },
    { who: 'you', text: 'Yes, offline first.' },
  ];

  window.DATA = { HOME, tree, refused, shortcuts, owners, settings, ghRepos, reviewFiles, stepDefs, pushError, addResult, planner, longSeg };
})();
