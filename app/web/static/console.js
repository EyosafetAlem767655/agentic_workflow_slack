import { columns, esc, hbars, timeline, tooltip } from "/static/charts.js";

const $ = (id) => document.getElementById(id);
const api = (u, opts) => fetch(u, opts).then(async (r) => {
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
  return r.json();
});

const STEPS = [
  ["select", "Ingest & select"], ["script", "Script"], ["direct", "Direct"], ["validate_spec", "Spec QA"],
  ["voice", "Voice"], ["validate_frames", "Frame QA"], ["assemble", "Render"], ["report", "Report"],
];
const STEP_LABEL = Object.fromEntries(STEPS);
const AGENT_LABEL = { script: "Script", director: "Director", voice: "Voice", selection: "Selection" };
const FEATURE_LABEL = { engagement: "Engagement", discussion: "Discussion", approval: "Upvote ratio", length_fit: "Length fit", intensity: "Drama", niche: "Niche match" };

let overview = null;
let pollTimer = null;
let learningTab = "script";

// ---------------------------------------------------------------- helpers --
const fmtS = (s) => (s == null ? "—" : s < 10 ? `${s.toFixed(1)}s` : `${Math.round(s)}s`);
const fmtR = (r) => (r == null ? `<span class="muted">—</span>` : `<span class="rating">${r.toFixed(1)}<small>/5</small></span>`);
const pill = (status) => `<span class="pill ${esc(status)}">${esc(status)}</span>`;
const ago = (iso) => {
  if (!iso) return "";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
};
const shortV = (v) => (v ? v.slice(0, 7) : "base");
function setCrumbs(parts) {
  $("crumbs").innerHTML = parts.map((p, i) => (i < parts.length - 1 ? `<a href="${p[1]}">${esc(p[0])}</a><span>/</span>` : `<b>${esc(p[0])}</b>`)).join("");
}
function setNav(r) {
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.r === r));
}

// ------------------------------------------------------------ live status --
async function refreshOverview() {
  overview = await api("/api/overview");
  $("cRuns").textContent = overview.counts.runs || "";
  $("cLessons").textContent = overview.counts.lessons || "";
  $("cStories").textContent = overview.counts.stories || "";
  window.__mode = overview.mode;
  const mode = $("envMode");
  mode.textContent = overview.mode === "live" ? "live APIs" : "dry run · stubs";
  mode.className = overview.mode === "live" ? "live" : "dry";
  $("envClaude").textContent = overview.models.claude;
  $("envGemini").textContent = overview.models.gemini;
  $("envTts").textContent = overview.models.tts;
  renderLive();
  return overview;
}

