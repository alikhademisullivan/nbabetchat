from __future__ import annotations

import argparse
from datetime import datetime

from app.db import get_conn
from app.tools.nba import last_n_games


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--players", required=True, help="Comma-separated full names")
    parser.add_argument("--last-n", type=int, default=10)
    args = parser.parse_args()

    players = [p.strip() for p in args.players.split(",") if p.strip()]
    retrieved_at = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

    with get_conn() as conn:
        cur = conn.cursor()
        for player in players:
            stats = last_n_games(player, last_n=args.last_n)
            if "error" in stats:
                print(stats["error"])
                continue
            for g in stats["games"]:
                cur.execute(
                    """
                    INSERT INTO nba_player_games
                    (player, game_date, matchup, points, rebounds, assists, minutes, retrieved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        player,
                        g["date"],
                        g["matchup"],
                        g["points"],
                        g["rebounds"],
                        g["assists"],
                        g["minutes"],
                        retrieved_at,
                    ),
                )
        conn.commit()


if __name__ == "__main__":
    main()
