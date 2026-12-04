#!/usr/bin/env python3
"""GOLD DESK AI — les méthodes de signal (CB-4) : des chasseurs indépendants.

Chaque méthode est une fonction PURE `(S, i, M) -> candidate | None` évaluée
sur la bougie FERMÉE d'index i d'une seule timeframe. Aucune méthode n'en
appelle une autre, aucune ne dépend d'une stratégie globale — elles chassent
seules, elles sont testées seules, elles vivent ou meurent seules.

  S = build_series(bars)  — indicateurs précalculés O(1) par bougie
  M = contexte macro (optionnel) : DXY/argent quotidien, saisonnalité

Un candidate : direction, entrée (close), SL, TP1/TP2/TP3, explication.
Les niveaux sont en multiples d'ATR — le risque est TOUJOURS défini avant
l'issue. L'évaluation (MFE/MAE/TP/SL/timeout) vit dans signals.py.

Catégories (jamais cachées) :
  research     — nouvelle méthode, en cours d'évaluation (défaut)
  experimental — preuve backtest chronologique (n≥30, R>0, TP1>50 %, moitiés stables)
  validated    — preuve backtest ET preuve papier live (n≥30, R>0, TP1>50 %)

La promotion/démotion est AUTOMATIQUE (signals.py perf/backtest), jamais à la
main. Une méthode qui calcule n'est pas une méthode qui gagne.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

# ── primitives (locales, sans état) ─────────────────────────────
def _ema_series(xs: list[float], n: int) -> list[float]:
    k = 2.0 / (n + 1)
    e = [xs[0]]
    for v in xs[1:]:
        e.append(v * k + e[-1] * (1 - k))
    return e


def _rma_series(xs: list[float], n: int) -> list[float]:
    a = 1.0 / n
    r = [xs[0]]
    for v in xs[1:]:
        r.append(v * a + r[-1] * (1 - a))
    return r


def _rsi_series(closes: list[float], n: int = 14) -> list[0.0 or float]:  # type: ignore[valid-type]
    # BUG corrigé le 27.11 (dojo profond) : le warmup 50.0*n était suivi d'un
    # zip sur TOUTES les diffs → S["rsi"][i] lisait le RSI de i-13 bougies.
    # Ici : out[i] = RSI de la bougie i, première valeur réelle à la bougie n.
    if len(closes) < n + 1:
        return [50.0] * len(closes)
    ch = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    g = _rma_series([max(c, 0.0) for c in ch], n)
    l = _rma_series([max(-c, 0.0) for c in ch], n)
    out = [50.0] * n
    for a, b in zip(g[n - 1:], l[n - 1:]):
        out.append(100.0 if b == 0 else 100 - 100 / (1 + a / b))
    return out


def _atr_series(cs: list[dict], n: int = 14) -> list[float]:
    trs = []
    for i, c in enumerate(cs):
        pc = cs[i - 1]["c"] if i else c["o"]
        trs.append(max(c["h"] - c["l"], abs(c["h"] - pc), abs(c["l"] - pc)))
    if not trs:
        return []
    a = trs[0]
    out = [a]
    for tr in trs[1:]:
        a = (a * (n - 1) + tr) / n
        out.append(a)
    return out


def _percentile_rank(xs: list[float], v: float) -> float:
    """Rang centile de v dans xs (0–100)."""
    if not xs:
        return 50.0
    return 100.0 * sum(1 for x in xs if x <= v) / len(xs)


def _parse_t(s: str) -> datetime:
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


# ── séries précalculées ────────────────────────────────────────
def build_series(bars: list[dict]) -> dict:
    """Tout ce dont les méthodes ont besoin, précalculé une fois.
    S[k][i] = valeur à la bougie i (même longueur que bars)."""
    closes = [b["c"] for b in bars]
    highs = [b["h"] for b in bars]
    lows = [b["l"] for b in bars]
    opens = [b["o"] for b in bars]
    n = len(bars)

    ema20 = _ema_series(closes, 20)
    ema50 = _ema_series(closes, 50)
    atr = _atr_series(bars, 14)
    rsi = _rsi_series(closes, 14)
    ef, es = _ema_series(closes, 12), _ema_series(closes, 26)
    macd_line = [a - b for a, b in zip(ef, es)]
    macd_sig = _ema_series(macd_line, 9)
    macd_hist = [a - b for a, b in zip(macd_line, macd_sig)]

    # Bollinger 20 + bandwidth
    pre = [0.0]
    for c in closes:
        pre.append(pre[-1] + c)
    pre2 = [0.0]
    for c in closes:
        pre2.append(pre2[-1] + c * c)
    bb_mid = bb_up = bb_lo = bb_bw = [0.0] * n  # remplis ci-dessous
    mid, up, lo, bw = [], [], [], []
    for i in range(n):
        if i < 19:
            mid.append(closes[i]); up.append(closes[i]); lo.append(closes[i]); bw.append(0.0)
            continue
        m = (pre[i + 1] - pre[i + 1 - 20]) / 20
        v = max((pre2[i + 1] - pre2[i + 1 - 20]) / 20 - m * m, 0.0)
        s = v ** 0.5
        mid.append(m); up.append(m + 2 * s); lo.append(m - 2 * s)
        bw.append(4 * s / m if m else 0.0)
    bb_mid, bb_up, bb_lo, bb_bw = mid, up, lo, bw

    # z-score 20
    z20 = [0.0] * n
    for i in range(19, n):
        m = (pre[i + 1] - pre[i + 1 - 20]) / 20
        v = max((pre2[i + 1] - pre2[i + 1 - 20]) / 20 - m * m, 0.0)
        s = v ** 0.5 or 1e-9
        z20[i] = (closes[i] - m) / s

    # Donchian 20 (bougies i-20..i-1, PAS la bougie courante)
    d_hi = [None] * n
    d_lo = [None] * n
    for i in range(20, n):
        d_hi[i] = max(highs[i - 20:i])
        d_lo[i] = min(lows[i - 20:i])

    # swings fractals k=3, confirmés k bougies plus tard
    # swing_hi[j] = (prix, index de confirmation j) si highs[j-3..j+3] < highs[j]
    swing_hi: list[tuple[float, int] | None] = [None] * n
    swing_lo: list[tuple[float, int] | None] = [None] * n
    for j in range(3, n - 3):
        if all(highs[j] > highs[j - k] and highs[j] > highs[j + k] for k in range(1, 4)):
            swing_hi[j + 3] = (highs[j], j)
        if all(lows[j] < lows[j - k] and lows[j] < lows[j + k] for k in range(1, 4)):
            swing_lo[j + 3] = (lows[j], j)

    # ranges de bougies + médiane 20 + NR7
    rng = [highs[i] - lows[i] for i in range(n)]
    med_rng = [0.0] * n
    for i in range(n):
        w = sorted(rng[max(0, i - 19):i + 1])
        med_rng[i] = w[len(w) // 2]
    nr7 = [False] * n
    for i in range(7, n):
        nr7[i] = rng[i] == min(rng[i - 6:i + 1])

    # horodatages + sessions
    ts = [_parse_t(b["t"]) for b in bars]

    return {
        "n": n, "bars": bars, "closes": closes, "highs": highs, "lows": lows,
        "opens": opens, "ts": ts, "ema20": ema20, "ema50": ema50,
        "atr": atr, "rsi": rsi, "macd_hist": macd_hist,
        "bb_mid": bb_mid, "bb_up": bb_up, "bb_lo": bb_lo, "bb_bw": bb_bw,
        "z20": z20, "d_hi": d_hi, "d_lo": d_lo,
        "swing_hi": swing_hi, "swing_lo": swing_lo,
        "rng": rng, "med_rng": med_rng, "nr7": nr7,
    }


def zones_at(S: dict, i: int, tol_mult: float = 0.25) -> dict:
    """Zones (clusters de swings confirmés) vues à la bougie i, du point de
    vue de closes[i] : seller au-dessus, buyer en dessous. Même logique que
    brief.py (tolérance en $ = tol_mult × ATR, min 1.5)."""
    c = S["closes"][i]
    atr = S["atr"][i] or 1.0
    tol = max(1.5, tol_mult * atr)
    pts_hi, pts_lo = [], []
    for j in range(i + 1):
        if S["swing_hi"][j]:
            pts_hi.append(S["swing_hi"][j][0])
        if S["swing_lo"][j]:
            pts_lo.append(S["swing_lo"][j][0])
    def cluster(pts: list[float]) -> list[dict]:
        if not pts:
            return []
        pts = sorted(pts)
        groups, cur = [], [pts[0]]
        for p in pts[1:]:
            if p - cur[-1] <= tol:
                cur.append(p)
            else:
                groups.append(cur)
                cur = [p]
        groups.append(cur)
        return [{"mid": sum(g) / len(g), "low": min(g), "high": max(g),
                 "touches": len(g)} for g in groups]
    sellers = sorted([z for z in cluster(pts_hi) if z["mid"] > c], key=lambda z: z["mid"])
    buyers = sorted([z for z in cluster(pts_lo) if z["mid"] < c], key=lambda z: -z["mid"])
    return {"sellers": sellers, "buyers": buyers}


# ── gabarit de candidat ────────────────────────────────────────
def _cand(method: str, tf: str, direction: str, entry: float, atr: float,
          sl: float | None, tp_mults: tuple[float, float, float] = (1.0, 1.5, 2.0),
          why: str = "", tags: tuple = ()) -> dict | None:
    """Construit un candidat propre. SL imposé : entre 0.6 et 2.2 ATR."""
    if atr is None or atr <= 0:
        return None
    if sl is None or math.isnan(sl):
        sl_dist = 1.0 * atr
    else:
        sl_dist = abs(entry - sl)
        sl_dist = min(max(sl_dist, 0.6 * atr), 2.2 * atr)
    sgn = 1 if direction == "long" else -1
    return {
        "method": method, "tf": tf, "dir": direction,
        "entry": round(entry, 2),
        "sl": round(entry - sgn * sl_dist, 2),
        "tp1": round(entry + sgn * tp_mults[0] * atr, 2),
        "tp2": round(entry + sgn * tp_mults[1] * atr, 2),
        "tp3": round(entry + sgn * tp_mults[2] * atr, 2),
        "risk": round(sl_dist, 2),
        "why": why, "tags": list(tags),
    }


# ╀─ 1. PULLBACK-ZONE — tendance H1 + retour dans une zone M15 ──
def m_pullback_zone(S: dict, i: int, M=None) -> dict | None:
    if i < 60:
        return None
    c, o = S["closes"][i], S["opens"][i]
    atr = S["atr"][i]
    if not atr or atr <= 0:
        return None
    z = zones_at(S, i)
    for direction, zones, trend_ok in (
        ("long", z["buyers"], S["ema20"][i] > S["ema50"][i]),
        ("short", z["sellers"], S["ema20"][i] < S["ema50"][i]),
    ):
        if not trend_ok:
            continue
        for zb in zones[:2]:
            in_zone = zb["low"] - 0.25 * atr <= c <= zb["high"] + 0.25 * atr
            bar_ok = (c > o) if direction == "long" else (c < o)
            if in_zone and bar_ok:
                lvl = zb["low"] if direction == "long" else zb["high"]
                return _cand(
                    "pullback-zone", "m15", direction, c, atr,
                    sl=lvl - (0.5 * atr if direction == "long" else -0.5 * atr),
                    why=(f"H1 {'uptrend' if direction=='long' else 'downtrend'}, pullback into "
                         f"the {zb['mid']:.0f} {'buyer' if direction=='long' else 'seller'} zone "
                         f"({zb['touches']} touches), reaction candle"))
    return None


# ── 2. DONCHIAN-BREAKOUT — cassure 20 bougies avec expansion ───
def m_donchian_breakout(S: dict, i: int, M=None) -> dict | None:
    if i < 40 or S["d_hi"][i] is None:
        return None
    c, atr, rng = S["closes"][i], S["atr"][i], S["rng"][i]
    if not atr or atr <= 0:
        return None
    expand = rng > 1.2 * (S["med_rng"][i] or atr)
    if c > S["d_hi"][i] and expand:
        return _cand("donchian-breakout", "m15", "long", c, atr,
                     sl=S["bb_mid"][i],
                     why=f"close above the 20-bar high ({S['d_hi'][i]:.0f}) with range "
                         f"expansion ({rng:.1f} vs median {S['med_rng'][i]:.1f})")
    if c < S["d_lo"][i] and expand:
        return _cand("donchian-breakout", "m15", "short", c, atr,
                     sl=S["bb_mid"][i],
                     why=f"close below the 20-bar low ({S['d_lo'][i]:.0f}) with range "
                         f"expansion")
    return None


# ── 3. RANGE-REVERSION — z-score extrême + RSI + retour vers mean ─
def m_range_reversion(S: dict, i: int, M=None) -> dict | None:
    if i < 60:
        return None
    c, atr, z, r = S["closes"][i], S["atr"][i], S["z20"][i], S["rsi"][i]
    if not atr or atr <= 0:
        return None
    if z <= -2.0 and r < 32:
        ext = min(S["lows"][max(0, i - 5):i + 1])
        return _cand("range-reversion", "h1", "long", c, atr,
                     sl=ext - 0.25 * atr,
                     why=f"20-bar z-score {z:.1f} + RSI {r:.0f} — statistical stretch "
                         f"below the mean, reversion toward {S['bb_mid'][i]:.0f} expected")
    if z >= 2.0 and r > 68:
        ext = max(S["highs"][max(0, i - 5):i + 1])
        return _cand("range-reversion", "h1", "short", c, atr,
                     sl=ext + 0.25 * atr,
                     why=f"20-bar z-score {z:+.1f} + RSI {r:.0f} — statistical stretch "
                         f"above the mean, reversion expected")
    return None


# ── 4. STRUCTURE-SHIFT — break of structure (BOS) H1 ───────────
def m_structure_shift(S: dict, i: int, M=None) -> dict | None:
    if i < 60:
        return None
    c, atr = S["closes"][i], S["atr"][i]
    if not atr or atr <= 0:
        return None
    # dernier swing haut/bas confirmé avant i-1
    last_hi = last_lo = None
    for j in range(i - 1, 0, -1):
        if S["swing_hi"][j] and last_hi is None:
            last_hi = S["swing_hi"][j][0]
        if S["swing_lo"][j] and last_lo is None:
            last_lo = S["swing_lo"][j][0]
        if last_hi is not None and last_lo is not None:
            break
    if last_hi is None or last_lo is None:
        return None
    if S["closes"][i - 1] <= last_hi < c and c > S["ema20"][i]:
        return _cand("structure-shift", "h1", "long", c, atr, sl=last_lo,
                     why=f"bullish break of structure: close above swing high "
                         f"{last_hi:.0f}, rising structure")
    if S["closes"][i - 1] >= last_lo > c and c < S["ema20"][i]:
        return _cand("structure-shift", "h1", "short", c, atr, sl=last_hi,
                     why=f"bearish break of structure: close below swing low "
                         f"{last_lo:.0f}, falling structure")
    return None


# ── 5. SESSION-PLAY — cassure du range asiatique à Londres ─────
def m_session_play(S: dict, i: int, M=None) -> dict | None:
    """Londres (07:00–09:00 UTC) casse le range asiatique (00:00–07:00),
    ou NY (14:30–16:00) casse le range 13:45–14:30."""
    if i < 40:
        return None
    c, atr, ts = S["closes"][i], S["atr"][i], S["ts"][i]
    if not atr or atr <= 0:
        return None
    hhmm = ts.hour * 60 + ts.minute
    asia_hi = asia_lo = None
    # range asiatique du jour (bougies 00:00–07:00)
    j = i - 1
    asia = []
    while j >= 0 and ts.day == S["ts"][j].day and S["ts"][j].hour < 7:
        asia.append(j)
        j -= 1
    if asia:
        asia_hi = max(S["highs"][k] for k in asia)
        asia_lo = min(S["lows"][k] for k in asia)
    if asia_hi is not None and 7 * 60 <= hhmm < 9 * 60:
        pad = 0.10 * atr
        if c > asia_hi + pad:
            return _cand("session-play", "m15", "long", c, atr, sl=asia_lo,
                         why=f"London breaks the Asian range high "
                             f"({asia_lo:.0f}-{asia_hi:.0f})")
        if c < asia_lo - pad:
            return _cand("session-play", "m15", "short", c, atr, sl=asia_hi,
                         why=f"London breaks the Asian range low "
                             f"({asia_lo:.0f}-{asia_hi:.0f})")
    # NY : range 13:45–14:30, fenêtre 14:30–16:00
    j = i - 1
    pre = []
    while j >= 0 and ts.day == S["ts"][j].day and 13 * 60 + 45 <= S["ts"][j].hour * 60 + S["ts"][j].minute < 14 * 60 + 30:
        pre.append(j)
        j -= 1
    if pre and 14 * 60 + 30 <= hhmm < 16 * 60:
        pre_hi = max(S["highs"][k] for k in pre)
        pre_lo = min(S["lows"][k] for k in pre)
        pad = 0.10 * atr
        if c > pre_hi + pad:
            return _cand("session-play", "m15", "long", c, atr, sl=pre_lo,
                         why=f"New York breaks the pre-open range high "
                             f"({pre_lo:.0f}-{pre_hi:.0f})")
        if c < pre_lo - pad:
            return _cand("session-play", "m15", "short", c, atr, sl=pre_hi,
                         why=f"New York breaks the pre-open range low "
                             f"({pre_lo:.0f}-{pre_hi:.0f})")
    return None


# ── 6. ROUND-LEVEL — sweep d'un niveau rond et reprise ─────────
def m_round_level(S: dict, i: int, M=None) -> dict | None:
    if i < 40:
        return None
    c, atr, lo, hi = S["closes"][i], S["atr"][i], S["lows"][i], S["highs"][i]
    if not atr or atr <= 0:
        return None
    rng = hi - lo
    if rng <= 0:
        return None
    best = None
    for step in (25, 50):
        for lvl in (round(c / step) * step - step, round(c / step) * step,
                    round(c / step) * step + step):
            if abs(lvl - c) > 1.2 * atr:
                continue
            # sweep profond SOUS le rond, clôture de reprise nette au-dessus
            if (lo <= lvl - 0.25 * atr and c > lvl + 0.10 * atr
                    and c > lo + 0.55 * rng):  # clôture dans le haut de la bougie
                d = (c - lvl) / atr
                if best is None or d > best[0]:
                    best = (d, "long", lvl - 0.75 * atr,
                            f"sweep below the {lvl:.0f} round level and reclaim "
                            f"(low {lo:.1f}, close {c:.1f})")
            # sweep AU-DESSUS du rond, rejet net en-dessous
            if (hi >= lvl + 0.25 * atr and c < lvl - 0.10 * atr
                    and c < hi - 0.55 * rng):
                d = (lvl - c) / atr
                if best is None or d > best[0]:
                    best = (d, "short", lvl + 0.75 * atr,
                            f"sweep above the {lvl:.0f} round level and rejection "
                            f"back below (high {hi:.1f})")
    if best is None:
        return None
    return _cand("round-level", "m15", best[1], c, atr, sl=best[2], why=best[3])


# ── 7. SQUEEZE-RELEASE — compression Bollinger puis expansion ──
def m_squeeze_release(S: dict, i: int, M=None) -> dict | None:
    if i < 120:
        return None
    c, atr, bw = S["closes"][i], S["atr"][i], S["bb_bw"]
    if not atr or atr <= 0:
        return None
    prev_rank = _percentile_rank(bw[i - 100:i], bw[i - 1])
    if prev_rank > 20.0:
        return None
    if c > S["bb_up"][i]:
        return _cand("squeeze-release", "m15", "long", c, atr, sl=S["bb_mid"][i],
                     why=f"volatility squeeze (bandwidth at the {prev_rank:.0f}th "
                         f"percentile) then close above the upper band")
    if c < S["bb_lo"][i]:
        return _cand("squeeze-release", "m15", "short", c, atr, sl=S["bb_mid"][i],
                     why=f"volatility squeeze (bandwidth at the {prev_rank:.0f}th "
                         f"percentile) then close below the lower band")
    return None


# ── 8. MACD-FLIP — retournement d'histogramme avec la tendance ─
def m_macd_flip(S: dict, i: int, M=None) -> dict | None:
    if i < 60:
        return None
    c, atr, h = S["closes"][i], S["atr"][i], S["macd_hist"]
    if not atr or atr <= 0:
        return None
    if h[i - 1] <= 0 < h[i] and S["ema20"][i] > S["ema50"][i]:
        return _cand("macd-flip", "h1", "long", c, atr, sl=S["ema50"][i],
                     why="MACD histogram turns positive with bullish EMA trend — "
                         "momentum resuming")
    if h[i - 1] >= 0 > h[i] and S["ema20"][i] < S["ema50"][i]:
        return _cand("macd-flip", "h1", "short", c, atr, sl=S["ema50"][i],
                     why="MACD histogram turns negative with bearish EMA trend — "
                         "downside momentum resuming")
    return None


# ── 9. RSI-DIVERGENCE — divergence prix/RSI sur 20 bougies H1 ──
def _rsi_div_detect(S: dict, i: int) -> tuple[str, float, str] | None:
    """Détecteur pur partagé par les deux variantes (même trigger, jamais
    deux logiques). Retourne (direction, sl_price, why) ou None."""
    if i < 60:
        return None
    atr = S["atr"][i]
    if not atr or atr <= 0:
        return None
    rsi, lows, highs = S["rsi"], S["lows"], S["highs"]
    w = 20
    # plus bas des w-1 bougies précédentes et son RSI
    prev_lo_idx = min(range(i - w + 1, i), key=lambda k: lows[k])
    prev_hi_idx = max(range(i - w + 1, i), key=lambda k: highs[k])
    if lows[i] < lows[prev_lo_idx] and rsi[i] > rsi[prev_lo_idx] + 3:
        return ("long", lows[i] - 0.25 * atr,
                f"new low {lows[i]:.0f} but RSI rising "
                f"({rsi[prev_lo_idx]:.0f} to {rsi[i]:.0f}) — sellers "
                f"losing steam")
    if highs[i] > highs[prev_hi_idx] and rsi[i] < rsi[prev_hi_idx] - 3:
        return ("short", highs[i] + 0.25 * atr,
                f"new high {highs[i]:.0f} but RSI fading "
                f"({rsi[prev_hi_idx]:.0f} to {rsi[i]:.0f}) — buyers "
                f"losing steam")
    return None


def m_rsi_divergence(S: dict, i: int, M=None) -> dict | None:
    det = _rsi_div_detect(S, i)
    if det is None:
        return None
    side, sl, why = det
    return _cand("rsi-divergence", "h1", side, S["closes"][i], S["atr"][i],
                 sl=sl, why=why)


# ── 13. RSI-DIV-TIGHT — même trigger, TP ancrés au risque ──────
def m_rsi_div_tight(S: dict, i: int, M=None) -> dict | None:
    """Preuve du 27.11 : rsi-divergence a le meilleur mean R (+0.115, n=110)
    et le plus gros MFE moyen (+1.42R) mais TP1 à 49 % — le TP1 ancré à
    1.0 ATR n'encaisse pas l'excursion moyenne (et l'ATR ≠ le risque R
    puisque sl_dist = (c − low) + 0.25 ATR). Ici TP = 0.75R / 1.5R / 2.25R :
    l'excursion devient de l'encaissé. Même trigger, même split, le dojo juge."""
    det = _rsi_div_detect(S, i)
    if det is None:
        return None
    side, sl, why = det
    c, atr = S["closes"][i], S["atr"][i]
    sl_dist = min(max(abs(c - sl), 0.6 * atr), 2.2 * atr)  # même clamp que _cand
    mults = tuple(round(k * 0.75 * sl_dist / atr, 4) for k in (1, 2, 3))
    return _cand("rsi-div-tight", "h1", side, c, atr, sl=sl, tp_mults=mults,
                 why=why + " — R-anchored targets (0.75/1.5/2.25R)",
                 tags=("divergence",))


# ── 10. NR7-EXPANSION — bougie la plus étroite en 7, puis éclatement ─
def m_nr7_expansion(S: dict, i: int, M=None) -> dict | None:
    if i < 40:
        return None
    c, atr = S["closes"][i], S["atr"][i]
    if not atr or atr <= 0 or not S["nr7"][i - 1]:
        return None
    if c > S["highs"][i - 1]:
        return _cand("nr7-expansion", "m15", "long", c, atr, sl=S["lows"][i - 1],
                     why=f"NR7 bar (range {S['rng'][i-1]:.1f}, narrowest in 7) then "
                         f"close above its high")
    if c < S["lows"][i - 1]:
        return _cand("nr7-expansion", "m15", "short", c, atr, sl=S["highs"][i - 1],
                     why=f"NR7 bar then close below its low — bearish expansion")
    return None


# ── 11. MACRO-ALIGNMENT — dollar bas, argent haut, or au-dessus EMA ──
def m_macro_alignment(S: dict, i: int, M=None) -> dict | None:
    """Besoin du contexte macro M (DXY + argent quotidiens, décalés d'un jour
    pour éviter le regard sur la clôture du jour). Sans M : abstention."""
    if M is None or i < 60:
        return None
    c, atr = S["closes"][i], S["atr"][i]
    if not atr or atr <= 0:
        return None
    d = S["ts"][i].strftime("%Y-%m-%d")
    dxy = M["dxy"].mom5_before(d)
    si = M["si"].mom5_before(d)
    if dxy is None or si is None:
        return None
    if dxy < -0.5 and si > 0.5 and c > S["ema20"][i]:
        return _cand("macro-alignment", "h1", "long", c, atr, sl=S["ema50"][i],
                     why=f"bullish macro alignment: DXY {dxy:+.1f}%/5d, silver "
                         f"{si:+.1f}%/5d, gold above its H1 EMA20",
                     tags=("macro",))
    if dxy > 0.5 and si < -0.5 and c < S["ema20"][i]:
        return _cand("macro-alignment", "h1", "short", c, atr, sl=S["ema50"][i],
                     why=f"bearish macro alignment: DXY {dxy:+.1f}%/5d, silver "
                         f"{si:+.1f}%/5d, gold below its H1 EMA20",
                     tags=("macro",))
    return None


# ── 12. SEASONAL-DAY — jour de semaine statistiquement orienté ─
def m_seasonal_day(S: dict, i: int, M=None) -> dict | None:
    """Besoin de M (stats par jour de semaine, expansives — jamais le futur).
    Ne tire qu'à l'ouverture de Londres (07:00–08:00), la stats doit être
    forte (|t| ≥ 1.8)."""
    if M is None or i < 60:
        return None
    ts = S["ts"][i]
    hhmm = ts.hour * 60 + ts.minute
    if not (7 * 60 <= hhmm < 8 * 60):
        return None
    st = M["weekday"].stats_before(ts.strftime("%Y-%m-%d"))
    if st is None:
        return None
    wd = ts.weekday()
    m = st["mean"].get(wd)
    t = st["t"].get(wd)
    if m is None or t is None or abs(t) < 1.8:
        return None
    c, atr = S["closes"][i], S["atr"][i]
    if not atr or atr <= 0:
        return None
    if m > 0 and t > 0:
        return _cand("seasonal-day", "h1", "long", c, atr, sl=S["ema50"][i],
                     why=f"{ts.strftime('%A')} seasonality: average daily return "
                         f"{m * 100:+.2f}% (t={t:.1f}) over 20 years",
                     tags=("seasonal",))
    if m < 0 and t < 0:
        return _cand("seasonal-day", "h1", "short", c, atr, sl=S["ema50"][i],
                     why=f"{ts.strftime('%A')} seasonality: average daily return "
                         f"{m * 100:+.2f}% (t={t:.1f})",
                     tags=("seasonal",))
    return None


# ── registre des méthodes ──────────────────────────────────────
# tf : timeframe d'analyse · cooldown : bougies avant de pouvoir retirer
# max_bars : bougies max avant timeout · needs_macro : contexte M requis
METHODS: list[dict] = [
    {"name": "pullback-zone", "fn": m_pullback_zone, "tf": "m15",
     "cooldown": 8, "max_bars": 32, "family": "price-action",
     "desc": "tendance H1 + retour dans une zone de liquidité H1 + réaction M15"},
    {"name": "donchian-breakout", "fn": m_donchian_breakout, "tf": "m15",
     "cooldown": 8, "max_bars": 24, "family": "breakout",
     "desc": "clôture au-delà du canal 20 bougies avec expansion du range"},
    {"name": "range-reversion", "fn": m_range_reversion, "tf": "h1",
     "cooldown": 12, "max_bars": 30, "family": "reversal",
     "desc": "z-score 20h extrême + RSI extrême, retour vers la moyenne"},
    {"name": "structure-shift", "fn": m_structure_shift, "tf": "h1",
     "cooldown": 8, "max_bars": 24, "family": "structure",
     "desc": "break of structure : clôture au-delà du dernier swing H1 confirmé"},
    {"name": "session-play", "fn": m_session_play, "tf": "m15",
     "cooldown": 16, "max_bars": 20, "family": "session",
     "desc": "cassure du range asiatique à Londres ou pré-open à NY"},
    {"name": "round-level", "fn": m_round_level, "tf": "m15",
     "cooldown": 8, "max_bars": 20, "family": "liquidity",
     "desc": "sweep d'un niveau rond (25/50) puis reprise du côté opposé"},
    {"name": "squeeze-release", "fn": m_squeeze_release, "tf": "m15",
     "cooldown": 8, "max_bars": 20, "family": "volatility",
     "desc": "compression de volatilité (bandwidth bas centile) puis expansion"},
    {"name": "macd-flip", "fn": m_macd_flip, "tf": "h1",
     "cooldown": 10, "max_bars": 24, "family": "momentum",
     "desc": "retournement d'histogramme MACD aligné avec la tendance EMA"},
    {"name": "rsi-divergence", "fn": m_rsi_divergence, "tf": "h1",
     "cooldown": 16, "max_bars": 30, "family": "reversal",
     "desc": "divergence prix/RSI sur 20 bougies H1"},
    {"name": "rsi-div-tight", "fn": m_rsi_div_tight, "tf": "h1",
     "cooldown": 16, "max_bars": 30, "family": "reversal",
     "desc": "même divergence RSI, TP ancrés au risque (0.75/1.5/2.25 R) — "
             "l'excursion moyenne +1.42R devient de l'encaissé"},
    {"name": "nr7-expansion", "fn": m_nr7_expansion, "tf": "m15",
     "cooldown": 8, "max_bars": 16, "family": "volatility",
     "desc": "bougie la plus étroite en 7 puis expansion directionnelle"},
    {"name": "macro-alignment", "fn": m_macro_alignment, "tf": "h1",
     "cooldown": 24, "max_bars": 24, "family": "macro",
     "desc": "DXY et argent alignés (5 j) + or du bon côté de son EMA20",
     "needs_macro": True},
    {"name": "seasonal-day", "fn": m_seasonal_day, "tf": "h1",
     "cooldown": 24, "max_bars": 24, "family": "seasonality",
     "desc": "jour de semaine au rendement moyen fort (t≥1.8, 20 ans) à Londres",
     "needs_macro": True},
]
METHODS_BY_NAME = {m["name"]: m for m in METHODS}
