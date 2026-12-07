#!/usr/bin/env python3
"""Stand-in for yt-dlp in e2e tests: `-x --audio-format mp3 -o OUT.%(ext)s URL` writes OUT.mp3.
Records argv next to the output so tests can assert what was asked for."""
import json
import sys
from pathlib import Path

argv = sys.argv[1:]
out = Path(argv[argv.index("-o") + 1].replace("%(ext)s", "mp3"))
out.write_bytes(b"\x00" * 1_500_000)
out.with_name("ytdlp_args.json").write_text(json.dumps(argv), encoding="utf-8")
