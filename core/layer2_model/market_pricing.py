"""Unified multi-market pricing engine (1X2, HHAD/RQSPF, O/U 2.5, BTTS, exact scores) and Kelly sizing.

Inverts model 1X2 probabilities + sharp Over 2.5 probability (and optional effective Asian Handicap)
into Dixon-Coles goal intensity parameters (lambda_home, lambda_away), yielding coherent
probabilities across every soccer betting market in pure Python (<2ms per match).
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Optional, Tuple


def _dc_tau(i: int, j: int, lh: float, la: float, rho: float) -> float:
    if i == 0 and j == 0:
        return max(0.01, 1.0 - lh * la * rho)
    if i == 0 and j == 1:
        return max(0.01, 1.0 + lh * rho)
    if i == 1 and j == 0:
        return max(0.01, 1.0 + la * rho)
    if i == 1 and j == 1:
        return max(0.01, 1.0 - rho)
    return 1.0


def score_matrix(
    lh: float,
    la: float,
    rho: float = -0.06,
    max_goals: int = 8,
) -> List[List[float]]:
    """Computes normalized Dixon-Coles bivariate Poisson score matrix P(H=i, A=j)."""
    eh = math.exp(-lh)
    ea = math.exp(-la)
    ph = [eh]
    pa = [ea]
    for k in range(1, max_goals + 1):
        ph.append(ph[-1] * lh / k)
        pa.append(pa[-1] * la / k)

    mat: List[List[float]] = []
    total = 0.0
    for i in range(max_goals + 1):
        row = []
        pi = ph[i]
        for j in range(max_goals + 1):
            v = pi * pa[j] * _dc_tau(i, j, lh, la, rho)
            row.append(v)
            total += v
        mat.append(row)

    inv = 1.0 / max(1e-12, total)
    return [[v * inv for v in row] for row in mat]


def _summary_from_matrix(mat: List[List[float]]) -> Tuple[float, float, float, float]:
    """Returns (p_home, p_draw, p_away, p_over_2_5)."""
    ph = pd = pa = po25 = 0.0
    n = len(mat)
    for i in range(n):
        row = mat[i]
        for j in range(n):
            v = row[j]
            if i > j:
                ph += v
            elif i == j:
                pd += v
            else:
                pa += v
            if i + j >= 3:
                po25 += v
    return ph, pd, pa, po25


def infer_goal_rates(
    probs_1x2: Tuple[float, float, float],
    ou25_prob: Optional[float] = None,
    ah_eff: Optional[float] = None,
    rho: float = -0.06,
) -> Tuple[float, float]:
    """Finds (lambda_home, lambda_away) matching fused 1X2 probs + Over 2.5 + optional AH."""
    th, td, ta = [max(1e-4, float(x)) for x in probs_1x2]
    s = th + td + ta
    th, td, ta = th / s, td / s, ta / s

    # Initial total goals estimate from Over 2.5 probability (or Draw rate fallback)
    if ou25_prob is not None and 0.05 < ou25_prob < 0.95:
        lo, hi = 0.6, 6.0
        for _ in range(20):
            mid = 0.5 * (lo + hi)
            p_under = math.exp(-mid) * (1.0 + mid + 0.5 * mid * mid)
            if (1.0 - p_under) < ou25_prob:
                lo = mid
            else:
                hi = mid
        mu_tot = 0.5 * (lo + hi)
    else:
        mu_tot = max(1.6, min(4.0, 2.75 - 4.0 * (td - 0.26)))

    # Initial goal diff from AH or 1X2 log-odds
    if ah_eff is not None and math.isfinite(ah_eff):
        mu_diff = max(-3.2, min(3.2, -float(ah_eff)))
    else:
        mu_diff = max(-2.8, min(2.8, 0.95 * math.log(th / ta)))

    lh = max(0.20, min(4.5, 0.5 * (mu_tot + mu_diff)))
    la = max(0.20, min(4.5, 0.5 * (mu_tot - mu_diff)))

    def loss(x_h: float, x_a: float) -> float:
        if x_h < 0.12 or x_a < 0.12 or x_h > 5.5 or x_a > 5.5:
            return 1e9
        ph, pd, pa, po25 = _summary_from_matrix(score_matrix(x_h, x_a, rho=rho, max_goals=8))
        err = 3.0 * ((ph - th) ** 2 + (pd - td) ** 2 + (pa - ta) ** 2)
        if ou25_prob is not None and 0.05 < ou25_prob < 0.95:
            err += 1.5 * ((po25 - ou25_prob) ** 2)
        if ah_eff is not None and math.isfinite(ah_eff):
            # Soft regularization toward Pinnacle effective AH goal difference
            err += 0.04 * (((x_h - x_a) - (-float(ah_eff))) ** 2)
        return err

    best_l = loss(lh, la)
    step = 0.25
    while step >= 0.005:
        improved = False
        for dh, da in ((step, 0.0), (-step, 0.0), (0.0, step), (0.0, -step), (step, -step), (-step, step), (step, step), (-step, -step)):
            nh, na = lh + dh, la + da
            cand = loss(nh, na)
            if cand + 1e-10 < best_l:
                lh, la, best_l = nh, na, cand
                improved = True
        if not improved:
            step *= 0.5

    return round(lh, 4), round(la, 4)


def hhad_probs(mat: List[List[float]], handicap: int) -> Tuple[float, float, float]:
    """Computes European Handicap (竞彩让球胜平负) probabilities for integer home handicap k (e.g. -1, +1)."""
    pw = pd = pl = 0.0
    n = len(mat)
    for i in range(n):
        row = mat[i]
        for j in range(n):
            adj = i + handicap - j
            v = row[j]
            if adj > 0:
                pw += v
            elif adj == 0:
                pd += v
            else:
                pl += v
    tot = max(1e-12, pw + pd + pl)
    return round(pw / tot, 5), round(pd / tot, 5), round(pl / tot, 5)


def price_all_markets(
    probs_1x2: Tuple[float, float, float],
    ou25_prob: Optional[float] = None,
    ah_eff: Optional[float] = None,
    handicaps: Iterable[int] = (-2, -1, 1, 2),
    rho: float = -0.06,
) -> Dict[str, Any]:
    """Generates coherent full-market probabilities (1X2, HHAD, O/U 2.5, BTTS, Top Scores)."""
    lh, la = infer_goal_rates(probs_1x2, ou25_prob=ou25_prob, ah_eff=ah_eff, rho=rho)
    mat = score_matrix(lh, la, rho=rho, max_goals=8)
    ph, pd, pa, po25 = _summary_from_matrix(mat)

    btts_yes = 0.0
    scores: List[Tuple[str, float]] = []
    n = len(mat)
    for i in range(n):
        for j in range(n):
            v = mat[i][j]
            if i >= 1 and j >= 1:
                btts_yes += v
            if i <= 5 and j <= 5:
                scores.append((f"{i}-{j}", v))
    scores.sort(key=lambda x: x[1], reverse=True)

    hhad = {}
    for k in handicaps:
        label = f"{k:+d}"
        hhad[label] = list(hhad_probs(mat, int(k)))

    return {
        "lambda_home": round(lh, 3),
        "lambda_away": round(la, 3),
        "expected_total": round(lh + la, 3),
        "implied_1x2": [round(ph, 5), round(pd, 5), round(pa, 5)],
        "hhad": hhad,
        "over_2_5": round(po25, 5),
        "under_2_5": round(1.0 - po25, 5),
        "btts_yes": round(btts_yes, 5),
        "btts_no": round(1.0 - btts_yes, 5),
        "top_scores": [[sc, round(p, 4)] for sc, p in scores[:3]],
    }


def kelly_stake(
    prob: float,
    decimal_odds: float,
    fraction: float = 0.25,
    max_stake: float = 0.03,
) -> float:
    """Fractional Kelly bankroll stake (capped at max_stake, 0.0 when EV <= 0)."""
    if decimal_odds <= 1.01 or not (0.0 < prob < 1.0):
        return 0.0
    b = decimal_odds - 1.0
    edge = prob * decimal_odds - 1.0
    if edge <= 0.0:
        return 0.0
    full_k = edge / b
    return round(min(max_stake, max(0.0, fraction * full_k)), 4)
