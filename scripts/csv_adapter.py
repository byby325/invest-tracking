#!/usr/bin/env python3
"""Reference adapter: turn a CSV export into the JSON that invest.py reads.

  csv_adapter.py trades FILE.csv [--since YYYY-MM-DD]   -> {"trades": [...]}
  csv_adapter.py holdings FILE.csv                      -> {"holdings": [...]}

Use it as `trades_cmd` / `holdings_cmd` in config.json, or copy it as the starting point for
a broker-specific script. Standard library only; it reads the file and writes nothing.

trades columns:   date, symbol, action (buy/sell), quantity, price   required
                  id, name, market                                    optional
holdings columns: symbol, quantity                                    required
                  name, market, cost, price                           optional

A trade without an `id` gets one built from its fields, so the same row keeps the same id
across runs and is never journaled twice.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

TRADE_REQUIRED = ("date", "symbol", "action", "quantity", "price")
HOLDING_REQUIRED = ("symbol", "quantity")
NUMERIC = ("quantity", "price", "cost")


def read_rows(path: Path, required: tuple[str, ...]) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = [c.strip().lower() for c in (reader.fieldnames or [])]
        missing = [c for c in required if c not in cols]
        if missing:
            raise SystemExit(f"{path}: missing column(s) {', '.join(missing)}; found {', '.join(cols) or 'none'}")
        rows = []
        for n, raw in enumerate(reader, 2):
            row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
            if not any(row.values()):
                continue
            for key in NUMERIC:
                if row.get(key):
                    try:
                        row[key] = float(row[key].replace(",", ""))
                    except ValueError:
                        raise SystemExit(f"{path}:{n}: {key} is not a number: {row[key]!r}")
            rows.append({k: v for k, v in row.items() if v != ""})
        return rows


def trade_id(row: dict) -> str:
    key = "|".join(str(row.get(k, "")) for k in TRADE_REQUIRED)
    return "csv-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("what", choices=["trades", "holdings"])
    ap.add_argument("file")
    ap.add_argument("--since", default="0000-00-00")
    args = ap.parse_args(argv)
    path = Path(args.file).expanduser()
    if not path.exists():
        raise SystemExit(f"{path} not found")
    if args.what == "trades":
        rows = read_rows(path, TRADE_REQUIRED)
        for r in rows:
            r["action"] = r["action"].lower()
            r.setdefault("id", trade_id(r))
        out = {"trades": [r for r in rows if r["date"] >= args.since]}
    else:
        out = {"holdings": read_rows(path, HOLDING_REQUIRED)}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
