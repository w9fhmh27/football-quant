"""Multi-bookmaker odds aggregation, sharp-to-soft lead-lag, and time-series trend analysis.

Supports The Odds API v4 (regions=eu, markets=h2h, 1 credit/league/request) with strict
quota protection, active-league filtering, dynamic TTL caching, and graceful fallback to
single-book time-series tracking when ODDS_API_KEY is not configured.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent
CORE_DIR = ROOT_DIR / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from layer2_model.quant_baseline import power_devig

UTC = timezone.utc

# ESPN league code -> The Odds API v4 sport key
SPORT_KEYS: Dict[str, str] = {
    "eng.1": "soccer_epl",
    "eng.2": "soccer_efl_champ",
    "esp.1": "soccer_spain_la_liga",
    "ita.1": "soccer_italy_serie_a",
    "ger.1": "soccer_germany_bundesliga",
    "fra.1": "soccer_france_ligue_one",
    "ned.1": "soccer_netherlands_eredivisie",
    "por.1": "soccer_portugal_primeira_liga",
    "bel.1": "soccer_belgium_first_div",
}

# Ordered preference for sharpest market benchmark among EU/global bookmakers
SHARP_PRIORITY: Tuple[str, ...] = (
    "pinnacle",
    "betfair_ex_eu",
    "matchbook",
    "smarkets",
    "betfair_ex_uk",
)

BOOK_LABELS: Dict[str, str] = {
    "pinnacle": "Pinnacle",
    "betfair_ex_eu": "Betfair交易所",
    "betfair_ex_uk": "Betfair UK",
    "matchbook": "Matchbook",
    "smarkets": "Smarkets",
    "onexbet": "1xBet",
    "marathonbet": "Marathonbet",
    "unibet_eu": "Unibet",
    "unibet": "Unibet",
    "betsson": "Betsson",
    "coolbet": "Coolbet",
    "tipico_de": "Tipico",
    "nordicbet": "NordicBet",
    "williamhill": "William Hill",
    "bet365": "Bet365",
    "draftkings": "DraftKings",
}

_STOPWORDS = {
    "fc", "cf", "sc", "ac", "as", "sv", "rc", "cd", "ud", "sd", "ss", "us",
    "afc", "cfc", "kv", "kvc", "kaa", "ksv", "rkc", "vvv", "pec", "nec",
    "de", "la", "el", "le", "les", "st", "saint", "club", "sporting",
    "athletic", "atletico", "real", "racing", "olympique", "calcio",
    "united", "city", "town", "rovers", "wanderers", "albion", "hotspur",
    "1", "04", "05", "07", "1846", "1899", "1909", "98", "96", "bsc", "vfl", "vfb", "tsg", "fsv", "rb", "sl", "sk",
}

_TEAM_CANON: Dict[str, str] = {
    "man city": "manchester city",
    "man utd": "manchester united",
    "man united": "manchester united",
    "wolves": "wolverhampton",
    "wolverhampton wanderers": "wolverhampton",
    "spurs": "tottenham",
    "tottenham hotspur": "tottenham",
    "nottm forest": "nottingham forest",
    "brighton and hove albion": "brighton",
    "west brom": "west bromwich",
    "west bromwich albion": "west bromwich",
    "sheff utd": "sheffield united",
    "sheff wed": "sheffield wednesday",
    "qpr": "queens park rangers",
    "inter": "internazionale",
    "inter milan": "internazionale",
    "ac milan": "milan",
    "as roma": "roma",
    "ss lazio": "lazio",
    "hellas verona": "verona",
    "psg": "paris saint germain",
    "paris sg": "paris saint germain",
    "bayern": "bayern munich",
    "fc bayern munchen": "bayern munich",
    "fc bayern munich": "bayern munich",
    "borussia monchengladbach": "monchengladbach",
    "gladbach": "monchengladbach",
    "1 fc koln": "cologne",
    "fc koln": "cologne",
    "fc cologne": "cologne",
    "1 fc union berlin": "union berlin",
    "fsv mainz 05": "mainz",
    "mainz 05": "mainz",
    "fc st pauli": "st pauli",
    "bayer 04 leverkusen": "leverkusen",
    "bayer leverkusen": "leverkusen",
    "borussia dortmund": "dortmund",
    "rb leipzig": "leipzig",
    "eintracht frankfurt": "frankfurt",
    "vfb stuttgart": "stuttgart",
    "sc freiburg": "freiburg",
    "tsg hoffenheim": "hoffenheim",
    "werder bremen": "bremen",
    "athletic bilbao": "athletic club",
    "atletico madrid": "atletico madrid",
    "real betis": "betis",
    "celta de vigo": "celta vigo",
    "deportivo alaves": "alaves",
    "deportivo la coruna": "deportivo",
    "sporting cp": "sporting lisbon",
    "sporting braga": "braga",
    "vitoria sc": "vitoria guimaraes",
    "vitoria de guimaraes": "vitoria guimaraes",
    "psv": "psv eindhoven",
    "az": "az alkmaar",
    "ajax": "ajax amsterdam",
    "feyenoord": "feyenoord rotterdam",
    "union saint gilloise": "union st gilloise",
    "royale union saint gilloise": "union st gilloise",
    "union sg": "union st gilloise",
    "royal antwerp": "antwerp",
    "oh leuven": "oud heverlee leuven",
    "st truiden": "sint truidense",
    "sint truiden": "sint truidense",
    "standard liege": "standard liege",
    "cercle brugge": "cercle brugge",
    "club brugge": "club brugge",
    "kaa gent": "gent",
    "krc genk": "genk",
    "racing genk": "genk",
    "rsc anderlecht": "anderlecht",
    "sporting charleroi": "charleroi",
    "royal charleroi": "charleroi",
}


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _valid_trio(odds: Any) -> bool:
    if not isinstance(odds, (list, tuple)) or len(odds) != 3:
        return False
    if not all(isinstance(x, (int, float)) and math.isfinite(x) and 1.01 < x < 100.0 for x in odds):
        return False
    overround = sum(1.0 / float(x) for x in odds)
    return 0.98 <= overround <= 1.25


def normalize_team(name: str) -> str:
    """Accent-folded lowercase team name with canonical alias mapping."""
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return _TEAM_CANON.get(text, text)


def _team_tokens(name: str) -> set[str]:
    norm = normalize_team(name)
    raw = [tok for tok in norm.split() if len(tok) >= 2]
    filtered = {tok for tok in raw if tok not in _STOPWORDS}
    return filtered or set(raw)


def team_similarity(a: str, b: str) -> float:
    na, nb = normalize_team(a), normalize_team(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.90
    ta, tb = _team_tokens(a), _team_tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    if not inter:
        return 0.0
    return inter / max(len(ta), len(tb))


def parse_odds_api_events(raw_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Parses The Odds API v4 /odds response into normalized per-event bookmaker quotes."""
    parsed: List[Dict[str, Any]] = []
    for ev in raw_events or []:
        home = ev.get("home_team")
        away = ev.get("away_team")
        kick = ev.get("commence_time")
        if not (home and away and kick):
            continue
        books: Dict[str, Dict[str, Any]] = {}
        for bm in ev.get("bookmakers") or []:
            bkey = bm.get("key")
            if not bkey:
                continue
            h2h = next((mk for mk in bm.get("markets") or [] if mk.get("key") == "h2h"), None)
            if not h2h:
                continue
            outcomes = h2h.get("outcomes") or []
            price_h = price_d = price_a = None
            for oc in outcomes:
                oname = str(oc.get("name") or "")
                price = oc.get("price")
                if not isinstance(price, (int, float)) or not math.isfinite(price):
                    continue
                if oname.lower() == "draw":
                    price_d = float(price)
                elif oname == home:
                    price_h = float(price)
                elif oname == away:
                    price_a = float(price)
            trio = (price_h, price_d, price_a)
            if _valid_trio(trio):
                books[bkey] = {
                    "title": BOOK_LABELS.get(bkey, bm.get("title") or bkey),
                    "odds": [round(price_h, 3), round(price_d, 3), round(price_a, 3)],
                    "updated": h2h.get("last_update") or bm.get("last_update"),
                }
        if books:
            parsed.append({
                "event_id": ev.get("id"),
                "home": home,
                "away": away,
                "kick": kick,
                "books": books,
            })
    return parsed


