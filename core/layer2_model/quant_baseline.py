"""Left Track: Power-method bookmaker devigging + Pure-Python Dixon-Coles modified Poisson model."""

import math
from datetime import datetime
from typing import Dict, List, Optional, Tuple


def power_devig(odds_h: float, odds_d: float, odds_a: float) -> Tuple[float, float, float]:
    """Removes bookmaker overround using the Power Method: sum((1/o_i)^k) = 1.

    Corrects favorite-longshot bias far better than simple multiplicative normalization.
    """
    q = (1.0 / odds_h, 1.0 / odds_d, 1.0 / odds_a)
    s = sum(q)
    if s <= 1.0 + 1e-9:
        return q[0] / s, q[1] / s, q[2] / s

    lo, hi = 1.0, 4.0
    while (q[0] ** hi + q[1] ** hi + q[2] ** hi) > 1.0:
        hi *= 2.0
    for _ in range(55):
        mid = 0.5 * (lo + hi)
        val = q[0] ** mid + q[1] ** mid + q[2] ** mid
        if val > 1.0:
            lo = mid
        else:
            hi = mid
    k = 0.5 * (lo + hi)
    p = (q[0] ** k, q[1] ** k, q[2] ** k)
    ps = sum(p)
    return p[0] / ps, p[1] / ps, p[2] / ps


def simulate_csl_odds(
    odds_h: float,
    odds_d: float,
    odds_a: float,
    target_return: float = 0.865,
) -> Tuple[float, float, float]:
    """Simulates China Sports Lottery (竞彩足球) fixed odds from international market odds."""
    ph, pd, pa = power_devig(odds_h, odds_d, odds_a)
    ch = max(1.01, round(target_return / ph, 2))
    cd = max(1.01, round(target_return / pd, 2))
    ca = max(1.01, round(target_return / pa, 2))
    return ch, cd, ca


def _dc_tau(x: int, y: int, lh: float, la: float, rho: float) -> float:
    if x == 0 and y == 0:
        return 1.0 - lh * la * rho
    if x == 0 and y == 1:
        return 1.0 + lh * rho
    if x == 1 and y == 0:
        return 1.0 + la * rho
    if x == 1 and y == 1:
        return 1.0 - rho
    return 1.0


