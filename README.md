---
title: Gold Desk AI
emoji: 🪙
colorFrom: yellow
colorTo: gray
sdk: docker
app_port: 7860
pinned: true
license: mit
short_description: XAU/USD signal engine — 13 methods, walk-forward proofs
---

# GOLD DESK AI — XAU/USD intelligence terminal

A live gold trading desk that shows **the whole research engine**, not just a chart:

- **Live spot + candles** (M15 / H1 / H4 / D1) — COMEX `GC=F` candles shifted to the gold spot by a measured basis (Yahoo chart v8, keyless), spot from gold-api.com. Provenance is always displayed, never hidden.
- **Signal engine** — 13 independent hunting methods (price-action, breakout, reversal, structure, session, liquidity, volatility, momentum, macro, seasonality) scanning the last **closed** bars. No half-formed candles, ever.
- **Walk-forward proofs** — every method's stats come from chronological replays where the method never sees the bar it is evaluated on; SL is counted first when a bar touches both SL and TP; partials 50/30/20. The scoreboard shows both the desk's archive replay and a live re-run on the currently loaded window.
- **Honest categories** — research → experimental → validated. Promotion happens only on walk-forward proof, never by hand.
- **Indicator panel** — 20+ live indicators (trend, momentum, volatility, structure, session, statistics, seasonality, macro cross-asset).
- **Macro strip** — DXY, US 10Y, silver, gold/silver ratio, S&P 500, BTC.
- **Naive prediction** — T+1/T+2 with a 95% band. No model is published until it beats the naive in validation; until then the naive *is* the prediction. That is the rule, not a UI limitation.

**Paper intelligence only.** No orders are ever sent; no capital is at risk.

## The same engine, three independent proofs

- **This Space** — live replay in the browser (2y of H1 + 60d of M15, ~2,800 closed signals)
- **GitHub** — the full source: https://github.com/VitalCheffe/gold-desk-space
- **Kaggle** — the same walk-forward re-run in the cloud, with signal-level CSV output: https://www.kaggle.com/code/aminehrc/gold-desk-ai-xau-usd-walk-forward-signal-engine

Local dry-run, HF Space and the Kaggle kernel all reproduce the same table (e.g. structure-shift: n=520, mean R +0.085, TP1 72%) — the engine is deterministic and the proof does not depend on where it runs.

Built as the public terminal of the private Gold Desk research project.
