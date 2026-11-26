#!/usr/bin/env python3
"""Paper trader CLI. Standard library only.

    python3 ptrade.py update            # Nifty 50 list from NSE + 15m/daily bars from Yahoo -> data/paper.db
    python3 ptrade.py scan              # latest signals via the day-trader skill's scan.py
    python3 ptrade.py run [--risk 1 --slots 5 --max-trades 5 ...]   # paper-trade the stored data, print every trade
    python3 ptrade.py export            # write web/data/*.js and data/csv/*.csv for the dashboards
All data stays on this Mac (data/paper.db, data/csv, web/data).
"""

import argparse
import csv
import datetime
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, "..", "day-trader-nse")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(SKILL, "trader-strategies") if os.path.isdir(SKILL) else os.path.join(HERE, "vendor"))
import costs  # noqa: E402,F401
import data  # noqa: E402
import replay  # noqa: E402
import strategies  # noqa: E402  (the day-trader skill's strategy pool: HPT, Pivot)


def load_scan():
    """The day-trader skill's scanner, loaded without TRADER_MARKET so it prints nothing special."""
    os.environ.pop("TRADER_MARKET", None)
    path = os.path.join(SKILL, "trader-scanner", "scan.py")
    if not os.path.exists(path):  # standalone checkout: same logic as scan.scan_strategy
        class Standalone:
            @staticmethod
            def scan_strategy(sid, bars15, daily, now_ts, lookback, interval_s=900):
                done = [b for b in bars15 if b["t"] + interval_s <= now_ts]
                return [s for s in strategies.STRATEGIES[sid](done, daily) if s["i"] >= len(done) - lookback] if done else []
        return Standalone
    spec = importlib.util.spec_from_file_location("skill_scan", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cmd_update(a):
    db = data.DB()
    if a.quick and db.symbols():
        rows = [(s,) for s in db.symbols()]   # hourly refresh: keep the stored list, fetch only the last few days
    else:
        asof, rows = data.fetch_nifty50(db, a.nifty_csv)
        print("Nifty 50 list: %d symbols (NSE file, saved %s)" % (len(rows), asof))
    failed = data.update_bars(db, [r[0] for r in rows], a.pause, quick=a.quick)
    print("Bars stored in %s. %d of %d symbols failed%s" % (os.path.join(data.DATA, "paper.db"), len(failed), len(rows),
                                                             (": " + ", ".join(sorted(failed))) if failed else "."))
    return 0 if not failed else 1


def load_all(db):
    out = {}
    for sym in db.symbols():
        out[sym] = {"b15": db.bars(sym, "15m"), "d1": db.bars(sym, "1d")}
    return out


def cmd_scan(a):
    db = data.DB()
    skill_scan = load_scan()
    now = int(time.time())
    hits = []
    for sym, d in load_all(db).items():
        for s in skill_scan.scan_strategy(a.strategy, d["b15"], d["d1"], now, a.lookback):
            hits.append((sym, s))
    print("Skill scanner, strategy %s, last %d completed 15m bar(s): %d signal(s) across %d stocks" % (
        a.strategy, a.lookback, len(hits), len(db.symbols())))
    for sym, s in hits:
        print("  %-12s %-5s %-12s close %.2f stop %.2f target %.2f" % (sym, s["side"].upper(), s["signal"], s["ref_price"], s["stop"], s["target"]))
    return 0


def money(x):
    return "{:>11,.2f}".format(x)


def print_trades(res):
    cfg = res["config"]
    print("\nPaper trading: strategy %s | start Rs %s | risk %.2f%% per trade | max %d open | max %d trades/day | slippage %.1f bps/side"
          % (cfg["strategy"], "{:,.0f}".format(cfg["equity0"]), cfg["risk_pct"], cfg["slots"], cfg["max_trades_per_day"], cfg["slip_bps"]))
    hdr = "%-3s %-16s %-11s %-5s %5s %10s %10s %9s %9s %9s %11s %11s %6s %-8s"
    print(hdr % ("#", "Entry (IST)", "Symbol", "Side", "Qty", "Entry fill", "Exit fill", "Slippage", "Brokerage", "Other chg", "Gross P&L", "Net P&L", "R", "Exit"))
    for n, t in enumerate(res["trades"], 1):
        when = (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=t["entry_t"] + 19800)).strftime("%d-%b %H:%M")
        other = t["stt"] + t["txn"] + t["sebi"] + t["gst"] + t["stamp"]
        print("%-3d %-16s %-11s %-5s %5d %10.2f %10.2f %9.2f %9.2f %9.2f %s %s %6.2f %-8s" % (
            n, when, t["symbol"], t["side"], t["qty"], t["entry_fill"], t["exit_fill"], t["slip_inr"], t["brokerage"], other,
            money(t["gross"]), money(t["net"]), t["r"], t["reason"]))
    s = res["summary"]
    print("\n%d trades taken (%d skipped by your limits) | slippage Rs %s | Zerodha charges Rs %s (brokerage %s) | gross Rs %s | NET P&L Rs %s (%+.2f%%)" % (
        s["n"], s["skipped"], "{:,.2f}".format(s["slippage"]), "{:,.2f}".format(s["charges"]), "{:,.2f}".format(s["brokerage"]),
        "{:,.2f}".format(s["gross"]), "{:,.2f}".format(s["net"]), s["return_pct"]))
    print("win rate %.1f%% | expectancy %.3f R | max drawdown %.2f%% | profit factor %s" % (
        100 * s["win_rate"], s["expectancy_r"], s["max_dd_pct"], s["profit_factor"]))


