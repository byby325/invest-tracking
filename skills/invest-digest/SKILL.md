---
name: invest-digest
description: "Analyze collected material from the user's investment sources into a stance read, tracked claims and entries in the views tracker, reading every source against the foundation source (when one is configured) and a principles checklist. Use after invest-collect, or when the user asks what their sources think about a stock, a sector or the market, where the sources agree or disagree, or how it relates to their holdings. 使用者問「大家怎麼看 X」「這幾個節目哪裡看法不同」「跟我的持股有什麼關係」，或剛收完新集數時使用。"
---

# invest-digest

Read collected material and leave behind two things: a reply the user can act on, and lines in the **views tracker** (觀點追蹤, `ledger.jsonl`) that make the next digest smarter. Every claim with a check date gets resolved later by `invest-review`, so over time the tracker shows which sources, and which kinds of calls, hold up.

Paths come from `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/invest.py config`: `views_dir`, `transcripts_dir`, and `user_files`. Before starting, read:

- `user_files.lessons` if it exists: this user's corrections from past runs.
- the principles checklist every view is held against: `user_files.principles_override` if it exists, otherwise `references/principles.md`.

## Steps

1. **Frame first.** If a source has `role: foundation` (`invest.py sources`), extract it before the others: its market stance, the drivers it gives, and its claims. This is the **frame** for the run. With no foundation source, there is no frame: compare the sources with each other in step 3.

2. **Extract per source.** For each transcript and post, pull out:
   - **market stance** on the 0–10 scale in `references/ledger-schema.md`, with the timestamp or post ID it rests on
   - **named tickers / sectors** with direction (bullish / bearish / watching / exited) and the reason given
   - **claims**: statements that can turn out right or wrong, each with a `topic` and when and how it can be checked

   Keep "where they stand" (timing, exposure) apart from "what they like" (companies): a cautious stance while liking a company is not a contradiction. An image-only post right after a text post is usually that post's chart or table and holds the concrete numbers; read the two together.
   For more than 5 transcripts, split by 5 per subagent and have each return the three lists with timestamps; then check each key passage against the transcript yourself, since subagent summaries drift.
   Done when every source has all three lists, or an explicit "nothing substantive" (ads, chit-chat).

3. **Map the views.** For each topic, mark every source as **agrees / diverges / silent** relative to the frame (or, without a frame, group the sources by side). A divergence is the headline; the user wants to know where the voices split and what each side rests on. Then check the strongest views against the principles checklist and name any principle a view leans on or breaks.

4. **Compare with the past.** Run `invest.py ledger scorecard`, and read the latest tracker lines per source. Note where a source's stance or ticker view **changed**; a change outranks a repeat. Weight each source by its scorecard only when `small_sample` is false, and say so when you do.

5. **Holdings link** (when the user asks, or a named ticker is something they hold): take a **fresh** snapshot with config `holdings_cmd`. Position sizes come from that snapshot, never from memory. If `holdings_cmd` is not configured, ask the user for the positions that matter instead of guessing.

6. **Write the tracker.** Append one JSON line per stance, ticker view and claim to `views_dir/ledger.jsonl`, schema in `references/ledger-schema.md`. Every line carries `id` and `source` (the source id). Write a short per-episode note to `views_dir/episodes/<source>-<id>.md` in your own words.

7. **Reply.** Lead with the frame and the divergences. Then per topic: each source's view and reason, your independent read (agree, disagree, or what to verify), and **falsifiable conditions**: what data would show the view is wrong, and when to check. Investment content is general information, not personalized advice, and you are not a licensed advisor; say so once.

## Writing rules

- **Paraphrase.** Transcripts and posts are copyrighted: summarize in your own words, quote at most one short phrase per reply with its timestamp. The same applies to tracker lines and episode notes.
- **Time-stamp everything** (`harbor EP101 23:41`, `chipchat post #6603`) so any claim can be checked against the source.
- Keep **their view** and **your view** visibly separate; the user wants both, never blended.
- A claim is logged as the source made it. Sharpening a vague statement into a checkable one changes what is being scored; a vague statement is logged as `uncheckable`.

## Iterating

When the user corrects a read (wrong stance, missed context, a ticker mixed up), add a dated line to `user_files.lessons` stating the right behaviour (create the file if needed), and append corrected tracker lines with the same `id` (a later line replaces the earlier one). The lessons file belongs to this user and lives in their data directory; never write lessons into the plugin directory.
