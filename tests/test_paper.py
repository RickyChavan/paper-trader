import datetime
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
import costs  # noqa: E402
import data  # noqa: E402
import replay  # noqa: E402
import strategies  # noqa: E402

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def ts(h, m, day=(2026, 11, 23)):
    return int(datetime.datetime(*day, h, m, tzinfo=IST).timestamp())


def session(open_px=100.0, day=(2026, 11, 23), n=25, drift=0.0):
    out = []
    for i in range(n):
        t = ts(9, 15, day) + i * 900
        px = open_px + drift * i
        out.append({"t": t, "d": datetime.date(*day).isoformat(), "o": px, "h": px + 0.2, "l": px - 0.2, "c": px, "v": 1})
    return out


def sig_at(indices, side="long", dist=2.0, tdist=6.0):
    def fn(bars, daily):
        return [{"i": i, "t": bars[i]["t"], "strategy": "fake", "signal": "FAKE", "side": side, "ref_price": bars[i]["c"], "atr": 1.0,
                 "stop": bars[i]["c"] - dist if side == "long" else bars[i]["c"] + dist,
                 "target": bars[i]["c"] + tdist if side == "long" else bars[i]["c"] - tdist} for i in indices]
    return fn


class Base(unittest.TestCase):
    def tearDown(self):
        strategies.STRATEGIES.pop("fake", None)

    def cands(self, bars, indices, **kw):
        strategies.STRATEGIES["fake"] = sig_at(indices, **kw)
        return replay.candidates("TST", bars, [], "fake")


class Costs(unittest.TestCase):
    def test_zerodha_intraday_one_lakh_each_side(self):
        c = costs.charges(100000, 100000)
        for k, v in (("brokerage", 40.0), ("stt", 25.0), ("txn", 6.14), ("sebi", 0.2), ("gst", 8.3412), ("stamp", 3.0), ("total", 82.6812)):
            self.assertAlmostEqual(c[k], v, places=4, msg=k)

    def test_brokerage_is_capped_at_20_per_order_and_percent_below(self):
        self.assertAlmostEqual(costs.charges(1000000, 1000000)["brokerage"], 40.0)
        self.assertAlmostEqual(costs.charges(10000, 10000)["brokerage"], 6.0)  # 0.03% of 10,000 = 3 per order

    def test_delivery(self):
        c = costs.charges(100000, 100000, "CNC")
        self.assertEqual((c["brokerage"], round(c["stt"], 6), round(c["stamp"], 6)), (0.0, 200.0, 15.0))
        self.assertAlmostEqual(c["total"], 222.4812, places=4)


class Candidates(Base):
    def test_entry_is_next_bar_open_and_target_hit(self):
        bars = session()
        bars[3].update(o=101, h=107, l=100.5, c=106)     # the entry bar itself runs to the target
        c = self.cands(bars, [2])
        self.assertEqual(len(c), 1)
        self.assertEqual((c[0]["entry"], c[0]["reason"], c[0]["entry_t"]), (101, "target", bars[3]["t"]))
        self.assertAlmostEqual(c[0]["stop"], 99.0)
        self.assertAlmostEqual(c[0]["target"], 107.0)
        self.assertEqual(c[0]["exit_t"], bars[3]["t"] + 900)

    def test_stop_checked_before_target_in_the_same_bar(self):
        bars = session()
        bars[3].update(o=100, h=110, l=97, c=100)
        self.assertEqual(self.cands(bars, [2])[0]["reason"], "stop")

    def test_entry_bar_low_can_stop_the_trade(self):
        bars = session()
        bars[3].update(o=100, h=100.5, l=97.9, c=100)
        c = self.cands(bars, [2])[0]
        self.assertEqual((c["reason"], c["exit"]), ("stop", 98.0))

    def test_gap_through_stop_fills_at_open(self):
        bars = session()
        bars[4].update(o=95, h=96, l=94, c=95)
        c = self.cands(bars, [2])[0]
        self.assertEqual((c["reason"], c["exit"]), ("gap-stop", 95))

    def test_flat_by_1515(self):
        bars = session()
        c = self.cands(bars, [2])[0]
        self.assertEqual(c["reason"], "flat-by")
        self.assertEqual(c["exit_t"], ts(15, 15))   # the 15:00 bar closes at 15:15

    def test_no_second_trade_on_a_ticker_while_one_is_open(self):
        self.assertEqual(len(self.cands(session(), [2, 3, 4])), 1)

    def test_no_entry_after_1445(self):
        self.assertEqual(self.cands(session(), [22]), [])  # bar 23 starts 15:00

    def test_short_mirrors_long(self):
        bars = session()
        bars[3].update(o=100, h=100.5, l=93, c=94)
        c = self.cands(bars, [2], side="short")[0]
        self.assertEqual((c["reason"], c["exit"]), ("target", 94.0))


