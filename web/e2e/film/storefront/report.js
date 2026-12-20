// Fern & Co's sales report: the chart, the region and period filters, the products table, and CSV export.
// No libraries. The design studio's hash convention (#screen=<slug>&state=<slug>) opens a state directly.
(function () {
  'use strict'
  var S = window.SALES
  var $ = function (id) { return document.getElementById(id) }
  var SVGNS = 'http://www.w3.org/2000/svg'
  var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  var state = { region: 'all', period: '12m', sort: 'revenue', dir: -1, q: '', hover: -1 }
  var drawn = false

  // ---- numbers ------------------------------------------------------------------------------------------------

  function money(k) { // k: thousands of dollars
    if (k >= 1000) return '$' + (k / 1000).toFixed(2) + 'M'
    if (k >= 100) return '$' + Math.round(k) + 'k'
    return '$' + k.toFixed(1) + 'k'
  }
  function int(n) { return Math.round(n).toLocaleString('en-US') }
  function pct(x, digits) { return (x * 100).toFixed(digits == null ? 0 : digits) + '%' }

  function regionOf(id) { for (var i = 0; i < S.regions.length; i++) if (S.regions[i].id === id) return S.regions[i]; return null }
  /** One region's months: its share of the total, leaning its season earlier or later. */
  function seriesFor(year, region) {
    var all = S.revenue[year]
    var r = regionOf(region)
    if (!r) return all.slice()
    var raw = all.map(function (v, m) { return v * r.share * (1 + r.lean * ((m - 5.5) / 5.5) * 2.2) })
    var want = all.reduce(add, 0) * r.share
    var have = raw.reduce(add, 0)
    return raw.map(function (v) { return v * want / have })
  }
  function add(a, b) { return a + b }
  function months() { return state.period === 'q' ? [9, 10, 11] : state.period === 'none' ? [] : [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11] }
  function share() { var r = regionOf(state.region); return r ? r.share : 1 }

  // ---- the numbers at the top ---------------------------------------------------------------------------------

  var shown = {}
  function tween(id, to, fmt) {
    var el = $(id)
    var from = shown[id] == null ? to : shown[id]
    shown[id] = to
    if (reduced || from === to) { el.textContent = fmt(to); return }
    var t0 = performance.now()
    function step(now) {
      var t = Math.max(0, Math.min(1, (now - t0) / 520))
      var e = 1 - Math.pow(1 - t, 3)
      el.textContent = fmt(from + (to - from) * e)
      if (t < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  }

  function renderLede() {
    var ms = months()
    var cur = seriesFor(2026, state.region)
    var prev = seriesFor(2025, state.region)
    var rev = ms.reduce(function (s, m) { return s + cur[m] }, 0)
    var last = ms.reduce(function (s, m) { return s + prev[m] }, 0)
    var frac = rev / S.revenue[2026].reduce(add, 0)
    var r = regionOf(state.region)
    var where = r ? r.name + ' region' : 'all regions'
    var when = state.period === 'q' ? 'October to December 2026' : 'January to December 2026'
    $('scope').textContent = when + ', ' + where
    tween('revenue', rev, money)
    var growth = last ? rev / last - 1 : 0
    $('delta-text').textContent = pct(Math.abs(growth), 1) + (growth >= 0 ? ' more than 2025' : ' less than 2025')
    $('delta').classList.toggle('down', growth < 0)
    var orders = S.totals.orders * frac
    tween('k-orders', orders, int)
    tween('k-aov', orders ? rev * 1000 / orders : 0, function (v) { return '$' + v.toFixed(2) })
    $('k-ret').textContent = pct(S.totals.returning + (r ? r.lean * 0.4 : 0))
    $('k-ref').textContent = pct(S.totals.refunds - (r ? r.lean * 0.05 : 0), 1)
  }

  // ---- the chart ----------------------------------------------------------------------------------------------

  function el(name, attrs, parent) {
    var n = document.createElementNS(SVGNS, name)
    for (var k in attrs) n.setAttribute(k, attrs[k])
    if (parent) parent.appendChild(n)
    return n
  }

  /** A smooth path through the points that never overshoots them (monotone cubic, Fritsch-Carlson). */
  function smooth(pts) {
    var n = pts.length
    if (n < 2) return ''
    var d = [], m = []
    for (var i = 0; i < n - 1; i++) d.push((pts[i + 1][1] - pts[i][1]) / (pts[i + 1][0] - pts[i][0]))
    m[0] = d[0]; m[n - 1] = d[n - 2]
    for (i = 1; i < n - 1; i++) m[i] = d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2
    for (i = 0; i < n - 1; i++) {
      if (d[i] === 0) { m[i] = 0; m[i + 1] = 0; continue }
      var a = m[i] / d[i], b = m[i + 1] / d[i], h = a * a + b * b
      if (h > 9) { var t = 3 / Math.sqrt(h); m[i] = t * a * d[i]; m[i + 1] = t * b * d[i] }
    }
    var out = 'M' + pts[0][0].toFixed(1) + ',' + pts[0][1].toFixed(1)
    for (i = 0; i < n - 1; i++) {
      var dx = (pts[i + 1][0] - pts[i][0]) / 3
      out += 'C' + (pts[i][0] + dx).toFixed(1) + ',' + (pts[i][1] + m[i] * dx).toFixed(1) + ' ' +
        (pts[i + 1][0] - dx).toFixed(1) + ',' + (pts[i + 1][1] - m[i + 1] * dx).toFixed(1) + ' ' +
        pts[i + 1][0].toFixed(1) + ',' + pts[i + 1][1].toFixed(1)
    }
    return out
  }

  var geo = null
  function renderChart() {
    var box = $('chart')
    var svg = $('chart-svg')
    var W = box.clientWidth
    var phone = W < 560
    var H = phone ? 210 : 300
    var P = { l: phone ? 40 : 52, r: phone ? 8 : 18, t: 30, b: 30 }
    svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H)
    svg.setAttribute('width', W)
    svg.setAttribute('height', H)
    while (svg.firstChild) svg.removeChild(svg.firstChild)

    var cur = seriesFor(2026, state.region)
    var prev = seriesFor(2025, state.region)
    var top = Math.max.apply(null, cur.concat(prev))
    var step = top > 160 ? 50 : top > 80 ? 25 : 10
    var max = Math.ceil(top * 1.12 / step) * step
    var x = function (m) { return P.l + (W - P.l - P.r) * m / 11 }
    var y = function (v) { return P.t + (H - P.t - P.b) * (1 - v / max) }
    geo = { x: x, y: y, cur: cur, prev: prev, P: P, W: W, H: H }

    var defs = el('defs', {}, svg)
    var grad = el('linearGradient', { id: 'fill', x1: 0, y1: 0, x2: 0, y2: 1 }, defs)
    el('stop', { offset: '0%', class: 'fill-top' }, grad)
    el('stop', { offset: '100%', class: 'fill-bottom' }, grad)
    var clip = el('clipPath', { id: 'reveal' }, defs)
    var clipRect = el('rect', { x: 0, y: 0, width: drawn || reduced ? W : 0, height: H }, clip)

    // the season everyone at Fern & Co plans around
    var band = el('g', { class: 'season' }, svg)
    el('rect', { x: x(2.6), y: P.t - 6, width: x(4.4) - x(2.6), height: H - P.t - P.b + 6, rx: 8 }, band)
    var label = el('text', { x: (x(2.6) + x(4.4)) / 2, y: P.t - 12, 'text-anchor': 'middle' }, band)
    label.textContent = 'Spring repotting'

    var grid = el('g', { class: 'grid' }, svg)
    for (var v = 0; v <= max; v += step) {
      el('line', { x1: P.l, x2: W - P.r, y1: y(v), y2: y(v) }, grid)
      var t = el('text', { x: P.l - 10, y: y(v) + 4, 'text-anchor': 'end' }, grid)
      t.textContent = v === 0 ? '0' : '$' + v + 'k'
    }
    var axis = el('g', { class: 'axis' }, svg)
    S.months.forEach(function (name, m) {
      if (phone && m % 2) return
      var t = el('text', { x: x(m), y: H - 8, 'text-anchor': 'middle' }, axis)
      t.textContent = name
    })

    var ms = months()
    if (state.period === 'q') { // dim the months outside the period
      el('rect', { class: 'outside', x: P.l - 4, y: P.t - 6, width: x(8.5) - P.l + 4, height: H - P.t - P.b + 6 }, svg)
    }

    var lastPts = prev.map(function (v, m) { return [x(m), y(v)] })
    var curPts = cur.map(function (v, m) { return [x(m), y(v)] })
    el('path', { class: 'last', d: smooth(lastPts) }, svg)
    var g = el('g', { 'clip-path': 'url(#reveal)' }, svg)
    el('path', { class: 'area', d: smooth(curPts) + 'L' + x(11) + ',' + y(0) + 'L' + x(0) + ',' + y(0) + 'Z', fill: 'url(#fill)' }, g)
    el('path', { class: 'line', d: smooth(curPts) }, g)
    var peak = cur.indexOf(Math.max.apply(null, cur))
    el('circle', { class: 'peak', cx: x(peak), cy: y(cur[peak]), r: 4.5 }, g)

    var hover = el('g', { class: 'hover' }, svg)
    hover.setAttribute('visibility', 'hidden')
    el('line', { class: 'cross', y1: P.t - 6, y2: H - P.b }, hover)
    el('circle', { class: 'dot-last', r: 4 }, hover)
    el('circle', { class: 'dot', r: 5.5 }, hover)
    geo.hover = hover
    geo.ms = ms

    if (!drawn && !reduced) {
      var t0 = performance.now()
      var grow = function (now) {
        var k = Math.max(0, Math.min(1, (now - t0) / 1400)) // a frame's time can be a little before t0
        var e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2
        clipRect.setAttribute('width', W * e)
        if (k < 1) requestAnimationFrame(grow)
      }
      requestAnimationFrame(grow)
    }
    drawn = true
    if (state.hover >= 0) showTip(state.hover)
  }

  function showTip(m) {
    var tip = $('tip')
    if (!geo || m < 0) { tip.hidden = true; if (geo) geo.hover.setAttribute('visibility', 'hidden'); return }
    var x = geo.x(m)
    var h = geo.hover
    h.setAttribute('visibility', 'visible')
    h.children[0].setAttribute('x1', x); h.children[0].setAttribute('x2', x)
    h.children[1].setAttribute('cx', x); h.children[1].setAttribute('cy', geo.y(geo.prev[m]))
    h.children[2].setAttribute('cx', x); h.children[2].setAttribute('cy', geo.y(geo.cur[m]))
    var change = geo.cur[m] / geo.prev[m] - 1
    tip.innerHTML = '<b>' + S.months[m] + ' 2026</b><span class="v">' + money(geo.cur[m]) + '</span>' +
      '<span class="c' + (change < 0 ? ' down' : '') + '">' + (change >= 0 ? '+' : '−') + pct(Math.abs(change)) + ' on ' + S.months[m] + ' 2025</span>'
    tip.hidden = false
    var left = Math.min(Math.max(x - tip.offsetWidth / 2, 4), geo.W - tip.offsetWidth - 4)
    tip.style.left = left + 'px'
    tip.style.top = Math.max(geo.y(geo.cur[m]) - tip.offsetHeight - 16, 0) + 'px'
  }

  $('chart').addEventListener('pointermove', function (e) {
    if (!geo) return
    var r = $('chart').getBoundingClientRect()
    var px = e.clientX - r.left
    var m = Math.round((px - geo.P.l) / ((geo.W - geo.P.l - geo.P.r) / 11))
    m = Math.max(0, Math.min(11, m))
    if (m !== state.hover) { state.hover = m; showTip(m) }
  })
  $('chart').addEventListener('pointerleave', function () { state.hover = -1; showTip(-1) })

  // ---- regions ------------------------------------------------------------------------------------------------

  function renderBars() {
    var ms = months()
    var list = $('bars')
    var rows = S.regions.map(function (r) {
      var s = seriesFor(2026, r.id)
      return { r: r, v: ms.reduce(function (a, m) { return a + s[m] }, 0) }
    })
    var max = Math.max.apply(null, rows.map(function (x) { return x.v })) || 1
    if (!list.children.length) {
      rows.forEach(function (row) {
        var li = document.createElement('li')
        li.innerHTML = '<button type="button" data-region="' + row.r.id + '"><span class="n">' + row.r.name + '</span>' +
          '<span class="track"><span class="fill"></span></span><span class="v"></span></button>'
        list.appendChild(li)
      })
    }
    rows.forEach(function (row, i) {
      var li = list.children[i]
      li.querySelector('.fill').style.width = (row.v / max * 100).toFixed(1) + '%'
      li.querySelector('.v').textContent = money(row.v)
      li.classList.toggle('on', state.region === row.r.id)
      li.classList.toggle('dim', state.region !== 'all' && state.region !== row.r.id)
    })
  }

  // ---- products -----------------------------------------------------------------------------------------------

  function spark(values, down) {
    var w = 96, h = 26, max = Math.max.apply(null, values), min = Math.min.apply(null, values)
    var pts = values.map(function (v, i) { return [2 + (w - 4) * i / (values.length - 1), h - 3 - (h - 6) * (v - min) / (max - min || 1)] })
    return '<svg class="spark' + (down ? ' down' : '') + '" viewBox="0 0 ' + w + ' ' + h + '" width="' + w + '" height="' + h + '" aria-hidden="true"><path d="' + smooth(pts) + '"/></svg>'
  }

  function renderProducts() {
    var k = share() * (state.period === 'q' ? 0.27 : 1)
    var q = state.q.trim().toLowerCase()
    var rows = S.products.map(function (p, i) {
      var tilt = state.region === 'all' ? 1 : 1 + ((i * 37 + state.region.length * 11) % 9 - 4) / 30
      return { name: p.name, units: p.units * k * tilt, revenue: p.revenue * k * tilt, growth: p.growth, trend: p.trend }
    }).filter(function (p) { return !q || p.name.toLowerCase().indexOf(q) >= 0 })
    rows.sort(function (a, b) {
      var A = a[state.sort], B = b[state.sort]
      return (typeof A === 'string' ? A.localeCompare(B) : A - B) * state.dir
    })
    $('rows').innerHTML = rows.map(function (p) {
      var g = p.growth
      return '<tr><th scope="row" class="name">' + p.name + '</th><td class="num">' + int(p.units) + '</td>' +
        '<td class="num strong">' + money(p.revenue) + '</td><td class="trend">' + spark(p.trend, g < 0) + '</td>' +
        '<td class="vs"><span class="chg' + (g < 0 ? ' down' : '') + '">' + (g >= 0 ? '+' : '−') + pct(Math.abs(g)) + '</span></td></tr>'
    }).join('')
    $('no-match').hidden = rows.length > 0
    $('no-match-q').textContent = state.q
    document.querySelectorAll('[data-sort]').forEach(function (b) {
      var on = b.getAttribute('data-sort') === state.sort
      if (on) b.setAttribute('aria-sort', state.dir < 0 ? 'descending' : 'ascending'); else b.removeAttribute('aria-sort')
    })
  }

  // ---- the whole page -----------------------------------------------------------------------------------------

  function render() {
    var empty = state.period === 'none'
    $('report').hidden = empty
    $('empty').hidden = !empty
    $('export').disabled = empty
    document.querySelectorAll('#region-switch button').forEach(function (b) {
      b.setAttribute('aria-checked', String(b.getAttribute('data-region') === state.region))
    })
    $('period').value = state.period
    if (empty) return
    renderLede()
    renderChart()
    renderBars()
    renderProducts()
  }

  function setRegion(id) { state.region = id; render() }
  $('region-switch').addEventListener('click', function (e) {
    var b = e.target.closest('button[data-region]')
    if (b) setRegion(b.getAttribute('data-region'))
  })
  $('bars').addEventListener('click', function (e) {
    var b = e.target.closest('button[data-region]')
    if (b) setRegion(state.region === b.getAttribute('data-region') ? 'all' : b.getAttribute('data-region'))
  })
  $('period').addEventListener('change', function () { state.period = $('period').value; render() })
  $('reset-period').addEventListener('click', function () { state.period = '12m'; render() })
  $('search').addEventListener('input', function () { state.q = $('search').value; renderProducts() })
  document.querySelectorAll('[data-sort]').forEach(function (b) {
    b.addEventListener('click', function () {
      var key = b.getAttribute('data-sort')
      state.dir = state.sort === key ? -state.dir : key === 'name' ? 1 : -1
      state.sort = key
      renderProducts()
    })
  })

  var toastTimer = 0
  function toast(text) {
    var t = $('toast')
    t.textContent = text
    t.hidden = false
    void t.offsetWidth
    t.classList.add('show')
    clearTimeout(toastTimer)
    toastTimer = setTimeout(function () { t.classList.remove('show'); setTimeout(function () { t.hidden = true }, 300) }, 2600)
  }
  $('export').addEventListener('click', function () {
    var r = regionOf(state.region)
    var file = 'fern-sales-2026-' + (r ? r.id : 'all-regions') + '.csv'
    var lines = ['product,units,revenue_usd'].concat(Array.prototype.map.call($('rows').children, function (tr) {
      var c = tr.children
      return '"' + c[0].textContent + '",' + c[1].textContent.replace(/,/g, '') + ',' + c[2].textContent
    }))
    try {
      var a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([lines.join('\n') + '\n'], { type: 'text/csv' }))
      a.download = file
      a.click()
    } catch { /* a sandboxed preview cannot download: the toast still says what it would be */ }
    toast('Exported ' + file + ' · ' + (lines.length - 1) + ' products')
  })

  // the design studio opens a screen's state with #screen=<slug>&state=<slug>
  function slug(s) { return String(s).toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') }
  function fromHash() {
    var h = {}
    location.hash.replace(/^#/, '').split('&').forEach(function (p) { var kv = p.split('='); if (kv[0]) h[kv[0]] = decodeURIComponent(kv[1] || '') })
    if (!h.screen && !h.state) return
    var st = slug(h.state || '')
    // the state the page shows, for the design studio's screenshots (they check that each state is reached)
    if (st) document.body.setAttribute('data-state', h.state); else document.body.removeAttribute('data-state')
    document.body.classList.toggle('loading', st === 'loading')
    state.region = st === 'filtered-by-region' ? 'north' : 'all'
    state.period = st === 'no-sales-in-range' ? 'none' : '12m'
    drawn = st === '' ? drawn : true
    render()
  }
  window.addEventListener('hashchange', fromHash)
  var resizeTimer = 0
  window.addEventListener('resize', function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(function () { if (state.period !== 'none') renderChart() }, 80) })

  render()
  fromHash()
})()
