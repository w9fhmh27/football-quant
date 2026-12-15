"""Phase 2 Walk-Forward ML Meta-Learner Training, Feature Ablation & Production Weight Export."""

import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


from layer2_model.features_elo import EloFormEngine, compute_steam_move
from layer2_model.ml_fusion import (
    BASE_FEATURE_NAMES,
    STEAM_FEATURE_NAMES,
    MultinomialMetaLearner,
    extract_feature_vector,
)
from layer2_model.quant_baseline import DixonColesModel, power_devig
from layer2_model.metrics import brier_score, log_loss


def _valid_trio(odds: Optional[Tuple[Any, Any, Any]]) -> bool:
    if not odds or len(odds) != 3:
        return False
    if not all(isinstance(x, (int, float)) and 1.01 < x < 100.0 for x in odds):
        return False
    overround = sum(1.0 / x for x in odds)
    return 0.98 <= overround <= 1.25


def _first_valid_trio(m: Dict[str, Any], prefixes: Tuple[str, ...]) -> Optional[Tuple[float, float, float]]:
    for pref in prefixes:
        t = (m.get(pref + "h"), m.get(pref + "d"), m.get(pref + "a"))
        if _valid_trio(t):
            return float(t[0]), float(t[1]), float(t[2])
    return None


def build_causal_dataset(
    matches_by_league: Dict[str, List[Dict[str, Any]]],
    leagues: Optional[List[str]] = None,
    min_train_matches: int = 240,
    refit_interval_days: int = 21,
) -> List[Dict[str, Any]]:
    """Generates strictly causal out-of-sample base predictions & extended features across all leagues."""
    target_leagues = leagues or ["E0", "D1", "I1", "SP1", "F1"]
    rows: List[Dict[str, Any]] = []

    for lg in target_leagues:
        matches = list(matches_by_league.get(lg, []))
        if len(matches) <= min_train_matches:
            continue

        by_date = defaultdict(list)
        for m in matches:
            by_date[m["match_date"]].append(m)
        sorted_dates = sorted(by_date.keys())

        history: List[Dict[str, Any]] = []
        elo = EloFormEngine()
        dc: Optional[DixonColesModel] = None
        last_fit_dt: Optional[datetime] = None

        for d_str in sorted_dates:
            day_matches = by_date[d_str]
            cur_dt = datetime.strptime(d_str[:10], "%Y-%m-%d")

            if len(history) >= min_train_matches:
                if dc is None or last_fit_dt is None or (cur_dt - last_fit_dt) >= timedelta(days=refit_interval_days):
                    dc = DixonColesModel(xi=0.0018, l2_reg=0.05).fit(history, ref_date=d_str)
                    last_fit_dt = cur_dt

                for m in day_matches:
                    ftr = m["ftr"]
                    if ftr not in ("H", "D", "A"):
                        continue
                    mkt_o = _first_valid_trio(m, ("sharp_", "bfe_close_", "pin_close_", "avg_close_", "pin_", "avg_"))
                    if not mkt_o:
                        continue

                    p_mkt = power_devig(*mkt_o)
                    p_dc = dc.predict_probs(m["home_team_id"], m["away_team_id"])
                    p_elo = elo.predict_probs(m["home_team_id"], m["away_team_id"], d_str)
                    feats = elo.get_features(m["home_team_id"], m["away_team_id"], d_str)

                    # Opening vs Closing sharp steam deltas (filtered for valid overrounds to reject thin-market glitches)
                    open_o = close_o = None
                    for open_pref, close_pref in (("bfe_open_", "bfe_close_"), ("pin_open_", "pin_close_"), ("avg_open_", "avg_close_")):
                        cand_o = _first_valid_trio(m, (open_pref,))
                        cand_c = _first_valid_trio(m, (close_pref,))
                        if cand_o and cand_c:
                            open_o, close_o = cand_o, cand_c
                            break

                    steam_obj = compute_steam_move(open_o, close_o)
                    steam_vec = (
                        (steam_obj["delta_h"], steam_obj["delta_d"], steam_obj["delta_a"])
                        if steam_obj else (0.0, 0.0, 0.0)
                    )
                    p_open = power_devig(*open_o) if open_o else p_mkt

                    x_base = extract_feature_vector(
                        p_mkt=p_mkt,
                        p_dc=p_dc,
                        p_elo=p_elo,
                        ah_line=m.get("ah_line"),
                        ah_home=m.get("ah_home"),
                        ah_away=m.get("ah_away"),
                        ou25_over=m.get("ou25_over"),
                        ou25_under=m.get("ou25_under"),
                        xg_net_diff=feats["xg_net_diff"],
                        rest_diff=feats["rest_diff"],
                        ppg_diff=feats["ppg_diff"],
                        include_steam=False,
                    )
                    x_steam = extract_feature_vector(
                        p_mkt=p_mkt,  # Anchor on latest/closing market + steam deltas to avoid stale-open lag
                        p_dc=p_dc,
                        p_elo=p_elo,
                        ah_line=m.get("ah_line"),
                        ah_home=m.get("ah_home"),
                        ah_away=m.get("ah_away"),
                        ou25_over=m.get("ou25_over"),
                        ou25_under=m.get("ou25_under"),
                        xg_net_diff=feats["xg_net_diff"],
                        rest_diff=feats["rest_diff"],
                        ppg_diff=feats["ppg_diff"],
                        steam_deltas=steam_vec,
                        include_steam=True,
                    )

                    rows.append({
                        "match_id": m["match_id"],
                        "match_date": d_str,
                        "league": lg,
                        "ftr": ftr,
                        "y": {"H": 0, "D": 1, "A": 2}[ftr],
                        "p_mkt": p_mkt,
                        "p_open": p_open,
                        "p_dc": p_dc,
                        "p_elo": p_elo,
                        "x_base": x_base,
                        "x_steam": x_steam,
                    })

            for m in day_matches:
                elo.update(m)
            history.extend(day_matches)

    rows.sort(key=lambda r: (r["match_date"], r["match_id"]))
    return rows


