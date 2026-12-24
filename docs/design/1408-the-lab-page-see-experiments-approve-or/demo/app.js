(function () {
  "use strict";

  /* ---------- helpers ---------- */
  /* global kit, icons */
  const esc = (v) => {
    const s = v === null || v === undefined ? "" : String(v);
    return typeof kit !== "undefined" && kit.esc ? kit.esc(s) : s.replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";");
  };
  const icon = (name) => {
    try {
      const i = typeof icons !== "undefined" && icons.svg(name);
      return i ? '<span class="icon" aria-hidden="true">' + (i.outerHTML || i) + "</span>" : "";
    } catch (_) { return ""; }
  };
  const $ = (id) => document.getElementById(id);
  const slug = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  const usd = (n) => "$" + Number(n).toFixed(2);
  const pct = (x) => Math.round(x * 100) + "\u00a0%";
  const plural = (n, one, many) => n + " " + (n === 1 ? one : many);
  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const day = (iso) => { const d = new Date(iso); return d.getUTCDate() + " " + MONTHS[d.getUTCMonth()] + " " + d.getUTCFullYear(); };
  const time = (iso) => iso.slice(11, 16);
  const stamp = (iso, cls) => '<time class="' + (cls || "") + '" datetime="' + esc(iso) + '">' + day(iso) + "</time>";
  const lower = (s) => (/effort$/.test(s) ? s[0].toLowerCase() + s.slice(1) : s);
  const L = window.LAB;
  const side = (e, k) => L.label(e.change, e.change[k]);

  const VERDICTS = {
    clear: { label: "Clear difference", mean: "The whole range is on B's side of zero, and the gain is large enough to matter." },
    leaning: { label: "Leaning to B", mean: "B looks better, but the range still touches zero. Repeat it before you rely on it." },
    no_difference_seen: { label: "No difference seen", mean: "Any difference is smaller than the smallest one worth having." },
    worse: { label: "B is worse", mean: "The whole range is on A's side of zero. The change does harm." },
    not_proven: { label: "Not proven", mean: "The range is so wide that B could be better or worse. It needs more tickets." },
  };
  const DECISIONS = {
    adopted: (e) => "Use " + lower(side(e, "b")),
    rejected: (e) => "Keep " + lower(side(e, "a")),
    new_experiment: () => "Test it again before deciding",
  };

  /* ---------- screens, states and the address ---------- */
  const SCREENS = [
    ["experiment-list", "Experiment list", [["loaded", "Loaded"], ["loading", "Loading"], ["empty", "Empty"], ["error", "Error"], ["many-items", "Many items"], ["toggle-off", "Toggle off"]]],
    ["experiment-before-approval", "Before approval", [["draft", "Draft"], ["draft", "Draft, long text, parts missing", { key: "long" }], ["waiting-for-approval", "Waiting for approval"], ["confirm-approval", "Confirm approval"], ["loading", "Loading"], ["error", "Error"]]],
    ["experiment-running", "Running", [["running", "Running"], ["waiting", "Waiting: usage limit"], ["waiting", "Waiting: ticket", { reason: "ticket" }], ["waiting", "Waiting: hours", { reason: "hours" }], ["waiting", "Waiting: another experiment", { reason: "experiment" }], ["paused", "Paused: cannot run"], ["paused", "Paused: budget", { reason: "budget" }],["stop-confirmation-with-reason", "Stop, with reason"], ["error", "Error"]]],
    ["experiment-result", "Result", [["counted", "Counted"], ["decided", "Decided"], ["stopped", "Stopped"], ["verdict-clear", "Verdict: clear"], ["verdict-leaning", "Verdict: leaning"], ["verdict-no-difference", "Verdict: no difference"], ["verdict-worse", "Verdict: worse"], ["verdict-not-proven", "Verdict: not proven"], ["self-check", "Self-check"], ["error", "Error"]]],
    ["new-experiment-form", "New experiment", [["empty", "Empty"], ["validation-error", "Validation error"], ["saving", "Saving"], ["error", "Error"], ["prefilled", "Repeat, filled in", { repeat: "decided" }]]],
    ["attention-page-entry", "Attention page", [["waiting-for-approval", "Waiting for approval"], ["ended", "Ended"]]],
  ];
  const DEFAULT_KEY = {
    "experiment-before-approval": { draft: "draft", "*": "waiting" },
    "experiment-running": { "*": "running" },
    "experiment-result": {
      counted: "counted", decided: "decided", stopped: "stopped", "verdict-clear": "clear", "verdict-leaning": "leaning", "verdict-no-difference": "same",
      "verdict-worse": "worse", "verdict-not-proven": "unsure", "self-check": "self", "*": "counted",
    },
  };

  let db = L.build(false), many = false, shown = 20, route, form, timer, notice = "", first = true;
  let cleared = null, toastTimer; // the form that "Start over" dropped, for Undo
  const needsOwner = (code) => code === "no_runner" || code === "budget";

  const link = (screen, state, extra) => "#" + new URLSearchParams(Object.assign({ screen, state }, extra || {})).toString();

  /* An unsaved form is kept in the tab, so leaving the wizard does not lose it. */
  const PREFIX = "lab-form:", memory = {};
  const drafts = {
    get(k) { try { return JSON.parse(sessionStorage.getItem(PREFIX + k)); } catch (_) { return memory[k] || null; } },
    set(k, v) { memory[k] = v; try { sessionStorage.setItem(PREFIX + k, JSON.stringify(v)); } catch (_) { /* memory only */ } },
    drop(k) { delete memory[k]; try { sessionStorage.removeItem(PREFIX + k); } catch (_) { /* memory only */ } },
    clear() { Object.keys(memory).forEach(drafts.drop); try { Object.keys(sessionStorage).filter((k) => k.startsWith(PREFIX)).forEach((k) => sessionStorage.removeItem(k)); } catch (_) { /* memory only */ } },
  };
  const keep = () => drafts.set(form.key, form);
  let lastScreen = null, restored = false, listMemory = null, focusNext = "";
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";

  function parse() {
    const p = new URLSearchParams(location.hash.replace(/^#/, ""));
    const s = SCREENS.find((x) => x[0] === slug(p.get("screen"))) || SCREENS[0];
    const extra = {};
    ["id", "key", "reason", "repeat", "edit", "step"].forEach((k) => { if (p.get(k)) extra[k] = p.get(k); });
    let state = slug(p.get("state"));
    if (!s[2].some((x) => x[0] === state)) state = s[2][0][0];
    return Object.assign({ screen: s[0], state }, extra);
  }

  function find(ref) { return db.find((e) => String(e.id) === String(ref) || e.key === ref); }

  function place(e) {
    const id = { id: e.id };
    switch (e.state) {
      case "draft": return link("experiment-before-approval", "draft", id);
      case "waiting": return link("experiment-before-approval", "waiting-for-approval", id);
      case "running": return link("experiment-running", "running", id);
      case "paused": return link("experiment-running", needsOwner(e.pause_code) ? "paused" : "waiting", id);
      case "stopped": return link("experiment-result", "stopped", id);
      case "decided": return link("experiment-result", "decided", id);
      default: return link("experiment-result", e.self_check ? "self-check" : "counted", id);
    }
  }
  const screenOf = (e) => new URLSearchParams(place(e).slice(1)).get("screen");

  function current() {
    const map = DEFAULT_KEY[route.screen];
    if (!map) return null;
    const e = find(route.id || route.key) || find(map[route.state] || map["*"]);
    if (route.screen !== "experiment-running") return e;
    let code = "";
    if (route.state === "waiting") code = route.reason || e.pause_code || "usage_limit";
    if (route.state === "paused") code = (route.reason || e.pause_code) === "budget" ? "budget" : "no_runner";
    if (!code || !L.PAUSES[code]) return e;
    // The budget sample shows the numbers its text names.
    const spent = code === "budget" ? { budget_usd: 40, progress: { done: 17, left_out: 1, to_come: 2, spent_usd: 38.1 } } : {};
    return Object.assign({}, e, { state: "paused", pause_code: code, pause_reason: L.PAUSES[code].reason }, spent);
  }

  function go(hash) {
    if (location.hash === hash) { enter(); } else { location.hash = hash; }
  }
  function address(state, o) {
    const extra = Object.assign({}, route, o); delete extra.screen; delete extra.state;
    Object.keys(extra).forEach((k) => { if (extra[k] === undefined) delete extra[k]; });
    return link(route.screen, state, extra);
  }
  function silent(state) {
    route.state = state;
    history.replaceState(history.state, "", address(state));
  }
  const baseState = () => (route.edit || route.repeat ? "prefilled" : "empty");
  const depth = () => (history.state && history.state.wiz) || 0;
  // Each step of the wizard has its own history entry, so Back goes one step back.
  function toStep(i) {
    const from = form.at, back = from - i;
    cleared = null; form.errors = {}; form.at = i;form.max = Math.max(form.max, i); keep();
    if (back > 0 && depth() >= back) { history.go(-back); return; }
    if (back > 0) { history.replaceState(history.state, "", address(baseState(), { step: i + 1 })); enter(); return; }
    const d = depth();
    history.replaceState(history.state, "", address(baseState(), { step: from + 1 }));
    history.pushState({ wiz: d + 1 }, "", address(baseState(), { step: i + 1 }));
    enter();
  }
  function later(fn) { clearTimeout(timer); timer = setTimeout(fn, 900); }

  /* ---------- small parts ---------- */
  function pill(e) {
    const t = { draft: "Draft", waiting: "Waits for you", running: "Running", paused: needsOwner(e.pause_code) ? "Paused" : "On hold", counted: "Ended", decided: "Decided", stopped: "Stopped" }[e.state];
    return '<span class="pill pill-' + e.state + '">' + t + "</span>";
  }
  function errorBox(id, err, action, button) {
    return '<div class="alert" id="' + id + '" role="alert"><p class="strong">' + esc(err.text) + "</p><p>" + esc(err.next) + '</p><p class="small mono">' + esc(err.detail) + "</p>" +
      (action ? '<button type="button" class="btn" id="' + id + '-retry" data-action="' + action + '">' + button + "</button>" : "") + "</div>";
  }
  const bones = (n) => Array.from({ length: n }, (_, i) => '<div class="bone-row"><span class="bone w' + (i % 3) + '"></span><span class="bone short"></span></div>').join("");
  const row = (term, value) => "<div><dt>" + term + "</dt><dd>" + value + "</dd></div>";
  const missing = '<span class="muted">Not filled in yet</span>';

  function sides(e) {
    const c = e.change;
    if (!c) return missing;
    const held = c.field === "effort" ? L.MODELS[c.model].name : lower(L.EFFORTS[c.effort].name);
    if (e.self_check) return '<p>Both sides: the Planner with ' + esc(L.MODELS[c.model].name) + ", " + esc(lower(side(e, "a"))) + ". Nothing differs.</p>";
    return '<div class="ab"><div class="ab-side"><span class="letter">A</span><span><span class="small muted">As it is now</span><b>' + esc(side(e, "a")) + '</b></span></div>' +
      '<div class="ab-side"><span class="letter letter-b">B</span><span><span class="small muted">The change</span><b>' + esc(side(e, "b")) + "</b></span></div></div>" +
      '<p class="small muted">The same on both sides: the Planner, ' + esc(held) + ", the tickets and the code they start from.</p>";
  }
  const versus = (e) => (!e.change ? "The change is not chosen yet" : e.self_check ? "Two equal sides, " + lower(side(e, "a")) : side(e, "b") + " against " + lower(side(e, "a")));
  const looks = (e) => (e.looks.length ? "After " + e.looks.join(" and ") + " tickets" : missing);
  function estimateText(e) {
    const x = e.estimate;
    if (!x) return '<span class="muted">Comes when the number of tickets and the change are filled in</span>';
    const from = (k) => {
      const s = x.sides[k];
      return "<li>" + k.toUpperCase() + ": " + usd(s.usd) + " a plan, " + (s.basis === "history" ? "from " + s.samples + " earlier plans with this model" : "no earlier plans, so worked out from the price of the model") + "</li>";
    };
    return "About " + usd(x.usd) + " and " + x.hours + ' hours<ul class="small muted plain">' + from("a") + from("b") + "</ul>";
  }
  const minDiff = (e) => (e.min_difference === null ? missing : e.min_difference + ' points of file match<span class="small muted block">File match is how well the files named in the plan fit the files that were merged. 100&nbsp;% is a perfect fit.</span>');

  /* ---------- one step of the timeline ---------- */
  function step(o) {
    const cls = "step is-" + o.kind;
    if (o.kind === "next") {
      return '<li class="' + cls + '" id="step-' + o.id + '"><span class="marker" aria-hidden="true"></span><div class="step-head"><h2>' + o.title + '</h2><p class="step-sum">' + o.sum + "</p></div>" + (o.body || "") + "</li>";
    }
    return '<li class="' + cls + '" id="step-' + o.id + '"><span class="marker" aria-hidden="true"></span><details' + (o.open ? " open" : "") + '><summary class="step-head" data-action="toggle-step"><h2>' + o.title + "</h2>" +
      (o.date ? stamp(o.date, "step-date") : "") + '<span class="step-sum">' + o.sum + '</span><span class="chev" aria-hidden="true"></span></summary><div class="step-body">' + o.body + "</div></details></li>";
  }

  function questionStep(e, open) {
    return step({
      id: "question", title: "Question", kind: "done", open, date: e.created,
      sum: e.background ? "Why it was asked and what is known" : "Asked by you",
      body: "<dl>" + row("What is known already", (e.background ? "<p>" + esc(e.background) + "</p>" : '<span class="muted">Nothing was written down</span>') +
        (e.background_refs.length ? '<p class="small muted">Read: ' + e.background_refs.map(esc).join(", ") + "</p>" : "")) +
        (e.other_explanations ? row("What else could explain the result", esc(e.other_explanations)) : "") + "</dl>",
    });
  }
  function planStep(e, kind, open) {
    return step({
      id: "plan", title: "Plan", kind, open, date: e.locked_at || "",
      sum: esc(versus(e)) + (e.tickets ? ", " + e.tickets + " tickets" : ""),
      body: "<dl>" + row("The one change", sides(e)) + row("We expect", e.h1 ? esc(e.h1) : missing) + row("If the change does nothing", e.h0 ? esc(e.h0) : missing) +
        row("Tickets", e.tickets ? e.tickets + ", each planned once per side" : missing) + row("Looks at the result", looks(e)) + row("Smallest difference worth having", minDiff(e)) +
        row("Estimate", estimateText(e)) + row("Most it may spend", e.budget_usd ? usd(e.budget_usd) : missing) + "</dl>",
    });
  }
  function approvalDone(e) {
    return step({
      id: "approval", title: "Approval", kind: "done", date: e.locked_at, sum: "Signed by you, up to " + usd(e.budget_usd),
      body: "<p>You approved spending up to " + usd(e.budget_usd) + " on " + day(e.locked_at) + " at " + time(e.locked_at) + '. The plan has been locked since then.</p><p class="small muted">Lock of the plan: <span class="mono">' + esc(e.plan_hash) + "</span></p>",
    });
  }

  /* ---------- documents ---------- */
  function docHead(e) {
    return '<a class="back" id="back-to-list" data-action="back" data-screen="experiment-list" href="' + link("experiment-list", many ? "many-items" : "loaded") + '">' + icon("arrow-left") + "All experiments</a>" +
      '<header class="doc-head"><p class="doc-meta"><span>Experiment ' + e.id + "</span>" + pill(e) + (e.replicates && find(e.replicates) ? '<a data-action="open-experiment" data-screen="experiment-result" href="' + place(find(e.replicates)) + '">Repeats experiment ' + e.replicates + "</a>" : "") +
      '</p><h1 id="doc-title" tabindex="-1">' + esc(e.question) + "</h1></header>" + (notice ? '<p class="notice" id="notice" role="status">' + esc(notice) + "</p>" : "");
  }
  const timeline = (steps) => '<ol class="timeline" id="timeline">' + steps.join("") + "</ol>";

  function startsWhen(e) {
    const other = db.find((x) => x.state === "running" && x.id !== e.id);
    return other ? "It starts after experiment " + other.id + " ends." : "It starts now.";
  }

  function beforeDoc(e) {
    if (route.state === "loading") {
      return docHead(e) + '<div class="timeline-bones" role="status"><span class="sr">Loading the experiment</span>' + bones(5) + "</div>";
    }
    if (route.state === "error") return docHead(e) + errorBox("plan-error", L.ERRORS.plan, "retry-plan", "Try again");
    if (e.state === "draft") {
      const gaps = [!e.change && "the change", !e.h1 && "what you expect", !e.tickets && "the number of tickets", !e.min_difference && "the smallest difference", !e.budget_usd && "the most it may spend"].filter(Boolean);
      const list = gaps.length > 1 ? gaps.slice(0, -1).join(", ") + " and " + gaps[gaps.length - 1] : gaps[0];
      return docHead(e) + timeline([
        questionStep(e, !!e.background), planStep(e, "current", true),
        step({
          id: "approval", title: "Approval", kind: "next", sum: gaps.length ? "Still missing: " + list + "." : "A draft spends nothing. You see the cost once more before you sign.",
          body: '<div class="actions">' + (gaps.length ? "" : '<button type="button" class="btn btn-primary" id="ask-approval" data-action="move-to-approval">Move to approval</button>') +
            '<a class="btn' + (gaps.length ? " btn-primary" : "") + '" id="edit-draft" data-action="edit-draft" data-screen="new-experiment-form" href="' + link("new-experiment-form", "prefilled", { edit: e.id }) + '">' + (gaps.length ? "Finish the draft" : "Edit draft") + "</a></div>",
        }),
        step({ id: "run", title: "Run", kind: "next", sum: "Starts after you approve" }),
        step({ id: "verdict", title: "Verdict", kind: "next", sum: "Comes at the end" }),
      ]);
    }
    const confirm = route.state === "confirm-approval";
    const review = '<div class="sheet" id="review-sheet"><dl>' +
      row("What is known already", e.background ? esc(e.background) : '<span class="muted">Nothing was written down</span>') +
      row("We expect", esc(e.h1)) + row("If the change does nothing", esc(e.h0)) + row("The one change", sides(e)) +
      row("Tickets", e.tickets + ", each planned once per side") + row("Looks at the result", looks(e)) + row("Smallest difference worth having", minDiff(e)) + row("Estimate", estimateText(e)) + "</dl>" +
      '<div class="sign"><p class="sign-max"><span>The most it may spend</span><strong>' + usd(e.budget_usd) + '</strong></p><p class="small muted">mifal stops the experiment before it goes over this amount.</p>' +
      '<div class="actions"><button type="button" class="btn btn-primary" id="approve" data-action="approve">Approve and sign</button><button type="button" class="btn" id="not-now" data-action="not-now" data-screen="experiment-list">Not now</button></div>' +
      '<p class="small muted">Not now leaves it waiting for you. Nothing is spent.</p></div></div>';
    const sign = '<div class="sheet" id="confirm-approval"><div class="sign sign-only"><h3 id="confirm-title" tabindex="-1" data-autofocus>Spend up to ' + usd(e.budget_usd) + "?</h3><p>" + esc(versus(e)) + " on " + e.tickets + " tickets. The estimate is " + usd(e.estimate.usd) + " and " + e.estimate.hours + " hours.</p>" +
      '<ul class="plain bullets"><li>The plan is locked and cannot be changed any more.</li><li>' + startsWhen(e) + "</li><li>You can stop it at any time. What is spent by then stays spent.</li></ul>" +
      '<p class="small" id="signed-by">Signed by you on ' + day(L.now) + " when you approve.</p>" +
      '<div class="actions"><button type="button" class="btn btn-primary" id="confirm-approve" data-action="confirm-approval">Approve up to ' + usd(e.budget_usd) + '</button><button type="button" class="btn" id="cancel-approve" data-action="cancel-approval">Back to the review</button></div></div></div>';
    return docHead(e) + timeline([
      questionStep(e, false), planStep(e, "done", false),
      step({ id: "approval", title: "Approval", kind: "current", open: true, sum: "Up to " + usd(e.budget_usd), body: confirm ? sign : review }),
      step({ id: "run", title: "Run", kind: "next", sum: "Starts after you approve" }),
      step({ id: "verdict", title: "Verdict", kind: "next", sum: "Looked at after " + e.looks.join(" and ") + " tickets" }),
    ]);
  }

  let stopReason = "", stopError = "";
  function runningDoc(e) {
    const p = e.progress, total = p.done + p.left_out + p.to_come;
    const stopping = route.state === "stop-confirmation-with-reason";
    let body;
    if (route.state === "error") {
      body = errorBox("run-error", L.ERRORS.run, "retry-run", "Try again");
    } else {
      const squares = "<span class=\"sq sq-done\"></span>".repeat(p.done) + "<span class=\"sq sq-out\"></span>".repeat(p.left_out) + "<span class=\"sq\"></span>".repeat(p.to_come);
      const todo = needsOwner(e.pause_code) ? "" : '<p class="small muted">You do not have to do anything.</p>';
      const pause = e.state === "paused" ? '<div class="pause" id="pause-reason" data-reason="' + e.pause_code + '"><p class="strong">' + esc(L.PAUSES[e.pause_code].title) + "</p><p>" + esc(e.pause_reason) + "</p>" + todo + "</div>" : "";
      body = pause + '<div id="progress"><p class="lead">' + p.done + " of " + total + ' tickets done</p><div class="squares" role="img" aria-label="' + p.done + " done, " + p.left_out + " left out, " + p.to_come + ' still to come">' + squares + "</div>" +
        '<ul class="legend plain"><li><span class="sq sq-done"></span>' + p.done + ' done</li><li><span class="sq sq-out"></span>' + p.left_out + ' left out</li><li><span class="sq"></span>' + p.to_come + " still to come</li></ul>" +
        (p.left_out ? '<p class="small muted">A ticket is left out when one side gave no plan. It counts for neither side.</p>' : "") + "</div>" +
        '<div id="spent"><p class="spent-line"><span><b>' + usd(p.spent_usd) + "</b> spent</span><span class=\"muted\">at most " + usd(e.budget_usd) + '</span></p><div class="meter" role="img" aria-label="' + usd(p.spent_usd) + " of " + usd(e.budget_usd) + ' spent"><span data-width="' + (p.spent_usd / e.budget_usd) * 100 + '"></span></div></div>';
      if (stopping) {
        body += '<form class="sheet stop" id="stop-form" data-form="stop" novalidate><h3 id="stop-title" tabindex="-1" data-autofocus>Stop experiment ' + e.id + "?</h3><p>The " + usd(p.spent_usd) + " already spent stays spent. There will be no verdict, and it cannot go on later.</p>" +
          field("stop_reason", "Why do you stop it?", { rows: 3, value: stopReason, error: stopError, hint: "Kept with the experiment, so you know it later." }) +
          '<div class="actions"><button type="submit" class="btn btn-danger" id="confirm-stop" data-action="confirm-stop">Stop the experiment</button><button type="button" class="btn" id="cancel-stop" data-action="cancel-stop">' + (e.state === "paused" ? "Keep it paused" : "Keep it running") + "</button></div></form>";
      } else {
        body += '<div class="actions"><button type="button" class="btn btn-stop" id="stop" data-action="stop">Stop experiment</button></div>';
      }
    }
    return docHead(e) + timeline([
      questionStep(e, false), planStep(e, "done", false), approvalDone(e),
      step({ id: "run", title: "Run", kind: "current", open: true, sum: p.done + " of " + total + " tickets done", body }),
      step({ id: "verdict", title: "Verdict", kind: "next", sum: "Opens when the experiment ends. Until then the result and the plans stay closed, so a lucky start cannot mislead anyone." }),
    ]);
  }

  function rangeFigure(e) {
    const r = e.result, SPAN = 18, pos = (v) => ((Math.max(-SPAN, Math.min(SPAN, v)) + SPAN) / (2 * SPAN)) * 100;
    const [lo, hi] = r.range, m = r.mean_difference, w = Math.abs(m).toFixed(1);
    const s = (v) => (v > 0 ? "+" : v < 0 ? "\u2212" : "") + Math.abs(v).toFixed(1);
    return '<figure class="range" id="mean-difference"><figcaption><p><b>' + (e.self_check ? "The two sides are " + w + " points apart on average." : m === 0 ? "Both sides are equal on average." : "B is " + w + " points " + (m > 0 ? "better" : "worse") + " on average.") + "</b> The real difference is most likely between " + s(lo) + " and " + s(hi) + '.</p></figcaption>' +
      '<div class="scale" aria-hidden="true"><span class="scale-band" data-left="' + pos(-e.min_difference) + '" data-width="' + (pos(e.min_difference) - pos(-e.min_difference)) + '"></span><span class="scale-zero"></span>' +
      '<span class="scale-range" data-left="' + pos(lo) + '" data-width="' + (pos(hi) - pos(lo)) + '"></span><span class="scale-dot" data-left="' + pos(m) + '"></span></div>' +
      '<div class="scale-ends small muted" aria-hidden="true"><span>A better</span><span>0</span><span>B better</span></div>' +
      '<p class="small muted">Dot: average. Bar: where the real difference most likely is. Grey band: under ' + e.min_difference + " points, too small to matter.</p></figure>";
  }

  function md(src) {
    let out = "", list = false;
    const inline = (t) => esc(t).replace(/`([^`]+)`/g, "<code>$1</code>");
    src.split("\n").forEach((line) => {
      const item = line.match(/^\d+\. (.*)/);
      if (item) { if (!list) out += "<ol>"; list = true; out += "<li>" + inline(item[1]) + "</li>"; return; }
      if (list) { out += "</ol>"; list = false; }
      if (/^## /.test(line)) out += "<h5>" + inline(line.slice(3)) + "</h5>";
      else if (line.trim()) out += "<p>" + inline(line) + "</p>";
    });
    return out + (list ? "</ol>" : "");
  }
  function planOf(e, t, k) {
    const p = t[k];
    const head = '<h4><span class="letter' + (k === "b" ? " letter-b" : "") + '">' + k.toUpperCase() + "</span>" + esc(side(e, k)) + "</h4>";
    if (!p) return '<section class="plan">' + head + '<p class="muted">There is no plan for this side.</p></section>';
    if (p.error) return '<section class="plan">' + head + "<p>" + esc(p.error) + "</p></section>";
    const missed = t.merged_files.filter((f) => !p.files.includes(f));
    const files = t.left_out ? "" : "<h5>Files it named</h5><ul class=\"files plain\">" + p.files.map((f) => {
      const hit = t.merged_files.includes(f);
      return '<li><code>' + esc(f) + '</code><span class="small ' + (hit ? "" : "muted") + '">' + (hit ? "merged" : "not merged") + "</span></li>";
    }).join("") + missed.map((f) => '<li class="missed"><code>' + esc(f) + '</code><span class="small">missed</span></li>').join("") + "</ul>";
    return '<section class="plan">' + head + '<p class="small muted">' + (t.left_out ? "" : pct(p.file_match) + " file match, ") + usd(p.cost_usd) + ", " + p.minutes + " min</p>" + '<div class="md">' + md(p.plan_md) + "</div>" + files + "</section>";
  }
  function ticketRow(e, t) {
    const words = { better: "B better", worse: "B worse", equal: "Equal" };
    return '<li><details class="ticket" id="ticket-' + t.ticket + '"><summary data-action="open-plans"><span class="ticket-title"><span class="muted">#' + t.ticket + "</span> " + esc(t.title) + "</span>" +
      (t.left_out ? '<span class="ticket-nums muted">Left out</span>' : '<span class="ticket-nums"><span>A ' + pct(t.a.file_match) + "</span><span>B " + pct(t.b.file_match) + '</span><b class="out-' + t.outcome + '">' + words[t.outcome] + "</b></span>") +
      '<span class="chev" aria-hidden="true"></span></summary>' + (t.left_out ? '<p class="small">' + esc(t.left_out) + "</p>" : '<p class="small muted">Side ' + t.first.toUpperCase() + " was planned first.</p>") + '<div class="plans">' + planOf(e, t, "a") + planOf(e, t, "b") + "</div></details></li>";
  }

  let decision = "", decisionNote = "", decisionError = "";
  function decisionBlock(e) {
    const repeat = '<a class="btn" id="repeat" data-action="repeat" data-screen="new-experiment-form" href="' + link("new-experiment-form", "prefilled", { repeat: e.id }) + '">Repeat on other tickets</a>';
    const repeatHint = '<p class="small muted">Repeat opens a new form with this plan filled in. Nothing is saved or spent yet.</p>';
    if (e.self_check || e.state === "stopped") {
      return '<section class="block" id="decision">' + (e.self_check ? "<h3>Nothing to decide</h3><p>A self-check tests the Lab, not a setting. It is not counted as a Trial.</p>" : "") + '<div class="actions">' + repeat + "</div>" + repeatHint + "</section>";
    }
    if (e.decision) {
      return '<section class="block" id="decision"><h3>Your decision</h3><p class="strong">' + esc(DECISIONS[e.decision](e)) + "</p>" + (e.decision_note ? "<p>" + esc(e.decision_note) + "</p>" : "") + '<p class="small muted">Written down on ' + day(e.updated) + ".</p>" + '<div class="actions">' + repeat + "</div>" + repeatHint + "</section>";
    }
    return '<section class="block" id="decision"><form data-form="decision" id="decision-form" novalidate><fieldset' + (decisionError ? ' aria-describedby="decision-error"' : "") + '><legend>Your decision</legend><div class="choices">' +
      Object.keys(DECISIONS).map((k) => '<label class="choice"><input type="radio" name="decision" id="decision-' + k + '" value="' + k + '"' + (decision === k ? " checked" : "") + "><span>" + esc(DECISIONS[k](e)) + "</span></label>").join("") + "</div>" +
      (decisionError ? '<p class="field-error" id="decision-error">' + esc(decisionError) + "</p>" : "") + "</fieldset>" +
      field("decision_note", "Note", { rows: 2, value: decisionNote, optional: true }) +
      '<div class="actions"><button type="submit" class="btn btn-primary" id="save-decision" data-action="save-decision">Save decision</button>' + repeat + '</div><p class="small muted" id="decision-final">A saved decision cannot be changed later. It only writes your decision down and does not change the settings of the Planner.</p></form></section>';
  }

  function resultDoc(e) {
    if (route.state === "error") return docHead(e) + errorBox("result-error", L.ERRORS.result, "retry-result", "Try again");
    const r = e.result, p = e.progress, v = VERDICTS[e.verdict], s = r.sides;
    let body = '<div id="verdict"><p class="verdict-name">' + (e.state === "stopped" ? "No verdict" : e.self_check ? "Self-check passed" : v.label) + '</p><p class="verdict-text">' + esc(r.text) + "</p>" +
      (e.state === "stopped" ? "<dl>" + row("Why you stopped it", esc(e.stop_reason)) + "</dl>" : '<p class="muted">' + esc(e.self_check ? "Both sides had the same setting. A real difference here would have meant that the Lab measures badly." : v.mean) + "</p>") + "</div>";
    if (r.range) {
      const c = r.counts;
      body += rangeFigure(e) + '<p id="counts">' + (e.self_check ? "Second side" : "B") + " was <b>better on " + c.better + "</b>, <b>equal on " + c.equal + "</b> and <b>worse on " + c.worse + "</b> of " + p.done + " tickets.</p>";
    }
    if (s) {
      const tr = (name, f) => '<tr><th scope="row">' + name + "</th><td>" + f(s.a) + "</td><td>" + f(s.b) + "</td></tr>";
      body += '<table id="sides"><caption class="sr">Both sides compared</caption><thead><tr><th scope="col"><span class="sr">Measure</span></th><th scope="col">A<span class="block small">' + esc(side(e, "a")) + '</span></th><th scope="col">B<span class="block small">' + esc(side(e, "b")) + "</span></th></tr></thead><tbody>" +
        tr("File match, average", (x) => pct(x.file_match)) + tr("Cost of one plan", (x) => usd(x.cost_usd)) + tr("Time for one plan", (x) => x.minutes + " min") + tr("Cost of all plans", (x) => usd(x.total_usd)) + "</tbody></table>";
    }
    body += '<p class="small muted" id="limit">' + esc(r.limit_text) + "</p>" + decisionBlock(e);
    if (r.tickets.length) {
      body += '<section class="block" id="tickets"><h3>Tickets and their plans</h3><p class="small muted">' + p.done + " counted, " + (p.left_out ? plural(p.left_out, "ticket", "tickets") + " left out" : "none left out") + '. Open a ticket to compare both plans.</p><ul class="plain tickets">' + r.tickets.map((t) => ticketRow(e, t)).join("") + "</ul></section>";
    }
    return docHead(e) + timeline([
      questionStep(e, false), planStep(e, "done", false), approvalDone(e),
      step({
        id: "run", title: "Run", kind: "done", date: e.updated, sum: plural(p.done, "ticket", "tickets") + " counted, " + usd(p.spent_usd) + " spent",
        body: "<dl>" + row("Tickets", p.done + " counted, " + p.left_out + " left out" + (p.to_come ? ", " + p.to_come + " never started" : "")) + row("Spent", usd(p.spent_usd) + " of at most " + usd(e.budget_usd)) +
          (r.left_out.length ? row("Left out", '<ul class="plain">' + r.left_out.map((l) => "<li>#" + l.ticket + ": " + esc(l.text) + "</li>").join("") + "</ul>") : "") + "</dl>",
      }),
      step({ id: "verdict-step", title: "Verdict", kind: "current", open: true, sum: esc(e.state === "stopped" ? "Stopped, no verdict" : v.label), body }),
    ]);
  }

  /* ---------- the form, step by step ---------- */
  function field(name, label, o) {
    const err = o.error, ids = [err && name + "-error", o.hint && name + "-hint"].filter(Boolean).join(" ");
    const attrs = ' id="f-' + name + '" name="' + name + '"' + (ids ? ' aria-describedby="' + ids + '"' : "") + (err ? ' aria-invalid="true"' : "") + (o.disabled ? " disabled" : "");
    let control;
    if (o.options) control = "<select" + attrs + ">" + o.options.map(([v, t]) => '<option value="' + v + '"' + (v === o.value ? " selected" : "") + ">" + esc(t) + "</option>").join("") + "</select>";
    else if (o.rows) control = "<textarea" + attrs + ' rows="' + o.rows + '">' + esc(o.value) + "</textarea>";
    else control = '<span class="unit">' + (o.before ? "<span>" + o.before + "</span>" : "") + '<input type="text" inputmode="decimal" autocomplete="off"' + attrs + ' value="' + esc(o.value) + '">' + (o.after ? "<span>" + o.after + "</span>" : "") + "</span>";
    return '<div class="field"><label for="f-' + name + '">' + label + (o.optional ? ' <span class="muted">(optional)</span>' : "") + "</label>" + (o.hint ? '<p class="small muted" id="' + name + '-hint">' + o.hint + "</p>" : "") + control +
      (err ? '<p class="field-error" id="' + name + '-error">' + esc(err) + "</p>" : "") + "</div>";
  }
  const modelOptions = Object.keys(L.MODELS).map((k) => [k, L.MODELS[k].name]);
  const effortOptions = Object.keys(L.EFFORTS).map((k) => [k, L.EFFORTS[k].name]);

  const blank = () => ({
    at: 0, kind: "planner", question: "", background: "", field: "effort", model: "claude-opus-5-6", effort: "medium", a: "medium", b: "high",
    h1: "", h0: L.H0, min_difference: "5", tickets: "", budget_usd: "", replicates: null, edit: null, errors: {},
  });
  const sample = () => Object.assign(blank(), {
    question: "Does low effort plan small tickets as well as medium effort?", background: "Small tickets take most of the plans, and low effort costs a third less.",
    a: "medium", b: "low", h1: "Low effort names the right files as often as medium effort on small tickets.", tickets: "20", budget_usd: "15",
  });
  function fromExperiment(e, edit) {
    const c = e.change || {}, f = blank();
    const text = (x) => (x === null || x === undefined ? "" : String(x));
    Object.assign(f, {
      kind: e.self_check ? "self_check" : "planner", question: e.question, background: edit ? e.background : "Repeats experiment " + e.id + ", which ended like this: " + e.result.text,
      field: c.field || f.field, model: c.model || f.model, effort: c.effort || (c.field === "effort" ? c.a : f.effort), a: c.a || f.a, b: c.b || f.b,
      h1: e.h1, h0: e.h0 || f.h0, min_difference: text(e.min_difference), tickets: text(e.tickets), budget_usd: text(e.budget_usd),
      replicates: edit ? e.replicates : e.id, edit: edit ? e.id : null,
    });
    const all = steps(f);
    const gap = all.findIndex((s) => Object.keys(check(s, f)).length);
    f.at = gap < 0 ? all.length - 1 : gap;
    return f;
  }
  const steps = (f) => (f.kind === "self_check" ? ["kind", "sides", "size"] : ["kind", "sides", "expect", "size"]);
  const TITLES = { kind: "Question", sides: "Two sides", expect: "What you expect", size: "Size and limit" };

  function check(id, f) {
    const x = {}, self = f.kind === "self_check";
    if (id === "kind" && !self && !f.question.trim()) x.question = "Write the question in one sentence.";
    if (id === "sides" && !self && f.a === f.b) x.b = "A and B are the same, so there is nothing to compare. Choose another setting for one of them.";
    if (id === "expect") {
      if (!f.h1.trim()) x.h1 = "Write what you expect to see.";
      if (!f.h0.trim()) x.h0 = "Write what you would see if the change does nothing.";
      if (!(Number(f.min_difference) >= 1 && Number(f.min_difference) <= 50)) x.min_difference = "Enter a number from 1 to 50.";
    }
    if (id === "size") {
      const n = Number(f.tickets);
      if (!(Number.isInteger(n) && n >= 10 && n <= 60)) x.tickets = "Enter a whole number from 10 to 60.";
      const max = Number(f.budget_usd);
      if (!(max > 0 && max <= 100)) x.budget_usd = "Enter an amount above $0 and at most $100.";
    }
    return x;
  }
  function settle(id, f) {
    if (id === "kind") return f.kind === "self_check" ? "Self-check: does the Lab find no difference when both sides are the same?" : f.question;
    if (id === "sides") {
      if (f.kind === "self_check") return L.MODELS[f.model].name + ", " + lower(L.EFFORTS[f.effort].name) + ", on both sides";
      const of = (v) => (f.field === "model" ? L.MODELS : L.EFFORTS)[v].name;
      return "A " + lower(of(f.a)) + ", B " + lower(of(f.b)) + ". Both with " + (f.field === "model" ? lower(L.EFFORTS[f.effort].name) : L.MODELS[f.model].name);
    }
    return f.h1 + " At least " + f.min_difference + " points.";
  }
  function formFields(id, f, busy) {
    const x = f.errors, self = f.kind === "self_check";
    const radio = (name, value, title, text) => '<label class="choice"><input type="radio" name="' + name + '" id="f-' + name + "-" + value + '" value="' + value + '"' + (f[name] === value ? " checked" : "") + "><span>" + title + (text ? '<span class="small muted block">' + text + "</span>" : "") + "</span></label>";
    if (id === "kind") {
      return '<fieldset><legend>What do you want to test?</legend><div class="choices">' + radio("kind", "planner", "Two settings of the Planner", "A Trial: both settings plan the same tickets, and the Lab compares the plans.") +
        radio("kind", "self_check", "The Lab itself", "A self-check: both sides are equal, so the Lab should find no difference.") + "</div></fieldset>" +
        (self ? "" : field("question", "Your question", { rows: 2, value: f.question, error: x.question, hint: "One sentence that can be answered with yes or no." }) + field("background", "What do you know already?", { rows: 3, value: f.background, optional: true }));
    }
    if (id === "sides") {
      if (self) return '<div class="pair">' + field("model", "Model on both sides", { options: modelOptions, value: f.model }) + field("effort", "Effort on both sides", { options: effortOptions, value: f.effort }) + "</div>";
      const o = f.field === "model" ? modelOptions : effortOptions;
      return '<fieldset><legend>What is different between A and B?</legend><div class="choices choices-row">' + radio("field", "effort", "The effort") + radio("field", "model", "The model") + "</div></fieldset>" +
        '<div class="pair">' + field("a", "A, as it is now", { options: o, value: f.a }) + field("b", "B, the change", { options: o, value: f.b, error: x.b }) + "</div>" +
        (f.field === "model" ? field("effort", "Effort on both sides", { options: effortOptions, value: f.effort }) : field("model", "Model on both sides", { options: modelOptions, value: f.model }));
    }
    if (id === "expect") {
      return field("h1", "What do you expect?", { rows: 2, value: f.h1, error: x.h1, hint: "Written down first, so the result cannot change your mind about it." }) + field("h0", "What if the change does nothing?", { rows: 2, value: f.h0, error: x.h0 }) +
        field("min_difference", "Smallest difference worth having", { value: f.min_difference, error: x.min_difference, after: "points", hint: "In file match: how well the files named in the plan fit the files that were merged." });
    }
    return '<div class="pair">' + field("tickets", "Number of tickets", { value: f.tickets, error: x.tickets, disabled: busy, hint: "From 10 to 60. More tickets give a surer answer." }) +
      field("budget_usd", "Most it may spend", { value: f.budget_usd, error: x.budget_usd, before: "$", disabled: busy, hint: "mifal stops before it goes over this." }) + "</div>" +
      '<p class="small muted">The draft shows an estimate in dollars and hours. Saving it spends nothing.</p>';
  }
  function formDoc() {
    const f = form, all = steps(f), busy = route.state === "saving", last = f.at === all.length - 1;
    const title = f.edit ? "Edit the draft of experiment " + f.edit : f.replicates ? "Repeat experiment " + f.replicates : "New experiment";
    const items = all.map((id, i) => {
      const head = '<span class="marker" aria-hidden="true"></span><div class="step-head"><h2' + (i === f.at ? ' id="form-step" tabindex="-1" data-autofocus' : "") + ">" + TITLES[id] + "</h2>";
      if (i > f.at) return '<li class="step is-next">' + head + "</div></li>";
      if (i < f.at) return '<li class="step is-done">' + head + '<p class="step-sum">' + esc(settle(id, f)) + '</p><button type="button" class="btn btn-small" id="change-' + id + '" data-action="change-step" data-step="' + i + '"' + (busy ? " disabled" : "") + ' aria-label="Change: ' + TITLES[id] + '">Change</button></div></li>';
      const problems = Object.keys(f.errors).length;
      return '<li class="step is-current">' + head + '</div><form class="step-body" data-form="wizard" id="wizard" novalidate>' +
        (route.state === "error" ? errorBox("save-error", L.ERRORS.save) : problems ? '<p class="alert" id="form-problem" role="alert">' + (problems === 1 ? "One answer needs a change." : problems + " answers need a change.") + "</p>" : "") +
        formFields(id, f, busy) + '<div class="actions"><button type="submit" class="btn btn-primary" id="' + (last ? "save-draft" : "next-step") + '" data-action="' + (last ? "save-draft" : "next-step") + '"' + (busy ? " disabled" : "") + ">" +
        (busy ? '<span class="spinner" aria-hidden="true"></span>Saving draft' : route.state === "error" ? "Try again" : last ? "Save draft" : "Next") + "</button>" +
        (i ? '<button type="button" class="btn" id="previous-step" data-action="change-step" data-step="' + (i - 1) + '"' + (busy ? " disabled" : "") + ">Back</button>" : "") + "</div></form></li>";
    });
    return '<a class="back" id="back-to-list" data-action="back" data-screen="experiment-list" href="' + link("experiment-list", many ? "many-items" : "loaded") + '">' + icon("arrow-left") + "All experiments</a>" +
      '<header class="doc-head"><p class="doc-meta">Step ' + (f.at + 1) + " of " + all.length + '</p><h1 id="doc-title" tabindex="-1">' + title + "</h1><p class=\"muted\">" +
      (f.replicates && !f.edit ? "The plan is filled in from experiment " + f.replicates + ". The Lab picks tickets that were not used there. " : "") + "This makes a draft. It runs only after you approve it.</p></header>" +
      (restored ? '<div class="notice restored" id="restored" role="status"><span>What you typed before is still here.</span><button type="button" class="btn btn-small" id="start-over" data-action="start-over"' + (busy ? " disabled" : "") + ">Start over</button></div>" : "") +
      (cleared ? '<div class="notice restored" id="form-cleared" role="status"><span>Form cleared.</span><button type="button" class="btn btn-small" id="undo-clear" data-action="undo-clear"' + (busy ? " disabled" : "") + ">Undo</button></div>" : "") +
      '<ol class="timeline" id="form-timeline">' + items.join("") + "</ol>";
  }

  /* ---------- list ---------- */
  function listRow(e, cur) {
    const p = e.progress;
    const line = {
      draft: () => "Draft", waiting: () => "Needs your approval", running: () => p.done + " of " + (p.done + p.left_out + p.to_come) + " tickets done",
      paused: () => L.PAUSES[e.pause_code].title, counted: () => (e.self_check ? "Self-check passed" : VERDICTS[e.verdict].label), decided: () => VERDICTS[e.verdict].label, stopped: () => "Stopped, no verdict",
    }[e.state]() + (e.state === "counted" && !e.self_check ? ". Needs your decision" : "");
    const cost = p ? usd(p.spent_usd) + " of " + usd(e.budget_usd) : e.budget_usd ? "up to " + usd(e.budget_usd) : "no limit set yet";
    const on = cur && cur.id === e.id;
    return '<li><a class="row" id="experiment-' + e.id + '" href="' + place(e) + '" data-action="open-experiment" data-screen="' + screenOf(e) + '"' + (on ? ' aria-current="true"' : "") + '><span class="row-top"><span class="muted">' + e.id + "</span>" + pill(e) + stamp(e.updated, "muted") + '</span><span class="row-q">' + esc(e.question) + '</span><span class="row-end"><span>' + esc(line) + '</span><span class="muted">' + cost + "</span></span></a></li>";
  }
  function listPane(cur) {
    const own = route.screen === "experiment-list", st = own ? route.state : "loaded", h = own ? "h1" : "h2";
    const s = L.summary(db);
    let body;
    if (st === "loading") body = '<div class="list-bones" role="status"><span class="sr">Loading the experiments</span>' + bones(6) + "</div>";
    else if (st === "error") body = '<div class="pad">' + errorBox("list-error", L.ERRORS.list, "retry-list", "Try again") + "</div>";
    else if (st === "empty") {
      body = '<div class="pad empty" id="list-empty"><p class="strong">No experiments yet</p><p>The Lab answers questions like: does the Planner work better with more effort? Both settings plan the same tickets, and you read which one named the right files.</p><p>A good first one is the self-check. It shows whether the Lab can be trusted.</p><a class="btn btn-primary" id="first-experiment" data-action="new-experiment" data-screen="new-experiment-form" href="' + link("new-experiment-form", "empty") + '">Write the first draft</a></div>';
    } else {
      const all = db.map((e) => (cur && cur.id === e.id ? cur : e)).sort((a, b) => (a.updated < b.updated ? 1 : -1));
      const mine = (e) => e.state === "waiting" || (e.state === "counted" && !e.self_check);
      const groups = [
        ["you", "Waits for you", all.filter(mine).sort((a, b) => (b.state === "waiting") - (a.state === "waiting"))], ["now", "Running now", all.filter((e) => e.state === "running" || e.state === "paused")],
        ["drafts", "Drafts", all.filter((e) => e.state === "draft")], ["ended", "Ended", all.filter((e) => !mine(e) && ["counted", "decided", "stopped"].includes(e.state))],
      ];
      body = '<p class="chance" id="chance-line">' + esc(s.text) + ' <span class="muted">A Trial compares two settings on the same tickets.</span></p>' + groups.filter((g) => g[2].length).map(([id, name, items]) => {
        const cut = id === "ended" ? items.slice(0, shown) : items, rest = items.length - cut.length;
        return '<section id="group-' + id + '"><h3 class="group">' + name + ' <span class="muted">' + items.length + '</span></h3><ul class="plain">' + cut.map((e) => listRow(e, cur)).join("") + "</ul>" +
          (rest ? '<div class="pad"><button type="button" class="btn wide" id="show-more" data-action="show-more">Show ' + Math.min(20, rest) + " more of " + rest + "</button></div>" : "") + "</section>";
      }).join("");
    }
    return '<section class="list-pane" id="lab-list" aria-label="Experiments"' + (own ? ' data-screen="experiment-list" data-state="' + st + '"' : "") + '><div class="list-head"><' + h + ' class="list-title"' + (own ? ' id="doc-title" tabindex="-1"' : "") + ">Lab</" + h + ">" +
      (st === "empty" ? "" : '<a class="btn" id="new-experiment" data-action="new-experiment" data-screen="new-experiment-form" href="' + link("new-experiment-form", "empty") + '">' + icon("plus") + "New experiment</a>") + "</div>" + body + "</section>";
  }
  function guide() {
    return '<div class="doc guide" id="verdict-guide"><h2>How to read a verdict</h2><p class="muted">Each Trial ends with one of five answers. Choose an experiment in the list to read it from question to verdict.</p><dl>' +
      Object.keys(VERDICTS).map((k) => row(VERDICTS[k].label, VERDICTS[k].mean)).join("") + "</dl><p class=\"small muted\">The range is where the real difference most likely is, after allowing for chance.</p></div>";
  }

  /* ---------- pages ---------- */
  function offPage() {
    return '<main class="page" id="lab-off" data-screen="experiment-list" data-state="toggle-off"><h1 id="doc-title" tabindex="-1">The Lab is turned off</h1><p>The Lab runs small experiments on the Planner and tells you which setting works better. It never spends money without your approval.</p><h2>To turn it on</h2><ol><li>Open Settings and go to the feature switches.</li><li>Turn on <code>mifal-1384-lab</code>.</li><li>Reload this page. Lab then appears in the menu.</li></ol></main>';
  }
  function attentionPage() {
    const ended = route.state === "ended", e = find(ended ? "counted" : "waiting");
    const live = e.state === (ended ? "counted" : "waiting");
    const entry = !live ? "" : '<li class="entry" id="attention-experiment-' + e.id + '"><div><p class="entry-kind">Lab, experiment ' + e.id + " " + stamp(e.updated, "muted") + "</p><h2>" + (ended ? "Verdict: " + VERDICTS[e.verdict].label.toLowerCase() : "Waits for your approval, up to " + usd(e.budget_usd)) + "</h2><p>" + esc(e.question) + '</p><p class="muted">' + (ended ? esc(e.result.text) + " It cost " + usd(e.progress.spent_usd) + "." : "Nothing is spent until you sign.") +
      '</p></div><a class="btn btn-primary" id="attention-open" data-action="' + (ended ? "read-verdict" : "review-experiment") + '" data-screen="' + screenOf(e) + '" href="' + place(e) + '">' + (ended ? "Read the verdict" : "Review and sign") + "</a></li>";
    const other = '<li class="entry" id="attention-run-298"><div><p class="entry-kind">Run, ticket #298 ' + stamp("2026-12-24T07:55:00Z", "muted") + '</p><h2>The Planner has a question</h2><p>Let a buyer change the delivery address after paying</p></div><button type="button" class="btn" id="attention-answer" data-action="outside-demo">Answer</button></li>';
    return '<main class="page" id="attention" data-screen="attention-page-entry" data-state="' + route.state + '"><h1 id="doc-title" tabindex="-1">Attention</h1><p class="muted">What waits for you, newest first.</p><ul class="plain entries">' + other + entry + "</ul></main>";
  }

  function render(focus) {
    const old = $("lab-list"), scroll = old ? old.scrollTop : 0;
    const off = route.screen === "experiment-list" && route.state === "toggle-off", att = route.screen === "attention-page-entry";
    const top = '<header class="top" id="top"><a class="brand" data-action="home" data-screen="attention-page-entry" href="' + link("attention-page-entry", "waiting-for-approval") + '">mifal</a><nav id="main-nav" aria-label="Main">' +
      '<a data-action="open-attention" data-screen="attention-page-entry" href="' + link("attention-page-entry", "waiting-for-approval") + '"' + (att ? ' aria-current="page"' : "") + '>Attention</a><button type="button" data-action="outside-demo">Runs</button>' +
      (off ? "" : '<a data-action="open-lab" data-screen="experiment-list" href="' + link("experiment-list", "loaded") + '"' + (att ? "" : ' aria-current="page"') + ">Lab</a>") + '<button type="button" data-action="outside-demo">Settings</button></nav></header>';
    let main;
    if (off) main = offPage();
    else if (att) main = attentionPage();
    else {
      const cur = current(), list = route.screen === "experiment-list";
      const doc = list ? guide() : '<article class="doc" data-screen="' + route.screen + '" data-state="' + route.state + '">' +
        (route.screen === "new-experiment-form" ? formDoc() : route.screen === "experiment-running" ? runningDoc(cur) : route.screen === "experiment-result" ? resultDoc(cur) : beforeDoc(cur)) + "</article>";
      main = '<main class="lab" data-view="' + (list ? "list" : "doc") + '">' + listPane(cur) + '<div class="doc-pane" id="lab-doc">' + doc + "</div></main>";
    }
    $("app").innerHTML = top + main;
    document.querySelectorAll("[data-width]").forEach((x) => { x.style.width = Math.min(100, x.dataset.width) + "%"; });
    document.querySelectorAll("[data-left]").forEach((x) => { x.style.left = x.dataset.left + "%"; });
    if ($("lab-list")) $("lab-list").scrollTop = scroll;
    if (focus) {
      const t = document.querySelector("[data-autofocus]");
      if (t) { t.focus({ preventScroll: true }); t.scrollIntoView({ block: "nearest" }); } else if ($("doc-title")) $("doc-title").focus({ preventScroll: true });
    }
    syncDemoBar();
  }

  /* ---------- entering a screen ---------- */
  function enter() {
    route = parse();
    const { screen, state } = route;
    if (state !== "loading" && state !== "saving") clearTimeout(timer);
    if (screen === "experiment-list") {
      const want = state === "many-items";
      if (want !== many && (want || state === "loaded")) { many = want; db = L.build(want); shown = 20; }
    }
    // An address of a step that is already over (Back after signing) opens the experiment where it is now.
    const e = route.id && find(route.id);
    if (e && state !== "loading" && state !== "error") {
      const ok = screen === "experiment-before-approval" ? e.state === (state === "draft" ? "draft" : "waiting")
        : screen === "experiment-running" ? (e.state === "running" || e.state === "paused") : screen === "experiment-result" ? !!e.result : true;
      if (!ok) { location.replace(place(e)); return; }
    }
    stopReason = stopError = decision = decisionNote = decisionError = "";
    const from = lastScreen; lastScreen = screen;
    if (screen === "new-experiment-form") openForm(from !== screen);
    const focus = !first; first = false;
    render(focus);
    if (focus && !document.querySelector("[data-autofocus]")) window.scrollTo(0, 0);
    if (focus && screen === "new-experiment-form") window.scrollTo(0, 0);
    // Back on the list: return to where the owner was, on the row that was opened.
    if (screen === "experiment-list" && from && from !== screen && listMemory && $("experiment-" + listMemory.id)) {
      window.scrollTo(0, listMemory.y);
      $("lab-list").scrollTop = listMemory.pane;
      $("experiment-" + listMemory.id).focus();
    }
    if (focusNext && $(focusNext)) $(focusNext).focus();
    focusNext = "";
    notice = "";
  }

  function openForm(arriving) {
    const { state } = route;
    const key = route.edit ? "edit:" + route.edit : route.repeat ? "repeat:" + route.repeat : "new";
    // A link to a sample state (saving, error, validation error) without a step shows the sample.
    const kept = route.step || state === "empty" || state === "prefilled" ? drafts.get(key) : null;
    if (arriving) { restored = !!kept; cleared = null; }
    if (kept) {
      form = kept;
      const top = Math.min(form.max, steps(form).length - 1);
      form.at = Math.max(0, Math.min(route.step ? Number(route.step) - 1 : form.at, top));
      form.errors = state === "validation-error" ? check(steps(form)[form.at], form) : {};
      if (!route.step && form.at > 0) {
        // Rebuild the steps behind this one, so Back still goes step by step.
        for (let i = 0; i <= form.at; i++) history[i ? "pushState" : "replaceState"]({ wiz: i }, "", address(state, { step: i + 1 }));
        route.step = String(form.at + 1);
      }
      return;
    }
    const src = find(route.edit || route.repeat);
    if (state === "prefilled" && src && (route.edit || src.result)) form = fromExperiment(src, !!route.edit);
    else if (state === "validation-error") { form = Object.assign(sample(), { at: 1, b: "medium" }); form.errors = check("sides", form); }
    else if (state === "saving" || state === "error") form = Object.assign(sample(), { at: 3 });
    else form = blank();
    form.key = key;
    form.max = form.at;
  }

  function toast(text) {
    const t = $("toast");
    clearTimeout(toastTimer);
    t.textContent = text; t.hidden = false;
    toastTimer = setTimeout(() => { t.hidden = true; }, 5000);
  }
  function put(e) {db = db.map((x) => (x.id === e.id ? e : x)); }
  function openWith(e, text) { put(e); notice = text; go(place(e)); }
  const change = (e, o) => Object.assign({}, e, o, { updated: L.now });

  function save() {
    silent("saving"); render(false);
    later(() => {
      const id = form.edit || Math.max(...db.map((e) => e.id)) + 1;
      const e = L.draftFrom(form, id);
      if (form.edit) put(e); else db = [e].concat(db);
      drafts.drop(form.key);
      silent(baseState()); // Back from the draft must not land on a spinner.
      notice = "Draft saved. Nothing was spent.";
      go(place(e));
    });
  }

  const actions = {
    "retry-list": () => { go(link("experiment-list", "loading")); later(() => go(link("experiment-list", "loaded"))); },
    "retry-plan": () => { const e = current(); go(link("experiment-before-approval", "loading", { id: e.id })); later(() => go(place(e))); },
    "retry-run": () => go(place(current())),
    "retry-result": () => go(place(current())),
    "show-more": () => { const from = shown; shown += 20; render(false); const rows = document.querySelectorAll("#group-ended .row"); if (rows[from]) rows[from].focus({ preventScroll: true }); },
    "move-to-approval": () => openWith(change(current(), { state: "waiting" }), "Moved to approval. Nothing is spent until you sign."),
    "not-now": () => { go(link("experiment-list", many ? "many-items" : "loaded")); toast("Still waiting for you. Nothing was spent."); },
    approve: () => go(link("experiment-before-approval", "confirm-approval", { id: current().id })),
    "cancel-approval": () => { focusNext = "approve"; go(place(current())); },
    "confirm-approval": () => {
      const e = current(), other = db.find((x) => x.state === "running" && x.id !== e.id);
      openWith(change(e, {
        state: other ? "paused" : "running", pause_code: other ? "experiment" : "", locked_at: L.now, plan_hash: "93af02c7de",
        progress: { done: 0, left_out: 0, to_come: e.tickets, spent_usd: 0 },
      }), "Approved up to " + usd(e.budget_usd) + ". The plan is locked.");
    },
    // A sample pause is kept, so the confirmation shows the same numbers as the page before it.
    stop: () => { const e = current(); put(e); go(link("experiment-running", "stop-confirmation-with-reason", { id: e.id })); },
    "cancel-stop": () => { focusNext = "stop"; go(place(current())); },
    "change-step": (b) => toStep(Number(b.dataset.step)),
    "start-over": () => {
      cleared = form; drafts.drop(form.key); restored = false;
      history.replaceState(null, "", address(baseState(), { step: undefined }));
      focusNext = "undo-clear";
      enter();
    },
    "undo-clear": () => {
      form = cleared; cleared = null; restored = true; keep();
      history.replaceState(history.state, "", address(baseState(), { step: form.at + 1 }));
      enter();
    },
    "outside-demo": () => { const n = $("demo-note"); n.textContent = "This part of mifal is not in the demo."; n.hidden = false; setTimeout(() => { n.hidden = true; }, 2200); },
  };

  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-action]");
    if (b && b.type !== "submit" && actions[b.dataset.action]) actions[b.dataset.action](b);
    const r = ev.target.closest("a.row");
    if (r) listMemory = { id: r.id.replace("experiment-", ""), y: window.scrollY, pane: $("lab-list").scrollTop };
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || ev.target.closest("#demo-states")) return;
    const cancel = { "stop-confirmation-with-reason": "cancel-stop", "confirm-approval": "cancel-approval" }[route.state];
    if (cancel && $(cancel)) { ev.preventDefault(); actions[cancel](); }
  });

  document.addEventListener("submit", (ev) => {
    const kind = ev.target.dataset.form;
    if (!kind) return;
    ev.preventDefault();
    if (kind === "stop") {
      if (!stopReason.trim()) { stopError = "Write a short reason before you stop it."; render(false); $("f-stop_reason").focus(); return; }
      openWith(L.stop(current(), stopReason.trim()), "Stopped. Nothing more is spent.");
    } else if (kind === "decision") {
      if (!decision) { decisionError = "Choose one of the three."; render(false); $("decision-adopted").focus(); return; }
      openWith(change(current(), { state: "decided", decision, decision_note: decisionNote.trim() }), "Decision saved.");
    } else if (kind === "wizard") {
      const all = steps(form), id = all[form.at];
      form.errors = check(id, form);
      const bad = Object.keys(form.errors);
      if (bad.length) { silent("validation-error"); keep(); render(false); $("f-" + bad[0]).focus(); return; }
      if (form.at < all.length - 1) { toStep(form.at + 1); return; }
      keep();
      save();
    }
  });

  document.addEventListener("input", (ev) => {
    const { name, value } = ev.target;
    if (name === "stop_reason") stopReason = value;
    else if (name === "decision_note") decisionNote = value;
    else if (name === "decision") decision = value;
    else if (ev.target.closest("#wizard") && name in form) {
      form[name] = value;
      if (name === "field") { form.a = value === "model" ? "claude-sonnet-5-6" : "medium"; form.b = value === "model" ? "claude-opus-5-6" : "high"; }
      keep();
      if (name !== "kind" && name !== "field") return;
      form.errors = {};
      render(false);
      $("f-" + name + "-" + value).focus();
    }
  });

  // An open select closes when the screen folds or turns.
  const closeSelect = () => { const a = document.activeElement; if (a && a.tagName === "SELECT") a.blur(); };
  window.addEventListener("resize", closeSelect);
  window.addEventListener("orientationchange", closeSelect);

  /* ---------- demo bar (not part of the design) ---------- */
  function syncDemoBar() {
    const s = SCREENS.find((x) => x[0] === route.screen);
    $("demo-screen").value = route.screen;
    $("demo-state").innerHTML = s[2].map((x, i) => '<option value="' + i + '">' + x[1] + "</option>").join("");
    const exact = s[2].findIndex((x) => x[0] === route.state && x[2] && Object.keys(x[2]).every((k) => route[k] === x[2][k]));
    $("demo-state").value = String(exact >= 0 ? exact : s[2].findIndex((x) => x[0] === route.state));
  }
  function jump(screen, i) {
    clearTimeout(timer);
    $("toast").hidden = true;
    const x = SCREENS.find((s) => s[0] === screen)[2][i];
    many = x[0] === "many-items"; db = L.build(many); shown = 20; notice = "";
    drafts.clear(); listMemory = null; lastScreen = null;
    go(link(screen, x[0], x[2]));
  }
  $("demo-screen").innerHTML = SCREENS.map((s) => '<option value="' + s[0] + '">' + s[1] + "</option>").join("");
  $("demo-screen").addEventListener("change", (ev) => jump(ev.target.value, 0));
  $("demo-state").addEventListener("change", (ev) => jump($("demo-screen").value, Number(ev.target.value)));
  $("demo-theme").addEventListener("click", (ev) => {
    const next = { undefined: "dark", dark: "light" }[document.documentElement.dataset.theme];
    if (next) document.documentElement.dataset.theme = next; else delete document.documentElement.dataset.theme;
    ev.target.textContent = "Theme: " + (next || "auto");
  });

  window.addEventListener("hashchange", enter);
  enter();
})();
