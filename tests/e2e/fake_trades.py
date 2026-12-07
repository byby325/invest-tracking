#!/usr/bin/env python3
"""Stand-in for trades_cmd: prints the trades in $FAKE_TRADES (a JSON file), filtered by --since."""
import json
import os
import sys

since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else "0000-00-00"
trades = json.load(open(os.environ["FAKE_TRADES"], encoding="utf-8"))
print(json.dumps({"trades": [t for t in trades if t["date"] >= since]}))
