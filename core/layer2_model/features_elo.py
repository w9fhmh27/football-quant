"""Phase 2 Feature Engineering: Dynamic Elo, Shot-based Proxy-xG Form, Rest Days, and Steam-Move Detector."""

import math
from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from layer2_model.quant_baseline import power_devig


def compute_proxy_xg(shots: Optional[int], sot: Optional[int], goals: Optional[int]) -> float:
    """Computes shot-based proxy xG when official shot stats exist; falls back to goals."""
    if shots is not None and sot is not None and shots >= 0 and sot >= 0:
        off_target = max(0, shots - sot)
        return 0.055 * off_target + 0.295 * sot
    return float(goals) if goals is not None else 1.25


def compute_steam_move(
    open_odds: Optional[Tuple[float, float, float]],
    close_odds: Optional[Tuple[float, float, float]],
) -> Optional[Dict[str, float]]:
    """Measures probability shift from opening odds to closing/latest odds (sharp steam signal)."""
    if not (open_odds and close_odds):
        return None
    p_open = power_devig(*open_odds)
    p_close = power_devig(*close_odds)
    dh = p_close[0] - p_open[0]
    dd = p_close[1] - p_open[1]
    da = p_close[2] - p_open[2]
    deltas = {"H": dh, "D": dd, "A": da}
    best_code = max(deltas, key=lambda k: deltas[k])
    return {
        "delta_h": dh,
        "delta_d": dd,
        "delta_a": da,
        "max_steam_code": best_code,
        "max_steam_delta": deltas[best_code],
    }


