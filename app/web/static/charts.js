// Small, dependency-free SVG chart helpers shared by the landing page and console.
// Single-series charts only: one hue (--data), recessive axes, 4px rounded data-ends
// anchored to the baseline, hover tooltips on every mark, selective direct labels.

const SVGNS = "http://www.w3.org/2000/svg";

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

let tipEl;
export function tooltip() {
  if (!tipEl) {
    tipEl = document.createElement("div");
    tipEl.className = "tip";
    document.body.appendChild(tipEl);
  }
  return {
    show(html, ev) {
      tipEl.innerHTML = html;
      tipEl.style.opacity = "1";
      const pad = 14, r = tipEl.getBoundingClientRect();
      let x = ev.clientX + pad, y = ev.clientY + pad;
      if (x + r.width > innerWidth - 8) x = ev.clientX - r.width - pad;
      if (y + r.height > innerHeight - 8) y = ev.clientY - r.height - pad;
      tipEl.style.left = x + "px";
      tipEl.style.top = y + "px";
    },
    hide() { tipEl.style.opacity = "0"; },
  };
}

function el(name, attrs = {}, parent) {
  const n = document.createElementNS(SVGNS, name);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}

// Path for a bar with 4px rounded top corners and a square base (anchored to baseline).
function barPath(x, y, w, h, r = 4) {
  r = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}
function hbarPath(x, y, w, h, r = 4) {
  r = Math.min(r, h / 2, w);
  return `M${x},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x}Z`;
}

/**
 * Vertical bar chart.
 * data: [{label, value, tip, highlight}] ; opts: {max, height, unit, ticks, valueFmt, labelFmt}
 */
export function columns(container, data, opts = {}) {
  const width = container.clientWidth || 480;
  const height = opts.height || 200;
  const m = { t: 18, r: 8, b: 30, l: 30 };
  const iw = width - m.l - m.r, ih = height - m.t - m.b;
  const max = opts.max ?? Math.max(1, ...data.map((d) => d.value));
  const ticks = opts.ticks || [0, max / 2, max];
  const fmt = opts.valueFmt || ((v) => v);
  const svg = el("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": opts.title || "bar chart" });
  const g = el("g", { transform: `translate(${m.l},${m.t})` }, svg);
  for (const t of ticks) {
    const y = ih - (t / max) * ih;
    el("line", { x1: 0, x2: iw, y1: y, y2: y, stroke: t === 0 ? "#b9b1a0" : "#e6e0d3", "stroke-width": 1 }, g);
    const tx = el("text", { x: -8, y: y + 4, "text-anchor": "end", class: "axis" }, g);
    tx.textContent = fmt(t);
  }
  const band = iw / Math.max(data.length, 1);
  const bw = Math.min(opts.barWidth || 34, band * 0.62);
  const tip = tooltip();
  data.forEach((d, i) => {
    const h = Math.max(1, (d.value / max) * ih);
    const x = i * band + (band - bw) / 2;
    el("path", { d: barPath(x, ih - h, bw, h), fill: d.highlight === false ? "var(--data-2)" : "var(--data)" }, g);
    if (d.showValue) {
      const v = el("text", { x: x + bw / 2, y: ih - h - 6, "text-anchor": "middle", class: "val" }, g);
      v.textContent = fmt(d.value);
    }
    const lab = el("text", { x: x + bw / 2, y: ih + 18, "text-anchor": "middle", class: "axis mono-axis" }, g);
    lab.textContent = opts.labelFmt ? opts.labelFmt(d.label, i) : d.label;
    const hit = el("rect", { x: i * band, y: 0, width: band, height: ih, fill: "transparent" }, g);
    hit.addEventListener("mousemove", (ev) => tip.show(d.tip || `<b>${esc(d.label)}</b> ${esc(fmt(d.value))}`, ev));
    hit.addEventListener("mouseleave", () => tip.hide());
  });
  container.replaceChildren(svg);
}

/**
 * Horizontal bars with optional baseline marker (e.g. learned weight vs default 1.0).
 * data: [{label, value, baseline, tip, note}] ; opts: {max, rowHeight, valueFmt}
 */
export function hbars(container, data, opts = {}) {
  const width = container.clientWidth || 420;
  const rowH = opts.rowHeight || 30;
  const labelW = opts.labelWidth ?? 112, valueW = opts.valueWidth ?? 54;
  const height = data.length * rowH + 6;
  const iw = width - labelW - valueW;
  const max = opts.max ?? Math.max(1, ...data.map((d) => Math.max(d.value, d.baseline || 0)));
  const fmt = opts.valueFmt || ((v) => v);
  const svg = el("svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": opts.title || "bar chart" });
  const tip = tooltip();
  data.forEach((d, i) => {
    const y = i * rowH + 4, bh = Math.min(12, rowH - 12);
    const lab = el("text", { x: 0, y: y + bh / 2 + 4, class: "axis-l" }, svg);
    lab.textContent = d.label;
    el("rect", { x: labelW, y, width: iw, height: bh, fill: "#ece7dc", rx: 2 }, svg);
    const w = Math.max(1, (d.value / max) * iw);
    el("path", { d: hbarPath(labelW, y, w, bh), fill: d.color || "var(--data)" }, svg);
    if (d.baseline != null) {
      const bx = labelW + (d.baseline / max) * iw;
      el("line", { x1: bx, x2: bx, y1: y - 3, y2: y + bh + 3, stroke: "var(--ink)", "stroke-width": 1.5 }, svg);
    }
    const v = el("text", { x: width, y: y + bh / 2 + 4, "text-anchor": "end", class: "val" }, svg);
    v.textContent = fmt(d.value);
    const hit = el("rect", { x: 0, y: y - 6, width, height: rowH, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (ev) => tip.show(d.tip || `<b>${esc(d.label)}</b> ${esc(fmt(d.value))}`, ev));
    hit.addEventListener("mouseleave", () => tip.hide());
  });
  container.replaceChildren(svg);
}

/** Segmented horizontal timeline (one hue, 2px surface gaps, labels below). */
export function timeline(container, steps, opts = {}) {
  // Waterfall: one row per step, bar offset by when the step started.
  const total = steps.reduce((a, s) => a + s.seconds, 0) || 1;
  const tip = tooltip();
  const wrap = document.createElement("div");
  wrap.className = "tl";
  let t0 = 0;
  for (const s of steps) {
    const stub = opts.stubbed && !s.pending && s.seconds < 0.05;
    const row = document.createElement("div");
    row.className = "tl-row" + (s.active ? " active" : "") + (s.pending ? " pending" : "") + (stub ? " stub" : "");
    const left = (t0 / total) * 100, width = Math.max((s.seconds / total) * 100, 0.6);
    const val = s.pending ? "—" : stub ? "stubbed" : s.seconds.toFixed(s.seconds < 10 ? 1 : 0) + "s";
    row.innerHTML = `<span class="tl-lab">${esc(s.label)}</span><span class="tl-track"><span class="tl-bar" style="left:${left}%;width:${width}%"></span></span><span class="tl-val mono">${val}</span>`;
    row.addEventListener("mousemove", (ev) => tip.show(`<b>${esc(s.label)}</b> <span class="mono">${stub ? "stubbed in dry run" : s.seconds.toFixed(2) + "s · " + Math.round((s.seconds / total) * 100) + "%"}</span>${s.note ? "<br>" + esc(s.note) : ""}`, ev));
    row.addEventListener("mouseleave", () => tip.hide());
    wrap.appendChild(row);
    t0 += s.seconds;
  }
  container.replaceChildren(wrap);
}
