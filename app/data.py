"""GOLD DESK — market data layer for the Space.

Keyless by design: COMEX GC=F candles via Yahoo chart v8 + spot XAU anchor
from gold-api.com, shifted to spot by a constant basis measured at fetch
(same approach, same honesty as the desk's src/fetch.py fallback).

Everything cached in-process: intraday 60 s, spot 10 s, macro 300 s.
Sources are always reported — never hidden.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

UA = "Mozilla/5.0 (X11; Linux x86_64) GoldDeskSpace/1.0"
NOW = lambda: datetime.now(timezone.utc)  # noqa: E731

_lock = threading.Lock()
_cache: dict = {}


def _http_json(url: str, timeout: int = 25) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


# ── candles (Yahoo chart v8) ────────────────────────────────────
def _yf_candles(symbol: str, interval: str, rng: str,
                drop_forming: bool = True) -> list[dict]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(symbol, safe='')}?interval={interval}&range={rng}")
    d = _http_json(url)
    r = (d.get("chart", {}).get("result") or [None])[0]
    if not r:
        raise RuntimeError(f"Yahoo empty for {symbol}")
    ts = r.get("timestamp") or []
    q = r["indicators"]["quote"][0]
    rows = []
    for i, t in enumerate(ts):
        o, h, l, c = (q["open"][i], q["high"][i], q["low"][i], q["close"][i])
        v = q["volume"][i] if q.get("volume") else None
        if None in (o, h, l, c):
            continue
        rows.append({"t": datetime.fromtimestamp(t, tz=timezone.utc)
                     .strftime("%Y-%m-%d %H:%M:%S"),
                     "ts": t, "o": float(o), "h": float(h), "l": float(l),
                     "c": float(c), "v": float(v) if v else 0.0})
    rows.sort(key=lambda x: x["ts"])
    if not rows:
        return rows
    if drop_forming:
        iv = {"15m": 900, "1h": 3600, "1d": 86400}.get(interval, 900)
        now_ts = NOW().timestamp()
        closed = [r_ for r_ in rows if r_["ts"] + iv <= now_ts]
        return closed or rows[:-1]
    return rows


def _aggregate_h4(h1: list[dict]) -> list[dict]:
    buckets: dict[int, dict] = {}
    for c in h1:
        b = (c["ts"] // 14400) * 14400
        if b not in buckets:
            buckets[b] = {"ts": b, "o": c["o"], "h": c["h"], "l": c["l"],
                          "c": c["c"], "v": c.get("v", 0.0)}
        else:
            g = buckets[b]
            g["h"] = max(g["h"], c["h"])
            g["l"] = min(g["l"], c["l"])
            g["c"] = c["c"]
            g["v"] = g.get("v", 0.0) + c.get("v", 0.0)
    now_ts = NOW().timestamp()
    out = []
    for b in sorted(buckets):
        g = buckets[b]
        if b + 14400 > now_ts:  # forming bucket dropped
            continue
        out.append({"t": datetime.fromtimestamp(b, tz=timezone.utc)
                    .strftime("%Y-%m-%d %H:%M:%S"), **{k: g[k] for k in
                    ("ts", "o", "h", "l", "c", "v")}})
    return out


def spot_price() -> tuple[float, str]:
    """Live XAU spot (gold-api.com, keyless) with GC=F fallback."""
    key = "spot"
    with _lock:
        if key in _cache and _cache[key]["exp"] > time.time():
            return _cache[key]["v"]
    try:
        d = _http_json("https://api.gold-api.com/price/XAU", timeout=10)
        spot = float(d["price"])
        if 500.0 < spot < 10_000.0:
            with _lock:
                _cache[key] = {"v": (spot, "gold-api.com"),
                               "exp": time.time() + 10}
            return spot, "gold-api.com"
    except Exception:
        pass
    # fallback: latest GC=F close (no cache write — retry next call)
    try:
        bars = _yf_candles("GC=F", "15m", "5d")
        if bars:
            return bars[-1]["c"], "GC=F last (spot feed down)"
    except Exception:
        pass
    return 0.0, "unavailable"


def candles() -> dict:
    """Full market snapshot: m15 (60d) / h1 (2y) / h4 / d1 (10y) bars
    shifted to spot + meta. History depth is the walk-forward's evidence."""
    key = "candles"
    with _lock:
        if key in _cache and _cache[key]["exp"] > time.time():
            return _cache[key]["v"]
    m15 = _yf_candles("GC=F", "15m", "60d")      # ~5.6k bars
    h1 = _yf_candles("GC=F", "1h", "2y")         # ~14.5k bars
    h4 = _aggregate_h4(h1)[-160:]
    d1 = _yf_candles("GC=F", "1d", "10y")         # ~2.5k bars
    spot, src = spot_price()
    basis = (spot - m15[-1]["c"]) if (spot and m15) else 0.0

    def shift(rows):
        return [{"t": r["t"], "o": round(r["o"] + basis, 2),
                 "h": round(r["h"] + basis, 2), "l": round(r["l"] + basis, 2),
                 "c": round(r["c"] + basis, 2),
                 **({"v": r.get("v", 0.0)} if r.get("v") else {})} for r in rows]

    out = {
        "fetched_at": NOW().isoformat(),
        "spot": round(spot, 2) if spot else None,
        "tf": {"m15": shift(m15), "h1": shift(h1),
               "h4": shift(h4), "d1": shift(d1)},
        "meta": {"source": f"GC=F shifted to spot ({src})",
                 "basis": round(basis, 2)},
    }
    with _lock:
        _cache[key] = {"v": out, "exp": time.time() + 60}
    return out


