"""Calibrated multi-model ensemble blending Market Power-Devig, Dixon-Coles, and Elo+Proxy-xG."""

import math
from typing import Dict, List, Optional, Tuple

from layer2_model.quant_baseline import power_devig


def blend_three_way(
    p_market: Optional[Tuple[float, float, float]],
    p_dc: Optional[Tuple[float, float, float]],
    p_elo: Optional[Tuple[float, float, float]],
    w_market: float = 0.85,
    w_dc: float = 0.07,
    w_elo: float = 0.08,
) -> Tuple[float, float, float]:
    """Weighted probability blend that gracefully renormalizes if any component is absent."""
    parts = []
    if p_market is not None and w_market > 0:
        parts.append((w_market, p_market))
    if p_dc is not None and w_dc > 0:
        parts.append((w_dc, p_dc))
    if p_elo is not None and w_elo > 0:
        parts.append((w_elo, p_elo))

    if not parts:
        return 1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0

    w_sum = sum(w for w, _ in parts)
    ph = sum(w * p[0] for w, p in parts) / w_sum
    pd = sum(w * p[1] for w, p in parts) / w_sum
    pa = sum(w * p[2] for w, p in parts) / w_sum
    s = ph + pd + pa
    return ph / s, pd / s, pa / s


def optimize_ensemble_weights(
    records: List[Dict],
) -> Dict[str, float]:
    """Grid-searches optimal (w_market, w_dc, w_elo) minimizing out-of-sample Log Loss."""
    if not records:
        return {"w_market": 0.85, "w_dc": 0.07, "w_elo": 0.08, "best_logloss": 0.0, "best_brier": 0.0}

    best_ll = 1e9
    best_br = 1e9
    best_w = (0.85, 0.07, 0.08)

    # Coarse-to-fine grid on simplex (step 0.05)
    for wm_i in range(0, 21):
        wm = wm_i * 0.05
        rem = 20 - wm_i
        for wdc_i in range(0, rem + 1):
            wdc = wdc_i * 0.05
            welo = (rem - wdc_i) * 0.05
            ll = 0.0
            br = 0.0
            for r in records:
                pm, pdc, pelo = r["p_mkt"], r["p_dc"], r["p_elo"]
                ph = wm * pm[0] + wdc * pdc[0] + welo * pelo[0]
                pd = wm * pm[1] + wdc * pdc[1] + welo * pelo[1]
                pa = wm * pm[2] + wdc * pdc[2] + welo * pelo[2]
                y_idx = r["y_idx"]
                probs = (ph, pd, pa)
                ll -= math.log(max(1e-9, probs[y_idx]))
                br += (
                    (ph - (1.0 if y_idx == 0 else 0.0)) ** 2
                    + (pd - (1.0 if y_idx == 1 else 0.0)) ** 2
                    + (pa - (1.0 if y_idx == 2 else 0.0)) ** 2
                )
            ll /= len(records)
            br /= len(records)
            if ll < best_ll:
                best_ll = ll
                best_br = br
                best_w = (round(wm, 2), round(wdc, 2), round(welo, 2))

    return {
        "w_market": best_w[0],
        "w_dc": best_w[1],
        "w_elo": best_w[2],
        "best_logloss": round(best_ll, 5),
        "best_brier": round(best_br, 5),
    }


def compute_full_quant_probs(
    market_odds: Optional[Tuple[float, float, float]],
    dc_probs: Optional[Tuple[float, float, float]],
    elo_probs: Optional[Tuple[float, float, float]],
    model_cfg: Dict,
) -> Tuple[float, float, float]:
    """Convenience wrapper using weights from config.json."""
    p_mkt = power_devig(*market_odds) if market_odds else None
    return blend_three_way(
        p_market=p_mkt,
        p_dc=dc_probs,
        p_elo=elo_probs,
        w_market=float(model_cfg.get("market_weight", 0.85)),
        w_dc=float(model_cfg.get("dc_weight", 0.07)),
        w_elo=float(model_cfg.get("elo_weight", 0.08)),
    )
