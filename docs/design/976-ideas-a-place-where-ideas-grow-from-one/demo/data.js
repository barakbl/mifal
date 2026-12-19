/* Fake data for the Ideas demo. Shapes follow mifal's types (BoardCard, BrainNoteVersion, BrainAskChat). Nothing here is real. */
(function () {
  const REPO = 'acme/storefront';

  const MATURITIES = [
    { id: 'spark', label: 'Spark', hint: 'One line, just caught' },
    { id: 'shaping', label: 'Shaping', hint: 'Notes, brief, grill' },
    { id: 'ready', label: 'Ready', hint: 'Brief you confirmed' },
    { id: 'in_work', label: 'In work', hint: 'Ticket on a board' },
    { id: 'closed', label: 'Closed', hint: 'Kept and searchable' },
  ];
  const STATUSES = [
    { id: 'active', label: 'Active' },
    { id: 'needs_you', label: 'Needs you' },
    { id: 'parked', label: 'Parked' },
  ];
  const STARTER_TAGS = ['ui', 'feature', 'architecture', 'app', 'infra', 'bug', 'research'];

  const showcaseBrief = {
    problem: 'Returning customers rebuy the same groceries every week but have to find each product again. 38% of repeat orders in November had 5 or more items identical to a previous order.',
    who: 'Repeat shoppers on the phone app (62% of repeat orders), mostly on their weekly shop.',
    shape: 'A "Reorder" button on each past order in Order history. It fills the cart with the items still in stock at today\'s price and lists what it could not add, with a similar product to swap in.',
    scope: 'In: Order history on web and app, out-of-stock handling, price change notice. Out: subscriptions, scheduled reorders, reorder from email.',
    questions: ['Do we keep the old order\'s quantities or ask once?'],
    risks: ['Prices changed since the old order: the cart must show the new total before checkout.', 'Overlaps with ticket #98 (Order history redesign): build on its new layout.'],
  };

  const showcaseVersions = [
    { commit: 'v4', version: 4, date: '2026-12-18T16:40:00Z', msg: 'Edited by you: scope adds the app', by: 'you', diff: '- In: Order history on web, out-of-stock handling.\n+ In: Order history on web and app, out-of-stock handling, price change notice.' },
    { commit: 'v3', version: 3, date: '2026-12-17T10:12:00Z', msg: 'Review findings applied (overlap with #98, price risk)', by: 'review', diff: '+ Prices changed since the old order: the cart must show the new total before checkout.\n+ Overlaps with ticket #98 (Order history redesign): build on its new layout.' },
    { commit: 'v2', version: 2, date: '2026-12-16T19:03:00Z', msg: 'Updated after a normal grill (8 answers)', by: 'grill', diff: '- A button that copies an old order into the cart.\n+ A "Reorder" button on each past order. It fills the cart with the items still in stock at today\'s price and lists what it could not add, with a similar product to swap in.\n- Open: what about out-of-stock items?\n+ Out: subscriptions, scheduled reorders, reorder from email.' },
    { commit: 'v1', version: 1, date: '2026-12-15T08:21:00Z', msg: 'First version from your notes', by: 'ai', diff: '+ Problem: repeat shoppers rebuild the same cart every week.\n+ Shape: a button that copies an old order into the cart.\n+ Open: what about out-of-stock items?' },
  ];

  function idea(o) {
    return Object.assign({
      repo: REPO, notes: [], status: 'active', ready_suggested: false, tags: [], source: { kind: 'page' },
      brief: null, brief_versions: [], files: [], sketch: false, links: [], ticket: null, tickets: [],
      closed: null, costs: [], total_cost_usd: 0, updated_at: o.created_at,
    }, o);
  }

  const ideas = [
    idea({ id: 'idea_01JF5R2K', title: 'One-tap reorder from the order history', maturity: 'shaping', tags: ['feature', 'ui'],
      created_at: '2026-12-15T08:14:00Z', updated_at: '2026-12-18T16:40:00Z', source: { kind: 'telegram', detail: 'voice note, 15 Dec 08:14', transcript: 'idea: people reorder the same groceries every week, give them a reorder button on old orders' },
      notes: [
        { at: '2026-12-15T08:14:00Z', text: 'people reorder the same groceries every week, give them a reorder button on old orders', via: 'Telegram voice' },
        { at: '2026-12-15T21:02:00Z', text: 'Checked analytics: 38% of repeat orders in Nov had 5+ identical items.', via: 'page' },
        { at: '2026-12-16T18:40:00Z', text: 'Maybe swap out-of-stock items for the closest match? Ask Dana from support how often people complain.', via: 'page' },
      ],
      brief: showcaseBrief, brief_versions: showcaseVersions.slice(1),
      files: [
        { name: 'order-history-mock.png', kind: 'image', size: '412 KB', tone: 'a' },
        { name: 'reorder-flow.png', kind: 'image', size: '238 KB', tone: 'b' },
        { name: 'nov-repeat-orders.csv', kind: 'file', size: '86 KB' },
      ],
      sketch: true,
      links: [
        { kind: 'ticket', ref: '#98', title: 'Order history redesign', state: 'open' },
        { kind: 'brain', ref: 'gotchas/cart-price-snapshot', title: 'Cart keeps the price at add time' },
        { kind: 'idea', ref: 'idea_01JF4M8A', title: 'Saved carts should survive logging out' },
        { kind: 'url', ref: 'baymard.com/blog/reorder-ux', title: 'Reorder UX research' },
      ],
      costs: [{ kind: 'Brief v1', usd: 0.06 }, { kind: 'Grill (normal)', usd: 0.82 }, { kind: 'Review', usd: 0.54 }, { kind: 'Chat (3 answers)', usd: 0.21 }],
      total_cost_usd: 1.63 }),
    idea({ id: 'idea_01JF4M8A', title: 'Saved carts should survive logging out on another device', maturity: 'spark', tags: ['feature'], created_at: '2026-12-18T21:33:00Z' }),
    idea({ id: 'idea_01JF6B1C', title: 'Dark mode for the order confirmation emails?', maturity: 'spark', tags: ['ui'], created_at: '2026-12-19T07:50:00Z', source: { kind: 'telegram', detail: 'text, 19 Dec 07:50' } }),
    idea({ id: 'idea_01JF6C9Z', title: 'check webhook retries??', maturity: 'spark', created_at: '2026-12-19T09:02:00Z', source: { kind: 'header', detail: 'quick add on Board' } }),
    idea({ id: 'idea_01JF3LNG', title: 'Stripe sends the same webhook twice within one second and we create two fulfilment jobs; logs show PaymentIntentSucceededWebhookIdempotencyKeyCollisionInFulfilmentQueueWorkerRetryPath on every duplicate, which then trips the stock counter, refunds the second charge by hand and pages whoever is on call at three in the morning for something we could have caught at the door', maturity: 'spark', tags: ['bug', 'infra'], created_at: '2026-12-17T03:12:00Z', source: { kind: 'run', detail: 'run #118, step Tests', ref: '#118' } }),
    idea({ id: 'idea_01JF2BKC', title: 'Bulk edit prices from a CSV upload', maturity: 'spark', tags: ['feature', 'app'], created_at: '2026-12-14T11:20:00Z', source: { kind: 'claude', detail: 'mifal idea add, from Claude Code' } }),
    idea({ id: 'idea_01JF6AB2', title: 'Abandoned cart nudge after 24 hours', maturity: 'spark', tags: ['feature'], created_at: '2026-12-19T08:30:00Z', source: { kind: 'surprise', detail: 'Surprise me, round of 19 Dec (medium)' } }),
    idea({ id: 'idea_01JEZ7QW', title: 'Move image resizing out of the request path', maturity: 'shaping', tags: ['architecture', 'infra'], created_at: '2026-12-10T14:00:00Z', updated_at: '2026-12-16T10:00:00Z',
      source: { kind: 'run', detail: 'run #112 timed out on /products', ref: '#112' }, brief: { problem: 'Product pages time out when a large image is resized on first view.' }, total_cost_usd: 0.48, costs: [{ kind: 'Review', usd: 0.48 }] }),
    idea({ id: 'idea_01JF0XG7', title: 'Gift cards that work across both stores', maturity: 'shaping', tags: ['feature', 'research'], created_at: '2026-12-11T09:00:00Z', status: 'parked', total_cost_usd: 0.31 }),
    idea({ id: 'idea_01JF1SRT', title: 'Search typo tolerance ("bananna" finds bananas)', maturity: 'shaping', tags: ['research'], created_at: '2026-12-12T16:40:00Z', files: [{ name: 'zero-results-queries.csv', kind: 'file', size: '1.2 MB' }], total_cost_usd: 0.74 }),
    idea({ id: 'idea_01JEY4DE', title: 'Show the delivery estimate on the product page', maturity: 'shaping', ready_suggested: true, status: 'needs_you', tags: ['ui', 'feature'], created_at: '2026-12-08T10:10:00Z', updated_at: '2026-12-18T12:00:00Z',
      brief: { problem: 'Shoppers leave to check delivery dates.' }, total_cost_usd: 1.12 }),
    idea({ id: 'idea_01JEW1RL', title: 'Rate-limit the coupon endpoint', maturity: 'ready', tags: ['infra', 'bug'], created_at: '2026-12-05T13:00:00Z', total_cost_usd: 0.92, brief: { problem: 'Bots brute-force coupon codes.' } }),
    idea({ id: 'idea_01JEV0AA', title: 'Empty state for a brand-new store dashboard', maturity: 'ready', tags: ['ui'], created_at: '2026-12-04T09:30:00Z', total_cost_usd: 0.66, brief: { problem: 'New merchants see a blank page.' } }),
    idea({ id: 'idea_01JETT3B', title: 'Address autocomplete at checkout', maturity: 'in_work', tags: ['feature', 'ui'], created_at: '2026-12-01T09:00:00Z', updated_at: '2026-12-18T15:20:00Z',
      ticket: { number: 123, state: 'open', column: 'In review', step: 'pr', pr: 131 }, total_cost_usd: 2.41, brief: { problem: '14% of checkouts fail on a mistyped address.' } }),
    idea({ id: 'idea_01JES9WX', title: 'Wishlist sharing with friends and family', maturity: 'in_work', tags: ['feature'], created_at: '2026-11-28T09:00:00Z',
      tickets: [
        { number: 141, title: 'Wishlist: data model and share links', state: 'closed', column: 'Done', step: 'merged' },
        { number: 142, title: 'Wishlist: share page on web', state: 'open', column: 'In progress', step: 'running' },
        { number: 143, title: 'Wishlist: share sheet in the app', state: 'open', column: 'Ready', step: 'queued' },
      ], total_cost_usd: 3.08 }),
    idea({ id: 'idea_01JER2PK', title: 'Flaky checkout e2e test on Safari', maturity: 'in_work', tags: ['bug'], created_at: '2026-11-30T09:00:00Z', ticket: { number: 127, state: 'open', column: 'In progress', step: 'running' }, total_cost_usd: 0.35, source: { kind: 'follow_up', detail: 'Save as idea on follow-up F-31' } }),
    idea({ id: 'idea_01JEM5GQ', title: 'Move the storefront API to GraphQL', maturity: 'closed', tags: ['architecture'], created_at: '2026-11-12T09:00:00Z', closed: { at: '2026-12-02T10:00:00Z', reason: 'Not before v2: REST covers what the app needs, and Review put the effort at 9+ runs.' }, total_cost_usd: 1.95 }),
    idea({ id: 'idea_01JEQ8LP', title: 'Loyalty points on every order', maturity: 'closed', tags: ['feature'], created_at: '2026-12-13T09:00:00Z', source: { kind: 'surprise', detail: 'Surprise me · Not this' }, closed: { at: '2026-12-13T09:05:00Z', reason: 'Tried it in 2025, margins too thin.' } }),
  ];

  /* 200 ideas for the many-items state */
  const verbs = ['Speed up', 'Simplify', 'Rethink', 'Add filters to', 'Cache', 'Explain', 'Localise', 'Fix flicker in', 'Add undo to', 'Paginate', 'Log errors in', 'Test', 'Shorten', 'Add search to', 'Measure'];
  const things = ['the product grid', 'order history', 'the coupon form', 'checkout step 2', 'the admin order list', 'refund emails', 'the store switcher', 'stock sync', 'the shipping calculator', 'image uploads', 'the cart drawer', 'review moderation', 'the returns page', 'gift messages', 'the sitemap'];
  const many = [];
  for (let i = 0; i < 200; i++) {
    const m = MATURITIES[[0, 0, 0, 1, 1, 2, 3, 4, 4, 0][i % 10]].id;
    const t1 = STARTER_TAGS[i % 7], t2 = STARTER_TAGS[(i * 3 + 2) % 7];
    const d = new Date(Date.UTC(2026, 11, 19) - i * 3.6e6 * 9);
    many.push(idea({
      id: 'idea_gen' + String(i).padStart(3, '0'),
      title: verbs[i % verbs.length] + ' ' + things[(i * 7) % things.length],
      maturity: m, tags: i % 4 === 0 ? [t1] : [t1, t2], created_at: d.toISOString(),
      status: i % 13 === 0 ? 'needs_you' : i % 9 === 0 ? 'parked' : 'active',
      ticket: m === 'in_work' ? { number: 200 + i, state: 'open', column: 'In progress', step: 'running' } : null,
      total_cost_usd: m === 'spark' ? 0 : Math.round((i % 17) * 13 + 20) / 100,
    }));
  }

  const grill = {
    depths: [
      { id: 'quick', label: 'Quick', q: '3–4 questions', usd: '~$0.30' },
      { id: 'normal', label: 'Normal', q: '8 questions', usd: '~$0.80' },
      { id: 'deep', label: 'Deep', q: '15+ questions, reads the code', usd: '~$2.10' },
    ],
    question: {
      n: 3, of: 8,
      text: 'An item from the old order is out of stock. What should Reorder do?',
      why: 'The brief says "items still in stock" but not what the shopper sees for the rest. Support logged 41 out-of-stock complaints last month.',
      options: ['Skip it and list it under the cart', 'Swap in the closest match, marked "swapped"', 'Stop and ask before adding anything'],
      recommended: 1,
    },
    answered: [
      { q: 'Who is this for first: web or app shoppers?', a: 'App first, web the same week.' },
      { q: 'Keep the old quantities?', a: 'Yes, editable in the cart.' },
    ],
  };

  const review = {
    cost: 0.54,
    value: { level: 'High', why: 'Repeat orders are 61% of revenue; this shortens the weekly shop.' },
    effort: { level: 'Medium', why: 'About 2 runs: one for the API, one for the app and web buttons.' },
    risk: { level: 'medium', why: 'Price changes between orders can surprise shoppers at checkout.' },
    findings: [
      { id: 'f1', kind: 'overlap', title: 'Overlaps ticket #98 Order history redesign', body: '#98 is open on Development and rebuilds the order rows this button lives on.', ref: '#98', action: 'Link' },
      { id: 'f2', kind: 'overlap', title: 'Close to idea "Saved carts should survive logging out"', body: 'Both restore a cart from history. Not a duplicate, but they share the cart restore code.', ref: 'idea_01JF4M8A', action: 'Link' },
      { id: 'f3', kind: 'code', title: 'The cart keeps the price at add time', body: 'Brain note gotchas/cart-price-snapshot: src/cart/add.ts stores the price. Reorder must re-price.', ref: 'gotchas/cart-price-snapshot' },
      { id: 'f4', kind: 'missing', title: 'Missing: discontinued products', body: 'Out of stock is covered, products removed from the catalogue are not.' },
    ],
  };

  const chat = {
    examples: ['What is the smallest version I could ship this week?', 'Which files would this touch?', 'Write acceptance criteria a run can meet', 'What could go wrong on the app?'],
    messages: [
      { role: 'user', text: 'Which files would this touch?' },
      { role: 'assistant', text: 'Mostly three places: src/orders/OrderRow.tsx for the button, src/cart/add.ts to add many items at the current price, and api/orders/reorder.ts (new). The app reuses the same endpoint from app/screens/OrderHistory.tsx.', cost: 0.07 },
      { role: 'user', text: 'Make the scope smaller so it fits one run.' },
    ],
    proposal: {
      section: 'Scope', cost: 0.09,
      before: 'In: Order history on web and app, out-of-stock handling, price change notice.',
      after: 'In: Order history on web, out-of-stock items listed under the cart, price change notice. Next: the app button (second run).',
    },
  };

  const surprise = {
    cost: 0.62, focusExample: 'something for onboarding',
    round1: [
      { id: 'c1', size: 'small', title: 'Show a "back in stock" date on sold-out products', problem: 'Shoppers on a sold-out product page leave with no idea when to come back. 9% of product views last week were of sold-out items.',
        shape: 'Read the restock date the warehouse feed already sends and show "Back around 3 Jan" under the price. Hide it when the feed has no date.',
        risk: 'low', riskWhy: 'Read-only, one component, the data is already synced.',
        good: 'Uses data we already pay for. Small, testable, visible.', bad: 'Feed dates slip; a wrong date can annoy more than none.', ugly: 'Two warehouses disagree on dates for the same SKU.',
        evidence: [{ kind: 'follow_up', ref: 'F-22', title: 'Support: "when is it back?" tickets up 30%' }, { kind: 'brain', ref: 'inventory/restock-feed', title: 'Restock feed fields' }, { kind: 'file', ref: 'src/pages/product/[slug].tsx', title: 'Product page' }],
        board: 'Development', runUsd: 3 },
      { id: 'c2', size: 'medium', title: 'Guest checkout remembers the address with a magic link', problem: 'Guests type their address on every order; 44% of guests order again within 60 days and most never sign up.',
        shape: 'After a guest order, email a link that saves the address on this device. Next checkout fills it in. No account, no password.',
        risk: 'medium', riskWhy: 'Touches checkout and email; needs a token that expires.',
        good: 'Faster repeat guest checkout without forcing sign-up.', bad: 'One more email; some will see it as spam.', ugly: 'Shared family devices could fill in the wrong address.',
        evidence: [{ kind: 'run', ref: 'run #104', title: 'Failed: checkout form state lost on back' }, { kind: 'ticket', ref: '#87', title: 'Guest checkout analytics (closed)' }, { kind: 'file', ref: 'src/checkout/AddressForm.tsx', title: 'Address form' }, { kind: 'idea', ref: 'idea_01JETT3B', title: 'Address autocomplete at checkout' }],
        board: 'Development', runUsd: 6 },
      { id: 'c3', size: 'bold', title: 'Split shipments: one order ships from two warehouses', problem: 'Orders with one item missing in the nearest warehouse wait for a transfer: 3.2 days longer on average, and most cancellations happen then.',
        shape: 'At checkout, split the order by warehouse and show two delivery dates. Payment stays one charge; fulfilment gets two jobs.',
        risk: 'high', riskWhy: 'Changes the order model, fulfilment and refunds at once.',
        good: 'Cuts the slowest orders by days; a real edge over competitors.', bad: 'Two parcels cost more to ship; margins drop on small orders.', ugly: 'Partial refunds and returns across two shipments are a rabbit hole.',
        evidence: [{ kind: 'brain', ref: 'architecture/order-model', title: 'Order has one fulfilment job' }, { kind: 'merge', ref: 'PR #120', title: 'Second warehouse added (merged 9 Dec)' }, { kind: 'ticket', ref: '#101', title: 'Delivery promise accuracy (open)' }],
        board: 'Architecture', runUsd: 11 },
    ],
    round2: [
      { id: 'c4', size: 'small', title: 'Keyboard shortcuts in the admin order list', problem: 'Staff process 300+ orders a day with the mouse.', shape: 'J/K to move, E to mark shipped, / to search.', risk: 'low', riskWhy: 'Admin only, additive.', good: 'Saves staff minutes every day.', bad: 'Hidden unless shown.', ugly: 'Clashes with screen readers if done carelessly.', evidence: [{ kind: 'follow_up', ref: 'F-40', title: 'Staff: order list is slow to work through' }], board: 'Development', runUsd: 2 },
      { id: 'c5', size: 'medium', title: 'Price drop alerts on wishlist items', problem: 'Wishlists are made and forgotten.', shape: 'A daily job compares wishlist prices and sends one digest email.', risk: 'medium', riskWhy: 'New job and email template.', good: 'Brings shoppers back with a reason.', bad: 'Depends on wishlist sharing (#142) landing.', ugly: 'Price flapping sends noisy alerts.', evidence: [{ kind: 'ticket', ref: '#142', title: 'Wishlist share page (in progress)' }], board: 'Development', runUsd: 5 },
      { id: 'c6', size: 'bold', title: 'Offline-first cart in the app', problem: 'Shoppers in the supermarket lose the cart when signal drops.', shape: 'Keep the cart on the device and sync on reconnect.', risk: 'high', riskWhy: 'Sync conflicts with web carts.', good: 'App works in basements and trains.', bad: 'Big change for the app state code.', ugly: 'Conflicts between two devices.', evidence: [{ kind: 'run', ref: 'run #109', title: 'App cart test flaky on slow network' }], board: 'Architecture', runUsd: 12 },
    ],
  };

  const triage = {
    one: [{ title: 'Reorder a past order in one tap (web)', labels: ['feature', 'ui'], board: 'Development',
      body: '## Problem\nRepeat shoppers rebuild the same cart every week. 38% of repeat orders in November had 5+ identical items.\n\n## Solution\nA **Reorder** button on each past order in Order history fills the cart with the items still in stock, at today\'s price, and lists what it could not add.\n\n## Acceptance criteria\n- [ ] Each past order shows a Reorder button\n- [ ] In-stock items are added with their old quantity at the current price\n- [ ] Out-of-stock items are listed under the cart with a similar product\n- [ ] The cart shows "Prices changed" when the total differs\n\n## Images\norder-history-mock.png · reorder-flow.png\n\nFrom idea [One-tap reorder](mifal://ideas/idea_01JF5R2K) · builds on #98' }],
    several: [
      { title: 'Reorder: API endpoint that re-prices a past order', labels: ['feature'], board: 'Development' },
      { title: 'Reorder: button and out-of-stock list on web', labels: ['feature', 'ui'], board: 'Development' },
      { title: 'Reorder: button in the app Order history', labels: ['app', 'ui'], board: 'Development' },
    ],
    created: [151, 152, 153],
    questions: [
      { id: 'q1', text: 'Should Reorder skip items that are out of stock, or add them as back-ordered?', choice: 'ask', answer: '', constraint: '' },
      { id: 'q2', text: 'Does Reorder keep the old price when the product went on sale since?', choice: 'ask', answer: '', constraint: '' },
      { id: 'q3', text: 'Where does the button sit on the 360 px Order history card?', choice: 'ask', answer: '', constraint: '' },
    ],
  };

  const ask = {
    q: 'what did I decide about GraphQL?',
    answer: 'You closed it on 2 Dec: REST covers what the app needs, and Review put the effort at 9+ runs. It is parked until v2. A related open idea moves image resizing out of the request path, which was one of the reasons GraphQL came up.',
    links: ['idea_01JEM5GQ', 'idea_01JEZ7QW'], cost: 0.03,
  };

  const errors = {
    capture: 'Could not save: the repo database is locked by a running migration. Your text is kept here. Try again in a few seconds.',
    grill: 'The grill stopped at question 4: the model returned an empty answer twice. Your 3 answers are saved. $0.31 spent.',
    review: 'Review failed: the critic timed out after 120 s while reading 41 files. Nothing changed. $0.12 spent.',
    chat: 'No answer: the request was cancelled because the 5-hour usage limit was reached. It resets at 14:00.',
    upload: 'checkout-screen-recording.mov is 312 MB. Files up to 25 MB can be attached; trim the video or add a link instead.',
    surprise: 'Surprise me failed while the critic graded the cards (rate limited). Nothing was saved. $0.41 spent on the proposal.',
    github: 'GitHub said 403: the token cannot create issues in acme/storefront (needs issues: write). Nothing was created; the brief is unchanged.',
  };

  window.DATA = { REPO, MATURITIES, STATUSES, STARTER_TAGS, ideas, many, grill, review, chat, surprise, triage, ask, errors, showcaseVersions };
})();