function renderLive() {
  const box = $("live");
  const running = overview.pipeline.running;
  const run = overview.live;
  $("runBtn").disabled = running;
  $("runBtn").textContent = running ? "Running…" : "Run pipeline";
  $("barMsg").textContent = running ? "" : overview.pipeline.message || "";
  if (!running && !run) { box.hidden = true; return; }
  box.hidden = false;
  const cur = run ? run.step : "select";
  const idx = STEPS.findIndex(([k]) => k === cur);
  box.innerHTML = `
    <div class="live-title"><span class="eyebrow" style="color:var(--accent)">● Live run${run ? ` #${run.id}` : ""}</span>
      <b>${run ? esc(run.title || "Writing script…") : "Fetching and scoring stories…"}</b></div>
    <div class="steps">${STEPS.map(([k, label], i) => `<div class="${i < idx ? "done" : i === idx ? "now" : ""}">${label}</div>`).join("")}</div>`;
}

function startPolling() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    const wasRunning = overview?.pipeline.running;
    await refreshOverview();
    if (wasRunning && !overview.pipeline.running) {
      clearInterval(pollTimer);
      route();
    } else if (location.hash === "" || location.hash === "#/") {
      renderOverviewRecent();
    }
  }, 1000);
}

$("runBtn").addEventListener("click", async () => {
  try {
    await api("/api/runs", { method: "POST" });
    await refreshOverview();
    startPolling();
  } catch (e) {
    $("barMsg").textContent = e.message;
  }
});

// ------------------------------------------------------------- overview --
function slateRow(r) {
  return `<a class="slate" href="#/runs/${r.id}">
    <div class="thumb">${r.poster_url ? `<img src="${r.poster_url}" alt="">` : ""}</div>
    <div><div class="slate-t">${esc(r.title)}</div>
      <div class="slate-m">#${r.id} · r/${esc(r.subreddit)} · ${fmtS(r.video_s)} · ${r.scenes} scenes · prompt ${shortV(r.prompt_versions.script)}</div></div>
    <div class="slate-r">${r.status === "running" ? pill("running") : fmtR(r.rating)}<span class="mono muted">${ago(r.created_at)}</span></div>
  </a>`;
}

function renderOverviewRecent() {
  const el = $("recent");
  if (el) el.innerHTML = overview.recent.length ? overview.recent.map(slateRow).join("") : `<div class="empty">No runs yet. Press “Run pipeline”.</div>`;
}

async function viewOverview() {
  setNav("overview"); setCrumbs([["Overview"]]);
  const o = await refreshOverview();
  const rated = o.rating_by_version.reduce((a, v) => a + v.runs, 0);
  $("page").innerHTML = `
    <div class="ph"><div><p class="eyebrow">Production</p><h1>Overview</h1>
      <p>Everything the pipeline has made, how reviewers scored it, and where the time goes.</p></div></div>
    <div class="kpis">
      <div class="kpi"><span class="eyebrow">Videos rendered</span><div class="v">${o.counts.done}</div><div class="d">${o.counts.failed} failed · ${o.counts.stories} stories ingested</div></div>
      <div class="kpi"><span class="eyebrow">Avg reviewer rating</span><div class="v">${o.avg_rating != null ? o.avg_rating.toFixed(2) : "—"}<small>/5</small></div><div class="d">${rated} rated videos · ${o.counts.feedback} feedback items</div></div>
      <div class="kpi"><span class="eyebrow">Approval rate</span><div class="v">${o.approval_rate != null ? Math.round(o.approval_rate * 100) : "—"}<small>%</small></div><div class="d">Share of rated videos averaging 4 or higher</div></div>
      <div class="kpi"><span class="eyebrow">Avg production time</span><div class="v">${o.avg_total_s != null ? Math.round(o.avg_total_s) : "—"}<small>s</small></div><div class="d">Render takes ${o.avg_render_s != null ? Math.round(o.avg_render_s) + "s" : "—"} of it, on average</div></div>
    </div>
    <div class="grid2">
      <section class="panel"><div class="panel-h"><h2 class="sec">Recent runs</h2><a class="mono muted" href="#/runs" style="text-decoration:none">all runs →</a></div>
        <div class="slates" id="recent"></div></section>
      <div>
        <section class="panel"><div class="panel-h"><div><h2 class="sec">Average rating by script-prompt version</h2>
          <p>Each version is a different set of injected lessons and examples, in the order used.</p></div></div>
          <div id="chVersions"></div></section>
        <section class="panel"><div class="panel-h"><div><h2 class="sec">Where the time goes</h2><p>Average seconds per step, per video${o.mode !== "live" ? " · model calls stubbed in this demo, rendering is real" : ""}</p></div></div>
          <div id="chSteps"></div></section>
        <section class="panel"><div class="panel-h"><div><h2 class="sec">Feedback inbox</h2>
          <p>${o.counts.pending_distill} critique${o.counts.pending_distill === 1 ? "" : "s"} waiting to be distilled into lessons</p></div>
          <a class="btn ghost" href="#/learning">Open learning</a></div></section>
      </div>
    </div>`;
  renderOverviewRecent();
  columns($("chVersions"), o.rating_by_version.map((v, i) => ({
    label: `v${i + 1}`, value: v.avg, showValue: true,
    tip: `<b>v${i + 1}</b> <span class="mono">${esc(v.version)}</span><br>${v.avg.toFixed(2)} avg over ${v.runs} run${v.runs === 1 ? "" : "s"}`,
  })), { max: 5, ticks: [0, 1, 2, 3, 4, 5], height: 190, valueFmt: (v) => (Number.isInteger(v) ? v : v.toFixed(1)) });
  hbars($("chSteps"), o.step_avgs.map((s) => ({ label: STEP_LABEL[s.step] || s.step, value: s.seconds,
    tip: `<b>${STEP_LABEL[s.step]}</b> <span class="mono">${s.seconds.toFixed(2)}s avg</span>` })),
  { valueFmt: (v) => (o.mode !== "live" && v < 0.05 ? "stub" : fmtS(v)), labelWidth: 84 });
  if (o.pipeline.running) startPolling();
}

// ----------------------------------------------------------------- runs --
async function viewRuns() {
  setNav("runs"); setCrumbs([["Runs"]]);
  const runs = await api("/api/runs");
  $("page").innerHTML = `
    <div class="ph"><div><p class="eyebrow">Archive</p><h1>Runs</h1><p>Every pipeline execution, newest first. Click a row to open its run sheet.</p></div></div>
    <section class="panel"><table class="t"><thead><tr>
      <th>Run</th><th>Video</th><th class="r">Length</th><th class="r">Scenes</th><th class="r">Rating</th><th class="r">Feedback</th><th>Prompt</th><th>Status</th><th class="r">Created</th>
    </tr></thead><tbody>${runs.map((r) => `
      <tr class="click" data-id="${r.id}">
        <td class="mono">#${r.id}</td>
        <td><div style="display:flex;gap:12px;align-items:center"><div class="thumb" style="width:30px">${r.poster_url ? `<img src="${r.poster_url}" alt="">` : ""}</div>
          <div><div class="tt">${esc(r.title)}</div><div class="sub">r/${esc(r.subreddit)} · ${r.upvotes.toLocaleString()} upvotes</div></div></div></td>
        <td class="r num">${fmtS(r.video_s)}</td><td class="r num">${r.scenes || "—"}</td><td class="r">${fmtR(r.rating)}</td>
        <td class="r num">${r.feedback_count}</td><td class="mono">${shortV(r.prompt_versions.script)}</td><td>${pill(r.status)}</td>
        <td class="r mono muted">${ago(r.created_at)}</td></tr>`).join("")}
    </tbody></table>${runs.length ? "" : `<div class="empty">No runs yet.</div>`}</section>`;
  document.querySelectorAll("tr.click").forEach((tr) => tr.addEventListener("click", () => (location.hash = `#/runs/${tr.dataset.id}`)));
}

