#!/usr/bin/env python3
"""Build a study library (data/library/<name>.db) from Open Hand History data.

    python tools/build_library.py SOURCE OUT.db

SOURCE is either a database holding OHH documents in `hands.ohh_data` (such as the
Pluribus.db shipped with NablaPoker) or a text file with one OHH JSON document per
blank-line separated block (the .ohh format).
"""
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpoker.history import HANDS_SCHEMA, save_hand  # noqa: E402


def read_source(path: Path):
    if path.suffix == ".db":
        src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        for (data,) in src.execute("SELECT ohh_data FROM hands ORDER BY id"):
            yield json.loads(data)
    else:
        for block in path.read_text().split("\n\n"):
            if block.strip():
                yield json.loads(block)


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    source, out = Path(sys.argv[1]), Path(sys.argv[2])
    if out.exists():
        sys.exit(f"{out} already exists")
    out.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(out)
    conn.executescript(HANDS_SCHEMA)
    count = skipped = 0
    with conn:
        for ohh in read_source(source):
            if "Anonymous" in ohh["ohh"].get("flags", []):
                skipped += 1
                continue
            save_hand(conn, ohh)
            count += 1
    conn.execute("VACUUM")
    print(f"{count} hands written to {out} ({skipped} anonymous hands skipped)")


if __name__ == "__main__":
    main()
