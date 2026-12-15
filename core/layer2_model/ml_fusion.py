"""Phase 2 ML Meta-Learner: Strictly Causal L2-Regularized Multinomial Softmax Stacking.

Combines:
  - Sharp Market Power-Devig log-probabilities (Betfair Exchange / Pinnacle)
  - Dixon-Coles modified Poisson log-probabilities
  - Dynamic Elo + Real/Proxy xG + Rest Days log-probabilities
  - Extended Market features: Asian Handicap line (ah_line) & Over/Under 2.5 implied prob
  - Team form features: net xG diff, rest days diff, recent PPG diff
  - Optional Steam-Move features: opening -> latest implied probability deltas
"""

import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple


BASE_FEATURE_NAMES = [
    "log_mkt_h", "log_mkt_d", "log_mkt_a",
    "log_dc_h", "log_dc_d", "log_dc_a",
    "log_elo_h", "log_elo_d", "log_elo_a",
    "ah_line",
    "ou25_prob",
    "xg_net_diff",
    "rest_diff",
    "ppg_diff",
]

STEAM_FEATURE_NAMES = BASE_FEATURE_NAMES + [
    "steam_h", "steam_d", "steam_a",
]


def _safe_log(p: float) -> float:
    return math.log(max(1e-4, min(0.9999, p)))


def implied_over25_prob(over_o: Optional[float], under_o: Optional[float]) -> float:
    """Devigs 2-way Over/Under 2.5 odds into implied P(Over 2.5); returns 0.50 if unavailable."""
    if not (over_o and under_o) or over_o <= 1.0 or under_o <= 1.0:
        return 0.50
    q_o = 1.0 / over_o
    q_u = 1.0 / under_o
    return q_o / (q_o + q_u)


def _poisson_cdf(k: int, lam: float) -> float:
    p = math.exp(-lam)
    s = p
    for i in range(1, k + 1):
        p *= lam / i
        s += p
    return s


def implied_over25_from_total(
    total_line: Optional[float],
    over_o: Optional[float],
    under_o: Optional[float],
) -> Optional[float]:
    """Converts any 2-way market total line (e.g. 1.5, 2.5, 3.0, 3.5, 4.5) to implied P(Over 2.5)."""
    if not all(isinstance(v, (int, float)) and math.isfinite(v)
               for v in (total_line, over_o, under_o)):
        return None
    if not 0 < total_line <= 8 or min(over_o, under_o) <= 1:
        return None
    quarters = round(total_line * 4)
    if abs(total_line * 4 - quarters) > 1e-6 or quarters == 0:
        return None
    p_over = under_o / (over_o + under_o)
    if not 0.01 < p_over < 0.99:
        return None
    if quarters == 10:
        return p_over

    # Odd quarter lines settle as half stakes on adjacent half-goal lines.
    # Normalize the expected winning stake by the stake that actually settles.
    parts = (quarters - 1, quarters + 1) if quarters % 2 else (quarters,)

    def prob_over(lam: float) -> float:
        win = push = 0.0
        for part in parts:
            k = part // 4
            win += 1.0 - _poisson_cdf(k, lam)
            if part % 4 == 0:
                push += math.exp(-lam) * lam**k / math.factorial(k)
        return win / max(1e-12, len(parts) - push)

    lo, hi = 1e-6, 32.0
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        if prob_over(mid) < p_over:
            lo = mid
        else:
            hi = mid
    lam = 0.5 * (lo + hi)
    return max(0.01, min(0.99, 1.0 - _poisson_cdf(2, lam)))


def effective_ah_line(
    ah_line: Optional[float],
    ah_home: Optional[float] = None,
    ah_away: Optional[float] = None,
) -> Optional[float]:
    """Adjusts a discrete spread/handicap line using 2-way cover odds to an even-money AH line."""
    if ah_line is None:
        return None
    if ah_home and ah_away and ah_home > 1.0 and ah_away > 1.0:
        qh = 1.0 / ah_home
        qa = 1.0 / ah_away
        p_cover = qh / (qh + qa)
        return float(ah_line) - 2.40 * (p_cover - 0.5)
    return float(ah_line)


