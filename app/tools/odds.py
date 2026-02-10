from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

import requests

from app.config import (
    ODDS_API_BASE_URL,
    ODDS_API_BOOKMAKERS,
    ODDS_API_KEY,
    ODDS_API_LEAGUE,
    ODDS_API_SPORT,
)


def _request(path: str, params: Dict[str, Any]) -> requests.Response:
    params = {**params, "apiKey": ODDS_API_KEY}
    return requests.get(f"{ODDS_API_BASE_URL}/v3{path}", params=params, timeout=30)


def _safe_json(resp: requests.Response) -> Any:
    if not resp.content:
        raise RuntimeError(f"Odds API empty response ({resp.status_code})")
    try:
        return resp.json()
    except ValueError:
        raise RuntimeError(f"Odds API invalid JSON ({resp.status_code}): {resp.text[:200]}")


_BOOKMAKER_ALIASES = {
    "fanduel": "FanDuel",
    "bet365": "Bet365",
}


def _normalize_bookmakers(items: List[str]) -> List[str]:
    out: List[str] = []
    for b in items:
        key = b.strip()
        if not key:
            continue
        norm = _BOOKMAKER_ALIASES.get(key.lower(), key)
        out.append(norm)
    return out


def list_events(status: str | None = "pending", limit: int | None = 30) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []

    base = {"status": status, "limit": limit}
    base = {k: v for k, v in base.items() if v is not None}

    # Preferred: user-provided sport/league
    if ODDS_API_SPORT:
        params = {"sport": ODDS_API_SPORT, **base}
        if ODDS_API_LEAGUE:
            params["league"] = ODDS_API_LEAGUE
        candidates.append(params)
        # If league provided, also try without it
        if ODDS_API_LEAGUE:
            candidates.append({"sport": ODDS_API_SPORT, **base})

    # Common fallback for NBA
    candidates.append({"sport": "basketball", "league": "nba", **base})
    candidates.append({"sport": "nba", **base})

    last_error = None
    for params in candidates:
        resp = _request("/events", params)
        if resp.ok:
            data = _safe_json(resp)
            if isinstance(data, dict):
                return data.get("data", data)
            return data
        last_error = resp

    if last_error is not None:
        raise RuntimeError(
            f"Odds API error {last_error.status_code}: {last_error.text.strip()}"
        )
    return []


def event_odds(event_id: int, bookmakers: Optional[List[str]] = None) -> Dict[str, Any]:
    b = _normalize_bookmakers(bookmakers or ODDS_API_BOOKMAKERS)
    resp = _request("/odds", {"eventId": event_id, "bookmakers": ",".join(b)})
    if resp.status_code == 400:
        raise RuntimeError(f"Odds API error 400: {resp.text.strip()}")
    resp.raise_for_status()
    data = _safe_json(resp)
    if isinstance(data, dict):
        return data.get("data", data)
    return {"bookmakers": data}


def _normalize(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum() or c.isspace()).strip()


def find_player_props(
    player_name: str, stat: str, events: List[Dict[str, Any]], max_events: int | None = None
) -> Dict[str, Any]:
    stat = stat.lower()
    market_label = {
        "points": "Points",
        "rebounds": "Rebounds",
        "assists": "Assists",
    }.get(stat, "Points")

    needle = _normalize(player_name)
    lines: List[Dict[str, Any]] = []

    seen = 0
    for event in events:
        if max_events is not None and seen >= max_events:
            break
        event_id = event.get("id")
        if not event_id:
            continue
        seen += 1
        odds = event_odds(event_id)
        if isinstance(odds, list):
            bookmakers = {"_": odds}
        else:
            bookmakers = odds.get("bookmakers", {})
        for book, markets in bookmakers.items():
            for market in markets:
                name = market.get("name", "")
                if f"Player Props - {market_label}" not in name:
                    continue
                for o in market.get("odds", []):
                    label = o.get("label", "")
                    if _normalize(label) != needle:
                        continue
                    lines.append(
                        {
                            "book": book,
                            "market": name,
                            "line": o.get("hdp"),
                            "over": o.get("over"),
                            "under": o.get("under"),
                            "event_id": event_id,
                            "event_date": event.get("date"),
                        }
                    )

    return {
        "player": player_name,
        "stat": stat,
        "retrieved_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lines": lines,
    }


def best_line_near_average(lines: List[Dict[str, Any]], avg: float) -> Dict[str, Any] | None:
    if not lines:
        return None
    return sorted(lines, key=lambda x: abs((x.get("line") or 0) - avg))[0]