class EloFormEngine:
    """Strictly causal Dynamic Elo + Proxy-xG EMA + Rest-Days feature & probability engine."""

    def __init__(
        self,
        base_elo: float = 1500.0,
        k_factor: float = 22.0,
        home_adv: float = 55.0,
        xg_alpha: float = 0.18,
    ):
        self.base_elo = base_elo
        self.k_factor = k_factor
        self.home_adv = home_adv
        self.xg_alpha = xg_alpha

        self.elo: Dict[str, float] = defaultdict(lambda: base_elo)
        self.last_date: Dict[str, datetime] = {}
        self.att_xg: Dict[str, float] = defaultdict(lambda: 1.30)
        self.def_xg: Dict[str, float] = defaultdict(lambda: 1.30)
        self.recent_pts: Dict[str, List[float]] = defaultdict(list)
        self.games_played: Dict[str, int] = defaultdict(int)

    @staticmethod
    def _dt(date_str: str) -> datetime:
        return datetime.strptime(date_str[:10], "%Y-%m-%d")

    def _season_regress_if_needed(self, team_id: str, cur_dt: datetime) -> None:
        prev = self.last_date.get(team_id)
        if prev is not None and (cur_dt - prev).days > 45:
            # Off-season mean reversion (25% back toward league mean 1500)
            self.elo[team_id] = 0.75 * self.elo[team_id] + 0.25 * self.base_elo
            self.att_xg[team_id] = 0.70 * self.att_xg[team_id] + 0.30 * 1.30
            self.def_xg[team_id] = 0.70 * self.def_xg[team_id] + 0.30 * 1.30
            self.recent_pts[team_id] = []

    def get_features(self, home_id: str, away_id: str, match_date: str) -> Dict[str, float]:
        cur_dt = self._dt(match_date)
        h_elo = self.elo[home_id]
        a_elo = self.elo[away_id]
        h_att, h_def = self.att_xg[home_id], self.def_xg[home_id]
        a_att, a_def = self.att_xg[away_id], self.def_xg[away_id]
        h_pts = self.recent_pts[home_id]
        a_pts = self.recent_pts[away_id]
        if home_id in self.last_date and (cur_dt - self.last_date[home_id]).days > 45:
            h_elo = 0.75 * h_elo + 0.25 * self.base_elo
            h_att = 0.70 * h_att + 0.30 * 1.30
            h_def = 0.70 * h_def + 0.30 * 1.30
            h_pts = []
        if away_id in self.last_date and (cur_dt - self.last_date[away_id]).days > 45:
            a_elo = 0.75 * a_elo + 0.25 * self.base_elo
            a_att = 0.70 * a_att + 0.30 * 1.30
            a_def = 0.70 * a_def + 0.30 * 1.30
            a_pts = []

        h_rest = (cur_dt - self.last_date[home_id]).days if home_id in self.last_date else 7
        a_rest = (cur_dt - self.last_date[away_id]).days if away_id in self.last_date else 7
        h_rest = min(14, max(2, h_rest))
        a_rest = min(14, max(2, a_rest))

        h_xg_net = h_att - h_def
        a_xg_net = a_att - a_def

        h_ppg = sum(h_pts[-6:]) / len(h_pts[-6:]) if h_pts else 1.35
        a_ppg = sum(a_pts[-6:]) / len(a_pts[-6:]) if a_pts else 1.35

        return {
            "elo_diff": (h_elo - a_elo) + self.home_adv,
            "home_elo": h_elo,
            "away_elo": a_elo,
            "xg_net_diff": h_xg_net - a_xg_net,
            "rest_diff": float(h_rest - a_rest),
            "ppg_diff": h_ppg - a_ppg,
        }

    def predict_probs(self, home_id: str, away_id: str, match_date: str) -> Tuple[float, float, float]:
        """Produces calibrated 3-way (P_H, P_D, P_A) probabilities from Elo + Proxy-xG + Rest Days."""
        f = self.get_features(home_id, away_id, match_date)
        # Composite strength index (in Elo-equivalent points)
        eff_diff = (
            f["elo_diff"]
            + 38.0 * f["xg_net_diff"]
            + 2.5 * f["rest_diff"]
        )
        # Logistic expected score for Home
        e_home = 1.0 / (1.0 + 10.0 ** (-eff_diff / 400.0))
        # Draw probability peaks at ~0.285 when teams are evenly matched, decays with mismatch
        p_draw = 0.285 * math.exp(-((eff_diff / 315.0) ** 2))
        p_draw = max(0.06, min(0.32, p_draw))

        # Split remaining non-draw probability while preserving E[score] = p_h + 0.5 * p_d = e_home
        p_h = e_home - 0.5 * p_draw
        p_a = 1.0 - p_h - p_draw
        p_h = max(0.02, p_h)
        p_a = max(0.02, p_a)
        s = p_h + p_draw + p_a
        return p_h / s, p_draw / s, p_a / s

    def update(self, match: Dict) -> None:
        """Updates Elo, Proxy-xG EMA, and recent form strictly AFTER match completion."""
        h_id = match["home_team_id"]
        a_id = match["away_team_id"]
        hg = match.get("fthg")
        ag = match.get("ftag")
        ftr = match.get("ftr")
        if hg is None or ag is None or ftr not in ("H", "D", "A"):
            return

        cur_dt = self._dt(match["match_date"])
        self._season_regress_if_needed(h_id, cur_dt)
        self._season_regress_if_needed(a_id, cur_dt)

        # Elo update with margin-of-victory multiplier + red-card outlier damping
        has_red = (match.get("hr") or 0) > 0 or (match.get("ar") or 0) > 0
        diff = (self.elo[h_id] - self.elo[a_id]) + self.home_adv
        e_h = 1.0 / (1.0 + 10.0 ** (-diff / 400.0))
        s_h = 1.0 if ftr == "H" else (0.5 if ftr == "D" else 0.0)
        gd = abs(int(hg) - int(ag))
        mov_mult = 1.0 + 0.45 * math.log(1.0 + gd)
        k_eff = self.k_factor * (0.70 if has_red else 1.0)
        delta = k_eff * mov_mult * (s_h - e_h)
        self.elo[h_id] += delta
        self.elo[a_id] -= delta

        # Prefer real official HxG/AxG when available (100% of 26/27), else shot proxy-xG
        raw_h_xg = match.get("h_xg")
        raw_a_xg = match.get("a_xg")
        if raw_h_xg is not None and raw_a_xg is not None:
            h_xg, a_xg = float(raw_h_xg), float(raw_a_xg)
            h_perf = 0.80 * h_xg + 0.20 * float(hg)
            a_perf = 0.80 * a_xg + 0.20 * float(ag)
        else:
            h_xg = compute_proxy_xg(match.get("hs"), match.get("hst"), hg)
            a_xg = compute_proxy_xg(match.get("as_"), match.get("ast"), ag)
            h_perf = 0.70 * h_xg + 0.30 * float(hg)
            a_perf = 0.70 * a_xg + 0.30 * float(ag)

        a = self.xg_alpha * (0.70 if has_red else 1.0)
        self.att_xg[h_id] = (1.0 - a) * self.att_xg[h_id] + a * h_perf
        self.def_xg[h_id] = (1.0 - a) * self.def_xg[h_id] + a * a_perf
        self.att_xg[a_id] = (1.0 - a) * self.att_xg[a_id] + a * a_perf
        self.def_xg[a_id] = (1.0 - a) * self.def_xg[a_id] + a * h_perf

        # Points & last match date
        h_pts = 3.0 if ftr == "H" else (1.0 if ftr == "D" else 0.0)
        a_pts = 3.0 if ftr == "A" else (1.0 if ftr == "D" else 0.0)
        self.recent_pts[h_id].append(h_pts)
        self.recent_pts[a_id].append(a_pts)
        self.last_date[h_id] = cur_dt
        self.last_date[a_id] = cur_dt
        self.games_played[h_id] += 1
        self.games_played[a_id] += 1

    def fit_history(self, matches: List[Dict]) -> "EloFormEngine":
        for m in matches:
            self.update(m)
        return self