function issuesHtml(review, label) {
  if (!review || review.score == null) return `<div class="qa-box"><span class="eyebrow">${label}</span><div class="empty">Not run</div></div>`;
  const issues = review.issues || [];
  return `<div class="qa-box"><span class="eyebrow">${label}</span>
    <div class="score">${review.score ? review.score.toFixed(1) : "—"}<small> /10</small></div>
    ${issues.length ? issues.slice(0, 4).map((i) => `<div class="issue"><span class="sev ${i.severity}">${i.severity}</span>
      <span>Scene ${i.scene_index}: ${esc(i.problem)}<br><span class="muted">→ ${esc(i.fix)}</span></span></div>`).join("")
      : `<div class="issue"><span class="sev low">ok</span><span>No issues flagged</span></div>`}</div>`;
}

const DIMS = [["overall", "Overall"], ["script", "Script"], ["visuals", "Visuals"], ["voice", "Voice"]];

async function viewRun(id) {
  setNav("runs");
  const r = await api(`/api/runs/${id}`);
  setCrumbs([["Runs", "#/runs"], [`#${r.id}`]]);
  const m = r.metrics || {};
  const steps = r.timeline.map((s) => ({ label: STEP_LABEL[s.step] || s.step, seconds: s.seconds,
    active: r.status === "running" && r.step === s.step }));
  const scenes = (r.script.scenes || []);
  $("page").innerHTML = `
    <div class="ph"><div><p class="eyebrow">Run sheet · #${r.id}</p><h1>${esc(r.title)}</h1>
      <p class="mono muted" style="font-size:12px">r/${esc(r.subreddit)} · ${r.upvotes.toLocaleString()} upvotes · ${ago(r.created_at)} · ${pill(r.status)}</p></div>
      ${r.story_url ? `<a class="btn ghost" href="${esc(r.story_url)}" target="_blank" rel="noopener">Source post ↗</a>` : ""}</div>
    <div class="rd">
      <aside class="screen">
        ${r.video_url ? `<video controls preload="metadata" poster="${r.keyframes[0] || ""}" src="${r.video_url}"></video>` : r.poster_url ? `<img src="${r.poster_url}" alt="">` : `<div class="empty">No video</div>`}
        <dl><dt>length</dt><dd>${fmtS(r.video_s)}</dd><dt>scenes</dt><dd>${r.scenes}</dd>
          <dt>file</dt><dd>${m.video_mb != null ? m.video_mb + " MB" : "—"}</dd><dt>audio</dt><dd>${fmtS(m.audio_s)}</dd>
          <dt>tokens in/out</dt><dd>${(m.input_tokens || 0).toLocaleString()} / ${(m.output_tokens || 0).toLocaleString()}</dd>
          <dt>repairs</dt><dd>${r.validation.repairs ?? 0}</dd></dl>
      </aside>
      <div>
        <section class="panel"><div class="panel-h"><div><h2 class="sec">Production timeline</h2>
          <p>${fmtS(r.timeline.reduce((a, s) => a + s.seconds, 0))} across the timed steps</p></div></div><div id="tl"></div></section>
        <section class="panel"><div class="panel-h"><h2 class="sec">Quality checks</h2><span class="mono muted">Gemini Flash</span></div>
          <div class="qa">${issuesHtml(r.validation.spec, "Spec review")}${issuesHtml(r.validation.frames, "Keyframe vision check")}</div></section>
        <div class="grid2" style="margin-top:16px">
          <section class="panel" style="margin:0"><div class="panel-h"><h2 class="sec">Feedback <span class="muted">${r.feedback.length} item${r.feedback.length === 1 ? "" : "s"}</span></h2></div>
            <div id="fbList">${r.feedback.length ? r.feedback.map((f) => `<div class="fb"><div class="fb-m"><span class="src">${esc(f.source)}</span>
              ${f.overall != null ? `<span>overall ${f.overall.toFixed(0)}/5</span>` : ""}${Object.entries(f.ratings).map(([k, v]) => `<span>${k} ${v}</span>`).join("")}
              <span>${ago(f.created_at)}</span></div>${f.critique ? `<p>${esc(f.critique)}</p>` : ""}</div>`).join("") : `<div class="empty">No feedback yet.</div>`}</div>
            <form class="form" id="fbForm">
              ${DIMS.map(([k, l]) => `<div class="form-row"><span>${l}</span><div class="seg" data-k="${k}">${[1, 2, 3, 4, 5].map((n) => `<button type="button" data-v="${n}">${n}</button>`).join("")}</div></div>`).join("")}
              <textarea id="fbText" placeholder="What should change next time? e.g. the hook took too long"></textarea>
              <div style="display:flex;gap:10px;align-items:center"><button class="btn" type="submit">Submit feedback</button><span class="muted" id="fbMsg" style="font-size:12.5px"></span></div>
            </form></section>
          <section class="panel" style="margin:0"><div class="panel-h"><h2 class="sec">Prompt provenance</h2></div>
            <dl class="kv">${Object.entries(r.prompt_versions).map(([k, v]) => `<dt>${AGENT_LABEL[k] || k}</dt><dd class="mono">${esc(v)}</dd>`).join("") || "<dt>—</dt><dd></dd>"}</dl>
            <p class="note">Hash of the lessons and examples each agent saw. Ratings are grouped by these.</p>
            ${r.story ? `<div class="panel-h" style="margin:18px 0 10px"><h2 class="sec">Why this story</h2><span class="mono muted">score ${r.story.score != null ? r.story.score.toFixed(2) : "—"}</span></div><div id="whyStory"></div>` : ""}
          </section>
        </div>
      </div>
    </div>
    <section style="margin-top:28px"><div class="panel-h"><h2 class="sec">Storyboard <span class="muted">keyframe at 60% of each scene</span></h2></div>
      <div class="board">${scenes.map((sc, i) => `<div class="scene">${r.keyframes[i] ? `<img src="${r.keyframes[i]}" alt="Scene ${i + 1}" loading="lazy">` : ""}
        <div class="scene-h"><b>SC ${String(i + 1).padStart(2, "0")}</b><span>${esc(sc.mood)}</span></div>
        <ul>${sc.lines.map((l) => `<li><span class="spk">${esc(l.speaker)}</span>${esc(l.text)}</li>`).join("")}</ul></div>`).join("")}</div></section>`;
  timeline($("tl"), steps, { stubbed: (window.__mode || "dry") !== "live" });
  if (r.story) {
    const f = r.story.features || {};
    hbars($("whyStory"), Object.keys(FEATURE_LABEL).filter((k) => f[k] != null).map((k) => ({ label: FEATURE_LABEL[k], value: f[k] })),
      { max: 1, rowHeight: 24, valueFmt: (v) => v.toFixed(2), labelWidth: 96, valueWidth: 40 });
  }
  // Feedback form
  const picked = {};
  document.querySelectorAll(".seg").forEach((seg) => seg.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    picked[seg.dataset.k] = Number(b.dataset.v);
  }));
  $("fbForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const { overall = null, ...ratings } = picked;
    try {
      const res = await api(`/api/runs/${r.id}/feedback`, { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ overall, ratings, critique: $("fbText").value }) });
      $("fbMsg").textContent = res.distilled ? `Saved, and distilled ${res.distilled.processed} critiques into lessons.` : "Saved.";
      setTimeout(() => viewRun(id), 700);
    } catch (err) { $("fbMsg").textContent = err.message; }
  });
  if (r.status === "running") startPolling();
}

