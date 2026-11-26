"""Replay a strategy over stored bars and paper-trade it. Standard library only.

Two stages, mirrored exactly by web/sim.js so the dashboards can re-run them in the browser:
  1. candidates(): every trade the strategy would take if nothing limited it. Entry at the NEXT 15m bar's open, then
     stop, target, HPT trailing exit or the flat-by time, whichever comes first. One trade per ticker at a time.
     The entry bar's own high/low counts (stop is checked before target), a bar that opens through a level fills at the open.
  2. simulate(): apply the money rules chronologically: percent-risk sizing off current equity, max open positions,
     max trades per day, daily loss stop, position cap, slippage, and Zerodha MIS charges.
"""

import heapq
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
# the day-trader skill's pool when it sits next to this folder, else the bundled copy in vendor/
sys.path.insert(0, os.path.join(_HERE, "..", "day-trader-nse", "trader-strategies") if os.path.isdir(os.path.join(_HERE, "..", "day-trader-nse")) else os.path.join(_HERE, "vendor"))
import costs  # noqa: E402
import strategies  # noqa: E402  (the day-trader skill's pool)

BAR = 900
IST = 19800
DEFAULT_CFG = {"strategy": "hpt", "equity0": 100000.0, "risk_pct": 1.0, "slots": 5, "max_trades_per_day": 5,
               "max_daily_loss_pct": 3.0, "slip_bps": 5.0, "max_position_x": 1.0}
FLAT_BY = 15 * 60 + 15      # minutes after midnight IST: everything is out by 15:15
LAST_ENTRY = 14 * 60 + 45   # no new entry from a bar starting after 14:45


def minute(t):
    return ((t + IST) % 86400) // 60


def candidates(sym, bars, daily, sid):
    sigs = strategies.STRATEGIES[sid](bars, daily)
    closes = [b["c"] for b in bars]
    fast, slow = strategies.ema(closes, 10), strategies.ema(closes, 35)
    out, busy_until = [], -1
    for s in sigs:
        k = s["i"] + 1
        if k >= len(bars) or k <= busy_until or bars[k]["d"] != bars[s["i"]]["d"] or minute(bars[k]["t"]) > LAST_ENTRY:
            continue
        long_ = s["side"] == "long"
        entry = bars[k]["o"]
        dist = s["ref_price"] - s["stop"] if long_ else s["stop"] - s["ref_price"]
        tdist = abs(s["target"] - s["ref_price"])
        stop = entry - dist if long_ else entry + dist
        target = entry + tdist if long_ else entry - tdist
        if dist <= 0:
            continue
        exit_px = why = None
        j = k
        while j < len(bars):
            b = bars[j]
            if b["d"] != bars[k]["d"]:
                break
            first = j == k
            if not first and ((long_ and b["o"] <= stop) or (not long_ and b["o"] >= stop)):
                exit_px, why = b["o"], "gap-stop"
            elif (long_ and b["l"] <= stop) or (not long_ and b["h"] >= stop):
                exit_px, why = stop, "stop"
            elif not first and ((long_ and b["o"] >= target) or (not long_ and b["o"] <= target)):
                exit_px, why = b["o"], "gap-target"
            elif (long_ and b["h"] >= target) or (not long_ and b["l"] <= target):
                exit_px, why = target, "target"
            elif sid == "hpt" and ((long_ and fast[j] < slow[j]) or (not long_ and fast[j] > slow[j])):
                exit_px, why = b["c"], "trail"
            elif minute(b["t"]) + BAR // 60 >= FLAT_BY:
                exit_px, why = b["c"], "flat-by"
            if exit_px is not None:
                break
            j += 1
        if exit_px is None:  # data ended mid-session: close on the last bar we have
            j = j - 1
            exit_px, why = bars[j]["c"], "data-end"
        busy_until = j
        out.append({"symbol": sym, "strategy": sid, "signal": s["signal"], "side": s["side"], "entry_t": bars[k]["t"],
                    "exit_t": bars[j]["t"] + BAR, "entry": round(entry, 4), "stop": round(stop, 4), "target": round(target, 4),
                    "exit": round(exit_px, 4), "reason": why})
    return out


def all_candidates(data, sid):
    cands = []
    for sym in sorted(data):
        cands += candidates(sym, data[sym]["b15"], data[sym]["d1"], sid)
    cands.sort(key=lambda c: (c["entry_t"], c["symbol"]))
    return cands


def day_of(t):
    return (t + IST) // 86400


