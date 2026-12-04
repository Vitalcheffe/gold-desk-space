/* GOLD DESK AI — Space frontend. Vanilla JS, zero deps.
   Canvas candlestick engine + data wiring for the desk terminal. */
"use strict";

const $ = (id) => document.getElementById(id);
const fmt = (x, d = 2) => x == null ? "—" : Number(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const pct = (x) => x == null ? "—" : (x >= 0 ? "+" : "") + Number(x).toFixed(2) + "%";
const R = (x) => (x == null ? "—" : (x >= 0 ? "+" : "") + Number(x).toFixed(2) + "R");
const cls = (x) => x == null ? "" : x >= 0 ? "pos" : "neg";

/* ── state ─────────────────────────────────────────────── */
const state = {
  tf: "h1", bars: [], series: {}, view: { count: 150, offset: 0 },
  overlay: null, fetchedAt: null, meta: null, sigByMethod: {},
};

/* ── canvas chart ─────────────────────────────────────── */
const cv = $("candles"), ctx = cv.getContext("2d");
const M = { l: 6, r: 70, t: 10, b: 24, vb: 0.16 };  // margins + volume band

function ema(vals, n) {
  const k = 2 / (n + 1); const e = [vals[0]];
  for (let i = 1; i < vals.length; i++) e.push(vals[i] * k + e[i - 1] * (1 - k));
  return e;
}
function buildSeries(bars) {
  const c = bars.map(b => b.c);
  const e20 = ema(c, 20), e50 = ema(c, 50);
  const up = [], lo = [];
  for (let i = 0; i < c.length; i++) {
    if (i < 19) { up.push(NaN); lo.push(NaN); continue; }
    let s = 0, s2 = 0;
    for (let j = i - 19; j <= i; j++) { s += c[j]; s2 += c[j] * c[j]; }
    const m = s / 20, v = Math.max(s2 / 20 - m * m, 0), sd = Math.sqrt(v);
    up.push(m + 2 * sd); lo.push(m - 2 * sd);
  }
  return { e20, e50, up, lo };
}

function sizeCanvas() {
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  if (cv.width !== w * dpr || cv.height !== h * dpr) { cv.width = w * dpr; cv.height = h * dpr; }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { w, h };
}

function draw() {
  const { w, h } = sizeCanvas();
  ctx.clearRect(0, 0, w, h);
  const bars = state.bars, n = bars.length;
  const cw = w - M.l - M.r, ch = h - M.t - M.b;
  const volH = ch * M.vb, priceH = ch - volH - 6;
  if (!n) { ctx.fillStyle = "#8b93a3"; ctx.font = "12px ui-monospace"; ctx.fillText("no data", 20, 30); return; }
  const { count, offset } = state.view;
  const i0 = Math.max(0, Math.min(n - 1, Math.floor(offset)));
  const i1 = Math.min(n, i0 + Math.max(20, count));
  const vis = bars.slice(i0, i1);
  if (!vis.length) return;
  let hi = -1e9, lo = 1e9, vmax = 0;
  for (const b of vis) { hi = Math.max(hi, b.h); lo = Math.min(lo, b.l); vmax = Math.max(vmax, b.v || 0); }
  for (let k = i0; k < i1; k++) {  // include overlays in scale
    if (!isNaN(state.series.up[k])) { hi = Math.max(hi, state.series.up[k]); lo = Math.min(lo, state.series.lo[k]); }
  }
  if (state.overlay) {
    const o = state.overlay;
    hi = Math.max(hi, o.sl, o.tp1, o.tp3, o.entry); lo = Math.min(lo, o.sl, o.tp1, o.tp3, o.entry);
  }
  const pad = (hi - lo) * 0.06; hi += pad; lo -= pad;
  const y = (p) => M.t + (hi - p) / (hi - lo) * priceH;
  const bw = cw / vis.length, x = (idx) => M.l + (idx - i0 + 0.5) * bw;

  // grid + price axis
  ctx.font = "10px ui-monospace"; ctx.textBaseline = "middle";
  const steps = 6;
  for (let g = 0; g <= steps; g++) {
    const p = lo + (hi - lo) * g / steps, yy = y(p);
    ctx.strokeStyle = "rgba(35,42,54,.55)"; ctx.beginPath();
    ctx.moveTo(M.l, yy); ctx.lineTo(M.l + cw, yy); ctx.stroke();
    ctx.fillStyle = "#6b7385"; ctx.fillText(fmt(p), M.l + cw + 8, yy);
  }
  // time axis (sparse)
  ctx.fillStyle = "#6b7385"; ctx.textBaseline = "top";
  const stepT = Math.max(1, Math.floor(vis.length / 6));
  for (let k = 0; k < vis.length; k += stepT) {
    const t = vis[k].t.slice(5, 16).replace("T", " ");
    ctx.fillText(t, x(i0 + k) - 26, M.t + priceH + 10);
  }
  // volume
  if (vmax > 0) {
    for (let k = i0; k < i1; k++) {
      const b = bars[k]; if (!b.v) continue;
      const vh = (b.v / vmax) * (volH - 4);
      ctx.fillStyle = b.c >= b.o ? "rgba(47,191,113,.35)" : "rgba(239,68,68,.35)";
      ctx.fillRect(x(k) - bw * 0.32, M.t + priceH + 4, bw * 0.64, vh);
    }
  }
  // bollinger (behind candles)
  ctx.lineWidth = 1;
  ctx.strokeStyle = "rgba(139,147,163,.4)";
  ctx.beginPath();
  for (let k = i0; k < i1; k++) { const v = state.series.up[k]; if (isNaN(v)) continue; ctx.lineTo(x(k), y(v)); }
  ctx.stroke();
  ctx.beginPath();
  for (let k = i0; k < i1; k++) { const v = state.series.lo[k]; if (isNaN(v)) continue; ctx.lineTo(x(k), y(v)); }
  ctx.stroke();
  // candles
  for (let k = i0; k < i1; k++) {
    const b = bars[k], upC = b.c >= b.o;
    ctx.strokeStyle = upC ? "#2fbf71" : "#ef4444";
    ctx.fillStyle = upC ? "#2fbf71" : "#ef4444";
    const xx = x(k);
    ctx.beginPath(); ctx.moveTo(xx, y(b.h)); ctx.lineTo(xx, y(b.l)); ctx.stroke();
    const bodyTop = y(Math.max(b.o, b.c)), bodyBot = y(Math.min(b.o, b.c));
    ctx.fillRect(xx - Math.max(1.4, bw * 0.32), bodyTop, Math.max(2.8, bw * 0.64), Math.max(1, bodyBot - bodyTop));
  }
  // EMAs
  const line = (arr, color) => {
    ctx.strokeStyle = color; ctx.lineWidth = 1.6; ctx.beginPath();
    for (let k = i0; k < i1; k++) { const v = arr[k]; if (v == null || isNaN(v)) continue; ctx.lineTo(x(k), y(v)); }
    ctx.stroke(); ctx.lineWidth = 1;
  };
  line(state.series.e20, "#d4a637");
  line(state.series.e50, "#5b8bd6");
  // last price
  const last = bars[n - 1].c, ly = y(last);
  ctx.setLineDash([4, 4]); ctx.strokeStyle = "rgba(230,233,240,.5)";
  ctx.beginPath(); ctx.moveTo(M.l, ly); ctx.lineTo(M.l + cw, ly); ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle = "#d4a637"; ctx.fillRect(M.l + cw + 4, ly - 8, 62, 16);
  ctx.fillStyle = "#0a0c10"; ctx.font = "bold 10px ui-monospace"; ctx.textBaseline = "middle";
  ctx.fillText(fmt(last), M.l + cw + 8, ly);
  // signal overlay levels
  if (state.overlay) {
    const o = state.overlay, drawLvl = (p, color, tag) => {
      if (p < lo || p > hi) return;
      const yy = y(p);
      ctx.strokeStyle = color; ctx.setLineDash([6, 4]);
      ctx.beginPath(); ctx.moveTo(M.l, yy); ctx.lineTo(M.l + cw, yy); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = color; ctx.font = "9px ui-monospace";
      ctx.fillText(tag + " " + fmt(p, 1), M.l + 4, yy - 6);
    };
    drawLvl(o.entry, "#e6e9f0", "ENTRY");
    drawLvl(o.sl, "#ef4444", "SL");
    drawLvl(o.tp1, "#2fbf71", "TP1");
    drawLvl(o.tp2, "#2fbf71", "TP2");
    drawLvl(o.tp3, "#2fbf71", "TP3");
  }
  // crosshair
  if (cross.x != null && cross.x > M.l && cross.x < M.l + cw) {
    ctx.strokeStyle = "rgba(139,147,163,.45)"; ctx.setLineDash([3, 3]);
    ctx.beginPath(); ctx.moveTo(cross.x, M.t); ctx.lineTo(cross.x, M.t + priceH); ctx.stroke();
    if (cross.py != null) { ctx.beginPath(); ctx.moveTo(M.l, cross.py); ctx.lineTo(M.l + cw, cross.py); ctx.stroke(); }
    ctx.setLineDash([]);
    const k = i0 + Math.floor((cross.x - M.l) / bw);
    if (bars[k]) {
      const b = bars[k];
      $("ohlc").innerHTML =
        `<span>${b.t.slice(5, 16)}</span><span>O <b>${fmt(b.o)}</b></span>` +
        `<span>H <b>${fmt(b.h)}</b></span><span>L <b>${fmt(b.l)}</b></span>` +
        `<span>C <b class="${b.c >= b.o ? "c-up" : "c-dn"}">${fmt(b.c)}</b></span>`;
      ctx.fillStyle = "#232a36"; const txt = fmt(b.c);
      ctx.fillRect(M.l + cw + 4, cross.py - 8, 62, 16);
      ctx.fillStyle = "#e6e9f0"; ctx.fillText(txt, M.l + cw + 8, cross.py);
    }
  } else { $("ohlc").innerHTML = ""; }
}

/* crosshair + zoom + pan */
const cross = { x: null, y: null, py: null };
cv.addEventListener("mousemove", (e) => {
  const r = cv.getBoundingClientRect();
  cross.x = e.clientX - r.left; cross.py = e.clientY - r.top;
  draw();
});
cv.addEventListener("mouseleave", () => { cross.x = cross.py = null; draw(); });
cv.addEventListener("wheel", (e) => {
  e.preventDefault();
  const f = e.deltaY > 0 ? 1.15 : 1 / 1.15;
  state.view.count = Math.max(30, Math.min(state.bars.length, Math.round(state.view.count * f)));
  draw();
}, { passive: false });
let drag = null;
cv.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, off: state.view.offset }; cv.setPointerCapture(e.pointerId); });
cv.addEventListener("pointermove", (e) => {
  if (!drag) return;
  const bw = (cv.clientWidth - M.l - M.r) / state.view.count;
  state.view.offset = Math.max(0, Math.min(state.bars.length - 30, drag.off - (e.clientX - drag.x) / bw));
  draw();
});
cv.addEventListener("pointerup", () => { drag = null; });
new ResizeObserver(() => draw()).observe(cv);