// ------------------------------------------------------------- learning --
async function viewLearning() {
  setNav("learning"); setCrumbs([["Learning"]]);
  const L = await api("/api/learning");
  const total = Object.values(L.lessons).reduce((a, l) => a + l.length, 0);
  const render = () => {
    const lessons = L.lessons[learningTab] || [];
    const mem = L.memory[learningTab];
    const maxSup = Math.max(1, ...lessons.map((l) => l.support));
    $("agentPane").innerHTML = `
      <section class="panel" style="margin:0"><div class="panel-h"><div><h2 class="sec">${AGENT_LABEL[learningTab]} rulebook</h2>
        <p>Distilled from reviewer critiques. Support is the number of critiques behind each rule.</p></div></div>
        ${lessons.length ? `<ul class="lessons">${lessons.map((l) => `<li><span class="pol ${l.polarity}">${l.polarity.toUpperCase()}</span>
          <span>${esc(l.text)}</span><span class="sup"><span><i style="width:${(l.support / maxSup) * 100}%"></i></span>×${l.support}</span></li>`).join("")}</ul>`
          : `<div class="empty">No rules yet for this agent.</div>`}</section>
      <section class="panel" style="margin:0"><div class="panel-h"><div><h2 class="sec">What the agent actually sees</h2>
        <p>Appended after the cached system prompt. Raw feedback never goes in.</p></div><span class="mono muted">v ${esc(mem.version)}</span></div>
        <pre class="memo">${esc(mem.text || "(empty: this agent runs on its base prompt)")}</pre>
        <div class="meter"><span style="width:${Math.min(100, (mem.chars / mem.cap) * 100)}%"></span></div>
        <p class="mono muted" style="font-size:11.5px;margin:0">${mem.chars.toLocaleString()} of ${mem.cap.toLocaleString()} characters · hard cap</p></section>`;
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.a === learningTab));
  };
  const pendingPct = Math.min(100, (L.pending_distill / L.distill_every) * 100);
  $("page").innerHTML = `
    <div class="ph"><div><p class="eyebrow">Feedback loop</p><h1>Learning</h1>
      <p>Slack critiques become short rules for each agent. Ratings tune story selection directly, with no prompt tokens.</p></div>
      <button class="btn ghost" id="distillBtn" type="button">Distill now</button></div>
    <div class="kpis">
      <div class="kpi"><span class="eyebrow">Active rules</span><div class="v">${total}</div><div class="d">across ${Object.values(L.lessons).filter((l) => l.length).length} agents</div></div>
      <div class="kpi"><span class="eyebrow">Next distillation</span><div class="v">${L.pending_distill}<small>/ ${L.distill_every}</small></div>
        <div class="meter" style="margin:8px 0 0"><span style="width:${pendingPct}%"></span></div></div>
      <div class="kpi"><span class="eyebrow">Feedback received</span><div class="v">${overview?.counts.feedback ?? L.feed.length}</div><div class="d">buttons, ratings, reactions, threads</div></div>
      <div class="kpi"><span class="eyebrow">Memory size</span><div class="v">${L.memory.script.chars.toLocaleString()}<small>chars</small></div><div class="d">script agent · capped at ${L.memory.script.cap.toLocaleString()}</div></div>
    </div>
    <div style="margin-bottom:14px"><div class="tabs">${Object.keys(AGENT_LABEL).map((a) => `<button type="button" data-a="${a}">${AGENT_LABEL[a]}<span class="c">${(L.lessons[a] || []).length}</span></button>`).join("")}</div></div>
    <div class="grid2" id="agentPane"></div>
    <div class="grid2" style="margin-top:18px">
      <section class="panel" style="margin:0"><div class="panel-h"><div><h2 class="sec">Feedback stream</h2><p>Latest reviewer input, and whether it has been distilled yet</p></div></div>
        <div>${L.feed.map((f) => `<div class="fb"><div class="fb-m"><span class="src">${esc(f.source)}</span><a href="#/runs/${f.run_id}" style="color:inherit">#${f.run_id}</a>
          ${f.overall != null ? `<span>${f.overall.toFixed(0)}/5</span>` : ""}<span>${f.critique ? (f.distilled ? "distilled ✓" : "pending") : "rating only"}</span><span>${ago(f.created_at)}</span></div>
          ${f.critique ? `<p>${esc(f.critique)}</p>` : `<p class="muted">${esc(f.title)}</p>`}</div>`).join("") || `<div class="empty">No feedback yet.</div>`}</div></section>
      <section class="panel" style="margin:0"><div class="panel-h"><div><h2 class="sec">Story-selection weights</h2>
        <p>Learned online from story ratings. The tick marks the starting weight of 1.0.</p></div></div><div id="chWeights"></div>
        <p class="note">Each rating nudges the weights toward the features of well-rated stories. No LLM call is needed.</p></section>
    </div>`;
  document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => { learningTab = b.dataset.a; render(); }));
  render();
  hbars($("chWeights"), L.weights.map((w) => ({ label: FEATURE_LABEL[w.feature] || w.feature, value: w.weight, baseline: w.baseline,
    tip: `<b>${FEATURE_LABEL[w.feature]}</b> <span class="mono">${w.weight.toFixed(3)}</span><br>${w.weight >= w.baseline ? "+" : ""}${(w.weight - w.baseline).toFixed(3)} vs. start` })),
  { max: Math.max(1.6, ...L.weights.map((w) => w.weight)), valueFmt: (v) => v.toFixed(2), labelWidth: 100 });
  $("distillBtn").addEventListener("click", async () => {
    $("distillBtn").disabled = true;
    try { await api("/api/distill", { method: "POST" }); } finally { viewLearning(); }
  });
}

