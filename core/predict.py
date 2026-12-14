"""Single-league pre-match inference. No network, database or system clock."""
import json
from pathlib import Path
from layer2_model.ensemble import compute_full_quant_probs
from layer2_model.features_elo import EloFormEngine
from layer2_model.fusion import fuse_probabilities
from layer2_model.ml_fusion import MultinomialMetaLearner, extract_feature_vector
from layer2_model.quant_baseline import DixonColesModel, power_devig
from layer2_model.offline import _offline_rule_evaluate

ROOT = Path(__file__).resolve().parent


def predict(history, h_id, a_id, scan_date, market_odds=None, **item):
    """Dates use YYYY-MM-DD. Pass completed matches for a single league."""
    hist = sorted((m for m in history if m['match_date'] < scan_date and
                   m.get('ftr') in ('H', 'D', 'A') and m.get('fthg') is not None
                   and m.get('ftag') is not None), key=lambda m: m['match_date'])
    model_cfg = json.loads((ROOT / 'model.json').read_text())
    mkt_o = market_odds
    dc = elo = None
    if len(hist) >= 30:
        dc = DixonColesModel(xi=model_cfg['time_decay_xi'], l2_reg=model_cfg['l2_reg'],
                             max_goals=model_cfg['max_goals']).fit(hist, ref_date=scan_date)
        elo = EloFormEngine().fit_history(hist)
    if not mkt_o and not dc:
        raise ValueError('Need either market odds or at least 30 finished matches')
    meta_learner = MultinomialMetaLearner.load(ROOT / 'data/meta_model_base.json')
    full_mkts = dc.predict_full_markets(h_id, a_id) if dc else None
    dc_probs = full_mkts["1x2"] if full_mkts else None
    elo_probs = elo.predict_probs(h_id, a_id, scan_date) if elo else None
    quant_probs = compute_full_quant_probs(mkt_o, dc_probs, elo_probs, model_cfg)

    # Use trained 14-feature ML Meta-Learner when market + DC + Elo are all available
    ml_used = False
    if meta_learner and mkt_o and dc_probs and elo_probs and elo:
        ef = elo.get_features(h_id, a_id, scan_date)
        x_vec = extract_feature_vector(
            p_mkt=power_devig(*mkt_o),
            p_dc=dc_probs,
            p_elo=elo_probs,
            ah_line=item.get("ah_line"),
            ah_home=item.get("ah_home"),
            ah_away=item.get("ah_away"),
            total_line=item.get("total_line"),
            ou25_over=item.get("ou25_over"),
            ou25_under=item.get("ou25_under"),
            fallback_ou25_prob=full_mkts["over_2_5"] if full_mkts else None,
            xg_net_diff=ef["xg_net_diff"],
            rest_diff=ef["rest_diff"],
            ppg_diff=ef["ppg_diff"],
            include_steam=False,
        )
        quant_probs = meta_learner.predict_probs(x_vec)
        ml_used = True


    intel = _offline_rule_evaluate(item.get('intel', ''))
    fused = fuse_probabilities(quant_probs, intel, max_delta=model_cfg['max_intel_delta'])
    return dict(fused, ml_used=ml_used, quant_probs=quant_probs, markets=full_mkts)