/* ── data wiring ───────────────────────────────────────── */
async function jget(url, timeout = 25000) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeout);
  try {
    const r = await fetch(url, { signal: ctl.signal });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return await r.json();
  } finally { clearTimeout(t); }
}

async function loadCandles() {
  try {
    const d = await jget(`/api/candles?tf=${state.tf}`);
    if (d.error) throw new Error(d.error);
    const fromEnd = state.bars.length - state.view.offset;
    state.bars = d.bars; state.fetchedAt = d.fetched_at; state.meta = d.meta;
    state.series = buildSeries(d.bars);
    state.view.offset = Math.max(0, Math.min(d.bars.length - 30, d.bars.length - Math.min(state.view.count, fromEnd)));
    draw();
  } catch (e) { $("charthint").textContent = "chart data unavailable: " + e.message; }
}

document.querySelectorAll("#tftabs button").forEach(b => b.addEventListener("click", () => {
  document.querySelectorAll("#tftabs button").forEach(x => x.classList.remove("on"));
  b.classList.add("on"); state.tf = b.dataset.tf; state.view = { count: 150, offset: 1e9 };
  loadCandles();
}));

/* signals */
async function loadSignals() {
  try {
    const d = await jget("/api/signals");
    const el = $("siglist");
    if (d.error) throw new Error(d.error);
    $("sigsub").textContent = d.candidates.length + " setup(s) · closed bars · " + (d.fetched_at || "").slice(11, 16) + " UTC" + (d.macro_ok ? "" : " · macro abstaining");
    state.sigByMethod = {};
    d.candidates.forEach(c => state.sigByMethod[c.method + "|" + c.tf] = true);
    if (!d.candidates.length) {
      el.innerHTML = `<div class="flat"><div class="big">No setup — flat.</div>` +
        `<div>The 13 hunters scanned the last closed M15 &amp; H1 bars and none of their ` +
        `conditions fired. This is the honest state, not an error.</div></div>`;
      return;
    }
    el.innerHTML = d.candidates.map((c, i) => {
      const s = c.method_stats || {};
      return `<div class="sigcard" data-i="${i}"><div class="sig-top">` +
        `<span class="dirchip ${c.dir}">${c.dir.toUpperCase()}</span>` +
        `<span class="meth">${c.method}</span><span class="tfs">${c.tf}</span>` +
        `<span class="cat ${c.category}">${c.category}</span></div>` +
        `<div class="why">${c.why}</div>` +
        `<div class="lvls"><div class="k-entry"><label>entry</label><b>${fmt(c.entry, 1)}</b></div>` +
        `<div class="k-sl"><label>SL</label><b>${fmt(c.sl, 1)}</b></div>` +
        `<div class="k-tp"><label>TP1</label><b>${fmt(c.tp1, 1)}</b></div>` +
        `<div class="k-tp"><label>risk</label><b>${fmt(c.risk, 1)}</b></div></div>` +
        `<div class="mstats"><span>n=<b>${s.n ?? "—"}</b></span><span>mean <b class="${cls(s.mean_r)}">${R(s.mean_r)}</b></span>` +
        `<span>TP1 <b>${s.tp1_rate != null ? (s.tp1_rate * 100).toFixed(0) + "%" : "—"}</b></span>` +
        `<span>win <b>${s.win_rate != null ? (s.win_rate * 100).toFixed(0) + "%" : "—"}</b></span>` +
        `<span>${c.family}</span></div></div>`;
    }).join("");
    el.querySelectorAll(".sigcard").forEach(card => card.addEventListener("click", () => {
      el.querySelectorAll(".sigcard").forEach(c => c.classList.remove("sel"));
      card.classList.add("sel");
      state.overlay = d.candidates[+card.dataset.i];
      draw();
    }));
  } catch (e) {
    $("siglist").innerHTML = `<div class="errorbox">signal engine unavailable: ${e.message}</div>`;
  }
}

