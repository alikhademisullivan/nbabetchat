from __future__ import annotations

from app.config import ODDS_API_BASE_URL, ODDS_API_KEY
import requests


def main() -> None:
    url = f"{ODDS_API_BASE_URL}/v3/sports"
    resp = requests.get(url, params={"apiKey": ODDS_API_KEY}, timeout=30)
    if not resp.ok:
        raise SystemExit(f"Error {resp.status_code}: {resp.text}")
    data = resp.json()
    items = data.get("data", data)
    for s in items:
        key = s.get("key") or s.get("slug") or s.get("id")
        title = s.get("title") or s.get("name")
        if key and title:
            print(f"{key} | {title}")
        else:
            print(s)


if __name__ == "__main__":
    main()