def match_event_to_game(game: Dict[str, Any], events: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Matches an ESPN game dict to a parsed Odds API event by kickoff time + team similarity."""
    g_kick = _parse_iso(game["kick"])
    best_ev = None
    best_score = 0.0
    for ev in events:
        try:
            e_kick = _parse_iso(ev["kick"])
        except Exception:
            continue
        if abs((e_kick - g_kick).total_seconds()) > 2400:  # ±40 min tolerance
            continue
        sh = team_similarity(game["home"], ev["home"])
        sa = team_similarity(game["away"], ev["away"])
        if sh >= 0.5 and sa >= 0.5:
            score = sh + sa
            if score > best_score:
                best_score = score
                best_ev = ev
    return best_ev


def fetch_league_odds(
    sport_key: str,
    api_key: str,
    regions: str = "eu",
    markets: str = "h2h",
    timeout: int = 12,
) -> Tuple[List[Dict[str, Any]], Dict[str, Optional[int]], Optional[str]]:
    """Fetches a single league's multi-book odds from The Odds API v4."""
    qs = urllib.parse.urlencode({
        "apiKey": api_key,
        "regions": regions,
        "markets": markets,
        "oddsFormat": "decimal",
        "dateFormat": "iso",
    })
    url = f"https://api.the-odds-api.com/v4/sports/{sport_key}/odds/?{qs}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; FootballQuant/1.1)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = json.load(resp)
            rem = resp.headers.get("x-requests-remaining")
            used = resp.headers.get("x-requests-used")
            quota = {
                "remaining": int(float(rem)) if rem is not None else None,
                "used": int(float(used)) if used is not None else None,
            }
            return parse_odds_api_events(raw), quota, None
    except urllib.error.HTTPError as exc:
        return [], {}, f"HTTP {exc.code}"
    except Exception as exc:
        return [], {}, f"{type(exc).__name__}: {str(exc)[:80]}"


def summarize_books(
    books: Dict[str, Dict[str, Any]],
    dk_current: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes sharp benchmark, multi-book consensus, dispersion, and best odds."""
    merged: Dict[str, Dict[str, Any]] = {k: dict(v) for k, v in (books or {}).items()}
    if dk_current and all(k in dk_current for k in ("h", "d", "a")):
        dk_trio = [float(dk_current["h"]), float(dk_current["d"]), float(dk_current["a"])]
        if _valid_trio(dk_trio) and "draftkings" not in merged:
            merged["draftkings"] = {"title": "DraftKings", "odds": dk_trio, "updated": None}

    probs_by_book: Dict[str, Tuple[float, float, float]] = {}
    overrounds: Dict[str, float] = {}
    for bkey, info in merged.items():
        trio = info.get("odds")
        if not _valid_trio(trio):
            continue
        p = power_devig(float(trio[0]), float(trio[1]), float(trio[2]))
        probs_by_book[bkey] = p
        overrounds[bkey] = round(sum(1.0 / float(x) for x in trio), 4)

    if not probs_by_book:
        return {}

    n = len(probs_by_book)
    cons = [
        round(sum(p[i] for p in probs_by_book.values()) / n, 5)
        for i in range(3)
    ]
    # Re-normalize tiny rounding residual
    s_cons = sum(cons)
    cons = [round(x / s_cons, 5) for x in cons]

    sharp_key = next((k for k in SHARP_PRIORITY if k in probs_by_book), None)
    if sharp_key is not None:
        sharp_probs = [round(x, 5) for x in probs_by_book[sharp_key]]
        sharp_odds = list(merged[sharp_key]["odds"])
        sharp_source = BOOK_LABELS.get(sharp_key, sharp_key)
    else:
        sharp_probs = list(cons)
        sharp_odds = [round(1.0 / max(1e-6, p), 3) for p in cons]
        sharp_source = f"共识({n}家)" if n > 1 else merged[next(iter(probs_by_book))]["title"]

    dispersion = [
        round(max(p[i] for p in probs_by_book.values()) - min(p[i] for p in probs_by_book.values()), 5)
        for i in range(3)
    ]

    best_odds: List[float] = []
    best_books: List[str] = []
    for i in range(3):
        bk = max(probs_by_book.keys(), key=lambda k: merged[k]["odds"][i])
        best_odds.append(round(float(merged[bk]["odds"][i]), 3))
        best_books.append(merged[bk]["title"])

    # Per-book compact summary for UI display (sharpest first, then alphabetical)
    order_rank = {k: idx for idx, k in enumerate(SHARP_PRIORITY)}
    ordered_keys = sorted(probs_by_book.keys(), key=lambda k: (order_rank.get(k, 99), k == "draftkings", k))
    book_rows = [
        {
            "key": k,
            "name": merged[k]["title"],
            "odds": merged[k]["odds"],
            "probs": [round(x, 4) for x in probs_by_book[k]],
            "margin": round((overrounds[k] - 1.0) * 100.0, 2),
        }
        for k in ordered_keys
    ]

    return {
        "book_count": n,
        "has_sharp": sharp_key is not None,
        "sharp_key": sharp_key,
        "sharp_source": sharp_source,
        "sharp_odds": sharp_odds,
        "sharp_probs": sharp_probs,
        "consensus": cons,
        "dispersion": dispersion,
        "best_odds": best_odds,
        "best_books": best_books,
        "books": book_rows,
        "_probs_map": {k: [round(x, 5) for x in v] for k, v in probs_by_book.items()},
    }


def compute_trend(
    series: List[Dict[str, Any]],
    current_summary: Dict[str, Any],
    now: datetime,
    dk_current: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes multi-book momentum, cross-book breadth, steam regime, and lead-lag vs DK."""
    cur_p = current_summary["sharp_probs"]
    cur_map = current_summary.get("_probs_map") or {}
    n_books = current_summary["book_count"]

    if not series:
        return {
            "samples": 1,
            "since_first": [0.0, 0.0, 0.0],
            "recent_3h": [0.0, 0.0, 0.0],
            "lead_side": None,
            "lead_delta": 0.0,
            "breadth_agree": 0,
            "breadth_total": n_books,
            "tag": "首次建档",
            "dk_ev_vs_sharp": _dk_ev(cur_p, dk_current),
        }

    first = series[0]
    first_p = first.get("sharp_probs") or cur_p
    since_first = [round(cur_p[i] - first_p[i], 5) for i in range(3)]

    # Pick reference point ~3h ago (or earliest point within 6h if younger)
    ref_3h = first
    cutoff = now - timedelta(hours=3)
    for pt in series:
        try:
            t_pt = _parse_iso(pt["t"])
        except Exception:
            continue
        if t_pt <= cutoff:
            ref_3h = pt
        else:
            break
    ref_p = ref_3h.get("sharp_probs") or first_p
    recent_3h = [round(cur_p[i] - ref_p[i], 5) for i in range(3)]

    # Leading direction = largest positive probability push since first multi-book snapshot
    j = max(range(3), key=lambda i: since_first[i])
    delta_j = since_first[j]

    # Cross-book breadth: how many common books moved in the same direction (+0.3pp threshold)
    first_map = first.get("probs_map") or {}
    common_keys = [k for k in cur_map if k in first_map]
    agree = sum(1 for k in common_keys if (cur_map[k][j] - first_map[k][j]) >= 0.003)
    breadth_total = len(common_keys) or n_books
    breadth_ratio = (agree / breadth_total) if breadth_total else 0.0

    # Classify trend regime based on 14,583-match empirical calibration:
    # +3pp..+8pp with cross-book consensus = sharp steam; >=+8pp = overheated risk;
    # single-book jump without sharp/consensus move = noise.
    dk_only_jump = False
    if n_books >= 3 and "draftkings" in cur_map and "draftkings" in first_map:
        dk_max_move = max(abs(cur_map["draftkings"][i] - first_map["draftkings"][i]) for i in range(3))
        if dk_max_move >= 0.03 and delta_j < 0.015:
            dk_only_jump = True

    if delta_j >= 0.08:
        tag = "过热警示"
    elif delta_j >= 0.03 and (n_books == 1 or breadth_ratio >= 0.60):
        tag = "尖峰联动拉升" if current_summary.get("has_sharp") else "多庄联动拉升"
    elif delta_j >= 0.02 and (n_books == 1 or breadth_ratio >= 0.50):
        tag = "温和走强"
    elif dk_only_jump:
        tag = "单家异动"
    else:
        tag = "平稳"

    return {
        "samples": len(series) + 1,
        "first_at": first.get("t"),
        "since_first": since_first,
        "recent_3h": recent_3h,
        "lead_side": j if delta_j >= 0.01 else None,
        "lead_delta": round(delta_j, 5),
        "breadth_agree": agree,
        "breadth_total": breadth_total,
        "tag": tag,
        "dk_ev_vs_sharp": _dk_ev(cur_p, dk_current),
    }


def _dk_ev(sharp_probs: List[float], dk_current: Optional[Dict[str, Any]]) -> Optional[List[float]]:
    if not dk_current or not all(k in dk_current for k in ("h", "d", "a")):
        return None
    odds = [float(dk_current["h"]), float(dk_current["d"]), float(dk_current["a"])]
    if not _valid_trio(odds):
        return None
    return [round(sharp_probs[i] * odds[i] - 1.0, 5) for i in range(3)]


def should_refresh_league(
    league: str,
    games: List[Dict[str, Any]],
    cache_entry: Optional[Dict[str, Any]],
    now: datetime,
    horizon_hours: int = 72,
    ttl_minutes: int = 180,
    near_ttl_minutes: int = 60,
) -> bool:
    """Budget-aware refresh policy: only poll leagues with upcoming games within horizon."""
    upcoming = []
    for g in games:
        if g.get("league") != league:
            continue
        try:
            dt_h = (_parse_iso(g["kick"]) - now).total_seconds() / 3600.0
        except Exception:
            continue
        if 0.0 < dt_h <= horizon_hours:
            upcoming.append(dt_h)
    if not upcoming:
        return False
    if not cache_entry or not cache_entry.get("fetched_at"):
        return True
    try:
        age_min = (now - _parse_iso(cache_entry["fetched_at"])).total_seconds() / 60.0
    except Exception:
        return True
    effective_ttl = near_ttl_minutes if min(upcoming) <= 6.0 else ttl_minutes
    return age_min >= effective_ttl


def _load_json(path: Path, default: Any) -> Any:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def _save_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")


def enrich(snapshot: Dict[str, Any], root: Path = Path("monitor")) -> Dict[str, Any]:
    """Enriches snapshot['games'] in-place with multi-book quotes, sharp consensus & trend."""
    now = _parse_iso(snapshot["asof"])
    api_key = (os.getenv("ODDS_API_KEY") or "").strip()
    regions = (os.getenv("ODDS_API_REGIONS") or "eu").strip()
    horizon_hours = int(os.getenv("ODDS_API_HORIZON_HOURS") or "72")
    ttl_min = int(os.getenv("ODDS_API_TTL_MIN") or "180")
    near_ttl_min = int(os.getenv("ODDS_API_NEAR_TTL_MIN") or "60")
    min_reserve = int(os.getenv("ODDS_API_MIN_RESERVE") or "20")

    cache_path = root / "multibook_cache.json"
    hist_path = root / "multibook_history.json"
    cache = _load_json(cache_path, {"leagues": {}, "quota": {}})
    history = _load_json(hist_path, {})

    games = snapshot.get("games") or []
    leagues_present = sorted({g["league"] for g in games if g.get("league") in SPORT_KEYS})

    fetched_count = 0
    errors: List[str] = []
    quota = dict(cache.get("quota") or {})

    if api_key:
        for lg in leagues_present:
            rem = quota.get("remaining")
            if rem is not None and rem <= min_reserve:
                errors.append(f"额度保护暂停刷新(剩余 {rem})")
                break
            entry = (cache.get("leagues") or {}).get(lg)
            if not should_refresh_league(lg, games, entry, now, horizon_hours, ttl_min, near_ttl_min):
                continue
            events, q_new, err = fetch_league_odds(SPORT_KEYS[lg], api_key, regions=regions)
            if err:
                errors.append(f"{lg}: {err}")
                continue
            cache.setdefault("leagues", {})[lg] = {
                "fetched_at": now.isoformat(),
                "events": events,
            }
            if q_new:
                quota.update({k: v for k, v in q_new.items() if v is not None})
            fetched_count += 1
        cache["quota"] = quota
        cache["updated_at"] = now.isoformat()
        _save_json(cache_path, cache)

    # Drop expired matches from time-series history (>2h past kickoff)
    new_history: Dict[str, List[Dict[str, Any]]] = {}
    for gid, pts in history.items():
        if isinstance(pts, list) and pts:
            kick = pts[-1].get("kick")
            if kick:
                try:
                    if _parse_iso(kick) > now - timedelta(hours=2):
                        new_history[gid] = pts[-96:]
                except Exception:
                    pass

    matched_multi = 0
    sharp_matches = 0
    for g in games:
        lg = g.get("league")
        lg_events = ((cache.get("leagues") or {}).get(lg) or {}).get("events") or []
        ev = match_event_to_game(g, lg_events) if lg_events else None
        raw_books = ev["books"] if ev else {}
        summary = summarize_books(raw_books, dk_current=g.get("current"))
        if not summary:
            continue

        gid = g["id"]
        prior_series = new_history.get(gid) or []
        # Reset baseline if kickoff changed or we just upgraded from 1-book (DK only) to multi-book
        if prior_series:
            last_pt = prior_series[-1]
            if last_pt.get("kick") != g["kick"] or (last_pt.get("book_count", 1) == 1 and summary["book_count"] >= 2):
                prior_series = []

        trend = compute_trend(prior_series, summary, now, dk_current=g.get("current"))

        # Append point if first snapshot or >= 25 min since last recorded point
        should_append = True
        if prior_series:
            try:
                gap_min = (now - _parse_iso(prior_series[-1]["t"])).total_seconds() / 60.0
                if gap_min < 25.0 and prior_series[-1].get("sharp_probs") == summary["sharp_probs"]:
                    should_append = False
            except Exception:
                pass
        if should_append:
            prior_series = prior_series + [{
                "t": now.isoformat(),
                "kick": g["kick"],
                "book_count": summary["book_count"],
                "sharp_probs": summary["sharp_probs"],
                "consensus": summary["consensus"],
                "probs_map": summary["_probs_map"],
            }]
        new_history[gid] = prior_series[-96:]

        public_summary = {k: v for k, v in summary.items() if not k.startswith("_")}
        public_summary["trend"] = trend
        public_summary["fetched_at"] = ((cache.get("leagues") or {}).get(lg) or {}).get("fetched_at") if ev else None
        g["multibook"] = public_summary

        if summary["book_count"] >= 2:
            matched_multi += 1
        if summary.get("has_sharp"):
            sharp_matches += 1

    _save_json(hist_path, new_history)

    meta = {
        "enabled": bool(api_key),
        "regions": regions,
        "fetched_leagues": fetched_count,
        "matched_multi": matched_multi,
        "sharp_matches": sharp_matches,
        "quota": quota,
        "errors": errors,
    }
    snapshot["multibook_meta"] = meta
    print(
        f"Multibook enabled={meta['enabled']} fetched={fetched_count} "
        f"matched={matched_multi} sharp={sharp_matches} remaining={quota.get('remaining')}",
        flush=True,
    )
    return meta
