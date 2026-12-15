"""Free multi-bookmaker odds scraper, sharp-to-soft lead-lag, and time-series trend engine.

Collects real-time Top-5 European league 1X2 odds directly from open public JSON endpoints
without requiring any API key or credit card:
  1. Pinnacle (sharpest global bookmaker, guest Arcadia JSON)
  2. Polymarket (global real-money prediction exchange, Gamma API)
  3. Unibet / Kambi (major European retail bookmaker, Kambi CDN)
  4. Bet365 (world's largest retail bookmaker, via ESPN Core API provider 2000)
  5. DraftKings (existing ESPN provider 100)
Optionally merges extra EU bookmakers from The Odds API v4 if ODDS_API_KEY is set.
"""
from __future__ import annotations

import gzip
import json
import math
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent
CORE_DIR = ROOT_DIR / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from layer2_model.ml_fusion import effective_ah_line, implied_over25_from_total
from layer2_model.quant_baseline import power_devig

UTC = timezone.utc
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

# ESPN league code -> The Odds API v4 sport key (optional)
SPORT_KEYS: Dict[str, str] = {
    "eng.1": "soccer_epl",
    "esp.1": "soccer_spain_la_liga",
    "ita.1": "soccer_italy_serie_a",
    "ger.1": "soccer_germany_bundesliga",
    "fra.1": "soccer_france_ligue_one",
}

# Pinnacle public guest API league IDs (sportId=29 Soccer)
PINNACLE_LEAGUES: Dict[str, int] = {
    "eng.1": 1980,
    "esp.1": 2196,
    "ita.1": 2436,
    "ger.1": 1842,
    "fra.1": 2036,
}

# Kambi (Unibet) public offering paths
KAMBI_LEAGUES: Dict[str, str] = {
    "eng.1": "football/england/premier_league",
    "esp.1": "football/spain/la_liga",
    "ita.1": "football/italy/serie_a",
    "ger.1": "football/germany/bundesliga",
    "fra.1": "football/france/ligue_1",
}

# Polymarket Gamma API series IDs
POLYMARKET_SERIES: Dict[str, int] = {
    "eng.1": 10188,
    "esp.1": 10193,
    "ita.1": 10203,
    "ger.1": 10194,
    "fra.1": 10195,
}

# Ordered preference for sharpest market benchmark
SHARP_PRIORITY: Tuple[str, ...] = (
    "pinnacle",
    "betfair",
    "betfair_ex_eu",
    "smarkets",
    "matchbook",
    "polymarket",
    "kalshi",
    "betfair_ex_uk",
)

# Precision weights for multi-venue sharp composite (Pinnacle primary anchor + sharp exchanges/Asian sharp)
SHARP_WEIGHTS: Dict[str, float] = {
    "pinnacle": 3.5,
    "betfair": 2.0,
    "betfair_ex_eu": 2.0,
    "betfair_ex_uk": 1.6,
    "smarkets": 1.5,
    "matchbook": 1.5,
    "sbobet": 1.2,
    "crown": 1.0,
    "polymarket": 0.8,
    "kalshi": 0.8,
}

# Market tier classification for cross-market divergence analysis
BOOK_TIERS: Dict[str, str] = {
    "pinnacle": "sharp",
    "betfair": "sharp",
    "betfair_ex_eu": "sharp",
    "betfair_ex_uk": "sharp",
    "smarkets": "sharp",
    "matchbook": "sharp",
    "polymarket": "sharp",
    "kalshi": "sharp",
    "sbobet": "asian",
    "crown": "asian",
    "macauslot": "asian",
    "ibcbet": "asian",
    "mansion88": "asian",
    "easybets": "asian",
    "dafabet": "asian",
    "bet12": "asian",
    "marathon": "low_margin",
    "marathonbet": "low_margin",
    "onexbet": "low_margin",
    "cloudbet": "low_margin",
    "megapari": "low_margin",
}

BOOK_LABELS: Dict[str, str] = {
    "pinnacle": "Pinnacle",
    "betfair": "Betfair交易所",
    "betfair_ex_eu": "Betfair交易所",
    "betfair_ex_uk": "Betfair UK",
    "smarkets": "Smarkets交易所",
    "matchbook": "Matchbook交易所",
    "polymarket": "Polymarket交易所",
    "kalshi": "Kalshi交易所",
    "sbobet": "SBOBET利记",
    "crown": "Crown皇冠",
    "macauslot": "澳彩Macauslot",
    "ibcbet": "沙巴IBCBET",
    "mansion88": "明升M88",
    "easybets": "易胜博",
    "dafabet": "大发Dafabet",
    "bet12": "12BET",
    "marathon": "Marathonbet",
    "marathonbet": "Marathonbet",
    "onexbet": "1xBet",
    "bet365": "Bet365",
    "williamhill": "William Hill",
    "ladbrokes": "Ladbrokes立博",
    "coral": "Coral",
    "paddypower": "Paddy Power",
    "skybet": "SkyBet",
    "betvictor": "BetVictor伟德",
    "betway": "Betway必威",
    "bwin": "Bwin",
    "interwetten": "Interwetten",
    "tipico": "Tipico德国",
    "tipico_de": "Tipico德国",
    "oddset": "Oddset德国",
    "snai": "SNAI意大利",
    "winamax": "Winamax法国",
    "unibet": "Unibet",
    "unibet_eu": "Unibet",
    "betsson": "Betsson瑞典",
    "norsk_tipping": "Norsk Tipping",
    "draftkings": "DraftKings",
    "sportingbet": "Sportingbet",
    "bet10": "10BET",
    "eurobet": "Eurobet",
    "expekt": "Expekt",
    "toto": "TOTO荷兰",
    "coolbet": "Coolbet",
    "nordicbet": "NordicBet",
    "suprabets": "Suprabets",
    "fezbet": "FEZbet",
    "bettogoal": "Bettogoal",
    "bovada": "Bovada",
    "sport888": "888sport",
    "betfair_sb": "Betfair SB",
    "cloudbet": "Cloudbet",
    "stake": "Stake.com",
    "roobet": "Roobet",
    "duelbits": "Duelbits",
    "megapari": "Megapari",
    "rainbet": "Rainbet",
    "betsio": "Bets.io",
}

BETEXPLORER_PATHS: Dict[str, str] = {
    "eng.1": "/football/england/premier-league/fixtures/",
    "esp.1": "/football/spain/laliga/fixtures/",
    "ita.1": "/football/italy/serie-a/fixtures/",
    "ger.1": "/football/germany/bundesliga/fixtures/",
    "fra.1": "/football/france/ligue-1/fixtures/",
}

BETEXPLORER_BOOKS: Dict[str, str] = {
    "betfair exchange": "betfair",
    "betfair": "betfair_sb",
    "william hill": "williamhill",
    "bwin": "bwin",
    "betsson": "betsson",
    "888sport": "sport888",
    "cloudbet": "cloudbet",
    "stake.com": "stake",
    "roobet": "roobet",
    "duelbits": "duelbits",
    "megapari": "megapari",
    "rainbet": "rainbet",
    "bets.io": "betsio",
    "bet365": "bet365",
    "unibet": "unibet",
    "betway": "betway",
    "1xbet": "onexbet",
}

# Curated Tier-1 global independent bookmakers on Titan007/Nowgoal (cid -> canonical key)
TITAN_BOOKS: Dict[str, str] = {
    "177": "pinnacle",
    "2": "betfair",
    "841": "smarkets",
    "352": "matchbook",
    "474": "sbobet",
    "545": "crown",
    "80": "macauslot",
    "649": "ibcbet",
    "517": "mansion88",
    "90": "easybets",
    "798": "dafabet",
    "18": "bet12",
    "800": "marathon",
    "816": "marathon",
    "1047": "onexbet",
    "281": "bet365",
    "115": "williamhill",
    "82": "ladbrokes",
    "88": "coral",
    "826": "paddypower",
    "167": "skybet",
    "1017": "betvictor",
    "81": "betvictor",
    "482": "betway",
    "255": "bwin",
    "104": "interwetten",
    "527": "tipico",
    "370": "oddset",
    "110": "snai",
    "1069": "winamax",
    "386": "unibet",
    "665": "betsson",
    "422": "sportingbet",
    "16": "bet10",
    "71": "eurobet",
    "70": "expekt",
    "450": "toto",
}

# Nowgoal/Titan007 Top-5 League IDs
NOWGOAL_LEAGUES: Dict[int, str] = {
    36: "eng.1",
    31: "esp.1",
    34: "ita.1",
    8: "ger.1",
    11: "fra.1",
}

# Kalshi Exchange Top-5 game winner series tickers
KALSHI_SERIES: Dict[str, str] = {
    "eng.1": "KXEPLGAME",
    "esp.1": "KXLALIGAGAME",
    "ita.1": "KXSERIEAGAME",
    "ger.1": "KXBUNDESLIGAGAME",
    "fra.1": "KXLIGUE1GAME",
}

# OddsMath Top-5 league IDs & bookmaker key mapping (automatic fallback/complement)
ODDSMATH_LEAGUES: Dict[str, str] = {
    "1281": "eng.1",
    "1122": "esp.1",
    "1315": "ita.1",
    "1219": "ger.1",
    "1147": "fra.1",
}

ODDSMATH_BOOKS: Dict[str, str] = {
    "Betfair": "betfair",
    "SBOBET": "sbobet",
    "Marathonbet": "marathon",
    "1XBET": "onexbet",
    "Betway": "betway",
    "Suprabets": "suprabets",
    "FEZbet": "fezbet",
    "Bettogoal": "bettogoal",
}

BOVADA_LEAGUES: Dict[str, str] = {
    "eng.1": "england/premier-league",
    "esp.1": "spain/la-liga",
    "ita.1": "italy/serie-a",
    "ger.1": "germany/1-bundesliga",
    "fra.1": "france/ligue-1",
}

# Representative subset of books kept in rolling 7.5d tick history to keep multibook_history.json compact
HISTORY_BOOK_KEYS: Tuple[str, ...] = (
    "pinnacle", "betfair", "smarkets", "matchbook", "polymarket", "kalshi",
    "sbobet", "crown", "macauslot", "bet365", "williamhill", "unibet", "draftkings",
)

_STOPWORDS = {
    "fc", "cf", "sc", "ac", "as", "sv", "rc", "cd", "ud", "sd", "ss", "us",
    "afc", "cfc", "bc", "rcd", "ogc", "aj", "stade", "de", "la", "el", "le", "les",
    "st", "saint", "club", "sporting", "athletic", "atletico", "real", "racing",
    "olympique", "calcio", "united", "city", "town", "rovers", "wanderers",
    "albion", "hotspur", "1", "04", "05", "07", "1846", "1899", "1909", "98",
    "96", "bsc", "vfl", "vfb", "tsg", "fsv", "rb", "sl", "sk", "bc", "hsv",
}

