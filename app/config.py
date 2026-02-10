from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()


def _env(key: str, default: str | None = None) -> str:
    value = os.getenv(key, default)
    if value is None:
        raise RuntimeError(f"Missing required env var: {key}")
    return value


ODDS_API_KEY = _env("ODDS_API_KEY")
ODDS_API_BASE_URL = os.getenv("ODDS_API_BASE_URL", "https://api.odds-api.io")
ODDS_API_SPORT = os.getenv("ODDS_API_SPORT", "nba")
ODDS_API_LEAGUE = os.getenv("ODDS_API_LEAGUE", "").strip()
ODDS_API_BOOKMAKERS = [
    b.strip() for b in os.getenv("ODDS_API_BOOKMAKERS", "FanDuel,Bet365").split(",") if b.strip()
]
ODDS_API_EVENT_LIMIT = int(os.getenv("ODDS_API_EVENT_LIMIT", "5"))

GROQ_API_KEY = _env("GROQ_API_KEY")
GROQ_BASE_URL = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
