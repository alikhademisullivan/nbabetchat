from __future__ import annotations

import json
from typing import Any, Dict, List

import time

import requests

from app.config import GROQ_API_KEY, GROQ_BASE_URL, GROQ_MODEL


def _chat(messages: List[Dict[str, str]], temperature: float = 0.2) -> str:
    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "temperature": temperature,
        "stream": False,
    }
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json",
    }
    url = f"{GROQ_BASE_URL}/chat/completions"

    last_exc: Exception | None = None
    for attempt in range(4):
        resp = requests.post(url, json=payload, headers=headers, timeout=120)
        if resp.status_code != 429:
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

        retry_after = resp.headers.get("Retry-After")
        wait_s = int(retry_after) if retry_after and retry_after.isdigit() else 5 * (attempt + 1)
        time.sleep(wait_s)
        last_exc = requests.HTTPError(f"429 Too Many Requests: waited {wait_s}s")

    if last_exc:
        raise last_exc
    raise RuntimeError("OpenAI request failed after retries")


def extract_query_params(user_question: str) -> Dict[str, Any]:
    system = (
        "You extract structured params for NBA props questions. "
        "Return ONLY valid JSON with keys: player, stat, last_n. "
        "stat must be one of: points, rebounds, assists. "
        "last_n is an integer if user asks for last N games, else 10 by default."
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_question},
    ]
    raw = _chat(messages, temperature=0.0)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"player": None, "stat": "points", "last_n": 10}


def extract_intent(user_question: str) -> Dict[str, Any]:
    system = (
        "Extract user intent for NBA prop analysis. Return ONLY valid JSON with keys:\n"
        "player (string or null), team (string or null), matchup_teams (array of 2 strings or empty),\n"
        "opponent (string or null), stat (string), last_n (int or null), hit_rate (float 0-1 or null),\n"
        "line (float or null), when (string: 'today','tomorrow', or MM/DD/YYYY or null),\n"
        "query_type (one of: player, team, matchup).\n"
        "Rules:\n"
        "- If the query asks for best bets for a matchup (two teams), set query_type=matchup and player=null.\n"
        "- Do NOT treat words like 'best', 'player', or 'bet' as a player name.\n"
        "- If a team name is mentioned without a specific player, set query_type=team and player=null.\n"
        "- Only set player when an actual player name is clearly referenced.\n"
        "Do not include extra keys."
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_question},
    ]
    raw = _chat(messages, temperature=0.0)
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass
    return {
        "player": None,
        "team": None,
        "matchup_teams": [],
        "opponent": None,
        "stat": "points",
        "last_n": None,
        "hit_rate": None,
        "line": None,
        "when": None,
        "query_type": "player",
    }


def draft_answer(user_question: str, context: Dict[str, Any]) -> str:
    system = (
        "You are an NBA betting analysis assistant. "
        "Use ONLY the provided data. "
        "Write a clear, helpful response with analysis and suggestions. "
        "Be more descriptive than a single line. "
        "Use a ChatGPT-style structure with short labeled sections, but you may omit "
        "sections that don't apply. "
        "Preferred flow:\n"
        "1) **Summary**: 1-2 sentences answering the question.\n"
        "2) **Key Stats**: last N averages and any notable range/consistency.\n"
        "3) **Line & Hit Rate**: suggested line or hit-rate math; compare to any available book line.\n"
        "4) **Opponent Context**: next game info and/or vs-opponent results if provided.\n"
        "5) **Why/Notes**: brief reasoning + limitations (missing lines, sample size, freshness).\n"
        "Keep it concise but informative (6-10 sentences). "
        "Never invent data that isn't in the context."
    )
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"Question: {user_question}\n\nData: {json.dumps(context)}"},
    ]
    return _chat(messages, temperature=0.3)