def date_folds(rows, warmup_count, refit_step):
    """Use complete dates on both sides. Never fit on an evaluation-day result."""
    if warmup_count < 1 or refit_step < 1:
        raise ValueError("positive sample counts required")
    dates = [r["match_date"][:10] for r in rows]
    if dates != sorted(dates):
        raise ValueError("sort matches by date before validation")
    def end_of_day(i):
        while i < len(rows) and dates[i] == dates[i-1]:
            i += 1
        return min(i, len(rows))
    start = end_of_day(warmup_count)
    while start < len(rows):
        stop = end_of_day(start + refit_step)
        yield start, stop
        start = stop


def evaluate_walkforward_meta(
    rows: List[Dict[str, Any]],
    warmup_count: int = 3000,
    refit_step: int = 600,
    l2_lambda: float = 0.30,
) -> Dict[str, Any]:
    """Expanding-window walk-forward out-of-sample evaluation for Meta-Learner vs baselines."""
    rows = sorted(rows, key=lambda r: (r["match_date"], r["match_id"]))
    folds = list(date_folds(rows, warmup_count, refit_step))
    if not folds:
        raise ValueError("no evaluation dates after warmup")
    eval_keys = ("dc", "elo", "market_open", "market_close", "ml_base", "ml_steam")
    stats = {k: {"brier": 0.0, "logloss": 0.0, "correct": 0} for k in eval_keys}
    draw_stats = {k: {"brier_d": 0.0} for k in eval_keys}
    eval_n = 0

    meta_base: Optional[MultinomialMetaLearner] = None
    meta_steam: Optional[MultinomialMetaLearner] = None
    starts = {start for start, _ in folds}
    for i in range(folds[0][0], len(rows)):
        if i in starts:
            X_b = [rows[j]["x_base"] for j in range(i)]
            X_s = [rows[j]["x_steam"] for j in range(i)]
            y_tr = [rows[j]["y"] for j in range(i)]
            meta_base = MultinomialMetaLearner(BASE_FEATURE_NAMES, l2_lambda=l2_lambda, lr=0.05, epochs=120, market_offset=True).fit(X_b, y_tr)
            meta_steam = MultinomialMetaLearner(STEAM_FEATURE_NAMES, l2_lambda=l2_lambda, lr=0.05, epochs=120, market_offset=True).fit(X_s, y_tr)


        r = rows[i]
        ftr = r["ftr"]
        y_draw = 1.0 if ftr == "D" else 0.0

        preds = {
            "dc": r["p_dc"],
            "elo": r["p_elo"],
            "market_open": r["p_open"],
            "market_close": r["p_mkt"],
            "ml_base": meta_base.predict_probs(r["x_base"]),
            "ml_steam": meta_steam.predict_probs(r["x_steam"]),
        }
        for k, probs in preds.items():
            stats[k]["brier"] += brier_score(probs, ftr)
            stats[k]["logloss"] += log_loss(probs, ftr)
            draw_stats[k]["brier_d"] += (probs[1] - y_draw) ** 2
            pred_c = ("H", "D", "A")[max(range(3), key=lambda idx: probs[idx])]
            if pred_c == ftr:
                stats[k]["correct"] += 1
        eval_n += 1

    summary = {}
    for k in eval_keys:
        summary[k] = {
            "brier_score": round(stats[k]["brier"] / eval_n, 5),
            "log_loss": round(stats[k]["logloss"] / eval_n, 5),
            "draw_brier": round(draw_stats[k]["brier_d"] / eval_n, 5),
            "accuracy_pct": round(100.0 * stats[k]["correct"] / eval_n, 2),
        }
    return {"eval_matches": eval_n, "l2_lambda": l2_lambda, "metrics": summary,
            "folds": [{"train_through": rows[a-1]["match_date"], "test_from": rows[a]["match_date"],
                       "test_through": rows[b-1]["match_date"], "n": b-a} for a, b in folds]}


