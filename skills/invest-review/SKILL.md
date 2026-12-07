---
name: invest-review
description: "The periodic review loop — settle tracked claims whose check date has passed, update each source's scorecard, record the reasons for the user's new trades in the trade journal, and review past decisions against the principles checklist. Use when the user asks for an investment review, who has been right, to settle due claims or to go over their trades, after importing broker trades, or when a scheduled review fires. 使用者說「投資回顧」「週回顧」「對答案」「誰比較準」「檢討交易」，或匯入券商交易之後使用。"
---

# invest-review

This is where the project **evolves**: views turn into scores, trades turn into lessons. Two files feed it, the **views tracker** (觀點追蹤, `ledger.jsonl`) and the **trade journal** (交易日誌, `decisions.jsonl`), schemas in `${CLAUDE_PLUGIN_ROOT}/skills/invest-digest/references/ledger-schema.md`. The yardstick is the principles checklist: `user_files.principles_override` from `invest.py config` if that file exists, otherwise `${CLAUDE_PLUGIN_ROOT}/skills/invest-digest/references/principles.md`.

CLI: `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/invest.py`. It only reads the portfolio, through config `trades_cmd` and `holdings_cmd`; it never writes to it.

## Steps

1. **Settle due claims.** `invest.py ledger due` lists open claims past `check_by`. For each, look up the actual outcome from a primary source (exchange data, filings, the official release), then append a line with the same `id`, plus `result`, `result_note` (what happened, with the number) and `evidence` (the URL or the named source the number came from). Settle against the claim as it was logged, on its `check_how`; a claim that turns out impossible to settle becomes `uncheckable`, with a note saying why.
   Done when `ledger due` returns `count: 0`.

2. **Scorecard.** `invest.py ledger scorecard`. Report each source's hit rate and uncheckable share, the topics where it is strongest and weakest, and what changed since last review.
   - Any source with `small_sample: true` gets the sample size stated next to its number; no ranking rests on it.
   - `missing_evidence` counts resolved claims with no source recorded: find the evidence and append it, or say how many calls in the score cannot be rechecked.
   - A hit rate has no baseline: "the index will be higher in a year" is right most years. When a source's hits are mostly calls of that kind, say so next to the number.

3. **New trades.** If `trades_cmd` is not configured, skip steps 3 and 4 and tell the user how to set it up (a CSV export works through `scripts/csv_adapter.py`). Otherwise `invest.py decisions sync` pulls the last 120 days of trades and appends a stub for each new one, and `invest.py decisions due` lists `needs_reason`. Ask the user, in one message, for each trade's reason, the sources it leaned on, and what would show it wrong; offer your best guess from recent tracker lines for them to confirm or correct. Record the answers as new lines with the same `trade_id`: `status: reasoned`, `sources`, `reason`, `principles`, `thesis_break`, and a `review_by` (default three months out).
   Done when every trade has a reason from the user, or is marked `reason: "user skipped"`.

4. **Review due decisions.** For each `review_due` entry: compare what happened with `thesis_break`, set `result` (right / wrong / right_for_wrong_reason / too_early) and a one-line `lesson`, `status: reviewed`. Name the principles the decision followed or broke. Patterns across decisions (the same principle broken twice, a source the user follows that scores badly) are the most valuable output of the whole project; lead with them.

5. **Write it down.** Paths are under `user_files` in `invest.py config`; create a file that does not exist yet.
   - Lessons about reading sources → dated line in `user_files.lessons`.
   - Vocabulary fixes → `user_files.asr_corrections`.
   - A short summary to `views_dir/reviews/<YYYY-MM-DD>.md`: scorecard table, settled claims, decisions reviewed, lessons.

6. **Reply.** Lead with patterns, then the scorecard, then settled claims and decisions. Investment content is general information, not personalized advice, and you are not a licensed advisor; say so once.

## Rules

- Positions and trades come from a fresh `holdings_cmd` / `trades_cmd` run, never from memory.
- A trade's reason is the user's. Your guess goes in front of them as a guess; it is recorded only after they confirm it.
- Score sources on their checkable claims, not on whether you agree with them.
- The scorecard is this user's private reading of what they listened to. If they want to publish it, point out that it scores named people on an LLM-assisted judgment, and that every published call should carry its evidence.
