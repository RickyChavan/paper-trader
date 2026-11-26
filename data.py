"""Market data for the paper trader: NSE Nifty 50 list + Yahoo bars, stored in SQLite on this Mac.

The free API named in the brief (0xramm/Indian-Stock-Market-API) serves quotes only, no candles, so bars come
from Yahoo's chart endpoint (the same upstream that API wraps). Personal local use only; do not redistribute.
"""

import csv
import datetime
import io
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
UA = "Mozilla/5.0 (compatible; paper-trader/1.0)"  # a browser-style UA draws 429s from Yahoo more often than a plain one
NIFTY50_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv"
IST = 19800
BAR = 900


class DataError(Exception):
    pass


def http_get(url, timeout=30, retries=1, pause=5.0, sleep=time.sleep):
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < retries:
                sleep(pause)
                continue
            raise DataError("HTTP %d for %s" % (e.code, url.split("?")[0]))
        except (urllib.error.URLError, OSError) as e:
            raise DataError("could not reach %s: %s" % (urllib.parse.urlparse(url).netloc, getattr(e, "reason", e)))


def yahoo_symbol(sym):
    """RELIANCE -> RELIANCE.NS ; M&M -> M%26M.NS (the ampersand must be encoded)."""
    return urllib.parse.quote(sym.upper(), safe="-") + ".NS"


def parse_nifty_csv(text):
    rows = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    out = [((r.get("Symbol") or "").strip().upper(), (r.get("Company Name") or "").strip(), (r.get("Industry") or "").strip())
           for r in rows if (r.get("Series") or "EQ").strip() == "EQ"]
    return [x for x in out if x[0]]


def parse_chart(text, now=None):
    """Yahoo v8 chart JSON -> bars {t, d, o, h, l, c, v}. Null rows are dropped; for intraday data a bar still forming is dropped."""
    try:
        res = json.loads(text)["chart"]["result"][0]
        q = res["indicators"]["quote"][0]
        ts = res.get("timestamp") or []
        interval = res["meta"].get("dataGranularity", "")
    except (ValueError, KeyError, TypeError, IndexError):
        raise DataError("Yahoo returned no chart data")
    now = now if now is not None else time.time()
    out = []
    for i, t in enumerate(ts):
        o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        if None in (o, h, l, c):
            continue
        if interval.endswith("m") and t + BAR > now:
            continue
        d = (datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=t + IST)).date().isoformat()
        out.append({"t": int(t), "d": d, "o": round(o, 4), "h": round(h, 4), "l": round(l, 4), "c": round(c, 4), "v": int(q["volume"][i] or 0)})
    return out


def chart_url(sym, tf, now=None, quick=False):
    """quick=True asks for just the last few days (hourly refreshes); the stored history is kept and upserted."""
    now = int(now if now is not None else time.time())
    if tf == "15m":
        return "https://query2.finance.yahoo.com/v8/finance/chart/%s?range=%s&interval=15m" % (yahoo_symbol(sym), "5d" if quick else "60d")
    # explicit dates: range=max with interval=1d silently returns monthly bars
    return "https://query2.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d&interval=1d" % (
        yahoo_symbol(sym), now - (90 if quick else 3 * 365) * 86400, now + 86400)


class DB:
    def __init__(self, path=None):
        path = path or os.path.join(DATA, "paper.db")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS bars (symbol TEXT, tf TEXT, t INTEGER, d TEXT, o REAL, h REAL, l REAL, c REAL, v INTEGER,
                                             PRIMARY KEY (symbol, tf, t));
            CREATE TABLE IF NOT EXISTS constituents (asof TEXT, symbol TEXT, name TEXT, industry TEXT, PRIMARY KEY (asof, symbol));
            CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, config TEXT, summary TEXT);
            CREATE TABLE IF NOT EXISTS trades (run_id INTEGER, n INTEGER, data TEXT);
        """)
        self.db.commit()

    def upsert_bars(self, sym, tf, bars):
        self.db.executemany("INSERT OR REPLACE INTO bars VALUES (?,?,?,?,?,?,?,?,?)",
                            [(sym, tf, b["t"], b["d"], b["o"], b["h"], b["l"], b["c"], b["v"]) for b in bars])
        self.db.commit()

    def bars(self, sym, tf):
        rows = self.db.execute("SELECT t,d,o,h,l,c,v FROM bars WHERE symbol=? AND tf=? ORDER BY t", (sym, tf)).fetchall()
        return [dict(zip("t d o h l c v".split(), r)) for r in rows]

    def symbols(self):
        return [r[0] for r in self.db.execute("SELECT DISTINCT symbol FROM bars WHERE tf='15m' ORDER BY symbol")]

    def save_constituents(self, asof, rows):
        self.db.executemany("INSERT OR REPLACE INTO constituents VALUES (?,?,?,?)", [(asof, s, n, i) for s, n, i in rows])
        self.db.commit()

    def constituents(self):
        asof = self.db.execute("SELECT MAX(asof) FROM constituents").fetchone()[0]
        rows = self.db.execute("SELECT symbol,name,industry FROM constituents WHERE asof=? ORDER BY symbol", (asof,)).fetchall()
        return asof, rows


def fetch_nifty50(db, offline=None):
    text = open(offline).read() if offline else http_get(NIFTY50_URL, timeout=60)
    rows = parse_nifty_csv(text)
    if len(rows) < 40:
        raise DataError("the NSE list has only %d rows; expected about 50" % len(rows))
    asof = datetime.date.today().isoformat()
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "nifty50_%s.csv" % asof), "w") as f:
        f.write(text)
    db.save_constituents(asof, rows)
    return asof, rows


def fetch_chart(sym, tf, fetch=http_get, sleep=time.sleep, quick=False):
    """Yahoo chart JSON, trying query2 then query1, with a pause and one more round after a 429."""
    err = None
    for attempt in range(3):
        for host in ("query2", "query1"):
            try:
                return fetch(chart_url(sym, tf, quick=quick).replace("query2", host), retries=0)
            except DataError as e:
                err = e
        sleep(8 * (attempt + 1))
    raise err


def update_bars(db, symbols, pause=0.8, log=print, fetch=http_get, quick=False):
    """Download 15m (60 days) and daily bars for each symbol and upsert them. Returns {symbol: error} for failures."""
    failed = {}
    for k, sym in enumerate(symbols, 1):
        try:
            for tf in ("15m", "1d"):
                db.upsert_bars(sym, tf, parse_chart(fetch_chart(sym, tf, fetch, quick=quick)))
                time.sleep(pause)
            log("[%2d/%d] %s ok" % (k, len(symbols), sym))
        except DataError as e:
            failed[sym] = str(e)
            log("[%2d/%d] %s FAILED: %s" % (k, len(symbols), sym, e))
    return failed