def train_and_save_production_meta(
    matches_by_league: Dict[str, List[Dict[str, Any]]],
    out_dir: str,
) -> Dict[str, Any]:
    """Runs full walk-forward validation + L2 grid check, then trains & saves production weights."""
    rows = build_causal_dataset(matches_by_league)

    # Reserve the last complete block for reporting. The grid never sees it.
    folds = list(date_folds(rows, 3000, 2000))
    if len(folds) < 2:
        raise ValueError("need a validation block and a separate test block")
    cutoff = folds[-1][0]
    development = rows[:cutoff]
    best_eval = None
    for lam in (0.10, 0.30, 0.60, 1.00):
        ev = evaluate_walkforward_meta(development, warmup_count=3000, refit_step=2000, l2_lambda=lam)
        print(
            f"[CV L2={lam:.3f}] ml_base LogLoss={ev['metrics']['ml_base']['log_loss']:.5f}, "
            f"ml_steam LogLoss={ev['metrics']['ml_steam']['log_loss']:.5f}, "
            f"mkt_close LogLoss={ev['metrics']['market_close']['log_loss']:.5f}",
            flush=True,
        )
        if best_eval is None or ev["metrics"]["ml_base"]["log_loss"] < best_eval["metrics"]["ml_base"]["log_loss"]:
            best_eval = ev

    best_lam = best_eval["l2_lambda"]

    validation = best_eval
    best_eval = evaluate_walkforward_meta(rows, warmup_count=cutoff, refit_step=len(rows), l2_lambda=best_lam)
    # Fit production residual stacking models on all causal rows
    X_all_base = [r["x_base"] for r in rows]
    X_all_steam = [r["x_steam"] for r in rows]
    y_all = [r["y"] for r in rows]

    prod_base = MultinomialMetaLearner(BASE_FEATURE_NAMES, l2_lambda=best_lam, lr=0.05, epochs=120, market_offset=True).fit(X_all_base, y_all)
    prod_steam = MultinomialMetaLearner(STEAM_FEATURE_NAMES, l2_lambda=best_lam, lr=0.05, epochs=120, market_offset=True).fit(X_all_steam, y_all)

    base_path = os.path.join(out_dir, "meta_model_base.json")
    steam_path = os.path.join(out_dir, "meta_model_steam.json")
    prod_base.save(base_path, metadata={"trained_samples": len(rows), "trained_through": rows[-1]["match_date"], "oos_eval": best_eval})
    prod_steam.save(steam_path, metadata={"trained_samples": len(rows), "trained_through": rows[-1]["match_date"], "oos_eval": best_eval})

    report = {
        "total_causal_samples": len(rows),
        "validation_walkforward": validation,
        "oos_walkforward_eval": best_eval,
        "top_features_base": prod_base.feature_importance()[:10],
        "top_features_steam": prod_steam.feature_importance()[:10],
        "model_files": {"base": base_path, "steam": steam_path},
    }
    report_path = os.path.join(out_dir, "ml_ablation_report.json")
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    return report
