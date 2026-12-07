/* mifal pin script: added to every served demo page by mifal itself (not by the demo). It lets the person drop comment
 * pins on the demo from the studio page. The demo is an opaque-origin sandbox, so the page talks to it with postMessage:
 *   page → demo: {source: "mifal-studio", type: "mode", on: bool} | {type: "pins", pins: [{id, n, selector, rx, ry}]} | {type: "focus", id}
 *   demo → page: {source: "mifal-pin", type: "pin", selector, rx, ry, label} | {type: "ready"}
 * Selectors use a tiny subset: `#id`, `tag.class`, `tag:nth-of-type(n)`, joined by " > ". No network, no storage. */
(function () {
  "use strict";
  var mode = false;
  var pins = [];
  var layer = null;
  var focusId = null;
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
        "background:" + (p.id === focusId ? "#dc2626" : "#2563eb") + ";color:#fff;font:600 12px/22px system-ui,sans-serif;text-align:center;" +
        "box-shadow:0 1px 4px rgba(0,0,0,.4);outline:2px solid #fff";
      root.appendChild(m);
    });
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
    post({ type: "pin", selector: selectorOf(target), rx: Math.min(1, Math.max(0, rx)), ry: Math.min(1, Math.max(0, ry)), label: label });
  }

  function setMode(on) {
    mode = !!on;
    document.documentElement.style.cursor = mode ? "crosshair" : "";
  }

  window.addEventListener("message", function (e) {
    var d = e.data;
    if (e.source !== parent || !d || d.source !== "mifal-studio") return;
    if (d.type === "mode") setMode(d.on);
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
  window.addEventListener("resize", draw);
  window.addEventListener("scroll", draw, true);
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { post({ type: "ready" }); });
  else post({ type: "ready" });
})();
