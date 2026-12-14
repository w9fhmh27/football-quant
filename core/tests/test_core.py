import os
import sys
import tempfile
import unittest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from layer2_model.ensemble import blend_three_way
from layer2_model.features_elo import EloFormEngine, compute_proxy_xg, compute_steam_move
from layer2_model.fusion import fuse_probabilities
from layer2_model.offline import _offline_rule_evaluate
from layer2_model.train_meta import _valid_trio, build_causal_dataset
from predict import predict

def evaluate_match_intel(home, away, text, config):
    return _offline_rule_evaluate(text)

from layer2_model.ml_fusion import (
    BASE_FEATURE_NAMES,
    MultinomialMetaLearner,
    effective_ah_line,
    extract_feature_vector,
    implied_over25_from_total,
)
from layer2_model.quant_baseline import DixonColesModel, power_devig, simulate_csl_odds

class TestFootballQuantSystem(unittest.TestCase):
    def test_power_devig_invariants(self):
        ph, pd, pa = power_devig(1.80, 3.60, 4.50)
        self.assertAlmostEqual(ph + pd + pa, 1.0, places=6)
        self.assertGreater(ph, pd)
        self.assertGreater(pd, pa)
        # Power devig should shift probability slightly toward favorite vs naive multiplicative
        raw_inv = 1 / 1.80 + 1 / 3.60 + 1 / 4.50
        naive_h = (1 / 1.80) / raw_inv
        self.assertGreater(ph, naive_h)

    def test_dixon_coles_fit_and_full_markets(self):
        matches = [
            {"match_date": "2026-09-01", "home_team_id": "A", "away_team_id": "B", "fthg": 2, "ftag": 0, "ftr": "H"},
            {"match_date": "2026-09-08", "home_team_id": "B", "away_team_id": "C", "fthg": 1, "ftag": 1, "ftr": "D"},
            {"match_date": "2026-09-15", "home_team_id": "C", "away_team_id": "A", "fthg": 0, "ftag": 3, "ftr": "A"},
            {"match_date": "2026-09-22", "home_team_id": "A", "away_team_id": "C", "fthg": 2, "ftag": 1, "ftr": "H"},
            {"match_date": "2026-09-29", "home_team_id": "B", "away_team_id": "A", "fthg": 0, "ftag": 1, "ftr": "A"},
            {"match_date": "2026-10-06", "home_team_id": "C", "away_team_id": "B", "fthg": 1, "ftag": 0, "ftr": "H"},
        ]
        dc = DixonColesModel().fit(matches, ref_date="2026-10-10")
        mkts = dc.predict_full_markets("A", "B")
        self.assertAlmostEqual(sum(mkts["1x2"]), 1.0, places=5)
        self.assertAlmostEqual(sum(mkts["hhad_minus1"]), 1.0, places=5)
        self.assertAlmostEqual(sum(mkts["hhad_plus1"]), 1.0, places=5)
        self.assertAlmostEqual(mkts["over_2_5"] + mkts["under_2_5"], 1.0, places=5)
        self.assertGreater(mkts["1x2"][0], mkts["1x2"][2])  # Team A dominated B
        self.assertEqual(len(mkts["top_scores"]), 5)

    def test_elo_form_and_steam_move(self):
        eng = EloFormEngine()
        p0 = eng.predict_probs("T1", "T2", "2026-10-01")
        self.assertAlmostEqual(sum(p0), 1.0, places=6)
        eng.update({"match_date": "2026-10-01", "home_team_id": "T1", "away_team_id": "T2", "fthg": 3, "ftag": 0, "ftr": "H", "hs": 18, "as_": 5, "hst": 8, "ast": 1})
        self.assertGreater(eng.elo["T1"], 1500.0)
        self.assertLess(eng.elo["T2"], 1500.0)
        self.assertGreater(compute_proxy_xg(18, 8, 3), compute_proxy_xg(5, 1, 0))

        steam = compute_steam_move((2.20, 3.30, 3.40), (1.85, 3.50, 4.40))
        self.assertIsNotNone(steam)
        self.assertEqual(steam["max_steam_code"], "H")
        self.assertGreater(steam["max_steam_delta"], 0.05)

    def test_fusion_veto_and_delta_cap(self):
        q = (0.50, 0.25, 0.25)
        veto_intel = evaluate_match_intel("多特", "霍村", "主队防线核心同时伤缺且存在联赛分心轮换风险", {"llm": {"api_key": ""}})
        fused_v = fuse_probabilities(q, veto_intel, max_delta=0.05)
        self.assertEqual(fused_v["decision"], "SKIP")
        self.assertTrue(fused_v["veto"])
        self.assertEqual(fused_v["final_probs"], q)

        extreme_intel = {"home_delta": 0.40, "draw_delta": -0.30, "away_delta": 0.0, "veto": False}
        fused_ok = fuse_probabilities(q, extreme_intel, max_delta=0.05)
        self.assertEqual(fused_ok["decision"], "PLAY")
        self.assertAlmostEqual(sum(fused_ok["final_probs"]), 1.0, places=6)
        self.assertLessEqual(abs(fused_ok["final_probs"][0] - q[0]), 0.08)

    def test_ml_meta_learner_production_weights(self):
        base_model_path = os.path.join(BASE_DIR, "data", "meta_model_base.json")
        self.assertTrue(os.path.exists(base_model_path), "Production meta_model_base.json must exist")
        ml = MultinomialMetaLearner.load(base_model_path)
        x = extract_feature_vector(
            p_mkt=(0.60, 0.24, 0.16),
            p_dc=(0.58, 0.25, 0.17),
            p_elo=(0.62, 0.22, 0.16),
            ah_line=-0.75,
            ou25_over=1.85,
            ou25_under=1.95,
            xg_net_diff=0.55,
            rest_diff=1.0,
            ppg_diff=0.4,
            include_steam=False,
        )
        p = ml.predict_probs(x)
        self.assertAlmostEqual(sum(p), 1.0, places=6)
        self.assertGreater(p[0], p[2])


    def test_steam_model(self):
        ml = MultinomialMetaLearner.load(os.path.join(BASE_DIR,'data','meta_model_steam.json'))
        p = (.50,.30,.20)
        x = extract_feature_vector(p,p,p,include_steam=True,steam_deltas=(.03,-.01,-.02))
        self.assertEqual(len(x),17)
        self.assertAlmostEqual(sum(ml.predict_probs(x)),1.0,places=6)

    def test_pipeline(self):
        self.assertEqual(build_causal_dataset({}), [])
        odds=(2.1,3.2,3.5)
        history=[dict(match_date=f'2025-01-{i:02d}',home_team_id='A' if i%2 else 'B',
                      away_team_id='B' if i%2 else 'A',fthg=i%3,ftag=1,ftr=('A','D','H')[i%3])
                 for i in range(1,31)]
        before=predict(history,'A','B','2025-01-30',odds)
        self.assertFalse(before['ml_used'])
        after=predict(history,'A','B','2025-02-01',odds)
        self.assertTrue(after['ml_used'])
        self.assertAlmostEqual(sum(after['final_probs']),1.,places=6)
        self.assertEqual(after,predict(history+[dict(history[0],match_date='2025-02-01')],'A','B','2025-02-01',odds))

    def test_effective_ah_and_poisson_total_conversion(self):
        self.assertAlmostEqual(effective_ah_line(-0.5, 1.91, 1.91), -0.5, places=3)
        self.assertLess(effective_ah_line(-0.5, 1.45, 2.75), -0.80)
        self.assertGreater(effective_ah_line(-0.5, 2.45, 1.55), -0.25)

        p25 = implied_over25_from_total(2.5, 1.90, 1.90)
        self.assertAlmostEqual(p25, 0.5, places=3)
        p35 = implied_over25_from_total(3.5, 1.90, 1.90)
        self.assertGreater(p35, 0.70)
        p15 = implied_over25_from_total(1.5, 1.90, 1.90)
        self.assertLess(p15, 0.30)
        p30 = implied_over25_from_total(3.0, 1.90, 1.90)
        self.assertGreater(p30, 0.55)
        self.assertLess(p30, p35)

    def test_elo_cross_season_get_features_regression(self):
        eng = EloFormEngine()
        eng.update({"match_date": "2026-05-10", "home_team_id": "A", "away_team_id": "B", "fthg": 4, "ftag": 0, "ftr": "H", "hs": 20, "as_": 3, "hst": 10, "ast": 1})
        in_season = eng.get_features("A", "B", "2026-05-17")
        next_season = eng.get_features("A", "B", "2026-08-15")
        self.assertGreater(abs(in_season["ppg_diff"]), 0.0)
        self.assertEqual(next_season["ppg_diff"], 0.0)
        self.assertLess(abs(next_season["xg_net_diff"]), abs(in_season["xg_net_diff"]))

    def test_residual_meta_offset_and_valid_trio(self):
        ml = MultinomialMetaLearner(BASE_FEATURE_NAMES, market_offset=True)
        ml.is_fitted = True
        p_mkt = (0.62, 0.23, 0.15)
        x = extract_feature_vector(p_mkt, (0.50, 0.25, 0.25), (0.50, 0.25, 0.25))
        p_zero = ml.predict_probs(x)
        for a, b in zip(p_zero, p_mkt):
            self.assertAlmostEqual(a, b, places=6)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "m.json")
            ml.save(path)
            loaded = MultinomialMetaLearner.load(path)
            self.assertTrue(loaded.market_offset)
            for a, b in zip(loaded.predict_probs(x), p_mkt):
                self.assertAlmostEqual(a, b, places=6)

            # Legacy weights JSON without market_offset key must remain backward-compatible
            import json
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            raw.pop("market_offset", None)
            legacy_path = os.path.join(tmp, "legacy.json")
            with open(legacy_path, "w", encoding="utf-8") as f:
                json.dump(raw, f)
            self.assertFalse(MultinomialMetaLearner.load(legacy_path).market_offset)

        self.assertTrue(_valid_trio((2.10, 3.40, 3.50)))
        self.assertFalse(_valid_trio((1.05, 1.01, 1.05)))
        self.assertFalse(_valid_trio((1.0, 3.5, 4.0)))

    def test_unified_market_pricing_and_kelly(self):
        from layer2_model.market_pricing import kelly_stake, price_all_markets
        # Strong home favorite + high total
        res = price_all_markets((0.72, 0.16, 0.12), ou25_prob=0.68, ah_eff=-1.45)
        self.assertGreater(res["lambda_home"], res["lambda_away"])
        self.assertAlmostEqual(sum(res["implied_1x2"]), 1.0, places=4)
        self.assertLess(abs(res["implied_1x2"][0] - 0.72), 0.03)
        self.assertLess(abs(res["over_2_5"] - 0.68), 0.04)
        for k in ("-2", "-1", "+1", "+2"):
            self.assertAlmostEqual(sum(res["hhad"][k]), 1.0, places=4)
        # Home -1 win prob must be strictly less than Home 1X2 win prob
        self.assertLess(res["hhad"]["-1"][0], res["implied_1x2"][0])
        self.assertAlmostEqual(res["btts_yes"] + res["btts_no"], 1.0, places=4)
        self.assertEqual(len(res["top_scores"]), 3)
        # Quarter-Kelly stake invariants
        self.assertEqual(kelly_stake(0.45, 2.00), 0.0)
        self.assertGreater(kelly_stake(0.55, 2.00), 0.0)
        self.assertLessEqual(kelly_stake(0.90, 5.00), 0.03)
