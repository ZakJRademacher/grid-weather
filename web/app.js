"use strict";
// The timeline. It only draws what the API hands it; nothing is calculated here
// beyond scales and averages for display.

const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const BASE = 18;
const TINT_FULL = 25; // degrees from 18 at which the shading under the demand line is strongest
const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
const tenth = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const mw = (v) => (Math.abs(v) < 10 ? tenth.format(v) : whole.format(v));
const state = { areas: [], area: null, daily: null, hourly: {}, selected: 0, year: null, week: null, fresh: false };

async function get(path) {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${path} answered ${r.status}`);
  return r.json();
}

function el(name, attrs = {}, parent = null, text = null) {
  const svg = ["svg", "g", "path", "line", "rect", "circle", "text", "defs", "clipPath", "linearGradient", "stop"].includes(name);
  const node = svg ? document.createElementNS(NS, name) : document.createElement(name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (text !== null) node.textContent = text;
  if (parent) parent.appendChild(node);
  return node;
}

function scale(lo, hi, want = 4) {
  if (lo === hi) { lo -= 1; hi += 1; }
  const raw = (hi - lo) / want;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const a = Math.floor(lo / step) * step;
  const b = Math.ceil(hi / step) * step;
  const ticks = [];
  for (let i = 0; a + i * step <= b + step / 1e6; i++) ticks.push(+(a + i * step).toFixed(6));
  return { lo: a, hi: b, ticks };
}

const dayName = (iso, opts) => new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", { timeZone: "UTC", ...opts });

// One panel: a y axis with gridlines, and helpers to place marks. Returns its geometry.
function panel(host, height, values, { xAxis = false, zero = false, include = [] } = {}) {
  host.replaceChildren();
  const width = Math.max(320, host.clientWidth);
  const m = { l: 58, r: 14, t: 8, b: xAxis ? 22 : 6 };
  const svg = el("svg", { viewBox: `0 0 ${width} ${height}`, height }, host);
  const have = values.filter((v) => v !== null);
  const real = have.concat(include);
  const s = have.length ? scale(zero ? 0 : Math.min(...real), Math.max(...real)) : { lo: 0, hi: 1, ticks: [] };
  const y = (v) => m.t + (height - m.t - m.b) * (1 - (v - s.lo) / (s.hi - s.lo));
  for (const t of s.ticks) {
    el("line", { class: "gridline", x1: m.l, x2: width - m.r, y1: y(t), y2: y(t) }, svg);
    el("text", { x: m.l - 8, y: y(t) + 4, "text-anchor": "end" }, svg, Number.isInteger(t) ? whole.format(t) : tenth.format(t));
  }
  return { svg, y, x0: m.l, x1: width - m.r, top: m.t, bottom: height - m.b, height, empty: !have.length };
}

function linePath(values, x, y) {
  let d = "", pen = false;
  values.forEach((v, i) => {
    if (v === null) { pen = false; return; }
    d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true;
  });
  return d;
}

// The shape under a line, one closed piece for each unbroken run of values.
function areaPath(values, x, y, bottom) {
  let d = "", from = -1;
  const close = (to) => { d += `L${x(to).toFixed(1)},${bottom}L${x(from).toFixed(1)},${bottom}Z`; from = -1; };
  values.forEach((v, i) => {
    if (v === null) { if (from >= 0) close(i - 1); return; }
    d += `${from < 0 ? "M" : "L"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    if (from < 0) from = i;
  });
  if (from >= 0) close(values.length - 1);
  return d;
}

