#!/usr/bin/env python3
"""Create a synthetic session-store database for trying the dashboard.

The data is random but shaped like the real Copilot CLI store (same tables and
columns that build_dashboard.py reads). No real usage is involved.

Usage:
    python3 make_sample_db.py [--out sample-session-store.db] [--seed 7]
"""
import argparse
import random
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

WORKSPACES = [
    "/Users/alex/projects/payments-api",
    "/Users/alex/projects/mobile-app",
    "/Users/alex/projects/docs-site",
    "/Users/alex/work/data-pipeline",
    "/Users/alex/projects/sandbox",
]
MODELS = ["claude-sonnet-5.5", "claude-haiku-5.5", "gpt-6-sol"]

SCHEMA = """
CREATE TABLE sessions (id TEXT PRIMARY KEY, cwd TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE assistant_usage_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE,
    session_id TEXT, model TEXT,
    input_tokens INTEGER, output_tokens INTEGER,
    cache_read_tokens INTEGER, cache_write_tokens INTEGER, reasoning_tokens INTEGER,
    total_nano_aiu INTEGER, duration_ms INTEGER, initiator TEXT, created_at TEXT
);
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default="sample-session-store.db")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.out)
    if out.exists():
        out.unlink()
    con = sqlite3.connect(out)
    con.executescript(SCHEMA)

    now = datetime.now(timezone.utc).replace(microsecond=0)
    for n in range(24):
        sid = f"{rng.getrandbits(32):08x}-sample-{n:02d}"
        cwd = rng.choice(WORKSPACES)
        start = now - timedelta(days=rng.randint(0, 29), hours=rng.randint(0, 20), minutes=rng.randint(0, 59))
        con.execute("INSERT INTO sessions VALUES (?, ?, ?, ?)",
                    (sid, cwd, start.isoformat().replace("+00:00", "Z"), start.isoformat().replace("+00:00", "Z")))
        model = rng.choice(MODELS)
        t = start
        for _ in range(rng.randint(3, 40)):
            t += timedelta(seconds=rng.randint(20, 240))
            inp = rng.randint(40_000, 160_000)
            out_tok = rng.randint(200, 2_500)
            cache = int(inp * rng.uniform(0.6, 0.95))
            aiu = int(inp * rng.uniform(0.6, 1.2) * 4e4)  # nano AIU (1e9 per credit), roughly 2-6 credits per call
            con.execute(
                "INSERT INTO assistant_usage_events (event_id, session_id, model, input_tokens, output_tokens, "
                "cache_read_tokens, cache_write_tokens, reasoning_tokens, total_nano_aiu, duration_ms, "
                "initiator, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(uuid.uuid4()), sid, model, inp, out_tok, cache, rng.randint(0, 2_000), rng.randint(0, 500), aiu,
                 rng.randint(1_000, 30_000), rng.choice(["user", "agent", "agent"]),
                 t.isoformat().replace("+00:00", "Z")),
            )
    con.commit()
    con.close()
    print(f"Wrote {out} with 24 synthetic sessions")


if __name__ == "__main__":
    main()
