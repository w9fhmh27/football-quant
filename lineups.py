"""Pre-kickoff official starting XI, injury check, and automated old-log gzip archival.

Only polls ESPN's free match summary endpoint for fixtures kicking off within 90 minutes,
avoiding unnecessary traffic while catching confirmed starting lineups (~60m before kickoff)
and flagging heavy squad rotation against recent match starters.
"""
from __future__ import annotations

import gzip
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def load_recent_starters(events_path: Path) -> Dict[str, Set[str]]:
    """Builds a map of team_id -> set of player IDs who started in the team's most recent recorded match."""
    recent: Dict[str, Tuple[str, Set[str]]] = {}
    if not events_path.is_file():
        return {}
    try:
        with gzip.open(events_path, "rt", encoding="utf-8") as f:
            for line in f:
                ev = json.loads(line)
                kick = str(ev.get("kickoff") or "")
                for t in ev.get("teams") or []:
                    tid = t.get("team_id")
                    if not tid or not t.get("complete"):
                        continue
                    xi = {str(p["id"]) for p in t.get("players") or [] if p.get("starter") is True and p.get("id")}
                    if len(xi) == 11:
                        prev = recent.get(tid)
                        if prev is None or kick >= prev[0]:
                            recent[tid] = (kick, xi)
    except Exception:
        return {}
    return {tid: pair[1] for tid, pair in recent.items()}


def parse_summary_lineup(
    doc: Dict[str, Any],
    home_id: str,
    away_id: str,
    recent_home_xi: Optional[Set[str]] = None,
    recent_away_xi: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Extracts confirmed starting XI, rotation count, and listed injuries from ESPN summary JSON."""
    out: Dict[str, Any] = {"confirmed": False, "home": {}, "away": {}, "alerts": []}

    for grp in doc.get("rosters") or []:
        side = grp.get("homeAway")
        if side not in ("home", "away"):
            continue
        tid = str((grp.get("team") or {}).get("id") or "")
        expected_id = str(home_id if side == "home" else away_id)
        if tid and tid != expected_id:
            continue
        starters = []
        starter_ids: Set[str] = set()
        for row in grp.get("roster") or []:
            if row.get("starter") is True:
                ath = row.get("athlete") or {}
                pid = str(ath.get("id") or "")
                nm = ath.get("shortName") or ath.get("displayName") or ""
                if pid:
                    starter_ids.add(pid)
                if nm:
                    starters.append(nm)
        info: Dict[str, Any] = {
            "formation": grp.get("formation"),
            "starter_count": len(starter_ids),
            "starters": starters[:11],
        }
        ref_xi = recent_home_xi if side == "home" else recent_away_xi
        if len(starter_ids) == 11 and ref_xi and len(ref_xi) == 11:
            changes = len(starter_ids - ref_xi)
            info["rotation_changes"] = changes
            if changes >= 4:
                out["alerts"].append(f"{'主队' if side == 'home' else '客队'}首发轮换 {changes} 人")
        out[side] = info

    out["confirmed"] = (
        out["home"].get("starter_count") == 11 and out["away"].get("starter_count") == 11
    )

    # Extract listed injuries/suspensions if present
    inj_counts = {"home": 0, "away": 0}
    for grp in doc.get("injuries") or []:
        tid = str((grp.get("team") or {}).get("id") or "")
        side = "home" if tid == str(home_id) else ("away" if tid == str(away_id) else None)
        if not side:
            continue
        names = []
        for item in grp.get("injuries") or []:
            st = str(item.get("status") or "").lower()
            if any(k in st for k in ("out", "suspend", "doubt")):
                nm = ((item.get("athlete") or {}).get("shortName") or (item.get("athlete") or {}).get("displayName") or "")
                if nm:
                    names.append(nm)
        if names:
            inj_counts[side] = len(names)
            out[side]["out_players"] = names[:5]
    if inj_counts["home"] >= 3:
        out["alerts"].append(f"主队伤停 {inj_counts['home']} 人")
    if inj_counts["away"] >= 3:
        out["alerts"].append(f"客队伤停 {inj_counts['away']} 人")

    return out


def enrich_pre_kickoff_lineups(
    snapshot: Dict[str, Any],
    events_path: Path = Path("foundation/events.jsonl.gz"),
    window_minutes: int = 90,
) -> int:
    """Fetches official pre-match lineups & injuries for games kicking off within window_minutes."""
    now = _parse_iso(snapshot["asof"])
    targets = []
    for g in snapshot.get("games") or []:
        try:
            dt_min = (_parse_iso(g["kick"]) - now).total_seconds() / 60.0
        except Exception:
            continue
        if 0.0 < dt_min <= window_minutes:
            targets.append(g)
    if not targets:
        return 0

    recent_xi = load_recent_starters(events_path)

    def _fetch(g: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{g['league']}/summary?event={int(g['id'])}"
        try:
            req = urllib.request.Request(url, headers={**UA, "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(req, timeout=8) as r:
                raw = r.read()
                if raw[:2] == b"\x1f\x8b":
                    raw = gzip.decompress(raw)
                doc = json.loads(raw.decode("utf-8"))
            teams = g.get("teams") or [None, None]
            parsed = parse_summary_lineup(
                doc,
                g["home_id"],
                g["away_id"],
                recent_xi.get(teams[0]) if teams[0] else None,
                recent_xi.get(teams[1]) if len(teams) > 1 and teams[1] else None,
            )
            return g["id"], parsed
        except Exception:
            return g["id"], None

    checked = 0
    with ThreadPoolExecutor(3) as pool:
        results = dict(pool.map(_fetch, targets))
    for g in targets:
        info = results.get(g["id"])
        if info and (info.get("confirmed") or info.get("alerts") or info["home"].get("out_players") or info["away"].get("out_players")):
            g["lineup"] = info
            checked += 1
    if checked:
        print(f"Lineups enriched for {checked}/{len(targets)} imminent games", flush=True)
    return checked


def archive_old_logs(root: Path = Path("monitor"), keep_plain_days: int = 7) -> int:
    """Compresses daily .jsonl tick/history logs older than keep_plain_days into .jsonl.gz."""
    cutoff_day = (datetime.now(timezone.utc) - timedelta(days=keep_plain_days)).date().isoformat()
    compressed = 0
    for sub in ("history", "multibook_series"):
        d = root / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.jsonl")):
            if p.stem < cutoff_day:
                gz_path = p.with_suffix(".jsonl.gz")
                if not gz_path.exists():
                    gz_path.write_bytes(gzip.compress(p.read_bytes(), compresslevel=6, mtime=0))
                p.unlink()
                compressed += 1
    return compressed