class Simulate(Base):
    def cand(self, sym="A", t=None, entry=100.0, stop=98.0, exit_=106.0, exit_t=None, side="long", reason="target"):
        t = t or ts(10, 0)
        return {"symbol": sym, "strategy": "fake", "signal": "F", "side": side, "entry_t": t, "exit_t": exit_t or t + 3600,
                "entry": entry, "stop": stop, "target": 106, "exit": exit_, "reason": reason}

    def test_sizing_slippage_and_costs(self):
        r = replay.simulate([self.cand()], {"equity0": 100000, "risk_pct": 1, "slip_bps": 5, "max_position_x": 5})
        t = r["trades"][0]
        ef, xf = 100 * 1.0005, 106 * 0.9995
        self.assertEqual(t["qty"], int(1000 // (ef - 98)))   # 1% of 1,00,000 over the slipped stop distance
        self.assertAlmostEqual(t["entry_fill"], ef, places=3)
        self.assertAlmostEqual(t["slip_inr"], (6 * 1 - (xf - ef)) * t["qty"], places=1)
        ch = costs.charges(ef * t["qty"], xf * t["qty"])
        self.assertAlmostEqual(t["charges"], ch["total"], places=1)
        self.assertAlmostEqual(t["net"], (xf - ef) * t["qty"] - ch["total"], places=1)
        self.assertEqual(r["summary"]["n"], 1)

    def test_position_cap_limits_quantity(self):
        r = replay.simulate([self.cand(stop=99.9)], {"equity0": 100000, "risk_pct": 1, "max_position_x": 1.0, "slip_bps": 0})
        self.assertLessEqual(r["trades"][0]["qty"] * 100, 100000)

    def test_slots_and_trades_per_day(self):
        cs = [self.cand(sym=s, t=ts(10, i)) for i, s in enumerate("ABCD")]
        self.assertEqual(replay.simulate(cs, {"slots": 2, "max_trades_per_day": 9})["summary"]["n"], 2)
        self.assertEqual(replay.simulate(cs, {"slots": 9, "max_trades_per_day": 3})["summary"]["n"], 3)

    def test_slot_frees_after_exit(self):
        cs = [self.cand(sym="A", t=ts(10, 0), exit_t=ts(10, 30)), self.cand(sym="B", t=ts(10, 45))]
        self.assertEqual(replay.simulate(cs, {"slots": 1, "max_trades_per_day": 9})["summary"]["n"], 2)

    def test_daily_loss_stops_new_trades(self):
        lose = self.cand(sym="A", t=ts(10, 0), exit_=98.0, exit_t=ts(10, 30), reason="stop")
        nxt = self.cand(sym="B", t=ts(11, 0))
        r = replay.simulate([lose, nxt], {"max_daily_loss_pct": 0.5, "risk_pct": 1, "slip_bps": 0, "max_trades_per_day": 9, "max_position_x": 5})
        self.assertEqual((r["summary"]["n"], r["summary"]["skipped"]), (1, 1))

    def test_equity_compounds_in_time_order(self):
        a = self.cand(sym="A", t=ts(10, 0), exit_t=ts(10, 30))
        b = self.cand(sym="B", t=ts(11, 0))
        r = replay.simulate([a, b], {"risk_pct": 1, "slip_bps": 0, "max_position_x": 5})
        self.assertGreater(r["trades"][1]["qty"], r["trades"][0]["qty"])  # B was sized after A's profit

    def test_short_profit_and_costs_on_right_sides(self):
        r = replay.simulate([self.cand(side="short", entry=100, stop=102, exit_=94)], {"slip_bps": 0, "max_position_x": 5})
        t = r["trades"][0]
        self.assertGreater(t["gross"], 0)
        self.assertGreater(t["stt"], 0)


class Data(unittest.TestCase):
    def test_yahoo_symbols(self):
        self.assertEqual(data.yahoo_symbol("M&M"), "M%26M.NS")
        self.assertEqual(data.yahoo_symbol("bajaj-auto"), "BAJAJ-AUTO.NS")

    def test_parse_chart_drops_nulls_and_the_forming_bar(self):
        import json
        t0 = ts(9, 15)
        doc = {"chart": {"result": [{"meta": {"dataGranularity": "15m"}, "timestamp": [t0, t0 + 900, t0 + 1800],
                                      "indicators": {"quote": [{"open": [1, None, 3], "high": [2, None, 4], "low": [0.5, None, 2.5],
                                                                 "close": [1.5, None, 3.5], "volume": [10, None, 30]}]}}]}}
        bars = data.parse_chart(json.dumps(doc), now=t0 + 1800 + 100)  # third bar is still forming
        self.assertEqual([b["t"] for b in bars], [t0])
        self.assertEqual(bars[0]["d"], "2026-11-23")
        self.assertEqual(len(data.parse_chart(json.dumps(doc), now=t0 + 10 ** 6)), 2)

    def test_nifty_csv(self):
        rows = data.parse_nifty_csv("Company Name,Industry,Symbol,Series,ISIN Code\nTCS,IT,TCS,EQ,X\nOdd,Debt,ODD,N1,Y\n")
        self.assertEqual(rows, [("TCS", "TCS", "IT")])

    def test_db_roundtrip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            db = data.DB(os.path.join(d, "t.db"))
            bars = [{"t": 1, "d": "2026-01-01", "o": 1, "h": 2, "l": 0.5, "c": 1.5, "v": 5}]
            db.upsert_bars("TCS", "15m", bars)
            db.upsert_bars("TCS", "15m", bars)   # idempotent
            self.assertEqual(db.bars("TCS", "15m"), bars)
            self.assertEqual(db.symbols(), ["TCS"])


if __name__ == "__main__":
    unittest.main()