class DixonColesModel:
    """Time-decayed, L2-regularized Dixon-Coles modified Poisson model (pure Python)."""

    def __init__(self, xi: float = 0.0018, l2_reg: float = 0.05, max_goals: int = 10):
        self.xi = xi
        self.l2_reg = l2_reg
        self.max_goals = max_goals
        self.mu: float = 0.15
        self.gamma: float = 0.25
        self.rho: float = -0.05
        self.attack: Dict[str, float] = {}
        self.defense: Dict[str, float] = {}
        self.n_matches: int = 0

    @staticmethod
    def _parse_date(date_str: str) -> datetime:
        return datetime.strptime(date_str[:10], "%Y-%m-%d")

    def fit(self, matches: List[Dict], ref_date: Optional[str] = None) -> "DixonColesModel":
        """Fits model parameters on finished matches with exponential time decay."""
        if not matches:
            return self

        parsed = []
        dates = []
        teams = set()
        for m in matches:
            if m.get("fthg") is None or m.get("ftag") is None:
                continue
            dt = self._parse_date(m["match_date"])
            dates.append(dt)
            h_id = m["home_team_id"]
            a_id = m["away_team_id"]
            teams.add(h_id)
            teams.add(a_id)
            has_red = (m.get("hr") or 0) > 0 or (m.get("ar") or 0) > 0
            parsed.append((h_id, a_id, int(m["fthg"]), int(m["ftag"]), dt, has_red))

        if not parsed:
            return self

        self.n_matches = len(parsed)
        ref_dt = self._parse_date(ref_date) if ref_date else max(dates)

        # Build compact integer-indexed arrays for speed
        team_list = sorted(teams)
        t_idx = {t: i for i, t in enumerate(team_list)}
        n_t = len(team_list)

        data = []
        home_by_team: List[List[int]] = [[] for _ in range(n_t)]
        away_by_team: List[List[int]] = [[] for _ in range(n_t)]
        total_w = 0.0
        total_h_goals = 0.0
        total_a_goals = 0.0

        for idx, (h_id, a_id, hg, ag, dt, has_red) in enumerate(parsed):
            days = max(0, (ref_dt - dt).days)
            w = math.exp(-self.xi * days)
            if has_red:
                w *= 0.65  # Down-weight 10-man red-card distortion
            hi = t_idx[h_id]
            ai = t_idx[a_id]
            data.append((hi, ai, hg, ag, w))
            home_by_team[hi].append(idx)
            away_by_team[ai].append(idx)
            total_w += w
            total_h_goals += w * hg
            total_a_goals += w * ag

        # Initialize mu & gamma from empirical weighted goal rates
        mean_a = max(0.3, total_a_goals / max(1e-6, total_w))
        mean_h = max(0.3, total_h_goals / max(1e-6, total_w))
        mu = math.log(mean_a)
        gamma = math.log(mean_h / mean_a)
        alpha = [0.0] * n_t
        beta = [0.0] * n_t
        reg = self.l2_reg

        # Stage 1: Fast damped coordinate Newton-Raphson for weighted regularized Poisson MLE
        for _ in range(18):
            # Update global intercept mu
            g_mu = 0.0
            h_mu = 0.0
            for hi, ai, hg, ag, w in data:
                lh = math.exp(mu + alpha[hi] + beta[ai] + gamma)
                la = math.exp(mu + alpha[ai] + beta[hi])
                g_mu += w * ((hg - lh) + (ag - la))
                h_mu += w * (lh + la)
            mu += max(-0.4, min(0.4, g_mu / (h_mu + 1e-9)))

            # Update home advantage gamma
            g_gam = 0.0
            h_gam = 0.0
            for hi, ai, hg, ag, w in data:
                lh = math.exp(mu + alpha[hi] + beta[ai] + gamma)
                g_gam += w * (hg - lh)
                h_gam += w * lh
            gamma += max(-0.3, min(0.3, g_gam / (h_gam + reg + 1e-9)))

            # Update each team's attack alpha[i]
            for i in range(n_t):
                g_a = -reg * alpha[i]
                h_a = reg
                for idx in home_by_team[i]:
                    hi, ai, hg, _, w = data[idx]
                    lh = math.exp(mu + alpha[hi] + beta[ai] + gamma)
                    g_a += w * (hg - lh)
                    h_a += w * lh
                for idx in away_by_team[i]:
                    hi, ai, _, ag, w = data[idx]
                    la = math.exp(mu + alpha[ai] + beta[hi])
                    g_a += w * (ag - la)
                    h_a += w * la
                alpha[i] += max(-0.5, min(0.5, g_a / (h_a + 1e-9)))

            # Center attack ratings for identifiability
            mean_alpha = sum(alpha) / n_t
            alpha = [a - mean_alpha for a in alpha]
            mu += mean_alpha

            # Update each team's defense beta[i]
            for i in range(n_t):
                g_b = -reg * beta[i]
                h_b = reg
                for idx in home_by_team[i]:
                    hi, ai, _, ag, w = data[idx]
                    la = math.exp(mu + alpha[ai] + beta[hi])
                    g_b += w * (ag - la)
                    h_b += w * la
                for idx in away_by_team[i]:
                    hi, ai, hg, _, w = data[idx]
                    lh = math.exp(mu + alpha[hi] + beta[ai] + gamma)
                    g_b += w * (hg - lh)
                    h_b += w * lh
                beta[i] += max(-0.5, min(0.5, g_b / (h_b + 1e-9)))

            mean_beta = sum(beta) / n_t
            beta = [b - mean_beta for b in beta]
            mu += mean_beta

        # Stage 2: Exact 1D Golden-Section MLE for Dixon-Coles low-score correlation rho
        low_score_items = []
        rho_lo, rho_hi = -0.35, 0.35
        for hi, ai, hg, ag, w in data:
            if hg <= 1 and ag <= 1:
                lh = math.exp(mu + alpha[hi] + beta[ai] + gamma)
                la = math.exp(mu + alpha[ai] + beta[hi])
                low_score_items.append((hg, ag, lh, la, w))
                # Ensure tau > 0 strictly across all low-score observations
                if hg == 0 and ag == 0 and lh * la > 0:
                    rho_hi = min(rho_hi, 0.95 / (lh * la))
                elif hg == 0 and ag == 1 and lh > 0:
                    rho_lo = max(rho_lo, -0.95 / lh)
                elif hg == 1 and ag == 0 and la > 0:
                    rho_lo = max(rho_lo, -0.95 / la)
                elif hg == 1 and ag == 1:
                    rho_hi = min(rho_hi, 0.95)

        def rho_obj(r: float) -> float:
            ll = -0.5 * 0.25 * (r * r)  # mild prior toward 0 to prevent small-sample noise
            for hg, ag, lh, la, w in low_score_items:
                t = _dc_tau(hg, ag, lh, la, r)
                if t <= 1e-9:
                    return -1e18
                ll += w * math.log(t)
            return ll

        if low_score_items and rho_lo < rho_hi:
            a, b = rho_lo, rho_hi
            inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
            c = b - (b - a) * inv_phi
            d = a + (b - a) * inv_phi
            fc, fd = rho_obj(c), rho_obj(d)
            for _ in range(30):
                if fc < fd:
                    a = c
                    c = d
                    fc = fd
                    d = a + (b - a) * inv_phi
                    fd = rho_obj(d)
                else:
                    b = d
                    d = c
                    fd = fc
                    c = b - (b - a) * inv_phi
                    fc = rho_obj(c)
            rho = 0.5 * (a + b)
        else:
            rho = 0.0

        self.mu = mu
        self.gamma = gamma
        self.rho = rho
        self.attack = {team_list[i]: alpha[i] for i in range(n_t)}
        self.defense = {team_list[i]: beta[i] for i in range(n_t)}
        return self

    def expected_goals(self, home_team_id: str, away_team_id: str) -> Tuple[float, float]:
        ah = self.attack.get(home_team_id, 0.0)
        dh = self.defense.get(home_team_id, 0.0)
        aa = self.attack.get(away_team_id, 0.0)
        da = self.defense.get(away_team_id, 0.0)
        lh = math.exp(self.mu + ah + da + self.gamma)
        la = math.exp(self.mu + aa + dh)
        return lh, la

    def predict_scoreline_matrix(self, home_team_id: str, away_team_id: str) -> List[List[float]]:
        """Returns normalized (max_goals+1)x(max_goals+1) scoreline probability matrix."""
        lh, la = self.expected_goals(home_team_id, away_team_id)
        mg = self.max_goals
        ph_vec = [math.exp(-lh)]
        pa_vec = [math.exp(-la)]
        for k in range(1, mg + 1):
            ph_vec.append(ph_vec[-1] * lh / k)
            pa_vec.append(pa_vec[-1] * la / k)

        mat: List[List[float]] = []
        total = 0.0
        for x in range(mg + 1):
            row: List[float] = []
            px = ph_vec[x]
            for y in range(mg + 1):
                prob = px * pa_vec[y]
                if x <= 1 and y <= 1:
                    prob *= max(0.0, _dc_tau(x, y, lh, la, self.rho))
                row.append(prob)
                total += prob
            mat.append(row)

        if total > 0:
            for x in range(mg + 1):
                for y in range(mg + 1):
                    mat[x][y] /= total
        return mat

    def predict_probs(self, home_team_id: str, away_team_id: str) -> Tuple[float, float, float]:
        """Returns (P_H, P_D, P_A) from Dixon-Coles adjusted bivariate Poisson matrix."""
        mat = self.predict_scoreline_matrix(home_team_id, away_team_id)
        mg = self.max_goals
        p_h = p_d = p_a = 0.0
        for x in range(mg + 1):
            for y in range(mg + 1):
                prob = mat[x][y]
                if x > y:
                    p_h += prob
                elif x == y:
                    p_d += prob
                else:
                    p_a += prob
        total = p_h + p_d + p_a
        if total <= 0:
            return 1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0
        return p_h / total, p_d / total, p_a / total

    def predict_full_markets(self, home_team_id: str, away_team_id: str) -> Dict:
        """Returns full market probabilities: 1X2, CSL Handicap (-1/+1), O/U 2.5, BTTS, Top 5 scores."""
        lh, la = self.expected_goals(home_team_id, away_team_id)
        mat = self.predict_scoreline_matrix(home_team_id, away_team_id)
        mg = self.max_goals

        p_h = p_d = p_a = 0.0
        p_over25 = p_btts = 0.0
        # China Sports Lottery Handicap (让球胜平负): goal_line = -1 (home gives 1) or +1 (home gets 1)
        hhad_m1 = [0.0, 0.0, 0.0]  # (H-1 win, H-1 draw, H-1 lose)
        hhad_p1 = [0.0, 0.0, 0.0]  # (H+1 win, H+1 draw, H+1 lose)
        scorelines = []

        for x in range(mg + 1):
            for y in range(mg + 1):
                p = mat[x][y]
                if x > y:
                    p_h += p
                elif x == y:
                    p_d += p
                else:
                    p_a += p
                if (x + y) >= 3:
                    p_over25 += p
                if x >= 1 and y >= 1:
                    p_btts += p
                # Handicap -1: compare (x - 1) vs y
                if (x - 1) > y:
                    hhad_m1[0] += p
                elif (x - 1) == y:
                    hhad_m1[1] += p
                else:
                    hhad_m1[2] += p
                # Handicap +1: compare (x + 1) vs y
                if (x + 1) > y:
                    hhad_p1[0] += p
                elif (x + 1) == y:
                    hhad_p1[1] += p
                else:
                    hhad_p1[2] += p
                if x <= 5 and y <= 5:
                    scorelines.append((f"{x}-{y}", p))

        scorelines.sort(key=lambda t: t[1], reverse=True)
        return {
            "expected_goals": (round(lh, 2), round(la, 2)),
            "1x2": (p_h, p_d, p_a),
            "hhad_minus1": tuple(hhad_m1),
            "hhad_plus1": tuple(hhad_p1),
            "over_2_5": p_over25,
            "under_2_5": 1.0 - p_over25,
            "btts_yes": p_btts,
            "top_scores": [(s, round(p * 100.0, 1)) for s, p in scorelines[:5]],
        }


def compute_quant_baseline(
    dc_probs: Optional[Tuple[float, float, float]],
    market_odds: Optional[Tuple[float, float, float]],
    market_weight: float = 0.70,
) -> Tuple[float, float, float]:
    """Combines Power-Devigged market implied probabilities with Dixon-Coles probabilities."""
    mkt_probs = power_devig(*market_odds) if market_odds else None
    if mkt_probs and dc_probs:
        w = max(0.0, min(1.0, market_weight))
        p_h = w * mkt_probs[0] + (1.0 - w) * dc_probs[0]
        p_d = w * mkt_probs[1] + (1.0 - w) * dc_probs[1]
        p_a = w * mkt_probs[2] + (1.0 - w) * dc_probs[2]
        s = p_h + p_d + p_a
        return p_h / s, p_d / s, p_a / s
    if mkt_probs:
        return mkt_probs
    if dc_probs:
        return dc_probs
    return 1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0
