from __future__ import annotations

import argparse
from datetime import datetime

from app.db import get_conn
from app.tools.odds import find_player_props, list_events


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--players", required=True, help="Comma-separated full names")
    parser.add_argument("--stat", default="points", choices=["points", "rebounds", "assists"])
    parser.add_argument("--event-limit", type=int, default=30)
    args = parser.parse_args()

    players = [p.strip() for p in args.players.split(",") if p.strip()]
    events = list_events(status="pending", limit=args.event_limit)
    retrieved_at = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")

    with get_conn() as conn:
        cur = conn.cursor()
        for player in players:
            props = find_player_props(player, args.stat, events)
            for line in props.get("lines", []):
                cur.execute(
                    """
                    INSERT INTO odds_props
                    (player, stat, book, line, over, under, event_id, event_date, retrieved_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        player,
                        args.stat,
                        line.get("book"),
                        line.get("line"),
                        line.get("over"),
                        line.get("under"),
                        line.get("event_id"),
                        line.get("event_date"),
                        retrieved_at,
                    ),
                )
        conn.commit()


if __name__ == "__main__":
    main()
