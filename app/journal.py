"""GOLD DESK — live forward journal (the G3 instrument).

The track record that measures the forward walk: every signal the engine
fires from boot onward is recorded the moment it appears (origin=live) and
advanced bar by bar through advance() — the exact evaluation of the replays
(SL first, partial TPs 50/30/20, timeout) — until it closes and its R is
banked.

Warm-up: on first boot the last 30 days are replayed and banked as
origin=replay so the curve is not empty on day one. Replay rows are labelled
everywhere — they are context, never counted as live proof.

Persistence: local file + PUBLIC HF dataset VitalCheffe/gold-desk-journal
(the raw record, visitor-verifiable) so the journal survives container
restarts. The waitlist lives in a PRIVATE dataset
VitalCheffe/gold-desk-waitlist — emails are PII, never public, never pushed
anywhere else.

Paper intelligence only. No orders, no accounts, no advice.
"""
from __future__ import annotations

import bisect
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import engine
from . import signal_methods as sm
from .data import candles

NOW = lambda: datetime.now(timezone.utc)  # noqa: E731
LOCK = threading.RLock()

STATE: dict | None = None          # the journal (public record)
WAIT: list | None = None           # the waitlist (private)
LAST_TICK = 0.0
LAST_PUSH = 0.0
MIN_TICK_S = 240.0                 # one scan pass max every 4 min
MIN_PUSH_S = 600.0                  # dataset commits at most every 10 min

FRICTION_R = 0.058                  # desk cost constants: 5.8% of R at
G3_DAYS = 30                        # 0.5% risk / $10k equity (deep layer)
MAX_CLOSED = 800                    # rows kept (bounded file)
MAX_EVENTS = 400

JOURNAL_REPO = "VitalCheffe/gold-desk-journal"    # public track record
WAITLIST_REPO = "VitalCheffe/gold-desk-waitlist"  # private leads
REMOTE = os.environ.get("JOURNAL_NO_REMOTE", "") != "1"

DIR = Path(os.environ.get("JOURNAL_DIR", "/tmp/gold-desk"))
DIR.mkdir(parents=True, exist_ok=True)
JFILE = DIR / "journal.json"
WFILE = DIR / "waitlist.json"

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


# ── HF dataset sync ────────────────────────────────────────────
def _api():
    if not REMOTE:
        return None
    tok = os.environ.get("HF_TOKEN") or os.environ.get("HF_API_TOKEN")
    if not tok:
        return None
    try:
        from huggingface_hub import HfApi
        return HfApi(token=tok)
    except Exception:  # noqa: BLE001
        return None


def _pull(repo: str, fname: str):
    api = _api()
    if not api:
        return None
    try:
        from huggingface_hub import hf_hub_download
        p = hf_hub_download(repo_id=repo, filename=fname,
                            repo_type="dataset", token=api.token)
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _push(repo: str, path: Path, fname: str, private: bool, msg: str) -> bool:
    api = _api()
    if not api:
        return False
    try:
        api.create_repo(repo_id=repo, repo_type="dataset", private=private,
                        exist_ok=True)
        api.upload_file(path_or_fileobj=str(path), path_in_repo=fname,
                        repo_id=repo, repo_type="dataset",
                        commit_message=msg)
        return True
    except Exception:  # noqa: BLE001
        return False


# ── state helpers ──────────────────────────────────────────────
def _event(j: dict, sig: dict, kind: str) -> None:
    ev = {"at": NOW().isoformat(), "kind": kind, "id": sig["id"],
          "method": sig["method"], "dir": sig["dir"], "tf": sig["tf"],
          "origin": sig.get("origin", "live")}
    if kind == "close":
        ev["result"] = sig.get("result")
        ev["r"] = sig.get("r")
    j["events"] = (j.get("events") or [])[-MAX_EVENTS + 1:] + [ev]


