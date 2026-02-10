from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

import pandas as pd
from nba_api.stats.endpoints import playergamelog
import math
from difflib import get_close_matches

from nba_api.stats.endpoints import commonteamroster, scoreboardv2
from requests.exceptions import ReadTimeout, Timeout
from urllib3.exceptions import ReadTimeoutError
from nba_api.stats.static import players, teams
from app.tools.nicknames import load_nicknames


def _norm(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum() or c.isspace()).strip()


_ALL_PLAYERS = players.get_players()
_ALL_NAMES = [(p["full_name"], _norm(p["full_name"])) for p in _ALL_PLAYERS]
_LAST_NAME_INDEX = {}
for full, norm_name in _ALL_NAMES:
    last = norm_name.split()[-1] if norm_name else ""
    if last:
        _LAST_NAME_INDEX.setdefault(last, []).append(full)

_TEAM_ABBR = {t["full_name"].lower(): t["abbreviation"] for t in teams.get_teams()}
_TEAM_ABBR.update({t["nickname"].lower(): t["abbreviation"] for t in teams.get_teams()})
_TEAM_ABBR.update({t["city"].lower(): t["abbreviation"] for t in teams.get_teams()})
_TEAM_ID = {t["abbreviation"]: t["id"] for t in teams.get_teams()}


def resolve_team_abbr(text: str) -> str | None:
    if not text:
        return None
    norm = _norm(text)
    # Direct match on full name / nickname / city
    for name, abbr in _TEAM_ABBR.items():
        if name in norm:
            return abbr
    # Try last token as team nickname
    parts = norm.split()
    if parts:
        return _TEAM_ABBR.get(parts[-1])
    return None


def resolve_team_id(text: str) -> int | None:
    if not text:
        return None
    # Accept abbreviation directly
    if text.upper() in _TEAM_ID:
        return _TEAM_ID.get(text.upper())
    abbr = resolve_team_abbr(text)
    if abbr:
        return _TEAM_ID.get(abbr)
    return None


def team_roster(team_id: int) -> list[dict]:
    if not team_id:
        return []
    roster = commonteamroster.CommonTeamRoster(team_id=team_id).get_data_frames()[0]
    players_list = []
    for _, row in roster.iterrows():
        players_list.append(
            {
                "player_id": int(row["PLAYER_ID"]),
                "player": row["PLAYER"],
                "position": row.get("POSITION"),
            }
        )
    return players_list


def resolve_player_name(text: str) -> str | None:
    if not text:
        return None
    norm_text = _norm(text)
    best_match = None
    best_len = 0
    for full, norm_name in _ALL_NAMES:
        if norm_name and norm_name in norm_text and len(norm_name) > best_len:
            best_match = full
            best_len = len(norm_name)
    if best_match:
        return best_match

    # Nickname expansion
    nicknames = load_nicknames()
    for nick, full in nicknames.items():
        if nick in norm_text:
            return full.title()

    # Fallback: last name only if unique
    parts = norm_text.split()
    for part in parts[::-1]:
        candidates = _LAST_NAME_INDEX.get(part, [])
        if len(candidates) == 1:
            return candidates[0]
    return None


def suggest_players(text: str, k: int = 3) -> list[str]:
    if not text:
        return []
    norm_text = _norm(text)
    names = [n for _, n in _ALL_NAMES]
    close = get_close_matches(norm_text, names, n=k, cutoff=0.65)
    suggestions = []
    for c in close:
        for full, norm_name in _ALL_NAMES:
            if norm_name == c:
                suggestions.append(full)
                break
    return suggestions


def _find_player_id(full_name: str) -> int | None:
    if not full_name:
        return None

    name = _norm(full_name)

    # Try direct lookup
    matches = players.find_players_by_full_name(name)
    if matches:
        for m in matches:
            if _norm(m["full_name"]) == name:
                return m["id"]
        return matches[0]["id"]

    # Try last-name search
    parts = name.split()
    if parts:
        last = parts[-1]
        last_matches = players.find_players_by_last_name(last)
        if last_matches:
            # If first name also given, try to match it
            if len(parts) > 1:
                first = parts[0]
                for m in last_matches:
                    if _norm(m["full_name"]).startswith(first + " "):
                        return m["id"]
            return last_matches[0]["id"]

    # Fallback: fuzzy match against full player list
    names = [p["full_name"] for p in _ALL_PLAYERS]
    close = get_close_matches(name, [n.lower() for n in names], n=1, cutoff=0.78)
    if close:
        target = close[0]
        for p in _ALL_PLAYERS:
            if p["full_name"].lower() == target:
                return p["id"]
    return None