/* scoreboard */
async function loadMethods() {
  try {
    const [m, bt] = await Promise.all([jget("/api/methods"), jget("/api/backtest", 60000)]);
    const el = $("methods");
    if (m.error) throw new Error(m.error);
    const win = bt.error ? null : bt;
    if (win) {
      $("winbadge").textContent =
        `live replay: ${(win.window_bars.m15 || 0).toLocaleString()} M15 · ${(win.window_bars.h1 || 0).toLocaleString()} H1 bars` +
        ` · ${Object.values(win.closed_signals || {}).reduce((a, b) => a + b, 0)} closed signals`;
    }
    let rows = `<table><thead><tr><th>method</th><th>cat</th><th>tf</th><th>family</th>` +
      `<th>what it hunts</th><th>archive n</th><th>archive mean R</th><th>TP1</th><th>win</th>` +
      `<th>window n</th><th>window mean R</th><th>TP1</th><th>win</th><th>now</th></tr></thead><tbody>`;
    for (const meth of m.methods) {
      const a = meth.archive_backtest || {};
      let w = null;
      if (win) {
        const st = (win.tf[meth.tf] || {})[meth.name];
        if (st) w = st;
      }
      const fired = state.sigByMethod[meth.name + "|" + meth.tf] === true;
      rows += `<tr><td class="m"><b>${meth.name}</b></td>` +
        `<td><span class="cat ${meth.category}">${meth.category}</span></td>` +
        `<td>${meth.tf}</td><td>${meth.family}</td>` +
        `<td class="cell-desc">${meth.desc}${meth.needs_macro ? '<span class="tag">macro ctx</span>' : ""}</td>` +
        `<td>${a.n ?? "—"}</td><td class="${cls(a.mean_r)}">${R(a.mean_r)}</td>` +
        `<td>${a.tp1_rate != null ? (a.tp1_rate * 100).toFixed(0) + "%" : "—"}</td>` +
        `<td>${a.win_rate != null ? (a.win_rate * 100).toFixed(0) + "%" : "—"}</td>` +
        `<td>${w ? (w.n ?? "—") : "—"}</td>` +
        `<td class="${w ? cls(w.mean_r) : ""}">${w ? R(w.mean_r) : "—"}</td>` +
        `<td>${w && w.tp1_rate != null ? (w.tp1_rate * 100).toFixed(0) + "%" : "—"}</td>` +
        `<td>${w && w.win_rate != null ? (w.win_rate * 100).toFixed(0) + "%" : "—"}</td>` +
        `<td>${fired ? '<span class="pos">✓ fired</span>' : '<span style="color:#6b7385">·</span>'}</td></tr>`;
    }
    el.innerHTML = rows + "</tbody></table>" + (bt.error ? `<div class="errorbox">live window replay failed: ${bt.error}</div>` : "");
  } catch (e) {
    $("methods").innerHTML = `<div class="errorbox">methods unavailable: ${e.message}</div>`;
  }
}

