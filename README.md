---
title: Gold Desk AI
emoji: 🪙
colorFrom: yellow
colorTo: gray
sdk: docker
app_port: 7860
pinned: true
license: mit
short_description: XAU/USD signal engine — live track record journal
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
- **Live track record — the forward journal.** Every signal the engine fires from boot onward is recorded the moment it appears on a closed bar and advanced bar-by-bar with the exact replay rules (SL first, partial TPs 50/30/20, timeout) until it closes and banks its R. The previous 30 days are shown as a labelled *warm-up replay* — context, never counted as live proof. The raw record is mirrored to the public dataset [`VitalCheffe/gold-desk-journal`](https://huggingface.co/datasets/VitalCheffe/gold-desk-journal) so it survives restarts and anyone can verify it. The journal **is the G3 gate meter**: it measures live paper days (0 → 30) and net expectancy after friction in real time — the two gates that decide when real money starts.
- **Signal list (beta)** — an email waitlist captured through the Space, stored in a **private** dataset, for the moment the gates open.

**Paper intelligence only.** No orders are ever sent; no capital is at risk.

## The same engine, three independent proofs

- **This Space** — live replay in the browser (2y of H1 + 60d of M15, ~2,800 closed signals)
- **GitHub** — the full source: https://github.com/VitalCheffe/gold-desk-space
- **Kaggle** — the same walk-forward re-run in the cloud, with signal-level CSV output: https://www.kaggle.com/code/aminehrc/gold-desk-ai-xau-usd-walk-forward-signal-engine

Local dry-run, HF Space and the Kaggle kernel all reproduce the same table (e.g. structure-shift: n=520, mean R +0.085, TP1 72%) — the engine is deterministic and the proof does not depend on where it runs.

Built as the public terminal of the private Gold Desk research project.

## The money question — the 8-year deep proof (Dec 2026)

New panel: **"The money question — 8-year deep proof."** The same engine,
verbatim, replayed over **8 years of XAU/USD spot BID H1 candles**
(Dukascopy public datafeed, 47,266 bars, 2018-12 → 2026-11) — a deeper and
deliberately different data layer than the 2y GC=F window, labeled and never
mixed. What it shows, honestly:

- **No net tradeable edge today.** Over 8 years and 7,666 closed signals no
  method is positive at statistical significance. Best candidate:
  macro-alignment +0.056 R (n=707, t=1.44). structure-shift is
  regime-dependent (positive 2022/2025/2026, flat overall).
- **Four methods are falsified** over 8 years (mean R < 0 with t < −1.6):
  range-reversion, macd-flip, rsi-divergence, rsi-div-tight.
- **Friction math from the desk's own cost constants:** at $10k equity and
  0.5% risk, friction is 5.8% of R per trade; the survivors' net expectancy
  is −0.04 R/trade ≈ −$60/month. P(a 30-trade series is positive) = 55% —
  a coin flip.
- **The four measured go-live gates** (falsification → regime filter →
  30-day live paper series → net expectancy > 0): all closed today, and the
  machine re-measures them every day. Real money starts only when they open,
  at 0.5% risk per trade, never above 1%.

Signal-level data behind this panel:
https://www.kaggle.com/datasets/aminehrc/gold-desk-ai-xauusd-deep-walkforward

## The forward journal (Dec 2026)

The 8-year panel measures the engine's *history*; the **forward journal** measures
its *now*. Every signal is timestamped at birth (closed-bar scan), tracked through
its life (MFE/MAE, TP legs) and closed under the same discipline as the replays.
Cumulative R is banked row by row and pushed to the public dataset above —
the desk's own claim, verifiable by anyone, from a cold start to any day you check.

The two gates it meters live: **G3** (30 days of live paper, net positive after
friction) and **G4** (net expectancy per trade > 0.058 R friction). The day both
open alongside G1/G2, the waitlist gets its one email — and the machine, not a
promise, made that call.
