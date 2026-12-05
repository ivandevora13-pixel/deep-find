(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  };

  const els = {
    form: $("#search-form"),
    input: $("#query"),
    btn: $("#search-btn"),
    exact: $("#exact"),
    advanced: $("#advanced"),
    advToggle: $("#advanced-toggle"),
    include: $("#include"),
    exclude: $("#exclude"),
    rounds: $("#rounds"),
    budget: $("#budget"),
    run: $("#run-section"),
    spinner: $("#spinner"),
    runLabel: $("#run-label"),
    stage: $("#stage-text"),
    runQuery: $("#run-query"),
    timer: $("#timer"),
    bar: $("#progress-bar"),
    pct: $("#progress-pct"),
    runStats: $("#run-stats"),
    track: $("#progress-track"),
    logDetails: $("#log-details"),
    logList: $("#log-list"),
    logCount: $("#log-count"),
    error: $("#error-box"),
    results: $("#results-section"),
    verdict: $("#verdict"),
    verdictIcon: $("#verdict-icon"),
    verdictTitle: $("#verdict-title"),
    verdictText: $("#verdict-text"),
    deepen: $("#deepen"),
    tabs: $("#tabs"),
    sources: $("#source-summary"),
    list: $("#results-list"),
    noFilter: $("#no-filter-results"),
    recent: $("#recent"),
    recentWrap: $("#recent-wrap"),
  };

  const state = {
    mode: "auto",
    jobId: null,
    pollId: null,
    timerId: null,
    startedAt: 0,
    renderedLogs: 0,
    pollFailures: 0,
    busy: false,
    filter: "all",
    results: [],
    terms: [],
    kindLabels: {},
    activeQuery: "",
  };

  const VERDICT = {
    exact: { icon: "✓", title: "Exact match found" },
    strong: { icon: "✦", title: "Strong match found" },
    closest: { icon: "≈", title: "Closest matches" },
  };

  const FILTERS = [
    ["all", "All", () => true],
    ["web", "Web", (r) => ["web", "wiki", "discussion"].includes(r.kind)],
    ["code", "Code", (r) => ["code", "repo"].includes(r.kind)],
    ["qa", "Q&A", (r) => r.kind === "qa"],
    ["packages", "Packages", (r) => r.kind === "package"],
    ["media", "Media", (r) => ["video", "book"].includes(r.kind)],
  ];

  /* ---------------------------------------------------------- atmosphere */

  const INTRO_ATTEMPTS = 3;

  function setPageInert(value) {
    $$("header, main, footer").forEach((node) => {
      node.inert = value;
    });
  }

  async function fetchHealth() {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 4500);
    try {
      const response = await fetch("/api/health", { cache: "no-store", signal: controller.signal });
      if (!response.ok) throw new Error(`status ${response.status}`);
      const data = await response.json();
      if (!data || data.ok !== true) throw new Error("server not ready");
      return data;
    } finally {
      clearTimeout(timer);
    }
  }

  function bootIntro() {
    window.__deepfindBooted = true;
    const intro = $("#intro");
    if (!intro) {
      document.body.classList.add("ready");
      return;
    }

    const statusText = $("#intro-status-text");
    const build = $("#intro-build");
    const retry = $("#intro-retry");
    const warning = $("#intro-warning");
    const accept = $("#intro-accept");
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const startedAt = performance.now();
    let resolved = false;

    setPageInert(true);

    function resolveIntro() {
      if (resolved) return;
      resolved = true;
      requestAnimationFrame(() => document.body.classList.add("ready"));
      setPageInert(false);
      intro.classList.add("leaving");
      intro.setAttribute("aria-hidden", "true");
      setTimeout(() => {
        intro.classList.add("gone");
        els.input.focus({ preventScroll: true });
      }, reduced ? 60 : 950);
    }

    accept.addEventListener("click", resolveIntro);
    retry.addEventListener("click", () => {
      retry.classList.add("hidden");
      connect(1);
    });

    async function connect(attempt) {
      intro.classList.remove("ready", "failed");
      intro.classList.add("checking");
      intro.setAttribute("aria-busy", "true");
      statusText.textContent = attempt === 1
        ? "Contacting local server"
        : `Reconnecting · attempt ${attempt} of ${INTRO_ATTEMPTS}`;

      try {
        const data = await fetchHealth();
        const elapsed = performance.now() - startedAt;
        if (elapsed < 700) await new Promise((resolve) => setTimeout(resolve, 700 - elapsed));
        if (resolved) return;

        if (data.version && build) build.textContent = `Build v${data.version} · local-first`;
        statusText.textContent = "Server online · 9 sources ready";
        intro.classList.remove("checking", "failed");
        intro.classList.add("ready");
        intro.setAttribute("aria-busy", "false");
        retry.classList.add("hidden");
        warning.classList.remove("hidden");
        setTimeout(() => accept.focus({ preventScroll: true }), 80);
      } catch (error) {
        if (resolved) return;
        if (attempt < INTRO_ATTEMPTS) {
          statusText.textContent = `No response yet · retry ${attempt} of ${INTRO_ATTEMPTS}`;
          setTimeout(() => connect(attempt + 1), 1200);
          return;
        }
        statusText.textContent = "Cannot reach the local server";
        intro.classList.remove("checking", "ready");
        intro.classList.add("failed");
        intro.setAttribute("aria-busy", "false");
        warning.classList.add("hidden");
        retry.classList.remove("hidden");
        retry.focus({ preventScroll: true });
      }
    }

    connect(1);
  }

  function tickClock() {
    const clock = $("#clock");
    if (!clock) return;
    const now = new Date();
    clock.textContent = now.toLocaleTimeString([], { hour12: false });
    clock.dateTime = now.toISOString();
  }

  function startClock() {
    tickClock();
    setInterval(tickClock, 1000);
  }

  /* ------------------------------------------------------------- controls */

  $$(".mode-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      $$(".mode-chip").forEach((c) => c.classList.toggle("active", c === chip));
      state.mode = chip.dataset.mode || "auto";
    });
  });

  els.advToggle.addEventListener("click", () => {
    const show = els.advanced.classList.contains("hidden");
    els.advanced.classList.toggle("hidden", !show);
    els.advToggle.textContent = show ? "Close" : "Options";
    els.advToggle.setAttribute("aria-expanded", String(show));
    if (show) els.include.focus();
  });

  $$(".example").forEach((button) => {
    button.addEventListener("click", () => {
      els.input.value = button.dataset.query || button.textContent.trim();
      els.input.focus();
    });
  });

  els.form.addEventListener("submit", (event) => {
    event.preventDefault();
    startSearch();
  });

  els.deepen.addEventListener("click", () => {
    els.rounds.value = "5";
    els.budget.value = "100";
    if (state.activeQuery) els.input.value = state.activeQuery;
    els.form.requestSubmit();
  });

  els.input.addEventListener("keydown", (event) => {
    if (event.key === "Escape") els.input.blur();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "/" && document.activeElement !== els.input && !event.metaKey && !event.ctrlKey && !event.altKey) {
      event.preventDefault();
      els.input.focus();
      els.input.select();
    }
  });

  /* --------------------------------------------------------------- search */

  function setBusy(busy) {
    state.busy = busy;
    els.btn.disabled = busy;
    const label = els.btn.querySelector("span");
    if (label) label.textContent = busy ? "Searching…" : "Deep search";
    if (!busy) els.spinner.classList.remove("done", "error");
  }

  function showError(message) {
    els.error.textContent = message;
    els.error.classList.remove("hidden");
    els.error.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function hideError() {
    els.error.classList.add("hidden");
    els.error.textContent = "";
  }

  function startTimer() {
    stopTimer();
    state.startedAt = performance.now();
    els.timer.textContent = "0.0s";
    state.timerId = setInterval(() => {
      els.timer.textContent = ((performance.now() - state.startedAt) / 1000).toFixed(1) + "s";
    }, 100);
  }

  function stopTimer() {
    if (state.timerId) clearInterval(state.timerId);
    state.timerId = null;
  }

  function stopPolling() {
    if (state.pollId) clearTimeout(state.pollId);
    state.pollId = null;
  }

  function resetRunView(query) {
    hideError();
    els.results.classList.add("hidden");
    els.list.replaceChildren();
    els.tabs.replaceChildren();
    els.sources.replaceChildren();
    els.logList.replaceChildren();
    els.logCount.textContent = "0";
    state.renderedLogs = 0;
    state.pollFailures = 0;
    state.results = [];
    state.terms = [];
    state.filter = "all";
    els.spinner.classList.remove("done", "error");
    els.runLabel.textContent = "Search in progress";
    els.stage.textContent = "Warming up sources";
    els.runQuery.textContent = `“${query}” · ${state.mode} mode`;
    els.runStats.textContent = "warming up sources";
    els.timer.textContent = "0.0s";
    setProgress(2);
    els.run.classList.remove("hidden");
    if (window.innerWidth > 760) els.logDetails.open = true;
    setTimeout(() => els.run.scrollIntoView({ behavior: "smooth", block: "start" }), 40);
  }

  function setProgress(value) {
    const pct = Math.max(0, Math.min(100, Math.round(value || 0)));
    els.bar.style.width = `${Math.max(2, pct)}%`;
    els.pct.textContent = `${pct}%`;
    els.track.setAttribute("aria-valuenow", String(pct));
  }

  async function startSearch() {
    if (state.busy) return;
    const query = els.input.value.trim();
    if (query.length < 2) {
      showError("Type at least two characters so there is something to find.");
      els.input.focus();
      return;
    }

    stopPolling();
    stopTimer();
    state.activeQuery = query;
    resetRunView(query);
    setBusy(true);
    hideError();
    startTimer();

    const payload = {
      query,
      mode: state.mode,
      exact: els.exact.checked,
      rounds: Number(els.rounds.value) || 3,
      budget: Number(els.budget.value) || 45,
      include: els.include.value,
      exclude: els.exclude.value,
    };

    try {
      const response = await fetch("/api/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (response.status === 401) {
        window.location.href = "/login";
        return;
      }
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || "Could not start the search.");
      state.jobId = data.id;
      state.pollFailures = 0;
      pollJob();
    } catch (error) {
      fail(error.message || "Could not reach the local DeepFind server.");
    }
  }

  async function pollJob() {
    const jobId = state.jobId;
    if (!jobId) return;
    try {
      const response = await fetch(`/api/job/${encodeURIComponent(jobId)}`, { cache: "no-store" });
      if (response.status === 401) {
        window.location.href = "/login";
        return;
      }
      if (!response.ok) throw new Error(`status ${response.status}`);
      const job = await response.json();
      if (state.jobId !== jobId) return;
      state.pollFailures = 0;
      updateRun(job);

      if (job.status === "done") {
        finish(job);
        return;
      }
      if (job.status === "error") {
        fail(job.error || "The search failed unexpectedly.", job);
        return;
      }
      state.pollId = setTimeout(pollJob, 550);
    } catch (error) {
      state.pollFailures += 1;
      if (state.pollFailures >= 6) {
        fail("Lost contact with the local server. Is it still running?");
        return;
      }
      state.pollId = setTimeout(pollJob, 900);
    }
  }

  function updateRun(job) {
    setProgress(job.progress || 0);
    if (job.stage) els.stage.textContent = job.stage;
    if (job.elapsed != null && job.status !== "running") {
      els.timer.textContent = `${Number(job.elapsed).toFixed(1)}s`;
    }

    const logs = job.logs || [];
    if (logs.length > state.renderedLogs) {
      for (let i = state.renderedLogs; i < logs.length; i += 1) {
        els.logList.appendChild(logLine(logs[i]));
      }
      state.renderedLogs = logs.length;
      els.logCount.textContent = String(logs.length);
      if (els.logDetails.open) els.logList.scrollTop = els.logList.scrollHeight;
    }

    const stats = job.result ? job.result.stats : job.live_stats;
    if (stats) {
      const bits = [];
      if (stats.rounds) bits.push(`round ${stats.rounds}`);
      if (stats.queries) bits.push(`${stats.queries} engine queries`);
      if (stats.pages_fetched) bits.push(`${stats.pages_fetched} pages opened`);
      if (stats.results_seen) bits.push(`${stats.results_seen} results scanned`);
      els.runStats.textContent = bits.join(" · ") || "searching the open web";
    }
  }

  function logLine(entry) {
    const line = el("div", `log-line ${entry.level || "info"}`);
    line.appendChild(el("span", "t", `${Number(entry.t || 0).toFixed(1)}s`));
    line.appendChild(el("span", "dot"));
    line.appendChild(el("span", "msg", entry.message || ""));
    return line;
  }

  function finish(job) {
    stopPolling();
    stopTimer();
    state.jobId = null;
    setBusy(false);
    els.spinner.classList.remove("error");
    els.spinner.classList.add("done");
    els.runLabel.textContent = "Search complete";
    setProgress(100);

    const result = job.result || { results: [], verdict: "closest", summary: "", stats: {}, terms: [] };
    const meta = VERDICT[result.verdict] || VERDICT.closest;
    els.stage.textContent = meta.title;
    els.timer.textContent = `${Number(result.stats?.elapsed || job.elapsed || 0).toFixed(1)}s`;

    if (result.stats) {
      const bits = [];
      if (result.stats.unique != null) bits.push(`${result.stats.unique} unique results`);
      if (result.stats.pages_fetched) bits.push(`${result.stats.pages_fetched} pages verified`);
      if (result.stats.queries) bits.push(`${result.stats.queries} engine queries`);
      els.runStats.textContent = bits.join(" · ") || "search complete";
    }

    renderResults(result);
    saveRecent(result.query || state.activeQuery);
    setTimeout(() => els.results.scrollIntoView({ behavior: "smooth", block: "start" }), 140);
  }

  function fail(message, job) {
    stopPolling();
    stopTimer();
    state.jobId = null;
    setBusy(false);
    els.spinner.classList.remove("done");
    els.spinner.classList.add("error");
    els.runLabel.textContent = "Search failed";
    els.stage.textContent = "Search failed";
    els.runStats.textContent = "see the error below";
    if (job && job.logs) {
      for (let i = state.renderedLogs; i < job.logs.length; i += 1) {
        els.logList.appendChild(logLine(job.logs[i]));
      }
      state.renderedLogs = job.logs.length;
      els.logCount.textContent = String(job.logs.length);
    }
    showError(message || "Something went wrong.");
  }

  /* -------------------------------------------------------------- results */

  function renderResults(result) {
    const verdict = VERDICT[result.verdict] ? result.verdict : "closest";
    const meta = VERDICT[verdict];

    els.verdict.className = `verdict ${verdict}`;
    els.verdictIcon.textContent = meta.icon;
    els.verdictTitle.textContent = meta.title;
    els.verdictText.textContent = result.summary || "";
    els.deepen.classList.toggle("hidden", verdict !== "closest");

    state.results = result.results || [];
    state.terms = result.terms || [];
    state.kindLabels = result.kind_labels || {};
    state.filter = "all";

    renderSources(result.stats || {});
    renderTabs();
    renderList();

    els.results.classList.remove("hidden");
  }

  function renderSources(stats) {
    els.sources.replaceChildren();
    const sources = Object.entries(stats.sources || {})
      .filter(([, count]) => count > 0)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 7);
    sources.forEach(([name, count]) => {
      const pill = el("span", "source-pill");
      pill.appendChild(document.createTextNode(`${name} `));
      pill.appendChild(el("b", null, String(count)));
      els.sources.appendChild(pill);
    });
  }

  function renderTabs() {
    els.tabs.replaceChildren();
    FILTERS.forEach(([key, label, predicate]) => {
      const count = state.results.filter(predicate).length;
      const tab = el("button", "tab", null);
      tab.type = "button";
      tab.dataset.filter = key;
      tab.setAttribute("role", "tab");
      tab.appendChild(document.createTextNode(label));
      tab.appendChild(el("span", "n", String(count)));
      if (count === 0) tab.disabled = true;
      if (key === state.filter) tab.classList.add("active");
      tab.addEventListener("click", () => {
        state.filter = key;
        $$(".tab", els.tabs).forEach((t) => t.classList.toggle("active", t === tab));
        renderList();
      });
      els.tabs.appendChild(tab);
    });
  }

  function predicateFor(key) {
    const found = FILTERS.find(([name]) => name === key);
    return found ? found[2] : () => true;
  }

  function renderList() {
    els.list.replaceChildren();
    const predicate = predicateFor(state.filter);
    const filtered = state.results.filter(predicate);
    els.noFilter.classList.toggle("hidden", filtered.length > 0 || state.results.length === 0);

    filtered.forEach((result, index) => {
      els.list.appendChild(buildCard(result, index + 1));
    });
  }

  function buildCard(result, rank) {
    const card = el("article", "result-card");
    card.style.animationDelay = `${Math.min(rank * 26, 260)}ms`;

    card.appendChild(el("div", "result-rank", String(rank).padStart(2, "0")));

    const body = el("div", "result-body");
    const top = el("div", "result-topline");

    const label = state.kindLabels[result.kind] || capitalize(result.kind || "web");
    const kind = el("span", `kind-badge kind-${result.kind || "web"}`);
    kind.appendChild(el("i"));
    kind.appendChild(document.createTextNode(label));
    top.appendChild(kind);

    if (result.exact) top.appendChild(el("span", "flag-badge flag-exact", "Exact phrase"));
    if (result.verified) top.appendChild(el("span", "flag-badge flag-verified", "Page verified"));

    body.appendChild(top);

    const heading = el("h3");
    const link = el("a", null, result.title || "Untitled result");
    link.href = safeUrl(result.url);
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    heading.appendChild(link);
    body.appendChild(heading);

    const parts = displayUrl(result.url);
    const urlLine = el("div", "result-url");
    if (parts.path) {
      urlLine.appendChild(el("span", "host", parts.host));
      urlLine.appendChild(document.createTextNode(`  ${parts.path}`));
    } else {
      urlLine.textContent = parts.host;
    }
    body.appendChild(urlLine);

    const snippet = el("p", "result-snippet");
    highlightInto(snippet, result.snippet || "No preview text available for this result.", state.terms);
    body.appendChild(snippet);

    const foot = el("div", "result-foot");
    const metaText = describeMeta(result);
    if (metaText) foot.appendChild(el("span", "result-meta", metaText));
    foot.appendChild(el("span", "engine-tag", String(result.engine || "web")));

    const copy = el("button", "copy-btn", "Copy link");
    copy.type = "button";
    copy.addEventListener("click", async (event) => {
      event.stopPropagation();
      try {
        await navigator.clipboard.writeText(safeUrl(result.url));
        copy.textContent = "Copied";
        setTimeout(() => { copy.textContent = "Copy link"; }, 1400);
      } catch {
        copy.textContent = "Copy failed";
        setTimeout(() => { copy.textContent = "Copy link"; }, 1400);
      }
    });
    foot.appendChild(copy);
    body.appendChild(foot);

    card.appendChild(body);
    card.appendChild(buildScore(result.score));
    return card;
  }

  function buildScore(value) {
    const pct = Math.max(0, Math.min(100, Math.round(Number(value) || 0)));
    const score = el("div", "score");
    score.classList.add(pct >= 85 ? "high" : pct >= 65 ? "mid" : pct >= 45 ? "low" : "poor");
    score.title = `${pct}% match confidence`;
    score.appendChild(el("b", null, String(pct)));
    const bar = el("span", "score-bar");
    const fill = el("i");
    fill.style.width = `${pct}%`;
    bar.appendChild(fill);
    score.appendChild(bar);
    score.appendChild(el("small", null, "match"));
    return score;
  }

  function describeMeta(result) {
    const meta = result.meta || {};
    switch (result.kind) {
      case "repo": {
        const bits = [];
        if (meta.stars != null) bits.push(`★ ${compact(meta.stars)}`);
        if (meta.language) bits.push(meta.language);
        if (meta.updated) bits.push(`updated ${meta.updated}`);
        return bits.join(" · ");
      }
      case "code": {
        const bits = [];
        if (meta.repo) bits.push(meta.repo);
        if (meta.matches) bits.push(`${meta.matches} code matches`);
        return bits.join(" · ");
      }
      case "qa":
        return `score ${meta.score ?? 0} · ${meta.answers ?? 0} answers`;
      case "discussion": {
        const bits = [`${meta.points ?? 0} points`, `${meta.comments ?? 0} comments`];
        if (meta.created) bits.push(meta.created);
        return bits.join(" · ");
      }
      case "package":
        return meta.version ? `v${meta.version}` : "package";
      case "book": {
        const authors = (meta.authors || []).slice(0, 2).join(", ");
        return [authors, meta.year].filter(Boolean).join(" · ");
      }
      case "video":
        return [meta.channel, meta.duration, meta.views].filter(Boolean).join(" · ");
      case "wiki":
        return "Wikipedia";
      default:
        return "";
    }
  }

  function displayUrl(raw) {
    try {
      const url = new URL(raw);
      const host = url.hostname.replace(/^www\./, "");
      const path = decodeURIComponent(url.pathname + url.search).replace(/\/$/, "");
      return { host, path: path === "/" ? "" : path };
    } catch {
      return { host: raw || "unknown", path: "" };
    }
  }

  function safeUrl(raw) {
    try {
      const url = new URL(raw);
      if (url.protocol === "http:" || url.protocol === "https:") return url.href;
    } catch {
      /* ignore */
    }
    return "#";
  }

  function highlightInto(container, text, terms) {
    const cleaned = (terms || [])
      .filter((term) => term && term.length > 1)
      .map((term) => term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
      .sort((a, b) => b.length - a.length);

    if (!cleaned.length) {
      container.appendChild(document.createTextNode(text));
      return;
    }

    const regex = new RegExp(`(${cleaned.join("|")})`, "gi");
    let last = 0;
    let match;
    while ((match = regex.exec(text)) !== null) {
      if (match.index > last) {
        container.appendChild(document.createTextNode(text.slice(last, match.index)));
      }
      const mark = document.createElement("mark");
      mark.textContent = match[0];
      container.appendChild(mark);
      last = match.index + match[0].length;
      if (match[0].length === 0) regex.lastIndex += 1;
    }
    if (last < text.length) container.appendChild(document.createTextNode(text.slice(last)));
  }

  function compact(value) {
    const number = Number(value) || 0;
    if (number >= 1000000) return `${(number / 1000000).toFixed(1)}m`;
    if (number >= 1000) return `${(number / 1000).toFixed(1)}k`;
    return String(number);
  }

  function capitalize(value) {
    const text = String(value || "");
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  /* --------------------------------------------------------------- recents */

  const RECENT_KEY = "deepfind.recent.v1";

  function loadRecent() {
    try {
      const parsed = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
      return Array.isArray(parsed) ? parsed.filter((item) => typeof item === "string") : [];
    } catch {
      return [];
    }
  }

  function saveRecent(query) {
    if (!query) return;
    const recent = [query, ...loadRecent().filter((item) => item !== query)].slice(0, 6);
    try {
      localStorage.setItem(RECENT_KEY, JSON.stringify(recent));
    } catch {
      /* storage may be unavailable */
    }
    renderRecent();
  }

  function renderRecent() {
    const recent = loadRecent();
    els.recent.replaceChildren();
    els.recentWrap.classList.toggle("hidden", recent.length === 0);
    recent.forEach((query) => {
      const button = el("button", "recent-item", query);
      button.type = "button";
      button.title = query;
      button.addEventListener("click", () => {
        els.input.value = query;
        els.input.focus();
      });
      els.recent.appendChild(button);
    });
  }

  renderRecent();
  startClock();
  bootIntro();
})();
