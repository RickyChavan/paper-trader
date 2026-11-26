import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "probe"))
import data  # noqa: E402
import probe  # noqa: E402


def chart_json(n=3):
    t0 = 1_800_000_000
    q = {k: [1.0 + i for i in range(n)] for k in ("open", "high", "low", "close")}
    q["volume"] = [10] * n
    return json.dumps({"chart": {"result": [{"meta": {"dataGranularity": "1d"}, "timestamp": [t0 + i * 86400 for i in range(n)], "indicators": {"quote": [q]}}]}})


class Probe(unittest.TestCase):
    def run_with(self, fetch):
        return probe.run_probe(fetch=fetch, sleep=lambda s: None, ip=lambda: "1.2.3.4")

    def test_pass(self):
        r = self.run_with(lambda url, retries=0: chart_json())
        self.assertEqual((r["verdict"], r["ok"], r["total"], r["egress_ip"]), ("PASS", 8, 8, "1.2.3.4"))
        self.assertTrue(all(x["status"] == 200 and x["bars"] == 3 for x in r["results"]))

    def test_blocked_on_429(self):
        def fetch(url, retries=0):
            raise data.DataError("HTTP 429 for https://query2.finance.yahoo.com/v8/finance/chart/RELIANCE.NS")
        r = self.run_with(fetch)
        self.assertEqual((r["verdict"], r["ok"]), ("BLOCKED", 0))
        self.assertEqual({x["status"] for x in r["results"]}, {429})

    def test_partial_when_some_fail(self):
        calls = []

        def fetch(url, retries=0):
            calls.append(url)
            if len(calls) % 2 == 0:
                raise data.DataError("HTTP 403 for x")
            return chart_json()
        r = self.run_with(fetch)
        self.assertEqual(r["verdict"], "PARTIAL")
        self.assertEqual(r["ok"], 4)

    def test_200_without_bars_is_a_failure(self):
        empty = json.dumps({"chart": {"result": [{"meta": {"dataGranularity": "15m"}, "timestamp": [], "indicators": {"quote": [{"open": [], "high": [], "low": [], "close": [], "volume": []}]}}]}})
        r = self.run_with(lambda url, retries=0: empty)
        self.assertEqual(r["verdict"], "BLOCKED")
        self.assertEqual(r["results"][0]["error"], "200 but no bars")

    def test_uses_both_yahoo_hosts_and_the_real_urls(self):
        urls = []
        self.run_with(lambda url, retries=0: (urls.append(url), chart_json())[1])
        self.assertTrue(any("query1.finance.yahoo.com" in u for u in urls))
        self.assertTrue(any("range=5d&interval=15m" in u for u in urls))
        self.assertTrue(any("interval=1d" in u for u in urls))
        self.assertEqual(len(urls), 8)


if __name__ == "__main__":
    unittest.main()
