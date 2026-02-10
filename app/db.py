from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager


DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "nba.db")


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS nba_player_games (
                player TEXT NOT NULL,
                game_date TEXT NOT NULL,
                matchup TEXT NOT NULL,
                points INTEGER,
                rebounds INTEGER,
                assists INTEGER,
                minutes REAL,
                retrieved_at TEXT NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS odds_props (
                player TEXT NOT NULL,
                stat TEXT NOT NULL,
                book TEXT NOT NULL,
                line REAL,
                over REAL,
                under REAL,
                event_id INTEGER,
                event_date TEXT,
                retrieved_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


@contextmanager
def get_conn():
    init_db()
    conn = sqlite3.connect(DB_PATH)
    try:
        yield conn
    finally:
        conn.close()