def _mk_sig(cand: dict, tf: str, m: dict, bar: dict, seq: int,
            origin: str) -> dict:
    t = bar["t"]
    ts = datetime.strptime(t, "%Y-%m-%d %H:%M:%S") \
        .replace(tzinfo=timezone.utc).timestamp()
    return {
        "id": ("L-%06d" if origin == "live" else "W-%06d") % seq,
        "method": cand["method"], "tf": tf, "dir": cand["dir"],
        "entry": cand["entry"], "sl": cand["sl"], "risk": cand["risk"],
        "tp1": cand["tp1"], "tp2": cand["tp2"], "tp3": cand["tp3"],
        "why": cand.get("why", ""),
        "created_bar": t, "created_ts": ts, "last_seen": t,
        "max_bars": m["max_bars"], "bars_elapsed": 0,
        "mfe": 0.0, "mae": 0.0, "tp_hits": [],
        "status": "active", "origin": origin,
    }


def _save() -> None:
    if STATE is not None:
        JFILE.write_text(json.dumps(STATE), encoding="utf-8")
    if WAIT is not None:
        WFILE.write_text(json.dumps(WAIT), encoding="utf-8")


def _trim() -> None:
    """Bound the journal: keep every live row, trim replay rows first."""
    if STATE is None:
        return
    closed = [s for s in STATE["signals"] if s.get("status") == "closed"]
    if len(closed) > MAX_CLOSED:
        keep = set(s["id"] for s in closed[-MAX_CLOSED:])
        STATE["signals"] = [s for s in STATE["signals"]
                             if s.get("status") == "active" or s["id"] in keep]


