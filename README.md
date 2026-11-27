# Nifty 50 paper trader

Built on the [day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill) repo: the scan, strategy and sizing code is adapted from it for NSE.

Paper-trades the day-trader skill's strategies (HPT and Pivot, from your thesis) on the Nifty 50, and shows every trade with
slippage, Zerodha charges and net P&L. Everything is stored on this Mac. No broker account, no API key.

## Data source (read this first)
The free API you named (`0xramm/Indian-Stock-Market-API`) serves **quotes only**: no candles, no history, no Nifty 50 list, and its
public host is dead (research report: `../reports/Indian Stock Market API review.md`). It wraps Yahoo Finance, so the system calls
Yahoo's chart endpoint directly (15-minute bars for the last ~60 sessions, daily bars) and takes the constituents from NSE's own
`ind_nifty50list.csv`. Personal local use only; do not redistribute the stored data.

## Run it
```bash
cd paper-trader
python3 ptrade.py update           # Nifty 50 list + bars -> data/paper.db (about 3 minutes; Yahoo may 429, it retries)
python3 ptrade.py scan             # latest signals, using the day-trader skill's scan.py
python3 ptrade.py run              # paper-trade the stored data; prints every trade (slippage, brokerage, net P&L)
python3 ptrade.py export           # refresh web/data for the dashboards, CSV per stock in data/csv
open web/index.html                # the dashboards (plain files, no server)
```
`run` options: `--strategy hpt|pivot --risk 1 --slots 5 --max-trades 3 --max-daily-loss 3 --slip 5 --leverage 1 --equity 100000`.
Each run is saved in the database (`runs`, `trades`) and as `data/runs/run_<n>_<strategy>.csv`.

## The three dashboards (all interactive, all open from `web/`)
- **A. Daily trades** (`daily-trades.html`): slider for max trades per day; bars compare 1 to 10.
- **B. Risk per trade** (`risk-per-trade.html`): slider for percent of capital risked per trade; profit and drawdown across risk levels.
- **C. Daily risk, CPR** (`daily-risk.html`): total risk per day plus the thesis' percent-risk sizing; the 19 x 8 risk-by-slots matrix from the thesis (net return, drawdown, efficiency).
- **Nifty 50 charts** (`stocks.html`): a candlestick chart for each of the 50 stocks (15-minute and daily) with the paper trades marked.
Every dashboard shows the trade taken, slippage, brokerage, other Zerodha charges, gross and net P&L, with a CSV download.

## How a paper trade is priced
- Signal on a bar's close, **entry at the next 15-minute bar's open** plus slippage (default 5 bps per side, the thesis value).
- Stop and target come from the strategy (HPT: 2x and 6x ATR). The entry bar's own high/low counts; stop is checked before target; a bar that opens through a level fills at the open. HPT also exits when EMA10 crosses back over EMA35. Everything is flat by 15:15; no entries after 14:45.
- Size = equity x risk% / stop distance, capped at `max position x equity` (default 1x, no leverage), at most N open, M trades a day, and a daily loss stop.
- Charges (Zerodha equity intraday, `costs.py`): brokerage min(Rs 20, 0.03%) per order, STT 0.025% on the sell side, NSE transaction 0.00307%, SEBI Rs 10/crore, GST 18% on brokerage+transaction+SEBI, stamp 0.003% on the buy side. A Rs 1 lakh round trip costs about Rs 82.68. [VERIFY against Zerodha's calculator.]

## Limits
- 60 sessions of 15-minute data is one market regime: good for plumbing, weak as proof. `update` appends, so history grows the longer you keep running it daily.
- Yahoo is unofficial and rate limited; the thesis edge is unproven on NSE (the skill's earlier Nifty 100 backtest was net negative).
- The slippage is an assumption, not measured. The entry bar's range counts here, so results are a bit more conservative than the day-trader skill's older backtest.
- The scan command uses the skill's `scan.py` for signals; the replay uses the same strategy functions with the rules above.
- Tests: `python3 -m pytest tests -q` (needs node for the browser/Python parity test).

## Hosted copy and data notice
The dashboards are published with GitHub Pages from `web/` (a snapshot: it updates only when new data is pushed). The charts use
15-minute and daily price bars from Yahoo Finance, collected for personal research on 2026-08 to 2026-11. No rights in that data are
claimed, and it is shown for illustration only; Yahoo's terms do not clearly allow redistribution, so use your own `ptrade.py update` for anything serious.
The raw database, CSV files and logs are not part of the repo (`/data` is git-ignored). No license is granted: all rights reserved. Paper results are not financial advice.

Runs standalone: `vendor/strategies.py` is the day-trader skill's strategy pool (HPT and Pivot), used when the skill folder is not next to this one.
