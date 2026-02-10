from __future__ import annotations

import traceback

from app.agent import answer_question


def main() -> None:
    print("NBA Props Chat (local). Type 'exit' to quit.")
    while True:
        q = input("\n> ").strip()
        if q.lower() in {"exit", "quit"}:
            break
        if not q:
            continue
        try:
            print("\n" + answer_question(q))
        except Exception as exc:
            print(f"\nError: {exc}")
            traceback.print_exc()


if __name__ == "__main__":
    main()
