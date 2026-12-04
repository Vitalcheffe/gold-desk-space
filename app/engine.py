"""GOLD DESK — signal engine for the Space.

Faithful port of the desk's src/signals.py engine: same 12 hunting
methods (imported verbatim from signal_methods.py), same evaluation
(SL first when ambiguous, partial TPs 50/30/20, timeout), same stats
(_stats_of). Two layers:

  scan()        — candidates on the latest CLOSED bars (live view)
  backtest()    — walk-forward replay over the fetched window (live proof)

The archive numbers (methods_db.json) come from the desk's own replay on
5000-bar history — labelled as such in the UI, never mixed with these.
"""
from __future__ import annotations

import bisect
import json
from datetime import datetime, timezone
from pathlib import Path

from . import signal_methods as sm
from .data import candles, daily_for_engine

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731
PARTIALS = (0.50, 0.30, 0.20)
TF_MIN = {"m15": 15, "h1": 60, "h4": 240, "d1": 1440}

METHODS_DB = json.loads((Path(__file__).parent / "methods_db.json").read_text())

BT_CACHE: dict = {}          # per (tf, window-hash) walk-forward results
SCAN_CACHE: dict = {}


# ── evaluation (ported verbatim from signals.py) ────────────────
def _finalize(sig: dict) -> None:
    long_ = sig["dir"] == "long"
    sgn = 1.0 if long_ else -1.0
    entry, risk = sig["entry"], sig["risk"]
    tps = [sig["tp1"], sig["tp2"], sig["tp3"]]
    hits = set(sig.get("tp_hits", []))
    r = 0.0
    for k, w in enumerate(PARTIALS):
        if k + 1 in hits:
            r += w * sgn * (tps[k] - entry) / risk
        elif sig["result"] == "sl":
            r += w * -1.0
        else:
            r += w * sgn * (sig["exit"] - entry) / risk
    sig["r"] = round(r, 3)
    sig["mfe_r"] = round(sgn * sig.get("mfe", 0.0) / risk, 2)
    sig["mae_r"] = round(-sgn * sig.get("mfe", 0.0) / risk, 2)


def advance(sig: dict, bars: list[dict]) -> bool:
    """Advance a signal through later bars; True when it closes."""
    if sig.get("status") != "active":
        return False
    long_ = sig["dir"] == "long"
    entry, sl, risk = sig["entry"], sig["sl"], sig["risk"]
    tps = [sig["tp1"], sig["tp2"], sig["tp3"]]
    legs_open = [k + 1 not in sig.get("tp_hits", []) for k in range(3)]
    mfe, mae = sig.get("mfe", 0.0), sig.get("mae", 0.0)
    for b in bars:
        if b["t"] <= sig.get("last_seen", ""):
            continue
        sig["bars_elapsed"] = sig.get("bars_elapsed", 0) + 1
        if long_:
            mfe = max(mfe, b["h"] - entry)
            mae = min(mae, b["l"] - entry)
        else:
            mfe = min(mfe, b["h"] - entry)
            mae = max(mae, b["l"] - entry)
        sig["mfe"], sig["mae"] = round(mfe, 2), round(mae, 2)
        sgn = 1.0 if long_ else -1.0
        sig["mfe_r"] = round(sgn * mfe / risk, 2)
        sig["mae_r"] = round(-sgn * mae / risk, 2)
        sig["last_seen"] = b["t"]
        closed = False
        if (long_ and b["l"] <= sl) or (not long_ and b["h"] >= sl):
            sig["status"], sig["result"] = "closed", "sl"
            sig["exit"], sig["exit_time"] = sl, b["t"]
            closed = True
        else:
            for k in range(3):
                if legs_open[k] and ((long_ and b["h"] >= tps[k])
                                     or (not long_ and b["l"] <= tps[k])):
                    legs_open[k] = False
                    hits = sig.setdefault("tp_hits", [])
                    if k + 1 not in hits:
                        hits.append(k + 1)
            if not any(legs_open):
                sig["status"], sig["result"] = "closed", "tp3"
                sig["exit"], sig["exit_time"] = tps[2], b["t"]
                closed = True
            elif sig["bars_elapsed"] >= sig["max_bars"]:
                sig["status"], sig["result"] = "closed", "timeout"
                sig["exit"], sig["exit_time"] = b["c"], b["t"]
                closed = True
        if closed:
            _finalize(sig)
            return True
    return False


