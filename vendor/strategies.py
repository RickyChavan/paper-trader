#!/usr/bin/env python3
"""Strategy pool for the trader pack. Standard library only, no I/O.

Rules are taken from the bachelor's thesis "Entry Signal vs. Position Sizing"
(Link/Tharp frameworks): two 15-minute signal generators, both 1:3 risk:reward,
both sized by constant-percentage risk (see cpr_shares).

  hpt    High Probability Trading, five-condition confluence, trend following.
  pivot  Pivot Portfolio, daily-pivot mean reversion / break.

A bar is a dict {"t": epoch_seconds, "d": "YYYY-MM-DD" (local session day),
"o","h","l","c","v"}. Daily bars use the same keys, "d" is that day.
Signals are read at the bar's CLOSE; the caller fills at the NEXT bar's open
(thesis v3.0, no lookahead). Daily filters use the previous completed day only.

Thesis numbers (S&P 500, 60 days, Yahoo): hpt +0.17R gross and positive after
costs; pivot +0.09R gross, -0.0022R net of costs (a loser). pivot is therefore
registered but disabled by default. None of this is shown on NSE/BSE: run the
backtest on the target market before trusting a signal.
"""

import math

# strategy id -> parameters shared with exit/budget/backtest
PARAMS = {
    "hpt": {"stop_atr": 2.0, "target_atr": 6.0, "ema_fast": 10, "ema_slow": 35, "ema_trend": 50,
            "macd": (12, 26, 9), "pullback_pct": 0.5, "pullback_bars": 5, "atr_n": 14, "warmup": 35,
            "enabled": True},
    "pivot": {"stop_atr": 1.0, "target_atr": 3.0, "atr_n": 14, "warmup": 15, "enabled": False},
}


# ---------- indicators -----------------------------------------------------