_TEAM_CANON: Dict[str, str] = {
    "man city": "manchester city",
    "man utd": "manchester united",
    "man united": "manchester united",
    "wolves": "wolverhampton",
    "wolverhampton wanderers": "wolverhampton",
    "spurs": "tottenham",
    "tottenham hotspur": "tottenham",
    "tottenham hotspur fc": "tottenham",
    "hull city afc": "hull city",
    "nottm forest": "nottingham forest",
    "nottingham forest fc": "nottingham forest",
    "brighton and hove albion": "brighton",
    "brighton and hove albion fc": "brighton",
    "west ham": "west ham united",
    "newcastle": "newcastle united",
    "west brom": "west bromwich",
    "sheff utd": "sheffield united",
    "inter": "internazionale",
    "inter milan": "internazionale",
    "fc internazionale milano": "internazionale",
    "ac milan": "milan",
    "as roma": "roma",
    "ss lazio": "lazio",
    "ssc napoli": "napoli",
    "atalanta bc": "atalanta",
    "genoa cfc": "genoa",
    "hellas verona": "verona",
    "ac monza": "monza",
    "psg": "paris saint germain",
    "paris sg": "paris saint germain",
    "olympique marseille": "marseille",
    "olympique de marseille": "marseille",
    "olympique lyonnais": "lyon",
    "as monaco": "monaco",
    "stade brestois": "brest",
    "stade brestois 29": "brest",
    "stade rennais": "rennes",
    "rc lens": "lens",
    "rc strasbourg": "strasbourg",
    "lille osc": "lille",
    "bayern": "bayern munich",
    "bayern munchen": "bayern munich",
    "fc bayern munchen": "bayern munich",
    "fc bayern munich": "bayern munich",
    "bremen": "werder bremen",
    "sv werder bremen": "werder bremen",
    "borussia monchengladbach": "monchengladbach",
    "gladbach": "monchengladbach",
    "1 fc koln": "cologne",
    "fc koln": "cologne",
    "fc cologne": "cologne",
    "koln": "cologne",
    "santander": "racing santander",
    "racing de santander": "racing santander",
    "como 1907": "como",
    "elche cf": "elche",
    "ud levante": "levante",
    "levante ud": "levante",
    "malaga cf": "malaga",
    "coventry": "coventry city",
    "ipswich": "ipswich town",
    "leeds": "leeds united",
    "hull": "hull city",
    "bournemouth": "afc bournemouth",
    "1 fc union berlin": "union berlin",
    "fsv mainz 05": "mainz",
    "1 fsv mainz 05": "mainz",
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
    "tsg 1899 hoffenheim": "hoffenheim",
    "hamburger sv": "hamburg sv",
    "hamburg": "hamburg sv",
    "fc schalke 04": "schalke 04",
    "fc augsburg": "augsburg",
    "sc paderborn 07": "paderborn",
    "sv elversberg": "elversberg",
    "athletic bilbao": "athletic club",
    "atletico madrid": "atletico madrid",
    "atletico de madrid": "atletico madrid",
    "real betis": "betis",
    "real betis balompie": "betis",
    "celta de vigo": "celta vigo",
    "rc celta de vigo": "celta vigo",
    "rcd espanyol": "espanyol",
    "rcd espanyol de barcelona": "espanyol",
    "deportivo alaves": "alaves",
    "deportivo la coruna": "deportivo",
    "rc deportivo la coruna": "deportivo",
    "fc barcelona": "barcelona",
    "real madrid cf": "real madrid",
    "real sociedad": "real sociedad",
    "villarreal cf": "villarreal",
    "ca osasuna": "osasuna",
    "valencia cf": "valencia",
    "sevilla fc": "sevilla",
    "getafe cf": "getafe",
    "rayo vallecano": "rayo vallecano",
}


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _american_to_decimal(price: Any) -> Optional[float]:
    try:
        v = float(price)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or abs(v) < 100.0:
        return None
    dec = 1.0 + (v / 100.0 if v > 0 else 100.0 / abs(v))
    return round(dec, 3) if 1.01 < dec < 100.0 else None


def _valid_trio(odds: Any) -> bool:
    if not isinstance(odds, (list, tuple)) or len(odds) != 3:
        return False
    if not all(isinstance(x, (int, float)) and math.isfinite(x) and 1.01 < x < 100.0 for x in odds):
        return False
    overround = sum(1.0 / float(x) for x in odds)
    return 0.96 <= overround <= 1.25


def normalize_team(name: str) -> str:
    """Accent-folded lowercase team name with canonical alias mapping."""
    if not name:
        return ""
    text = unicodedata.normalize("NFKD", str(name))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    if text in _TEAM_CANON:
        return _TEAM_CANON[text]
    # Strip trailing fc/afc/cf/sc/bc if not matched directly
    stripped = re.sub(r"\b(?:fc|afc|cf|sc|ac|bc|cfc|rcd|rc|ud|cd|sd|ss|sv|vfb|vfl|tsg|fsv)\b", " ", text)
    stripped = re.sub(r"\s+", " ", stripped).strip()
    return _TEAM_CANON.get(stripped, stripped or text)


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