/* indicators */
async function loadIndicators() {
  try {
    const d = await jget("/api/indicators");
    const el = $("indgrid");
    if (d.error) throw new Error(d.error);
    $("indsub").textContent = d.n_indicators + " live · " + (d.fetched_at || "").slice(11, 16) + " UTC";
    el.innerHTML = d.indicators.map(i =>
      `<div class="ind"><div class="n"><span>${i.name}</span><span class="tfm">${i.tf}</span></div>` +
      `<div class="v"><span class="st ${i.state}"></span>${i.value}</div>` +
      `<div class="note">${i.note}</div></div>`).join("");
  } catch (e) {
    $("indgrid").innerHTML = `<div class="errorbox">indicators unavailable: ${e.message}</div>`;
  }
}

/* macro + prediction */
async function loadMacro() {
  try {
    const d = await jget("/api/macro");
    const el = $("macro");
    if (d.error) throw new Error(d.error);
    el.innerHTML = d.quotes.map(q =>
      `<div class="mq"><div class="n">${q.label}</div><div class="v">${fmt(q.price)}</div>` +
      `<div class="c ${cls(q.chg_pct)}">${pct(q.chg_pct)} 1d</div></div>`).join("");
  } catch (e) {
    $("macro").innerHTML = `<div class="errorbox">macro unavailable: ${e.message}</div>`;
  }
}
async function loadPrediction() {
  try {
    const d = await jget("/api/predictions");
    const el = $("pred");
    if (d.error) throw new Error(d.error);
    el.innerHTML = `<h3>Naive prediction — the honest baseline</h3>` +
      `<div class="row"><span>as of</span><b>${d.as_of}</b></div>` +
      `<div class="row"><span>last close</span><b>${fmt(d.last_close)}</b></div>` +
      `<div class="row"><span>T+1 point</span><b>${fmt(d.t1.point)}</b></div>` +
      `<div class="row"><span>T+1 95% band</span><b>${fmt(d.t1.lo, 0)} – ${fmt(d.t1.hi, 0)}</b></div>` +
      `<div class="row"><span>T+2 95% band</span><b>${fmt(d.t2.lo, 0)} – ${fmt(d.t2.hi, 0)}</b></div>` +
      `<div class="note" style="margin-top:8px">${d.note}</div>`;
  } catch (e) {
    $("pred").innerHTML = `<div class="errorbox">prediction unavailable: ${e.message}</div>`;
  }
}

