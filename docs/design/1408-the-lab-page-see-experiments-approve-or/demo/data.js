/* Fake data, shaped like LabExperiment, LabTicketPlans, LabTicketSide and LabEstimateSides.
   This file plays the server: every count, estimate, range and verdict is made here. The page only shows them. */
(function () {
  "use strict";

  const MODELS = {
    "claude-haiku-5-5": { name: "Haiku 5.5", usd: 0.12, minutes: 1.9 },
    "claude-sonnet-5-6": { name: "Sonnet 5.6", usd: 0.36, minutes: 3.6 },
    "claude-opus-5-6": { name: "Opus 5.6", usd: 0.51, minutes: 4.9 },
    "claude-fable-5-2": { name: "Fable 5.2", usd: 0.92, minutes: 6.2 },
  };
  const EFFORTS = {
    low: { name: "Low effort", times: 0.41 },
    medium: { name: "Medium effort", times: 0.63 },
    high: { name: "High effort", times: 1 },
    xhigh: { name: "Extra high effort", times: 1.53 },
    max: { name: "Max effort", times: 2.06 },
  };
  const SAMPLES = { "claude-opus-5-6": 34, "claude-sonnet-5-6": 21, "claude-haiku-5-5": 9 };

  const HAIKU = "claude-haiku-5-5", SONNET = "claude-sonnet-5-6", OPUS = "claude-opus-5-6", FABLE = "claude-fable-5-2";

  // number | title | file ~ step | file ~ step | file ~ step
  const TICKETS = [
    "212|Show the delivery date in the order list|src/orders/list.ts~add a column with the delivery date|src/orders/format.ts~write the date in the reader's own format|src/api/orders.ts~send `delivery_date` with every order",
    "215|Let a buyer cancel an order within an hour|src/orders/cancel.ts~check the hour against the server clock|src/api/orders.ts~add the cancel address|src/mail/cancelled.ts~send a short mail to the buyer",
    "219|The search forgets its filters after going back|src/search/filters.ts~keep the filters in the address|src/search/page.ts~read the filters when the page opens|src/router/history.ts~stop clearing the query on back",
    "223|Export the monthly invoice as a PDF|src/invoices/export.ts~build the file from the invoice lines|src/invoices/template.ts~add the page layout|src/api/invoices.ts~add the download address",
    "226|Warn when stock is lower than the order|src/stock/check.ts~compare the stock with the open orders|src/orders/form.ts~show the warning under the amount|src/api/stock.ts~return the free stock per item",
    "231|Two people edit one order and the last one wins|src/orders/save.ts~refuse a save with an old version number|src/orders/conflict.ts~show both versions to the second person|src/db/orders.sql~add a version column",
    "234|Add a dark theme to the supplier pages|src/theme/tokens.css~add the dark values|src/suppliers/page.css~replace the fixed greys|src/theme/switch.ts~remember the choice",
    "238|Upload of a large price list times out|src/prices/upload.ts~send the file in parts|src/api/prices.ts~accept parts and join them|src/jobs/prices.ts~read the list in the background",
    "241|Round prices the same way everywhere|src/prices/round.ts~write one rounding rule|src/cart/total.ts~use the rule in the cart|src/invoices/lines.ts~use the rule on invoices",
    "245|Remind a buyer of an unpaid invoice|src/jobs/reminders.ts~look for unpaid invoices each morning|src/mail/reminder.ts~write the mail|src/invoices/state.ts~remember when a reminder went out",
    "248|The cart shows a removed item after a reload|src/cart/store.ts~drop removed items before saving|src/cart/page.ts~read the cart once|src/api/cart.ts~return only items that are still for sale",
    "252|Give each supplier its own delivery days|src/suppliers/days.ts~keep the days per supplier|src/suppliers/form.ts~add seven checkboxes|src/orders/format.ts~use the days for the first possible date",
    "256|Sort the order list by any column|src/orders/list.ts~make the headers buttons|src/api/orders.ts~accept a sort field|src/orders/sort.ts~keep the order steady for equal values",
    "259|Sign in again without losing the form|src/auth/session.ts~notice the end of a session early|src/auth/dialog.ts~ask for the password in place|src/orders/form.ts~keep what was typed",
    "263|Show why a payment was refused|src/payments/errors.ts~give each code a plain sentence|src/payments/page.ts~show the sentence above the form|src/api/payments.ts~pass the bank's code on",
    "267|Copy an old order into a new one|src/orders/copy.ts~copy the lines without the old prices|src/orders/page.ts~add the button|src/prices/current.ts~look up the prices of today",
    "271|The stock page is slow with many items|src/stock/page.ts~draw only the visible rows|src/api/stock.ts~send the items in pages|src/db/stock.sql~add an index on the item name",
    "274|Let a supplier confirm an order by link|src/suppliers/confirm.ts~check the link and its end date|src/mail/order.ts~put the link in the mail|src/api/suppliers.ts~add the confirm address",
    "278|Keep a history of price changes|src/prices/history.ts~write a line for every change|src/prices/page.ts~show the last ten changes|src/db/prices.sql~add the history table",
    "282|Print a packing list for an order|src/orders/packing.ts~group the lines by shelf|src/orders/print.css~fit the list on one page|src/orders/page.ts~add the print button",
  ].map((line) => {
    const [number, title, ...steps] = line.split("|");
    return { number: Number(number), title, steps: steps.map((s) => s.split("~")) };
  });
  const LEFT = [
    { ticket: 229, title: "Move the old mails to the new sender", text: "Side B gave no plan within the time limit." },
    { ticket: 250, title: "Rename the warehouse fields", text: "The commit it started from is no longer in the repository." },
  ];

  const BASE = [58, 64, 71, 49, 55, 62, 67, 52, 60, 73, 46, 69, 57, 63, 72, 51, 66, 59, 70, 54];
  const DELTAS = {
    clear: [12, 8, 0, 15, 22, -4, 9, 11, 18, 0, 14, 7, 25, -6, 10, 13, 0, 16, 9, 11],
    clear2: [9, 14, 0, 6, 11, 17, -3, 8, 12, 20, 0, 7, 15, 5, -5, 10, 13, 9, 18, 4],
    leaning: [10, 0, 14, -8, 9, 22, -5, 0, 12, -14, 16, 7, 0, 8, -6, 17],
    leaning2: [8, 0, 15, -7, 11, 19, -9, 6, 0, 13, -4, 14],
    same: [2, -3, 0, 0, 4, -2, 1, 0, -4, 3, 0, 5, -1, 0, 2, -5, 0, 3, 0, -2],
    worse: [-14, -8, 0, -20, 5, -11, -17, -6, 0, -25, -9, 3, -12, -18, -7, -10],
    unsure: [20, -15, 0, 12, -18, 25, -6, 0, 9, -11],
    equal: [1, 0, -2, 0, 3, -1, 0, 2, 0, -3, 1, 0],
    stopped: [4, 0, 9, -3, 6],
  };
  const T = { 10: 2.26, 12: 2.2, 16: 2.13, 20: 2.09 };
  const LIMIT = "File match only says whether the plan named the right files. It does not say whether the code that followed was good.";

  const r2 = (x) => Math.round(x * 100) / 100;
  const r1 = (x) => Math.round(x * 10) / 10;

  function sidesOf(change) {
    const one = (v) => ({
      model: change.field === "model" ? v : change.model,
      effort: change.field === "effort" ? v : change.effort,
    });
    return { a: one(change.a), b: one(change.b) };
  }
  const usdOf = (s) => MODELS[s.model].usd * EFFORTS[s.effort].times;
  const minutesOf = (s) => MODELS[s.model].minutes * Math.sqrt(EFFORTS[s.effort].times);
  const label = (change, v) => (change.field === "model" ? MODELS[v].name : EFFORTS[v].name);

  function estimate(change, tickets) {
    if (!change || !tickets) return null;
    const s = sidesOf(change);
    const side = (x) => {
      const samples = SAMPLES[x.model] || 0;
      return { basis: samples ? "history" : "price_ratio", usd: r2(usdOf(x)), minutes: r1(minutesOf(x)), samples };
    };
    const a = side(s.a), b = side(s.b);
    return { usd: r2((a.usd + b.usd) * tickets), hours: r1(((a.minutes + b.minutes) * tickets) / 60), sides: { a, b } };
  }

  function planSide(ticket, setting, names, extra, match, careful, i) {
    const steps = ticket.steps.filter((_, n) => names.includes(n));
    const files = steps.map((s) => s[0]);
    if (extra) files.push("src/shared/helpers.ts");
    const lines = steps.map((s, n) => (n + 1) + ". In `" + s[0] + "`, " + s[1] + ".");
    if (extra) lines.push((steps.length + 1) + ". In `src/shared/helpers.ts`, add a small helper for this.");
    let md = "## Goal\n" + ticket.title + ".\n\n## Steps\n" + lines.join("\n") + "\n\n## Check\nRun the tests of `" +
      files[0].split("/").slice(0, 2).join("/") + "` and try it once by hand.";
    if (careful) md += "\n\n## Risk\nOther pages read `" + files[files.length - 1] + "` too. Look at them before changing it.";
    const wobble = 1 + ((i * 7) % 5 - 2) * 0.06;
    return {
      model: setting.model, effort: setting.effort, plan_md: md, files,
      file_match: match / 100, cost_usd: r2(usdOf(setting) * wobble), minutes: r1(minutesOf(setting) * wobble),
      questions: 0, error: "",
    };
  }

  function ticketPlans(change, deltas) {
    const s = sidesOf(change);
    const rows = deltas.map((delta, i) => {
      const t = TICKETS[i], a = BASE[i];
      const less = a >= 60 ? [0, 1] : [0];
      const namesA = delta < 0 ? [0, 1, 2] : less;
      const namesB = delta > 0 ? [0, 1, 2] : less;
      return {
        ticket: t.number, title: t.title, first: i % 2 ? "b" : "a", left_out: null,
        outcome: delta > 0 ? "better" : delta < 0 ? "worse" : "equal",
        merged_files: t.steps.map((x) => x[0]),
        a: planSide(t, s.a, namesA, delta > 0 && a < 60, a, false, i),
        b: planSide(t, s.b, namesB, delta < 0, a + delta, true, i + 2),
      };
    });
    return rows;
  }
  function leftRow(change, left) {
    const s = sidesOf(change);
    const t = { title: left.title, steps: [["src/mail/sender.ts", "replace the old sender"], ["src/mail/old.ts", "remove what is no longer used"]] };
    const gone = left.text.indexOf("commit") > 0;
    return {
      ticket: left.ticket, title: left.title, first: "a", left_out: left.text, outcome: null, merged_files: [],
      a: gone ? null : planSide(t, s.a, [0, 1], false, 0, false, 1),
      b: gone ? null : Object.assign(planSide(t, s.b, [0], false, 0, false, 1), { plan_md: "", files: [], error: "No plan came back within 15 minutes." }),
    };
  }

  function sentence(verdict, change, mean, min, self) {
    if (self) return "The Lab works as it should: two equal sides came out equal.";
    const b = label(change, change.b), m = Math.abs(mean).toFixed(1);
    return {
      clear: b + " named the right files more often: " + m + " points better on average, and chance alone is an unlikely reason.",
      leaning: b + " looks better by " + m + " points, but the range still touches zero, so chance could explain it.",
      no_difference_seen: "No difference worth having: on average the two sides are less than " + min + " points apart.",
      worse: b + " named the right files less often: " + m + " points worse on average.",
      not_proven: "The tickets disagree too much to say which side is better.",
    }[verdict];
  }

  const at = (day, time) => day + "T" + (time || "09:30") + ":00Z";

  function experiment(o) {
    const base = {
      repo: "acme/orderdesk", mode: "trial", version: 1, previous_id: null, replicates: null, stop_reason: "", verdict: null,
      result: null, decision: null, decision_note: "", locked_at: null, plan_hash: "", replication: null, source: "owner",
      background: "", background_refs: [], h1: "", h0: "", other_explanations: "", change: null, step: "planner",
      main_measure: "file_match", side_measures: ["cost_usd", "minutes"], min_difference: 5, tickets: null, looks: [],
      budget_usd: null, self_check: "", pause_code: "", pause_reason: "", progress: null,
    };
    const e = Object.assign(base, o);
    e.updated = e.updated || e.created;
    e.estimate = e.estimate === undefined ? estimate(e.change, e.tickets) : e.estimate;
    return e;
  }

  function ended(o, deltas, leftCount) {
    const e = experiment(o);
    const left = LEFT.slice(0, leftCount);
    const rows = ticketPlans(e.change, deltas);
    const n = deltas.length;
    const sum = (f) => rows.reduce((x, r) => x + f(r), 0);
    const spent = r2(sum((r) => r.a.cost_usd + r.b.cost_usd) + left.length * usdOf(sidesOf(e.change).a));
    const mean = deltas.reduce((x, d) => x + d, 0) / n;
    const sd = Math.sqrt(deltas.reduce((x, d) => x + (d - mean) * (d - mean), 0) / (n - 1));
    const half = (T[n] || 2.1) * sd / Math.sqrt(n);
    const side = (k) => ({
      file_match: sum((r) => r[k].file_match) / n, cost_usd: r2(sum((r) => r[k].cost_usd) / n),
      minutes: r1(sum((r) => r[k].minutes) / n), total_usd: r2(sum((r) => r[k].cost_usd)),
    });
    const count = (k) => rows.filter((r) => r.outcome === k).length;
    const stopped = e.state === "stopped";
    e.tickets = o.tickets || n + left.length;
    e.looks = o.looks || [Math.ceil(e.tickets / 2), e.tickets];
    e.estimate = estimate(e.change, e.tickets);
    e.progress = { done: n, left_out: left.length, to_come: e.tickets - n - left.length, spent_usd: spent };
    e.result = {
      text: stopped ? "You stopped it after " + (n + left.length) + " of " + e.tickets + " tickets (" + n + " counted" + (left.length ? ", " + left.length + " left out" : "") + "), so there is no verdict." :sentence(e.verdict, e.change, mean, e.min_difference, e.self_check),
      counts: stopped ? null : { better: count("better"), equal: count("equal"), worse: count("worse") },
      mean_difference: stopped ? null : r1(mean),
      range: stopped ? null : [r1(mean - half), r1(mean + half)],
      sides: { a: side("a"), b: side("b") },
      left_out: left, limit_text: LIMIT,
      tickets: rows.concat(left.map((l) => leftRow(e.change, l))),
    };
    return e;
  }

  const H0 = "Both sides name the right files equally often. Any difference is chance.";
  const LONG = "When a ticket touches the order list, the supplier pages, the price rules and the monthly invoice all at once, does the Planner name more of the files that are merged in the end if it works with more effort, or does it only write a longer plan that names the same files and adds others like src/suppliers/deliverydays/exceptionsandholidaysforallregionscombined/calculatefirstpossibledeliverydate.ts that nobody ever changes?";

  function build(many) {
    const off = many ? 52 : 0;
    const list = [
      experiment({
        id: 17 + off, key: "long", state: "draft", created: at("2026-12-23", "21:12"), question: LONG,
        min_difference: null, estimate: null,
      }),
      experiment({
        id: 16 + off, key: "draft", state: "draft", created: at("2026-12-23", "16:40"),
        question: "Is low effort enough for the Planner on small tickets?",
        background: "Small tickets take most of the plans. Low effort costs less than half of high effort, but nobody has measured what is lost.",
        background_refs: ["Experiment " + (10 + off)],
        h1: "Low effort names the right files less often than high effort, even on small tickets.", h0: H0,
        other_explanations: "Small tickets change few files, so one missed file weighs heavily.",
        change: { field: "effort", a: "high", b: "low", model: OPUS }, tickets: 20, looks: [10, 20], budget_usd: 20,
      }),
      experiment({
        id: 15 + off, key: "waiting", state: "waiting", created: at("2026-12-22", "14:05"), updated: at("2026-12-23", "08:15"), replicates: 12 + off,
        question: "Does high effort still help the Planner name the right files, on other tickets?",
        background: "Experiment " + (12 + off) + " leaned towards high effort by 5.1 points, but its range still touched zero. This one repeats it on tickets that were not used before.",
        background_refs: ["Experiment " + (12 + off)],
        h1: "With high effort the Planner names the right files more often than with medium effort.", h0: H0,
        other_explanations: "The new tickets may be easier than the first ones. Both sides get the same tickets, so this does not favour one side.",
        change: { field: "effort", a: "medium", b: "high", model: OPUS }, tickets: 24, looks: [12, 24], budget_usd: 26,
      }),
      experiment({
        id: 14 + off, key: "running", state: "running", created: at("2026-12-21", "10:20"), locked_at: at("2026-12-23", "18:20"), plan_hash: "7c1e90b4d2",
        question: "Does Fable 5.2 name the right files more often than Opus 5.6?",
        background: "Opus 5.6 plans every ticket today. Fable 5.2 costs almost twice as much per plan.",
        h1: "Fable 5.2 names the right files more often than Opus 5.6.", h0: H0,
        change: { field: "model", a: OPUS, b: FABLE, effort: "high" }, tickets: 20, looks: [10, 20], budget_usd: 36,
        progress: { done: 7, left_out: 1, to_come: 12, spent_usd: 10.72 },
      }),
      ended({
        id: 13 + off, key: "counted", state: "counted", created: at("2026-12-17"), locked_at: at("2026-12-18", "08:50"), updated: at("2026-12-22", "03:41"), plan_hash: "b20f6a81ce",
        question: "Does Sonnet 5.6 name the right files more often than Haiku 5.5?", verdict: "clear",
        background: "Haiku 5.5 plans the small tickets today because it is the cheapest.",
        h1: "Sonnet 5.6 names the right files more often than Haiku 5.5.", h0: H0,
        change: { field: "model", a: HAIKU, b: SONNET, effort: "high" }, budget_usd: 14,
      }, DELTAS.clear, 2),
      ended({
        id: 12 + off, key: "decided", state: "decided", created: at("2026-12-12"), locked_at: at("2026-12-12", "19:02"), updated: at("2026-12-22", "13:58"), plan_hash: "41dd07e3f9",
        question: "Does high effort help the Planner name the right files?", verdict: "leaning",
        decision: "new_experiment", decision_note: "Promising, but not enough. Try it on tickets we have not used yet.",
        background: "High effort costs about 60 % more per plan than medium effort.",
        h1: "With high effort the Planner names the right files more often than with medium effort.", h0: H0,
        change: { field: "effort", a: "medium", b: "high", model: OPUS }, budget_usd: 20,
      }, DELTAS.leaning, 1),
      ended({
        id: 11 + off, key: "stopped", state: "stopped", created: at("2026-12-10"), locked_at: at("2026-12-10", "20:30"), updated: at("2026-12-11", "07:44"), plan_hash: "e95b3c1207",
        question: "Is max effort worth its price for the Planner?", stop_reason: "It costs more per ticket than I want to pay for plans. I will compare medium and high effort first.",
        h1: "Max effort names the right files more often than medium effort.", h0: H0,
        change: { field: "effort", a: "medium", b: "max", model: OPUS }, budget_usd: 32, tickets: 20,
      }, DELTAS.stopped, 1),
      ended({
        id: 10 + off, key: "clear", state: "decided", created: at("2026-12-05"), locked_at: at("2026-12-05", "17:10"), updated: at("2026-12-08", "08:12"), plan_hash: "0a7be4419d",
        question: "Does Sonnet 5.6 plan better with medium effort than with low effort?", verdict: "clear",
        decision: "adopted", decision_note: "Worth the few cents.",
        h1: "Medium effort names the right files more often than low effort.", h0: H0,
        change: { field: "effort", a: "low", b: "medium", model: SONNET }, budget_usd: 12,
      }, DELTAS.clear2, 2),
      ended({
        id: 9 + off, key: "same", state: "decided", created: at("2026-12-01"), locked_at: at("2026-12-01", "18:44"), updated: at("2026-12-04", "09:20"), plan_hash: "c6310fd58a",
        question: "Does extra high effort beat high effort for the Planner?", verdict: "no_difference_seen",
        decision: "rejected", decision_note: "Half as expensive again and nothing gained.",
        h1: "Extra high effort names the right files more often than high effort.", h0: H0,
        change: { field: "effort", a: "high", b: "xhigh", model: OPUS }, budget_usd: 36,
      }, DELTAS.same, 1),
      ended({
        id: 8 + off, key: "worse", state: "decided", created: at("2026-11-27"), locked_at: at("2026-11-27", "21:05"), updated: at("2026-11-30", "10:02"), plan_hash: "58ef2290b7",
        question: "Can Haiku 5.5 plan as well as Opus 5.6 for less money?", verdict: "worse",
        decision: "rejected", decision_note: "",
        h1: "Haiku 5.5 names the right files at least as often as Opus 5.6.", h0: H0,
        change: { field: "model", a: OPUS, b: HAIKU, effort: "high" }, budget_usd: 16,
      }, DELTAS.worse, 1),
      ended({
        id: 7 + off, key: "unsure", state: "decided", created: at("2026-11-23"), locked_at: at("2026-11-23", "19:30"), updated: at("2026-11-26", "12:15"), plan_hash: "f3047cc16e",
        question: "Does Opus 5.6 name the right files more often than Sonnet 5.6?", verdict: "not_proven",
        decision: "new_experiment", decision_note: "Too few tickets. Next time at least 20.",
        h1: "Opus 5.6 names the right files more often than Sonnet 5.6.", h0: H0,
        change: { field: "model", a: SONNET, b: OPUS, effort: "high" }, budget_usd: 14,
      }, DELTAS.unsure, 2),
      ended({
        id: 6 + off, key: "self", state: "counted", created: at("2026-11-20"), locked_at: at("2026-11-20", "18:00"), updated: at("2026-11-21", "06:32"), plan_hash: "9d18a5e072",
        question: "Does the Lab find no difference when both sides are the same?", verdict: "no_difference_seen", self_check: "same_same",
        h1: "The Lab reports a difference although there is none.", h0: "Both sides come out equal, apart from small chance differences.",
        change: { field: "effort", a: "medium", b: "medium", model: OPUS }, budget_usd: 12,
      }, DELTAS.equal, 0),
      ended({
        id: 5 + off, key: "leaning", state: "decided", created: at("2026-11-17"), locked_at: at("2026-11-17", "20:21"), updated: at("2026-11-19", "09:09"), plan_hash: "2be8d6f034",
        question: "Does Sonnet 5.6 plan better with max effort?", verdict: "leaning",
        decision: "rejected", decision_note: "Three times the price for a gain that may not be there.",
        h1: "Max effort names the right files more often than medium effort.", h0: H0,
        change: { field: "effort", a: "medium", b: "max", model: SONNET }, budget_usd: 18,
      }, DELTAS.leaning2, 1),
    ];
    if (many) {
      const kinds = [["same", "no_difference_seen", "rejected"], ["leaning2", "leaning", "new_experiment"], ["clear2", "clear", "adopted"], ["unsure", "not_proven", "rejected"], ["worse", "worse", "rejected"]];
      const pairs = [["effort", "low", "high", SONNET], ["model", HAIKU, SONNET, "medium"], ["effort", "medium", "high", HAIKU], ["model", SONNET, OPUS, "medium"], ["effort", "low", "medium", OPUS], ["effort", "high", "max", SONNET], ["model", HAIKU, OPUS, "low"]];
      for (let i = 0; i < 56; i++) {
        const [set, verdict, decision] = kinds[(i * 3) % 5], p = pairs[i % 7];
        const change = p[0] === "effort" ? { field: p[0], a: p[1], b: p[2], model: p[3] } : { field: p[0], a: p[1], b: p[2], effort: p[3] };
        const day = new Date(Date.UTC(2026, 10, 15) - i * 2 * 86400000).toISOString().slice(0, 10);
        const names = label(change, change.b) + " against " + label(change, change.a).toLowerCase().replace(/^(haiku|sonnet|opus|fable)/, (m) => m[0].toUpperCase() + m.slice(1));
        list.push(ended({
          id: 56 - i, key: "old" + i, state: "decided", created: at(day), locked_at: at(day, "18:00"), verdict, decision, plan_hash: "a0" + (100000 + i * 733),
          question: "Planner with " + names + ": who names the right files?", h1: label(change, change.b) + " names the right files more often.", h0: H0, change, budget_usd: 40,
        }, DELTAS[set], i % 3));
      }
    }
    return list;
  }

  function summary(list) {
    const counted = list.filter((e) => e.verdict && !e.self_check).length;
    const chance = counted * 0.05;
    const expect = chance < 1 ? "expect 0 or 1 of them" : "expect about " + Math.round(chance) + " of them";
    return {
      trials_counted: counted, false_expected: chance,
      text: counted ? counted + " Trials counted. By chance alone, " + expect + " to show a difference that is not real." : "",
    };
  }

  // What the server does with the form: it keeps a draft and makes the estimate. Nothing is spent.
  function draftFrom(f, id) {
    const self = f.kind === "self_check";
    const change = self
      ? { field: "effort", a: f.effort, b: f.effort, model: f.model }
      : f.field === "model" ? { field: "model", a: f.a, b: f.b, effort: f.effort } : { field: "effort", a: f.a, b: f.b, model: f.model };
    const n = Number(f.tickets);
    return experiment({
      id, key: "new", state: "draft", created: at("2026-12-24", "09:42"), self_check: self ? "same_same" : "", replicates: f.replicates || null,
      question: self ? "Does the Lab find no difference when both sides are the same?" : f.question.trim(),
      background: self ? "" : f.background.trim(),
      h1: self ? "The Lab reports a difference although there is none." : f.h1.trim(),
      h0: self ? "Both sides come out equal, apart from small chance differences." : f.h0.trim(),
      min_difference: self ? 5 : Number(f.min_difference), change, tickets: n, looks: [Math.ceil(n / 2), n], budget_usd: Number(f.budget_usd),
    });
  }

  // Stopping ends the experiment: no verdict, and the plans that exist can be read.
  function stop(e, reason) {
    const p = e.progress;
    const s = ended(Object.assign({}, e, {
      state: "stopped", stop_reason: reason, updated: at("2026-12-24", "09:42"), pause_code: "", pause_reason: "",
    }), DELTAS.leaning.slice(0, p.done), p.left_out);
    s.progress = p;
    if (!p.done) s.result.sides = null;
    return s;
  }

  window.LAB = {
    MODELS, EFFORTS, H0, build, summary, draftFrom, stop, label,
    now: "2026-12-24T09:42:00Z",
    PAUSES: {
      usage_limit: { title: "Waiting for the usage limit", reason: "Claude's usage limit is reached. The experiment goes on when the limit resets, today at 17:00." },
      ticket: { title: "Waiting for a ticket", reason: "mifal is working on ticket #284. Your tickets go first, and the experiment goes on when that one is done." },
      hours: { title: "Waiting for the night", reason: "Experiments only run between 22:00 and 07:00. This one goes on at 22:00." },
      experiment: { title: "Waiting for another experiment", reason: "Another experiment is still running, and only one runs at a time. This one is next." },
      budget: { title: "Paused, the budget is not enough", reason: "$38.10 of $40 is used, and the next plan may cost up to $5. Stop it, or make a new version with a larger budget. A new version starts from the beginning." },
      no_runner: { title: "Paused, mifal cannot run this kind of experiment yet", reason: "This version of mifal has no way to run it. Update mifal, or stop the experiment." },
    },
    ERRORS: {
      list: { text: "The experiments could not be loaded.", detail: "error: the Lab did not answer within 10 seconds", next: "Check that mifal is running, then try again." },
      plan: { text: "This experiment could not be loaded.", detail: "error: the Lab did not answer within 10 seconds", next: "Nothing was approved and nothing was spent. Try again." },
      run: { text: "The progress could not be loaded.", detail: "error: the Lab did not answer within 10 seconds", next: "The experiment itself goes on. Try again to see how far it is." },
      result: { text: "The result could not be loaded.", detail: "error: the result file could not be read", next: "The result is kept on disk. Try again in a moment." },
      save: { text: "The draft was not saved.", detail: "error: the database is busy", next: "Everything you wrote is still here. Try to save again." },
    },
  };
})();