def cmd_run(a):
    db = data.DB()
    cands = replay.all_candidates(load_all(db), a.strategy)
    cfg = dict(replay.DEFAULT_CFG, strategy=a.strategy, equity0=a.equity, risk_pct=a.risk, slots=a.slots,
               max_trades_per_day=a.max_trades, max_daily_loss_pct=a.max_daily_loss, slip_bps=a.slip, max_position_x=a.leverage)
    res = replay.simulate(cands, cfg)
    print_trades(res)
    cur = db.db.execute("INSERT INTO runs (created, config, summary) VALUES (?,?,?)",
                        (datetime.datetime.now().isoformat(timespec="seconds"), json.dumps(cfg), json.dumps(res["summary"])))
    for n, t in enumerate(res["trades"], 1):
        db.db.execute("INSERT INTO trades VALUES (?,?,?)", (cur.lastrowid, n, json.dumps(t)))
    db.db.commit()
    os.makedirs(os.path.join(data.DATA, "runs"), exist_ok=True)
    path = os.path.join(data.DATA, "runs", "run_%d_%s.csv" % (cur.lastrowid, a.strategy))
    if res["trades"]:
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(res["trades"][0]))
            w.writeheader()
            w.writerows(res["trades"])
        print("Saved run %d to the database and %s" % (cur.lastrowid, path))
    return 0


def ist_now():
    return datetime.datetime.now(datetime.timezone.utc).astimezone(datetime.timezone(datetime.timedelta(hours=5, minutes=30)))


