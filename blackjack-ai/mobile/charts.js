/* Gráficos SVG mínimos (sin dependencias) con tooltip al pasar/tocar.
 * Una sola escala Y por gráfico; marcas finas; rejilla recesiva. */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const tip = () => document.getElementById("tooltip");
  function el(name, attrs, parent) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  function showTip(evt, text) {
    const t = tip(); t.textContent = text; t.style.display = "block";
    const x = (evt.touches ? evt.touches[0].clientX : evt.clientX);
    const y = (evt.touches ? evt.touches[0].clientY : evt.clientY);
    t.style.left = Math.min(x + 12, window.innerWidth - t.offsetWidth - 8) + "px";
    t.style.top = (y - t.offsetHeight - 12) + "px";
  }
  function hideTip() { tip().style.display = "none"; }
  function niceTicks(min, max, n) {
    if (min === max) { min -= 1; max += 1; }
    const span = max - min, step0 = span / n;
    const mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= step0);
    const lo = Math.floor(min / step) * step, hi = Math.ceil(max / step) * step;
    const out = []; for (let v = lo; v <= hi + step / 2; v += step) out.push(+v.toFixed(10));
    return out;
  }
  function fmt(v) { return Math.abs(v) >= 1000 ? v.toLocaleString("es-ES", { maximumFractionDigits: 0 }) : (+v.toFixed(4)).toString(); }

  /* Línea con cruz + tooltip. data: [y...], opts: {xLabel, yFmt, baseline} */
  function line(container, data, opts = {}) {
    container.innerHTML = "";
    const W = container.clientWidth || 320, H = opts.height || 200, m = { l: 58, r: 10, t: 10, b: 22 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": opts.label || "gráfico" }, container);
    const ys = data.slice(); if (opts.baseline != null) ys.push(opts.baseline);
    const ticks = niceTicks(Math.min(...ys), Math.max(...ys), 4);
    const y0 = ticks[0], y1 = ticks[ticks.length - 1];
    const X = i => m.l + (W - m.l - m.r) * (data.length > 1 ? i / (data.length - 1) : 0.5);
    const Y = v => m.t + (H - m.t - m.b) * (1 - (v - y0) / (y1 - y0));
    ticks.forEach(t => {
      el("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: "var(--grid)", "stroke-width": 1 }, svg);
      const tx = el("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, svg); tx.textContent = (opts.yFmt || fmt)(t);
    });
    if (opts.baseline != null) el("line", { x1: m.l, x2: W - m.r, y1: Y(opts.baseline), y2: Y(opts.baseline),
      stroke: "var(--text-secondary)", "stroke-dasharray": "4 4", "stroke-width": 1 }, svg);
    const d = data.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join("");
    el("path", { d, fill: "none", stroke: "var(--series-1)", "stroke-width": 2, "stroke-linejoin": "round" }, svg);
    const xl = el("text", { x: W - m.r, y: H - 4, "text-anchor": "end" }, svg); xl.textContent = opts.xLabel || "";
    const cross = el("line", { y1: m.t, y2: H - m.b, stroke: "var(--text-secondary)", "stroke-width": 1, visibility: "hidden" }, svg);
    const dot = el("circle", { r: 4, fill: "var(--series-1)", stroke: "var(--surface-1)", "stroke-width": 2, visibility: "hidden" }, svg);
    const hit = el("rect", { x: m.l, y: 0, width: W - m.l - m.r, height: H, fill: "transparent" }, svg);
    const move = evt => {
      const r = svg.getBoundingClientRect();
      const cx = ((evt.touches ? evt.touches[0].clientX : evt.clientX) - r.left) * (W / r.width);
      const i = Math.max(0, Math.min(data.length - 1, Math.round((cx - m.l) / (W - m.l - m.r) * (data.length - 1))));
      cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("visibility", "visible");
      dot.setAttribute("cx", X(i)); dot.setAttribute("cy", Y(data[i])); dot.setAttribute("visibility", "visible");
      showTip(evt, (opts.tipFmt || ((i, v) => `${i}: ${fmt(v)}`))(i, data[i]));
    };
    hit.addEventListener("mousemove", move); hit.addEventListener("touchmove", move, { passive: true });
    hit.addEventListener("touchstart", move, { passive: true });
    const out = () => { hideTip(); cross.setAttribute("visibility", "hidden"); dot.setAttribute("visibility", "hidden"); };
    hit.addEventListener("mouseleave", out); hit.addEventListener("touchend", out);
  }

  /* Barras verticales divergentes (positivo azul / negativo rojo) con tooltip.
   * items: [{label, value, tip}] */
  function bars(container, items, opts = {}) {
    container.innerHTML = "";
    const W = container.clientWidth || 320, H = opts.height || 190, m = { l: 52, r: 8, t: 10, b: 24 };
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": opts.label || "barras" }, container);
    const vals = items.map(i => i.value).concat([0]);
    const ticks = niceTicks(Math.min(...vals), Math.max(...vals), 4);
    const y0 = ticks[0], y1 = ticks[ticks.length - 1];
    const Y = v => m.t + (H - m.t - m.b) * (1 - (v - y0) / (y1 - y0));
    ticks.forEach(t => {
      el("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: "var(--grid)" }, svg);
      const tx = el("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, svg); tx.textContent = (opts.yFmt || fmt)(t);
    });
    el("line", { x1: m.l, x2: W - m.r, y1: Y(0), y2: Y(0), stroke: "var(--text-secondary)" }, svg);
    const bw = (W - m.l - m.r) / items.length;
    items.forEach((it, k) => {
      const x = m.l + k * bw + 1, w = Math.max(2, bw - 2);   // 2px de separación
      const ya = Y(Math.max(0, it.value)), yb = Y(Math.min(0, it.value));
      const h = Math.max(1, yb - ya);
      const col = it.color || (it.value >= 0 ? "var(--div-pos)" : "var(--div-neg)");
      el("rect", { x, y: ya, width: w, height: h, rx: Math.min(4, w / 2), fill: col }, svg);
      const lb = el("text", { x: x + w / 2, y: H - 6, "text-anchor": "middle" }, svg); lb.textContent = it.label;
      const hit = el("rect", { x: m.l + k * bw, y: 0, width: bw, height: H, fill: "transparent" }, svg);
      const show = e => showTip(e, it.tip || `${it.label}: ${fmt(it.value)}`);
      hit.addEventListener("mousemove", show); hit.addEventListener("touchstart", show, { passive: true });
      hit.addEventListener("mouseleave", hideTip); hit.addEventListener("touchend", hideTip);
    });
  }
  window.Charts = { line, bars };
})();