def extract_feature_vector(
    p_mkt: Tuple[float, float, float],
    p_dc: Tuple[float, float, float],
    p_elo: Tuple[float, float, float],
    ah_line: Optional[float] = None,
    ou25_over: Optional[float] = None,
    ou25_under: Optional[float] = None,
    fallback_ou25_prob: Optional[float] = None,
    xg_net_diff: float = 0.0,
    rest_diff: float = 0.0,
    ppg_diff: float = 0.0,
    steam_deltas: Optional[Tuple[float, float, float]] = None,
    include_steam: bool = False,
    ah_home: Optional[float] = None,
    ah_away: Optional[float] = None,
    total_line: Optional[float] = None,
) -> List[float]:
    # When Asian Handicap line isn't explicitly supplied, impute from market 1X2 prob spread
    adj_ah = effective_ah_line(ah_line, ah_home, ah_away)
    eff_ah = adj_ah if adj_ah is not None else round(-2.28 * (p_mkt[0] - p_mkt[2]), 3)
    if ou25_over and ou25_under and ou25_over > 1.0 and ou25_under > 1.0:
        if total_line is not None:
            conv = implied_over25_from_total(total_line, ou25_over, ou25_under)
            eff_ou25 = conv if conv is not None else (float(fallback_ou25_prob) if fallback_ou25_prob is not None else 0.50)
        else:
            eff_ou25 = implied_over25_prob(ou25_over, ou25_under)
    elif fallback_ou25_prob is not None:
        eff_ou25 = float(fallback_ou25_prob)
    else:
        eff_ou25 = 0.50

    vec = [
        _safe_log(p_mkt[0]), _safe_log(p_mkt[1]), _safe_log(p_mkt[2]),
        _safe_log(p_dc[0]), _safe_log(p_dc[1]), _safe_log(p_dc[2]),
        _safe_log(p_elo[0]), _safe_log(p_elo[1]), _safe_log(p_elo[2]),
        eff_ah,
        eff_ou25,
        float(xg_net_diff),
        max(-7.0, min(7.0, float(rest_diff))),
        float(ppg_diff),
    ]
    if include_steam:
        if steam_deltas:
            vec.extend([float(steam_deltas[0]), float(steam_deltas[1]), float(steam_deltas[2])])
        else:
            vec.extend([0.0, 0.0, 0.0])
    return vec


