/* mifal review bar: copied into every published demo (docs/design-studio.md, "Published demos"). A tester pins comments on
 * elements or on the whole screen, rates the demo and downloads one JSON file (schema 1) to send back. Classic script, no
 * network: comments live in localStorage under `mifal-review:<slug>:<option>:<version>` and leave only as the downloaded file.
 * The demo's identity comes from `mifal-demo.js` (a classic script that sets window.mifalDemo = {ticket, slug, option,
 * version, published_at}). Selectors use the studio's subset: `#id`, `tag.class`, `tag:nth-of-type(n)`, joined by " > ". */
(function () {
  "use strict";
  if (window.__mifalReviewLoaded) return;
  window.__mifalReviewLoaded = true;

  var MAX_COMMENTS = 200, MAX_TEXT = 2000, MAX_SUMMARY = 4000, MAX_LABEL = 200;
  var PREFIX = "mifal-review";
  var ID_RE = /^[A-Za-z][A-Za-z0-9_-]*$/;
  var CLASS_RE = /^[A-Za-z_][A-Za-z0-9_-]*$/;

  function fail(where, e) {
    try { console.error("mifal review: " + where, e); } catch (x) { /* no console */ }
  }
  function safe(where, fn) {
    return function () {
      try { return fn.apply(this, arguments); } catch (e) { fail(where, e); }
    };
  }

  /* ---- selectors (the logic of pin.js, without the parent window) ---- */
  function nth(el) {
    var n = 1;
    for (var s = el.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === el.tagName) n++;
    return n;
  }
  function part(el) {
    var tag = el.tagName.toLowerCase();
    if (el.id && ID_RE.test(el.id) && document.querySelectorAll("#" + el.id).length === 1) return { text: "#" + el.id, anchor: true };
    var classes = Array.prototype.filter.call(el.classList, function (c) { return CLASS_RE.test(c) && c.indexOf(PREFIX) !== 0; }).slice(0, 2);
    var text = tag + classes.map(function (c) { return "." + c; }).join("");
    var same = el.parentElement ? Array.prototype.filter.call(el.parentElement.children, function (s) { return s.tagName === el.tagName; }) : [el];
    return { text: same.length > 1 ? text + ":nth-of-type(" + nth(el) + ")" : text, anchor: false };
  }
  function selectorOf(el) {
    var parts = [];
    for (var cur = el; cur && cur.nodeType === 1; cur = cur.parentElement) {
      var p = part(cur);
      parts.unshift(p.text);
      if (p.anchor || cur === document.body || parts.length >= 8) break;
    }
    return parts.join(" > ");
  }
  function resolve(selector) {
    try { return document.querySelector(selector); } catch (e) { return null; }
  }

  /* ---- identity, screen and state ---- */
  var demo = (function () {
    var d = window.mifalDemo || {};
    return {
      ticket: typeof d.ticket === "number" ? d.ticket : null,
      slug: typeof d.slug === "string" && d.slug ? d.slug : "demo",
      option: typeof d.option === "string" && d.option ? d.option : "a",
      version: typeof d.version === "number" ? d.version : 1,
      published_at: typeof d.published_at === "string" ? d.published_at : null
    };
  })();
  var KEY = "mifal-review:" + demo.slug + ":" + demo.option + ":" + demo.version;

  function where() {
    var screen = "", state = "";
    try {
      var h = new URLSearchParams((location.hash || "").replace(/^#/, ""));
      screen = h.get("screen") || "";
      state = h.get("state") || "";
    } catch (e) { fail("hash", e); }
    return { screen: screen, state: state };
  }
  function now() { return new Date().toISOString().replace(/\.\d+Z$/, "Z"); }

  /* ---- storage ---- */
  var data = { rating: null, summary: "", comments: [] };

  function validComment(c) {
    return c && typeof c === "object" && typeof c.id === "string" && typeof c.text === "string" && typeof c.screen === "string" && typeof c.state === "string";
  }
  function load() {
    var raw = null;
    try { raw = window.localStorage.getItem(KEY); } catch (e) { fail("storage read", e); }
    if (!raw) return;
    try {
      var d = JSON.parse(raw);
      if (d && Array.isArray(d.comments)) data.comments = d.comments.filter(validComment).slice(0, MAX_COMMENTS);
      if (d && typeof d.summary === "string") data.summary = d.summary.slice(0, MAX_SUMMARY);
      if (d && typeof d.rating === "number" && d.rating >= 1 && d.rating <= 5) data.rating = Math.round(d.rating);
    } catch (e) { fail("storage parse", e); }
  }
  function save() {
    try { window.localStorage.setItem(KEY, JSON.stringify(data)); } catch (e) { fail("storage write", e); } // comments stay in `data` for this visit
  }

  /* ---- the file ---- */
  function fileName() { return "review-" + demo.slug + "-" + demo.option + "-v" + demo.version + ".json"; }
  function build() {
    return {
      kind: "mifal-demo-review", schema: 1,
      ticket: demo.ticket, slug: demo.slug, option: demo.option, version: demo.version,
      published_at: demo.published_at, created_at: now(),
      rating: data.rating,
      summary: data.summary.slice(0, MAX_SUMMARY),
      comments: data.comments.map(function (c) {
        return {
          id: c.id, screen: c.screen, state: c.state, viewport: c.viewport,
          selector: c.selector, rx: c.rx, ry: c.ry, label: c.label,
          text: c.text, at: c.at
        };
      })
    };
  }
  function download() {
    var blob = new Blob([JSON.stringify(build(), null, 2) + "\n"], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = fileName();
    a.className = PREFIX + "-ui";
    a.style.display = "none";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 10000);
  }

  /* ---- UI ---- */
  var root, bar, layer, boxEl, panelEl, countEl, modeBtn, screenBtn, finishBtn, collapseBtn, tab, notice;
  var mode = false, collapsed = false;

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    e.className = cls || "";
    if (text != null) e.textContent = text;
    return e;
  }
  function button(cls, text, label, onClick) {
    var b = el("button", PREFIX + "-btn " + cls, text);
    b.type = "button";
    if (label) b.setAttribute("aria-label", label);
    b.addEventListener("click", safe("button", onClick));
    return b;
  }
  function isOwn(node) {
    return !!(node && node.nodeType === 1 && node.closest && node.closest("." + PREFIX + "-ui"));
  }
  function say(msg) {
    notice.textContent = msg;
    notice.hidden = !msg;
  }
  function nextId() {
    var max = 0;
    data.comments.forEach(function (c) {
      var m = /^c(\d+)$/.exec(c.id);
      if (m) max = Math.max(max, parseInt(m[1], 10));
    });
    return "c" + (max + 1);
  }
  function viewport() {
    return { w: document.documentElement.clientWidth || window.innerWidth, h: window.innerHeight };
  }
  function clean(s, max) { return String(s || "").replace(/\s+/g, " ").trim().slice(0, max); }

  function refresh() {
    countEl.textContent = String(data.comments.length);
    countEl.setAttribute("aria-label", data.comments.length + " comments");
    drawMarkers();
    if (panelEl) fillPanel();
  }
  function changed() { save(); refresh(); }

  function setMode(on) {
    mode = !!on;
    modeBtn.setAttribute("aria-pressed", mode ? "true" : "false");
    modeBtn.classList.toggle(PREFIX + "-on", mode);
    screenBtn.hidden = !mode;
    document.documentElement.classList.toggle(PREFIX + "-mode", mode);
    if (mode) { closePanel(); say("Click an element to comment, or Esc to stop."); } else say("");
  }

  var markerEls = {}; // comment id -> marker button, reused so keyboard focus survives a redraw
  var shown = {};     // comment id -> true when a marker is drawn for it now
  function drawMarkers() {
    var w = where();
    var maxX = document.documentElement.clientWidth || window.innerWidth;
    var keep = {};
    shown = {};
    data.comments.forEach(function (c, i) {
      if (!c.selector || c.screen !== w.screen || c.state !== w.state) return;
      var target = resolve(c.selector);
      if (!target) return; // gone: no marker; the panel still lists the comment
      var r = target.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) return; // not rendered (display:none)
      var x = r.left + window.pageXOffset + r.width * (c.rx || 0);
      var y = r.top + window.pageYOffset + r.height * (c.ry || 0);
      x = Math.min(Math.max(x, 14), maxX - 14);
      var m = markerEls[c.id];
      if (!m) {
        m = button("", "", "", function () { openBox({ comment: c }); });
        m.className = PREFIX + "-marker";
        markerEls[c.id] = m;
      }
      m.textContent = String(i + 1);
      m.setAttribute("aria-label", "Comment " + (i + 1) + ": " + clean(c.text, 60));
      m.style.left = (x - 14) + "px";
      m.style.top = (Math.max(y, 14) - 14) + "px";
      if (m.parentNode !== layer) layer.appendChild(m);
      keep[c.id] = true;
      shown[c.id] = true;
    });
    Object.keys(markerEls).forEach(function (id) {
      if (keep[id]) return;
      var m = markerEls[id];
      if (m.parentNode) m.parentNode.removeChild(m);
      delete markerEls[id];
    });
  }
  var drawQueued = false;
  function scheduleDraw() {
    if (drawQueued) return;
    drawQueued = true;
    var run = safe("scroll", function () { drawQueued = false; drawMarkers(); });
    if (window.requestAnimationFrame) window.requestAnimationFrame(run); else run();
  }

  function closeBox() {
    if (boxEl && boxEl.parentNode) boxEl.parentNode.removeChild(boxEl);
    boxEl = null;
  }

  /* opts: {target, rx, ry, at: {x, y}} for a new element comment, {screen: true} for a screen one, {comment} to edit */
  function openBox(opts) {
    closeBox();
    var editing = opts.comment || null;
    var box = el("div", PREFIX + "-ui " + PREFIX + "-box");
    box.setAttribute("role", "dialog");
    box.setAttribute("aria-label", editing ? "Edit comment" : "New comment");
    var head = el("div", PREFIX + "-box-head", editing ? "Comment " + (data.comments.indexOf(editing) + 1) : (opts.screen ? "Comment on this screen" : "Comment on this element"));
    var ta = el("textarea", PREFIX + "-text");
    ta.maxLength = MAX_TEXT;
    ta.rows = 4;
    ta.setAttribute("aria-label", "Comment text");
    ta.value = editing ? editing.text : "";
    var row = el("div", PREFIX + "-row");
    var saveBtn = button(PREFIX + "-primary", "Save", "Save comment", function () {
      var text = ta.value.trim().slice(0, MAX_TEXT);
      if (!text) { ta.focus(); return; }
      if (editing) {
        editing.text = text;
      } else {
        if (data.comments.length >= MAX_COMMENTS) { say("At most " + MAX_COMMENTS + " comments."); closeBox(); return; }
        var w = where();
        var c = { id: nextId(), screen: w.screen, state: w.state, viewport: viewport(), selector: null, rx: null, ry: null, label: null, text: text, at: now() };
        if (opts.target) {
          c.selector = selectorOf(opts.target);
          c.rx = opts.rx; c.ry = opts.ry;
          c.label = clean(opts.target.textContent, MAX_LABEL);
        }
        data.comments.push(c);
      }
      closeBox();
      changed();
    });
    row.appendChild(saveBtn);
    if (editing) {
      row.appendChild(button("", "Delete", "Delete comment", function () {
        data.comments.splice(data.comments.indexOf(editing), 1);
        closeBox();
        changed();
      }));
    }
    row.appendChild(button("", "Cancel", "Cancel", closeBox));
    box.appendChild(head); box.appendChild(ta); box.appendChild(row);
    document.body.appendChild(box);
    boxEl = box;
    // anchored under the point (above when there is no room), always inside the viewport
    var vw = document.documentElement.clientWidth || window.innerWidth, vh = window.innerHeight;
    var bw = Math.min(box.offsetWidth || 300, vw - 16), bh = box.offsetHeight || 200;
    var ax = opts.at ? opts.at.x : vw / 2 - bw / 2, ay = opts.at ? opts.at.y : 60;
    var left = Math.min(Math.max(8, ax - bw / 2), Math.max(8, vw - bw - 8));
    var top = ay + 14 + bh > vh - 8 ? ay - bh - 14 : ay + 14;
    top = Math.min(Math.max(top, 56), Math.max(56, vh - bh - 8));
    box.style.left = left + "px";
    box.style.top = top + "px";
    ta.focus();
  }

  function onClickCapture(e) {
    if (!mode || isOwn(e.target)) return;
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
    var t = e.target;
    if (!t || t.nodeType !== 1) return;
    try {
      var r = t.getBoundingClientRect();
      var rx = r.width > 0 ? (e.clientX - r.left) / r.width : 0.5;
      var ry = r.height > 0 ? (e.clientY - r.top) / r.height : 0.5;
      rx = Math.round(Math.min(1, Math.max(0, rx)) * 1000) / 1000;
      ry = Math.round(Math.min(1, Math.max(0, ry)) * 1000) / 1000;
      openBox({ target: t, rx: rx, ry: ry, at: { x: e.clientX, y: e.clientY } });
    } catch (x) { fail("comment click", x); }
  }
  function swallow(e) {
    if (!mode || isOwn(e.target)) return;
    e.preventDefault();
    e.stopPropagation();
    e.stopImmediatePropagation();
  }

  /* ---- finish panel ---- */
  var starBtns = [], summaryEl, listEl, panelCount;

  function closePanel() {
    if (panelEl) panelEl.hidden = true;
    finishBtn.setAttribute("aria-expanded", "false");
  }
  function buildPanel() {
    var p = el("div", PREFIX + "-ui " + PREFIX + "-panel");
    p.setAttribute("role", "dialog");
    p.setAttribute("aria-label", "Finish review");
    p.hidden = true;
    p.appendChild(el("div", PREFIX + "-box-head", "Finish review"));
    summaryEl = el("textarea", PREFIX + "-text");
    summaryEl.maxLength = MAX_SUMMARY;
    summaryEl.rows = 4;
    summaryEl.placeholder = "What do you think of the whole demo?";
    summaryEl.setAttribute("aria-label", "Overall comment");
    summaryEl.addEventListener("input", safe("summary", function () { data.summary = summaryEl.value.slice(0, MAX_SUMMARY); save(); }));
    p.appendChild(summaryEl);
    var stars = el("div", PREFIX + "-stars");
    stars.setAttribute("role", "group");
    stars.setAttribute("aria-label", "Rating (optional)");
    for (var i = 1; i <= 5; i++) {
      (function (n) {
        var b = button(PREFIX + "-star", "★", n + (n === 1 ? " star" : " stars"), function () {
          data.rating = data.rating === n ? null : n; // the same star again clears it
          save(); fillPanel();
        });
        starBtns.push(b);
        stars.appendChild(b);
      })(i);
    }
    p.appendChild(stars);
    panelCount = el("div", PREFIX + "-meta");
    p.appendChild(panelCount);
    listEl = el("ul", PREFIX + "-list");
    p.appendChild(listEl);
    var row = el("div", PREFIX + "-row");
    row.appendChild(button(PREFIX + "-primary", "Download", "Download the review file", safe("download", download)));
    row.appendChild(button("", "Close", "Close", closePanel));
    p.appendChild(row);
    document.body.appendChild(p);
    return p;
  }
  function fillPanel() {
    summaryEl.value = data.summary;
    starBtns.forEach(function (b, i) {
      var on = data.rating !== null && i < data.rating;
      b.classList.toggle(PREFIX + "-on", on);
      b.setAttribute("aria-pressed", data.rating === i + 1 ? "true" : "false");
    });
    var n = data.comments.length;
    panelCount.textContent = n + (n === 1 ? " comment" : " comments");
    listEl.textContent = "";
    var w = where();
    data.comments.forEach(function (c, i) {
      // every comment is listed, so one whose element is gone or that sits on another screen can still be edited or deleted
      var note = "";
      if (c.selector && !shown[c.id]) note = (c.screen !== w.screen || c.state !== w.state) ? " (other screen)" : " (element not found)";
      var li = el("li", "");
      var b = button(PREFIX + "-item", (i + 1) + ". " + (c.screen || "screen") + (c.state ? " / " + c.state : "") + note + ": " + clean(c.text, 60), "Edit comment " + (i + 1), function () { openBox({ comment: c }); });
      li.appendChild(b);
      listEl.appendChild(li);
    });
  }
  function openPanel() {
    if (!panelEl) panelEl = buildPanel();
    closeBox();
    setMode(false);
    fillPanel();
    panelEl.hidden = false;
    finishBtn.setAttribute("aria-expanded", "true");
    summaryEl.focus();
  }

  /* The bar takes its own strip: <html> gets padding-top of the bar's height, and an element pinned to the viewport top
   * (fixed or sticky, top within the bar) is moved down by it, so no demo control sits under the bar. Order matters:
   * remove every shift, measure, then re-apply, so the original top is read from the unshifted style. */
  var SHIFT = "data-mifal-shift", ORIG = "--mifal-orig-top", HVAR = "--mifal-review-h";
  var observer = null, reflowQueued = false;
  function observe() {
    if (observer) observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "style", "hidden"] });
  }
  function reflow() {
    if (!root) return;
    if (observer) observer.disconnect();
    try {
      var html = document.documentElement;
      Array.prototype.forEach.call(document.querySelectorAll("[" + SHIFT + "]"), function (n) {
        n.removeAttribute(SHIFT);
        n.style.removeProperty(ORIG);
      });
      var strip = collapsed ? tab : bar;
      var h = Math.ceil(strip.getBoundingClientRect().height) || 0;
      html.style.setProperty(HVAR, h + "px");
      html.classList.add(PREFIX + "-on");
      var found = [];
      Array.prototype.forEach.call(document.body.querySelectorAll("*"), function (n) {
        if (isOwn(n)) return;
        var cs = window.getComputedStyle(n);
        if (cs.position !== "fixed" && cs.position !== "sticky") return;
        var m = /^(-?[\d.]+)px$/.exec(cs.top);
        if (!m) return;
        var top = parseFloat(m[1]);
        if (top >= 0 && top < h) found.push([n, top]);
      });
      found.forEach(function (f) {
        f[0].style.setProperty(ORIG, f[1] + "px");
        f[0].setAttribute(SHIFT, "");
      });
    } finally {
      observe();
    }
    drawMarkers();
  }
  function scheduleReflow() {
    if (reflowQueued) return;
    reflowQueued = true;
    var run = safe("reflow", function () { reflowQueued = false; reflow(); });
    if (window.requestAnimationFrame) window.requestAnimationFrame(run); else run();
  }

  function setCollapsed(on) {
    collapsed = on;
    bar.hidden = on;
    tab.hidden = !on;
    reflow();
    if (on) { setMode(false); closeBox(); closePanel(); }
    (on ? tab : collapseBtn).focus();
  }

  function onKey(e) {
    if (e.key !== "Escape") return;
    if (boxEl) { closeBox(); e.stopPropagation(); }
    else if (panelEl && !panelEl.hidden) { closePanel(); finishBtn.focus(); e.stopPropagation(); }
    else if (mode) { setMode(false); modeBtn.focus(); e.stopPropagation(); }
  }

  function init() {
    load();
    root = el("div", PREFIX + "-ui " + PREFIX + "-root");
    root.setAttribute("role", "region");
    root.setAttribute("aria-label", "Review");
    bar = el("div", PREFIX + "-bar");
    collapseBtn = button(PREFIX + "-collapse", "▲", "Collapse the review bar", function () { setCollapsed(true); });
    modeBtn = button(PREFIX + "-mode-btn", "Comment", "Comment mode", function () { if (mode) setMode(false); else { closePanel(); setMode(true); } });
    modeBtn.setAttribute("aria-pressed", "false");
    screenBtn = button("", "Screen", "Comment on this screen", function () { openBox({ screen: true }); });
    screenBtn.hidden = true;
    finishBtn = button(PREFIX + "-primary", "Finish review", "Finish review", openPanel);
    finishBtn.setAttribute("aria-expanded", "false");
    countEl = el("span", PREFIX + "-count", "0");
    notice = el("div", PREFIX + "-notice");
    notice.setAttribute("role", "status");
    notice.hidden = true;
    bar.appendChild(collapseBtn); bar.appendChild(modeBtn); bar.appendChild(screenBtn); bar.appendChild(finishBtn); bar.appendChild(countEl);
    tab = button(PREFIX + "-tab", "Review", "Open the review bar", function () { setCollapsed(false); });
    tab.hidden = true;
    root.appendChild(bar); root.appendChild(tab); root.appendChild(notice);
    layer = el("div", PREFIX + "-ui " + PREFIX + "-layer");
    document.body.appendChild(root);
    document.body.appendChild(layer);
    document.addEventListener("click", safe("click", onClickCapture), true);
    ["mousedown", "mouseup", "pointerdown", "pointerup", "touchstart", "touchend", "dblclick", "submit"].forEach(function (t) {
      document.addEventListener(t, safe(t, swallow), true);
    });
    document.addEventListener("keydown", safe("key", onKey), true);
    window.addEventListener("hashchange", safe("hash", function () { drawMarkers(); if (panelEl) fillPanel(); }));
    window.addEventListener("resize", safe("resize", scheduleReflow));
    if (window.MutationObserver) {
      observer = new MutationObserver(function (list) {
        for (var i = 0; i < list.length; i++) {
          var t = list[i].target;
          if (t && t.nodeType === 1 && !isOwn(t) && t.getAttribute && !(list[i].type === "childList" && !list[i].addedNodes.length)) { scheduleReflow(); return; }
        }
      });
    }
    window.addEventListener("scroll", scheduleDraw, true); // only nested scroll containers move an element; coalesced
    refresh();
    reflow();
  }

  window.__mifalReview = { selectorOf: selectorOf, resolve: resolve, key: KEY };
  var start = safe("init", init);
  if (document.body) start();
  else document.addEventListener("DOMContentLoaded", start);
})();
