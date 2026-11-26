// Run by tests/test_parity.py: feeds the candidate list from stdin to sim.js and prints the summary + first trades as JSON.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
const require = createRequire(import.meta.url);
const sim = require("../web/sim.js");
const input = JSON.parse(readFileSync(0, "utf8"));
const res = sim.simulate(input.cands, input.cfg);
console.log(JSON.stringify({ summary: res.summary, trades: res.trades.map((t) => ({ symbol: t.symbol, qty: t.qty, net: t.net, charges: t.charges, slip: t.slip_inr })) }));