/* ── money tab: the deep 8-year proof ─────────────────── */
function drawEquityCurve(cv2, seriesList) {
  const c2 = cv2.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const w = cv2.clientWidth, h = cv2.clientHeight;
  if (cv2.width !== w * dpr || cv2.height !== h * dpr) { cv2.width = w * dpr; cv2.height = h * dpr; }
  c2.setTransform(dpr, 0, 0, dpr, 0, 0);
  c2.clearRect(0, 0, w, h);
  const M2 = { l: 46, r: 12, t: 10, b: 20 };
  const cw = w - M2.l - M2.r, chh = h - M2.t - M2.b;
  let hi = -1e9, lo = 1e9;
  for (const s of seriesList) for (const p of s.pts) { hi = Math.max(hi, p[1]); lo = Math.min(lo, p[1]); }
  if (lo > 0) lo = 0; if (hi < 0) hi = 0;
  const pad = (hi - lo) * 0.06 || 1; hi += pad; lo -= pad;
  const y = (v) => M2.t + (hi - v) / (hi - lo) * chh;
  // grid
  c2.font = "10px ui-monospace"; c2.textBaseline = "middle";
  for (let g = 0; g <= 4; g++) {
    const v = lo + (hi - lo) * g / 4, yy = y(v);
    c2.strokeStyle = v === 0 ? "rgba(230,233,240,.35)" : "rgba(35,42,54,.55)";
    if (v === 0) { c2.setLineDash([5, 4]); }
    c2.beginPath(); c2.moveTo(M2.l, yy); c2.lineTo(M2.l + cw, yy); c2.stroke();
    c2.setLineDash([]);
    c2.fillStyle = "#6b7385"; c2.fillText(Number(v).toFixed(0), 6, yy);
  }
  // x labels (years) — domain from the non-empty series
  const nonEmpty = seriesList.filter(s2 => s2.pts && s2.pts.length);
  if (!nonEmpty.length) return;
  const t0 = Date.parse(nonEmpty[0].pts[0][0].replace(" ", "T") + "Z");
  const lastPts = nonEmpty[nonEmpty.length - 1].pts;
  const t1 = Date.parse(lastPts[lastPts.length - 1][0].replace(" ", "T") + "Z");
  c2.fillStyle = "#6b7385"; c2.textBaseline = "top";
  for (let yr = new Date(t0).getUTCFullYear(); yr <= new Date(t1).getUTCFullYear(); yr++) {
    const d = Date.parse(yr + "-01-01T00:00:00Z");
    if (d < t0 || d > t1) continue;
    const xx = M2.l + (d - t0) / (t1 - t0) * cw;
    c2.fillText(String(yr), xx - 12, M2.t + chh + 4);
  }
  // series
  for (const s of seriesList) {
    c2.strokeStyle = s.color; c2.lineWidth = s.width || 1.5; c2.beginPath();
    s.pts.forEach((p, k) => {
      const d = Date.parse(p[0].replace(" ", "T") + "Z");
      const xx = M2.l + (d - t0) / (t1 - t0) * cw;
      if (k === 0) c2.moveTo(xx, y(p[1])); else c2.lineTo(xx, y(p[1]));
    });
    c2.stroke(); c2.lineWidth = 1;
  }
}

async function loadMoney() {
  try {
    const d = await jget("/api/money", 40000);
    const el = $("money");
    if (d.error) throw new Error(d.error);
    const a = d.analysis || {}, v = a.verdict || {}, sc = a.survivors_combo || {};
    const mo = d.money || {};
    $("moneysub").textContent = "window " + (d.window.first || "").slice(0, 10) + " → " + (d.window.last || "").slice(0, 10) + " · " + (d.window.bars || 0).toLocaleString() + " bars · generated " + (d.generated_at || "").slice(0, 10);
    const killed = new Set(v.kill_8y || []);
    const kept = new Set(v.keep_candidates || []);
    // verdict banner
    let html = `<div class="verdict">` +
      `<div class="vhead">8 years of proof: no net edge today — the machine says NO to real money, and that is the product working.</div>` +
      `<div class="vbody">${v.why || ""}</div></div>`;
    // curves
    html += `<div class="mgrid">` +
      `<div class="mc"><div class="mtitle">Equity in R — 8 years, walk-forward, 1 R = SL distance</div>` +
      `<canvas id="eqcurve" style="width:100%;height:270px"></canvas>` +
      `<div class="leg">` +
      `<span class="lg"><i style="background:#ef4444"></i>all 7 H1 methods (${d.portfolio_all_h1.n} trades · ${R(d.portfolio_all_h1.total_r)} total)</span>` +
      `<span class="lg"><i style="background:#d4a637"></i>survivors combo ${kArr(sc.methods)} (${sc.n} · ${R(sc.total_r)})</span>` +
      `<span class="lg"><i style="background:#5b8bd6"></i>structure-shift alone (${d.portfolio_structure_shift.n} · ${R(d.portfolio_structure_shift.total_r)})</span>` +
      `</div></div>`;
    // money translation
    const t0 = (mo.table || [])[0] || {};
    html += `<div class="mc mcards">` +
      `<div class="mtitle">Money translation — the honest arithmetic</div>` +
      `<div class="kcard"><label>median SL distance</label><b>${fmt(mo.median_risk_usd)} $</b><span>per trade, H1 engine</span></div>` +
      `<div class="kcard"><label>friction / trade</label><b>${fmt((mo.friction_per_lot_usd || 0) * (t0.lots || 0))} $</b><span>${t0.friction_pct_of_r}% of R at 0.5% risk</span></div>` +
      `<div class="kcard neg"><label>net expectancy</label><b>${(sc.net_mean_r_after_friction >= 0 ? "+" : "") + sc.net_mean_r_after_friction.toFixed(3)} R</b><span>after friction — the gate that fails</span></div>` +
      `<div class="kcard neg"><label>at $10k · 0.5% risk</label><b>${fmt(sc.monthly_usd_at_risk50)} $</b><span>expected per month, survivors only</span></div>` +
      `</div></div>`;
    // per-method table
    html += `<div class="mtitle" style="margin-top:14px">Deep per-method evidence — t-tests over 8 years</div>` +
      `<table class="mtable"><thead><tr><th>method</th><th>n</th><th>mean R</th><th>t-stat</th><th>P(edge&gt;0)</th>` +
      `<th>1st half</th><th>2nd half</th><th>8-year verdict</th></tr></thead><tbody>`;
    const names = Object.keys(d.per_method || {});
    names.sort((x, y2) => (d.per_method[y2].mean_r || 0) - (d.per_method[x].mean_r || 0));
    for (const name of names) {
      const st = d.per_method[name], t = st.t_stat || {};
      const verdict = killed.has(name) ? `<span class="cat kill">falsified — kill from live</span>`
        : kept.has(name) ? `<span class="cat keep">survivor candidate</span>`
        : `<span class="cat research">insufficient</span>`;
      html += `<tr><td class="m"><b>${name}</b></td><td>${st.n}</td>` +
        `<td class="${cls(st.mean_r)}">${R(st.mean_r)}</td><td>${t.t ?? "—"}</td>` +
        `<td>${t.p_pos != null ? (t.p_pos * 100).toFixed(0) + "%" : "—"}</td>` +
        `<td class="${cls(st.halves[0])}">${R(st.halves[0])}</td>` +
        `<td class="${cls(st.halves[1])}">${R(st.halves[1])}</td><td>${verdict}</td></tr>`;
    }
    html += `</tbody></table>`;
    // gates
    html += `<div class="mtitle" style="margin-top:14px">When does real money start? — the four gates, measured not promised</div><div class="gates">`;
    for (const g of (a.gates || [])) {
      html += `<div class="gate ${g.done ? "done" : "open"}"><div class="gid">${g.id}</div>` +
        `<div><b>${g.label}</b><span>${g.detail}</span></div></div>`;
    }
    html += `</div>`;
    // the ladder text
    html += `<div class="answer"><h3>The honest answer to "when do I start making real money"</h3>` +
      `<p>${v.money_answer || ""}</p>` +
      `<p class="src">Deep layer: Dukascopy XAU/USD spot BID H1 candles (public datafeed, keyless, .bi5 decoded) · 47,266 closed bars · 7,666 closed signals · engine verbatim from the kernel. Friction model from the desk's own cost constants (spread 0.35 $/oz London, slippage 0.08 $/side, commission 7 $/lot RT). R = risk unit (SL distance); every number above is computed, none invented.</p></div>`;
    el.innerHTML = html;
    // curves
    drawEquityCurve($("eqcurve"), [
      { pts: d.portfolio_all_h1.curve, color: "#ef4444", width: 1.2 },
      { pts: sc.curve || [], color: "#d4a637", width: 1.8 },
      { pts: d.portfolio_structure_shift.curve, color: "#5b8bd6", width: 1.2 },
    ]);
    new ResizeObserver(() => drawEquityCurve($("eqcurve"), [
      { pts: d.portfolio_all_h1.curve, color: "#ef4444", width: 1.2 },
      { pts: sc.curve || [], color: "#d4a637", width: 1.8 },
      { pts: d.portfolio_structure_shift.curve, color: "#5b8bd6", width: 1.2 },
    ])).observe($("eqcurve"));
  } catch (e) {
    $("money").innerHTML = `<div class="errorbox">money evidence unavailable: ${e.message}</div>`;
  }
}
function kArr(a) { return a ? " [" + a.join(" + ") + "]" : ""; }

