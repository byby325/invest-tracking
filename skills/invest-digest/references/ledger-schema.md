# Tracker and journal schemas

Two append-only JSONL files in `views_dir`: the **views tracker** (觀點追蹤, `ledger.jsonl`) and the
**trade journal** (交易日誌, `decisions.jsonl`). A later line with the same key **replaces** the
earlier one (`invest.py` reads the latest), so resolving a claim or filling in a reason is a
new line, never an edit, and the file keeps its own history.

## Views tracker, `ledger.jsonl`: what the sources said (key: `id`)

### Common fields

| field | meaning |
|---|---|
| `id` | unique, stable: `<source>-<episode or post>-<n>`, e.g. `harbor-101-3` |
| `type` | `stance`, `ticker`, or `claim` |
| `source` | source id from `invest.py sources` |
| `ref` | `EP470 23:41` or `post #6603`: precise enough to re-find the passage |
| `date` | date of the source (air date or post date, in the configured time zone) |
| `summary` | one line, own words |
| `logged` | date this line was written |

### `stance`: overall market posture

`level` 0–10, read as "how many tenths of a full position they sound comfortable with":

| level | sounds like |
|---|---|
| 0–2 | defensive: cutting, holding cash, waiting |
| 3–4 | cautious: small positions, selective |
| 5–6 | neutral: normal exposure, no strong lean |
| 7–8 | constructive: adding on dips, broad optimism |
| 9–10 | all-in tone: chasing, "don't get shaken out" |

Add `drivers`: the 1–3 reasons given (e.g. "AI capex outrunning free cash flow").

### `ticker`: a named company or sector

`symbol` (ticker or sector name), `direction` (`bullish` / `bearish` / `watching` / `exited`),
`reason` (their reason, own words).

### `claim`: something that can turn out right or wrong

| field | meaning |
|---|---|
| `topic` | `macro` / `index` / `sector` / `stock` / `timing`: the scorecard groups by it |
| `check_by` | date |
| `check_how` | what data settles it |
| `result` | `open` / `hit` / `miss` / `partial` / `uncheckable` |
| `result_note` | what actually happened, with the number; written on resolution |
| `evidence` | where that number came from: a URL or a named primary source (exchange data, a filing, the official release). Required on `hit` / `partial` / `miss`; the scorecard counts resolved claims without it as `missing_evidence` |

A claim too vague to check ("this will be big someday") is logged as `uncheckable` on the
spot, with a note on what a checkable version would be. The share of uncheckable talk is
itself part of a source's scorecard.

## Trade journal, `decisions.jsonl`: what the user did (key: `trade_id`)

`invest.py decisions sync` appends a stub per new trade from `trades_cmd`:
`trade_id, date, market, symbol, name, action, quantity, price, status: needs_reason, result: open`.
Reasons come from the user, never from guessing; append a new line with the same `trade_id`:

| field | meaning |
|---|---|
| `status` | `needs_reason` → `reasoned` → `reviewed` |
| `sources` | source ids the decision leaned on, plus `own` for the user's own analysis |
| `ledger_refs` | tracker `id`s of the views it leaned on, when there are any |
| `reason` | the user's reason, in their words, short |
| `principles` | ids from `principles.md` the decision follows or breaks, e.g. `["P3", "!P7"]` |
| `thesis_break` | what would show the reason was wrong |
| `review_by` | date to look again |
| `result` | `open` / `right` / `wrong` / `right_for_wrong_reason` / `too_early` |
| `lesson` | one line, written at review |

## Example lines

```json
{"id":"harbor-101-1","type":"stance","source":"harbor","ref":"EP101 04:10","date":"2026-03-02","level":4,"drivers":["rates higher for longer"],"summary":"Cautious until inflation cools","logged":"2026-03-03"}
{"id":"harbor-101-2","type":"claim","source":"harbor","ref":"EP101 31:20","date":"2026-03-02","topic":"macro","summary":"No rate cut before July","check_by":"2026-07-01","check_how":"central bank decisions","result":"open","logged":"2026-03-03"}
{"id":"harbor-101-2","type":"claim","source":"harbor","ref":"EP101 31:20","date":"2026-03-02","topic":"macro","summary":"No rate cut before July","check_by":"2026-07-01","check_how":"central bank decisions","result":"hit","result_note":"No cut through June","evidence":"https://example.com/decisions","logged":"2026-07-02"}
{"trade_id":"t1","date":"2026-03-12","symbol":"ACME","action":"buy","status":"reasoned","sources":["own"],"reason":"…","principles":["P2"],"thesis_break":"…","review_by":"2026-06-12","result":"open"}
```
(Fictional sources and companies: the examples show the format only. A fuller set is in `examples/demo-home/`.)
