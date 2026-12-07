/* mifal design kit: a tiny reactive helper for demos. Classic script: it sets window.kit.
 *   <script src="/api/design-kit/kit.js"></script>
 *   const count = kit.state(0);
 *   kit.effect(() => { kit.html(document.getElementById("out"), `<b>${count.get()}</b>`); });
 *   count.set(count.get() + 1);
 * No network, no storage: demos run in a sandbox without either. */
(function () {
  "use strict";
  var current = null;
  var queued = false;
  var pending = new Set();

  function flush() {
    queued = false;
    var run = Array.from(pending);
    pending.clear();
    run.forEach(function (fx) { fx(); });
  }

  /** A reactive value: `get()` inside an effect subscribes it; `set(v)` re-runs the subscribed effects. */
  function state(initial) {
    var value = initial;
    var subs = new Set();
    return {
      get: function () {
        if (current) subs.add(current);
        return value;
      },
      set: function (next) {
        var v = typeof next === "function" ? next(value) : next;
        if (Object.is(v, value)) return;
        value = v;
        subs.forEach(function (fx) { pending.add(fx); });
        if (!queued) { queued = true; Promise.resolve().then(flush); }
      },
    };
  }

  /** Runs `fn` now and again whenever a state it read changes. */
  function effect(fn) {
    var fx = function () {
      var prev = current;
      current = fx;
      try { fn(); } finally { current = prev; }
    };
    fx();
    return fx;
  }

  var ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  function esc(s) { return String(s).replace(/[&<>"']/g, function (c) { return ESC[c]; }); }

  /** Sets `el.innerHTML` to `markup` (a string the caller escaped with `kit.esc` where needed). */
  function html(el, markup) { el.innerHTML = markup; return el; }

  window.kit = { state: state, effect: effect, html: html, esc: esc };
})();