# ── macro quotes (Yahoo, keyless, 5 min cache) ──────────────────
MACRO = [
    ("DXY", "DX-Y.NYB", "Dollar index", 2),
    ("US10Y", "^TNX", "US 10Y yield", 2),
    ("Silver", "SI=F", "Silver oz", 2),
    ("SPX", "^GSPC", "S&P 500", 2),
    ("BTC", "BTC-USD", "Bitcoin", 0),
]


def macro() -> dict:
    key = "macro"
    with _lock:
        if key in _cache and _cache[key]["exp"] > time.time():
            return _cache[key]["v"]
    out = []
    for name, sym, label, ndec in MACRO:
        try:
            url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
                   f"{urllib.parse.quote(sym, safe='')}?interval=1d&range=1mo")
            r = (_http_json(url).get("chart", {}).get("result") or [None])[0]
            m = r.get("meta", {})
            price = m.get("regularMarketPrice") or m.get("previousClose")
            closes = [q for q in r["indicators"]["quote"][0]["close"] if q]
            if price is None and closes:
                price = closes[-1]
            # true daily change vs previous session close — never the
            # month-old chartPreviousClose
            prev = closes[-2] if len(closes) >= 2 else m.get("previousClose")
            chg = (price / prev - 1.0) * 100 if price and prev else None
            out.append({"name": name, "label": label, "price": round(price, ndec),
                        "chg_pct": round(chg, 2) if chg is not None else None})
        except Exception:
            out.append({"name": name, "label": label, "price": None,
                        "chg_pct": None})
    res = {"fetched_at": NOW().isoformat(), "quotes": out}
    with _lock:
        _cache[key] = {"v": res, "exp": time.time() + 300}
    return res


# ── daily series for macro context / weekday stats ─────────────
def daily_for_engine() -> dict:
    """DXY + SI + GC=F daily bars (2 y) for the signal-engine macro context."""
    key = "daily_engine"
    with _lock:
        if key in _cache and _cache[key]["exp"] > time.time():
            return _cache[key]["v"]
    res = {}
    for name, sym in (("dxy", "DX-Y.NYB"), ("si", "SI=F"), ("gcf", "GC=F")):
        try:
            bars = _yf_candles(sym, "1d", "10y", drop_forming=False)
            res[name] = [{"t": b["t"], "c": b["c"]} for b in bars]
        except Exception:
            res[name] = []
    res["fetched_at"] = NOW().isoformat()
    with _lock:
        _cache[key] = {"v": res, "exp": time.time() + 3600}
    return res
