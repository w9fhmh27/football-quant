"""China Sports Lottery (竞彩足球) SPF + RQSPF single & 2-leg parlay evaluator.

Evaluates all 6 domestic legs per matched Top-5 match (3 non-handicap SPF + 3 handicap RQSPF)
against the same fused full-market probabilities, enforcing sweet-spot odds bounds,
sharp-money alignment, overheated steam protection, and honest parlay vig accounting.
"""
from __future__ import annotations

import itertools
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent
CORE_DIR = ROOT_DIR / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from layer2_model.market_pricing import kelly_stake

OUT = ("主胜", "平局", "客胜")
RQ_OUT = ("让胜", "让平", "让负")

# Practical sweet-spot bounds to avoid heavy-vig 1.15 traps and noisy 6.0+ longshots
MIN_ODDS = 1.45
MAX_ODDS = 3.60
MIN_SINGLE_EV = 0.03
MIN_SINGLE_STEAM_EV = 0.01
MIN_PARLAY_EV = 0.03
MIN_PARLAY_PROB = 0.20


def _leg_allowed(sp: float, prob: float, shift: float, trend_tag: str, is_lead: bool) -> Optional[str]:
    if sp < MIN_ODDS:
        return "赔率偏低"
    if sp > MAX_ODDS:
        return "高赔方差大"
    if prob < 0.22:
        return "胜率偏低"
    if shift < -0.02:
        return "尖峰资金逆向撤退"
    if trend_tag == "过热警示" and is_lead:
        return "资金过热防追高"
    return None


def evaluate_cn_board(entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Evaluates matched CN Jingcai entries for single picks and best 2-leg parlays."""
    singles: List[Dict[str, Any]] = []
    candidate_legs: List[Dict[str, Any]] = []

    for e in entries or []:
        if not e.get("model_probs") or not e.get("ready"):
            continue
        num = e.get("num")
        match_label = f"{e.get('home')} vs {e.get('away')}"
        is_single = bool(e.get("single"))
        tag = str(e.get("trend_tag") or "平稳")
        lead_side = e.get("lead_side")
        shift_vec = e.get("shift") or [0.0, 0.0, 0.0]
        is_hot_steam = tag in ("亚欧共振拉升", "尖峰联动拉升", "多庄联动拉升")

        # 1. Evaluate 3 non-handicap SPF legs
        spf_p = e.get("model_probs") or []
        spf_sp = e.get("cn_sp") or []
        best_match_leg: Optional[Dict[str, Any]] = None

        if len(spf_p) == 3 and len(spf_sp) == 3:
            for i in range(3):
                p = float(spf_p[i])
                sp = float(spf_sp[i])
                ev = round(p * sp - 1.0, 5)
                block = _leg_allowed(sp, p, float(shift_vec[i]), tag, lead_side == i)
                leg = {
                    "id": e["id"],
                    "index": i,
                    "num": num,
                    "league": e.get("league"),
                    "match": match_label,
                    "kick": e.get("kick"),
                    "until": e.get("until"),
                    "single": is_single,
                    "handicap": 0,
                    "market": "胜平负",
                    "side": OUT[i],
                    "sp": round(sp, 2),
                    "prob": round(p, 5),
                    "ev": ev,
                    "stake": kelly_stake(p, sp),
                    "trend_tag": tag,
                    "blocked": block,
                }
                if block is None:
                    if best_match_leg is None or leg["ev"] > best_match_leg["ev"]:
                        best_match_leg = leg
                    thr = MIN_SINGLE_STEAM_EV if (is_hot_steam and lead_side == i) else MIN_SINGLE_EV
                    if is_single and ev >= thr:
                        singles.append(leg)

        # 2. Evaluate 3 handicap RQSPF legs (if available)
        rq_line = e.get("rq_line")
        rq_p = e.get("rq_probs") or []
        rq_sp = e.get("rq_sp") or []
        if rq_line is not None and len(rq_p) == 3 and len(rq_sp) == 3:
            rq_lbl = f"让球({rq_line:+d})"
            for i in range(3):
                p = float(rq_p[i])
                sp = float(rq_sp[i])
                ev = round(p * sp - 1.0, 5)
                # Map home/away shift for handicap legs
                sh_i = float(shift_vec[0]) if i == 0 else (float(shift_vec[2]) if i == 2 else 0.0)
                block = _leg_allowed(sp, p, sh_i, tag, (i == 0 and lead_side == 0) or (i == 2 and lead_side == 2))
                leg = {
                    "id": e["id"],
                    "index": i,
                    "num": num,
                    "league": e.get("league"),
                    "match": match_label,
                    "kick": e.get("kick"),
                    "until": e.get("until"),
                    "single": is_single,
                    "handicap": rq_line,
                    "market": rq_lbl,
                    "side": RQ_OUT[i],
                    "sp": round(sp, 2),
                    "prob": round(p, 5),
                    "ev": ev,
                    "stake": kelly_stake(p, sp),
                    "trend_tag": tag,
                    "blocked": block,
                }
                if block is None:
                    if best_match_leg is None or leg["ev"] > best_match_leg["ev"]:
                        best_match_leg = leg
                    if is_single and ev >= MIN_SINGLE_EV:
                        singles.append(leg)

        if best_match_leg is not None:
            candidate_legs.append(best_match_leg)

    singles.sort(key=lambda x: x["ev"], reverse=True)

    # 3. Evaluate all valid 2-leg parlays across distinct matches
    parlays: List[Dict[str, Any]] = []
    for a, b in itertools.combinations(candidate_legs, 2):
        if a["id"] == b["id"] or a["num"] == b["num"]:
            continue
        p_combo = round(a["prob"] * b["prob"], 5)
        sp_combo = round(a["sp"] * b["sp"], 3)
        ev_combo = round(p_combo * sp_combo - 1.0, 5)
        parlays.append({
            "legs": [a, b],
            "prob": p_combo,
            "odds": sp_combo,
            "ev": ev_combo,
            "stake": kelly_stake(p_combo, sp_combo, fraction=0.20, max_stake=0.02),
            "qualified": bool(ev_combo >= MIN_PARLAY_EV and p_combo >= MIN_PARLAY_PROB),
        })
    parlays.sort(key=lambda x: x["ev"], reverse=True)
    qualified_parlays = [x for x in parlays if x["qualified"]]

    summary_note = ""
    if singles:
        summary_note = f"发现 {len(singles)} 个竞彩单关正期望机会"
    elif qualified_parlays:
        summary_note = f"无单关机会，发现 {len(qualified_parlays)} 组正期望 2 串 1 组合"
    elif parlays:
        top = parlays[0]
        summary_note = f"今日竞彩无达标组合（最高 2 串 1 综合 EV 为 {top['ev']*100:+.1f}%）"
    else:
        summary_note = "今日暂无符合赔率甜区与风控门槛的竞彩场次"

    return {
        "singles": singles[:5],
        "parlays": qualified_parlays[:3],
        "best_reference_parlay": parlays[0] if parlays else None,
        "candidate_count": len(candidate_legs),
        "summary": summary_note,
    }
