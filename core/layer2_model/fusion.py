"""Dual-track probability fusion with strict +-max_delta cap and hard Veto SKIP gate."""

from typing import Any, Dict, Tuple


def fuse_probabilities(
    quant_probs: Tuple[float, float, float],
    intel: Dict[str, Any],
    max_delta: float = 0.05,
) -> Dict[str, Any]:
    """Fuses left-track quant probabilities with right-track intel adjustments.

    Hard rules:
      1. If intel['veto'] is True -> decision = 'SKIP', probabilities remain at quant baseline.
      2. Otherwise -> each outcome adjustment is clipped to [-max_delta, +max_delta], then renormalized.
    """
    qh, qd, qa = quant_probs
    if intel.get("veto"):
        return {
            "final_probs": (qh, qd, qa),
            "decision": "SKIP",
            "veto": True,
            "veto_reason": intel.get("veto_reason") or "触发风控一票否决",
            "summary": intel.get("summary", ""),
        }

    dh = max(-max_delta, min(max_delta, float(intel.get("home_delta", 0.0))))
    dd = max(-max_delta, min(max_delta, float(intel.get("draw_delta", 0.0))))
    da = max(-max_delta, min(max_delta, float(intel.get("away_delta", 0.0))))

    fh = max(0.01, qh + dh)
    fd = max(0.01, qd + dd)
    fa = max(0.01, qa + da)
    s = fh + fd + fa
    return {
        "final_probs": (fh / s, fd / s, fa / s),
        "decision": "PLAY",
        "veto": False,
        "veto_reason": "",
        "summary": intel.get("summary", ""),
    }