def _http_text(url: str, timeout: int = 10, headers: Optional[Dict[str, str]] = None) -> str:
    h = {**UA, "Accept-Encoding": "gzip"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        if raw[:2] == b"\x1f\x8b":
            raw = gzip.decompress(raw)
        return raw.decode("utf-8", errors="replace")


def _http_json(url: str, timeout: int = 10) -> Any:
    return json.loads(_http_text(url, timeout=timeout))


# ---------------------------------------------------------------------------
# Free Source 1: Pinnacle public guest Arcadia API (sharpest global benchmark)
# ---------------------------------------------------------------------------

def parse_pinnacle_league(
    matchups: List[Dict[str, Any]],
    markets: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Joins Pinnacle matchups + straight moneyline/spread/total (period=0) markets into normalized events."""
    ml_by_mid: Dict[int, Dict[str, Any]] = {}
    sp_by_mid: Dict[int, Dict[str, Any]] = {}
    tot_by_mid: Dict[int, Dict[str, Any]] = {}
    for mk in markets or []:
        if mk.get("period") != 0 or mk.get("isAlternate") or mk.get("status") not in ("open", None):
            continue
        mid = mk.get("matchupId")
        if mid is None:
            continue
        mtype = mk.get("type")
        if mtype == "moneyline" and mid not in ml_by_mid:
            ml_by_mid[mid] = mk
        elif mtype == "spread" and mid not in sp_by_mid:
            sp_by_mid[mid] = mk
        elif mtype == "total" and mid not in tot_by_mid:
            tot_by_mid[mid] = mk

    def _limit(mk: Optional[Dict[str, Any]]) -> Optional[float]:
        if not mk:
            return None
        val = next((x.get("amount") for x in mk.get("limits") or [] if x.get("type") == "maxRiskStake"), None)
        return float(val) if isinstance(val, (int, float)) and math.isfinite(val) else None

    events: List[Dict[str, Any]] = []
    for m in matchups or []:
        if m.get("type") != "matchup" or m.get("isLive") or m.get("parentId") is not None:
            continue
        mid = m.get("id")
        mk = ml_by_mid.get(mid)
        if not mk:
            continue
        parts = m.get("participants") or []
        home = next((p.get("name") for p in parts if p.get("alignment") == "home"), None)
        away = next((p.get("name") for p in parts if p.get("alignment") == "away"), None)
        kick = m.get("startTime")
        if not (home and away and kick):
            continue
        pmap = {p.get("designation"): _american_to_decimal(p.get("price")) for p in mk.get("prices") or []}
        trio = [pmap.get("home"), pmap.get("draw"), pmap.get("away")]
        if not _valid_trio(trio):
            continue

        lines: Dict[str, Any] = {}
        ml_lim = _limit(mk)
        if ml_lim is not None:
            lines["ml_limit"] = ml_lim

        sp = sp_by_mid.get(mid)
        if sp:
            sp_h = next((p for p in sp.get("prices") or [] if p.get("designation") == "home"), None)
            sp_a = next((p for p in sp.get("prices") or [] if p.get("designation") == "away"), None)
            if sp_h and sp_a and isinstance(sp_h.get("points"), (int, float)):
                ah_h = _american_to_decimal(sp_h.get("price"))
                ah_a = _american_to_decimal(sp_a.get("price"))
                if ah_h and ah_a:
                    ah_l = float(sp_h["points"])
                    lines.update(
                        ah_line=ah_l,
                        ah_home=ah_h,
                        ah_away=ah_a,
                        ah_eff=round(effective_ah_line(ah_l, ah_h, ah_a), 4),
                    )
                    ah_lim = _limit(sp)
                    if ah_lim is not None:
                        lines["ah_limit"] = ah_lim

        tot = tot_by_mid.get(mid)
        if tot:
            t_o = next((p for p in tot.get("prices") or [] if p.get("designation") == "over"), None)
            t_u = next((p for p in tot.get("prices") or [] if p.get("designation") == "under"), None)
            if t_o and t_u and isinstance(t_o.get("points"), (int, float)):
                ov = _american_to_decimal(t_o.get("price"))
                un = _american_to_decimal(t_u.get("price"))
                if ov and un:
                    tl = float(t_o["points"])
                    ou25 = implied_over25_from_total(tl, ov, un)
                    lines.update(
                        total_line=tl,
                        over=ov,
                        under=un,
                        ou25_prob=round(ou25, 5) if ou25 is not None else None,
                    )
                    tot_lim = _limit(tot)
                    if tot_lim is not None:
                        lines["total_limit"] = tot_lim

        events.append({
            "home": home,
            "away": away,
            "kick": kick,
            "books": {
                "pinnacle": {
                    "title": "Pinnacle",
                    "odds": trio,
                    "limit": ml_lim,
                }
            },
            "pinnacle_lines": lines,
        })
    return events


def fetch_pinnacle_league(league: str, timeout: int = 10) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    lid = PINNACLE_LEAGUES.get(league)
    if not lid:
        return [], None
    try:
        base = f"https://guest.api.arcadia.pinnacle.com/0.1/leagues/{lid}"
        matchups = _http_json(f"{base}/matchups", timeout=timeout)
        markets = _http_json(f"{base}/markets/straight", timeout=timeout)
        return parse_pinnacle_league(matchups, markets), None
    except Exception as exc:
        return [], f"pinnacle:{league}:{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Free Source 2: Kambi / Unibet European public CDN
# ---------------------------------------------------------------------------

def parse_kambi_league(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Parses Kambi listView matches.json into normalized Unibet 1X2 events."""
    events: List[Dict[str, Any]] = []
    for item in (payload or {}).get("events") or []:
        ev = item.get("event") or {}
        if ev.get("state") == "STARTED":
            continue
        home = ev.get("homeName")
        away = ev.get("awayName")
        kick = ev.get("start")
        if not (home and away and kick):
            continue
        trio = None
        for offer in item.get("betOffers") or []:
            outcomes = offer.get("outcomes") or []
            if len(outcomes) != 3:
                continue
            omap = {}
            for oc in outcomes:
                t = oc.get("type")
                raw_o = oc.get("odds")
                if t in ("OT_ONE", "OT_CROSS", "OT_TWO") and isinstance(raw_o, (int, float)) and raw_o > 1000:
                    omap[t] = round(float(raw_o) / 1000.0, 3)
            if len(omap) == 3:
                cand = [omap["OT_ONE"], omap["OT_CROSS"], omap["OT_TWO"]]
                if _valid_trio(cand):
                    trio = cand
                    break
        if trio:
            events.append({
                "home": home,
                "away": away,
                "kick": kick,
                "books": {
                    "unibet": {
                        "title": "Unibet",
                        "odds": trio,
                    }
                },
            })
    return events


def fetch_kambi_league(league: str, timeout: int = 10) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    path = KAMBI_LEAGUES.get(league)
    if not path:
        return [], None
    try:
        url = f"https://eu-offering-api.kambicdn.com/offering/v2018/ub/listView/{path}/all/matches.json?lang=en_GB&market=GB"
        return parse_kambi_league(_http_json(url, timeout=timeout)), None
    except Exception as exc:
        return [], f"unibet:{league}:{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Free Source 3: Polymarket Gamma API (real-money global prediction exchange)
# ---------------------------------------------------------------------------

def parse_polymarket_events(raw_events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extracts 3-way match moneyline probabilities from Polymarket Gamma events."""
    events: List[Dict[str, Any]] = []
    for ev in raw_events or []:
        title = str(ev.get("title") or "")
        if " - " in title or " vs. " not in title and " vs " not in title:
            continue
        parts = re.split(r"\s+vs\.?\s+", title, maxsplit=1)
        if len(parts) != 2:
            continue
        home, away = parts[0].strip(), parts[1].strip()
        kick = ev.get("startTime") or ev.get("endDate")
        if not kick:
            continue

        ml_markets = [mk for mk in ev.get("markets") or [] if mk.get("sportsMarketType") == "moneyline"]
        if len(ml_markets) != 3:
            continue

        p_h = p_d = p_a = None
        for mk in ml_markets:
            lbl = str(mk.get("groupItemTitle") or mk.get("question") or "")
            raw_prices = mk.get("outcomePrices")
            if isinstance(raw_prices, str):
                try:
                    raw_prices = json.loads(raw_prices)
                except Exception:
                    continue
            if not isinstance(raw_prices, list) or not raw_prices:
                continue
            try:
                yes_p = float(raw_prices[0])
            except (TypeError, ValueError):
                continue
            if not (0.01 < yes_p < 0.99):
                continue
            if lbl.lower().startswith("draw"):
                p_d = yes_p
            else:
                sh = team_similarity(home, lbl)
                sa = team_similarity(away, lbl)
                if sh >= sa and sh >= 0.45:
                    p_h = yes_p
                elif sa > sh and sa >= 0.45:
                    p_a = yes_p

        if p_h and p_d and p_a:
            trio = [round(1.0 / p_h, 3), round(1.0 / p_d, 3), round(1.0 / p_a, 3)]
            if _valid_trio(trio):
                events.append({
                    "home": home,
                    "away": away,
                    "kick": kick,
                    "books": {
                        "polymarket": {
                            "title": "Polymarket交易所",
                            "odds": trio,
                        }
                    },
                })
    return events


def fetch_polymarket_league(league: str, now: datetime, timeout: int = 12) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    sid = POLYMARKET_SERIES.get(league)
    if not sid:
        return [], None
    try:
        min_end = (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        url = (
            f"https://gamma-api.polymarket.com/events?series_id={sid}"
            f"&active=true&closed=false&end_date_min={min_end}&limit=30"
        )
        return parse_polymarket_events(_http_json(url, timeout=timeout)), None
    except Exception as exc:
        return [], f"polymarket:{league}:{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Free Source 4: Bet365 via ESPN Core Odds API (provider id=2000)
# ---------------------------------------------------------------------------

def parse_espn_core_bet365(payload: Dict[str, Any]) -> Optional[List[float]]:
    """Extracts Bet365 (provider 2000) decimal 1X2 odds from ESPN Core API."""
    for item in (payload or {}).get("items") or []:
        pid = str((item.get("provider") or {}).get("id") or "")
        if pid != "2000":
            continue
        h = ((item.get("homeTeamOdds") or {}).get("odds") or {}).get("value")
        d = (item.get("drawOdds") or {}).get("value")
        a = ((item.get("awayTeamOdds") or {}).get("odds") or {}).get("value")
        trio = [h, d, a]
        if _valid_trio(trio):
            return [round(float(x), 3) for x in trio]
    return None


def fetch_espn_bet365(game: Dict[str, Any], timeout: int = 8) -> Tuple[str, Optional[List[float]]]:
    gid = game["id"]
    lg = game["league"]
    url = f"https://sports.core.api.espn.com/v2/sports/soccer/leagues/{lg}/events/{gid}/competitions/{gid}/odds"
    try:
        time.sleep(0.08)
        return gid, parse_espn_core_bet365(_http_json(url, timeout=timeout))
    except Exception:
        return gid, None


# ---------------------------------------------------------------------------
# Free Source 5: Kalshi Exchange (US regulated prediction market, zero key)
# ---------------------------------------------------------------------------

def parse_kalshi_events(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Parses Kalshi /events?with_nested_markets=true into normalized 1X2 events."""
    events: List[Dict[str, Any]] = []
    for ev in (payload or {}).get("events") or []:
        title = str(ev.get("title") or "")
        m = re.split(r"\s+(?:vs\.?|at)\s+", title, maxsplit=1, flags=re.IGNORECASE)
        if len(m) != 2:
            continue
        home, away = m[0].strip(), m[1].strip()
        mkts = ev.get("markets") or []
        if len(mkts) < 3:
            continue
        kick = None
        p_h = p_d = p_a = None
        vol_sum = 0.0
        for mk in mkts:
            if not kick:
                exp = mk.get("expected_expiration_time") or mk.get("close_time")
                if exp:
                    try:
                        kick = (_parse_iso(exp) - timedelta(hours=3)).isoformat()
                    except Exception:
                        kick = exp
            try:
                vol_sum += float(mk.get("volume_fp") or 0.0)
            except (TypeError, ValueError):
                pass
            bid = mk.get("yes_bid_dollars")
            ask = mk.get("yes_ask_dollars")
            last = mk.get("last_price_dollars")
            p_val = None
            try:
                if bid is not None and ask is not None:
                    b_f, a_f = float(bid), float(ask)
                    if 0.01 < b_f < 0.99 and 0.01 < a_f < 0.99 and (a_f - b_f) <= 0.12:
                        p_val = 0.5 * (b_f + a_f)
                if p_val is None and last is not None:
                    l_f = float(last)
                    if 0.01 < l_f < 0.99:
                        p_val = l_f
            except (TypeError, ValueError):
                continue
            if p_val is None:
                continue
            sub = str(mk.get("yes_sub_title") or mk.get("title") or "").strip()
            low = sub.lower()
            if low in ("tie", "draw") or low.startswith("tie ") or low.startswith("draw"):
                p_d = p_val
            else:
                sh = team_similarity(home, sub)
                sa = team_similarity(away, sub)
                if sh >= sa and sh >= 0.45:
                    p_h = p_val
                elif sa > sh and sa >= 0.45:
                    p_a = p_val
        if kick and p_h and p_d and p_a:
            trio = [round(1.0 / p_h, 3), round(1.0 / p_d, 3), round(1.0 / p_a, 3)]
            if _valid_trio(trio):
                events.append({
                    "home": home,
                    "away": away,
                    "kick": kick,
                    "books": {
                        "kalshi": {
                            "title": BOOK_LABELS["kalshi"],
                            "odds": trio,
                            "volume": round(vol_sum, 2) if vol_sum > 0 else None,
                        }
                    },
                })
    return events


def fetch_kalshi_league(league: str, timeout: int = 10) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    tk = KALSHI_SERIES.get(league)
    if not tk:
        return [], None
    try:
        url = (
            f"https://api.elections.kalshi.com/trade-api/v2/events"
            f"?series_ticker={tk}&status=open&with_nested_markets=true&limit=25"
        )
        return parse_kalshi_events(_http_json(url, timeout=timeout)), None
    except Exception as exc:
        return [], f"kalshi:{league}:{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Free Source 6: Norsk Tipping (Norway State Bookmaker, independent Nordic)
# ---------------------------------------------------------------------------

def parse_norsk_tipping(payload: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Parses Norsk Tipping FBL eventList into per-league 1X2 events."""
    by_league: Dict[str, List[Dict[str, Any]]] = {lg: [] for lg in SPORT_KEYS}
    for ev in (payload or {}).get("eventList") or []:
        country = str((ev.get("country") or {}).get("name") or "").lower()
        tourn = str((ev.get("tournament") or {}).get("name") or "").lower()
        lg = None
        if "england" in country and "premier league" in tourn:
            lg = "eng.1"
        elif "spania" in country and "primera division" in tourn:
            lg = "esp.1"
        elif "italia" in country and "serie a" in tourn and "serie b" not in tourn:
            lg = "ita.1"
        elif "tyskland" in country and "bundesliga" in tourn and "2." not in tourn and "3." not in tourn:
            lg = "ger.1"
        elif "frankrike" in country and "ligue 1" in tourn:
            lg = "fra.1"
        if not lg:
            continue
        mm = ev.get("mainMarket") or {}
        if mm.get("marketName") not in ("HUB", "1X2") or mm.get("live"):
            continue
        sels = mm.get("selections") or []
        if len(sels) != 3:
            continue
        try:
            trio = [round(float(sels[i]["selectionOdds"]), 3) for i in range(3)]
        except (KeyError, TypeError, ValueError):
            continue
        home = ev.get("homeParticipant")
        away = ev.get("awayParticipant")
        kick = mm.get("betStop") or ev.get("startTime")
        if home and away and kick and _valid_trio(trio):
            by_league[lg].append({
                "home": home,
                "away": away,
                "kick": kick,
                "books": {
                    "norsk_tipping": {
                        "title": BOOK_LABELS["norsk_tipping"],
                        "odds": trio,
                    }
                },
            })
    return by_league


def fetch_norsk_tipping(timeout: int = 10) -> Tuple[Dict[str, List[Dict[str, Any]]], Optional[str]]:
    try:
        js = _http_json("https://api.norsk-tipping.no/OddsenGameInfo/v1/api/events/FBL?limit=250", timeout=timeout)
        return parse_norsk_tipping(js), None
    except Exception as exc:
        return {}, f"norsk_tipping:{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Free Source 7: Smarkets Sharp Exchange (live orderbook bids/offers, zero key)
# ---------------------------------------------------------------------------

_SMARKETS_SLUG_MAP: Dict[str, str] = {
    "england-premier-league": "eng.1",
    "spain-la-liga": "esp.1",
    "italy-serie-a": "ita.1",
    "germany-bundesliga": "ger.1",
    "france-ligue-1": "fra.1",
}


def parse_smarkets_quote(
    home: str,
    away: str,
    contracts: List[Dict[str, Any]],
    quotes: Dict[str, Any],
) -> Optional[List[float]]:
    """Converts Smarkets basis-point orderbook bids/offers into decimal 1X2 odds."""
    p_h = p_d = p_a = None
    for c in contracts or []:
        cid = str(c.get("id") or "")
        q = quotes.get(cid) or {}
        bids = q.get("bids") or []
        offers = q.get("offers") or []
        bp = float(bids[0]["price"]) if bids and bids[0].get("price") else None
        op = float(offers[0]["price"]) if offers and offers[0].get("price") else None
        if bp and op and (op - bp) <= 600:
            mid = 0.5 * (bp + op)
        elif bp:
            mid = bp
        elif op:
            mid = op
        else:
            continue
        if not (100.0 < mid < 9900.0):
            continue
        dec = round(10000.0 / mid, 3)
        cname = str(c.get("name") or "").strip()
        if cname.lower() == "draw":
            p_d = dec
        else:
            sh = team_similarity(home, cname)
            sa = team_similarity(away, cname)
            if sh >= sa and sh >= 0.45:
                p_h = dec
            elif sa > sh and sa >= 0.45:
                p_a = dec
    trio = [p_h, p_d, p_a]
    return trio if _valid_trio(trio) else None


def fetch_smarkets_for_games(
    games: List[Dict[str, Any]],
    timeout: int = 8,
) -> Tuple[Dict[str, Dict[str, Any]], Optional[str]]:
    """Fetches live Smarkets exchange orderbook quotes for matched Top-5 games."""
    if not games:
        return {}, None
    days = sorted({g["kick"][:10] for g in games if g.get("kick")})
    raw_evs: List[Dict[str, Any]] = []
    seen_ids: set[str] = set()
    try:
        def _day_fetch(day: str) -> List[Dict[str, Any]]:
            url = (
                f"https://api.smarkets.com/v3/events/?type=football_match&state=upcoming"
                f"&start_datetime_min={day}T00:00:00Z&start_datetime_max={day}T23:59:59Z&limit=200"
            )
            return (_http_json(url, timeout=timeout) or {}).get("events") or []

        with ThreadPoolExecutor(4) as pool:
            for evs in pool.map(_day_fetch, days[:6]):
                for e in evs:
                    eid = str(e.get("id") or "")
                    slug = str(e.get("full_slug") or "")
                    lg = next((v for k, v in _SMARKETS_SLUG_MAP.items() if k in slug), None)
                    if not (eid and lg) or eid in seen_ids:
                        continue
                    name = str(e.get("name") or "")
                    parts = re.split(r"\s+vs\.?\s+", name, maxsplit=1, flags=re.IGNORECASE)
                    if len(parts) != 2:
                        continue
                    seen_ids.add(eid)
                    raw_evs.append({
                        "smarkets_id": eid,
                        "league": lg,
                        "home": parts[0].strip(),
                        "away": parts[1].strip(),
                        "kick": e.get("start_datetime") or "",
                    })
    except Exception as exc:
        return {}, f"smarkets:list:{type(exc).__name__}"

    if not raw_evs:
        return {}, None

    matched_pairs: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for g in games:
        lg_evs = [e for e in raw_evs if e["league"] == g.get("league")]
        hit = match_event_to_game(g, lg_evs)
        if hit:
            matched_pairs.append((g, hit))

    out: Dict[str, Dict[str, Any]] = {}

    def _quote_one(pair: Tuple[Dict[str, Any], Dict[str, Any]]) -> Tuple[str, Optional[List[float]]]:
        g, ev = pair
        try:
            mkts = (_http_json(f"https://api.smarkets.com/v3/events/{ev['smarkets_id']}/markets/", timeout=timeout) or {}).get("markets") or []
            ft = next((m for m in mkts if (m.get("market_type") or {}).get("name") == "WINNER_3_WAY"), None)
            if not ft:
                return g["id"], None
            mid = ft["id"]
            cjs = _http_json(f"https://api.smarkets.com/v3/markets/{mid}/contracts/", timeout=timeout) or {}
            qjs = _http_json(f"https://api.smarkets.com/v3/markets/{mid}/quotes/", timeout=timeout) or {}
            trio = parse_smarkets_quote(ev["home"], ev["away"], cjs.get("contracts") or [], qjs)
            return g["id"], trio
        except Exception:
            return g["id"], None

    if matched_pairs:
        with ThreadPoolExecutor(6) as pool:
            for gid, trio in pool.map(_quote_one, matched_pairs):
                if trio:
                    out[gid] = {"title": BOOK_LABELS["smarkets"], "odds": trio}
    return out, None


# ---------------------------------------------------------------------------
# Free Source 8: Nowgoal + Titan007 Curated Global 28-Book Crawler (zero key)
# ---------------------------------------------------------------------------

def parse_nowgoal_schedule(js_text: str) -> List[Dict[str, Any]]:
    """Parses Nowgoal Ajax/SoccerAjax?type=6 JS array into Top-5 match IDs."""
    leagues: Dict[int, str] = {}
    for m in re.finditer(r"B\[(\d+)\]=\[(\d+),'([^']*)','([^']*)'", js_text or ""):
        bidx = int(m.group(1))
        lid = int(m.group(2))
        if lid in NOWGOAL_LEAGUES:
            leagues[bidx] = NOWGOAL_LEAGUES[lid]
    if not leagues:
        return []
    events: List[Dict[str, Any]] = []
    for m in re.finditer(r"A\[\d+\]=\[(\d+),(\d+),\d+,\d+,'([^']*)','([^']*)','(\d{4}),(\d{1,2}),(\d{1,2}),(\d{1,2}),(\d{1,2}),(\d{1,2})'", js_text or ""):
        bidx = int(m.group(2))
        lg = leagues.get(bidx)
        if not lg:
            continue
        mid = m.group(1)
        home = m.group(3).strip()
        away = m.group(4).strip()
        yr, mo0, dy, hh, mm, ss = (int(m.group(i)) for i in range(5, 11))
        try:
            kick = datetime(yr, mo0 + 1, dy, hh, mm, ss, tzinfo=UTC).isoformat()
        except ValueError:
            continue
        events.append({
            "titan_id": mid,
            "league": lg,
            "home": home,
            "away": away,
            "kick": kick,
        })
    return events


def parse_titan007_1x2(js_text: str) -> Dict[str, Dict[str, Any]]:
    """Extracts curated Tier-1 global bookmakers (live + opening odds) from 1x2d.titan007.com/{mid}.js."""
    gm = re.search(r"var\s+game\s*=\s*Array\((.*?)\);", js_text or "", re.S)
    if not gm:
        return {}
    books: Dict[str, Dict[str, Any]] = {}
    for item in re.findall(r'"([^"]+)"', gm.group(1)):
        parts = item.split("|")
        if len(parts) < 13:
            continue
        cid = parts[0].strip()
        bkey = TITAN_BOOKS.get(cid)
        if not bkey or bkey in books:
            continue
        try:
            init_trio = [round(float(parts[3]), 3), round(float(parts[4]), 3), round(float(parts[5]), 3)]
        except (TypeError, ValueError):
            init_trio = None
        try:
            cur_trio = [round(float(parts[10]), 3), round(float(parts[11]), 3), round(float(parts[12]), 3)]
        except (TypeError, ValueError):
            cur_trio = None
        if not _valid_trio(cur_trio):
            if _valid_trio(init_trio):
                cur_trio = init_trio
            else:
                continue
        entry: Dict[str, Any] = {
            "title": BOOK_LABELS.get(bkey, parts[2].strip() or bkey),
            "odds": cur_trio,
        }
        if _valid_trio(init_trio):
            entry["init_odds"] = init_trio
        books[bkey] = entry
    return books


def parse_bf_titan_next(html_text: str) -> List[Tuple[str, str]]:
    """Extracts (league_code, titan_mid) pairs for Top-5 leagues from bf.titan007.com/football/Next_YYYYMMDD.htm."""
    out: List[Tuple[str, str]] = []
    seen: set[str] = set()
    for lid_s, mid in re.findall(r"name='(36|31|34|8|11),\d+'[^>]*sId='(\d+)'", html_text or ""):
        lg = NOWGOAL_LEAGUES.get(int(lid_s))
        if lg and mid not in seen:
            seen.add(mid)
            out.append((lg, mid))
    return out


def parse_titan007_meta(js_text: str, league: str, mid: str) -> Optional[Dict[str, Any]]:
    """Extracts English home/away teams and UTC kickoff from 1x2d.titan007.com/{mid}.js header."""
    hm = re.search(r'var\s+hometeam\s*=\s*"([^"]+)"', js_text or "")
    am = re.search(r'var\s+guestteam\s*=\s*"([^"]+)"', js_text or "")
    tm = re.search(r'var\s+MatchTime\s*=\s*"(\d{4}),(\d{1,2})(?:-1)?,(\d{1,2}),(\d{1,2}),(\d{1,2}),(\d{1,2})"', js_text or "")
    if not (hm and am and tm):
        return None
    yr, mo, dy, hh, mm, ss = (int(tm.group(i)) for i in range(1, 7))
    try:
        kick = datetime(yr, mo, dy, hh, mm, ss, tzinfo=UTC).isoformat()
    except ValueError:
        return None
    return {
        "titan_id": mid,
        "league": league,
        "home": hm.group(1).strip(),
        "away": am.group(1).strip(),
        "kick": kick,
    }


def fetch_titan007_for_games(
    games: List[Dict[str, Any]],
    timeout: int = 9,
) -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], Optional[str]]:
    """Maps upcoming ESPN Top-5 games to Titan007 match IDs via non-Cloudflare bf.titan007.com origin."""
    if not games:
        return {}, None
    date_set: set[str] = set()
    for g in games:
        try:
            dt = _parse_iso(g["kick"])
            date_set.add(dt.date().isoformat())
            date_set.add((dt + timedelta(hours=8)).date().isoformat())
        except Exception:
            continue
    days = sorted(date_set)[:8]

    # Step 1: Primary — direct non-Cloudflare bf.titan007.com origin HTML (gives Top-5 sIds cleanly)
    mid_candidates: List[Tuple[str, str]] = []
    seen_mids: set[str] = set()
    last_err: Optional[str] = None
    try:
        def _fetch_bf_day(day: str) -> List[Tuple[str, str]]:
            ymd = day.replace("-", "")
            req = urllib.request.Request(
                f"https://bf.titan007.com/football/Next_{ymd}.htm",
                headers={**UA, "Accept-Encoding": "gzip", "Referer": "https://bf.titan007.com/"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
            return parse_bf_titan_next(raw.decode("gb18030", errors="replace"))

        with ThreadPoolExecutor(5) as pool:
            for pairs in pool.map(_fetch_bf_day, days):
                for lg, mid in pairs:
                    if mid not in seen_mids:
                        seen_mids.add(mid)
                        mid_candidates.append((lg, mid))
    except Exception as exc:
        last_err = f"titan007:bf:{type(exc).__name__}"

    # Fallback: Nowgoal mirrors if bf.titan007 yielded nothing
    sched_events: List[Dict[str, Any]] = []
    if not mid_candidates:
        for base in ("https://www.nowgoal26.com", "https://www.nowgoal.net", "https://live.nowgoal.life"):
            try:
                def _fetch_day(day: str, _base: str = base) -> List[Dict[str, Any]]:
                    txt = _http_text(
                        f"{_base}/Ajax/SoccerAjax?type=6&date={day}",
                        timeout=timeout,
                        headers={"Referer": f"{_base}/football/fixture", "X-Requested-With": "XMLHttpRequest"},
                    )
                    return parse_nowgoal_schedule(txt)

                with ThreadPoolExecutor(5) as pool:
                    for evs in pool.map(_fetch_day, days):
                        for ev in evs:
                            if ev["titan_id"] not in seen_mids:
                                seen_mids.add(ev["titan_id"])
                                sched_events.append(ev)
                if sched_events:
                    last_err = None
                    break
            except Exception as exc:
                last_err = f"nowgoal:sched:{type(exc).__name__}"
                continue

    per_game: Dict[str, Dict[str, Dict[str, Any]]] = {}

    if mid_candidates:
        # Fetch 1x2d.titan007.com/{mid}.js for each Top-5 candidate (typically ~35-45 matches total)
        def _fetch_1x2_with_meta(pair: Tuple[str, str]) -> Optional[Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]]:
            lg, mid = pair
            try:
                txt = _http_text(
                    f"https://1x2d.titan007.com/{mid}.js",
                    timeout=timeout,
                    headers={"Referer": "https://op1.titan007.com/"},
                )
                meta = parse_titan007_meta(txt, lg, mid)
                if not meta:
                    return None
                books = parse_titan007_1x2(txt)
                return (meta, books) if books else None
            except Exception:
                return None

        fetched: List[Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]] = []
        with ThreadPoolExecutor(8) as pool:
            for item in pool.map(_fetch_1x2_with_meta, mid_candidates):
                if item:
                    fetched.append(item)

        books_by_mid = {meta["titan_id"]: books for meta, books in fetched}
        metas = [meta for meta, _ in fetched]
        for g in games:
            lg_metas = [m for m in metas if m["league"] == g.get("league")]
            hit = match_event_to_game(g, lg_metas)
            if hit:
                per_game[g["id"]] = books_by_mid[hit["titan_id"]]
        return per_game, (None if per_game else last_err)

    if not sched_events:
        return {}, last_err

    matched: List[Tuple[str, str]] = []
    for g in games:
        lg_evs = [e for e in sched_events if e["league"] == g.get("league")]
        hit = match_event_to_game(g, lg_evs)
        if hit:
            matched.append((g["id"], hit["titan_id"]))

    def _fetch_1x2(pair: Tuple[str, str]) -> Tuple[str, Dict[str, Dict[str, Any]]]:
        gid, mid = pair
        try:
            txt = _http_text(f"https://1x2d.titan007.com/{mid}.js", timeout=timeout)
            return gid, parse_titan007_1x2(txt)
        except Exception:
            return gid, {}

    if matched:
        with ThreadPoolExecutor(8) as pool:
            for gid, books in pool.map(_fetch_1x2, matched):
                if books:
                    per_game[gid] = books
    return per_game, None


# ---------------------------------------------------------------------------
# Free Source 8b: Bovada Direct Public JSON (US-cloud-friendly, all 5 leagues)
# ---------------------------------------------------------------------------

def parse_bovada_events(payload: Any) -> List[Dict[str, Any]]:
    """Parses Bovada soccer coupon JSON into normalized 1X2 events."""
    events: List[Dict[str, Any]] = []
    groups = payload if isinstance(payload, list) else []
    for grp in groups:
        for ev in (grp or {}).get("events") or []:
            if ev.get("live"):
                continue
            desc = str(ev.get("description") or "")
            parts = re.split(r"\s+vs\.?\s+", desc, maxsplit=1, flags=re.IGNORECASE)
            if len(parts) != 2:
                continue
            home, away = parts[0].strip(), parts[1].strip()
            st_ms = ev.get("startTime")
            if not isinstance(st_ms, (int, float)):
                continue
            kick = datetime.fromtimestamp(st_ms / 1000.0, tz=UTC).isoformat()
            h_o = d_o = a_o = None
            for dg in ev.get("displayGroups") or []:
                for mk in dg.get("markets") or []:
                    md = str(mk.get("description") or "")
                    ocs = mk.get("outcomes") or []
                    if len(ocs) == 3 and ("3-Way" in md or "Moneyline" in md):
                        for o in ocs:
                            dec = (o.get("price") or {}).get("decimal")
                            try:
                                v = round(float(dec), 3)
                            except (TypeError, ValueError):
                                continue
                            ot = str(o.get("type") or "").upper()
                            if ot == "H":
                                h_o = v
                            elif ot == "D":
                                d_o = v
                            elif ot == "A":
                                a_o = v
                        break
                if h_o and d_o and a_o:
                    break
            trio = [h_o, d_o, a_o]
            if _valid_trio(trio):
                events.append({
                    "home": home,
                    "away": away,
                    "kick": kick,
                    "books": {"bovada": {"title": BOOK_LABELS["bovada"], "odds": trio}},
                })
    return events


def fetch_bovada_league(league: str, timeout: int = 10) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    slug = BOVADA_LEAGUES.get(league)
    if not slug:
        return [], None
    try:
        url = f"https://www.bovada.lv/services/sports/event/coupon/events/A/description/soccer/europe/{slug}"
        return parse_bovada_events(_http_json(url, timeout=timeout)), None
    except Exception as exc:
        return [], f"bovada:{league}:{type(exc).__name__}"


# ---------------------------------------------------------------------------
# Free Source 9: OddsMath Public JSON (automatic complement / fallback)
# ---------------------------------------------------------------------------

def parse_oddsmath_day(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Extracts Top-5 match IDs from OddsMath events-by-day.json."""
    out: List[Dict[str, Any]] = []
    data = (payload or {}).get("data") or {}
    if not isinstance(data, dict):
        return out
    for lid, lobj in data.items():
        lg = ODDSMATH_LEAGUES.get(str(lid))
        if not lg:
            continue
        for ev_id, ev in (lobj.get("events") or {}).items():
            home = ev.get("hometeam_name")
            away = ev.get("awayteam_name")
            t_str = str(ev.get("time") or "").strip()
            if not (home and away and t_str):
                continue
            kick = t_str.replace(" ", "T") + "Z" if "T" not in t_str else t_str
            out.append({
                "om_id": str(ev_id),
                "league": lg,
                "home": home,
                "away": away,
                "kick": kick,
            })
    return out


def parse_oddsmath_live(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Extracts bookmaker 1X2 odds from OddsMath live-odds.json."""
    books: Dict[str, Dict[str, Any]] = {}
    data = (payload or {}).get("data") or {}
    if not isinstance(data, dict):
        return books
    for raw_name, bobj in data.items():
        bkey = ODDSMATH_BOOKS.get(raw_name)
        if not bkey or not isinstance(bobj, dict):
            continue
        lv = bobj.get("live") or {}
        try:
            trio = [round(float(lv["1"]), 3), round(float(lv["X"]), 3), round(float(lv["2"]), 3)]
        except (KeyError, TypeError, ValueError):
            continue
        if _valid_trio(trio):
            books[bkey] = {"title": BOOK_LABELS.get(bkey, raw_name), "odds": trio}
    return books


def fetch_oddsmath_for_games(
    games: List[Dict[str, Any]],
    timeout: int = 9,
) -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], Optional[str]]:
    """Fetches OddsMath multi-book odds as complement/fallback for games with sparse coverage."""
    if not games:
        return {}, None
    days = sorted({g["kick"][:10] for g in games if g.get("kick")})[:6]
    day_evs: List[Dict[str, Any]] = []
    try:
        def _day(d: str) -> List[Dict[str, Any]]:
            u = f"https://www.oddsmath.com/api/v1/events-by-day.json/?language=en&country_code=GB&timezone=UTC&day={d}&grouping_mode=0"
            return parse_oddsmath_day(_http_json(u, timeout=timeout))

        with ThreadPoolExecutor(4) as pool:
            for evs in pool.map(_day, days):
                day_evs.extend(evs)
    except Exception as exc:
        return {}, f"oddsmath:day:{type(exc).__name__}"

    matched: List[Tuple[str, str]] = []
    for g in games:
        lg_evs = [e for e in day_evs if e["league"] == g.get("league")]
        hit = match_event_to_game(g, lg_evs)
        if hit:
            matched.append((g["id"], hit["om_id"]))

    per_game: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def _one(pair: Tuple[str, str]) -> Tuple[str, Dict[str, Dict[str, Any]]]:
        gid, om_id = pair
        try:
            u = f"https://www.oddsmath.com/api/v1/live-odds.json/?event_id={om_id}&cat_id=0&include_exchanges=1&language=en&country_code=GB"
            return gid, parse_oddsmath_live(_http_json(u, timeout=timeout))
        except Exception:
            return gid, {}

    if matched:
        with ThreadPoolExecutor(6) as pool:
            for gid, books in pool.map(_one, matched):
                if books:
                    per_game[gid] = books
    return per_game, None


# ---------------------------------------------------------------------------
# Free Source 10: BetExplorer Global 17-Book Crawler (US/EU cloud-friendly)
# ---------------------------------------------------------------------------

def parse_betexplorer_fixtures(html_text: str, league: str) -> List[Dict[str, Any]]:
    """Extracts chronological upcoming match IDs and teams from a BetExplorer fixtures page."""
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for href, mid, inner in re.findall(
        r'href="(/football/[^/]+/[^/]+/[^/]+/([A-Za-z0-9]{8})/)"[^>]*>(.*?)</a>',
        html_text or "",
        re.S,
    ):
        if mid in seen:
            continue
        teams = [re.sub(r"<[^>]+>", "", x).strip() for x in re.findall(r"<span>(.*?)</span>", inner, re.S)]
        if len(teams) != 2 or not teams[0] or not teams[1]:
            continue
        seen.add(mid)
        out.append({
            "be_id": mid,
            "href": href,
            "league": league,
            "home": teams[0],
            "away": teams[1],
        })
    return out


def parse_betexplorer_odds(payload: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Extracts 1X2 odds for all mapped bookmakers from BetExplorer /match-odds/.../odds/ JSON."""
    html_body = (payload or {}).get("odds") or ""
    if not html_body:
        return {}
    books: Dict[str, Dict[str, Any]] = {}
    for _bid, row in re.findall(r'<tr[^>]*data-bid="(\d+)"[^>]*>(.*?)</tr>', html_body, re.S):
        name_m = re.search(r'class="in-bookmaker-logo-link"[^>]*>.*?<span[^>]*>([^<]+)<', row, re.S) or re.search(r'title="([^"]+)"', row)
        if not name_m:
            continue
        raw_name = name_m.group(1).strip()
        bkey = BETEXPLORER_BOOKS.get(raw_name.lower())
        if not bkey or bkey in books:
            continue
        vals = re.findall(r'data-odd="([0-9.]+)"', row)
        if len(vals) < 3:
            continue
        try:
            trio = [round(float(vals[0]), 3), round(float(vals[1]), 3), round(float(vals[2]), 3)]
        except ValueError:
            continue
        if _valid_trio(trio):
            books[bkey] = {"title": BOOK_LABELS.get(bkey, raw_name), "odds": trio}
    return books


def fetch_betexplorer_for_games(
    leagues_present: List[str],
    games: List[Dict[str, Any]],
    timeout: int = 9,
) -> Tuple[Dict[str, Dict[str, Dict[str, Any]]], Optional[str]]:
    """Fetches BetExplorer 17-book European/crypto odds for upcoming Top-5 games."""
    if not games or not leagues_present:
        return {}, None
    by_lg: Dict[str, List[Dict[str, Any]]] = {}
    try:
        def _fetch_lg(lg: str) -> Tuple[str, List[Dict[str, Any]]]:
            p = BETEXPLORER_PATHS.get(lg)
            if not p:
                return lg, []
            txt = _http_text("https://www.betexplorer.com" + p, timeout=timeout)
            return lg, parse_betexplorer_fixtures(txt, lg)

        with ThreadPoolExecutor(5) as pool:
            for lg, evs in pool.map(_fetch_lg, leagues_present):
                by_lg[lg] = evs
    except Exception as exc:
        return {}, f"betexplorer:list:{type(exc).__name__}"

    matched: List[Tuple[str, str, str]] = []
    for g in games:
        lg_evs = by_lg.get(g.get("league") or "") or []
        best = None
        best_sc = 0.0
        # Chronological list: pick first exact match or highest similarity match
        for ev in lg_evs:
            sh = team_similarity(g["home"], ev["home"])
            sa = team_similarity(g["away"], ev["away"])
            if sh >= 0.6 and sa >= 0.6:
                sc = sh + sa
                if sc > best_sc:
                    best_sc = sc
                    best = ev
                    if sc >= 1.95:
                        break
        if best:
            matched.append((g["id"], best["be_id"], best["href"]))

    per_game: Dict[str, Dict[str, Dict[str, Any]]] = {}

    def _one(triple: Tuple[str, str, str]) -> Tuple[str, Dict[str, Dict[str, Any]]]:
        gid, mid, href = triple
        try:
            txt = _http_text(
                f"https://www.betexplorer.com/match-odds/{mid}/1/1x2/odds/?lang=en",
                timeout=timeout,
                headers={"X-Requested-With": "XMLHttpRequest", "Referer": "https://www.betexplorer.com" + href},
            )
            return gid, parse_betexplorer_odds(json.loads(txt))
        except Exception:
            return gid, {}

    if matched:
        with ThreadPoolExecutor(6) as pool:
            for gid, books in pool.map(_one, matched):
                if books:
                    per_game[gid] = books
    return per_game, None


# ---------------------------------------------------------------------------
# Optional Source 5: The Odds API v4 (only if ODDS_API_KEY env var is set)
# ---------------------------------------------------------------------------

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
    req = urllib.request.Request(url, headers=UA)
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


# ---------------------------------------------------------------------------
# Event matching, consensus summary & trend analysis
# ---------------------------------------------------------------------------

def match_event_to_game(game: Dict[str, Any], events: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Matches an ESPN game dict to a parsed external event by kickoff time + team similarity."""
    g_kick = _parse_iso(game["kick"])
    best_ev = None
    best_score = 0.0
    for ev in events:
        try:
            e_kick = _parse_iso(ev["kick"])
        except Exception:
            continue
        # Polymarket endDate can differ by a few hours from kickoff; allow ±18h only if exact teams match, else ±40m
        dt_sec = abs((e_kick - g_kick).total_seconds())
        sh = team_similarity(game["home"], ev["home"])
        sa = team_similarity(game["away"], ev["away"])
        if dt_sec > 2400:
            if not (dt_sec <= 64800 and sh >= 0.85 and sa >= 0.85):
                continue
        if sh >= 0.5 and sa >= 0.5:
            score = sh + sa - (dt_sec / 86400.0) * 0.1
            if score > best_score:
                best_score = score
                best_ev = ev
    return best_ev


def _weighted_probs(
    keys: List[str],
    probs_by_book: Dict[str, Tuple[float, float, float]],
    weights: Dict[str, float],
) -> Optional[List[float]]:
    w_sum = sum(weights.get(k, 1.0) for k in keys)
    if w_sum <= 0:
        return None
    raw = [sum(probs_by_book[k][i] * weights.get(k, 1.0) for k in keys) / w_sum for i in range(3)]
    s = sum(raw)
    return [round(x / s, 5) for x in raw] if s > 0 else None


def summarize_books(
    books: Dict[str, Dict[str, Any]],
    dk_current: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes tiered sharp/asian/retail consensus, cross-book divergence, dispersion, and best odds."""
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
    all_keys = list(probs_by_book.keys())
    # Margin-precision weighted consensus across all books (low-margin books carry higher signal weight)
    margin_weights = {
        k: min(4000.0, 1.0 / (max(overrounds[k] - 1.0, 0.015) ** 2))
        for k in all_keys
    }
    cons = _weighted_probs(all_keys, probs_by_book, margin_weights) or [
        round(sum(p[i] for p in probs_by_book.values()) / n, 5) for i in range(3)
    ]

    # Tier breakdown: sharp exchanges/Pinnacle vs Asian sharp/major vs EU/US retail
    sharp_keys = [k for k in all_keys if k in SHARP_WEIGHTS]
    sharp_pure_keys = [k for k in all_keys if BOOK_TIERS.get(k) == "sharp"]
    asian_keys = [k for k in all_keys if BOOK_TIERS.get(k) == "asian"]
    retail_keys = [k for k in all_keys if BOOK_TIERS.get(k, "retail") == "retail"]

    sharp_key = next((k for k in SHARP_PRIORITY if k in probs_by_book), None)
    sharp_composite = _weighted_probs(sharp_keys, probs_by_book, SHARP_WEIGHTS) if sharp_keys else None
    asian_cons = _weighted_probs(asian_keys, probs_by_book, margin_weights) if asian_keys else None
    retail_cons = _weighted_probs(retail_keys, probs_by_book, margin_weights) if retail_keys else None

    if sharp_key is not None:
        # Use multi-venue sharp composite when >= 2 sharp venues exist (Pinnacle anchored at highest weight)
        sharp_probs = sharp_composite if (sharp_composite and len(sharp_keys) >= 2) else [round(x, 5) for x in probs_by_book[sharp_key]]
        sharp_odds = list(merged[sharp_key]["odds"])
        sharp_source = BOOK_LABELS.get(sharp_key, sharp_key)
    elif sharp_composite is not None:
        sharp_probs = sharp_composite
        sharp_odds = [round(1.0 / max(1e-6, p), 3) for p in sharp_probs]
        sharp_source = f"亚洲尖峰({len(sharp_keys)}家)"
    else:
        sharp_probs = list(cons)
        sharp_odds = [round(1.0 / max(1e-6, p), 3) for p in cons]
        sharp_source = f"共识({n}家)" if n > 1 else merged[next(iter(probs_by_book))]["title"]

    dispersion = [
        round(max(p[i] for p in probs_by_book.values()) - min(p[i] for p in probs_by_book.values()), 5)
        for i in range(3)
    ]
    mean_unw = [sum(p[i] for p in probs_by_book.values()) / n for i in range(3)]
    std = [
        round(math.sqrt(sum((p[i] - mean_unw[i]) ** 2 for p in probs_by_book.values()) / n), 5)
        for i in range(3)
    ]

    # Smart-money vs retail divergence & Asian vs EU divergence
    sharp_vs_retail = (
        [round(sharp_probs[i] - retail_cons[i], 5) for i in range(3)]
        if (sharp_composite and retail_cons)
        else [0.0, 0.0, 0.0]
    )
    asian_vs_eu = (
        [round(asian_cons[i] - retail_cons[i], 5) for i in range(3)]
        if (asian_cons and retail_cons)
        else [0.0, 0.0, 0.0]
    )

    # Cross-book opening-to-current movement breadth (using per-bookmaker init_odds when present)
    open_deltas: Dict[str, List[float]] = {}
    for k in all_keys:
        io = merged[k].get("init_odds")
        if _valid_trio(io):
            p0 = power_devig(float(io[0]), float(io[1]), float(io[2]))
            open_deltas[k] = [probs_by_book[k][i] - p0[i] for i in range(3)]
    open_move: Optional[Dict[str, Any]] = None
    if len(open_deltas) >= 3:
        avg_d = [round(sum(v[i] for v in open_deltas.values()) / len(open_deltas), 5) for i in range(3)]
        lead = max(range(3), key=lambda i: avg_d[i])
        agree_n = sum(1 for v in open_deltas.values() if v[lead] >= 0.005)
        open_move = {
            "total": len(open_deltas),
            "agree": agree_n,
            "lead_side": lead if avg_d[lead] >= 0.006 else None,
            "avg_delta": avg_d,
        }

    # Cross-book market verdict for quick win/draw/loss intelligence
    max_svr = max(sharp_vs_retail)
    min_svr = min(sharp_vs_retail)
    max_std = max(std)
    if max_svr >= 0.012 and len(sharp_keys) >= 2 and len(retail_keys) >= 3:
        market_verdict = "尖峰领涨·软庄滞后"
    elif open_move and open_move["total"] >= 10 and open_move["lead_side"] is not None and (open_move["agree"] / open_move["total"]) >= 0.70 and open_move["avg_delta"][open_move["lead_side"]] >= 0.012:
        market_verdict = f"全市场共振({open_move['agree']}/{open_move['total']}家)"
    elif min_svr <= -0.015 and len(sharp_keys) >= 2 and len(retail_keys) >= 3:
        market_verdict = "散户虚热警示"
    elif max_std >= 0.018:
        market_verdict = "机构分歧显著"
    elif max_std <= 0.008 and n >= 10:
        market_verdict = "机构高度一致"
    else:
        market_verdict = "市场定价均衡"

    best_odds: List[float] = []
    best_books: List[str] = []
    for i in range(3):
        bk = max(probs_by_book.keys(), key=lambda k: merged[k]["odds"][i])
        best_odds.append(round(float(merged[bk]["odds"][i]), 3))
        best_books.append(merged[bk]["title"])

    tier_rank = {"sharp": 0, "asian": 1, "low_margin": 2, "retail": 3}
    order_rank = {k: idx for idx, k in enumerate(SHARP_PRIORITY)}
    ordered_keys = sorted(
        probs_by_book.keys(),
        key=lambda k: (tier_rank.get(BOOK_TIERS.get(k, "retail"), 3), order_rank.get(k, 99), overrounds[k], k),
    )
    book_rows = []
    for k in ordered_keys:
        row: Dict[str, Any] = {
            "key": k,
            "name": merged[k]["title"],
            "tier": BOOK_TIERS.get(k, "retail"),
            "odds": merged[k]["odds"],
            "probs": [round(x, 4) for x in probs_by_book[k]],
            "margin": round((overrounds[k] - 1.0) * 100.0, 2),
        }
        if _valid_trio(merged[k].get("init_odds")):
            row["init_odds"] = merged[k]["init_odds"]
        book_rows.append(row)

    return {
        "book_count": n,
        "has_sharp": sharp_key is not None,
        "sharp_key": sharp_key,
        "sharp_source": sharp_source,
        "sharp_venues": len(sharp_keys),
        "sharp_odds": sharp_odds,
        "sharp_probs": sharp_probs,
        "consensus": cons,
        "tier_probs": {
            "sharp": sharp_composite,
            "asian": asian_cons,
            "retail": retail_cons,
        },
        "tier_counts": {
            "sharp": len(sharp_pure_keys),
            "asian": len(asian_keys),
            "retail": len(retail_keys),
        },
        "sharp_vs_retail": sharp_vs_retail,
        "asian_vs_eu": asian_vs_eu,
        "std": std,
        "dispersion": dispersion,
        "open_move": open_move,
        "market_verdict": market_verdict,
        "best_odds": best_odds,
        "best_books": best_books,
        "books": book_rows,
        "_probs_map": {k: [round(x, 5) for x in v] for k, v in probs_by_book.items()},
        "_odds_map": {k: merged[k]["odds"] for k in ordered_keys},
    }


def _dk_ev(sharp_probs: List[float], dk_current: Optional[Dict[str, Any]]) -> Optional[List[float]]:
    if not dk_current or not all(k in dk_current for k in ("h", "d", "a")):
        return None
    odds = [float(dk_current["h"]), float(dk_current["d"]), float(dk_current["a"])]
    if not _valid_trio(odds):
        return None
    return [round(sharp_probs[i] * odds[i] - 1.0, 5) for i in range(3)]


def compute_trend(
    series: List[Dict[str, Any]],
    current_summary: Dict[str, Any],
    now: datetime,
    dk_current: Optional[Dict[str, Any]] = None,
    lines: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Computes multi-book momentum, cross-book breadth, AH/Total shifts, and steam regime."""
    cur_p = current_summary["sharp_probs"]
    cur_map = current_summary.get("_probs_map") or {}
    n_books = current_summary["book_count"]
    cur_ah = (lines or {}).get("ah_eff")
    cur_ou25 = (lines or {}).get("ou25_prob")

    # Liquidity weighting from Pinnacle maxRiskStake: filter early $500 thin-market noise
    max_lim = max((lines or {}).get("ah_limit") or 0.0, (lines or {}).get("ml_limit") or 0.0)
    if max_lim >= 8000:
        liq_tier, liq_w = "深盘", 1.0
    elif max_lim >= 2000:
        liq_tier, liq_w = "中盘", 0.8
    elif max_lim > 0:
        liq_tier, liq_w = "薄盘", 0.5
    else:
        liq_tier, liq_w = "未知", 0.85

    if not series:
        return {
            "samples": 1,
            "since_first": [0.0, 0.0, 0.0],
            "recent_10m": [0.0, 0.0, 0.0],
            "recent_30m": [0.0, 0.0, 0.0],
            "recent_3h": [0.0, 0.0, 0.0],
            "ah_shift": 0.0,
            "ou25_shift": 0.0,
            "lead_side": None,
            "lead_delta": 0.0,
            "effective_delta": 0.0,
            "liquidity_tier": liq_tier,
            "limit_usd": max_lim or None,
            "breadth_agree": 0,
            "breadth_total": n_books,
            "tag": "首次建档",
            "dk_ev_vs_sharp": _dk_ev(cur_p, dk_current),
        }

    first = series[0]
    first_p = first.get("sharp_probs") or cur_p
    since_first = [round(cur_p[i] - first_p[i], 5) for i in range(3)]
    prev_p = series[-1].get("sharp_probs") or first_p
    recent_10m = [round(cur_p[i] - prev_p[i], 5) for i in range(3)]
    ref_30m = first
    cutoff_30m = now - timedelta(minutes=30)
    for pt in series:
        try:
            if _parse_iso(pt["t"]) <= cutoff_30m:
                ref_30m = pt
            else:
                break
        except Exception:
            continue
    recent_30m = [round(cur_p[i] - (ref_30m.get("sharp_probs") or first_p)[i], 5) for i in range(3)]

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

    j = max(range(3), key=lambda i: since_first[i])
    delta_j = since_first[j]

    # Asian Handicap & Total shifts since earliest point that recorded Pinnacle lines
    first_ah = next(((pt.get("lines") or {}).get("ah_eff") for pt in series if (pt.get("lines") or {}).get("ah_eff") is not None), None)
    first_ou = next(((pt.get("lines") or {}).get("ou25_prob") for pt in series if (pt.get("lines") or {}).get("ou25_prob") is not None), None)
    ah_shift = round(cur_ah - first_ah, 4) if (cur_ah is not None and first_ah is not None) else 0.0
    ou25_shift = round(cur_ou25 - first_ou, 5) if (cur_ou25 is not None and first_ou is not None) else 0.0

    # Check if Pinnacle AH shift confirms the 1X2 lead direction (ah_shift < 0 favors home, > 0 favors away)
    ah_confirms = (j == 0 and ah_shift <= -0.08) or (j == 2 and ah_shift >= 0.08)

    first_map = first.get("probs_map") or {}
    common_keys = [k for k in cur_map if k in first_map]
    agree = sum(1 for k in common_keys if (cur_map[k][j] - first_map[k][j]) >= 0.003)
    breadth_total = len(common_keys) or n_books
    breadth_ratio = (agree / breadth_total) if breadth_total else 0.0

    dk_only_jump = False
    if n_books >= 3 and "draftkings" in cur_map and "draftkings" in first_map:
        dk_max_move = max(abs(cur_map["draftkings"][i] - first_map["draftkings"][i]) for i in range(3))
        if dk_max_move >= 0.03 and delta_j < 0.015:
            dk_only_jump = True

    eff_delta = round(delta_j * liq_w, 5)
    if delta_j >= 0.08:
        tag = "过热警示"
    elif eff_delta >= 0.024 and ah_confirms and (n_books == 1 or breadth_ratio >= 0.60):
        tag = "亚欧共振拉升"
    elif eff_delta >= 0.025 and (n_books == 1 or breadth_ratio >= 0.60):
        tag = "尖峰联动拉升" if current_summary.get("has_sharp") else "多庄联动拉升"
    elif abs(ah_shift) >= 0.15 and liq_w >= 0.8:
        tag = "亚盘先行异动"
    elif eff_delta >= 0.016 and (n_books == 1 or breadth_ratio >= 0.50):
        tag = "温和走强"
    elif dk_only_jump:
        tag = "单家异动"
    else:
        tag = "平稳"

    return {
        "samples": len(series) + 1,
        "first_at": first.get("t"),
        "since_first": since_first,
        "recent_10m": recent_10m,
        "recent_30m": recent_30m,
        "recent_3h": recent_3h,
        "ah_shift": ah_shift,
        "ou25_shift": ou25_shift,
        "lead_side": j if delta_j >= 0.01 else (0 if ah_shift <= -0.15 else (2 if ah_shift >= 0.15 else None)),
        "lead_delta": round(delta_j, 5),
        "effective_delta": eff_delta,
        "liquidity_tier": liq_tier,
        "limit_usd": max_lim or None,
        "breadth_agree": agree,
        "breadth_total": breadth_total,
        "tag": tag,
        "dk_ev_vs_sharp": _dk_ev(cur_p, dk_current),
    }


def should_refresh_league(
    league: str,
    games: List[Dict[str, Any]],
    cache_entry: Optional[Dict[str, Any]],
    now: datetime,
    horizon_hours: int = 72,
    ttl_minutes: int = 120,
    near_ttl_minutes: int = 45,
) -> bool:
    """Budget-aware refresh policy for optional The Odds API key."""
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


def _collect_free_sources(
    leagues_present: List[str],
    games: List[Dict[str, Any]],
    now: datetime,
) -> Tuple[
    Dict[str, List[Dict[str, Any]]],
    Dict[str, List[float]],
    Dict[str, Dict[str, Any]],
    Dict[str, Dict[str, Dict[str, Any]]],
    Dict[str, int],
    List[str],
]:
    """Concurrently crawls 8 free zero-key pipelines (30+ global bookmakers & exchanges)."""
    by_league: Dict[str, List[Dict[str, Any]]] = {lg: [] for lg in leagues_present}
    source_hits = {
        "pinnacle": 0,
        "polymarket": 0,
        "kalshi": 0,
        "smarkets": 0,
        "unibet": 0,
        "bet365": 0,
        "bovada": 0,
        "norsk_tipping": 0,
        "titan007": 0,
        "betexplorer": 0,
        "oddsmath": 0,
    }
    errors: List[str] = []
    targets = [g for g in games if g.get("league") in SPORT_KEYS]

    # Run per-league APIs + cross-league crawlers concurrently
    jobs: List[Tuple[str, str]] = []
    for lg in leagues_present:
        jobs.append(("pinnacle", lg))
        jobs.append(("unibet", lg))
        jobs.append(("polymarket", lg))
        jobs.append(("kalshi", lg))
        jobs.append(("bovada", lg))

    def run_league_job(job: Tuple[str, str]) -> Tuple[str, str, List[Dict[str, Any]], Optional[str]]:
        src, lg = job
        if src == "pinnacle":
            evs, err = fetch_pinnacle_league(lg)
        elif src == "unibet":
            evs, err = fetch_kambi_league(lg)
        elif src == "polymarket":
            evs, err = fetch_polymarket_league(lg, now)
        elif src == "kalshi":
            evs, err = fetch_kalshi_league(lg)
        else:
            evs, err = fetch_bovada_league(lg)
        return src, lg, evs, err

    bet365_map: Dict[str, List[float]] = {}
    smarkets_map: Dict[str, Dict[str, Any]] = {}
    titan_map: Dict[str, Dict[str, Dict[str, Any]]] = {}

    with ThreadPoolExecutor(7) as outer:
        fut_norsk = outer.submit(fetch_norsk_tipping)
        fut_smarkets = outer.submit(fetch_smarkets_for_games, targets)
        fut_titan = outer.submit(fetch_titan007_for_games, targets)
        fut_be = outer.submit(fetch_betexplorer_for_games, leagues_present, targets)

        with ThreadPoolExecutor(8) as lpool:
            for src, lg, evs, err in lpool.map(run_league_job, jobs):
                if err:
                    errors.append(err)
                if evs:
                    by_league[lg].extend(evs)
                    source_hits[src] += len(evs)

        if targets:
            with ThreadPoolExecutor(4) as bpool:
                for gid, trio in bpool.map(fetch_espn_bet365, targets):
                    if trio:
                        bet365_map[gid] = trio
                        source_hits["bet365"] += 1

        norsk_by_lg, err_nk = fut_norsk.result()
        if err_nk:
            errors.append(err_nk)
        for lg, evs in (norsk_by_lg or {}).items():
            if lg in by_league and evs:
                by_league[lg].extend(evs)
                source_hits["norsk_tipping"] += len(evs)

        smarkets_map, err_sm = fut_smarkets.result()
        if err_sm:
            errors.append(err_sm)
        source_hits["smarkets"] = len(smarkets_map)

        titan_map, err_tt = fut_titan.result()
        if err_tt:
            errors.append(err_tt)
        source_hits["titan007"] = len(titan_map)

        be_map, err_be = fut_be.result()
        if err_be:
            errors.append(err_be)
        for gid, books in be_map.items():
            dst = titan_map.setdefault(gid, {})
            for bk, binfo in books.items():
                dst.setdefault(bk, binfo)
            source_hits["betexplorer"] += 1

    # Automatic OddsMath complement for any game with < 22 aggregator books (adds SBOBET/Marathon/Betfair/Suprabets/FEZbet)
    sparse_games = [g for g in targets if len(titan_map.get(g["id"]) or {}) < 22]
    if sparse_games:
        om_map, err_om = fetch_oddsmath_for_games(sparse_games)
        if err_om:
            errors.append(err_om)
        for gid, books in om_map.items():
            dst = titan_map.setdefault(gid, {})
            for bk, binfo in books.items():
                dst.setdefault(bk, binfo)
            source_hits["oddsmath"] += 1

    return by_league, bet365_map, smarkets_map, titan_map, source_hits, errors


def enrich(
    snapshot: Dict[str, Any],
    root: Path = Path("monitor"),
    enable_live_crawl: bool = True,
) -> Dict[str, Any]:
    """Enriches snapshot['games'] in-place with 25-30+ global bookmakers, sharp composite & trend."""
    now = _parse_iso(snapshot["asof"])
    api_key = (os.getenv("ODDS_API_KEY") or "").strip()
    regions = (os.getenv("ODDS_API_REGIONS") or "eu").strip()
    horizon_hours = int(os.getenv("ODDS_API_HORIZON_HOURS") or "72")
    ttl_min = int(os.getenv("ODDS_API_TTL_MIN") or "120")
    near_ttl_min = int(os.getenv("ODDS_API_NEAR_TTL_MIN") or "45")
    min_reserve = int(os.getenv("ODDS_API_MIN_RESERVE") or "20")

    cache_path = root / "multibook_cache.json"
    hist_path = root / "multibook_history.json"
    cache = _load_json(cache_path, {"leagues": {}, "quota": {}})
    history = _load_json(hist_path, {})

    games = snapshot.get("games") or []
    leagues_present = sorted({g["league"] for g in games if g.get("league") in SPORT_KEYS})

    free_by_league: Dict[str, List[Dict[str, Any]]] = {lg: [] for lg in leagues_present}
    bet365_map: Dict[str, List[float]] = {}
    smarkets_map: Dict[str, Dict[str, Any]] = {}
    titan_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
    source_hits: Dict[str, int] = {}
    errors: List[str] = []

    if enable_live_crawl and leagues_present:
        free_by_league, bet365_map, smarkets_map, titan_map, source_hits, free_errs = _collect_free_sources(
            leagues_present, games, now
        )
        errors.extend(free_errs)

    # Optional The Odds API merge (only if ODDS_API_KEY is configured)
    fetched_api = 0
    quota = dict(cache.get("quota") or {})
    if enable_live_crawl and api_key:
        for lg in leagues_present:
            rem = quota.get("remaining")
            if rem is not None and rem <= min_reserve:
                errors.append(f"OddsAPI额度保护(剩余 {rem})")
                break
            entry = (cache.get("leagues") or {}).get(lg)
            if not should_refresh_league(lg, games, entry, now, horizon_hours, ttl_min, near_ttl_min):
                continue
            events, q_new, err = fetch_league_odds(SPORT_KEYS[lg], api_key, regions=regions)
            if err:
                errors.append(f"oddsapi:{lg}:{err}")
                continue
            cache.setdefault("leagues", {})[lg] = {"fetched_at": now.isoformat(), "events": events}
            if q_new:
                quota.update({k: v for k, v in q_new.items() if v is not None})
            fetched_api += 1
        cache["quota"] = quota
        cache["updated_at"] = now.isoformat()
        _save_json(cache_path, cache)

    # Drop expired matches from active time-series history (>2h past kickoff); keep full 7.5-day 10m grid (1080 ticks)
    new_history: Dict[str, List[Dict[str, Any]]] = {}
    for gid, pts in history.items():
        if isinstance(pts, list) and pts:
            kick = pts[-1].get("kick")
            if kick:
                try:
                    if _parse_iso(kick) > now - timedelta(hours=2):
                        new_history[gid] = pts[-1080:]
                except Exception:
                    pass

    matched_multi = 0
    sharp_matches = 0
    max_books_seen = 0
    unique_book_keys: set[str] = set()
    tick_batch: List[Dict[str, Any]] = []
    hist_key_set = set(HISTORY_BOOK_KEYS)

    for g in games:
        lg = g.get("league")
        gid = g["id"]
        merged_books: Dict[str, Dict[str, Any]] = {}

        # 1. Start with curated 28-book Titan007/OddsMath quotes (includes opening init_odds)
        for bk, binfo in (titan_map.get(gid) or {}).items():
            merged_books[bk] = dict(binfo)

        # 2. Overlay direct real-time APIs (preserve init_odds from Titan007 when present)
        lg_free = free_by_league.get(lg) or []
        by_src: Dict[str, List[Dict[str, Any]]] = {}
        for ev in lg_free:
            skey = next(iter(ev.get("books") or {}), "")
            if skey:
                by_src.setdefault(skey, []).append(ev)
        pin_lines: Dict[str, Any] = {}
        for skey, ev_list in by_src.items():
            hit = match_event_to_game(g, ev_list)
            if hit:
                for bk, binfo in hit["books"].items():
                    prev_init = (merged_books.get(bk) or {}).get("init_odds")
                    merged_books[bk] = dict(binfo)
                    if prev_init and "init_odds" not in merged_books[bk]:
                        merged_books[bk]["init_odds"] = prev_init
                if hit.get("pinnacle_lines"):
                    pin_lines.update(hit["pinnacle_lines"])

        if gid in smarkets_map:
            prev_init = (merged_books.get("smarkets") or {}).get("init_odds")
            merged_books["smarkets"] = dict(smarkets_map[gid])
            if prev_init:
                merged_books["smarkets"]["init_odds"] = prev_init

        b365 = bet365_map.get(gid)
        if b365:
            prev_init = (merged_books.get("bet365") or {}).get("init_odds")
            merged_books["bet365"] = {"title": "Bet365", "odds": b365}
            if prev_init:
                merged_books["bet365"]["init_odds"] = prev_init

        # 3. Merge optional The Odds API cached events
        api_events = ((cache.get("leagues") or {}).get(lg) or {}).get("events") or []
        if api_events:
            hit_api = match_event_to_game(g, api_events)
            if hit_api:
                for k, v in hit_api["books"].items():
                    merged_books.setdefault(k, v)

        summary = summarize_books(merged_books, dk_current=g.get("current"))
        if not summary:
            continue

        unique_book_keys.update(summary["_probs_map"].keys())
        max_books_seen = max(max_books_seen, summary["book_count"])

        prior_series = new_history.get(gid) or []
        if prior_series:
            last_pt = prior_series[-1]
            if last_pt.get("kick") != g["kick"] or (last_pt.get("book_count", 1) == 1 and summary["book_count"] >= 2):
                prior_series = []

        trend = compute_trend(prior_series, summary, now, dk_current=g.get("current"), lines=pin_lines)

        should_append = True
        if prior_series:
            try:
                gap_min = (now - _parse_iso(prior_series[-1]["t"])).total_seconds() / 60.0
                if gap_min < 4.0 and prior_series[-1].get("sharp_probs") == summary["sharp_probs"]:
                    should_append = False
            except Exception:
                pass
        if should_append:
            compact_pmap = {k: v for k, v in summary["_probs_map"].items() if k in hist_key_set} or summary["_probs_map"]
            compact_omap = {k: v for k, v in summary["_odds_map"].items() if k in hist_key_set} or summary["_odds_map"]
            pt_obj: Dict[str, Any] = {
                "t": now.isoformat(),
                "kick": g["kick"],
                "book_count": summary["book_count"],
                "sharp_source": summary["sharp_source"],
                "sharp_probs": summary["sharp_probs"],
                "consensus": summary["consensus"],
                "sharp_vs_retail": summary["sharp_vs_retail"],
                "std": summary["std"],
                "probs_map": compact_pmap,
                "odds_map": compact_omap,
            }
            if pin_lines:
                pt_obj["lines"] = {k: pin_lines[k] for k in ("ah_line", "ah_eff", "total_line", "ou25_prob", "ah_limit") if k in pin_lines}
            prior_series = prior_series + [pt_obj]
        new_history[gid] = prior_series[-1080:]

        tick_item: Dict[str, Any] = {
            "id": gid,
            "league": lg,
            "kick": g["kick"],
            "home": g["home"],
            "away": g["away"],
            "book_count": summary["book_count"],
            "sharp_source": summary["sharp_source"],
            "sharp_probs": summary["sharp_probs"],
            "consensus": summary["consensus"],
            "tier_probs": summary["tier_probs"],
            "sharp_vs_retail": summary["sharp_vs_retail"],
            "std": summary["std"],
            "odds_map": summary["_odds_map"],
        }
        if pin_lines:
            tick_item["lines"] = pin_lines
        tick_batch.append(tick_item)

        public_summary = {k: v for k, v in summary.items() if not k.startswith("_")}
        if pin_lines:
            public_summary["lines"] = pin_lines
        public_summary["trend"] = trend
        public_summary["recent_ticks"] = [
            {
                "t": pt["t"],
                "book_count": pt.get("book_count"),
                "sharp_probs": pt.get("sharp_probs"),
                "odds_map": pt.get("odds_map") or {},
            }
            for pt in new_history[gid][-8:]
        ]
        public_summary["fetched_at"] = now.isoformat()
        g["multibook"] = public_summary

        if summary["book_count"] >= 2:
            matched_multi += 1
        if summary.get("has_sharp"):
            sharp_matches += 1

    _save_json(hist_path, new_history)
    if tick_batch:
        series_dir = root / "multibook_series"
        series_dir.mkdir(parents=True, exist_ok=True)
        day_str = now.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
        line = json.dumps({"t": now.isoformat(), "ticks": tick_batch}, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        with (series_dir / f"{day_str}.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    tier_rank = {"sharp": 0, "asian": 1, "low_margin": 2, "retail": 3}
    ordered_active = sorted(
        unique_book_keys,
        key=lambda k: (tier_rank.get(BOOK_TIERS.get(k, "retail"), 3), k),
    )
    active_sources = [BOOK_LABELS.get(k, k) for k in ordered_active]
    meta = {
        "enabled": True,
        "mode": "free+oddsapi" if api_key else "free_crawler",
        "book_total": len(active_sources),
        "max_books_per_match": max_books_seen,
        "sources": active_sources,
        "source_hits": source_hits,
        "fetched_api_leagues": fetched_api,
        "matched_multi": matched_multi,
        "sharp_matches": sharp_matches,
        "quota": quota,
        "errors": errors,
    }
    snapshot["multibook_meta"] = meta
    print(
        f"Multibook mode={meta['mode']} books={len(active_sources)} max/match={max_books_seen} "
        f"sources={source_hits} matched={matched_multi} sharp={sharp_matches} errs={len(errors)}",
        flush=True,
    )
    return meta