def cmd_today(a):
    """Hourly job: refresh recent bars, scan with the skill's scanner, list today's paper trades, refresh the dashboards."""
    import export
    now = ist_now()
    print("=== %s IST ===" % now.strftime("%a %Y-%m-%d %H:%M"))
    a.quick, a.pause, a.nifty_csv = True, 0.6, None
    cmd_update(a)
    db = data.DB()
    d = load_all(db)
    skill_scan = load_scan()
    sigs = [(sym, s) for sym, v in d.items() for s in skill_scan.scan_strategy(a.strategy, v["b15"], v["d1"], int(time.time()), a.lookback)]
    cfg = dict(replay.DEFAULT_CFG, strategy=a.strategy)
    res = replay.simulate(replay.all_candidates(d, a.strategy), cfg)
    day = now.date().isoformat()
    ist = lambda t: datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=t + 19800)
    mine = [t for t in res["trades"] if ist(t["entry_t"]).date().isoformat() == day]
    print("Scanner (%s, last %d bars): %d signal(s)" % (a.strategy, a.lookback, len(sigs)))
    for sym, s in sigs:
        print("  %-12s %-5s %-12s close %.2f stop %.2f target %.2f" % (sym, s["side"].upper(), s["signal"], s["ref_price"], s["stop"], s["target"]))
    print("Paper trades today: %d" % len(mine))
    for t in mine:
        print("  %s %-11s %-5s qty %4d entry %9.2f exit %9.2f (%s) slippage %.2f brokerage %.2f other %.2f NET %.2f"
              % (ist(t["entry_t"]).strftime("%H:%M"), t["symbol"], t["side"], t["qty"], t["entry_fill"], t["exit_fill"], t["reason"],
                 t["slip_inr"], t["brokerage"], t["stt"] + t["txn"] + t["sebi"] + t["gst"] + t["stamp"], t["net"]))
    if mine:
        print("  total net today: %.2f" % sum(t["net"] for t in mine))
    export.export_all(db, os.path.join(HERE, "web", "data"))
    if (sigs or mine) and sys.platform == "darwin":
        msg = "%d signal(s), %d paper trade(s) today" % (len(sigs), len(mine))
        os.system("osascript -e 'display notification \"%s\" with title \"Paper trader\"' >/dev/null 2>&1" % msg)
    return 0


def cmd_export(a):
    import export
    return export.export_all(data.DB(), a.out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Nifty 50 paper trader.")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("update")
    p.add_argument("--pause", type=float, default=0.8)
    p.add_argument("--nifty-csv", help="use a saved NSE ind_nifty50list.csv instead of downloading")
    p.add_argument("--quick", action="store_true", help="only the last few days of bars (fast; keeps stored history)")
    p = sub.add_parser("today", help="hourly job: quick update + scan + today's paper trades + export")
    p.add_argument("--strategy", default="hpt", choices=sorted(strategies.STRATEGIES))
    p.add_argument("--lookback", type=int, default=4)
    p = sub.add_parser("scan")
    p.add_argument("--strategy", default="hpt", choices=sorted(strategies.STRATEGIES))
    p.add_argument("--lookback", type=int, default=4)
    p = sub.add_parser("run")
    p.add_argument("--strategy", default="hpt", choices=sorted(strategies.STRATEGIES))
    p.add_argument("--equity", type=float, default=replay.DEFAULT_CFG["equity0"])
    p.add_argument("--risk", type=float, default=replay.DEFAULT_CFG["risk_pct"], help="percent of equity risked per trade")
    p.add_argument("--slots", type=int, default=replay.DEFAULT_CFG["slots"], help="max open positions")
    p.add_argument("--max-trades", type=int, default=replay.DEFAULT_CFG["max_trades_per_day"])
    p.add_argument("--max-daily-loss", type=float, default=replay.DEFAULT_CFG["max_daily_loss_pct"], help="stop trading for the day at this loss %% (0 = off)")
    p.add_argument("--slip", type=float, default=replay.DEFAULT_CFG["slip_bps"], help="slippage per side, basis points")
    p.add_argument("--leverage", type=float, default=replay.DEFAULT_CFG["max_position_x"], help="max position as a multiple of equity")
    p = sub.add_parser("export")
    p.add_argument("--out", default=os.path.join(HERE, "web", "data"))
    a = ap.parse_args(argv)
    if not a.cmd:
        ap.print_help()
        return 1
    try:
        return {"update": cmd_update, "today": cmd_today, "scan": cmd_scan, "run": cmd_run, "export": cmd_export}[a.cmd](a)
    except data.DataError as e:
        print("ptrade.py: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
