// Browser port of replay.simulate() + costs.charges(): same rules, same numbers (tests/parity.mjs checks it).
(function (root) {
  const IST = 19800;
  const DEFAULT = { strategy: "hpt", equity0: 100000, risk_pct: 1, slots: 5, max_trades_per_day: 5, max_daily_loss_pct: 3, slip_bps: 5, max_position_x: 1 };

  // Zerodha equity intraday (MIS). Rates: https://zerodha.com/charges  [VERIFY against their calculator]
  function charges(buy, sell) {
    const brokerage = Math.min(20, 0.0003 * buy) + Math.min(20, 0.0003 * sell);
    const stt = 0.00025 * sell, txn = 0.0000307 * (buy + sell), sebi = 0.000001 * (buy + sell);
    const gst = 0.18 * (brokerage + txn + sebi), stamp = 0.00003 * buy;
    return { brokerage, stt, txn, sebi, gst, stamp, total: brokerage + stt + txn + sebi + gst + stamp };
  }
  const r2 = (x) => Math.round(x * 100) / 100;
  const r4 = (x) => Math.round(x * 10000) / 10000;
  const dayOf = (t) => Math.floor((t + IST) / 86400);

  function simulate(cands, cfgIn) {
    const cfg = Object.assign({}, DEFAULT, cfgIn);
    const s = cfg.slip_bps / 10000;
    let eq = cfg.equity0, skipped = 0, seq = 0;
    const open = [], trades = [], dayTrades = {}, dayPnl = {};
    function realize(upto) {
      open.sort((a, b) => a.exit_t - b.exit_t || a.seq - b.seq);
      while (open.length && open[0].exit_t <= upto) {
        const tr = open.shift();
        eq += tr._net;
        const d = dayOf(tr.exit_t - 1);
        dayPnl[d] = (dayPnl[d] || 0) + tr._net;
        tr.equity_after = r2(eq);
      }
    }
    for (const c of cands) {
      realize(c.entry_t);
      const d = dayOf(c.entry_t), long = c.side === "long";
      const busy = open.some((t) => t.symbol === c.symbol);
      if (busy || open.length >= cfg.slots || (dayTrades[d] || 0) >= cfg.max_trades_per_day ||
          (cfg.max_daily_loss_pct > 0 && (dayPnl[d] || 0) <= -eq * cfg.max_daily_loss_pct / 100)) { skipped++; continue; }
      const ef = c.entry * (long ? 1 + s : 1 - s), xf = c.exit * (long ? 1 - s : 1 + s);
      const dist = Math.abs(ef - c.stop);
      if (dist <= 0 || (long && c.stop >= ef) || (!long && c.stop <= ef)) { skipped++; continue; }
      const qty = Math.min(Math.floor(eq * cfg.risk_pct / 100 / dist), Math.floor(eq * cfg.max_position_x / ef));
      if (qty < 1) { skipped++; continue; }
      const ch = long ? charges(ef * qty, xf * qty) : charges(xf * qty, ef * qty);
      const grossRaw = (long ? c.exit - c.entry : c.entry - c.exit) * qty;
      const grossFill = (long ? xf - ef : ef - xf) * qty;
      const net = grossFill - ch.total;
      const tr = { symbol: c.symbol, strategy: c.strategy, signal: c.signal, side: c.side, entry_t: c.entry_t, exit_t: c.exit_t, qty,
        entry_raw: c.entry, entry_fill: r4(ef), exit_raw: c.exit, exit_fill: r4(xf), stop: c.stop, target: c.target, reason: c.reason,
        slip_inr: r2(grossRaw - grossFill), brokerage: r2(ch.brokerage), stt: r2(ch.stt), txn: r2(ch.txn), sebi: r2(ch.sebi),
        gst: r2(ch.gst), stamp: r2(ch.stamp), charges: r2(ch.total), gross: r2(grossRaw), net: 0, r: Math.round(net / (dist * qty) * 1000) / 1000,
        equity_after: null, _net: net, seq: ++seq };
      open.push(tr);
      dayTrades[d] = (dayTrades[d] || 0) + 1;
      trades.push(tr);
    }
    realize(Infinity);
    for (const t of trades) { t.net = r2(t._net); delete t._net; delete t.seq; }
    return { config: cfg, trades, summary: summarize(trades, cfg, skipped) };
  }

  function summarize(trades, cfg, skipped) {
    const n = trades.length, sum = (f) => trades.reduce((a, t) => a + f(t), 0);
    const net = sum((t) => t.net), wins = trades.filter((t) => t.net > 0);
    const gl = -trades.filter((t) => t.net <= 0).reduce((a, t) => a + t.net, 0);
    let eq = cfg.equity0, peak = eq, dd = 0;
    for (const t of trades.slice().sort((a, b) => a.exit_t - b.exit_t)) { eq += t.net; peak = Math.max(peak, eq); dd = Math.max(dd, (peak - eq) / peak * 100); }
    return { n, skipped, net: r2(net), gross: r2(sum((t) => t.gross)), charges: r2(sum((t) => t.charges)), brokerage: r2(sum((t) => t.brokerage)),
      slippage: r2(sum((t) => t.slip_inr)), win_rate: n ? wins.length / n : 0, expectancy_r: n ? Math.round(sum((t) => t.r) / n * 1000) / 1000 : 0,
      profit_factor: gl > 0 ? Math.round(wins.reduce((a, t) => a + t.net, 0) / gl * 100) / 100 : null,
      max_dd_pct: r2(dd), return_pct: r2(net / cfg.equity0 * 100) };
  }

  root.PTSim = { charges, simulate, summarize, DEFAULT, IST };
  if (typeof module !== "undefined") module.exports = root.PTSim;
})(typeof window !== "undefined" ? window : globalThis);
