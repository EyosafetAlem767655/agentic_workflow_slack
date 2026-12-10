import { columns, esc } from "/static/charts.js";

const $ = (id) => document.getElementById(id);
const get = (u) => fetch(u).then((r) => (r.ok ? r.json() : Promise.reject(r)));

const STATIONS = [
  { no: "01", name: "Ingest", who: "Reddit API", what: "Pulls top posts, drops NSFW, removed and short ones, and dedupes reposts by content hash.", key: null, fixed: "<1" },
  { no: "02", name: "Select", who: "Gemini Flash", what: "Scores engagement, length fit and drama. The weights are learned from ratings.", key: null, fixed: "~2" },
  { no: "03", name: "Script", who: "Claude Opus", what: "Restructures the post into a hook, beats and a closing question, with two voices at most.", key: "script" },
  { no: "04", name: "Direct", who: "Claude Opus", what: "Designs each scene in a typed spec: palette, props, chat bubbles, motion and camera.", key: "direct" },
  { no: "05", name: "QA", who: "Gemini Flash · vision", what: "Reviews the spec, then checks one rendered keyframe per scene. Claude repairs anything flagged.", key: ["validate_spec", "validate_frames"] },
  { no: "06", name: "Voice", who: "Gemini TTS", what: "Multi-speaker narration for each scene. The measured audio length sets each scene's length.", key: "voice" },
  { no: "07", name: "Render", who: "Pillow + FFmpeg", what: "Deterministic frames piped to H.264, with word-by-word captions synced to the audio.", key: "assemble" },
  { no: "08", name: "Review", who: "Slack", what: "Posts the video, script and metadata. Buttons, reactions and threads feed the loop.", key: null, fixed: "—" },
];

function fmtSec(s) { return s == null ? "—" : s < 10 ? s.toFixed(1) : Math.round(s).toString(); }

function highlightJSON(obj) {
  const json = JSON.stringify(obj, null, 2);
  return esc(json)
    .replace(/(&quot;[a-z_]+&quot;)(:)/g, '<span class="k">$1</span>$2')
    .replace(/: (&quot;.*?&quot;)/g, ': <span class="s">$1</span>')
    .replace(/: (-?\d+\.?\d*)/g, ': <span class="n">$1</span>');
}