/* ── live track record: the forward journal ────────────── */
const RES_LABEL = { sl: "SL hit", tp3: "TP3 full", tp2: "TP2 leg", tp1: "TP1 leg", timeout: "timeout" };
const resBadge = (r) => `<span class="resb ${r === "sl" ? "bad" : r === "timeout" ? "flat" : "good"}">${RES_LABEL[r] || r}</span>`;
const orgBadge = (o) => `<span class="orgb ${o === "live" ? "live" : "replay"}">${o === "live" ? "LIVE" : "warm-up"}</span>`;

function drawJrCurve(cv2, seriesList) {
  const ok = seriesList.filter(s => s.pts && s.pts.length);
  if (!ok.length) return false;
  drawEquityCurve(cv2, seriesList);
  return true;
}

async function loadJournal() {
  try {
    const [jr, pf] = await Promise.all([jget("/api/journal", 60000), jget("/api/performance", 60000)]);
    if (jr.error && pf.error) throw new Error(jr.error);
    const el = $("journal");
    const live = pf.live || null, all = pf.all || null, g3 = pf.g3, g4 = pf.g4;
    $("jrsub").textContent =
      `booted ${(pf.live_since || "").slice(0, 10)} · ${g3.days.toFixed(1)} day(s) live · ${live ? live.n : 0} live closed · ${(pf.active_now || 0)} active now`;

    let html = `<div class="jrgrid">`;
    const chip = (label, val, cls2, note) =>
      `<div class="jrcard ${cls2 || ""}"><label>${label}</label><b>${val}</b><span>${note}</span></div>`;
    html += chip("live paper days", `${Math.min(g3.days, 99).toFixed(1)}<i>/30</i>`, "",
      `G3 meter — since ${((pf.live_since || "").slice(0, 10))}`);
    html += chip("live closed", live ? live.n : 0, "", `of ${(all ? all.n : 0)} total (warm-up incl.)`);
    html += chip("live win rate", live && live.n ? (live.win_rate * 100).toFixed(0) + "%" : "—", "", `all: ${all && all.n ? (all.win_rate * 100).toFixed(0) + "%" : "—"}`);
    html += chip("live net R", live ? R(live.total_r) : "—", live && live.total_r >= 0 ? "good" : "bad", `mean ${live ? R(live.mean_r) : "—"} · PF ${live && live.pf != null ? live.pf.toFixed(2) : "—"}`);
    html += chip("max DD (all)", all ? R(-all.max_dd_r) : "—", "", `streak ${all ? all.streak : 0} · avg bars ${all ? all.avg_bars : "—"}`);
    html += chip("G4 net expectancy", g4.net_mean_r != null ? R(g4.net_mean_r) + "<i>/trade</i>" : "needs 5+ live", (g4.net_mean_r != null && g4.net_mean_r > 0) ? "good" : "bad", `after ${g4.friction_r}R friction (desk costs)`);
    html += `</div>`;

    // equity curve + gate meters
    html += `<div class="mgrid">` +
      `<div class="mc"><div class="mtitle">Cumulative R — closed journal rows, chronological</div>` +
      `<canvas id="jrcurve" style="width:100%;height:230px"></canvas>` +
      `<div class="leg"><span class="lg"><i style="background:#d4a637"></i>all rows (${(all ? all.n : 0)} · ${R(all ? all.total_r : 0)})</span>` +
      `<span class="lg"><i style="background:#2fbf71"></i>live only (${(live ? live.n : 0)} · ${R(live ? live.total_r : 0)})</span></div></div>` +
      `<div class="mc gatesbox"><div class="mtitle">The two live gates this journal measures</div>` +
      `<div class="gate ${(g3.open ? "open" : "done")}"><div class="gid">G3</div><div><b>30 days live paper</b>` +
      `<span>day ${g3.days.toFixed(1)} of 30 · live net ${R(g3.live_net_r)} · ${g3.live_n} closed — opens when the 30-day live series is net positive after friction</span></div></div>` +
      `<div class="gate ${(g4.open ? "open" : "done")}"><div class="gid">G4</div><div><b>Net expectancy &gt; 0</b>` +
      `<span>live mean ${R(live ? live.mean_r : null)} − friction ${g4.friction_r}R = <b class="${g4.net_mean_r != null ? cls(g4.net_mean_r) : ""}">${g4.net_mean_r != null ? R(g4.net_mean_r) : "—"}</b> per trade</span></div></div>` +
      `<div class="moneyx"><div class="mtitle">Money translation</div>` +
      `<p>1R is one SL distance. Risking 0.5% of a $10k account = <b>$50 per R</b> → live net so far <b>${live ? "$" + Math.round(live.total_r * 50).toLocaleString("en-US") : "—"}</b>.</p>` +
      `<p class="dim">Warm-up rows are replayed context, not live proof. Past R never guarantees future R — that is what the live meter is for.</p></div></div></div>`;

    // actives
    const act = jr.actives || [];
    html += `<div class="mtitle" style="margin-top:14px">Active paper positions — ${act.length}</div>`;
    if (act.length) {
      html += `<div class="siglist">` + act.map(s => {
        const prog = Math.min(100, (s.bars_elapsed || 0) / s.max_bars * 100);
        const hit = (s.tp_hits || []).length ? "TP" + (s.tp_hits || []).join("·TP") : "—";
        return `<div class="sigcard jrcard2"><div class="sig-top">${orgBadge(s.origin)}` +
          `<span class="dirchip ${s.dir}">${s.dir.toUpperCase()}</span><span class="meth">${s.method}</span><span class="tfs">${s.tf}</span>` +
          `<span class="mstat">bars ${s.bars_elapsed || 0}/${s.max_bars}</span></div>` +
          `<div class="why">${s.why || ""}</div>` +
          `<div class="lvls"><div class="k-entry"><label>entry</label><b>${fmt(s.entry, 1)}</b></div>` +
          `<div class="k-sl"><label>SL</label><b>${fmt(s.sl, 1)}</b></div>` +
          `<div class="k-tp"><label>TP1</label><b>${fmt(s.tp1, 1)}</b></div>` +
          `<div class="k-tp"><label>risk</label><b>${fmt(s.risk, 1)}</b></div></div>` +
          `<div class="mstats"><span>MFE <b class="${cls(s.mfe_r)}">${R(s.mfe_r)}</b></span>` +
          `<span>MAE <b class="${cls(-Math.abs(s.mae_r))}">${R(-Math.abs(s.mae_r))}</b></span>` +
          `<span>TPs hit <b>${hit}</b></span><span>bar ${String(s.created_bar || "").slice(0, 16)}</span></div>` +
          `<div class="jprog"><i style="width:${Math.max(3, Math.min(100, prog))}%"></i></div></div>`;
      }).join("") + `</div>`;
    } else {
      html += `<div class="flat"><div class="big">Flat — nothing running.</div><div>All journal positions closed. New ones are recorded the moment a method fires on a closed bar.</div></div>`;
    }

    // closed table
    const closed = (jr.closed || []).slice(-40).reverse();
    html += `<div class="mtitle" style="margin-top:14px">Closed rows — latest ${closed.length} of ${(all ? all.n : 0)}</div>`;
    if (closed.length) {
      html += `<table class="mtable"><thead><tr><th>closed</th><th>method</th><th>dir</th><th>tf</th><th>entry → exit</th><th>result</th><th>TPs</th><th>R</th><th>MFE</th><th>MAE</th><th>bars</th><th>origin</th></tr></thead><tbody>`;
      for (const s of closed) {
        html += `<tr><td>${String(s.exit_time || "").slice(5, 16)}</td><td class="m"><b>${s.method}</b></td>` +
          `<td class="${s.dir === "long" ? "pos" : "neg"}">${s.dir}</td><td>${s.tf}</td>` +
          `<td>${fmt(s.entry, 1)} → ${fmt(s.exit, 1)}</td><td>${resBadge(s.result)}</td>` +
          `<td>${(s.tp_hits || []).join("·") || "—"}</td><td class="${cls(s.r)}"><b>${R(s.r)}</b></td>` +
          `<td>${R(s.mfe_r)}</td><td>${R(-Math.abs(s.mae_r))}</td><td>${s.bars_elapsed}</td>` +
          `<td>${orgBadge(s.origin)}</td></tr>`;
      }
      html += `</tbody></table>`;
    }

    // per-method table
    const pm = Object.entries(pf.per_method || {}).sort((a, b) => (b[1].total_r || 0) - (a[1].total_r || 0));
    if (pm.length) {
      html += `<div class="mtitle" style="margin-top:14px">Journal per-method — warm-up + live</div><table class="mtable">` +
        `<thead><tr><th>method</th><th>tf</th><th>n</th><th>win</th><th>mean R</th><th>total R</th></tr></thead><tbody>`;
      for (const [name, st] of pm) {
        html += `<tr><td class="m"><b>${name}</b></td><td>${st.tf}</td><td>${st.n}</td>` +
          `<td>${(st.win_rate * 100).toFixed(0)}%</td><td class="${cls(st.mean_r)}">${R(st.mean_r)}</td>` +
          `<td class="${cls(st.total_r)}">${R(st.total_r)}</td></tr>`;
      }
      html += `</tbody></table>`;
    }

    // event ticker
    const evs = (jr.events || []).slice(-8).reverse();
    if (evs.length) {
      html += `<div class="ticker">` + evs.map(e =>
        `<span><i class="${e.kind === "open" ? "op" : "cl"}"></i>${String(e.at || "").slice(5, 16)} ${e.method} ${e.dir.toUpperCase()} ${e.tf}` +
        (e.kind === "open" ? " opened" : ` closed ${RES_LABEL[e.result] || e.result} <b class="${cls(e.r)}">${R(e.r)}</b>`) +
        ` ${e.origin === "live" ? "· live" : ""}</span>`).join("") + `</div>`;
    }

    // subscribe
    html += `<div class="subbox"><div class="shead">Every signal, the moment it fires — free during beta</div>` +
      `<div class="srow"><input id="subemail" type="email" placeholder="you@desk.com" autocomplete="email">` +
      `<button id="subbtn" type="button">Join the list</button></div>` +
      `<div class="sresp" id="subresp">One email when the gates open, then the daily digest. Your address is stored in a private dataset — never public, never shared. Paper intelligence; no financial advice.</div></div>`;

    el.innerHTML = html;

    drawJrCurve($("jrcurve"), [
      { pts: pf.curves.all, color: "#d4a637", width: 1.6 },
      { pts: pf.curves.live, color: "#2fbf71", width: 2.0 },
    ]);
    const jc = $("jrcurve");
    if (jc) new ResizeObserver(() => drawJrCurve(jc, [
      { pts: pf.curves.all, color: "#d4a637", width: 1.6 },
      { pts: pf.curves.live, color: "#2fbf71", width: 2.0 },
    ])).observe(jc);

    $("subbtn") && $("subbtn").addEventListener("click", doSubscribe);
    $("subemail") && $("subemail").addEventListener("keydown", (e) => { if (e.key === "Enter") doSubscribe(); });
  } catch (e) {
    $("journal").innerHTML = `<div class="errorbox">journal unavailable: ${e.message}</div>`;
  }
}