def ema(values, n):
    """EMA seeded with the first value (matches pandas ewm(adjust=False))."""
    k = 2.0 / (n + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else prev + k * (v - prev)
        out.append(prev)
    return out


def macd_hist(closes, fast=12, slow=26, sig=9):
    line = [a - b for a, b in zip(ema(closes, fast), ema(closes, slow))]
    return [m - s for m, s in zip(line, ema(line, sig))]


def atr(bars, n=14):
    """Wilder ATR; None until n true ranges exist."""
    out, prev_c, prev_atr, trs = [], None, None, []
    for b in bars:
        tr = b["h"] - b["l"] if prev_c is None else max(b["h"] - b["l"], abs(b["h"] - prev_c), abs(b["l"] - prev_c))
        prev_c = b["c"]
        if prev_atr is None:
            trs.append(tr)
            if len(trs) < n:
                out.append(None)
                continue
            prev_atr = sum(trs) / n
        else:
            prev_atr = (prev_atr * (n - 1) + tr) / n
        out.append(prev_atr)
    return out


def pivots(h, l, c):
    """Classic floor pivots from the previous session's high, low and close."""
    p = (h + l + c) / 3.0
    return {"P": p, "R1": 2 * p - l, "S1": 2 * p - h, "R2": p + (h - l), "S2": p - (h - l),
            "R3": h + 2 * (p - l), "S3": l - 2 * (h - p)}


# ---------- helpers ---------------------------------------------------------

def _daily_context(daily, p):
    """Per day D: filters known BEFORE D opens (computed through D-1)."""
    closes = [d["c"] for d in daily]
    e = ema(closes, p["ema_trend"])
    mh = macd_hist(closes, *p["macd"])
    ctx = {}
    for i in range(1, len(daily)):
        ctx[daily[i]["d"]] = {"close": closes[i - 1], "ema": e[i - 1], "hist": mh[i - 1], "enough": i - 1 >= p["ema_trend"] - 1}
    return ctx


def _levels(price, side, atr_v, stop_atr, target_atr):
    sign = 1 if side == "long" else -1
    return round(price - sign * stop_atr * atr_v, 4), round(price + sign * target_atr * atr_v, 4)


def _signal(i, bar, strategy, name, side, a, p):
    stop, target = _levels(bar["c"], side, a, p["stop_atr"], p["target_atr"])
    return {"i": i, "t": bar["t"], "strategy": strategy, "signal": name, "side": side,
            "ref_price": bar["c"], "atr": round(a, 4), "stop": stop, "target": target}


# ---------- HPT --------------------------------------------------------------

def hpt_signals(bars, daily, params=None):
    """Five conditions, ALL required (long; short is the exact inverse):
    1 daily close > daily EMA50      2 daily MACD hist > 0
    3 15m MACD hist crosses <=0 -> >0 on this bar
    4 15m EMA10 crosses above EMA35 on this same bar
    5 close within +/-0.5% of EMA35 on at least 1 of the last 5 bars (incl. this one)
    Stop 2xATR14, target 6xATR14. Trailing exit: see hpt_trail_exit."""
    p = dict(PARAMS["hpt"], **(params or {}))
    closes = [b["c"] for b in bars]
    fast, slow = ema(closes, p["ema_fast"]), ema(closes, p["ema_slow"])
    hist = macd_hist(closes, *p["macd"])
    av = atr(bars, p["atr_n"])
    ctx = _daily_context(daily, p)
    out = []
    for i in range(max(1, p["warmup"]), len(bars)):
        d = ctx.get(bars[i]["d"])
        if not d or not d["enough"] or av[i] is None or av[i] <= 0:
            continue
        lo = max(0, i - p["pullback_bars"] + 1)
        near = any(abs(closes[j] - slow[j]) <= p["pullback_pct"] / 100.0 * slow[j] for j in range(lo, i + 1))
        if not near:
            continue
        up = d["close"] > d["ema"] and d["hist"] > 0 and hist[i - 1] <= 0 < hist[i] and fast[i - 1] <= slow[i - 1] < fast[i]
        dn = d["close"] < d["ema"] and d["hist"] < 0 and hist[i - 1] >= 0 > hist[i] and fast[i - 1] >= slow[i - 1] > fast[i]
        if up:
            out.append(_signal(i, bars[i], "hpt", "HPT_long", "long", av[i], p))
        elif dn:
            out.append(_signal(i, bars[i], "hpt", "HPT_short", "short", av[i], p))
    return out


def hpt_trail_exit(bars, i, side, params=None):
    """True when the EMA10/EMA35 relation has flipped against the trade at bar i."""
    p = dict(PARAMS["hpt"], **(params or {}))
    closes = [b["c"] for b in bars[: i + 1]]
    f, s = ema(closes, p["ema_fast"]), ema(closes, p["ema_slow"])
    return f[-1] < s[-1] if side == "long" else f[-1] > s[-1]


# ---------- Pivot -------------------------------------------------------------

def pivot_signals(bars, daily, params=None):
    """Four signals, previous bar vs this bar (two-bar filter keeps the entry off the pivot bar):
    BounceS1 prev low <= S1 and close > S1      BreakP_Long  prev close < P and close > P
    RejectR1 prev high >= R1 and close < R1     BreakP_Short prev close > P and close < P
    Stop 1xATR14, target 3xATR14. Levels come from the previous day's H/L/C."""
    p = dict(PARAMS["pivot"], **(params or {}))
    av = atr(bars, p["atr_n"])
    lv = {daily[i]["d"]: pivots(daily[i - 1]["h"], daily[i - 1]["l"], daily[i - 1]["c"]) for i in range(1, len(daily))}
    out = []
    for i in range(max(1, p["warmup"]), len(bars)):
        L = lv.get(bars[i]["d"])
        if not L or av[i] is None or av[i] <= 0 or bars[i - 1]["d"] != bars[i]["d"]:
            continue
        prev, cur = bars[i - 1], bars[i]
        if prev["l"] <= L["S1"] < cur["c"]:
            out.append(_signal(i, cur, "pivot", "BounceS1", "long", av[i], p))
        elif prev["c"] < L["P"] < cur["c"]:
            out.append(_signal(i, cur, "pivot", "BreakP_Long", "long", av[i], p))
        elif prev["h"] >= L["R1"] > cur["c"]:
            out.append(_signal(i, cur, "pivot", "RejectR1", "short", av[i], p))
        elif prev["c"] > L["P"] > cur["c"]:
            out.append(_signal(i, cur, "pivot", "BreakP_Short", "short", av[i], p))
    return out


STRATEGIES = {"hpt": hpt_signals, "pivot": pivot_signals}


def enabled():
    return [k for k, v in PARAMS.items() if v["enabled"]]


# ---------- sizing (Tharp R / constant percentage risk) ------------------------

def cpr_shares(equity, risk_pct, entry, stop, lot=1, fractional=False):
    """shares = equity * risk% / |entry-stop|, rounded DOWN to a lot multiple (whole shares
    unless fractional). Returns 0 when the stop distance is not positive."""
    dist = abs(entry - stop)
    if dist <= 0 or equity <= 0 or risk_pct <= 0:
        return 0
    raw = equity * risk_pct / 100.0 / dist
    if fractional:
        return round(raw, 4)
    return int(math.floor(raw / lot)) * lot


def r_multiple(side, entry, exit_, stop, shares, cost=0.0):
    """Net P&L divided by the initial risk in money (|entry-stop| * shares)."""
    risk = abs(entry - stop) * shares
    if risk <= 0:
        return 0.0
    pnl = (exit_ - entry) * shares if side == "long" else (entry - exit_) * shares
    return (pnl - cost) / risk


def stats(rs):
    """Expectancy (avg R), win rate, profit factor, max drawdown in R, over an R list."""
    if not rs:
        return {"n": 0, "expectancy": 0.0, "win_rate": 0.0, "profit_factor": None, "max_dd_r": 0.0}
    wins, losses = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    gl = -sum(losses)
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {"n": len(rs), "expectancy": round(sum(rs) / len(rs), 4), "win_rate": round(len(wins) / len(rs), 4),
            "profit_factor": round(sum(wins) / gl, 3) if gl > 0 else None, "max_dd_r": round(dd, 3)}