# ── bootstrap: replay the last 30 days as warm-up rows ──────────
def _bootstrap(mkt: dict) -> dict:
    j = {"live_since": NOW().isoformat(), "bootstrapped_at": NOW().isoformat(),
         "signals": [], "events": [], "seq": 0, "version": 1}
    M = engine.build_macro()
    for tf in ("m15", "h1"):
        bars = mkt["tf"][tf]
        n = len(bars)
        if n < 260:
            continue
        cut = (NOW() - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        i0 = max(210, bisect.bisect_left([b["t"] for b in bars], cut))
        S = sm.build_series(bars)
        last_fired: dict[str, int] = {}
        busy_until: dict[str, int] = {}
        for i in range(i0, n - 1):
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
                except Exception:  # noqa: BLE001
                    continue
                if not cand:
                    continue
                j["seq"] += 1
                sig = _mk_sig(cand, tf, m, bars[i], j["seq"], origin="replay")
                closed = engine.advance(sig, bars[i + 1:])
                j["signals"].append(sig)   # tail-actives are kept, advanced live
                _event(j, sig, "close" if closed else "open")
                last_fired[m["name"]] = i
                if closed:
                    busy_until[m["name"]] = i + max(
                        sig.get("bars_elapsed", 0), m["cooldown"])
    _trim()
    return j


def _ensure_state() -> None:
    global STATE
    if STATE is not None:
        return
    if JFILE.exists():
        try:
            STATE = json.loads(JFILE.read_text(encoding="utf-8"))
            return
        except Exception:  # noqa: BLE001
            pass
    pulled = _pull(JOURNAL_REPO, "journal.json")
    if isinstance(pulled, dict) and pulled.get("signals") is not None:
        STATE = pulled
        _save()
        return
    STATE = _bootstrap(candles())
    _save()
    _push(JOURNAL_REPO, JFILE, "journal.json", private=False,
          msg="journal: bootstrap warm-up replay (30d)")
    _waitlist_load()


# ── live scan: same rules as the replays ───────────────────────
def _can_fire(m: dict, tf: str, bar: dict) -> bool:
    sigs = STATE["signals"]
    last = None
    for s in sigs:
        if s["method"] != m["name"] or s["tf"] != tf:
            continue
        if s.get("status") == "active":
            return False                     # one position per method+tf
        if s.get("created_bar") == bar["t"]:
            return False                     # exact dedupe
        if last is None or s["created_ts"] > last["created_ts"]:
            last = s
    if last is not None:
        gap_s = bar["ts"] - last["created_ts"] if bar.get("ts") \
            else 0.0
        if gap_s and gap_s < m["cooldown"] * engine.TF_MIN[tf] * 60:
            return False                     # cooldown in bar time, as replayed
    return True


def tick(min_interval: float = MIN_TICK_S) -> dict:
    """Advance the journal through the newest closed bars; returns status."""
    global STATE, LAST_TICK, LAST_PUSH
    with LOCK:
        _ensure_state()
        if time.time() - LAST_TICK < min_interval:
            return {"skipped": True}
        LAST_TICK = time.time()
        err = None
        try:
            mkt = candles()
            M = engine.build_macro()
            for tf in ("m15", "h1"):
                bars = mkt["tf"][tf]
                n = len(bars)
                if n < 260:
                    continue
                for s in list(STATE["signals"]):
                    if s.get("status") == "active" and s["tf"] == tf:
                        if engine.advance(s, bars):
                            _event(STATE, s, "close")
                i = n - 1                    # last CLOSED bar only
                S = sm.build_series(bars)
                for m in sm.METHODS:
                    if m["tf"] != tf:
                        continue
                    if m.get("needs_macro") and M is None:
                        continue
                    try:
                        cand = m["fn"](S, i, M)
                    except Exception:  # noqa: BLE001
                        continue
                    if not cand:
                        continue
                    if not _can_fire(m, tf, bars[i]):
                        continue
                    STATE["seq"] += 1
                    sig = _mk_sig(cand, tf, m, bars[i], STATE["seq"],
                                  origin="live")
                    STATE["signals"].append(sig)
                    _event(STATE, sig, "open")
        except Exception as e:  # noqa: BLE001
            err = str(e)
        _trim()
        _save()
        pushed = False
        if time.time() - LAST_PUSH >= MIN_PUSH_S:
            LAST_PUSH = time.time()
            pushed = _push(JOURNAL_REPO, JFILE, "journal.json", private=False,
                           msg="journal: advance")
        return {"ok": err is None, "error": err, "pushed": pushed,
                "at": NOW().isoformat()}


# ── stats ──────────────────────────────────────────────────────
def _stats(closed: list[dict]) -> dict | None:
    if not closed:
        return None
    rs = [s.get("r", 0.0) for s in closed]
    gross_w = sum(r for r in rs if r > 0)
    gross_l = -sum(r for r in rs if r < 0)
    cum, peak, maxdd = 0.0, 0.0, 0.0
    for r in rs:
        cum += r
        peak = max(peak, cum)
        maxdd = max(maxdd, peak - cum)
    streak = 0
    if rs:
        sgn = 1 if rs[-1] > 0 else -1 if rs[-1] < 0 else 0
        for r in reversed(rs):
            if (r > 0) == (sgn == 1) and r != 0:
                streak += 1
            else:
                break
    return {"n": len(rs),
            "win_rate": round(sum(1 for r in rs if r > 0) / len(rs), 3),
            "mean_r": round(sum(rs) / len(rs), 3),
            "total_r": round(sum(rs), 2),
            "pf": round(gross_w / gross_l, 3) if gross_l > 0
            else (None if gross_w == 0 else 999.0),
            "max_dd_r": round(maxdd, 2),
            "streak": streak * sgn if rs else 0,
            "avg_bars": round(sum(s.get("bars_elapsed", 0) for s in closed)
                              / len(closed), 1)}


def _curve(closed: list[dict]) -> list[list]:
    cum, pts = 0.0, []
    for s in closed:
        cum += s.get("r", 0.0)
        pts.append([s.get("exit_time") or s.get("last_seen", ""),
                    round(cum, 3)])
    return pts


def performance() -> dict:
    with LOCK:
        _ensure_state()
        j = STATE
    closed_all = sorted([s for s in j["signals"]
                         if s.get("status") == "closed"],
                        key=lambda s: s.get("exit_time", ""))
    closed_live = [s for s in closed_all if s.get("origin") == "live"]
    actives = [s for s in j["signals"] if s.get("status") == "active"]
    days = (NOW() - datetime.fromisoformat(j["live_since"])) \
        .total_seconds() / 86400.0
    live_st = _stats(closed_live)
    per_method: dict = {}
    for s in closed_all:
        row = per_method.setdefault(s["method"],
                                    {"tf": s["tf"], "n": 0, "wins": 0,
                                     "total_r": 0.0})
        row["n"] += 1
        row["wins"] += 1 if s.get("r", 0) > 0 else 0
        row["total_r"] += s.get("r", 0.0)
    for name, row in per_method.items():
        row["mean_r"] = round(row["total_r"] / row["n"], 3)
        row["total_r"] = round(row["total_r"], 2)
        row["win_rate"] = round(row["wins"] / row["n"], 3)
        row.pop("wins")
    g4_net = round(live_st["mean_r"] - FRICTION_R, 3) \
        if live_st and live_st["n"] >= 5 else None
    return {
        "live_since": j["live_since"],
        "days_live": round(min(days, G3_DAYS + 30), 2),
        "now": NOW().isoformat(),
        "all": _stats(closed_all),
        "live": live_st,
        "active_now": len(actives),
        "curves": {"all": _curve(closed_all), "live": _curve(closed_live)},
        "per_method": per_method,
        "g3": {"target_days": G3_DAYS, "days": round(days, 2),
               "live_n": live_st["n"] if live_st else 0,
               "live_net_r": live_st["total_r"] if live_st else 0.0,
               "open": not (days >= G3_DAYS and live_st
                            and live_st["total_r"] > 0)},
        "g4": {"friction_r": FRICTION_R,
               "net_mean_r": g4_net,
               "open": g4_net is not None and g4_net > 0},
        "sync": {"repo": JOURNAL_REPO if REMOTE else None,
                 "remote": REMOTE and _api() is not None},
    }


def get(limit_closed: int = 200, limit_events: int = 30) -> dict:
    with LOCK:
        _ensure_state()
        j = STATE
    closed = sorted([s for s in j["signals"] if s.get("status") == "closed"],
                    key=lambda s: s.get("exit_time", ""))
    actives = [s for s in j["signals"] if s.get("status") == "active"]
    return {
        "live_since": j["live_since"], "seq": j["seq"],
        "actives": actives,
        "closed": closed[-limit_closed:],
        "events": j.get("events", [])[-limit_events:],
        "sync": {"repo": JOURNAL_REPO if REMOTE else None,
                 "remote": REMOTE and _api() is not None},
    }


# ── waitlist (private dataset, PII never public) ────────────────
def _waitlist_load() -> None:
    global WAIT
    if WAIT is not None:
        return
    if WFILE.exists():
        try:
            WAIT = json.loads(WFILE.read_text(encoding="utf-8"))
            return
        except Exception:  # noqa: BLE001
            pass
    pulled = _pull(WAITLIST_REPO, "waitlist.json")
    WAIT = pulled if isinstance(pulled, list) else []
    _save()


def subscribe(email: str, note: str = "") -> dict:
    email = (email or "").strip()[:140]
    if not EMAIL_RE.match(email):
        return {"ok": False, "error": "that does not look like an email"}
    with LOCK:
        _waitlist_load()
        for k, w in enumerate(WAIT):
            if w.get("email", "").lower() == email.lower():
                return {"ok": True, "position": k + 1, "already": True}
        WAIT.append({"email": email, "at": NOW().isoformat(),
                     "note": (note or "")[:140]})
        _save()
        pushed = _push(WAITLIST_REPO, WFILE, "waitlist.json", private=True,
                       msg="waitlist: +1")
        return {"ok": True, "position": len(WAIT), "sync": pushed}


def waitlist_count() -> int:
    with LOCK:
        _waitlist_load()
        return len(WAIT)
