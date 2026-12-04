/* Shortage Bridge "Ask it live": the page side of deploy/ask/app.py (/api/ask/*). Words come from
   locales/ask.<lang>.json; answer-field and plant names from the viewer's locales/<lang>.json. Nothing here is recorded:
   every row on the page is an event the service sent while the agent worked. */
(function () {
  "use strict";

  var API = "/api/ask";
  var LANGS = ["en", "ms"];
  var OWN = "own";
  var RETRIES = 5;
  var S = { lang: "en", words: {}, cfg: null, pick: null, busy: false, run: null, status: null, last: null };
  var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function $(id) { return document.getElementById(id); }
  function make(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }
  function say(key, vars) {
    var text = S.words[key] === undefined ? key : S.words[key];
    Object.keys(vars || {}).forEach(function (name) { text = text.split("{" + name + "}").join(String(vars[name])); });
    return text;
  }
  function fetchJSON(url, options) {
    return fetch(url, options || { cache: "no-store" }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (body) { return { status: res.status, body: body }; });
    });
  }
  function number(value, digits) {
    return Number(value).toLocaleString(S.lang === "ms" ? "ms-MY" : "en-GB", { minimumFractionDigits: digits || 0, maximumFractionDigits: digits || 0 });
  }

  /* ---------- words, language, theme ---------- */
  function firstLang() {
    var asked = new URLSearchParams(location.search).get("lang"), kept = null;
    try { kept = localStorage.getItem("sb-lang"); } catch (e) {}
    if (LANGS.indexOf(asked) >= 0) return asked;
    if (LANGS.indexOf(kept) >= 0) return kept;
    return /^ms/i.test(navigator.language || "") ? "ms" : "en";
  }
  function loadWords(lang) {
    var files = ["locales/" + lang + ".json", "locales/ask." + lang + ".json"];
    return Promise.all(files.map(function (f) { return fetch(f, { cache: "no-cache" }).then(function (r) { return r.json(); }); }))
      .then(function (parts) {
        S.lang = lang; S.words = Object.assign({}, parts[0], parts[1]);
        try { localStorage.setItem("sb-lang", lang); } catch (e) {}
        paintWords();
      });
  }
  function paintWords() {
    document.documentElement.lang = S.lang;
    document.title = say("ask.page_title");
    document.querySelectorAll("[data-i18n]").forEach(function (n) { n.textContent = say(n.getAttribute("data-i18n")); });
    document.querySelectorAll("[data-i18n-aria]").forEach(function (n) { n.setAttribute("aria-label", say(n.getAttribute("data-i18n-aria"))); });
    if (S.cfg) { paintPicker(); paintNotes(); paintLeft(S.cfg.remaining); }
    paintStatus(); paintButton(); relabelRows(); paintAnswer();
  }
  function flipTheme() {
    var root = document.documentElement, now = root.getAttribute("data-theme");
    var dark = now ? now === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
    root.setAttribute("data-theme", dark ? "light" : "dark");
    try { localStorage.setItem("sb-theme", dark ? "light" : "dark"); } catch (e) {}
  }

  /* ---------- composer ---------- */
  function offered(id) { return S.cfg.questions.filter(function (q) { return q.id === id; })[0]; }
  function chip(id, label, title) {
    var b = make("button", "qtab");
    b.type = "button"; b.setAttribute("aria-pressed", String(S.pick === id));
    if (id !== OWN) { b.setAttribute("data-q", id); b.appendChild(make("span", "id", id)); }
    if (label) b.appendChild(make("span", "", label));
    if (title) b.title = title;
    b.disabled = S.busy;
    b.addEventListener("click", function () {
      S.pick = id; hideRefusal(); paintPicker();
      var again = document.querySelector('.qtab[aria-pressed="true"]');  // the buttons were rebuilt: keep the keyboard where it was
      if (again) again.focus();
    });
    return b;
  }
  function paintPicker() {
    var box = $("qgroups"); box.textContent = "";
    ["frozen", "heldout"].forEach(function (group) {
      var mine = S.cfg.questions.filter(function (q) { return q.group === group; });
      if (!mine.length) return;
      var g = make("div", "qgroup"), row = make("div", "qtabs");
      g.appendChild(make("p", "qgroup-name", say("ask.group_" + group)));
      mine.forEach(function (q) { row.appendChild(chip(q.id, S.words["q." + q.id] || "", q.text)); });
      g.appendChild(row); box.appendChild(g);
    });
    var own = make("div", "qgroup"), ownRow = make("div", "qtabs");
    own.appendChild(make("p", "qgroup-name", say("ask.own")));
    ownRow.appendChild(chip(OWN, say("ask.own_label")));
    own.appendChild(ownRow); box.appendChild(own);

    var q = S.pick === OWN ? null : offered(S.pick);
    $("qtext").hidden = !q; $("own").hidden = !!q; $("qname").hidden = !q || !S.words["q." + q.id];
    if (q) { $("qtext").textContent = q.text; $("qname").textContent = S.words["q." + q.id] || ""; }
    $("own-prefix").textContent = S.cfg.scenario_prefix;
    var live = liveOffered(q);
    $("live-opt").hidden = !live;
    $("qnote").textContent = !q ? say("ask.unscored_note")
      : say(!q.after_update ? "ask.scored_note" : live && $("live-build").checked ? "ask.after_update_live_note" : "ask.after_update_note");
    paintCount();
  }
  // The live update built during the run (config/ask.toml [live_update]): offered with a question asked after the update.
  function liveOffered(q) { return !!(q && q.after_update && S.cfg.live_update); }
  function ownText() {
    var typed = $("own-text").value.replace(/\s+/g, " ").trim();
    return $("own-clock").checked && typed ? S.cfg.scenario_prefix + " " + typed : typed;
  }
  function paintCount() {
    if (!S.cfg) return;
    var n = ownText().length, max = S.cfg.limits.question_max_chars;
    $("own-count").textContent = say("ask.own_count", { n: n, max: max });
    $("own-count").parentNode.className = "own-meta" + (n > max ? " over" : "");
  }
  function paintLeft(remaining) {
    if (!remaining) return;
    S.cfg.remaining = remaining;
    $("left").textContent = say("ask.left", { visitor: remaining.visitor, per_hour: S.cfg.limits.per_ip_per_hour,
      day: remaining.day, per_day: S.cfg.limits.per_day });
  }
  function paintNotes() {
    var lim = S.cfg.limits;
    $("note-privacy").textContent = say("ask.note_privacy", { hours: lim.keep_runs_hours });
    $("note-limits").textContent = say("ask.note_limits", { per_hour: lim.per_ip_per_hour, per_day: lim.per_day });
  }
  function paintButton() {
    $("ask").disabled = S.busy || !S.cfg || S.shut;
    $("ask").classList.toggle("shut", !!S.shut && !S.busy);
    $("ask-label").textContent = say(S.busy ? "ask.button_busy" : (S.run ? "ask.button_again" : "ask.button"));
  }
  function setBusy(on) { S.busy = on; paintButton(); if (S.cfg) paintPicker(); }
  function refuse(reason, detail) {
    var lim = S.cfg ? S.cfg.limits : {};
    $("refusal-text").textContent = say("ask.refused_" + reason, {
      min: lim.question_min_chars, max: lim.question_max_chars, per_hour: lim.per_ip_per_hour, per_day: lim.per_day,
      minutes: Math.max(1, Math.ceil(((detail && detail.retry_after_s) || 60) / 60)) });
    $("refusal-link").hidden = reason === "question" || reason === "network";
    $("refusal").hidden = false;
  }
  function hideRefusal() { $("refusal").hidden = true; }

  /* ---------- status line ---------- */
  function setStatus(mood, key, vars) { S.status = { mood: mood, key: key, vars: vars || {} }; paintStatus(); }
  function paintStatus() {
    var st = S.status || { mood: "", key: "ask.st_idle", vars: {} };
    $("status").className = "status" + (st.mood ? " " + st.mood : "");
    $("status-more").hidden = st.mood !== "bad";
    $("status-text").textContent = say(st.key, st.vars);
  }

  /* ---------- the live run: two lanes ---------- */
  function resetRun(id) {
    S.run = { id: id, next: 0, row: 2, build: null, numbers: {}, turnCalls: {}, answer: null, verdict: null, failed: null, fails: 0, end: null,
      ahead: 0, heard: Date.now() };
    Array.prototype.slice.call($("lanes").children).forEach(function (n) { if (!n.classList.contains("lane-head")) n.remove(); });
    $("tools-a").textContent = ""; $("tools-b").textContent = "";
    paintAnswer();
  }
  function wasFollowing() {
    var rows = $("lanes").children, last = rows[rows.length - 1];
    return !last || last.getBoundingClientRect().bottom <= window.innerHeight + 48;
  }
  function addRow(node) {
    var follow = wasFollowing();
    S.run.row += 1; node.style.gridRow = String(S.run.row);
    $("lanes").appendChild(node);
    if (follow) node.scrollIntoView({ block: "nearest", behavior: calm ? "auto" : "smooth" });
  }
  function turnLabel(node) {
    var n = Number(node.getAttribute("data-turn")) + 1, calls = S.run ? (S.run.turnCalls[node.getAttribute("data-turn")] || 0) : 0;
    node.textContent = calls > 1 ? say("ask.turn_many", { n: n, calls: calls }) : say("ask.turn", { n: n });
  }
  function relabelRows() {
    document.querySelectorAll(".turn-row").forEach(turnLabel);
    document.querySelectorAll(".lcall .cut").forEach(function (n) { n.textContent = say("ask.output_cut"); });
    if (S.last) paintTools(S.last);
    paintBuild();
  }
  function paintTools(event) {
    S.last = event;
    event.servers.forEach(function (server) {
      var box = $("tools-" + String(server.label).toLowerCase());
      if (!box) return;
      box.textContent = say("ask.tools_count", { n: server.tools.length });
      (server.new_tools || []).forEach(function (name) {
        var flag = make("span", "new", say("ask.tool_new")); flag.title = name; box.appendChild(flag);
      });
    });
  }
  function buildCard() {  // Synapse's own output, line by line, in plant B's lane
    if (S.run.build) return S.run.build;
    var card = make("div", "lcall sys-b lbuild"), details = make("details"), summary = make("summary");
    details.open = true;
    summary.appendChild(make("span", "build-head", say("ask.build_title")));
    details.appendChild(summary);
    var log = make("pre", "build-log"); log.setAttribute("tabindex", "0");
    details.appendChild(log); card.appendChild(details); addRow(card);
    S.run.build = { card: card, head: summary.firstChild, log: log, done: null };
    return S.run.build;
  }
  function paintBuild() {
    var b = S.run && S.run.build;
    if (!b) return;
    b.head.textContent = b.done ? say("ask.build_done", { before: b.done.before, after: b.done.after,
      new: b.done.new.join(", "), seconds: number(b.done.seconds, 1) }) : say("ask.build_title");
  }
  function addCall(event) {
    var turnKey = String(event.turn);
    if (!(turnKey in S.run.turnCalls)) {
      S.run.turnCalls[turnKey] = 0;
      var head = make("div", "turn-row"); head.setAttribute("data-turn", turnKey); head.id = "turn-" + turnKey;
      addRow(head);
    }
    S.run.turnCalls[turnKey] += 1; turnLabel($("turn-" + turnKey));
    S.run.numbers[event.id] = event.number;
    var card = make("div", "lcall sys-" + String(event.system).toLowerCase() + (event.is_error ? " failed" : ""));
    card.id = "call-" + event.id;
    var details = make("details"), summary = make("summary");
    summary.appendChild(make("span", "n", "#" + event.number));
    var tool = make("span", "tool");
    String(event.tool).split("_").forEach(function (part, i) {  // long names break at an underscore, not mid-word
      if (i) { tool.appendChild(document.createTextNode("_")); tool.appendChild(make("wbr")); }
      tool.appendChild(document.createTextNode(part));
    });
    tool.appendChild(document.createTextNode("("));
    tool.appendChild(make("span", "args", Object.keys(event.input).map(function (k) { return k + "=" + event.input[k]; }).join(", ")));
    tool.appendChild(document.createTextNode(")"));
    summary.appendChild(tool);
    summary.appendChild(make("span", "ms", event.is_error ? say("ask.call_error") : event.ms + " ms"));
    summary.setAttribute("aria-label", (S.words["system." + event.system] || event.system) + " #" + event.number + " " + event.tool);
    details.appendChild(summary);
    details.appendChild(make("pre", "", event.output));
    if (event.cut) details.appendChild(make("p", "cut", say("ask.output_cut")));
    card.appendChild(details);
    addRow(card);
  }
  function light(id) {
    var card = $("call-" + id);
    if (!card) return;
    document.querySelectorAll(".lcall.lit").forEach(function (n) { n.classList.remove("lit"); });
    card.classList.add("lit"); card.querySelector("details").open = true;
    card.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" });
  }

  /* ---------- answer card ---------- */
  function cites(answer, path, field) {
    var seen = {}, box = make("div", "cites");
    (answer.evidence || []).forEach(function (ev) {
      var named = String(ev.field || ""), id = ev.tool_call_id, n = S.run.numbers[id];
      if (!(named === path || named === field || named.indexOf(path + ".") === 0) || seen[id] || !n) return;
      seen[id] = true;
      var b = make("button", "cite", "#" + n);
      b.type = "button"; b.setAttribute("aria-label", say("runs.sources") + " #" + n);
      b.addEventListener("click", function () { light(id); });
      box.appendChild(b);
    });
    return box;
  }
  function valueNode(answer, field) {
    var dd = make("dd"), value = answer[field];
    if (Array.isArray(value)) {
      var list = make("ul");
      value.forEach(function (item, i) {
        var li = make("li");
        if (field === "excluded") { li.appendChild(make("span", "", item.lot + " ")); li.appendChild(make("span", "why", item.reason)); }
        else li.textContent = item;
        li.appendChild(cites(answer, field + "[" + i + "]", field));
        list.appendChild(li);
      });
      if (!value.length) list.appendChild(make("li", "", "—"));
      dd.appendChild(list);
    } else {
      dd.appendChild(document.createTextNode(value === null || value === undefined || value === "" ? "—" : String(value)));
      dd.appendChild(cites(answer, field, field));
    }
    return dd;
  }
  function wanted(field, want) {
    if (field === "excluded") return want.map(function (x) { return x.lot; }).join(", ") || "—";
    return Array.isArray(want) ? (want.join(", ") || "—") : String(want);
  }
  function mark(ok) {
    var s = make("span", ok ? "mark-ok" : "mark-bad");
    s.innerHTML = ok
      ? '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="m7.5 12.5 3 3 6-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>'
      : '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="m8.5 8.5 7 7m0-7-7 7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
    s.title = say(ok ? "runs.match" : "runs.mismatch");
    s.appendChild(make("span", "sr", s.title));
    return s;
  }
  function verdictHead(v) {
    var kind = !v.answered ? "none" : !v.scored ? "unscored" : v.passed ? "pass" : "fail";
    var good = kind === "pass" || kind === "unscored";
    var head = make("p", "verdict " + (good ? "ok" : "bad"));
    head.appendChild(mark(good)); head.lastChild.removeAttribute("title"); head.lastChild.querySelector(".sr").remove();
    head.appendChild(make("span", "", say("ask.verdict_" + kind)));
    var note = make("p", "verdict-note", say("ask.verdict_" + kind + "_note", { pct: v.provenance ? number(v.provenance.pct, 1) : "—" }));
    return [head, note];
  }
  function paintAnswer() {
    var box = $("answer"), run = S.run, fields = S.cfg ? S.cfg.fields : [];
    if (!box) return;
    box.textContent = "";
    var answer = run && run.answer, v = run && run.verdict;
    box.className = "answer" + (answer ? "" : " waiting");
    if (v) verdictHead(v).forEach(function (n) { box.appendChild(n); });
    else if (!answer) box.appendChild(make("p", "wait-note", say("ask.answer_waiting")));
    var shown = v && v.scored && v.expected ? fields.filter(function (f) { return f in v.expected; }) : fields;
    var list = make("dl", "fields");
    shown.forEach(function (field) {
      var judged = v && v.scored && v.fields && field in v.fields, row = make("div", "frow" + (judged ? "" : " slot"));
      if (judged) row.appendChild(mark(v.fields[field]));
      row.appendChild(make("dt", "", S.words["field." + field] || field));
      var dd = answer ? valueNode(answer, field) : make("dd", "", "…");
      if (answer && v && v.provenance) {
        var loose = (v.provenance.untraced || []).filter(function (p) { return p === field || p.indexOf(field + "[") === 0; });
        if (loose.length) dd.appendChild(make("p", "untraced", say("runs.untraced") + ": " + loose.join(", ")));
      }
      if (judged && !v.fields[field]) dd.appendChild(make("p", "want", say("runs.oracle") + ": " + wanted(field, v.expected[field])));
      row.appendChild(dd); list.appendChild(row);
    });
    box.appendChild(list);
    if (answer && answer.narrative) {
      var words = make("div", "narr");
      words.appendChild(make("h4", "", say("runs.narrative")));
      words.appendChild(make("p", "", answer.narrative));
      box.appendChild(words);
    }
    if (run && run.end) {
      var links = make("p", "after-links"), trace = make("a", "text-link", say("ask.trace_link"));
      trace.href = API + "/runs/" + run.id + "/trace"; links.appendChild(trace);
      if (run.question_id && run.question_id !== "adhoc" && S.words["q." + run.question_id]) {
        var cmp = make("a", "text-link", say("ask.compare_link", { id: run.question_id }));
        cmp.href = "./#run=" + run.question_id + "-1"; links.appendChild(cmp);
      }
      box.appendChild(links);
    }
  }

  /* ---------- events ---------- */
  function onEvent(e) {
    var run = S.run;
    if (e.type === "queued") { run.ahead = e.ahead; setStatus("running", e.ahead > 0 ? "ask.st_queued" : "ask.st_preparing", { ahead: e.ahead }); }
    else if (e.type === "preparing") setStatus("running", e.update ? "ask.st_preparing_update" : "ask.st_preparing");
    else if (e.type === "building") { buildCard(); setStatus("running", "ask.st_building"); }
    else if (e.type === "build_line") {
      var log = buildCard().log, stick = log.scrollTop + log.clientHeight >= log.scrollHeight - 4;
      log.appendChild(document.createTextNode((log.firstChild ? "\n" : "") + e.text));
      if (stick) log.scrollTop = log.scrollHeight;
    }
    else if (e.type === "build") { buildCard().done = e; paintBuild(); setStatus("running", "ask.st_preparing_update"); }
    else if (e.type === "start") run.question_id = e.question_id;
    else if (e.type === "tools") { paintTools(e); setStatus("running", "ask.st_tools"); }
    else if (e.type === "turn") {
      setStatus("running", "ask.st_thinking");
      (e.text || []).forEach(function (line) { addRow(make("div", "said-row", line)); });
    }
    else if (e.type === "call") { addCall(e); setStatus("running", "ask.st_thinking"); }
    else if (e.type === "answer") {
      if (e.problems.length) setStatus("running", "ask.st_rejected", { why: e.problems.join("; ") });
      else { run.answer = e.answer; paintAnswer(); setStatus("running", "ask.st_checking"); }
    }
    else if (e.type === "failed") { run.failed = e.reason; }
    else if (e.type === "end") { run.end = e; }
    else if (e.type === "verdict") { run.verdict = e; if (!e.answered) run.answer = null; paintAnswer(); }
  }
  function finish() {
    var run = S.run;
    setBusy(false);
    if (run.failed === "timeout") setStatus("bad", "ask.st_failed_timeout", { seconds: S.cfg.limits.run_timeout_s });
    else if (run.failed === "cost") setStatus("bad", "ask.st_failed_cost");
    else if (run.failed || !run.end || run.end.error) setStatus("bad", "ask.st_failed_error");
    else {
      var priced = run.end.usd !== null && run.end.usd !== undefined;
      setStatus(run.verdict && run.verdict.answered ? "done" : "bad", priced ? "ask.st_done" : "ask.st_done_unpriced", {
        seconds: number(run.end.wall_s, 1), calls: run.end.tool_calls, usd: priced ? number(run.end.usd, 2) : "",
        model: (run.end.models || []).join(", ") });
    }
    paintAnswer();
    fetchJSON(API + "/config").then(function (r) { if (r.status === 200) paintLeft(r.body.remaining); }).catch(function () {});
    if (window.innerWidth <= 960 && wasFollowing()) $("answer").scrollIntoView({ block: "nearest", behavior: calm ? "auto" : "smooth" });
  }
  function lost() { setBusy(false); setStatus("bad", "ask.st_lost"); forget(); }
  function follow() {
    var run = S.run;
    fetchJSON(API + "/runs/" + run.id + "/events?after=" + run.next).then(function (r) {
      if (r.status === 404) { lost(); return; }
      if (r.status !== 200) throw new Error("events " + r.status);
      run.fails = 0;
      if (r.body.events.length) run.heard = Date.now();
      r.body.events.forEach(onEvent);
      run.next = r.body.next;
      var patience = (S.cfg.limits.run_timeout_s + 90) * 1000 * ((run.ahead || 0) + 1);
      if (r.body.done) finish();
      else if (Date.now() - run.heard > patience) lost();
      else follow();
    }).catch(function () {
      run.fails += 1;
      if (run.fails > RETRIES) { lost(); return; }
      setTimeout(follow, 800 * run.fails);
    });
  }
  /* The run in this tab survives a reload: its id is kept for the tab, and the service replays its events from the start. */
  function remember(id) { try { sessionStorage.setItem("sb-ask-run", id); } catch (e) {} }
  function forget() { try { sessionStorage.removeItem("sb-ask-run"); } catch (e) {} }
  function resume() {
    var id = null;
    try { id = sessionStorage.getItem("sb-ask-run"); } catch (e) {}
    if (!id || !/^[A-Za-z0-9_-]{8,32}$/.test(id)) return;
    fetchJSON(API + "/runs/" + id + "/events?after=0").then(function (r) {
      if (r.status !== 200) { forget(); return; }  // pruned, or never finished being written: start clean, say nothing
      resetRun(id); setBusy(true); setStatus("running", "ask.st_preparing");
      r.body.events.forEach(onEvent); S.run.next = r.body.next;
      if (r.body.done) finish(); else follow();
    }).catch(function () {});
  }
  function ask() {
    if (S.busy || !S.cfg) return;
    hideRefusal();
    var body = S.pick === OWN ? { text: ownText() } : { question_id: S.pick };
    if (liveOffered(offered(S.pick)) && $("live-build").checked) body.live_update = true;
    var lim = S.cfg.limits;
    if (S.pick === OWN && (body.text.length < lim.question_min_chars || body.text.length > lim.question_max_chars)) { refuse("question"); return; }
    setBusy(true);
    fetchJSON(API + "/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(function (r) {
      if (r.status !== 201) {
        setBusy(false); paintLeft(r.body.remaining);
        refuse(r.body.reason && S.words["ask.refused_" + r.body.reason] ? r.body.reason : "network", r.body);
        return;
      }
      resetRun(r.body.run_id); S.run.question_id = r.body.question_id; S.run.ahead = r.body.ahead; remember(r.body.run_id);
      paintLeft(r.body.remaining); paintButton();
      setStatus("running", r.body.ahead > 0 ? "ask.st_queued" : "ask.st_preparing", { ahead: r.body.ahead });
      $("live").scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
      follow();
    }).catch(function () { setBusy(false); refuse("network"); });
  }

  /* ---------- start ---------- */
  function start() {
    $("lang").addEventListener("click", function () { loadWords(S.lang === "en" ? "ms" : "en"); });
    $("theme").addEventListener("click", flipTheme);
    $("ask").addEventListener("click", ask);
    $("own-text").addEventListener("input", paintCount);
    $("own-clock").addEventListener("change", paintCount);
    $("live-build").addEventListener("change", paintPicker);
    loadWords(firstLang()).then(function () { return fetchJSON(API + "/config"); }).then(function (r) {
      if (r.status !== 200 || !r.body.questions) throw new Error("config");
      S.cfg = r.body;
      var wanted = new URLSearchParams(location.search).get("q");
      S.pick = wanted === OWN || (wanted && offered(wanted)) ? wanted : S.cfg.questions[0].id;
      $("loading").hidden = true; $("picker").hidden = false;
      $("own-text").maxLength = S.cfg.limits.question_max_chars;
      var left = S.cfg.remaining;
      S.shut = !left.open || !left.budget || left.day < 1;
      paintWords();
      if (S.shut) refuse(!left.open ? "closed" : !left.budget ? "budget" : "day");
      resume();
    }).catch(function () { $("loading").hidden = true; $("unavailable").hidden = false; });
  }
  start();
})();
