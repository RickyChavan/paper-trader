// Tiny canvas charts: line, bars, candles, sparkline, heat table. No libraries, works offline.
(function (root) {
  const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  function setup(canvas, h) {
    const dpr = window.devicePixelRatio || 1, w = canvas.clientWidth || 600;
    canvas.style.height = h + "px"; canvas.width = w * dpr; canvas.height = h * dpr;
    const g = canvas.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    g.font = "11px system-ui, sans-serif"; return { g, w, h };
  }
  const fmt = (v) => Math.abs(v) >= 1e3 ? (v / 1e3).toFixed(Math.abs(v) >= 1e5 ? 1 : 1) + "k" : (+v).toFixed(Math.abs(v) < 10 ? 2 : 0);
  function axes(g, w, h, m, y0, y1, yfmt, xl) {
    g.strokeStyle = css("--line"); g.fillStyle = css("--muted"); g.lineWidth = 1; g.textAlign = "right";
    for (let i = 0; i <= 4; i++) { const y = m.t + (h - m.t - m.b) * i / 4; g.beginPath(); g.moveTo(m.l, y); g.lineTo(w - m.r, y); g.stroke(); g.fillText((yfmt || fmt)(y1 - (y1 - y0) * i / 4), m.l - 4, y + 4); }
    g.textAlign = "center"; (xl || []).forEach((l) => g.fillText(l.text, l.x, h - 4));
  }
  function line(canvas, series, o = {}) {
    const { g, w, h } = setup(canvas, o.height || 220), m = { l: 52, r: 10, t: 8, b: 20 };
    const all = series.flatMap((s) => s.pts); if (!all.length) { g.fillStyle = css("--muted"); g.fillText("no data", 20, 30); return; }
    let x0 = Math.min(...all.map((p) => p[0])), x1 = Math.max(...all.map((p) => p[0])), y0 = Math.min(...all.map((p) => p[1])), y1 = Math.max(...all.map((p) => p[1]));
    if (o.base !== undefined) { y0 = Math.min(y0, o.base); y1 = Math.max(y1, o.base); } if (y0 === y1) { y0 -= 1; y1 += 1; } if (x0 === x1) x1 += 1;
    const X = (x) => m.l + (x - x0) / (x1 - x0) * (w - m.l - m.r), Y = (y) => m.t + (y1 - y) / (y1 - y0) * (h - m.t - m.b);
    const xl = o.xlabels ? o.xlabels(x0, x1).map((t) => ({ x: X(t.x), text: t.text })) : [];
    axes(g, w, h, m, y0, y1, o.yfmt, xl);
    if (o.base !== undefined) { g.strokeStyle = css("--muted"); g.setLineDash([4, 4]); g.beginPath(); g.moveTo(m.l, Y(o.base)); g.lineTo(w - m.r, Y(o.base)); g.stroke(); g.setLineDash([]); }
    series.forEach((s, i) => { g.strokeStyle = s.color || css(i ? "--chart2" : "--chart1"); g.lineWidth = 1.8; g.beginPath(); s.pts.forEach((p, k) => (k ? g.lineTo(X(p[0]), Y(p[1])) : g.moveTo(X(p[0]), Y(p[1])))); g.stroke(); });
  }
  function bars(canvas, labels, values, o = {}) {
    const { g, w, h } = setup(canvas, o.height || 200), m = { l: 52, r: 10, t: 8, b: 20 };
    const y0 = Math.min(0, ...values), y1 = Math.max(0, ...values) || 1, n = values.length, bw = (w - m.l - m.r) / n;
    const Y = (y) => m.t + (y1 - y) / (y1 - y0 || 1) * (h - m.t - m.b);
    axes(g, w, h, m, y0, y1, o.yfmt, labels.map((t, i) => ({ x: m.l + bw * (i + 0.5), text: t })));
    values.forEach((v, i) => { g.fillStyle = i === o.sel ? css("--accent") : v >= 0 ? css("--chart1") : css("--bad"); const y = Y(v), z = Y(0); g.fillRect(m.l + bw * i + bw * 0.15, Math.min(y, z), bw * 0.7, Math.abs(z - y) || 1); });
  }
  function candles(canvas, rows, o = {}) { // rows: [t,o,h,l,c,v]
    const { g, w, h } = setup(canvas, o.height || 360), m = { l: 56, r: 10, t: 8, b: 20 }, n = rows.length;
    if (!n) { g.fillStyle = css("--muted"); g.fillText("no data", 20, 30); return; }
    const y0 = Math.min(...rows.map((r) => r[3])), y1 = Math.max(...rows.map((r) => r[2])), bw = (w - m.l - m.r) / n;
    const Y = (y) => m.t + (y1 - y) / (y1 - y0 || 1) * (h - m.t - m.b - 40), X = (i) => m.l + bw * (i + 0.5);
    axes(g, w, h, { l: m.l, r: m.r, t: m.t, b: m.b + 40 }, y0, y1, (v) => v.toFixed(0), [0, Math.floor(n / 2), n - 1].map((i) => ({ x: X(i), text: (o.tlabel || String)(rows[i][0]) })));
    const vmax = Math.max(...rows.map((r) => r[5])) || 1;
    rows.forEach((r, i) => {
      const up = r[4] >= r[1]; g.strokeStyle = g.fillStyle = up ? css("--good") : css("--bad");
      g.beginPath(); g.moveTo(X(i), Y(r[2])); g.lineTo(X(i), Y(r[3])); g.stroke();
      g.fillRect(X(i) - Math.max(bw * 0.35, 0.5), Math.min(Y(r[1]), Y(r[4])), Math.max(bw * 0.7, 1), Math.abs(Y(r[1]) - Y(r[4])) || 1);
      g.globalAlpha = 0.35; g.fillRect(X(i) - Math.max(bw * 0.35, 0.5), h - m.b - r[5] / vmax * 34, Math.max(bw * 0.7, 1), r[5] / vmax * 34); g.globalAlpha = 1;
    });
    (o.marks || []).forEach((mk) => { const i = mk.i; if (i < 0 || i >= n) return; g.fillStyle = mk.color; g.beginPath();
      const x = X(i), y = mk.long ? Y(rows[i][3]) + 10 : Y(rows[i][2]) - 10, d = mk.long ? -1 : 1; g.moveTo(x, y); g.lineTo(x - 5, y + 9 * d); g.lineTo(x + 5, y + 9 * d); g.fill(); });
  }
  function spark(canvas, pts) {
    const { g, w, h } = setup(canvas, 34); if (pts.length < 2) return;
    const ys = pts.map((p) => p[1]), y0 = Math.min(...ys), y1 = Math.max(...ys);
    g.strokeStyle = ys[ys.length - 1] >= ys[0] ? css("--good") : css("--bad"); g.lineWidth = 1.4; g.beginPath();
    pts.forEach((p, i) => { const x = 2 + i / (pts.length - 1) * (w - 4), y = 3 + (y1 - p[1]) / (y1 - y0 || 1) * (h - 6); i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke();
  }
  function heat(host, rowLabels, colLabels, cells, o = {}) { // cells[r][c] = {text, color}
    const t = document.createElement("table"); t.className = "heat";
    const head = t.insertRow(); head.insertCell().textContent = o.corner || ""; colLabels.forEach((c) => { const th = document.createElement("th"); th.textContent = c; head.append(th); });
    rowLabels.forEach((rl, r) => { const tr = t.insertRow(); const th = document.createElement("th"); th.textContent = rl; tr.append(th);
      colLabels.forEach((c, k) => { const td = tr.insertCell(), cell = cells[r][k]; td.textContent = cell.text; td.style.background = cell.color; td.style.color = cell.dark ? "#fff" : "#111";
        if (o.sel && o.sel[0] === r && o.sel[1] === k) td.className = "sel"; td.onclick = () => o.onpick && o.onpick(r, k); }); });
    host.replaceChildren(t);
  }
  root.PTCharts = { line, bars, candles, spark, heat, fmt };
})(window);
