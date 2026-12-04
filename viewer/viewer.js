/* Shortage Bridge recorded-run viewer: reads viewer/data/*.json (built from runs/ by scripts/build_viewer_data.py)
   and viewer/locales/{en,ms}.json. No model calls, no network beyond these static files. */
(function () {
  "use strict";

  var LANGS = ["en", "ms"];
  var state = { lang: "en", t: {}, index: null, q: null, run: null, cache: {} };
  var reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }
  function t(key) { return state.t[key] !== undefined ? state.t[key] : key; }
  function getJSON(path) {
    if (state.cache[path]) return Promise.resolve(state.cache[path]);
    return fetch(path, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(path + " " + r.status);
      return r.json();
    }).then(function (d) { state.cache[path] = d; return d; });
  }
  var ICON = {
    ok: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="m7.5 12.5 3 3 6-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    bad: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="m8.5 8.5 7 7m0-7-7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>'
  };
  function icon(name, cls) { var s = el("span", cls); s.innerHTML = ICON[name]; return s; }

  /* ---------- language and theme ---------- */
  function pickLang() {
    var q = new URLSearchParams(location.search).get("lang");
    if (LANGS.indexOf(q) >= 0) return q;
    try { var s = localStorage.getItem("sb-lang"); if (LANGS.indexOf(s) >= 0) return s; } catch (e) {}
    return (navigator.language || "en").toLowerCase().indexOf("ms") === 0 ? "ms" : "en";
  }
  function applyText() {
    document.documentElement.lang = state.lang;
    document.querySelectorAll("[data-i18n]").forEach(function (n) { n.textContent = t(n.getAttribute("data-i18n")); });
    document.querySelectorAll("[data-i18n-aria]").forEach(function (n) { n.setAttribute("aria-label", t(n.getAttribute("data-i18n-aria"))); });
    splitTitle();
  }
  function splitTitle() {
    var h = document.querySelector(".kinetic");
    var words = t("hero.title").split(" ");
    h.textContent = "";
    words.forEach(function (w, i) {
      var s = el("span", "w", w);
      s.style.animationDelay = (i * 70) + "ms";
      h.appendChild(s);
      if (i < words.length - 1) h.appendChild(document.createTextNode(" "));
    });
  }
  function setLang(lang) {
    return getJSON("locales/" + lang + ".json").then(function (d) {
      state.lang = lang; state.t = d;
      try { localStorage.setItem("sb-lang", lang); } catch (e) {}
      applyText();
      if (state.index) { renderTabs(); renderUpdate(); renderDraft(); renderNumbers(); if (state.run) renderRun(state.run); }
      Replay.relabel();
    });
  }
  function toggleTheme() {
    var root = document.documentElement;
    var dark = root.getAttribute("data-theme") ? root.getAttribute("data-theme") === "dark"
      : window.matchMedia("(prefers-color-scheme: dark)").matches;
    var next = dark ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("sb-theme", next); } catch (e) {}
    Replay.recolor();
  }

  /* ---------- formatting ---------- */
  function argText(input) {
    return Object.keys(input || {}).map(function (k) { return k + "=" + input[k]; }).join(", ");
  }
  function fmtValue(field, v) {
    if (v === null || v === undefined || v === "") return "—";
    if (field === "excluded") return v;
    if (Array.isArray(v)) return v.length ? v : ["—"];
    return String(v);
  }
  function num(n, digits) {
    if (n === null || n === undefined) return "—";
    return Number(n).toLocaleString(state.lang === "ms" ? "ms-MY" : "en-GB", { maximumFractionDigits: digits === undefined ? 1 : digits });
  }

  /* ---------- question picker and runs ---------- */
  function question(id) { return state.index.questions.filter(function (q) { return q.id === id; })[0]; }
  function renderTabs() {
    var box = $("qtabs"); box.textContent = "";
    state.index.questions.forEach(function (q) {
      var b = el("button", "qtab");
      b.type = "button"; b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", String(q.id === state.q));
      b.appendChild(el("span", "id", q.id));
      b.appendChild(el("span", "", t("q." + q.id)));
      b.addEventListener("click", function () { selectQuestion(q.id); });
      box.appendChild(b);
    });
    var q = question(state.q);
    $("qtext").textContent = q.text;
    var strip = $("runstrip"); strip.textContent = "";
    q.runs.forEach(function (r) {
      var b = el("button", "run" + (r.passed ? "" : " fail"), String(r.run));
      b.type = "button";
      b.setAttribute("aria-pressed", String(state.run && state.run.file === r.file));
      b.setAttribute("aria-label", t("runs.run_label") + " " + r.run + ", " + t(r.passed ? "runs.passed" : "runs.failed"));
      b.addEventListener("click", function () { openRun(r.file); });
      strip.appendChild(b);
    });
  }
  function selectQuestion(id) {
    state.q = id;
    var q = question(id);
    var r = q.runs.filter(function (x) { return x.run === q.default_run; })[0] || q.runs[0];
    openRun(r.file);
  }
  function openRun(file, focusCall) {
    $("state").hidden = false; $("state").className = "state"; $("state").textContent = t("state.loading");
    return getJSON("data/" + file).then(function (run) {
      state.q = run.question_id;
      state.run = run; state.run.file = file;
      renderTabs(); renderRun(run);
      $("state").hidden = true; $("trace").hidden = false;
      try { history.replaceState(null, "", "#run=" + file.replace(/^runs\//, "").replace(/\.json$/, "")); } catch (e) {}
      if (focusCall) lightCall(focusCall);
      return run;
    }).catch(showError);
  }
  function showError() {
    $("state").hidden = false; $("state").className = "state error"; $("state").textContent = t("state.error");
  }

  function callIndex(run) {
    var map = {};
    run.calls.forEach(function (c, i) { map[c.id] = i + 1; });
    return map;
  }
  function renderRun(run) {
    var u = (run.end && run.end.usage) || {};
    var prov = run.provenance ? run.provenance.pct : null;
    $("stats").textContent = [
      num(run.calls.length, 0) + " " + t("runs.stat_calls"),
      num(run.end && run.end.wall_s) + " " + t("runs.stat_seconds"),
      num(u.input_tokens, 0) + " " + t("runs.stat_tokens"),
      (prov === null ? "—" : num(prov) + " %") + " " + t("runs.stat_provenance")
    ].join(", ");

    var list = $("timeline"); list.textContent = "";
    var lastTurn = null;
    run.calls.forEach(function (c, i) {
      if (c.turn !== lastTurn) {
        lastTurn = c.turn;
        var head = el("li", "turn-head", t("runs.turn") + " " + (c.turn + 1));
        list.appendChild(head);
        var note = run.notes && run.notes[String(c.turn)];
        if (note) list.appendChild(el("li", "turn-note", note));
      }
      var li = el("li", "call"); li.id = "call-" + c.id;
      var d = el("details");
      var s = el("summary");
      s.appendChild(el("span", "n", "#" + (i + 1)));
      var sys = el("span", "sys sys-" + c.system, c.system); sys.title = t("system." + c.system);
      s.appendChild(sys);
      var tool = el("span", "tool", c.tool + "(");
      tool.appendChild(el("span", "args", argText(c.input)));
      tool.appendChild(document.createTextNode(")"));
      s.appendChild(tool);
      s.appendChild(el("span", "ms", c.ms + " ms"));
      d.appendChild(s);
      d.appendChild(el("pre", "", c.output));
      if (c.cut) d.appendChild(el("p", "cut", t("runs.output_cut")));
      li.appendChild(d);
      list.appendChild(li);
    });
    renderAnswer(run);
  }
  function lightCall(id) {
    var li = document.getElementById("call-" + id);
    if (!li) return;
    document.querySelectorAll(".call.lit").forEach(function (n) { n.classList.remove("lit"); });
    li.classList.add("lit");
    li.querySelector("details").open = true;
    li.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
  }
  function citesFor(answer, path, field) {
    return (answer.evidence || []).filter(function (e) {
      var f = String(e.field || "");
      return f === path || f === field || f.indexOf(path + ".") === 0;
    }).map(function (e) { return e.tool_call_id; });
  }
  function citeButtons(ids, numbers) {
    var box = el("div", "cites");
    var seen = {};
    ids.forEach(function (id) {
      if (seen[id] || !numbers[id]) return; seen[id] = 1;
      var b = el("button", "cite", "#" + numbers[id]);
      b.type = "button";
      b.setAttribute("aria-label", t("runs.sources") + " #" + numbers[id]);
      b.addEventListener("click", function () { lightCall(id); });
      box.appendChild(b);
    });
    return box;
  }
  function renderAnswer(run) {
    var box = $("answer"); box.textContent = "";
    var v = el("p", "verdict " + (run.passed ? "ok" : "bad"));
    v.appendChild(icon(run.passed ? "ok" : "bad", run.passed ? "mark-ok" : "mark-bad"));
    v.appendChild(el("span", "", t("runs.run_label") + " " + run.run + ": " + t(run.passed ? "runs.passed" : "runs.failed")));
    box.appendChild(v);
    var a = run.answer;
    if (!a) { box.appendChild(el("p", "", t("runs.no_answer"))); return; }
    var numbers = callIndex(run);
    var untraced = (run.provenance && run.provenance.untraced) || [];
    var dl = el("dl", "fields");
    state.index.fields.forEach(function (f) {
      if (!(f in run.expected)) return;
      var ok = run.fields[f];
      var row = el("div", "frow");
      row.appendChild(icon(ok ? "ok" : "bad", ok ? "mark-ok" : "mark-bad"));
      row.lastChild.setAttribute("title", t(ok ? "runs.match" : "runs.mismatch"));
      row.appendChild(el("dt", "", t("field." + f)));
      var dd = el("dd");
      var val = fmtValue(f, a[f]);
      if (f === "excluded") {
        var ul = el("ul");
        (a.excluded || []).forEach(function (x, i) {
          var li = el("li");
          li.appendChild(el("span", "", x.lot + " "));
          li.appendChild(el("span", "why", x.reason));
          li.appendChild(citeButtons(citesFor(a, "excluded[" + i + "]", f), numbers));
          ul.appendChild(li);
        });
        if (!(a.excluded || []).length) ul.appendChild(el("li", "", "—"));
        dd.appendChild(ul);
      } else if (Array.isArray(val)) {
        var ul2 = el("ul");
        val.forEach(function (x, i) {
          var li = el("li", "", x);
          if (x !== "—") li.appendChild(citeButtons(citesFor(a, f + "[" + i + "]", f), numbers));
          ul2.appendChild(li);
        });
        dd.appendChild(ul2);
      } else {
        dd.appendChild(document.createTextNode(val));
        dd.appendChild(citeButtons(citesFor(a, f, f), numbers));
      }
      var bad = untraced.filter(function (p) { return p === f || p.indexOf(f + "[") === 0; });
      if (bad.length) dd.appendChild(el("p", "untraced", t("runs.untraced") + ": " + bad.join(", ")));
      if (!ok) {
        var want = run.expected[f];
        var wantText = f === "excluded" ? want.map(function (x) { return x.lot; }).join(", ")
          : Array.isArray(want) ? (want.join(", ") || "—") : String(want);
        dd.appendChild(el("p", "want", t("runs.oracle") + ": " + wantText));
      }
      row.appendChild(dd);
      dl.appendChild(row);
    });
    box.appendChild(dl);
    if (a.narrative) {
      var n = el("div", "narr");
      n.appendChild(el("h4", "", t("runs.narrative")));
      n.appendChild(el("p", "", a.narrative));
      box.appendChild(n);
    }
    var tf = el("p", "trace-file", t("runs.trace_file") + ": ");
    var link = el("a", "", run.trace);
    link.href = state.index.links.repo + "/blob/main/" + run.trace;
    tf.appendChild(link);
    box.appendChild(tf);
  }

  /* ---------- live update ---------- */
  function renderUpdate() {
    var lu = state.index.live_update;
    var body = $("update-body"); body.textContent = "";
    Promise.all([getJSON("data/" + lu.before.file), getJSON("data/" + lu.after.file)]).then(function (pair) {
      body.textContent = "";
      var sides = [
        { key: "before", tools: lu.tools_b_before, run: pair[0], file: lu.before.file },
        { key: "after", tools: lu.tools_b_after, run: pair[1], file: lu.after.file }
      ];
      sides.forEach(function (s, idx) {
        var card = el("div", "side");
        var h = el("h3", "", t("update." + s.key));
        h.appendChild(el("span", "qchip", s.run.question_id));
        card.appendChild(h);
        var c = el("p", "count", String(s.tools.length));
        c.appendChild(el("small", "", t("update.tools_b")));
        card.appendChild(c);
        var ul = el("ul", "toollist");
        s.tools.forEach(function (name) {
          var li = el("li", "", name);
          if (idx && lu.tools_b_before.indexOf(name) < 0) li.appendChild(el("span", "new", t("update.new")));
          ul.appendChild(li);
        });
        card.appendChild(ul);
        var dl = el("dl");
        var other = sides[1 - idx].run.answer || {};
        var a = s.run.answer || {};
        ["usable_qty_ea", "lots", "excluded"].forEach(function (f) {
          dl.appendChild(el("dt", "", t("field." + f)));
          var text = f === "excluded" ? (a.excluded || []).map(function (x) { return x.lot; }).join(", ")
            : Array.isArray(a[f]) ? a[f].join(", ") : String(a[f]);
          var otherText = f === "excluded" ? (other.excluded || []).map(function (x) { return x.lot; }).join(", ")
            : Array.isArray(other[f]) ? other[f].join(", ") : String(other[f]);
          dl.appendChild(el("dd", idx && text !== otherText ? "changed" : "", text || "—"));
        });
        card.appendChild(dl);
        var open = el("p");
        var b = el("a", "text-link", t("update.open_" + s.key));
        b.href = "#runs";
        b.addEventListener("click", function () { openRun(s.file); });
        open.appendChild(b);
        open.style.marginTop = "16px";
        card.appendChild(open);
        body.appendChild(card);
      });
      if (lu.same_server_path) body.appendChild(el("p", "update-note", t("update.same_path")));
    }).catch(showError);
  }

  /* ---------- draft transfer request ---------- */
  function renderDraft() {
    var d = state.index.draft, sec = $("draft");
    sec.hidden = !d;
    if (!d) return;
    $("draft-question").textContent = d.question;
    var body = $("draft-body"); body.textContent = "";
    var slip = el("div", "side slip");
    slip.appendChild(el("h3", "", t("draft.request")));
    d.requests.forEach(function (r) {
      var c = el("p", "count", String(r.qty_ea));
      c.appendChild(el("small", "", "EA"));
      c.appendChild(el("span", "status", r.status));
      slip.appendChild(c);
      var dl = el("dl");
      [["part", r.part_no + " rev " + r.rev], ["wo", r.wo_id], ["needed_by", r.needed_by], ["source", r.source_ref],
       ["released_by", r.released_by || t("draft.nobody")]].forEach(function (kv) {
        dl.appendChild(el("dt", "", t("draft." + kv[0])));
        dl.appendChild(el("dd", kv[0] === "released_by" && !r.released_by ? "plain" : "", kv[1] || "—"));
      });
      slip.appendChild(dl);
    });
    var verdict = el("p", "draft-verdict",
      t(d.passed ? "draft.passed" : "draft.not_passed").replace("{q}", d.scored_as) + " " +
      t("draft.calls").replace("{w}", d.write_calls).replace("{n}", d.tool_calls));
    slip.appendChild(verdict);
    var link = el("a", "text-link", t("draft.trace"));
    link.href = state.index.links.repo + "/blob/main/" + d.trace;
    var lp = el("p"); lp.appendChild(link); slip.appendChild(lp);
    body.appendChild(slip);

    var no = el("div", "side");
    no.appendChild(el("h3", "", t("draft.cannot")));
    no.appendChild(el("p", "update-note", t("draft.cannot_body")));
    var ul = el("ul", "toollist nolist");
    d.not_exposed.forEach(function (n) {
      var li = el("li");
      li.appendChild(el("span", "sys sys-" + n.system, n.system));
      li.appendChild(el("span", "ep", n.endpoint));
      ul.appendChild(li);
    });
    no.appendChild(ul);
    body.appendChild(no);
  }

  /* ---------- numbers ---------- */
  function renderNumbers() {
    var table = $("numbers-table"); table.textContent = "";
    var head = el("thead"); var tr = el("tr");
    ["question", "runs", "passed", "provenance", "calls", "seconds", "writes"].forEach(function (k) {
      var th = el("th", "", t("numbers." + k)); th.scope = "col"; tr.appendChild(th);
    });
    head.appendChild(tr); table.appendChild(head);
    var body = el("tbody");
    state.index.questions.forEach(function (q) {
      var s = q.summary || {};
      var calls = q.runs.reduce(function (acc, r) { return acc + r.tool_calls; }, 0) / q.runs.length;
      var row = el("tr");
      var first = el("td"); first.appendChild(el("span", "", q.id + " ")); first.appendChild(el("span", "", t("q." + q.id)));
      first.style.fontFamily = "var(--font)";
      row.appendChild(first);
      [num(s.done, 0), num(s.passed, 0), num(s.provenance_pct_mean) + " %", num(calls), num(s.wall_s_median), num(s.write_calls, 0)]
        .forEach(function (v) { row.appendChild(el("td", "", v)); });
      body.appendChild(row);
    });
    var tot = state.index.totals;
    var last = el("tr");
    var c0 = el("td", "", t("numbers.all")); c0.style.fontFamily = "var(--font)"; last.appendChild(c0);
    [num(tot.runs, 0), num(tot.passed, 0), "", "", "", num(tot.write_calls, 0)].forEach(function (v) { last.appendChild(el("td", "", v)); });
    body.appendChild(last);
    table.appendChild(body);
  }

  /* ---------- hero replay: two plants and the agent, driven by a recorded trace ---------- */
  var Replay = (function () {
    var canvas, ctx, W = 720, H = 360, run = null, packets = [], lines = [], timer = null, raf = null, playing = true;
    var colors = {};
    function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
    function recolor() {
      ["--world-sky", "--world-ground", "--ink", "--muted", "--line", "--a-fill", "--b-fill", "--a", "--b", "--panel", "--bg", "--accent"]
        .forEach(function (k) { colors[k] = css(k); });
      draw(performance.now());
    }
    var pos = { A: { x: 130, y: 196 }, B: { x: 590, y: 196 }, agent: { x: 360, y: 118 } };
    function rect(x, y, w, h, c) { ctx.fillStyle = c; ctx.fillRect(Math.round(x), Math.round(y), Math.round(w), Math.round(h)); }
    function plantA() {
      var x = 50, y = 150, w = 170, h = 96;
      rect(x, y, w, h, colors["--ink"]);
      for (var i = 0; i < 4; i++) { // sawtooth roof
        ctx.fillStyle = colors["--a-fill"];
        ctx.beginPath(); ctx.moveTo(x + i * 42.5, y); ctx.lineTo(x + i * 42.5, y - 26); ctx.lineTo(x + (i + 1) * 42.5, y); ctx.closePath(); ctx.fill();
      }
      rect(x + 128, y - 64, 16, 40, colors["--ink"]);
      for (var r = 0; r < 2; r++) for (var c = 0; c < 5; c++) rect(x + 14 + c * 30, y + 18 + r * 30, 16, 14, colors["--a-fill"]);
      rect(x + 66, y + 66, 38, 30, colors["--world-sky"]);
    }
    function plantB() {
      var x = 500, y = 140, w = 180, h = 106;
      rect(x, y, w, h, colors["--ink"]);
      rect(x - 6, y - 10, w + 12, 12, colors["--b-fill"]);
      for (var r = 0; r < 3; r++) {
        rect(x + 12, y + 22 + r * 26, w - 24, 3, colors["--muted"]);
        for (var c = 0; c < 7; c++) if ((r * 7 + c) % 4 !== 1) rect(x + 16 + c * 22, y + 8 + r * 26, 14, 14, colors["--b-fill"]);
      }
    }
    function agent(t) {
      var p = pos.agent, active = packets.some(function (k) { return k.live; });
      var pulse = active && !reduceMotion ? (Math.sin(t / 180) + 1) * 3 : 0;
      ctx.strokeStyle = colors["--line"]; ctx.lineWidth = 2; ctx.setLineDash([4, 6]);
      ["A", "B"].forEach(function (k) {
        ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.quadraticCurveTo((p.x + pos[k].x) / 2, p.y - 40, pos[k].x, pos[k].y - 70); ctx.stroke();
      });
      ctx.setLineDash([]);
      rect(p.x - 26 - pulse, p.y - 26 - pulse, 52 + pulse * 2, 52 + pulse * 2, colors["--accent"]);
      rect(p.x - 22, p.y - 22, 44, 44, colors["--ink"]);
      ctx.fillStyle = colors["--bg"]; ctx.font = "700 16px Figtree, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText("SB", p.x, p.y + 1);
    }
    function ground(t, truckAt) {
      rect(0, 246, W, H - 246, colors["--world-ground"]);
      rect(0, 280, W, 3, colors["--line"]);
      for (var i = 0; i < W; i += 28) rect(i + 6, 300, 14, 3, colors["--muted"]);
      if (truckAt !== null) { // B -> A
        var x = 600 - truckAt * 470, y = 284;
        rect(x, y, 56, 24, colors["--b-fill"]);
        rect(x - 20, y + 6, 20, 18, colors["--ink"]);
        rect(x + 6, y + 4, 12, 10, colors["--panel"]); rect(x + 22, y + 4, 12, 10, colors["--panel"]); rect(x + 38, y + 4, 12, 10, colors["--panel"]);
        rect(x - 12, y + 24, 10, 8, colors["--ink"]); rect(x + 36, y + 24, 10, 8, colors["--ink"]);
      }
    }
    function labels() {
      ctx.fillStyle = colors["--ink"]; ctx.font = "600 15px Figtree, system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
      ctx.fillText(t("hero.plant_a"), 135, 274); ctx.fillText(t("hero.plant_b"), 590, 274);
      ctx.fillText(t("hero.agent"), pos.agent.x, pos.agent.y + 48);
    }
    var t0 = 0, truck = null;
    function draw(now) {
      if (!ctx) return;
      ctx.clearRect(0, 0, W, H);
      rect(0, 0, W, H, colors["--world-sky"]);
      ground(now, truck === null ? null : Math.min(1, Math.max(0, (now - truck) / 2600)));
      plantA(); plantB(); agent(now); labels();
      packets.forEach(function (k) {
        var f = (now - k.start) / k.dur;
        if (f < 0 || f > 1) { k.live = false; return; }
        k.live = true;
        var out = f < 0.5, g = out ? f * 2 : (1 - f) * 2;
        var a = pos.agent, b = { x: pos[k.sys].x, y: pos[k.sys].y - 70 };
        var mx = (a.x + b.x) / 2, my = a.y - 40;
        var x = (1 - g) * (1 - g) * a.x + 2 * (1 - g) * g * mx + g * g * b.x;
        var y = (1 - g) * (1 - g) * a.y + 2 * (1 - g) * g * my + g * g * b.y;
        var size = out ? 8 : 12;
        rect(x - size / 2, y - size / 2, size, size, k.sys === "A" ? colors["--a-fill"] : colors["--b-fill"]);
        if (!out) rect(x - 3, y - 3, 6, 6, colors["--panel"]);
      });
    }
    function loop(now) { draw(now); raf = requestAnimationFrame(loop); }
    function tick(c, i) {
      var li = el("li");
      var sys = el("span", "sys sys-" + c.system, c.system);
      li.appendChild(sys);
      li.appendChild(el("span", "t", c.tool + "(" + argText(c.input) + ")"));
      li.appendChild(el("span", "ms", c.ms + " ms"));
      return li;
    }
    function finalLine() {
      var a = run.answer || {};
      var li = el("li", "final");
      li.appendChild(el("span", "t", (a.usable_qty_ea !== undefined ? a.usable_qty_ea + " EA, " : "") + (a.lots || []).join(" + ") + ", " + (a.eta || "")));
      return li;
    }
    function pushLine(li) {
      var box = $("ticker"); box.appendChild(li);
      while (box.children.length > 5) box.removeChild(box.firstChild);
    }
    function schedule() {
      clearTimeout(timer);
      packets = []; truck = null; $("ticker").textContent = "";
      var cfg = state.index.replay, now = performance.now(), at = 300, turn = null, k = 0;
      run.calls.forEach(function (c, i) {
        if (c.turn !== turn) { if (turn !== null) at += cfg.packet_ms + cfg.turn_pause_ms; turn = c.turn; k = 0; }
        packets.push({ sys: c.system, start: now + at + k * 90, dur: cfg.packet_ms, live: false, call: c, i: i });
        k++;
      });
      var end = at + cfg.packet_ms + cfg.turn_pause_ms;
      packets.forEach(function (p) { setTimeout(function () { if (playing) pushLine(tick(p.call, p.i)); }, p.start - now + p.dur / 2); });
      setTimeout(function () { if (playing) { pushLine(finalLine()); truck = performance.now(); } }, end);
      timer = setTimeout(function () { if (playing) schedule(); }, end + 2600 + cfg.loop_pause_s * 1000);
    }
    function staticFrame() {
      packets = []; truck = performance.now() - 5000; $("ticker").textContent = "";
      run.calls.slice(-4).forEach(function (c, i) { pushLine(tick(c, i)); });
      pushLine(finalLine());
      draw(performance.now());
    }
    function setup() {
      canvas = $("world"); ctx = canvas.getContext("2d");
      var dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = W * dpr; canvas.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      recolor();
    }
    function start(r) {
      run = r; setup();
      var btn = $("replay-toggle");
      if (reduceMotion) { playing = false; staticFrame(); btn.firstChild.setAttribute("data-i18n", "hero.replay"); btn.firstChild.textContent = t("hero.replay"); }
      else { schedule(); raf = requestAnimationFrame(loop); }
      btn.addEventListener("click", function () {
        playing = !playing;
        var key = playing ? "hero.pause" : "hero.replay";
        btn.firstChild.setAttribute("data-i18n", key); btn.firstChild.textContent = t(key);
        if (playing) { schedule(); if (!raf) raf = requestAnimationFrame(loop); }
        else { cancelAnimationFrame(raf); raf = null; clearTimeout(timer); staticFrame(); }
      });
      document.addEventListener("visibilitychange", function () {
        if (document.hidden) { cancelAnimationFrame(raf); raf = null; } else if (playing && !raf) raf = requestAnimationFrame(loop);
      });
    }
    return { start: start, recolor: recolor, relabel: function () { if (ctx) draw(performance.now()); } };
  })();

  /* ---------- links from config/viewer.toml [links]: an empty value hides the link, so there is never a dead one ---------- */
  function setLinks(links) {
    document.querySelectorAll("[data-link]").forEach(function (a) {
      var url = links[a.getAttribute("data-link")] || "";
      a.hidden = !url;
      if (url) a.href = url;
    });
    // Hero: "Ask it live" leads; when that page is taken down (links.ask = "") the recorded run becomes the main button again.
    var heroAsk = document.querySelector(".hero [data-link=ask]"), heroRuns = document.querySelector('.hero a[href="#runs"]');
    if (heroAsk && heroRuns) { heroRuns.classList.toggle("btn-primary", heroAsk.hidden); heroRuns.classList.toggle("btn-line", !heroAsk.hidden); }
    document.querySelectorAll("[data-path]").forEach(function (a) { a.href = links.repo + "/" + a.getAttribute("data-path"); });
    $("video-len").textContent = links.video_seconds ? " " + links.video_seconds + " s" : "";
  }

  /* ---------- boot ---------- */
  function hashRun() {
    var m = /#run=([A-Za-z0-9]+-\d+)/.exec(location.hash);
    return m ? "runs/" + m[1] + ".json" : null;
  }
  function boot() {
    $("lang").addEventListener("click", function () { setLang(state.lang === "en" ? "ms" : "en"); });
    $("theme").addEventListener("click", toggleTheme);
    setLang(pickLang()).then(function () { return getJSON("data/index.json"); }).then(function (index) {
      state.index = index;
      setLinks(index.links);
      renderNumbers(); renderUpdate(); renderDraft();
      var first = hashRun();
      window.addEventListener("hashchange", function () {
        var f = hashRun();
        if (f && (!state.run || state.run.file !== f)) openRun(f).then(function () { $("runs").scrollIntoView(); });
      });
      state.q = index.default_question;
      var q = question(state.q);
      var heroFile = q.runs.filter(function (x) { return x.run === q.default_run; })[0].file;
      getJSON("data/" + heroFile).then(function (r) { Replay.start(r); });
      return first ? openRun(first).then(function (r) { if (!r) selectQuestion(state.q); }) : selectQuestion(state.q);
    }).catch(showError);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
