from typing import Dict, Any

def _offline_rule_evaluate(news_text: str) -> Dict[str, Any]:
    """Deterministic local rule engine when no LLM API key is configured."""
    txt = (news_text or "").strip()
    if not txt:
        return {
            "home_delta": 0.0,
            "draw_delta": 0.0,
            "away_delta": 0.0,
            "veto": False,
            "veto_reason": "",
            "summary": "无额外赛前情报，沿用量化基准概率",
            "mode": "offline_rule",
        }

    # Hard Veto triggers (extreme lineup/rotation uncertainty)
    veto_keywords = ["大面积轮换", "防线核心同时伤缺", "全替补", "联赛分心轮换", "主力门将及中卫同时缺阵", "veto"]
    for kw in veto_keywords:
        if kw in txt.lower() or kw in txt:
            return {
                "home_delta": 0.0,
                "draw_delta": 0.0,
                "away_delta": 0.0,
                "veto": True,
                "veto_reason": txt[:60],
                "summary": f"触发高危情报风控：{txt[:60]}",
                "mode": "offline_rule",
            }

    h_d, d_d, a_d = 0.0, 0.0, 0.0
    if any(k in txt for k in ("主队体能受限", "主队双赛疲惫", "主队主力缺阵", "主队伤停")):
        h_d -= 0.020
        d_d += 0.015
        a_d += 0.005
    if any(k in txt for k in ("客队防守稳健", "保守战术", "打平即出线", "场面胶着", "互有顾忌")):
        h_d -= 0.010
        d_d += 0.020
        a_d -= 0.010
    if any(k in txt for k in ("主队全主力", "主场战意极强", "客队多名主力缺阵", "客队轮换")):
        h_d += 0.015
        a_d -= 0.015
    if any(k in txt for k in ("客队全主力", "客队抢分战意强")):
        a_d += 0.015
        h_d -= 0.015

    return {
        "home_delta": round(h_d, 4),
        "draw_delta": round(d_d, 4),
        "away_delta": round(a_d, 4),
        "veto": False,
        "veto_reason": "",
        "summary": f"离线规则情报解析完成（微调 H:{h_d:+.3f}, D:{d_d:+.3f}, A:{a_d:+.3f}）",
        "mode": "offline_rule",
    }
