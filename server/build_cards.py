#!/usr/bin/env python3
"""Write server/src/cards.json, the card table the club's rules use, from the
packs in ghostink/art/dead_air/packs. Run it after adding a pack, then deploy:

    python3 server/build_cards.py && (cd server && npx wrangler deploy)
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from ghostink.club import cards, engine  # noqa: E402


def main():
    reg = cards.Registry(dirs=[(cards.BUILTIN, True)])          # built-in packs only, never a user's drop-ins
    table = engine.table_from_registry(reg)
    out = HERE / "src" / "cards.json"
    out.write_text(json.dumps({str(k): table[k] for k in sorted(table)}, separators=(",", ":"), ensure_ascii=False)
                   + "\n", encoding="utf-8")
    print(f"{len(table)} cards from {len(reg.packs)} packs -> {out}")


if __name__ == "__main__":
    main()
