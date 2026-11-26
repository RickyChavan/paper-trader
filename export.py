"""Write the files the dashboards read: web/data/pt-data.js, spark.js, bars/<SYMBOL>.js, plus a CSV per stock."""

import csv
import datetime
import json
import os

import data
import replay

STRATS = ("hpt", "pivot")


def js(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def export_all(db, out):
    asof, cons = db.constituents()
    syms = db.symbols()
    if not syms:
        print("no bars stored: run `python3 ptrade.py update` first")
        return 1
    d_all = {s: {"b15": db.bars(s, "15m"), "d1": db.bars(s, "1d")} for s in syms}
    cands = {sid: replay.all_candidates(d_all, sid) for sid in STRATS}
    first = min(b["t"] for d in d_all.values() for b in d["b15"][:1])
    last = max(b["t"] for d in d_all.values() for b in d["b15"][-1:])
    meta = {"generated": datetime.datetime.now().isoformat(timespec="seconds"), "nifty_asof": asof, "symbols": len(syms),
            "bars_from": first, "bars_to": last,
            "names": {s: {"name": n, "industry": i} for s, n, i in cons},
            "candidates": {k: len(v) for k, v in cands.items()}}
    js(os.path.join(out, "pt-data.js"), "window.PT = %s;\n" % json.dumps({"meta": meta, "cands": cands}, separators=(",", ":")))
    spark = {s: [[b["t"], b["c"]] for b in d["d1"][-130:]] for s, d in d_all.items()}
    js(os.path.join(out, "spark.js"), "window.PT_SPARK = %s;\n" % json.dumps(spark, separators=(",", ":")))
    for s, d in d_all.items():
        pack = lambda bars: [[b["t"], b["o"], b["h"], b["l"], b["c"], b["v"]] for b in bars]
        js(os.path.join(out, "bars", s.replace("&", "_") + ".js"),
           "window.PT_BARS = window.PT_BARS || {}; window.PT_BARS[%s] = %s;\n" % (
               json.dumps(s), json.dumps({"m": pack(d["b15"]), "d": pack(d["d1"][-260:])}, separators=(",", ":"))))
        csv_dir = os.path.join(data.DATA, "csv")
        os.makedirs(csv_dir, exist_ok=True)
        for tf, key in (("15m", "b15"), ("1d", "d1")):
            with open(os.path.join(csv_dir, "%s_%s.csv" % (s.replace("&", "_"), tf)), "w", newline="") as f:
                w = csv.writer(f)
                w.writerow(["epoch", "date", "open", "high", "low", "close", "volume"])
                for b in d_all[s][key]:
                    w.writerow([b["t"], b["d"], b["o"], b["h"], b["l"], b["c"], b["v"]])
    print("Exported %d stocks, %s candidate trades (%s) to %s" % (
        len(syms), sum(meta["candidates"].values()), ", ".join("%s %d" % kv for kv in meta["candidates"].items()), out))
    return 0
