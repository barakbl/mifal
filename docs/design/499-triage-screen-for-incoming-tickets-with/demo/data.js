/* Fake data for the triage demo. Shapes follow IssueDetail / IssueRow (number, title, body, url, state, labels,
   author, created_at, updated_at) plus the stored Haiku suggestion. No real people, repos or data. */
(function () {
  var NOW = '2026-12-08T10:30:00Z';
  function ago(min) { return new Date(Date.parse(NOW) - min * 60000).toISOString().replace('.000Z', 'Z'); }
  function ahead(min) { return new Date(Date.parse(NOW) + min * 60000).toISOString().replace('.000Z', 'Z'); }

  var boards = [
    { id: 'storefront', name: 'Storefront', repo: 'northwind-labs/storefront-web' },
    { id: 'checkout', name: 'Checkout & Payments', repo: 'northwind-labs/payments-api' },
    { id: 'mobile', name: 'Mobile app', repo: 'northwind-labs/mobile-app' },
    { id: 'platform', name: 'Platform & CI', repo: 'northwind-labs/platform-infra' },
    { id: 'design-system', name: 'Design system', repo: 'northwind-labs/storefront-web' },
    { id: 'docs', name: 'Docs & DX', repo: 'northwind-labs/platform-infra' },
    { id: 'growth', name: 'Growth experiments', repo: 'northwind-labs/storefront-web' }
  ];

  var repos = ['northwind-labs/storefront-web', 'northwind-labs/payments-api', 'northwind-labs/mobile-app',
    'northwind-labs/platform-infra'];

  var labels = ['bug', 'enhancement', 'regression', 'performance', 'security', 'accessibility', 'documentation',
    'flaky-test', 'needs-repro', 'good first issue', 'ui', 'dependencies'];

  var priorities = [
    { id: 'urgent', name: 'Urgent', hint: 'Breaks production or blocks a release' },
    { id: 'high', name: 'High', hint: 'Fix in the current cycle' },
    { id: 'normal', name: 'Normal', hint: 'The usual queue' },
    { id: 'low', name: 'Low', hint: 'Nice to have, waits behind the rest' }
  ];

  function issue(repo, number, title, body, author, minAgo, lbls, suggestion, status) {
    return {
      repo: repo, number: number, title: title, body: body,
      url: 'https://github.com/' + repo + '/issues/' + number,
      state: 'open', labels: lbls || [], author: author,
      created_at: ago(minAgo), updated_at: ago(Math.max(1, minAgo - 3)),
      suggestion: suggestion, suggestion_status: status || 'ok'
    };
  }
  function sug(board, confidence, reason, r1, c1, r2, c2) {
    return { board: board, confidence: confidence, reason: reason,
      runner_ups: [{ board: r1, confidence: c1 }, { board: r2, confidence: c2 }], computed_at: NOW };
  }

  var tickets = [
    issue(repos[1], 4821, 'Refund webhook retries forever when the PSP returns 409 Conflict',
      'Since the 3.14 release, the refund webhook handler keeps retrying when the payment provider answers 409. ' +
      'We saw 12k retries for one refund in the logs last night.\n\nExpected: stop after 5 attempts and mark the refund as needing attention.',
      'kestrel-dev', 14, ['bug'],
      sug('checkout', 0.91, 'Touches refund webhooks in payments-api; 8 of the last 10 webhook issues went to Checkout & Payments.',
        'platform', 0.06, 'storefront', 0.02)),
    issue(repos[0], 2207, 'Product grid jumps when lazy images load on slow 3G',
      'Cumulative layout shift on the category page is 0.41 on a throttled connection. Images have no reserved aspect ratio.',
      'juniper-qa', 47, ['performance'],
      sug('storefront', 0.78, 'Layout shift on a category page of storefront-web; the grid component is owned by the Storefront board.',
        'design-system', 0.17, 'growth', 0.03)),
    issue(repos[2], 918, 'Biometric login prompt shows twice after app resumes from background',
      'Android 15, Pixel 8. Put the app in the background for 30s, come back: Face unlock asks twice.',
      'orbit-tester', 95, [],
      null, 'unsure'),
    issue(repos[3], 1543, 'Nightly e2e job times out on the arm64 runner pool',
      'The nightly-e2e workflow hits the 60 min limit on arm64 only. x86 finishes in 22 min.',
      'pine-ops', 180, ['flaky-test'],
      sug('platform', 0.88, 'CI workflow timeout on a runner pool; platform-infra CI issues are triaged to Platform & CI.',
        'docs', 0.07, 'mobile', 0.03)),
    issue(repos[0], 2209, 'Button focus ring is invisible on the dark theme',
      'The focus outline uses the same colour as the dark background. Fails WCAG 2.4.7.',
      'maple-a11y', 220, ['accessibility', 'ui'],
      sug('design-system', 0.64, 'The focus ring comes from the shared Button token; accessibility fixes to tokens usually land on Design system.',
        'storefront', 0.29, 'growth', 0.04)),
    issue(repos[1], 4825, 'Support idempotency keys on POST /v2/payouts',
      '', null, 260, [],
      null, 'unavailable'),
    issue(repos[0], 2211,
      'Checkout summary overflows on narrow screens when the promo code is very long: ' +
      'PROMOCODE_WINTERSALE_2026_EXTRA_STACKABLE_WITH_LOYALTY_POINTS_AND_GIFT_CARDS_NOT_VALID_ON_SALE_ITEMS_OR_MARKETPLACE_SELLERS_' +
      'SEE_TERMS_AND_CONDITIONS_FOR_FULL_DETAILS_AND_REGIONAL_EXCLUSIONS_APPLY_IN_SOME_MARKETS_ONLY and the total column wraps under the item list',
      'Reported by support. The promo code string does not wrap, pushing the order total off screen at 360 px.',
      'cedar-support', 410, ['bug', 'ui'],
      sug('checkout', 0.57, 'Promo codes and order totals are part of the checkout flow, though the bug is in a storefront layout.',
        'storefront', 0.38, 'design-system', 0.04)),
    issue(repos[2], 921, 'Push notification deep link opens the home tab instead of the order',
      'Tapping "Your order shipped" opens Home. Expected: order detail for that order id.',
      'orbit-tester', 600, ['bug'],
      sug('mobile', 0.83, 'Deep-link routing in mobile-app; the Mobile app board owns navigation.', 'growth', 0.09, 'checkout', 0.05)),
    issue(repos[3], 1547, 'Document how to rotate the staging database credentials',
      'The runbook still mentions the old vault path. New hires get stuck on this.',
      'pine-ops', 1300, ['documentation'],
      null, 'slow'),
    issue(repos[0], 2214, 'A/B test: show delivery estimate on product cards',
      'Hypothesis: showing "Arrives Thu" on cards raises add-to-cart by 2%.',
      'fern-pm', 2900, ['enhancement'],
      sug('growth', 0.72, 'Framed as an A/B hypothesis with a conversion metric; experiments go to Growth experiments.',
        'storefront', 0.23, 'mobile', 0.02)),
    issue(repos[1], 4830, 'Bump pg driver to 8.13 to fix connection leak',
      'Upstream fixed a leak in pool.end(). We see slow growth of idle connections in production.',
      'dependabot-like', 4400, ['dependencies'],
      sug('platform', 0.52, 'A dependency bump in payments-api; past bumps were split between Platform & CI and Checkout & Payments.',
        'checkout', 0.44, 'docs', 0.02)),
    issue(repos[2], 925, 'Dark mode: order history dates are low-contrast grey',
      'Contrast ratio 2.9:1 on the dates in Order history.', 'maple-a11y', 8800, ['accessibility'],
      sug('mobile', 0.69, 'Screen in mobile-app; contrast fixes on native screens stay on the Mobile app board.',
        'design-system', 0.27, 'storefront', 0.02))
  ];

  /* Many items: 52 more untriaged issues, generated with stable values. */
  var topics = [
    ['Search results ignore the in-stock filter', 0, 'storefront'],
    ['Card payment fails with 3-D Secure on Safari 18', 1, 'checkout'],
    ['Crash when rotating the camera scanner', 2, 'mobile'],
    ['Terraform plan shows drift on the CDN bucket', 3, 'platform'],
    ['Tooltip component clips inside modals', 0, 'design-system'],
    ['Payout CSV export misses the fee column', 1, 'checkout'],
    ['Offline banner never hides after reconnect', 2, 'mobile'],
    ['Docker build cache is not reused between jobs', 3, 'platform'],
    ['API reference lists a removed endpoint', 3, 'docs'],
    ['Referral banner shows to logged-out users', 0, 'growth'],
    ['Wishlist count is stale after removing an item', 0, 'storefront'],
    ['Currency rounding differs between cart and invoice', 1, 'checkout'],
    ['Haptic feedback fires twice on add to cart', 2, 'mobile']
  ];
  var who = ['kestrel-dev', 'juniper-qa', 'orbit-tester', 'pine-ops', 'maple-a11y', 'cedar-support', 'fern-pm', null];
  var many = [];
  for (var i = 0; i < 52; i++) {
    var t = topics[i % topics.length];
    var repo = repos[t[1]];
    var conf = [0.84, 0.61, 0.47, 0.92, 0.73][i % 5];
    var noSug = i % 9 === 4;
    var others = boards.filter(function (b) { return b.id !== t[2]; });
    many.push(issue(repo, 5000 + i * 3, t[0] + (i >= topics.length ? ' (' + ['iOS', 'staging', 'EU region', 'v3 API'][i % 4] + ')' : ''),
      'Seen ' + (i % 6 + 2) + ' times this week.', who[i % who.length], 30 + i * 173, i % 3 ? ['bug'] : [],
      noSug ? null : sug(t[2], conf, 'Matches recent issues on the same area of ' + repo.split('/')[1] + '.',
        others[i % others.length].id, Math.round((1 - conf) * 70) / 100, others[(i + 2) % others.length].id, 0.02),
      noSug ? ['unsure', 'unavailable', 'slow'][i % 3] : 'ok'));
  }

  /* New issues that arrive while the screen is open (notification). */
  var incoming = [
    issue(repos[0], 2216, 'Cart badge shows 0 after signing in on a second device', 'Steps in the thread.', 'juniper-qa', 1, ['bug'],
      sug('storefront', 0.81, 'Cart state in storefront-web; session sync issues go to Storefront.', 'checkout', 0.12, 'mobile', 0.04)),
    issue(repos[1], 4833, 'Rate-limit the /v2/refunds endpoint per merchant', '', 'kestrel-dev', 2, ['security'],
      sug('checkout', 0.74, 'An endpoint of payments-api with a security label.', 'platform', 0.21, 'docs', 0.02))
  ];

  /* Recently triaged, with how long undo stays available (assumed 30 min). */
  function rec(t, board, priority, lbls, minAgo, undo, err) {
    return { repo: t[0], number: t[1], title: t[2], url: 'https://github.com/' + t[0] + '/issues/' + t[1],
      author: t[3], created_at: ago(minAgo + 240), board: board, priority: priority, labels: lbls,
      triaged_at: ago(minAgo), triaged_by: 'you', undo_until: minAgo < 30 ? ahead(30 - minAgo) : null,
      undo: undo || 'idle', undo_error: err || null, suggestion_used: board !== 'docs' };
  }
  var recent = [
    rec([repos[0], 2203, 'Newsletter signup form accepts an empty email', 'fern-pm'], 'growth', 'normal', ['bug'], 4),
    rec([repos[1], 4817, 'Payout schedule shows UTC instead of the merchant time zone', 'cedar-support'], 'checkout', 'high', ['bug', 'ui'], 11),
    rec([repos[3], 1540, 'Add a make target to reset the local database', 'pine-ops'], 'docs', 'low', ['enhancement'], 19),
    rec([repos[2], 915, 'Splash screen flickers on cold start', 'orbit-tester'], 'mobile', 'normal', ['ui'], 52),
    rec([repos[0], 2199, 'Sitemap misses the new collection pages', null], 'storefront', 'low', [], 140)
  ];

  var errors = {
    list: { status: 502, detail: 'GitHub API returned 502 Bad Gateway while listing issues for northwind-labs/payments-api.', retry_after_s: 20 },
    save: { status: 502, detail: 'Could not write the triage to GitHub: 502 Bad Gateway. Your choices are kept; nothing was saved.' },
    undo: { status: 409, detail: 'The issue was closed on GitHub after triage. Reopen it to undo.' }
  };

  var reasons = {
    unavailable: 'Haiku was unavailable when this issue arrived.',
    slow: 'Haiku took too long to answer, so no suggestion was stored.',
    unsure: 'Haiku was not sure enough to suggest a board.'
  };

  window.TRIAGE_DATA = { now: NOW, boards: boards, repos: repos, labels: labels, priorities: priorities,
    tickets: tickets, many: many, incoming: incoming, recent: recent, errors: errors, reasons: reasons, undo_minutes: 30 };
})();
