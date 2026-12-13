/* mifal pin script: added to every served demo page by mifal itself (not by the demo). It lets the person drop comment
 * pins on the demo from the studio page. The demo is an opaque-origin sandbox, so the page talks to it with postMessage:
 *   page → demo: {source: "mifal-studio", type: "mode", on: bool, inspect?: bool} | {type: "pins", pins: [{id, n, selector, rx, ry, status}]}
 *                | {type: "focus", id} | {type: "theme", theme: "light"|"dark"|null}
 *   demo → page: {source: "mifal-pin", type: "pin", selector, rx, ry, label, text, box: {x, y, w, h, vw, vh}} | {type: "ready"}
 * In inspect mode (the focus view) hovering or touching outlines the element under the pointer and a click reports it with its box.
 * "theme" sets html[data-theme] and color-scheme, flips the `prefers-color-scheme` rules of the stylesheets it can read, and asks
 * the server for the linked ones again as `?mifal-theme=light|dark` (design_theme.py).
 * Selectors use a tiny subset: `#id`, `tag.class`, `tag:nth-of-type(n)`, joined by " > ". No network, no storage. */
(function () {
  "use strict";
  var mode = false;
  var pins = [];
  var layer = null;
  var focusId = null;
  var inspect = false;
  var outline = null;
  var flipped = [];
  // marker colours: the focused one is red, to decide amber, approved blue; a resolved / applied / lost one is grey and dimmed
  var COLOR_FOCUS = "#dc2626", COLOR_PROPOSED = "#b45309", COLOR_APPROVED = "#2563eb", COLOR_DONE = "#6b7280";
  var DIMMED = { resolved: true, applied: true, lost: true, rejected: true, carried: true };
  function isDone(p) { return typeof p.status === "string" && Object.prototype.hasOwnProperty.call(DIMMED, p.status); }
  var ID_RE = /^[A-Za-z][A-Za-z0-9_-]*$/;
  var CLASS_RE = /^[A-Za-z_][A-Za-z0-9_-]*$/;

  function post(msg) {
    msg.source = "mifal-pin";
    parent.postMessage(msg, "*");
  }

  function nth(el) {
    var n = 1;
    for (var s = el.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === el.tagName) n++;
    return n;
  }

  function part(el) {
    var tag = el.tagName.toLowerCase();
    if (el.id && ID_RE.test(el.id) && document.querySelectorAll("#" + el.id).length === 1) return { text: "#" + el.id, anchor: true };
    var classes = Array.prototype.filter.call(el.classList, function (c) { return CLASS_RE.test(c) && c.indexOf("mifal-pin") !== 0; }).slice(0, 2);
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

  function ensureLayer() {
    if (layer) return layer;
    layer = document.createElement("div");
    layer.className = "mifal-pin-layer";
    layer.style.cssText = "position:absolute;left:0;top:0;width:0;height:0;z-index:2147483646;pointer-events:none";
    document.body.appendChild(layer);
    return layer;
  }

  function draw() {
    var root = ensureLayer();
    root.textContent = "";
    pins.forEach(function (p) {
      var el = resolve(p.selector);
      if (!el) return; // the target is gone: the page lists the pin, the demo draws nothing
      var r = el.getBoundingClientRect();
      var m = document.createElement("div");
      m.className = "mifal-pin-marker";
      m.textContent = String(p.n);
      var x = r.left + window.scrollX + r.width * p.rx;
      var y = r.top + window.scrollY + r.height * p.ry;
      m.style.cssText = "position:absolute;left:" + (x - 11) + "px;top:" + (y - 11) + "px;width:22px;height:22px;border-radius:50%;" +
        "background:" + (p.id === focusId ? COLOR_FOCUS : isDone(p) ? COLOR_DONE : p.status === "proposed" ? COLOR_PROPOSED : COLOR_APPROVED) +
        ";opacity:" + (isDone(p) && p.id !== focusId ? ".45" : "1") +
        ";color:#fff;font:600 12px/22px system-ui,sans-serif;text-align:center;" +
        "box-shadow:0 1px 4px rgba(0,0,0,.4);outline:2px solid #fff";
      root.appendChild(m);
    });
  }

  function ownEl(el) { return !el || el.nodeType !== 1 || (layer && layer.contains(el)); }

  function showOutline(el) {
    if (!inspect || ownEl(el) || el === document.documentElement) { hideOutline(); return; }
    var root = ensureLayer();
    if (!outline || outline.parentNode !== root) {
      outline = document.createElement("div");
      outline.className = "mifal-pin-outline";
      root.appendChild(outline);
    }
    var r = el.getBoundingClientRect();
    outline.style.cssText = "position:absolute;left:" + (r.left + window.scrollX) + "px;top:" + (r.top + window.scrollY) + "px;width:" + r.width +
      "px;height:" + r.height + "px;outline:2px solid #2563eb;background:rgba(37,99,235,.12);pointer-events:none;box-sizing:border-box";
  }

  function hideOutline() { if (outline && outline.parentNode) outline.parentNode.removeChild(outline); outline = null; }

  function onMove(e) { if (mode && inspect) showOutline(e.target); }
  function onTouch(e) {
    if (!(mode && inspect) || !e.touches || !e.touches[0]) return;
    showOutline(document.elementFromPoint(e.touches[0].clientX, e.touches[0].clientY));
  }

  function onClick(e) {
    if (!mode) return;
    var target = e.target;
    if (!target || target.nodeType !== 1 || (layer && layer.contains(target))) return;
    e.preventDefault();
    e.stopPropagation();
    var r = target.getBoundingClientRect();
    var rx = r.width > 0 ? (e.clientX - r.left) / r.width : 0.5;
    var ry = r.height > 0 ? (e.clientY - r.top) / r.height : 0.5;
    var label = (target.getAttribute("aria-label") || target.textContent || "").replace(/\s+/g, " ").trim().slice(0, 80);
    var text = (target.textContent || "").replace(/\s+/g, " ").trim().slice(0, 200);
    var msg = { type: "pin", selector: selectorOf(target), rx: Math.min(1, Math.max(0, rx)), ry: Math.min(1, Math.max(0, ry)), label: label };
    if (inspect) {
      msg.text = text;
      msg.box = { x: r.left, y: r.top, w: r.width, h: r.height, vw: window.innerWidth, vh: window.innerHeight };
      showOutline(target);
    }
    post(msg);
  }

  function setMode(on, insp) {
    mode = !!on;
    inspect = mode && !!insp;
    if (!inspect) hideOutline();
    document.documentElement.style.cursor = mode ? "crosshair" : "";
  }

  function restoreSheets() {
    flipped.forEach(function (f) { try { f.rule.media.mediaText = f.text; } catch (e) { /* gone */ } });
    flipped = [];
  }

  function flipRules(list, dark) {
    Array.prototype.forEach.call(list, function (rule) {
      if (rule.type === 4 && rule.media && /prefers-color-scheme/.test(rule.media.mediaText)) {
        var text = rule.media.mediaText;
        var wantsDark = /prefers-color-scheme:\s*dark/.test(text);
        var wantsLight = /prefers-color-scheme:\s*light/.test(text);
        if (wantsDark || wantsLight) {
          flipped.push({ rule: rule, text: text });
          // the rule applies when its scheme is the wanted one: "all" always, "not all" never
          rule.media.mediaText = (wantsDark === dark || wantsLight === !dark) ? "all" : "not all";
        }
      }
      if (rule.cssRules && rule.type === 4) flipRules(rule.cssRules, dark);
    });
  }

  // A sheet loaded from the server is unreadable here (opaque origin), so it is asked for again with ?mifal-theme=: the server
  // decides its prefers-color-scheme rules.
  function relinkSheets(theme) {
    Array.prototype.forEach.call(document.querySelectorAll('link[rel~="stylesheet"]'), function (link) {
      var href = link.getAttribute("href");
      if (!href || /^(https?:)?\/\//i.test(href) || href.indexOf("data:") === 0) return;
      var hash = href.indexOf("#") < 0 ? "" : href.slice(href.indexOf("#"));
      var base = href.replace(hash, "").replace(/([?&])mifal-theme=[a-z]*&?/, "$1").replace(/[?&]$/, "");
      var next = theme ? base + (base.indexOf("?") < 0 ? "?" : "&") + "mifal-theme=" + theme + hash : base + hash;
      if (next !== href) link.setAttribute("href", next);
    });
  }

  function setTheme(theme) {
    var root = document.documentElement;
    restoreSheets();
    if (theme !== "light" && theme !== "dark") {
      root.removeAttribute("data-theme");
      root.style.colorScheme = "";
      relinkSheets(null);
      return;
    }
    root.setAttribute("data-theme", theme);
    root.style.colorScheme = theme;
    relinkSheets(theme);
    Array.prototype.forEach.call(document.styleSheets, function (sheet) {
      try { flipRules(sheet.cssRules, theme === "dark"); } catch (e) { /* a sheet we cannot read keeps its own scheme */ }
    });
  }

  window.addEventListener("message", function (e) {
    var d = e.data;
    if (e.source !== parent || !d || d.source !== "mifal-studio") return;
    if (d.type === "mode") setMode(d.on, d.inspect);
    else if (d.type === "theme") setTheme(d.theme);
    else if (d.type === "pins" && Array.isArray(d.pins)) {
      pins = d.pins.filter(function (p) { return p && typeof p.selector === "string" && typeof p.n === "number"; });
      draw();
    } else if (d.type === "focus") {
      focusId = typeof d.id === "string" ? d.id : null;
      var p = pins.filter(function (x) { return x.id === focusId; })[0];
      var el = p && resolve(p.selector);
      if (el && el.scrollIntoView) el.scrollIntoView({ block: "center", behavior: "smooth" });
      draw();
    }
  });
  document.addEventListener("click", onClick, true);
  document.addEventListener("mousemove", onMove, true);
  document.addEventListener("touchstart", onTouch, { capture: true, passive: true });
  window.addEventListener("resize", draw);
  window.addEventListener("scroll", draw, true);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { post({ type: "ready" }); });
  else post({ type: "ready" });
})();
