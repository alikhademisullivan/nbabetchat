from __future__ import annotations

from typing import Any, Dict

import re

from app.llm import draft_answer, extract_intent
from datetime import datetime, timedelta
from difflib import get_close_matches

from app.tools.nba import (
    game_for_teams,
    last_n_games,
    next_game_for_team,
    resolve_player_name,
    resolve_team_abbr,
    resolve_team_id,
    suggest_players,
    team_roster,
)
from app.config import ODDS_API_EVENT_LIMIT
from app.tools.odds import best_line_near_average, find_player_props, list_events


def _parse_query_rule(user_question: str) -> Dict[str, Any]:
    text = user_question.lower()
    tokens = text.split()
    for i, t in enumerate(tokens):
        if get_close_matches(t, ["tomorrow"], n=1, cutoff=0.8):
            tokens[i] = "tomorrow"
    text = " ".join(tokens)

    stat = "points"
    if re.search(r"\bpra\b", text) or "points rebounds assists" in text:
        stat = "pra"
    elif re.search(r"\bpr\b", text) or "points rebounds" in text:
        stat = "pr"
    elif re.search(r"\bpa\b", text) or "points assists" in text:
        stat = "pa"
    elif re.search(r"\bra\b", text) or "rebounds assists" in text:
        stat = "ra"
    elif re.search(r"\b(3pt|3pm)\b", text) or "threes" in text:
        stat = "three_pointers"
    elif "block" in text:
        stat = "blocks"
    elif "steal" in text:
        stat = "steals"
    elif "turnover" in text:
        stat = "turnovers"
    elif "rebound" in text:
        stat = "rebounds"
    elif "assist" in text:
        stat = "assists"
    elif "point" in text:
        stat = "points"

    last_n = 10
    if "today" in text:
        last_n = 1
    m = re.search(r"last\s+(\d+)", text)
    if m:
        last_n = int(m.group(1))
    else:
        m = re.search(r"(\d+)\s+games?", text)
        if m:
            last_n = int(m.group(1))

    # Remove common keywords to isolate name
    scrub = re.sub(
        r"(best|bet|bets|line|to|for|hit|rate|percent|%|last\s+\d+|today|\d+\s+games?|points?|rebounds?|assists?|pra|pr|pa|ra|threes?|3pt|3pm|blocks?|steals?|turnovers?|in|high)",
        " ",
        text,
    )
    name = " ".join(w for w in scrub.split() if w.isalpha())
    player = name.strip() if name.strip() else None

    opponent = None
    vs_match = re.search(r"(vs|versus|against)\s+([a-z\s]+)", text)
    if vs_match:
        opponent = vs_match.group(2).strip()

    target_line = None
    m = re.search(r"line\s+(\d+(\.\d+)?)", text)
    if m:
        target_line = float(m.group(1))

    team = None
    team_abbr = resolve_team_abbr(text)
    if team_abbr:
        team = team_abbr

    # Matchup parsing (e.g., "rockets okc", "rockets vs okc")
    matchup = None
    teams = []
    for name in text.split():
        abbr = resolve_team_abbr(name)
        if abbr and abbr not in teams:
            teams.append(abbr)
    if len(teams) >= 2:
        matchup = teams[:2]

    when = None
    if "tomorrow" in text or "tommarow" in text:
        when = (datetime.utcnow() + timedelta(days=1)).strftime("%m/%d/%Y")
    elif "today" in text:
        when = datetime.utcnow().strftime("%m/%d/%Y")

    return {
        "player": player,
        "stat": stat,
        "last_n": last_n,
        "opponent": opponent,
        "target_line": target_line,
        "team": team,
        "matchup": matchup,
        "when": when,
    }


def _parse_query_llm(user_question: str) -> Dict[str, Any]:
    data = extract_intent(user_question)
    return {
        "player": data.get("player"),
        "stat": data.get("stat") or "points",
        "last_n": data.get("last_n"),
        "hit_rate": data.get("hit_rate"),
        "target_line": data.get("line"),
        "team": data.get("team"),
        "matchup": data.get("matchup_teams") or [],
        "when": data.get("when"),
        "query_type": data.get("query_type"),
        "opponent": data.get("opponent"),
    }