def simulate(cands, cfg):
    cfg = dict(DEFAULT_CFG, **cfg)
    s = cfg["slip_bps"] / 10000.0
    eq, open_, trades, skipped = cfg["equity0"], [], [], 0
    day_trades, day_pnl = {}, {}
    seq = 0

    def realize(upto):
        nonlocal eq
        while open_ and open_[0][0] <= upto:
            _, _, tr = heapq.heappop(open_)
            eq += tr["net"]
            day_pnl[day_of(tr["exit_t"] - 1)] = day_pnl.get(day_of(tr["exit_t"] - 1), 0.0) + tr["net"]
            tr["equity_after"] = round(eq, 2)

    for c in cands:
        realize(c["entry_t"])
        d = day_of(c["entry_t"])
        long_ = c["side"] == "long"
        busy = any(t["symbol"] == c["symbol"] for _, _, t in open_)
        if (busy or len(open_) >= cfg["slots"] or day_trades.get(d, 0) >= cfg["max_trades_per_day"] or
                (cfg["max_daily_loss_pct"] > 0 and day_pnl.get(d, 0.0) <= -eq * cfg["max_daily_loss_pct"] / 100.0)):
            skipped += 1
            continue
        ef = c["entry"] * (1 + s if long_ else 1 - s)
        xf = c["exit"] * (1 - s if long_ else 1 + s)
        dist = abs(ef - c["stop"])
        if dist <= 0 or (long_ and c["stop"] >= ef) or (not long_ and c["stop"] <= ef):
            skipped += 1
            continue
        qty = min(int(eq * cfg["risk_pct"] / 100.0 // dist), int(eq * cfg["max_position_x"] // ef))
        if qty < 1:
            skipped += 1
            continue
        buy_v, sell_v = (ef * qty, xf * qty) if long_ else (xf * qty, ef * qty)
        ch = costs.charges(buy_v, sell_v)
        gross_raw = ((c["exit"] - c["entry"]) if long_ else (c["entry"] - c["exit"])) * qty
        gross_fill = ((xf - ef) if long_ else (ef - xf)) * qty
        net = gross_fill - ch["total"]
        tr = {"symbol": c["symbol"], "strategy": c["strategy"], "signal": c["signal"], "side": c["side"], "entry_t": c["entry_t"],
              "exit_t": c["exit_t"], "qty": qty, "entry_raw": c["entry"], "entry_fill": round(ef, 4), "exit_raw": c["exit"],
              "exit_fill": round(xf, 4), "stop": c["stop"], "target": c["target"], "reason": c["reason"],
              "slip_inr": round(gross_raw - gross_fill, 2), "brokerage": round(ch["brokerage"], 2), "stt": round(ch["stt"], 2),
              "txn": round(ch["txn"], 2), "sebi": round(ch["sebi"], 2), "gst": round(ch["gst"], 2), "stamp": round(ch["stamp"], 2),
              "charges": round(ch["total"], 2), "gross": round(gross_raw, 2), "net": net, "r": round(net / (dist * qty), 3),
              "equity_after": None}
        seq += 1
        heapq.heappush(open_, (c["exit_t"], seq, tr))
        day_trades[d] = day_trades.get(d, 0) + 1
        trades.append(tr)
    realize(float("inf"))
    for t in trades:
        t["net"] = round(t["net"], 2)
    return {"config": cfg, "trades": trades, "summary": summarize(trades, cfg, skipped)}


def summarize(trades, cfg, skipped):
    n = len(trades)
    net = sum(t["net"] for t in trades)
    wins = [t for t in trades if t["net"] > 0]
    gl = -sum(t["net"] for t in trades if t["net"] <= 0)
    eq = peak = cfg["equity0"]
    dd = 0.0
    for t in sorted(trades, key=lambda x: x["exit_t"]):
        eq += t["net"]
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak * 100.0)
    return {"n": n, "skipped": skipped, "net": round(net, 2), "gross": round(sum(t["gross"] for t in trades), 2),
            "charges": round(sum(t["charges"] for t in trades), 2), "brokerage": round(sum(t["brokerage"] for t in trades), 2),
            "slippage": round(sum(t["slip_inr"] for t in trades), 2), "win_rate": len(wins) / n if n else 0.0,
            "expectancy_r": round(sum(t["r"] for t in trades) / n, 3) if n else 0.0,
            "profit_factor": round(sum(t["net"] for t in wins) / gl, 2) if gl > 0 else None,
            "max_dd_pct": round(dd, 2), "return_pct": round(net / cfg["equity0"] * 100.0, 2)}
