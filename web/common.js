// Shared paper-trading dashboard. Each page calls PTUI.page({ mode: "trades" | "risk" | "daily" }).
(function (root) {
  const { simulate } = PTSim, C = PTCharts;
  const $ = (id) => document.getElementById(id);
  const inr = (x, d = 0) => (x < 0 ? "-" : "") + "₹" + Math.abs(x).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
  const cls = (x) => (x > 0 ? "good" : x < 0 ? "bad" : "");
  const stamp = (t) => new Date((t + 19800) * 1000).toISOString().slice(0, 16).replace("T", " ");
  const el = (tag, attrs = {}, ...kids) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(attrs)) { if (v === false || v == null) continue; k.startsWith("on") ? (e[k] = v) : e.setAttribute(k, v === true ? "" : v); } e.append(...kids.flat().map((x) => (x instanceof Node ? x : document.createTextNode(String(x))))); return e; };

  const NAV = [["index.html", "Home"], ["daily-trades.html", "A. Daily trades"], ["risk-per-trade.html", "B. Risk per trade"], ["daily-risk.html", "C. Daily risk (CPR)"], ["stocks.html", "Nifty 50 charts"]];
  function nav(active) { return el("nav", {}, el("h1", { style: "margin-right:10px" }, "Nifty 50 paper trader"), NAV.map(([h, t]) => el("a", { href: h, class: h === active ? "on" : "" }, t))); }

  function slider(id, label, min, max, step, value, fmt, onchange) {
    const out = el("b", {}, fmt(value)), inp = el("input", { type: "range", id, min, max, step, value });
    inp.oninput = () => { out.textContent = fmt(+inp.value); onchange(+inp.value); };
    return { box: el("label", {}, label + ": ", out, inp), set: (v) => { inp.value = v; out.textContent = fmt(v); } };
  }

  function page(opts) {
    if (!root.PT) { document.body.append(nav(opts.file), el("div", { class: "banner" }, "No data yet. In the paper-trader folder run: python3 ptrade.py update && python3 ptrade.py export")); return; }
    const state = Object.assign({ strategy: "hpt", equity0: 100000, risk_pct: 1, slots: 5, max_trades_per_day: 3, max_daily_loss_pct: 3, slip_bps: 5, max_position_x: 1, daily_risk_pct: 3 }, opts.defaults || {});
    const body = document.body; body.replaceChildren(nav(opts.file));
    body.append(el("p", { class: "muted", style: "margin:0 0 12px" }, opts.blurb));
    const banner = el("div", { class: "banner", style: "display:none" }), controls = el("div", { class: "card" }), kpis = el("div", { class: "grid", style: "margin-bottom:12px" });
    const eqCard = el("div", { class: "card" }, el("h2", {}, "Equity curve (net of slippage and Zerodha charges)"), el("canvas", { id: "eq" }));
    const extra = el("div", { class: "card" }), tableCard = el("div", { class: "card" });
    body.append(banner, controls, kpis, eqCard, extra, tableCard,
      el("p", { class: "muted", style: "font-size:12px" }, "Paper results on stored Yahoo bars (last ~60 sessions, 15-minute). Fills at the next bar's open plus slippage; charges follow Zerodha's equity intraday schedule. Not financial advice."));

    const sel = el("select", {}, el("option", { value: "hpt" }, "HPT (thesis, trend following)"), el("option", { value: "pivot" }, "Pivot (thesis, net negative)"));
    sel.onchange = () => { state.strategy = sel.value; run(); };
    const eq0 = el("input", { type: "number", min: 10000, step: 10000, value: state.equity0 }); eq0.onchange = () => { state.equity0 = Math.max(10000, +eq0.value || 100000); run(); };
    const sSlip = slider("slip", "Slippage per side", 0, 20, 0.5, state.slip_bps, (v) => v.toFixed(1) + " bps", (v) => { state.slip_bps = v; run(); });
    const sLev = slider("lev", "Max position (x equity)", 1, 5, 0.5, state.max_position_x, (v) => v.toFixed(1) + "x", (v) => { state.max_position_x = v; run(); });
    const sSlots = slider("slots", "Max open positions", 1, 20, 1, state.slots, (v) => String(v), (v) => { state.slots = v; run(); });
    const sTrades = slider("trades", "Max trades per day", 1, 10, 1, state.max_trades_per_day, (v) => String(v), (v) => { state.max_trades_per_day = v; run(); });
    const sRisk = slider("risk", "Risk per trade", 0.1, 5, 0.1, state.risk_pct, (v) => v.toFixed(1) + "% of equity", (v) => { state.risk_pct = v; run(); });
    const sDay = slider("day", "Total risk per day", 0.5, 10, 0.5, state.daily_risk_pct, (v) => v.toFixed(1) + "% of equity", (v) => { state.daily_risk_pct = v; run(); });
    const primary = { trades: [sTrades, sRisk], risk: [sRisk, sTrades], daily: [sDay, sRisk, sSlots] }[opts.mode];
    const first = el("div", { style: "grid-column:1/-1;display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));padding-bottom:10px;border-bottom:1px solid var(--line)" }, primary.map((s) => s.box));
    const derived = el("div", { class: "muted", style: "grid-column:1/-1" });
    const rest = [el("label", {}, "Strategy", sel), el("label", {}, "Starting capital (₹)", eq0), sSlip.box, sLev.box];
    if (opts.mode !== "daily") rest.push(sSlots.box);
    controls.className = "card grid"; controls.append(first, derived, ...rest);

    function cfg() {
      const c = Object.assign({}, state);
      if (opts.mode === "daily") { c.max_trades_per_day = Math.max(1, Math.floor(state.daily_risk_pct / state.risk_pct + 1e-9)); c.max_daily_loss_pct = state.daily_risk_pct; }
      return c;
    }
    const cands = () => root.PT.cands[state.strategy] || [];

    function run() {
      const c = cfg(), res = simulate(cands(), c), s = res.summary;
      banner.style.display = state.strategy === "pivot" ? "" : "none";
      banner.textContent = "Pivot lost money after costs in the thesis, and the same shows up here. Shown for comparison, not as a recommendation.";
      derived.textContent = opts.mode === "daily"
        ? `Total risk per day ${state.daily_risk_pct.toFixed(1)}% with ${state.risk_pct.toFixed(1)}% per trade allows ${c.max_trades_per_day} full-risk trade(s) a day, and new trades stop once the day's loss reaches ${state.daily_risk_pct.toFixed(1)}%.`
        : `Daily loss stop ${c.max_daily_loss_pct}% of equity. ${cands().length} candidate signals in the data, ${s.n} taken, ${s.skipped} skipped by your limits.`;
      const tile = (l, v, k) => el("div", { class: "kpi" }, el("small", {}, l), el("b", { class: k || "" }, v));
      kpis.replaceChildren(tile("Net P&L", inr(s.net), cls(s.net)), tile("Return", s.return_pct.toFixed(2) + "%", cls(s.return_pct)), tile("Trades taken", `${s.n} (${s.skipped} skipped)`),
        tile("Slippage", inr(s.slippage, 0)), tile("Zerodha charges", inr(s.charges, 0)), tile("of which brokerage", inr(s.brokerage, 0)), tile("Gross P&L", inr(s.gross), cls(s.gross)),
        tile("Win rate", (100 * s.win_rate).toFixed(1) + "%"), tile("Expectancy", s.expectancy_r.toFixed(3) + " R", cls(s.expectancy_r)), tile("Max drawdown", s.max_dd_pct.toFixed(2) + "%"));
      const pts = [[res.trades.length ? Math.min(...res.trades.map((t) => t.entry_t)) : 0, c.equity0]];
      let e = c.equity0; for (const t of res.trades.slice().sort((a, b) => a.exit_t - b.exit_t)) { e += t.net; pts.push([t.exit_t, e]); }
      C.line($("eq"), [{ pts }], { base: c.equity0, height: 230, yfmt: (v) => C.fmt(v), xlabels: (a, b) => [a, (a + b) / 2, b].map((x) => ({ x, text: stamp(x).slice(5, 10) })) });
      renderExtra(); renderTable(res);
    }

    function renderExtra() {
      const base = cfg(), C0 = cands();
      extra.replaceChildren();
      if (opts.mode === "trades") {
        const ks = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], vals = ks.map((k) => simulate(C0, Object.assign({}, base, { max_trades_per_day: k })).summary.net);
        extra.append(el("h2", {}, "Net P&L by trades allowed per day"), el("p", { class: "muted", style: "margin:0 0 6px" }, "Same risk per trade and limits, only the daily trade cap changes. Highlighted bar = your setting."), el("canvas", { id: "x1" }));
        C.bars($("x1"), ks.map(String), vals, { sel: base.max_trades_per_day - 1, yfmt: (v) => C.fmt(v) });
      } else if (opts.mode === "risk") {
        const rs = [0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5], runs = rs.map((r) => simulate(C0, Object.assign({}, base, { risk_pct: r })).summary);
        const idx = rs.indexOf(base.risk_pct);
        extra.append(el("div", { class: "two" }, el("div", {}, el("h2", {}, "Net P&L by risk per trade"), el("canvas", { id: "x1" })), el("div", {}, el("h2", {}, "Max drawdown % by risk per trade"), el("canvas", { id: "x2" }))));
        C.bars($("x1"), rs.map(String), runs.map((r) => r.net), { sel: idx, yfmt: (v) => C.fmt(v) });
        C.bars($("x2"), rs.map(String), runs.map((r) => -r.max_dd_pct), { sel: idx, yfmt: (v) => -v.toFixed(0) + "%" });
      } else {
        const risks = [0.1, 0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5, 7.5, 10, 15, 20, 25, 30, 40, 45, 50], slotsList = [1, 2, 3, 4, 5, 8, 10, 20];
        const metric = root.__metric || "return", grid = risks.map((r) => slotsList.map((s) => simulate(C0, Object.assign({}, base, { risk_pct: r, slots: s, max_trades_per_day: 99, max_daily_loss_pct: 0 })).summary));
        const val = (m) => (metric === "return" ? m.return_pct : metric === "dd" ? m.max_dd_pct : m.max_dd_pct > 0 ? m.return_pct / m.max_dd_pct : 0);
        const all = grid.flat().map(val), hi = Math.max(1e-9, ...all.map(Math.abs));
        const cells = grid.map((row) => row.map((m) => { const v = val(m), a = Math.min(1, Math.abs(v) / hi), good = metric === "dd" ? false : v >= 0;
          const col = metric === "dd" ? `rgba(216,90,48,${0.15 + 0.75 * a})` : good ? `rgba(29,158,117,${0.15 + 0.75 * a})` : `rgba(226,75,74,${0.15 + 0.75 * a})`; return { text: metric === "return" ? v.toFixed(1) : v.toFixed(metric === "dd" ? 1 : 2), color: col, dark: a > 0.7 }; }));
        const pick = el("select", {}, [["return", "Net return %"], ["dd", "Max drawdown %"], ["eff", "Efficiency (return / drawdown)"]].map(([v, t]) => el("option", { value: v, selected: v === metric }, t)));
        pick.onchange = () => { root.__metric = pick.value; renderExtra(); };
        const host = el("div", { class: "wrap", style: "max-height:none" });
        extra.append(el("h2", {}, "Thesis sensitivity matrix: risk per trade x open slots"), el("div", { style: "max-width:260px;margin-bottom:8px" }, pick),
          el("p", { class: "muted", style: "margin:0 0 6px" }, "19 risk levels x 8 slot counts on the same trade list, with the daily limits switched off (as in the thesis). Large risk levels all hit the position cap, so raise Max position to let them size up. Click a cell to use it."), host);
        C.heat(host, risks.map((r) => r + "%"), slotsList.map((s) => s + " slot" + (s > 1 ? "s" : "")), cells, { corner: "risk \\ slots", sel: [risks.indexOf(state.risk_pct), slotsList.indexOf(state.slots)],
          onpick: (r, k) => { state.risk_pct = Math.min(5, risks[r]); sRisk.set(state.risk_pct); state.slots = slotsList[k]; sSlots.set(state.slots); run(); } });
      }
    }

    function renderTable(res) {
      const rows = res.trades.slice().sort((a, b) => a.entry_t - b.entry_t), tot = res.summary;
      const head = ["#", "Entry (IST)", "Symbol", "Side", "Qty", "Entry fill", "Exit fill", "Exit", "Slippage", "Brokerage", "Other charges", "Gross P&L", "Net P&L", "R"];
      const tr = (t, i) => { const other = t.stt + t.txn + t.sebi + t.gst + t.stamp;
        const row = el("tr", {}, [i + 1, stamp(t.entry_t), t.symbol, t.side, t.qty, t.entry_fill.toFixed(2), t.exit_fill.toFixed(2), t.reason, inr(t.slip_inr, 2), inr(t.brokerage, 2), inr(other, 2), inr(t.gross, 2), inr(t.net, 2), t.r.toFixed(2)].map((v, k) => el("td", k === 12 ? { class: cls(t.net) } : {}, v)));
        row.title = `STT ${t.stt}  NSE txn ${t.txn}  SEBI ${t.sebi}  GST ${t.gst}  stamp ${t.stamp}  | signal ${t.signal}`; row.style.cursor = "pointer"; row.onclick = () => (location.href = "stocks.html#" + t.symbol); return row; };
      const csv = () => { const f = ["symbol", "side", "signal", "entry_t", "exit_t", "qty", "entry_fill", "exit_fill", "reason", "slip_inr", "brokerage", "stt", "txn", "sebi", "gst", "stamp", "charges", "gross", "net", "r"];
        const b = new Blob([[f.join(","), ...rows.map((t) => f.map((k) => t[k]).join(","))].join("\n")], { type: "text/csv" }); const a = el("a", { href: URL.createObjectURL(b), download: "paper_trades.csv" }); a.click(); };
      tableCard.replaceChildren(el("div", { style: "display:flex;justify-content:space-between;align-items:center;margin-bottom:6px" }, el("h2", { style: "margin:0" }, `Trades taken (${rows.length}) - click a row to see the chart`), el("button", { onclick: csv }, "Download CSV")),
        rows.length ? el("div", { class: "wrap" }, el("table", {}, el("thead", {}, el("tr", {}, head.map((h) => el("th", {}, h)))), el("tbody", {}, rows.map(tr)),
          el("tfoot", {}, el("tr", {}, ["", "Total", "", "", "", "", "", "", inr(tot.slippage, 2), inr(tot.brokerage, 2), inr(tot.charges - tot.brokerage, 2), inr(tot.gross, 2), inr(tot.net, 2), ""].map((v, k) => el("td", k === 12 ? { class: cls(tot.net) } : {}, v)))))) : el("p", { class: "muted" }, "No trades taken with these limits."));
    }
    window.addEventListener("resize", () => run());
    run();
  }
  root.PTUI = { page, nav, el, inr, stamp, cls };
})(window);