def last_n_games(full_name: str, last_n: int = 10, opponent_abbr: str | None = None) -> Dict[str, Any]:
    player_id = _find_player_id(full_name)
    if player_id is None:
        return {"error": f"Player not found: {full_name}"}

    try:
        log = playergamelog.PlayerGameLog(player_id=player_id).get_data_frames()[0]
    except (ReadTimeout, Timeout, ReadTimeoutError):
        return {"error": f"Timeout fetching games for: {full_name}"}
    if log.empty:
        return {"error": f"No games found for: {full_name}"}
    log["GAME_DATE"] = pd.to_datetime(log["GAME_DATE"])
    log = log.sort_values("GAME_DATE", ascending=False).head(last_n)
    if opponent_abbr:
        log = log[log["MATCHUP"].str.contains(opponent_abbr, case=False, na=False)]
        log = log.head(last_n)

    def _avg(col: str) -> float:
        if col not in log:
            return 0.0
        val = float(log[col].mean())
        return 0.0 if math.isnan(val) else val

    games = []
    for _, row in log.iterrows():
        pts = int(row["PTS"])
        reb = int(row["REB"])
        ast = int(row["AST"])
        stl = int(row.get("STL", 0))
        blk = int(row.get("BLK", 0))
        tov = int(row.get("TOV", 0))
        threes = int(row.get("FG3M", 0))
        games.append(
            {
                "date": row["GAME_DATE"].strftime("%Y-%m-%d"),
                "matchup": row["MATCHUP"],
                "points": pts,
                "rebounds": reb,
                "assists": ast,
                "steals": stl,
                "blocks": blk,
                "turnovers": tov,
                "three_pointers": threes,
                "pra": pts + reb + ast,
                "pr": pts + reb,
                "pa": pts + ast,
                "ra": reb + ast,
                "minutes": float(row["MIN"]),
            }
        )

    team_id = int(log.iloc[0]["TEAM_ID"]) if "TEAM_ID" in log.columns else None
    team_abbr = log.iloc[0]["TEAM_ABBREVIATION"] if "TEAM_ABBREVIATION" in log.columns else None

    return {
        "player": full_name,
        "last_n": last_n,
        "opponent_abbr": opponent_abbr,
        "retrieved_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "averages": {
            "points": _avg("PTS"),
            "rebounds": _avg("REB"),
            "assists": _avg("AST"),
            "steals": _avg("STL"),
            "blocks": _avg("BLK"),
            "turnovers": _avg("TOV"),
            "three_pointers": _avg("FG3M"),
            "minutes": _avg("MIN"),
        },
        "games": games,
        "team_id": team_id,
        "team_abbr": team_abbr,
    }


def next_game_for_team(team_id: int, days_ahead: int = 7) -> Dict[str, Any] | None:
    if not team_id:
        return None
    today = datetime.utcnow().date()
    for offset in range(days_ahead + 1):
        day = today + pd.Timedelta(days=offset)
        game_date = day.strftime("%m/%d/%Y")
        sb = scoreboardv2.ScoreboardV2(game_date=game_date).get_data_frames()
        if not sb:
            continue
        game_header = sb[0]
        line_score = sb[1] if len(sb) > 1 else pd.DataFrame()
        if game_header.empty:
            continue
        for _, row in game_header.iterrows():
            if int(row["HOME_TEAM_ID"]) == team_id or int(row["VISITOR_TEAM_ID"]) == team_id:
                game_id = row["GAME_ID"]
                home_abbr = None
                away_abbr = None
                if not line_score.empty:
                    home = line_score[(line_score["GAME_ID"] == game_id) & (line_score["TEAM_ID"] == row["HOME_TEAM_ID"])]
                    away = line_score[(line_score["GAME_ID"] == game_id) & (line_score["TEAM_ID"] == row["VISITOR_TEAM_ID"])]
                    if not home.empty:
                        home_abbr = home.iloc[0]["TEAM_ABBREVIATION"]
                    if not away.empty:
                        away_abbr = away.iloc[0]["TEAM_ABBREVIATION"]
                return {
                    "date": game_date,
                    "game_id": game_id,
                    "home_team_id": int(row["HOME_TEAM_ID"]),
                    "away_team_id": int(row["VISITOR_TEAM_ID"]),
                    "home_abbr": home_abbr,
                    "away_abbr": away_abbr,
                }
    return None


def game_for_teams(team_a_abbr: str, team_b_abbr: str, game_date: str) -> Dict[str, Any] | None:
    # game_date in MM/DD/YYYY
    sb = scoreboardv2.ScoreboardV2(game_date=game_date).get_data_frames()
    if not sb:
        return None
    game_header = sb[0]
    line_score = sb[1] if len(sb) > 1 else pd.DataFrame()
    if game_header.empty:
        return None
    for _, row in game_header.iterrows():
        game_id = row["GAME_ID"]
        if line_score.empty:
            continue
        home = line_score[(line_score["GAME_ID"] == game_id) & (line_score["TEAM_ID"] == row["HOME_TEAM_ID"])]
        away = line_score[(line_score["GAME_ID"] == game_id) & (line_score["TEAM_ID"] == row["VISITOR_TEAM_ID"])]
        if home.empty or away.empty:
            continue
        home_abbr = home.iloc[0]["TEAM_ABBREVIATION"]
        away_abbr = away.iloc[0]["TEAM_ABBREVIATION"]
        if {home_abbr, away_abbr} == {team_a_abbr, team_b_abbr}:
            return {
                "date": game_date,
                "game_id": game_id,
                "home_abbr": home_abbr,
                "away_abbr": away_abbr,
                "home_team_id": int(row["HOME_TEAM_ID"]),
                "away_team_id": int(row["VISITOR_TEAM_ID"]),
            }
    return None
