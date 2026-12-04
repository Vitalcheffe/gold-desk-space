"""GOLD DESK AI — HuggingFace Space entrypoint.

FastAPI backend serving the desk terminal (static frontend) + a JSON API.
The whole engine runs keyless: GC=F candles via Yahoo, spot via gold-api.com,
macro via Yahoo quotes. Paper intelligence only — no orders, ever.
"""
from __future__ import annotations

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import data as d
from . import engine
from . import indicators
from . import journal

STATIC = Path(__file__).resolve().parent.parent / "static"
NOW = lambda: datetime.now(timezone.utc)  # noqa: E731

app = FastAPI(title="Gold Desk AI", version="1.0")


def _sess_state() -> dict:
    h = NOW().hour * 60 + NOW().minute
    if h >= 22 * 60 or h < 7 * 60:
        s = "ASIA"
    elif h < 13 * 60:
        s = "LONDON"
    elif h < 17 * 60:
        s = "LONDON×NY"
    elif h < 21 * 60:
        s = "NEW YORK"
    else:
        s = "CLOSE"
    return s


@app.get("/api/overview")
def overview() -> dict:
    mkt = d.candles()
    spot, src = d.spot_price()
    prev = mkt["tf"]["d1"][-1]["c"] if len(mkt["tf"]["d1"]) >= 1 else None
    chg = (spot / prev - 1.0) * 100 if spot and prev else None
    return {"spot": round(spot, 2) if spot else None,
            "spot_source": src,
            "day_chg_pct": round(chg, 2) if chg is not None else None,
            "prev_close": prev,
            "session": _sess_state(),
            "server_time": NOW().isoformat(),
            "fetched_at": mkt["fetched_at"],
            "meta": mkt["meta"],
            "bars": {tf: len(v) for tf, v in mkt["tf"].items()}}


@app.get("/api/candles")
def get_candles(tf: str = "h1") -> JSONResponse:
    if tf not in ("m15", "h1", "h4", "d1"):
        return JSONResponse({"error": "tf must be m15|h1|h4|d1"}, status_code=400)
    try:
        mkt = d.candles()
        bars = mkt["tf"][tf][-400:]
        return JSONResponse({"tf": tf, "fetched_at": mkt["fetched_at"],
                            "meta": mkt["meta"], "bars": bars})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"data unavailable: {e}"}, status_code=503)


@app.get("/api/signals")
def get_signals() -> JSONResponse:
    try:
        return JSONResponse(engine.scan())
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"engine failed: {e}"}, status_code=503)


@app.get("/api/backtest")
def get_backtest() -> JSONResponse:
    try:
        return JSONResponse(engine.backtest())
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"backtest failed: {e}"}, status_code=503)


@app.get("/api/indicators")
def get_indicators() -> JSONResponse:
    try:
        return JSONResponse(indicators.compute())
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"indicators failed: {e}"}, status_code=503)


@app.get("/api/macro")
def get_macro() -> JSONResponse:
    try:
        return JSONResponse(d.macro())
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"macro failed: {e}"}, status_code=503)


@app.get("/api/methods")
def get_methods() -> dict:
    return {"methods": engine.methods_meta(),
            "rules": {"categories": ["research", "experimental", "validated"],
                      "promotion": "walk-forward proof only, never manual",
                      "partials": "TP1/TP2/TP3 = 50/30/20",
                      "r_unit": "R = SL distance of entry"}}


@app.get("/api/money")
def get_money() -> dict:
    """Deep 8-year proof layer: Dukascopy XAUUSD spot BID H1 (2018-2026)
    replayed through the verbatim engine, with t-tests, survivor portfolio,
    friction math and the go-live gates. Embedded snapshot, labeled by date.
    Dataset: kaggle.com/datasets/aminehrc/gold-desk-ai-xauusd-deep-walkforward
    """
    deep = Path(__file__).resolve().parent / "deep_stats.json"
    try:
        return json.loads(deep.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"error": f"money data unavailable: {e}"}


@app.get("/api/journal")
def get_journal() -> JSONResponse:
    """Live forward track record: actives, closed rows, event ticker.
    Each call also advances the journal through the newest closed bars
    (throttled internally); the raw record is mirrored to the public
    HF dataset VitalCheffe/gold-desk-journal."""
    try:
        tick = journal.tick()
        out = journal.get()
        out["tick"] = tick
        return JSONResponse(out)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"journal failed: {e}"}, status_code=503)


@app.get("/api/performance")
def get_performance() -> JSONResponse:
    """The G3 instrument: live stats, equity curves in R, per-method table
    and the gate meters (G3 live-paper days, G4 net expectancy after
    friction). Live rows only count toward the gates — warm-up replay rows
    are labelled context, never proof."""
    try:
        journal.tick()
        return JSONResponse(journal.performance())
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"performance failed: {e}"},
                            status_code=503)


@app.post("/api/subscribe")
def subscribe(payload: dict) -> JSONResponse:
    """Lead capture: email + optional note -> PRIVATE dataset
    VitalCheffe/gold-desk-waitlist. Stored nowhere public, never shared."""
    try:
        res = journal.subscribe(str(payload.get("email") or ""),
                                str(payload.get("note") or ""))
        return JSONResponse(res, status_code=200 if res.get("ok") else 400)
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"ok": False, "error": f"subscribe failed: {e}"},
                            status_code=500)


@app.get("/api/predictions")
def get_predictions() -> JSONResponse:
    """Honest predictions: the naive baseline, published as-is.

    Desk rule: no model is published until it beats the naive in
    chronological validation. T+1/T+2 naive = today's close, with a
    95% band from 20-day realized vol.
    """
    try:
        mkt = d.candles()
        d1 = mkt["tf"]["d1"]
        if len(d1) < 25:
            return JSONResponse({"error": "not enough daily history"})
        closes = [b["c"] for b in d1]
        last = closes[-1]
        sd20 = math.sqrt(sum((x - (sum(closes[-20:]) / 20)) ** 2
                              for x in closes[-20:]) / 20)
        band = 1.96 * sd20
        return JSONResponse({
            "as_of": d1[-1]["t"][:10], "last_close": round(last, 2),
            "model": "naive (last close) — the desk's honest baseline",
            "t1": {"point": round(last, 2),
                   "lo": round(last - band, 2), "hi": round(last + band, 2)},
            "t2": {"point": round(last, 2),
                   "lo": round(last - 1.96 * sd20 * math.sqrt(2), 2),
                   "hi": round(last + 1.96 * sd20 * math.sqrt(2), 2)},
            "sigma20": round(sd20, 2),
            "note": "No model currently beats the naive in walk-forward "
                    "validation, so the naive is what gets published. "
                    "That is the rule, not a limitation of the UI."})
    except Exception as e:  # noqa: BLE001
        return JSONResponse({"error": f"predictions failed: {e}"}, status_code=503)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "at": NOW().isoformat()}


app.mount("/", StaticFiles(directory=str(STATIC), html=True), name="static")


def _main() -> None:  # local dev entry
    import uvicorn
    uvicorn.run(app, host="0.0.0.0",
                port=int(os.environ.get("PORT", 7860)))


if __name__ == "__main__":
    _main()
