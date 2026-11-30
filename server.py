#!/usr/bin/env python3
"""Render web service: serves the dashboards in web/ and refreshes them on demand. Standard library only.

    GET  /            dashboards (web/)
    GET  /health      ok
    GET  /status      JSON: is a run going, when the last one ended, and its tail output
    POST /run         start a refresh in the background (202). Needs RUN_TOKEN: header
                      "Authorization: Bearer <token>" or ?token=<token>. Disabled if RUN_TOKEN is unset.

Render's disk is wiped on every restart, so a run does a full 60-day `update` when data/paper.db is missing
and a quick `today` otherwise. An external timer (cron-job.org) calls POST /run hourly in market hours.
"""

import hmac
import json
import os
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "data", "paper.db")
STATE = {"running": False, "started": None, "ended": None, "ok": None, "tail": ""}
LOCK = threading.Lock()


def run_job():
    steps = []
    if not os.path.exists(DB):
        steps.append(["update"])
    steps.append(["today"])
    out, ok = "", True
    for step in steps:
        p = subprocess.run([sys.executable, os.path.join(HERE, "ptrade.py")] + step, cwd=HERE,
                           capture_output=True, text=True, timeout=1800)
        out += p.stdout[-1500:] + p.stderr[-500:]
        if p.returncode != 0:
            ok = False
            break
    with LOCK:
        STATE.update(running=False, ended=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), ok=ok, tail=out[-2000:])


def start_run():
    with LOCK:
        if STATE["running"]:
            return False
        STATE.update(running=True, started=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()))
    threading.Thread(target=run_job, daemon=True).start()
    return True


class Handler(SimpleHTTPRequestHandler):
    def _json(self, code, obj):
        body = json.dumps(obj, indent=2).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self):
        token = os.environ.get("RUN_TOKEN", "")
        if not token:
            return False
        got = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        got = got or parse_qs(urlparse(self.path).query).get("token", [""])[0]
        return hmac.compare_digest(got.encode(), token.encode())

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/health":
            return self._json(200, {"ok": True})
        if path == "/status":
            with LOCK:
                return self._json(200, dict(STATE))
        super().do_GET()

    def do_POST(self):
        if urlparse(self.path).path != "/run":
            return self._json(404, {"error": "not found"})
        if not self._authed():
            return self._json(403, {"error": "bad or missing token"})
        started = start_run()
        self._json(202 if started else 200, {"started": started, "note": "" if started else "already running"})

    def log_message(self, fmt, *args):
        sys.stderr.write("%s\n" % (fmt % args))


def main():
    port = int(os.environ.get("PORT", "8000"))
    handler = partial(Handler, directory=os.path.join(HERE, "web"))
    print("serving web/ on port %d" % port, flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), handler).serve_forever()


if __name__ == "__main__":
    main()
