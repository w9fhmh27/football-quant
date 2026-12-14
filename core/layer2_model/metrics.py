import math
from typing import Tuple

def brier_score(probs: Tuple[float, float, float], actual_ftr: str) -> float:
    """Multi-class Brier score for (H, D, A); lower is better (0 = perfect)."""
    y = (
        1.0 if actual_ftr == "H" else 0.0,
        1.0 if actual_ftr == "D" else 0.0,
        1.0 if actual_ftr == "A" else 0.0,
    )
    return sum((probs[i] - y[i]) ** 2 for i in range(3))

def log_loss(probs: Tuple[float, float, float], actual_ftr: str) -> float:
    idx = {"H": 0, "D": 1, "A": 2}[actual_ftr]
    p = max(1e-9, min(1.0, probs[idx]))
    return -math.log(p)
