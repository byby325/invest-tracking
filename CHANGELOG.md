# Changelog

## 0.3.0 — 2026-12-07

First public release. Changes from the private 0.2.0:

- **No built-in sources.** Sources come from `config.json`; the Taiwan-market shows moved to an opt-in preset (`"presets": ["tw"]`, files in `presets/tw/`). Role `foundation` is optional.
- **What the tool learns stays with the user.** Lessons, mishearing fixes, whisper prompts and a principles override are read from `$INVEST_TRACKING_HOME`, on top of any preset; nothing is written into the plugin directory, so a plugin update no longer erases them.
- **Transcription is no longer Apple-only.** `whisper_flavor: "openai"` drives the openai-whisper CLI and tools with the same flags; `language` and `utc_offset_hours` are config (per source for language). `invest.py import` files a transcript made elsewhere with the same corrections and QA.
- **Scorecard:** resolved claims carry `evidence`; the scorecard reports `missing_evidence`.
- **Trade journal without custom code:** `scripts/csv_adapter.py` turns a CSV export into `trades_cmd` / `holdings_cmd` output.
- **Demo:** `examples/demo-home` holds fictional sources and calls, so the scorecard runs right after cloning.
- Ad detection for Telegram posts reads `ad_words` and `ad_link_hosts` from config (English and Chinese defaults).
- Naming: the two files are the **views tracker** (觀點追蹤, `ledger.jsonl`) and the **trade journal** (交易日誌, `decisions.jsonl`).
- MIT license.
