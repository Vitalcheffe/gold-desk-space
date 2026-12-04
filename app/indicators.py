"""GOLD DESK — live indicator panel for the Space.

A curated subset of the desk's 123-indicator catalog, computed live
from the fetched bars (candle-kind only) + macro quotes. Each entry:
value, state chip (bull/bear/neutral), plain-language reading.
"""
from __future__ import annotations

from datetime import datetime, timezone

from . import signal_methods as sm
from .data import candles, macro

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731


def _pc_rank(xs: list[float], v: float) -> float:
    if not xs:
        return 50.0
    return 100.0 * sum(1 for x in xs if x <= v) / len(xs)


def _add(out: list, name: str, tf: str, family: str, value: str,
         state: str, note: str):
    out.append({"name": name, "tf": tf, "family": family, "value": value,
                "state": state, "note": note})


def compute() -> dict:
    mkt = candles()
    m15 = mkt["tf"]["m15"][-300:]
    h1 = mkt["tf"]["h1"][-600:]
    d1 = mkt["tf"]["d1"]
    out: list[dict] = []
    if h1 and len(h1) > 60:
        S = sm.build_series(h1)
        i = len(h1) - 1
        spot = h1[i]["c"]
        rsi = S["rsi"][i]
        _add(out, "RSI 14", "H1", "momentum", f"{rsi:.1f}",
             "bull" if rsi > 55 else "bear" if rsi < 45 else "neutral",
             "overbought >70 / oversold <30" if rsi > 70 or rsi < 30
             else "mid-range")
        _add(out, "MACD hist", "H1", "momentum", f"{S['macd_hist'][i]:+.2f}",
             "bull" if S["macd_hist"][i] > 0 else "bear",
             "12-26-9 flip vs signal")
        _add(out, "ATR 14", "H1", "volatility", f"{S['atr'][i]:.2f}",
             "neutral", "average true range H1")
        atrs = S["atr"][-200:]
        _add(out, "ATR percentile", "H1", "volatility",
             f"{_pc_rank(atrs[:-1], atrs[-1]):.0f}%",
             "neutral", "rank of current ATR vs last 200 bars")
        bb_bw = S["bb_bw"][i]
        bws = S["bb_bw"][-200:]
        _add(out, "BB bandwidth", "H1", "volatility",
             f"{bb_bw:.3f} ({_pc_rank(bws[:-1], bws[-1]):.0f}%ile)",
             "neutral", "squeeze <20 %ile, expansion >80 %ile")
        pb = (spot - S["bb_lo"][i]) / max(S["bb_up"][i] - S["bb_lo"][i], 1e-9)
        _add(out, "Bollinger %b", "H1", "bands", f"{pb:.2f}",
             "bull" if pb > 0.8 else "bear" if pb < 0.2 else "neutral",
             "position inside 20-2 bands")
        _add(out, "EMA 20", "H1", "trend", f"{S['ema20'][i]:.2f}",
             "bull" if spot > S["ema20"][i] else "bear",
             f"spot {'above' if spot > S['ema20'][i] else 'below'} EMA 20")
        _add(out, "EMA 50", "H1", "trend", f"{S['ema50'][i]:.2f}",
             "bull" if spot > S["ema50"][i] else "bear",
             f"spot {'above' if spot > S['ema50'][i] else 'below'} EMA 50")
        if i >= 200:
            ema200 = sm._ema_series([b["c"] for b in h1], 200)[i]
            _add(out, "EMA 200", "H1", "trend", f"{ema200:.2f}",
                 "bull" if spot > ema200 else "bear",
                 "long regime line")
        d_hi, d_lo = S["d_hi"][i], S["d_lo"][i]
        if d_hi and d_lo:
            pos = (spot - d_lo) / max(d_hi - d_lo, 1e-9)
            _add(out, "Donchian 20 pos", "H1", "structure", f"{pos * 100:.0f}%",
                 "bull" if pos > 0.8 else "bear" if pos < 0.2 else "neutral",
                 f"20-bar range {d_lo:.0f}–{d_hi:.0f}")
        _add(out, "z-score 20", "H1", "statistics", f"{S['z20'][i]:+.2f}",
             "bear" if S["z20"][i] > 2 else "bull" if S["z20"][i] < -2 else "neutral",
             "stretch vs 20-bar mean")
        swings_hi = [x for x in S["swing_hi"] if x]
        swings_lo = [x for x in S["swing_lo"] if x]
        if swings_hi and swings_lo:
            hh = swings_hi[-1][0] > swings_hi[-2][0] if len(swings_hi) > 1 else True
            hl = swings_lo[-1][0] > swings_lo[-2][0] if len(swings_lo) > 1 else True
            _add(out, "Structure", "H1", "structure",
                 "HH+HL" if hh and hl else "mixed",
                 "bull" if hh and hl else "neutral",
                 "fractal swings 3/3")
    if m15 and len(m15) > 100:
        c = m15[-1]["c"]
        rng = [b["h"] - b["l"] for b in m15[-100:]]
        nr7 = rng[-1] == min(rng[-7:])
        _add(out, "NR7", "M15", "volatility", "yes" if nr7 else "no",
             "neutral", "narrowest range in 7 bars")
        day = [b for b in m15 if b["t"][:10] == m15[-1]["t"][:10]]
        if day:
            o, h, l = day[0]["o"], max(b["h"] for b in day), min(b["l"] for b in day)
            _add(out, "Day position", "M15", "session", f"{(c - l) / max(h - l, 1e-9) * 100:.0f}%",
                 "bull" if c > (h + l) / 2 else "bear",
                 f"today {l:.0f}–{h:.0f}")
    if d1 and len(d1) > 60:
        closes = [b["c"] for b in d1]
        spot_d = closes[-1]
        hi52 = max(b["h"] for b in d1[-260:])
        lo52 = min(b["l"] for b in d1[-260:])
        _add(out, "52-week pos", "D1", "trend",
             f"{(spot_d - lo52) / max(hi52 - lo52, 1e-9) * 100:.0f}%",
             "bull" if spot_d > (hi52 + lo52) / 2 else "bear",
             f"52w {lo52:.0f}–{hi52:.0f}")
        _add(out, "Drawdown from high", "D1", "risk",
             f"{(spot_d / hi52 - 1) * 100:.1f}%",
             "bear" if spot_d / hi52 - 1 < -0.05 else "neutral",
             "distance to 52w high")
        rsi_d = sm._rsi_series(closes, 14)[-1]
        _add(out, "RSI 14 daily", "D1", "momentum", f"{rsi_d:.1f}",
             "bull" if rsi_d > 55 else "bear" if rsi_d < 45 else "neutral",
             "daily momentum")
        mom20 = (closes[-1] / closes[-21] - 1) * 100 if len(closes) > 21 else 0
        _add(out, "Momentum 20d", "D1", "trend", f"{mom20:+.1f}%",
             "bull" if mom20 > 0 else "bear", "1-month drift")
        import math as _m
        sd20 = (_m.sqrt(sum((x - (sum(closes[-20:]) / 20)) ** 2 for x in closes[-20:]) / 20)
                * _m.sqrt(252)) if len(closes) > 20 else 0.0
        _add(out, "Annualized vol", "D1", "volatility", f"{sd20 / spot_d * 100:.0f}%",
             "neutral", "20-day realized vol")
        # weekday seasonality (expansive)
        wd_ret: dict[int, list[float]] = {}
        for k in range(1, len(d1)):
            wd = datetime.strptime(d1[k]["t"][:10], "%Y-%m-%d").weekday()
            wd_ret.setdefault(wd, []).append(d1[k]["c"] / d1[k - 1]["c"] - 1)
        today_wd = NOW().weekday()
        if today_wd in wd_ret and len(wd_ret[today_wd]) > 20:
            m = sum(wd_ret[today_wd]) / len(wd_ret[today_wd])
            _add(out, "Weekday effect", "D1", "seasonality", f"{m * 100:+.2f}%/day",
                 "bull" if m > 0.001 else "bear" if m < -0.001 else "neutral",
                 f"avg {len(wd_ret[today_wd])} same weekdays")
    # macro cross-asset
    mq = macro()["quotes"]
    q = {x["name"]: x for x in mq}
    spot_live = mkt.get("spot")
    if q.get("Silver", {}).get("price") and spot_live:
        _add(out, "Gold/Silver ratio", "macro", "macro",
             f"{spot_live / q['Silver']['price']:.1f}",
             "bull" if spot_live / q["Silver"]["price"] > 90 else "neutral",
             ">90 historically stretched")
    if q.get("DXY", {}).get("price"):
        _add(out, "DXY 1d", "macro", "macro",
             f"{q['DXY'].get('chg_pct', 0):+.1f}%",
             "bear" if (q["DXY"].get("chg_pct") or 0) > 0 else "bull",
             "gold usually inverse to dollar")
    if q.get("US10Y", {}).get("price"):
        _add(out, "US 10Y yield", "macro", "rates",
             f"{q['US10Y']['price']:.2f}%",
             "bear" if (q["US10Y"].get("chg_pct") or 0) > 0.5 else "neutral",
             "real-yield pressure on gold")
    return {"computed_at": NOW().isoformat(), "fetched_at": mkt["fetched_at"],
            "n_indicators": len(out), "indicators": out}