def _stats_of(signals: list[dict]) -> dict | None:
    closed = [s for s in signals if s.get("status") == "closed"]
    if not closed:
        return None
    rs = sorted(closed, key=lambda s: s.get("created_bar", ""))
    r_vals = [s["r"] for s in rs]
    half = len(r_vals) // 2
    return {
        "n": len(closed),
        "mean_r": round(sum(r_vals) / len(r_vals), 3),
        "median_r": round(r_vals[len(r_vals) // 2], 3),
        "tp1_rate": round(sum(1 for s in closed if 1 in s.get("tp_hits", []))
                          / len(closed), 3),
        "win_rate": round(sum(1 for r in r_vals if r > 0) / len(r_vals), 3),
        "avg_mfe_r": round(sum(s.get("mfe_r", 0) for s in closed) / len(closed), 2),
        "avg_mae_r": round(sum(s.get("mae_r", 0) for s in closed) / len(closed), 2),
        "avg_bars": round(sum(s.get("bars_elapsed", 0) for s in closed) / len(closed), 1),
        "halves": [round(sum(r_vals[:half]) / max(half, 1), 3),
                   round(sum(r_vals[half:]) / max(len(r_vals) - half, 1), 3)],
        "by_dir": {d: sum(1 for s in closed if s["dir"] == d)
                   for d in ("long", "short")},
    }


# ── macro context (ported: DailyMom5 / WeekdayStats) ────────────
class DailyMom5:
    def __init__(self, bars: list[dict]):
        self.dates = [b["t"] for b in bars]
        self.closes = [b["c"] for b in bars]

    def mom5_before(self, date: str) -> float | None:
        j = bisect.bisect_left(self.dates, date) - 1
        if j < 5:
            return None
        c1, c5 = self.closes[j], self.closes[j - 5]
        return 100.0 * (c1 / c5 - 1.0) if c5 else None


class WeekdayStats:
    def __init__(self, bars: list[dict]):
        self.dates = [b["t"] for b in bars]
        self.cum: list[dict] = []
        sums = {k: [0.0, 0.0, 0] for k in range(5)}
        for i, b in enumerate(bars):
            if i:
                wd = datetime.strptime(b["t"][:10], "%Y-%m-%d").weekday()
                if wd < 5:
                    r = b["c"] / bars[i - 1]["c"] - 1.0
                    sums[wd][0] += r
                    sums[wd][1] += r * r
                    sums[wd][2] += 1
            self.cum.append({k: list(v) for k, v in sums.items()})

    def stats_before(self, date: str) -> dict | None:
        j = bisect.bisect_left(self.dates, date) - 1
        if j < 250:
            return None
        sums = self.cum[j]
        mean, t = {}, {}
        for wd, (s, s2, n) in sums.items():
            if n < 100:
                continue
            m = s / n
            var = max(s2 / n - m * m, 0.0)
            sd = var ** 0.5
            mean[wd] = m
            t[wd] = m / (sd / n ** 0.5) if sd > 0 else 0.0
        return {"mean": mean, "t": t}


def build_macro() -> dict | None:
    d = daily_for_engine()
    dxy, si, gcf = d.get("dxy"), d.get("si"), d.get("gcf")
    if not (dxy and si and gcf):
        return None
    return {"dxy": DailyMom5(dxy), "si": DailyMom5(si),
            "weekday": WeekdayStats(gcf)}


# ── live scan on the last closed bars ──────────────────────────
def scan() -> dict:
    mkt = candles()
    M = build_macro()
    out = {"scanned_at": NOW().isoformat(),
           "fetched_at": mkt["fetched_at"], "candidates": []}
    for tf in ("m15", "h1"):
        bars = mkt["tf"][tf]
        if len(bars) < 230:
            continue
        S = sm.build_series(bars)
        i = len(bars) - 1                      # last CLOSED bar
        for m in sm.METHODS:
            if m["tf"] != tf:
                continue
            if m.get("needs_macro") and M is None:
                continue
            try:
                cand = m["fn"](S, i, M)
            except Exception:
                continue
            if not cand:
                continue
            db = METHODS_DB.get(m["name"], {})
            stats = db.get("backtest") or {}
            out["candidates"].append({
                **{k: (round(v, 2) if isinstance(v, float) else v)
                   for k, v in cand.items()},
                "tf": tf, "family": m["family"], "desc": m["desc"],
                "category": db.get("category", "research"),
                "bar": bars[i]["t"],
                "method_stats": {k: stats.get(k) for k in
                                 ("n", "mean_r", "tp1_rate", "win_rate",
                                  "avg_mfe_r", "avg_mae_r", "avg_bars")},
            })
    # would-be continuation of any open candidate is NOT simulated here —
    # the Space shows setups as they appear on closed bars only.
    out["macro_ok"] = M is not None
    return out


# ── walk-forward replay over the fetched window ────────────────
def backtest() -> dict:
    mkt = candles()
    M = build_macro()
    # hour-granular key: the replayed history only changes when bars roll
    win_key = (mkt["fetched_at"][:13],)
    if win_key in BT_CACHE:
        return BT_CACHE[win_key]
    out = {"ran_at": NOW().isoformat(), "tf": {}, "window_bars": {}}
    raw: dict = {}
    for tf in ("m15", "h1"):
        bars = mkt["tf"][tf]
        n = len(bars)
        out["window_bars"][tf] = n
        if n < 260:
            out["tf"][tf] = {}
            continue
        S = sm.build_series(bars)
        last_fired: dict[str, int] = {}
        busy_until: dict[str, int] = {}
        sigs: list[dict] = []
        for i in range(210, n - 1):
            for m in sm.METHODS:
                if m["tf"] != tf:
                    continue
                if i < busy_until.get(m["name"], 0):
                    continue
                lf = last_fired.get(m["name"])
                if lf is not None and i - lf < m["cooldown"]:
                    continue
                if m.get("needs_macro") and M is None:
                    continue
                try:
                    cand = m["fn"](S, i, M)
                except Exception:
                    continue
                if not cand:
                    continue
                sig = {"id": f"W{tf[:2]}{i:04d}", "method": cand["method"],
                       "tf": tf, "dir": cand["dir"], "entry": cand["entry"],
                       "sl": cand["sl"], "tp1": cand["tp1"], "tp2": cand["tp2"],
                       "tp3": cand["tp3"], "risk": cand["risk"],
                       "created_bar": bars[i]["t"], "last_seen": bars[i]["t"],
                       "max_bars": m["max_bars"], "bars_elapsed": 0,
                       "mfe": 0.0, "mae": 0.0, "tp_hits": [],
                       "status": "active"}
                if not advance(sig, bars[i + 1:]):   # window cut → dropped
                    continue
                sigs.append(sig)
                last_fired[m["name"]] = i
                busy_until[m["name"]] = i + max(sig["bars_elapsed"], m["cooldown"])
        stats: dict = {}
        for m in sm.METHODS:
            if m["tf"] != tf:
                continue
            rows = [s for s in sigs if s["method"] == m["name"]]
            stats[m["name"]] = _stats_of(rows)
        out["tf"][tf] = stats
        raw[tf] = sigs
    out["closed_signals"] = {tf: len(v) for tf, v in raw.items()}
    BT_CACHE.clear()
    BT_CACHE[win_key] = out
    return out


DESC_EN = {
    "pullback-zone": "H1 trend + pullback into an H1 liquidity zone + M15 reaction",
    "donchian-breakout": "close beyond the 20-bar channel with range expansion",
    "range-reversion": "extreme 20-bar z-score + extreme RSI, mean reversion",
    "structure-shift": "break of structure: close beyond the last confirmed swing",
    "session-play": "Asian-range break at London or pre-open at NY",
    "round-level": "sweep of a round level (25/50) then resumption the other side",
    "squeeze-release": "volatility compression (low bandwidth percentile) then expansion",
    "macd-flip": "MACD histogram flip aligned with the EMA trend",
    "rsi-divergence": "price/RSI divergence over 20 bars",
    "rsi-div-tight": "same RSI divergence, TPs anchored to risk (0.75/1.5/2.25 R)",
    "nr7-expansion": "narrowest bar in 7 then directional expansion",
    "macro-alignment": "DXY and silver aligned (5d) + gold on the right side of EMA20",
    "seasonal-day": "weekday with a strong average return (t>=1.8, 20y) at London",
}


def methods_meta() -> list[dict]:
    out = []
    for m in sm.METHODS:
        db = METHODS_DB.get(m["name"], {})
        bt = db.get("backtest") or {}
        out.append({"name": m["name"], "tf": m["tf"], "family": m["family"],
                    "desc": DESC_EN.get(m["name"], m["desc"]),
                    "category": db.get("category", "research"),
                    "since": db.get("since"), "needs_macro": bool(m.get("needs_macro")),
                    "max_bars": m["max_bars"], "cooldown": m["cooldown"],
                    "archive_backtest": bt})
    return out