async function doSubscribe() {
  const email = $("subemail").value.trim();
  const el = $("subresp");
  if (!email) { el.textContent = "enter an email first"; el.className = "sresp warn"; return; }
  $("subbtn").disabled = true;
  try {
    const r = await fetch("/api/subscribe", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email }) });
    const d = await r.json();
    if (d.ok) {
      el.innerHTML = `You're <b>#${d.position}</b> on the list${d.already ? " (already there — welcome back)" : ""}. One email when the gates open, then the daily digest. Nothing else, ever.`;
      el.className = "sresp ok";
    } else { el.textContent = d.error || "could not save — try again"; el.className = "sresp warn"; }
  } catch (e2) {
    el.textContent = "network error — try again"; el.className = "sresp warn";
  } finally { $("subbtn").disabled = false; }
}

/* header overview */
let lastSpot = null;
async function loadOverview() {
  try {
    const d = await jget("/api/overview");
    const el = $("spot");
    if (d.spot != null) {
      el.textContent = fmt(d.spot);
      el.className = "px";
      if (lastSpot != null && d.spot !== lastSpot) {
        el.classList.add(d.spot > lastSpot ? "up" : "down");
        setTimeout(() => { el.classList.remove("up", "down"); }, 900);
      }
      lastSpot = d.spot;
    }
    $("spotchg").innerHTML = d.day_chg_pct == null ? "" :
      `1d <b class="${cls(d.day_chg_pct)}">${pct(d.day_chg_pct)}</b>`;
    $("session").textContent = d.session || "—";
    $("src").textContent = "src: " + (d.spot_source || "?");
    $("pulse").className = "pulse" + (d.bars && d.bars.h1 > 50 ? "" : " stale");
  } catch (e) { $("spotchg").textContent = "feed down"; $("pulse").className = "pulse stale"; }
}

/* clocks + loops */
setInterval(() => {
  const t = new Date().toISOString();
  $("clock").textContent = t.slice(11, 19) + " UTC";
}, 1000);

loadOverview(); loadCandles(); loadSignals();
setTimeout(loadMethods, 1200);        // after scan so "fired" marks show
setTimeout(() => { loadIndicators(); loadMacro(); loadPrediction(); }, 800);
setTimeout(loadMoney, 1500);
setTimeout(loadJournal, 900);
setInterval(loadOverview, 10000);
setInterval(loadCandles, 60000);
setInterval(loadSignals, 60000);
setInterval(loadJournal, 120000);
setInterval(loadIndicators, 300000);
setInterval(loadMacro, 300000);
setInterval(loadPrediction, 300000);
setInterval(loadMethods, 300000);
