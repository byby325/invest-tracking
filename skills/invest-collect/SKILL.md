---
name: invest-collect
description: "Collect new material from the user's configured investment sources (podcasts, YouTube channels, Telegram channels) into verified transcripts and parsed posts, ready for analysis. Use when the user asks what is new from their sources, names a show, an episode or a post, wants recent episodes transcribed, or hands over a transcript to file. 使用者說「投資來源更新」「有新的一集嗎」「幫我轉逐字稿」，或點名某個節目、某一集、某則貼文時使用。"
---

# invest-collect

Turn "what's new from my sources" into verified local text: parsed posts (with their images) and QA-passed transcripts. Analysis is the next skill, `invest-digest`; this one ends when the material is trustworthy.

The CLI is `python3 -I ${CLAUDE_PLUGIN_ROOT}/scripts/invest.py` (standard library only). Every subcommand prints JSON. `invest.py sources` lists the configured sources with their `role` and `auto_transcribe`; `invest.py config` shows where transcripts and views live, and under `user_files` the files this skill writes to as it learns.

If `invest.py sources` returns an empty list, nothing is configured yet: go to "Adding a source" before anything else.

## Steps

1. **Episodes.** Run `invest.py episodes` (all sources) or `invest.py episodes SOURCE`. Each source lists its latest items and `missing_transcripts`; `errors` names any feed that failed, which you report rather than skip silently.
   - Sources with `auto_transcribe: true` get every missing episode transcribed.
   - Sources with `auto_transcribe: false` (typically a daily show) get their titles shown to the user; transcribe the ones the user picks, or a title that names a holding or a market event the user asked about.
   - A source with `role: foundation` goes first in every batch: the digest reads everything else against it.

2. **Posts.** For sources with Telegram (`invest.py sources` shows `telegram: true`), run `invest.py posts SOURCE`. Each post has a first-pass `kind` (ad / episode / link / media / view).
   - `media` posts and images on `view` posts: download and read each image. Hosts often post the text and its chart as two messages, and the chart carries the numbers.
   - `link` posts: open the link when the short comment suggests a market view; skip promotional ones.
   - "The last N" or a specific post → `--all --pages K` and pick from the result.
   Done when every non-ad post has its text and images read.

3. **Transcribe** each chosen episode: `invest.py fetch SOURCE ID`, then `invest.py transcribe SOURCE ID`, with `ID` exactly as `episodes` printed it. A one-hour episode takes a few minutes on a GPU and much longer on a CPU; run several in the background and tell the user the expected wait.
   `transcribe` applies the correction tables and the source's whisper prompt, then prints a QA report. Exit code 3 means a warning fired:
   - **repetition loop** or **ends early** → rerun that episode; a second failure goes to the user with the report.
   - **gap over 30s** → open the srt around the gap; music or an ad break is fine, missing speech is a rerun.
   Done when every chosen episode has `"ok": true`, or a stated reason why it does not.

   **No whisper on this machine, or the user already has the text** (pasted transcript, platform captions, another tool's output): save it to a file and run `invest.py import SOURCE ID FILE [--srt FILE.srt]`. Add `--date YYYY-MM-DD` when the source has no feed. It gets the same corrections and QA.

4. **Mark seen** only after step 2's posts are fully read: `invest.py posts SOURCE --mark-seen`. Marking early loses posts if the run is interrupted.

5. **Hand off** to `invest-digest` with: transcript paths grouped by source (foundation first), post IDs and kinds, and any QA warnings still standing.

## Adding a source

Sources live under `sources` in `$INVEST_TRACKING_HOME/config.json` (path in `invest.py config`); adding one is a config entry, not code.

- **Podcast**: `name`, `role` (`foundation` for the one source the user trusts as the frame, `view` for the rest; a setup without a foundation is fine), `kind: podcast`, `feed` (the RSS URL, findable through the iTunes search API), `id_pattern` (regex whose group 1 is the episode number, or `null` for a daily show keyed by date), `auto_transcribe`, and `language` when it differs from the config-wide `language`.
- **YouTube channel**: `kind: youtube` with the channel's `videos.xml` feed. Needs `yt-dlp`.
- **Telegram channel**: add `telegram: https://t.me/s/<channel>` to a source (public channels only).
- **Bundled sets**: `"presets": ["tw"]` switches on the Taiwan-market shows in `${CLAUDE_PLUGIN_ROOT}/presets/tw/`. A preset source is switched off with `"sources": {"<id>": null}`.

Run `invest.py episodes <id>` to confirm it parses. Ask the user which sources they follow; never add one they did not name.

## Improving the vocabulary

Whisper mishears names, tickers and show slang. Fixes go in the user's data directory, where a plugin update cannot erase them (paths under `user_files` in `invest.py config`):

- a `wrong<TAB>right` line in `asr-corrections.tsv`
- the correct term in `prompts/<source id>.txt` (one line of names and vocabulary, in the language of the show; `prompts/_default.txt` applies to sources without their own file)

Create the file if it does not exist. Mention the addition in your reply so the user knows the tool learned something.
