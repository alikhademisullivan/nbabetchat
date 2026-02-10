from __future__ import annotations

import json
import os
from typing import Dict


_DEFAULT = {
    "steph": "stephen curry",
    "kd": "kevin durant",
    "ant": "anthony edwards",
    "dame": "damian lillard",
    "pg": "paul george",
    "cp3": "chris paul",
    "kyrie": "kyrie irving",
}


def load_nicknames() -> Dict[str, str]:
    path = os.path.join(os.path.dirname(__file__), "..", "..", "data", "nicknames.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {k.lower(): v.lower() for k, v in data.items()}
        except Exception:
            pass
    return _DEFAULT.copy()
