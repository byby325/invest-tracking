#!/usr/bin/env python3
"""Stand-in for mlx_whisper (and the openai-whisper CLI) in e2e tests: writes a small Simplified-Chinese transcript
(like the real model does without a prompt) so the correction table gets exercised.

FAKE_WHISPER_MODE=loop writes a repetition loop instead, to prove QA catches it.
Records its argv to <output-dir>/whisper_args.json so tests can assert the flags.
"""
import json
import os
import sys
from pathlib import Path

argv = sys.argv[1:]
def opt(*names):
    for n in names:
        if n in argv:
            return argv[argv.index(n) + 1]

# mlx_whisper takes --output-dir/--output-name; the openai CLI takes --output_dir and names
# the files after the audio file.
out = Path(opt("--output-dir", "--output_dir")); name = opt("--output-name") or Path(argv[0]).stem
(out / "whisper_args.json").write_text(json.dumps(argv, ensure_ascii=False), encoding="utf-8")
if os.environ.get("FAKE_WHISPER_MODE") == "loop":
    lines = ["欢迎收听古爱,我是深梦宫"] + ["然后再来就是"] * 40
else:
    lines = ["欢迎收听古爱,我是深梦宫", "今天聊记忆体", "下周见"]
step = 20
srt = []
for i, line in enumerate(lines):
    a, b = i * step, i * step + step - 1
    srt.append(f"{i+1}\n00:{a//60:02d}:{a%60:02d},000 --> 00:{b//60:02d}:{b%60:02d},000\n{line}\n")
(out / f"{name}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
(out / f"{name}.srt").write_text("\n".join(srt), encoding="utf-8")