// Shade under the demand line by temperature: blue when colder than 18, red when warmer,
// stronger the further from 18. The same strength scale is used for every operator.
function tint(p, id, values, temps, x, step) {
  const defs = el("defs", {}, p.svg);
  el("path", { d: areaPath(values, x, p.y, p.bottom) }, el("clipPath", { id }, defs));
  const fade = el("linearGradient", { id: `${id}-fade`, x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
  el("stop", { offset: 0, class: "fade-top" }, fade);
  el("stop", { offset: 1, class: "fade-bottom" }, fade);
  const g = el("g", { class: "tint", "clip-path": `url(#${id})` }, p.svg);
  temps.forEach((t, i) => {
    if (t === null || values[i] === null) return;
    const away = Math.abs(t - BASE);
    if (away < 0.05) return;
    el("rect", { class: t < BASE ? "bar-cold" : "bar-heat", x: x(i) - step / 2, y: p.top, width: step + 0.5, height: p.bottom - p.top,
      opacity: (0.16 + 0.56 * Math.min(1, away / TINT_FULL)).toFixed(3) }, g);
  });
  el("rect", { x: p.x0, y: p.top, width: p.x1 - p.x0, height: p.bottom - p.top, fill: `url(#${id}-fade)` }, g);
}

function noData(p, message) {
  el("text", { x: (p.x0 + p.x1) / 2, y: (p.top + p.bottom) / 2, "text-anchor": "middle" }, p.svg, message);
}

function drawYear() {
  const d = state.daily, n = d.days.length;
  const a = panel($("demand"), 230, d.demand_mw);
  const b = panel($("temp"), 150, d.temperature_c, { xAxis: true, include: [BASE] });
  const step = (a.x1 - a.x0) / n;
  const x = (i) => a.x0 + (i + 0.5) * step;

  for (const p of [a, b]) {
    p.band = el("rect", { class: "band", y: p.top, height: p.bottom - p.top, width: Math.max(step, 3) }, p.svg);
  }
  tint(a, "under-year", d.demand_mw, d.temperature_c, x, step);
  const line = el("path", { class: "line", d: linePath(d.demand_mw, x, a.y), pathLength: 1 }, a.svg);
  if (state.fresh) {
    state.fresh = false;
    line.classList.add("draw");
    line.addEventListener("animationend", () => line.classList.remove("draw"));
  }
  d.used_in_analysis.forEach((used, i) => {
    if (!used) el("rect", { class: "unused", x: x(i) - step / 2, y: a.bottom - 3, width: Math.max(step, 1), height: 3 }, a.svg);
  });
  if (a.empty) noData(a, "No demand was reported");

  const base = b.y(BASE);
  d.temperature_c.forEach((t, i) => {
    if (t === null) return;
    const top = Math.min(b.y(t), base), h = Math.max(Math.abs(b.y(t) - base), 0.5);
    el("rect", { class: t < BASE ? "bar-cold" : "bar-heat", x: x(i) - Math.max(step - 0.6, 1) / 2, y: top, width: Math.max(step - 0.6, 1), height: h }, b.svg);
  });
  if (b.empty) noData(b, "No weather station close enough to measure temperature");
  else el("line", { class: "refline", x1: b.x0, x2: b.x1, y1: base, y2: base }, b.svg);
  d.days.forEach((day, i) => {
    if (!day.endsWith("-01")) return;
    el("line", { class: "axisline", x1: x(i) - step / 2, x2: x(i) - step / 2, y1: b.bottom, y2: b.bottom + 4 }, b.svg);
    el("text", { x: x(i) - step / 2 + 4, y: b.bottom + 16 }, b.svg, dayName(day, { month: "short" }));
  });

  for (const p of [a, b]) p.cross = el("line", { class: "cross", y1: p.top, y2: p.bottom, visibility: "hidden" }, p.svg);
  a.dot = el("circle", { class: "dot", r: 4, visibility: "hidden" }, a.svg);
  state.year = { a, b, x, step, n };
  placeBand();

  const name = state.area.name, span = period();
  $("demand").setAttribute("aria-label", `Line chart of daily average demand for ${name} through ${span}. The figures are in the table below.`);
  $("temp").setAttribute("aria-label", `Bar chart of daily average temperature for ${name} through ${span}, drawn up or down from 18 degrees.`);
}

function placeBand() {
  const { a, b, x, step } = state.year;
  for (const p of [a, b]) p.band.setAttribute("x", x(state.selected) - Math.max(step, 3) / 2);
}

function indexAt(event, geometry, count) {
  const box = geometry.svg.getBoundingClientRect();
  const px = (event.clientX - box.left) * (geometry.svg.viewBox.baseVal.width / box.width);
  return Math.min(count - 1, Math.max(0, Math.floor(((px - geometry.x0) / (geometry.x1 - geometry.x0)) * count)));
}

function tip(lines, clientX, clientY) {
  const box = $("tip");
  box.replaceChildren();
  lines.forEach((line, i) => el(i ? "div" : "strong", {}, box, line));
  box.hidden = false;
  const w = box.offsetWidth, h = box.offsetHeight;
  box.style.left = `${Math.min(window.innerWidth - w - 8, Math.max(8, clientX + 14))}px`;
  box.style.top = `${Math.max(8, clientY - h - 12)}px`;
}

function dayLines(i) {
  const d = state.daily, t = d.temperature_c[i], v = d.demand_mw[i];
  const lines = [dayName(d.days[i], { weekday: "short", day: "numeric", month: "short", year: "numeric" })];
  lines.push(v === null ? "Demand: not enough hours reported" : `Demand ${whole.format(v)} MW`);
  if (t === null) lines.push("Temperature: none measured");
  else lines.push(`Temperature ${tenth.format(t)} °C, ${tenth.format(Math.abs(t - BASE))}° ${t < BASE ? "colder" : "warmer"} than 18`);
  if (!d.used_in_analysis[i]) lines.push("Left out of the fit");
  return lines;
}

function showDay(i, clientX, clientY) {
  const { a, b, x } = state.year, v = state.daily.demand_mw[i];
  for (const p of [a, b]) {
    p.cross.setAttribute("x1", x(i)); p.cross.setAttribute("x2", x(i)); p.cross.setAttribute("visibility", "visible");
  }
  if (v === null) a.dot.setAttribute("visibility", "hidden");
  else { a.dot.setAttribute("cx", x(i)); a.dot.setAttribute("cy", a.y(v)); a.dot.setAttribute("visibility", "visible"); }
  tip(dayLines(i), clientX, clientY);
}

function hideHover() {
  $("tip").hidden = true;
  if (!state.year) return;
  for (const p of [state.year.a, state.year.b]) p.cross.setAttribute("visibility", "hidden");
  state.year.a.dot.setAttribute("visibility", "hidden");
  if (state.week) for (const p of state.week.panels) p.cross.setAttribute("visibility", "hidden");
}

async function select(i) {
  state.selected = i;
  placeBand();
  const id = state.area.id;
  if (!state.hourly[id]) state.hourly[id] = await get(`api/areas/${id}/hourly.json`);
  if (state.area.id === id) drawWeek();
}

function drawWeek() {
  const h = state.hourly[state.area.id], day = state.daily.days[state.selected];
  const first = Date.parse(h.start + ":00:00Z");
  const dayStart = (Date.parse(day + "T00:00:00Z") - first) / 3600e3 + state.daily.day_starts_utc_hour;
  const from = Math.max(0, dayStart - 72), to = Math.min(h.hours, dayStart + 96), n = to - from;
  const demand = h.demand_mwh.slice(from, to), temp = h.temperature_c.slice(from, to);
  $("week-title").textContent = `The week around ${dayName(day, { weekday: "long", day: "numeric", month: "long" })}, hour by hour: demand (MWh), then temperature (°C)`;
  const a = panel($("week-demand"), 150, demand);
  const b = panel($("week-temp"), 120, temp, { xAxis: true, include: [BASE] });
  const step = (a.x1 - a.x0) / n;
  const x = (i) => a.x0 + (i + 0.5) * step;
  for (const p of [a, b]) {
    el("rect", { class: "band", x: x(dayStart - from) - step / 2, y: p.top, width: step * 24, height: p.bottom - p.top }, p.svg);
  }
  tint(a, "under-week", demand, temp, x, step);
  el("path", { class: "line thin", d: linePath(demand, x, a.y) }, a.svg);
  if (b.empty) noData(b, "No temperature for these hours");
  else el("line", { class: "refline", x1: b.x0, x2: b.x1, y1: b.y(BASE), y2: b.y(BASE) }, b.svg);
  el("path", { class: "line thin", d: linePath(temp, x, b.y) }, b.svg);
  for (let i = 0; i < n; i++) {
    const when = new Date(first + (from + i) * 3600e3);
    if (when.getUTCHours() !== 0) continue;
    el("line", { class: "axisline", x1: x(i) - step / 2, x2: x(i) - step / 2, y1: b.bottom, y2: b.bottom + 4 }, b.svg);
    el("text", { x: x(i) - step / 2 + 4, y: b.bottom + 16 }, b.svg,
      when.toLocaleDateString("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric" }));
  }
  for (const p of [a, b]) p.cross = el("line", { class: "cross", y1: p.top, y2: p.bottom, visibility: "hidden" }, p.svg);
  state.week = { panels: [a, b], x, n, from, first, h };
  $("week-demand").setAttribute("aria-label", `Line chart of hourly demand for the week around ${day}.`);
  $("week-temp").setAttribute("aria-label", `Line chart of hourly temperature for the week around ${day}.`);
}

function showHour(event) {
  const w = state.week;
  if (!w) return;
  const i = indexAt(event, w.panels[0], w.n), k = w.from + i, h = w.h;
  for (const p of w.panels) {
    p.cross.setAttribute("x1", w.x(i)); p.cross.setAttribute("x2", w.x(i)); p.cross.setAttribute("visibility", "visible");
  }
  const when = new Date(w.first + k * 3600e3);
  const lines = [when.toLocaleString("en-GB", { timeZone: "UTC", weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) + " UTC"];
  const dStatus = h.legend.demand_status[h.demand_status[k]], tStatus = h.legend.temperature_status[h.temperature_status[k]];
  lines.push(h.demand_mwh[k] === null ? `Demand: ${dStatus}` : `Demand ${whole.format(h.demand_mwh[k])} MWh in the hour to then`);
  lines.push(h.temperature_c[k] === null ? "Temperature: none measured" : `Temperature ${tenth.format(h.temperature_c[k])} °C`);
  if (tStatus === "partial") lines.push("Some of this operator's stations did not report");
  tip(lines, event.clientX, event.clientY);
}

// The year, or years, the days on screen cover: taken from the data, never written in.
function period() {
  const days = state.daily.days, first = days[0].slice(0, 4), last = days[days.length - 1].slice(0, 4);
  return first === last ? first : `${first} to ${last}`;
}

function describe() {
  const a = state.area;
  $("name").textContent = `${a.name} (${a.id}), ${period()}`;
  document.title = `Grid Weather: electricity demand against temperature, ${period()}`;
  const sentence = $("sentence"), detail = $("detail");
  sentence.replaceChildren();
  detail.replaceChildren();
  if (a.status !== "measured") {
    sentence.append(`Not measured: ${a.reason}. Its demand, and whatever temperature there is, are still drawn below.`);
    return;
  }
  const say = (r, kind, lead, verb) => {
    if (r.status === "not_measured") { sentence.append(`There were too few ${kind} days to measure a response to ${kind === "cold" ? "cold" : "heat"}. `); return; }
    if (r.status === "not_distinguishable") { sentence.append(`The response to ${kind === "cold" ? "cold" : "heat"} could not be told apart from chance. `); return; }
    sentence.append(lead);
    el("span", { class: `key ${kind === "cold" ? "cold" : "heat"}` }, sentence);
    el("b", {}, sentence, `${mw(r.mw_per_degree)} MW`);
    sentence.append(verb);
    const box = el("div", { class: `card ${kind === "cold" ? "cold" : "heat"}` }, detail);
    el("p", { class: "card-label" }, box, kind === "cold" ? "Colder days" : "Warmer days");
    const figure = el("p", { class: "card-figure" }, box);
    el("b", {}, figure, `${r.pct_of_median_per_degree.toFixed(2)}%`);
    figure.append("of typical demand for each degree");
    const out = r.leave_one_month_out;
    if (out && top > 0) {
      const at = (v) => `${(100 * Math.min(1, Math.max(0, v / top))).toFixed(1)}%`;
      const bar = el("div", { class: "range", role: "img",
        "aria-label": `${mw(r.mw_per_degree)} megawatts per degree, between ${mw(out[0])} and ${mw(out[1])} when any one month is left out` }, box);
      el("div", { class: "range-span", style: `left:${at(out[0])};width:calc(${at(out[1])} - ${at(out[0])})` }, bar);
      el("div", { class: "range-point", style: `left:${at(r.mw_per_degree)}` }, bar);
    }
    el("p", { class: "card-note" }, box, stability(r));
  };
  // Both cards' range bars share one scale from zero, so the two responses can be compared by eye.
  const top = 1.08 * Math.max(0, ...[a.heating, a.cooling].filter((r) => r.status === "measured")
    .flatMap((r) => [r.mw_per_degree, ...(r.leave_one_month_out || [])]));
  const stability = (r) => {
    const out = r.leave_one_month_out;
    if (!out) return "It could not be refitted with any one month left out.";
    const failed = r.refits_not_possible ? ` In ${r.refits_not_possible} of those refits there was too little such weather left to measure it.` : "";
    return `Between ${mw(out[0])} and ${mw(out[1])} MW when any one month is left out.${failed}`;
  };
  say(a.heating, "cold", "Each degree a day ran colder than 18 °C added ", " to average demand. ");
  say(a.cooling, "hot", "Each degree warmer added ", ".");
}

function notes() {
  const a = state.area, list = $("notes");
  list.replaceChildren();
  const add = (text) => el("li", {}, list, text);
  const checks = $("checks");
  checks.replaceChildren();
  const check = (title) => { const box = el("div", { class: "check" }, checks); el("h3", {}, box, title); return box; };
  const fit = check("Days in the fit");
  el("b", {}, el("p", { class: "big" }, fit), String(a.days)).after(`of ${state.daily.days.length}`);
  el("p", {}, fit, "Grey marks along the bottom of the demand chart are the days left out.");
  const why = { demand_not_observed: "demand not reported", demand_not_positive: "demand zero or negative",
    demand_out_of_range: "demand far outside the usual range", temperature_missing: "no temperature",
    temperature_weak: "too few stations reporting" };
  const left = Object.entries(a.hours.excluded).filter(([, n]) => n > 0).map(([k, n]) => `${whole.format(n)} with ${why[k]}`);
  add(left.length ? `Hours left out, of ${whole.format(a.hours.hours)}: ${left.join("; ")}.` : "No hours were left out.");
  if (a.status === "measured") {
    const h = a.holdout, s = a.sensitivity;
    const held = check("Tested on days held back");
    const rows = el("div", { class: "miss" }, held), most = Math.max(h.mae_model, h.mae_calendar);
    [["With weather", h.mae_model, "ours"], ["Calendar alone", h.mae_calendar, ""]].forEach(([label, v, cls]) => {
      el("span", {}, rows, label);
      el("i", { class: cls, style: `width:${(100 * v / most).toFixed(1)}%` }, rows);
      el("span", {}, rows, `${mw(v)} MW`);
    });
    el("p", {}, held, "Average miss when predicting the 15th to 21st of each month, which the fit never saw.");
    const moved = check("If the starting temperature moves");
    const table = el("table", {}, moved), headRow = el("tr", {}, table);
    ["Counted from", "Cold", "Heat"].forEach((t) => el("th", { scope: "col" }, headRow, t));
    const cell = (v) => (v === null || v === undefined ? "none" : mw(v));
    const measured = (r) => (r.status === "not_measured" ? null : r.mw_per_degree);
    [["16 °C", s.base_16c.heating, s.base_16c.cooling, ""], ["18 °C", measured(a.heating), measured(a.cooling), "ours"],
      ["20 °C", s.base_20c.heating, s.base_20c.cooling, ""]].forEach(([label, cold, heat, cls]) => {
      const row = el("tr", { class: cls }, table);
      [label, cell(cold), cell(heat)].forEach((t) => el("td", {}, row, t));
    });
    el("p", {}, moved, "MW for each degree. The choice of 18 °C matters, so the neighbours are shown.");
  }
  add("One year of history, with temperature from up to five cities per operator. These are associations, not forecasts.");

  const d = state.daily, table = $("table");
  table.replaceChildren();
  const head = el("tr", {}, el("thead", {}, table));
  ["Day", "Demand (MW)", "Temperature (°C)", "In the fit"].forEach((t) => el("th", {}, head, t));
  const body = el("tbody", {}, table);
  d.days.forEach((day, i) => {
    const row = el("tr", {}, body);
    el("td", {}, row, day);
    el("td", {}, row, d.demand_mw[i] === null ? "" : whole.format(d.demand_mw[i]));
    el("td", {}, row, d.temperature_c[i] === null ? "" : tenth.format(d.temperature_c[i]));
    el("td", {}, row, d.used_in_analysis[i] ? "yes" : "no");
  });
}

async function show(id) {
  state.area = state.areas.find((a) => a.id === id) || state.areas[0];
  $("area").value = state.area.id;
  history.replaceState(null, "", `#${state.area.id}`);
  const daily = await get(`api/areas/${state.area.id}/daily.json`);
  if (daily.id !== state.area.id) return;
  if (!daily.days.length) throw new Error("This period has no full day to draw");
  state.daily = daily;
  state.week = null;
  state.fresh = true;
  describe();
  drawYear();
  notes();
  const peak = daily.demand_mw.reduce((best, v, i) => (v !== null && (best < 0 || v > daily.demand_mw[best]) ? i : best), -1);
  await select(Math.max(0, peak));
}

async function start() {
  state.areas = (await get("api/areas.json")).sort((a, b) => a.name.localeCompare(b.name));
  const pick = $("area");
  for (const a of state.areas) el("option", { value: a.id }, pick, `${a.name} (${a.id})`);
  pick.addEventListener("change", () => show(pick.value));
  const stepArea = (by) => {
    const i = state.areas.indexOf(state.area), n = state.areas.length;
    show(state.areas[(i + by + n) % n].id);
  };
  $("prev").addEventListener("click", () => stepArea(-1));
  $("next").addEventListener("click", () => stepArea(1));
  window.addEventListener("hashchange", () => {
    const id = decodeURIComponent(location.hash.slice(1));
    if (id !== state.area.id && state.areas.some((a) => a.id === id)) show(id);
  });

  for (const id of ["demand", "temp"]) {
    const host = $(id);
    host.addEventListener("pointermove", (e) => showDay(indexAt(e, state.year.a, state.year.n), e.clientX, e.clientY));
    host.addEventListener("pointerleave", hideHover);
    host.addEventListener("click", (e) => select(indexAt(e, state.year.a, state.year.n)));
  }
  $("demand").addEventListener("keydown", (e) => {
    const move = { ArrowLeft: -1, ArrowRight: 1, PageUp: -30, PageDown: 30 }[e.key];
    if (!move) return;
    e.preventDefault();
    const i = Math.min(state.year.n - 1, Math.max(0, state.selected + move));
    select(i);
    const box = state.year.a.svg.getBoundingClientRect();
    showDay(i, box.left + (state.year.x(i) / state.year.a.svg.viewBox.baseVal.width) * box.width, box.top + 40);
  });
  $("demand").addEventListener("blur", hideHover);
  for (const id of ["week-demand", "week-temp"]) {
    $(id).addEventListener("pointermove", showHour);
    $(id).addEventListener("pointerleave", hideHover);
  }
  let queued = false;
  new ResizeObserver(() => {
    if (queued || !state.daily) return;
    queued = true;
    requestAnimationFrame(() => { queued = false; drawYear(); if (state.hourly[state.area.id]) drawWeek(); });
  }).observe($("demand"));

  const wanted = decodeURIComponent(location.hash.slice(1));
  await show(state.areas.some((a) => a.id === wanted) ? wanted : (state.areas.some((a) => a.id === "PJM") ? "PJM" : state.areas[0].id));
}

start().catch((err) => {
  $("name").textContent = "The data could not be loaded";
  $("sentence").textContent = `${err.message}. Start the server with: uv run python -m grid_weather.serve`;
});