// -------------------------------------------------------------- stories --
async function viewStories() {
  setNav("stories"); setCrumbs([["Story queue"]]);
  const S = await api("/api/stories");
  const keys = Object.keys(FEATURE_LABEL);
  $("page").innerHTML = `
    <div class="ph"><div><p class="eyebrow">Ingestion</p><h1>Story queue</h1>
      <p>Stories that passed the filters (upvotes, comments, length, NSFW), deduplicated by Reddit ID and content hash. Scores use the learned weights.</p></div></div>
    <section class="panel"><table class="t"><thead><tr><th>Story</th><th class="r">Upvotes</th><th class="r">Comments</th><th class="r">Words</th>
      <th>Signals</th><th class="r">Score</th><th>Status</th></tr></thead><tbody>
      ${S.map((s) => `<tr><td><div class="tt">${esc(s.title)}</div><div class="sub">r/${esc(s.subreddit)}${s.niche ? " · " + esc(s.niche) : ""}</div></td>
        <td class="r num">${s.upvotes.toLocaleString()}</td><td class="r num">${s.num_comments.toLocaleString()}</td><td class="r num">${s.words}</td>
        <td><div class="mini" data-f='${esc(JSON.stringify(s.features))}'>${keys.map((k) => s.features[k] != null
          ? `<i style="height:${Math.max(2, s.features[k] * 22)}px"></i>` : `<i class="bg" style="height:22px"></i>`).join("")}</div></td>
        <td class="r num">${s.score != null ? s.score.toFixed(2) : "—"}</td><td>${pill(s.status)}</td></tr>`).join("")}
    </tbody></table>${S.length ? "" : `<div class="empty">Queue is empty. Run the pipeline to ingest stories.</div>`}</section>`;
  const tip = tooltip();
  document.querySelectorAll(".mini").forEach((m) => {
    const f = JSON.parse(m.dataset.f);
    m.addEventListener("mousemove", (ev) => tip.show(keys.map((k) => `${FEATURE_LABEL[k]} <span class="mono">${f[k] != null ? f[k].toFixed(2) : "—"}</span>`).join("<br>"), ev));
    m.addEventListener("mouseleave", () => tip.hide());
  });
}

// --------------------------------------------------------------- router --
async function route() {
  const h = location.hash.replace(/^#/, "") || "/";
  window.scrollTo(0, 0);
  try {
    if (!overview) await refreshOverview();
    const m = h.match(/^\/runs\/(\d+)/);
    if (m) await viewRun(Number(m[1]));
    else if (h.startsWith("/runs")) await viewRuns();
    else if (h.startsWith("/learning")) await viewLearning();
    else if (h.startsWith("/stories")) await viewStories();
    else await viewOverview();
  } catch (e) {
    $("page").innerHTML = `<div class="empty">Couldn't load this page: ${esc(e.message)}</div>`;
  }
}
window.addEventListener("hashchange", route);
route();