def _parse_hit_rate(text: str) -> float | None:
    m = re.search(r"(\d+)\s*%", text)
    if m:
        return float(m.group(1)) / 100.0
    m = re.search(r"(\d+)\s*percent", text)
    if m:
        return float(m.group(1)) / 100.0
    m = re.search(r"hit\s*rate\s*(\d+)", text)
    if m:
        return float(m.group(1)) / 100.0
    return None


def _suggest_line_for_hit_rate(points: list[int], hit_rate: float) -> float | None:
    if not points:
        return None
    hit_rate = max(0.0, min(1.0, hit_rate))
    points_sorted = sorted(points)
    n = len(points_sorted)
    # For an "over" hit rate, choose the value at the (1-hit_rate) quantile
    idx = int((1.0 - hit_rate) * n)
    idx = max(0, min(n - 1, idx))
    return float(points_sorted[idx])


def _median(values: list[int]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return float(s[mid])
    return float((s[mid - 1] + s[mid]) / 2)


def _best_line_by_hit_rate(lines: list[dict], points: list[int], target: float) -> dict | None:
    if not lines or not points:
        return None
    best = None
    best_diff = 1.0
    for line in lines:
        line_val = line.get("line")
        if line_val is None:
            continue
        hits = sum(1 for p in points if p >= line_val)
        rate = hits / max(1, len(points))
        diff = abs(rate - target)
        if diff < best_diff:
            best_diff = diff
            best = {**line, "hit_rate": rate}
    return best


def _minutes_adjustment(last_minutes: list[float], window_minutes: list[float]) -> float:
    if not last_minutes or not window_minutes:
        return 1.0
    avg_last = sum(last_minutes) / max(1, len(last_minutes))
    avg_window = sum(window_minutes) / max(1, len(window_minutes))
    if avg_window <= 0:
        return 1.0
    ratio = avg_last / avg_window
    # Clamp to avoid extreme swings
    return max(0.85, min(1.15, ratio))


def _format_structured_response(
    player: str,
    stat: str,
    last_n: int,
    avg: float,
    points_series: list[int],
    target_hit: float | None,
    hit_suggested: float | None,
    hit_suggested_adj: float | None,
    minutes_adj: float,
    best_line: dict | None,
    best_by_hit: dict | None,
    opponent_context: str | None,
    next_game: dict | None,
    opponent_abbr: str | None,
    note: str | None = None,
) -> str:
    lines = []
    summary = f"{player} last {last_n} games avg {stat}: {avg:.1f}."
    if target_hit and hit_suggested is not None:
        summary += f" Estimated line for ~{int(target_hit*100)}% hit rate: {hit_suggested:.1f}."
        if hit_suggested_adj is not None and abs(minutes_adj - 1.0) > 0.03:
            summary += f" Minutes-adjusted line: {hit_suggested_adj:.1f}."
    lines.append("Summary")
    lines.append(summary)

    if points_series:
        lo = min(points_series)
        hi = max(points_series)
        lines.append("")
        lines.append("Key Stats")
        lines.append(f"Avg {stat}: {avg:.1f} | Range: {lo}-{hi} | Sample: {len(points_series)} games")

    lines.append("")
    lines.append("Line & Hit Rate")
    if best_line:
        lines.append(
            f"Best book line near avg: {best_line['book']} {best_line['line']} (O:{best_line.get('over')} U:{best_line.get('under')})"
        )
    else:
        lines.append("No book line found for this stat.")
    if target_hit and hit_suggested is not None:
        lines.append(f"Suggested line for ~{int(target_hit*100)}% hit rate: {hit_suggested:.1f}")
        if hit_suggested_adj is not None and abs(minutes_adj - 1.0) > 0.03:
            lines.append(f"Minutes-adjusted line: {hit_suggested_adj:.1f} (adj x{minutes_adj:.2f})")
    if best_by_hit:
        lines.append(
            f"Closest book line to target hit rate: {best_by_hit['book']} {best_by_hit['line']} ({best_by_hit['hit_rate']*100:.0f}% hit rate)"
        )

    lines.append("")
    lines.append("Opponent Context")
    if opponent_abbr:
        lines.append(f"Filtered vs {opponent_abbr}.")
    if opponent_context:
        lines.append(f"Next game: {opponent_context}.")
    elif next_game:
        home = next_game.get("home_abbr") or next_game.get("home_team_id")
        away = next_game.get("away_abbr") or next_game.get("away_team_id")
        lines.append(f"Next game: {away} @ {home} on {next_game.get('date')}.")
    else:
        lines.append("Next game not found.")

    lines.append("")
    lines.append("Why/Notes")
    lines.append("Line suggestion is based on recent results. Injuries are not modeled.")
    if abs(minutes_adj - 1.0) > 0.03:
        lines.append("Minutes trend adjustment applied based on last 5 vs last N minutes.")
    if note:
        lines.append(note)

    return "\n".join(lines)


def answer_question(user_question: str) -> str:
    try:
        params = _parse_query_llm(user_question)
    except Exception:
        # Fallback only if LLM fails completely
        params = _parse_query_rule(user_question)

    player = params.get("player")
    stat = params.get("stat", "points")
    last_n = int(params.get("last_n") or 10)
    target_line = params.get("target_line")
    team = params.get("team")
    matchup = params.get("matchup") or []
    when = params.get("when")
    query_type = params.get("query_type")
    opponent = params.get("opponent")
    if opponent is None:
        try:
            opponent = _parse_query_rule(user_question).get("opponent")
        except Exception:
            opponent = None

    if isinstance(when, str):
        if when.lower() == "today":
            when = datetime.utcnow().strftime("%m/%d/%Y")
        elif when.lower() == "tomorrow":
            when = (datetime.utcnow() + timedelta(days=1)).strftime("%m/%d/%Y")

    text_lower = user_question.lower()
    team_from_text = resolve_team_abbr(user_question)
    if team_from_text:
        team = team_from_text

    # If this is a team-oriented query, skip player resolution
    team_query = bool(team) and (
        "best bet" in text_lower
        or "bets in" in text_lower
        or "next game" in text_lower
        or "team" in text_lower
    )
    if query_type == "team":
        team_query = True
    if team_query:
        player = None

    # Only resolve player name if LLM intent says this is a player query
    if not team_query and (query_type == "player"):
        if player:
            resolved = resolve_player_name(player)
            if resolved:
                player = resolved

    if not player and matchup and when:
        team_a, team_b = matchup[:2]
        game = game_for_teams(team_a, team_b, when)
        if not game:
            return f"No game found for {team_a} vs {team_b} on {when}."
        # Use both rosters
        roster_a = team_roster(game["home_team_id"])
        roster_b = team_roster(game["away_team_id"])
        roster = roster_a + roster_b
        target_hit = params.get("hit_rate") or _parse_hit_rate(user_question.lower())
        rows = []
        max_players = 10
        for r in roster[:max_players]:
            stats = last_n_games(r["player"], last_n=last_n)
            if "error" in stats:
                continue
            series = [g.get(stat, 0) for g in stats.get("games", [])]
            if not series:
                continue
            if target_hit:
                line = _suggest_line_for_hit_rate(series, target_hit)
                if line is None or line <= 0:
                    continue
                overall_rate = sum(1 for p in series if p >= line) / max(1, len(series))
            else:
                line = _median(series)
                if line is None or line <= 0:
                    continue
                overall_rate = sum(1 for p in series if p >= line) / max(1, len(series))
            avg = sum(series) / max(1, len(series))
            rows.append(
                {
                    "player": r["player"],
                    "line": line,
                    "overall_rate": overall_rate,
                    "avg": avg,
                    "n": len(series),
                }
            )
        if not rows:
            return "No player stats available for that matchup."
        rows.sort(key=lambda x: (x["overall_rate"], x["avg"]), reverse=True)
        top = rows[:5]
        output = []
        output.append(f"Top player points lines for {game['away_abbr']} @ {game['home_abbr']} on {when}")
        if target_hit:
            output.append(f"Target hit rate: {int(target_hit*100)}% | Last {last_n} games")
        else:
            output.append(f"Balanced line (median) | Last {last_n} games")
        output.append("")
        for r in top:
            output.append(
                f"- {r['player']}: line {r['line']:.1f} | avg {r['avg']:.1f} | "
                f"{r['overall_rate']*100:.0f}% hit (n={r['n']})"
            )
        return "\n".join(output)

    if not player and team:
        team_id = resolve_team_id(team)
        if not team_id:
            return "I couldn't identify the team."
        next_game = next_game_for_team(team_id)
        opp_abbr = None
        if next_game:
            opp_abbr = (
                next_game.get("home_abbr")
                if next_game.get("away_team_id") == team_id
                else next_game.get("away_abbr")
            )

        roster = team_roster(team_id)
        if not roster:
            return "Couldn't load team roster."

        target_hit = params.get("hit_rate") or _parse_hit_rate(user_question.lower())
        rows = []
        max_players = 8
        for r in roster[:max_players]:
            stats = last_n_games(r["player"], last_n=last_n)
            if "error" in stats:
                continue
            series = [g.get(stat, 0) for g in stats.get("games", [])]
            if not series:
                continue
            if target_hit:
                line = _suggest_line_for_hit_rate(series, target_hit)
                if line is None or line <= 0:
                    continue
            else:
                line = _median(series)
                if line is None or line <= 0:
                    continue
            vs_stats = (
                last_n_games(r["player"], last_n=last_n, opponent_abbr=opp_abbr)
                if opp_abbr
                else None
            )
            vs_series = [g.get(stat, 0) for g in vs_stats.get("games", [])] if vs_stats else []
            vs_rate = None
            if vs_series:
                vs_rate = sum(1 for p in vs_series if p >= line) / max(1, len(vs_series))
            overall_rate = sum(1 for p in series if p >= line) / max(1, len(series))
            avg = sum(series) / max(1, len(series))
            rows.append(
                {
                    "player": r["player"],
                    "line": line,
                    "overall_rate": overall_rate,
                    "vs_rate": vs_rate,
                    "avg": avg,
                    "n": len(series),
                    "vs_n": len(vs_series),
                }
            )

        if not rows:
            return "No player stats available for that team."

        rows.sort(
            key=lambda x: ((x["vs_rate"] or 0.0), x["overall_rate"]), reverse=True
        )
        top = rows[:5]
        opp_text = ""
        if next_game:
            home = next_game.get("home_abbr") or next_game.get("home_team_id")
            away = next_game.get("away_abbr") or next_game.get("away_team_id")
            opp_text = f" Next game: {away} @ {home} on {next_game.get('date')}."
        lines = []
        for r in top:
            vs_part = (
                f", vs opp {r['vs_rate']*100:.0f}% (n={r['vs_n']})"
                if r["vs_rate"] is not None
                else ""
            )
            lines.append(
                f"{r['player']}: line {r['line']:.1f} | avg {r['avg']:.1f} | "
                f"{r['overall_rate']*100:.0f}% hit (n={r['n']}){vs_part} | "
                f"Reason: line near {int(target_hit*100)}% hit rate over last {r['n']} games."
            )
        output = []
        output.append("Top team lines for target hit rate")
        if target_hit:
            output.append(f"Target hit rate: {int(target_hit*100)}% | Last {last_n} games")
        else:
            output.append(f"Balanced line (median) | Last {last_n} games")
        if next_game:
            output.append(f"Next game: {away} @ {home} on {next_game.get('date')}")
        output.append("")
        for line in lines:
            output.append(f"- {line}")
        return "\n".join(output)

    if not player:
        suggestions = suggest_players(user_question)
        if suggestions:
            return "I couldn't identify the player. Did you mean: " + ", ".join(suggestions) + "?"
        return "I couldn't identify the player. Ask with a full name, like 'Stephen Curry points last 10 games'."

    opponent_abbr = resolve_team_abbr(opponent) if opponent else None
    stats = last_n_games(player, last_n=last_n, opponent_abbr=opponent_abbr)
    if "error" in stats:
        if "Player not found" in stats["error"] or "No games found" in stats["error"]:
            suggestions = suggest_players(player)
            if suggestions:
                return stats["error"] + " Did you mean: " + ", ".join(suggestions) + "?"
        return stats["error"]

    next_game = next_game_for_team(stats.get("team_id"))

    try:
        events = list_events(status="pending", limit=ODDS_API_EVENT_LIMIT)
        props = find_player_props(player, stat, events, max_events=ODDS_API_EVENT_LIMIT)
    except Exception as exc:
        if "429" in str(exc):
            events = []
            props = {"player": player, "stat": stat, "retrieved_at": None, "lines": []}
        else:
            raise

    opponent_context = None
    if props.get("lines"):
        event_id = props["lines"][0].get("event_id")
        if event_id:
            for ev in events:
                if ev.get("id") == event_id:
                    home = ev.get("homeTeam") or ev.get("home") or ev.get("team1")
                    away = ev.get("awayTeam") or ev.get("away") or ev.get("team2")
                    if home and away:
                        opponent_context = f"{away} @ {home}"
                    break

    # Handle derived stats
    if stat in {"pra", "pr", "pa", "ra"}:
        avg = sum(g.get(stat, 0) for g in stats.get("games", [])) / max(1, len(stats.get("games", [])))
    else:
        avg = stats["averages"].get(stat, 0.0)
    lines = props.get("lines", [])
    best = best_line_near_average(lines, avg)
    target_hit = _parse_hit_rate(user_question.lower())
    points_series = [g.get(stat, 0) for g in stats.get("games", [])]
    minutes_series = [g.get("minutes", 0) for g in stats.get("games", [])]
    last5_minutes = minutes_series[:5] if minutes_series else []
    minutes_adj = _minutes_adjustment(last5_minutes, minutes_series)
    hit_suggested = _suggest_line_for_hit_rate(points_series, target_hit) if target_hit else None
    hit_suggested_adj = None
    if hit_suggested is not None:
        hit_suggested_adj = round(hit_suggested * minutes_adj, 1)
    best_by_hit = _best_line_by_hit_rate(lines, points_series, target_hit) if target_hit else None
    hit_rate_for_line = None
    if target_line is not None and points_series:
        hits = sum(1 for p in points_series if p >= target_line)
        hit_rate_for_line = hits / max(1, len(points_series))

    context: Dict[str, Any] = {
        "stats": stats,
        "props": props,
        "best_line": best,
        "opponent_context": opponent_context,
        "next_game": next_game,
        "hit_rate_target": target_hit,
        "suggested_line_for_hit_rate": hit_suggested,
        "best_line_by_hit_rate": best_by_hit,
        "target_line": target_line,
        "hit_rate_for_target_line": hit_rate_for_line,
        "minutes_adjustment": minutes_adj,
        "hit_suggested_adjusted": hit_suggested_adj,
    }
    try:
        return draft_answer(user_question, context)
    except Exception as exc:
        # Fallback if OpenAI is rate-limited
        if "429" in str(exc):
            return _format_structured_response(
                player=player,
                stat=stat,
                last_n=last_n,
                avg=avg,
                points_series=points_series,
                target_hit=target_hit,
                hit_suggested=hit_suggested,
                hit_suggested_adj=hit_suggested_adj,
                minutes_adj=minutes_adj,
                best_line=best,
                best_by_hit=best_by_hit,
                opponent_context=opponent_context,
                next_game=next_game,
                opponent_abbr=stats.get("opponent_abbr"),
                note="OpenAI rate-limited this request; showing a structured local summary.",
            )
        raise
