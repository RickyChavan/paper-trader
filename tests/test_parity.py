import json
import os
import random
import shutil
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import replay  # noqa: E402


def random_cands(seed, n=120):
    r = random.Random(seed)
    base = 1795000000
    out = []
    for i in range(n):
        day = r.randrange(0, 20)
        t = base + day * 86400 + r.randrange(0, 20) * 900
        long_ = r.random() < 0.6
        entry = round(r.uniform(50, 3000), 2)
        dist = round(entry * r.uniform(0.002, 0.01), 2)
        out.append({"symbol": "S%d" % r.randrange(0, 12), "strategy": "t", "signal": "x", "side": "long" if long_ else "short",
                    "entry_t": t, "exit_t": t + 900 * r.randrange(1, 12), "entry": entry,
                    "stop": round(entry - dist if long_ else entry + dist, 2), "target": entry,
                    "exit": round(entry + r.uniform(-1, 3) * dist * (1 if long_ else -1), 2), "reason": "x"})
    return sorted(out, key=lambda c: (c["entry_t"], c["symbol"]))


@unittest.skipUnless(shutil.which("node"), "node not installed")
class Parity(unittest.TestCase):
    def check(self, seed, cfg):
        cands = random_cands(seed)
        py = replay.simulate(cands, cfg)
        out = subprocess.run(["node", os.path.join(HERE, "parity.mjs")], input=json.dumps({"cands": cands, "cfg": cfg}),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        js = json.loads(out.stdout)
        self.assertEqual(js["summary"]["n"], py["summary"]["n"])
        self.assertEqual(js["summary"]["skipped"], py["summary"]["skipped"])
        for k in ("net", "charges", "slippage", "gross", "max_dd_pct", "return_pct"):
            self.assertAlmostEqual(js["summary"][k], py["summary"][k], delta=0.02 + abs(py["summary"][k]) * 1e-6, msg=k)
        for a, b in zip(js["trades"], py["trades"]):
            self.assertEqual((a["symbol"], a["qty"]), (b["symbol"], b["qty"]))
            self.assertAlmostEqual(a["net"], b["net"], delta=0.02)

    def test_default_config(self):
        self.check(1, {})

    def test_tight_limits(self):
        self.check(2, {"slots": 2, "max_trades_per_day": 2, "max_daily_loss_pct": 1.0, "risk_pct": 2.5, "slip_bps": 8, "max_position_x": 3})

    def test_no_limits_high_risk(self):
        self.check(3, {"slots": 20, "max_trades_per_day": 99, "max_daily_loss_pct": 0, "risk_pct": 10, "max_position_x": 5})


if __name__ == "__main__":
    unittest.main()
