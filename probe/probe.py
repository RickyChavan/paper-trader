#!/usr/bin/env python3
"""Does Yahoo Finance answer this server? A tiny web service that finds out. Standard library only.

    GET /health   -> ok
    GET /probe    -> JSON: egress IP, per-request HTTP status, latency, bar counts, and a verdict
                     PASS (every request got bars) | PARTIAL (some failed, e.g. 429) | BLOCKED (all failed)

It uses the paper trader's own request code (data.py), so a PASS means the real job would work from here.
At most 8 read-only Yahoo requests per call, and a repeat call within 60 s returns the cached answer.
"""

import json
import os
import re
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import data  # noqa: E402

BURST = ["TCS", "INFY", "HDFCBANK", "SBIN", "ITC"]
CACHE_SECONDS = 60


def egress_ip(timeout=4):
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=timeout) as r:
            return r.read().decode().strip()
    except Exception:
        return None


def run_probe(fetch=data.http_get, now=time.time, sleep=time.sleep, ip=egress_ip):
    plan = [("RELIANCE 15m via query2", "RELIANCE", "15m", "query2"),
            ("RELIANCE 15m via query1", "RELIANCE", "15m", "query1"),
            ("RELIANCE daily", "RELIANCE", "1d", "query2")]
    plan += [("%s 15m (paced burst)" % s, s, "15m", "query2") for s in BURST]
    results = []
    for i, (label, sym, tf, host) in enumerate(plan):
        if i >= 3:
            sleep(1.0)  # the burst is paced like the real updater
        url = data.chart_url(sym, tf, quick=True).replace("query2", host)
        t0 = now()
        entry = {"request": label, "status": None, "bars": 0, "error": None}
        try:
            text = fetch(url, retries=0)
            entry["status"] = 200
            entry["bars"] = len(data.parse_chart(text))
            if entry["bars"] == 0:
                entry["error"] = "200 but no bars"
        except data.DataError as e:
            m = re.search(r"HTTP (\d+)", str(e))
            entry["status"] = int(m.group(1)) if m else None
            entry["error"] = str(e)[:140]
        entry["ms"] = int((now() - t0) * 1000)
        results.append(entry)
    ok = sum(1 for r in results if r["status"] == 200 and r["bars"] > 0)
    verdict = "PASS" if ok == len(results) else "BLOCKED" if ok == 0 else "PARTIAL"
    return {"verdict": verdict, "ok": ok, "total": len(results), "egress_ip": ip(), "utc": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now())),
            "host": os.environ.get("RENDER_SERVICE_NAME") or "local", "results": results}


class Handler(BaseHTTPRequestHandler):
    lock, last, last_at = threading.Lock(), None, 0.0

    def log_message(self, *a):
        pass

    def _send(self, status, body, ctype="application/json"):
        raw = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._send(200, "ok", "text/plain")
        if path == "/probe":
            cls = type(self)
            with cls.lock:
                if cls.last is None or time.time() - cls.last_at > CACHE_SECONDS:
                    cls.last, cls.last_at = run_probe(), time.time()
                    out = dict(cls.last, cached=False)
                else:
                    out = dict(cls.last, cached=True)
            return self._send(200, json.dumps(out, indent=2))
        return self._send(200, "paper-trader probe: GET /probe for the Yahoo check, /health for liveness\n", "text/plain")


def main():
    port = int(os.environ.get("PORT", "10000"))
    host = os.environ.get("HOST", "0.0.0.0")
    print("probe listening on %s:%d" % (host, port), flush=True)
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
