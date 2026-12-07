# invest-tracking

[繁體中文](README.zh-TW.md)

Write down what the investment shows you follow actually said, check each call when it comes due, and see who was right, including you. A Claude Code plugin: three skills and one small command-line tool.

Most of us listen to hours of market commentary and remember only the calls that worked. invest-tracking keeps two plain files instead:

- a **views tracker**: each checkable call a source makes, with the date and the data that will settle it. When the date arrives the outcome is filled in, with its evidence.
- a **trade journal**: each of your own trades, with your reason, the sources you leaned on, and what would prove you wrong. It is reviewed when its date arrives.

From those two files comes a scorecard per source and per kind of call:

| source | settled calls | hit rate | uncheckable talk |
|---|---|---|---|
| Harbor Macro Weekly | 6 | 75% | 0% |
| Chip Chat | 6 | 42% | 0% |
| Moonshot Daily | 2 (too few to rank) | 50% | 40% |

(Fictional shows, from the bundled demo data.)

## Try it in a minute

No install, no transcription, Python 3.9+ only:

```bash
git clone https://github.com/byby325/invest-tracking && cd invest-tracking
```

```bash
INVEST_TRACKING_HOME=examples/demo-home python3 scripts/invest.py ledger scorecard
```

```bash
INVEST_TRACKING_HOME=examples/demo-home python3 scripts/invest.py ledger due --today 2027-01-05
```

## Install as a Claude Code plugin

```bash
claude plugin marketplace add byby325/invest-tracking
```

```bash
claude plugin install invest-tracking@invest-tracking
```

Then tell Claude which shows you follow ("add this podcast as a source: …"). No sources are built in.

| skill | what it does | say something like |
|---|---|---|
| `invest-collect` | lists new episodes and posts, downloads, transcribes, checks transcript quality | "what's new from my sources" |
| `invest-digest` | reads each source, maps where they agree and split, logs checkable calls in the views tracker | "what do they think about X" |
| `invest-review` | settles due calls, updates the scorecard, records reasons for your new trades, reviews old decisions | "investment review" |

## Sources

A source is a config entry in `~/.invest-tracking/config.json` (see [`config.example.json`](config.example.json)):

- **Podcast**: any RSS feed.
- **YouTube channel**: the channel's `videos.xml` feed; audio comes through [yt-dlp](https://github.com/yt-dlp/yt-dlp).
- **Telegram**: a public channel's `t.me/s/<name>` page, attached to a source.
- **Your own text**: a transcript you already have goes in through `invest.py import`.

One source can be given `"role": "foundation"`: the digest then reads it first and reports every other source as agreeing, diverging or silent against it. This is optional.

**Presets** are ready-made source sets. `"presets": ["tw"]` switches on five Taiwan-market shows in Mandarin, with their whisper vocabulary and mishearing fixes ([`presets/tw/`](presets/tw/)). A pull request with a preset for another market is welcome.

## Transcription

| setup | config |
|---|---|
| Apple Silicon, [mlx-whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) (default) | nothing to set |
| [openai-whisper](https://github.com/openai/whisper) or [whisper-ctranslate2](https://github.com/Softcatala/whisper-ctranslate2) | `"whisper_flavor": "openai"`, and `"whisper_cmd"` if the command is not `whisper` |
| no ASR at all | `invest.py import SOURCE ID transcript.txt` |

Every transcript is checked for the failures whisper does not report: one line repeated dozens of times (the model looped), a transcript that ends before the audio does, and holes of more than 30 seconds in the timeline. A failed check exits with code 3.

The `mlx` path is what the author runs daily. The `openai` path is covered by tests against a stand-in command, not yet by a real run; reports are welcome.

## Your trades

The trade journal reads trades through a command you configure; the tool never writes to a brokerage account. The simplest setup is a CSV export:

```json
"trades_cmd": "python3 ~/path/to/invest-tracking/scripts/csv_adapter.py trades ~/trades.csv"
```

Columns: `date, symbol, action, quantity, price` (optional `id, name, market`). Any script that prints `{"trades": [...]}` works the same way; `holdings_cmd` is the equivalent for current positions.

## Command line

`scripts/invest.py`, standard library only, JSON on stdout.

```
invest.py sources                         configured sources and roles
invest.py episodes [SOURCE]               latest items, and which lack a transcript
invest.py fetch SOURCE ID                 download the audio
invest.py transcribe SOURCE ID            whisper + corrections + quality check
invest.py import SOURCE ID FILE           file a transcript made elsewhere
invest.py posts SOURCE [--mark-seen]      new Telegram posts
invest.py ledger due | scorecard          calls past their date / hit rate per source and topic
invest.py decisions sync | due | list     the trade journal
invest.py config                          resolved config and file locations
```

Exit code 3: a transcript failed its quality check. Exit code 4: a feed failed (the others are still listed).

## Where things live

Everything personal stays in `~/.invest-tracking/` (or `$INVEST_TRACKING_HOME`), outside the plugin, so a plugin update never touches it:

| what | file |
|---|---|
| config | `config.json` |
| views tracker, trade journal, episode notes, reviews | `views/` |
| transcripts | `transcripts/` |
| audio and intermediate files | `work/` |
| what the skills learned about reading your sources | `lessons.md` |
| mishearing fixes, whisper vocabulary per source | `asr-corrections.tsv`, `prompts/<source>.txt` |
| your own checklist, replacing the bundled one | `principles.md` |

The bundled checklist ([`principles.md`](skills/invest-digest/references/principles.md)) is thirteen questions distilled from Buffett, Munger and Lynch; views and trades are checked against it.

## What the scorecard is, and is not

- It scores **checkable calls only**. Vague talk is logged as uncheckable, and its share is shown next to the hit rate.
- A source with fewer than 5 settled calls is marked as a small sample and is not ranked.
- Each settled call records its evidence; the scorecard counts the ones that lack it.
- There is **no baseline**. "The index will be higher in a year" is right most years, so a hit rate says little without looking at what kind of calls were made. The by-topic breakdown helps; a proper baseline is on the list below.
- Calls are extracted and settled with an LLM's help. Treat the scorecard as your own private notes on what you listened to, not as a published ranking of people.

Transcripts and posts are the work of their authors. They stay on your machine; the tracker and notes hold paraphrases only. Use the tool with sources you are entitled to access.

## Tests

```bash
python3 -I -m unittest discover -s tests -t .
```

Unit tests cover the parsers, corrections, quality checks, tracker reading and scoring. End-to-end tests drive the real CLI against a local web server standing in for Telegram, the feeds and the audio, with stand-in whisper, yt-dlp and trades commands. `INVEST_LIVE=1` adds a smoke test of the `tw` preset against the real sites; CI runs it weekly.

## Not done yet

- A baseline for hit rates (how often a call of that kind is right by default).
- Presets for markets other than Taiwan.
- A real-hardware run of the `openai` whisper flavor.

## License

MIT. Nothing here is investment advice.