async function main() {
  const [ov, learn] = await Promise.all([get("/api/overview"), get("/api/learning")]);

  // Spec sheet
  const spec = $("spec");
  const set = (k, html) => (spec.querySelector(`[data-k="${k}"]`).innerHTML = html);
  set("done", ov.counts.done);
  set("rating", ov.avg_rating != null ? `${ov.avg_rating.toFixed(1)}<small>/5</small>` : "—");
  set("total", ov.avg_total_s != null ? `${Math.round(ov.avg_total_s)}<small>s</small>` : "—");
  set("lessons", ov.counts.lessons);
  $("modeNote").textContent = ov.mode === "live" ? "live instance" : "demo instance · reviewer feedback simulated";

  // Stations with real timings
  const avg = Object.fromEntries(ov.step_avgs.map((s) => [s.step, s.seconds]));
  $("stations").innerHTML = STATIONS.map((st) => {
    let t = st.fixed;
    let unit = "<small>s avg</small>";
    if (st.key) {
      const sec = [].concat(st.key).reduce((a, k) => a + (avg[k] || 0), 0);
      t = fmtSec(sec);
      if (ov.mode !== "live" && sec < 0.05) { t = "stub"; unit = "<small>dry run</small>"; }
    } else if (ov.mode !== "live" && st.fixed !== "—") { t = "stub"; unit = "<small>dry run</small>"; }
    if (t === "—") unit = "";
    return `<li><span class="no">${st.no}</span><h4>${st.name}</h4><p class="who">${st.who}</p>
      <p class="what">${st.what}</p><div class="t">${t}${unit}</div></li>`;
  }).join("");

  // Showcase run: best-rated finished run with frames
  const runs = await get("/api/runs");
  const candidates = runs.filter((r) => r.status === "done" && r.poster_url);
  candidates.sort((a, b) => (b.rating ?? 0) - (a.rating ?? 0) || b.id - a.id);
  const pick = candidates[0];
  if (pick) {
    const run = await get(`/api/runs/${pick.id}`);
    $("heroFrame").src = run.keyframes[Math.min(1, run.keyframes.length - 1)];
    $("rvRun").textContent = `run #${run.id}`;
    $("rvTitle").textContent = run.title;
    const fb = run.feedback.find((f) => Object.keys(f.ratings).length) || run.feedback[0];
    const scores = fb ? { overall: fb.overall, ...fb.ratings } : {};
    $("rvScores").innerHTML = Object.entries(scores).filter(([, v]) => v != null).slice(0, 4).map(([k, v]) =>
      `<span>${k}</span><span class="bar"><i style="width:${(v / 5) * 100}%"></i></span><b>${v.toFixed(1)}</b>`).join("");
    const crit = run.feedback.find((f) => f.critique);
    $("rvQuote").textContent = crit ? crit.critique : "No critique yet.";
    const allLessons = Object.values(learn.lessons).flat();
    $("rvLesson").textContent = allLessons[0] ? allLessons[0].text : "Lessons appear after the first distillation.";

    // Filmstrip
    $("stripTitle").textContent = run.title;
    $("stripLink").href = `/console#/runs/${run.id}`;
    const scenes = run.script.scenes || [];
    let t = 0;
    const durs = scenes.map((sc) => {
      const words = sc.lines.reduce((a, l) => a + l.text.split(/\s+/).length, 0);
      return words / 2.6 + 0.3;
    });
    const scale = run.video_s ? run.video_s / durs.reduce((a, b) => a + b, 0) : 1;
    $("film").innerHTML = run.keyframes.slice(0, 6).map((src, i) => {
      const sc = scenes[i] || { lines: [] };
      const tc = t; t += durs[i] * scale;
      const mm = String(Math.floor(tc / 60)).padStart(2, "0"), ss = String(Math.floor(tc % 60)).padStart(2, "0");
      return `<figure class="frame" style="margin:0"><div class="frame-img"><img src="${src}" alt="Scene ${i + 1}"></div>
        <div class="frame-tc"><b>SC ${String(i + 1).padStart(2, "0")}</b><span>${mm}:${ss}</span></div>
        <p>${esc(sc.lines.map((l) => l.text).join(" "))}</p></figure>`;
    }).join("");

    // DSL example
    const specScene = (run.scene_spec.scenes || [])[1] || (run.scene_spec.scenes || [])[0];
    if (specScene) {
      const trimmed = { ...specScene, elements: specScene.elements.slice(0, 3) };
      $("dslCode").innerHTML = highlightJSON(trimmed);
      $("dslFrame").src = run.keyframes[specScene.index] || run.keyframes[0];
    }
  }

  // Feedback loop
  const distilled = learn.feed.find((f) => f.critique && f.distilled) || learn.feed.find((f) => f.critique);
  $("lpQuote").textContent = distilled ? distilled.critique : "—";
  const scriptLessons = learn.lessons.script || [];
  const lesson = scriptLessons[0] || Object.values(learn.lessons).flat()[0];
  if (lesson) {
    $("lpLesson").innerHTML = `<span class="pol ${lesson.polarity}">${lesson.polarity.toUpperCase()}</span>${esc(lesson.text)}`;
    $("lpSupport").textContent = `backed by ${lesson.support} critique${lesson.support === 1 ? "" : "s"}`;
  }
  const mem = learn.memory.script;
  $("lpMemory").textContent = mem.text || "(empty: no feedback yet)";
  $("lpMeter").style.width = `${Math.min(100, (mem.chars / mem.cap) * 100)}%`;
  $("lpMeterLab").textContent = `${mem.chars.toLocaleString()} / ${mem.cap.toLocaleString()} chars · version ${mem.version}`;

  // Version chart
  const vdata = ov.rating_by_version.map((v, i) => ({
    label: `v${i + 1}`, value: v.avg, showValue: true,
    tip: `<b>v${i + 1}</b> <span class="mono">${esc(v.version)}</span><br>${v.avg.toFixed(2)} avg · ${v.runs} run${v.runs === 1 ? "" : "s"}`,
  }));
  if (vdata.length) columns($("versionChart"), vdata, { max: 5, ticks: [0, 1, 2, 3, 4, 5], height: 220, valueFmt: (v) => (Number.isInteger(v) ? v : v.toFixed(1)), title: "Average rating by prompt version" });
}

main().catch((e) => console.error(e));
