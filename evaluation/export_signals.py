"""Signals as JSON, for evaluation/freeze.py. Read only. Runs inside the
service container, which does not hold this folder, hence through stdin and
with the standard library alone:

  docker compose -f service/docker-compose.yml exec -T app python3 - < evaluation/export_signals.py > signals.json
"""

import json
import sqlite3
import sys

PLAIN = ["id", "symbol", "direction", "entry", "stop_loss", "method", "htf", "ltf", "created_at", "zone_type", "invalidation_level",
         "status", "net_r", "outcome_rr", "mfe_r", "close_reason"]
AS_JSON = ["take_profits", "management"]


def export(path: str) -> list[dict]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = db.execute(f"SELECT {', '.join(PLAIN + AS_JSON)} FROM signals ORDER BY id").fetchall()
    finally:
        db.close()
    signals = [dict(zip(PLAIN + AS_JSON, row)) for row in rows]
    for signal in signals:
        for name in AS_JSON:
            signal[name] = json.loads(signal[name]) if signal[name] else None
    return signals


if __name__ == "__main__":
    json.dump(export("/app/data/signals.db"), sys.stdout, ensure_ascii=False)