class MultinomialMetaLearner:
    """Pure-Python L2-regularized Multinomial Logistic Regression (Residual Softmax Stacking)."""

    def __init__(
        self,
        feature_names: Optional[List[str]] = None,
        l2_lambda: float = 0.15,
        lr: float = 0.05,
        epochs: int = 120,
        market_offset: bool = True,
    ):
        self.feature_names = feature_names or list(BASE_FEATURE_NAMES)
        self.l2_lambda = l2_lambda
        self.lr = lr
        self.epochs = epochs
        self.market_offset = market_offset
        d = len(self.feature_names)
        self.means: List[float] = [0.0] * d
        self.stds: List[float] = [1.0] * d
        # Weights: 3 classes (H=0, D=1, A=2) x d features + 3 biases
        self.W: List[List[float]] = [[0.0] * d for _ in range(3)]
        self.b: List[float] = [0.0, 0.0, 0.0]
        self.is_fitted: bool = False

    @staticmethod
    def _softmax(z0: float, z1: float, z2: float) -> Tuple[float, float, float]:
        m = max(z0, z1, z2)
        e0 = math.exp(z0 - m)
        e1 = math.exp(z1 - m)
        e2 = math.exp(z2 - m)
        s = e0 + e1 + e2
        return e0 / s, e1 / s, e2 / s

    def fit(self, X: List[List[float]], y: List[int]) -> "MultinomialMetaLearner":
        """Fits standardized L2-regularized multinomial logistic regression using Adam."""
        n = len(X)
        if n < 50:
            return self
        d = len(X[0])

        # Compute standardization stats strictly on training set
        means = [0.0] * d
        for row in X:
            for j in range(d):
                means[j] += row[j]
        means = [m / n for m in means]

        stds = [0.0] * d
        for row in X:
            for j in range(d):
                diff = row[j] - means[j]
                stds[j] += diff * diff
        stds = [math.sqrt(v / n) if v > 1e-12 else 1.0 for v in stds]

        Xs = [[(row[j] - means[j]) / stds[j] for j in range(d)] for row in X]
        offsets = [(row[0], row[1], row[2]) if self.market_offset else (0.0, 0.0, 0.0) for row in X]

        W = [[0.0] * d for _ in range(3)]
        b = [0.0, 0.0, 0.0]
        # Adam state
        mW = [[0.0] * d for _ in range(3)]
        vW = [[0.0] * d for _ in range(3)]
        mb = [0.0, 0.0, 0.0]
        vb = [0.0, 0.0, 0.0]
        beta1, beta2, eps = 0.9, 0.999, 1e-8
        lam = self.l2_lambda
        lr = self.lr
        inv_n = 1.0 / n

        for step in range(1, self.epochs + 1):
            gW = [[0.0] * d for _ in range(3)]
            gb = [0.0, 0.0, 0.0]
            w0, w1, w2 = W[0], W[1], W[2]
            b0, b1, b2 = b[0], b[1], b[2]

            for i in range(n):
                xi = Xs[i]
                o0, o1, o2 = offsets[i]
                z0 = o0 + b0
                z1 = o1 + b1
                z2 = o2 + b2
                for j in range(d):
                    v = xi[j]
                    z0 += w0[j] * v
                    z1 += w1[j] * v
                    z2 += w2[j] * v
                p0, p1, p2 = self._softmax(z0, z1, z2)
                yi = y[i]
                e0 = p0 - (1.0 if yi == 0 else 0.0)
                e1 = p1 - (1.0 if yi == 1 else 0.0)
                e2 = p2 - (1.0 if yi == 2 else 0.0)
                gb[0] += e0
                gb[1] += e1
                gb[2] += e2
                gw0, gw1, gw2 = gW[0], gW[1], gW[2]
                for j in range(d):
                    v = xi[j]
                    gw0[j] += e0 * v
                    gw1[j] += e1 * v
                    gw2[j] += e2 * v

            bc1 = 1.0 - (beta1 ** step)
            bc2 = 1.0 - (beta2 ** step)
            for c in range(3):
                # Gentle bias regularization when anchored to market offset to avoid prior drift
                gc_b = gb[c] * inv_n + (0.25 * lam * b[c] if self.market_offset else 0.0)
                mb[c] = beta1 * mb[c] + (1.0 - beta1) * gc_b
                vb[c] = beta2 * vb[c] + (1.0 - beta2) * (gc_b * gc_b)
                b[c] -= lr * (mb[c] / bc1) / (math.sqrt(vb[c] / bc2) + eps)

                wc = W[c]
                gwc = gW[c]
                mwc = mW[c]
                vwc = vW[c]
                for j in range(d):
                    g = gwc[j] * inv_n + lam * wc[j]
                    mwc[j] = beta1 * mwc[j] + (1.0 - beta1) * g
                    vwc[j] = beta2 * vwc[j] + (1.0 - beta2) * (g * g)
                    wc[j] -= lr * (mwc[j] / bc1) / (math.sqrt(vwc[j] / bc2) + eps)

        self.means = means
        self.stds = stds
        self.W = W
        self.b = b
        self.is_fitted = True
        return self

    def predict_probs(self, x: List[float]) -> Tuple[float, float, float]:
        if not self.is_fitted:
            return 1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0
        d = len(self.means)
        xs = [(x[j] - self.means[j]) / self.stds[j] for j in range(d)]
        o0, o1, o2 = (x[0], x[1], x[2]) if self.market_offset else (0.0, 0.0, 0.0)
        z0 = o0 + self.b[0] + sum(self.W[0][j] * xs[j] for j in range(d))
        z1 = o1 + self.b[1] + sum(self.W[1][j] * xs[j] for j in range(d))
        z2 = o2 + self.b[2] + sum(self.W[2][j] * xs[j] for j in range(d))
        return self._softmax(z0, z1, z2)

    def feature_importance(self) -> List[Dict[str, Any]]:
        """Returns L2 norm importance of each standardized feature across the 3 classes."""
        items = []
        for j, name in enumerate(self.feature_names):
            norm = math.sqrt(self.W[0][j] ** 2 + self.W[1][j] ** 2 + self.W[2][j] ** 2)
            items.append({
                "feature": name,
                "importance": round(norm, 4),
                "w_H": round(self.W[0][j], 4),
                "w_D": round(self.W[1][j], 4),
                "w_A": round(self.W[2][j], 4),
            })
        items.sort(key=lambda x: x["importance"], reverse=True)
        return items

    def save(self, path: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        payload = {
            "feature_names": self.feature_names,
            "l2_lambda": self.l2_lambda,
            "market_offset": self.market_offset,
            "means": self.means,
            "stds": self.stds,
            "W": self.W,
            "b": self.b,
            "metadata": metadata or {},
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str) -> "MultinomialMetaLearner":
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        model = cls(
            feature_names=payload["feature_names"],
            l2_lambda=payload.get("l2_lambda", 0.015),
            market_offset=bool(payload.get("market_offset", False)),
        )
        model.means = payload["means"]
        model.stds = payload["stds"]
        model.W = payload["W"]
        model.b = payload["b"]
        model.is_fitted = True
        return model
