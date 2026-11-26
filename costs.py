"""Zerodha equity charges, computed per trade. Standard library only.

Rates from https://zerodha.com/charges as read for this project (see reports/Indian Stock Market API review.md):
  MIS (intraday): brokerage min(Rs 20, 0.03%) per executed order; STT 0.025% on the SELL side;
  NSE transaction charge 0.00307% of turnover; SEBI Rs 10 per crore; GST 18% on (brokerage + transaction + SEBI);
  stamp duty 0.003% on the BUY side.
  CNC (delivery): brokerage 0; STT 0.1% both sides; stamp 0.015% buy. DP charges on the sell are NOT included (unconfirmed).
[VERIFY against Zerodha's live brokerage calculator before relying on the last rupee; paise rounding is unconfirmed.]
"""

RATES = {
    "MIS": {"brok_pct": 0.0003, "brok_cap": 20.0, "stt_buy": 0.0, "stt_sell": 0.00025, "stamp": 0.00003},
    "CNC": {"brok_pct": 0.0, "brok_cap": 0.0, "stt_buy": 0.001, "stt_sell": 0.001, "stamp": 0.00015},
}
TXN = 0.0000307   # NSE equity transaction charge, both sides
SEBI = 0.000001   # Rs 10 per crore
GST = 0.18


def charges(buy_value, sell_value, segment="MIS"):
    r = RATES[segment]
    brokerage = (min(r["brok_cap"], r["brok_pct"] * buy_value) + min(r["brok_cap"], r["brok_pct"] * sell_value)) if r["brok_cap"] else 0.0
    stt = r["stt_buy"] * buy_value + r["stt_sell"] * sell_value
    txn = TXN * (buy_value + sell_value)
    sebi = SEBI * (buy_value + sell_value)
    gst = GST * (brokerage + txn + sebi)
    stamp = r["stamp"] * buy_value
    total = brokerage + stt + txn + sebi + gst + stamp
    return {"brokerage": brokerage, "stt": stt, "txn": txn, "sebi": sebi, "gst": gst, "stamp": stamp, "total": total}
