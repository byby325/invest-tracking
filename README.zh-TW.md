# invest-tracking（投資觀點追蹤）

[English](README.md)

把你固定在聽的投資節目說過的話記下來，到期對答案，看誰說得準，也看自己的交易有沒有進步。這是一個 Claude Code plugin：三個 skill 加一支命令列小工具。

節目聽了很多，最後記得的通常只有說中的那幾次。invest-tracking 改用兩個檔案把事情記清楚：

- **觀點追蹤**：來源每說一句可以驗證的話，就記一筆，寫明哪一天、用什麼數據對答案。到期後填上結果和證據來源。
- **交易日誌**：你自己的每筆交易，記下理由、依據哪個來源、什麼情況代表看錯。到期回頭檢討。

兩個檔案累積起來，就有每個來源、每類說法的成績單：

| 來源 | 已對答案 | 命中率 | 無法驗證的比例 |
|---|---|---|---|
| Harbor Macro Weekly | 6 筆 | 75% | 0% |
| Chip Chat | 6 筆 | 42% | 0% |
| Moonshot Daily | 2 筆（太少，不排名） | 50% | 40% |

（虛構的節目，來自內附的示範資料。）

## 一分鐘試用

不用安裝、不用轉錄，只要 Python 3.9 以上：

```bash
git clone https://github.com/byby325/invest-tracking && cd invest-tracking
```

```bash
INVEST_TRACKING_HOME=examples/demo-home python3 scripts/invest.py ledger scorecard
```

```bash
INVEST_TRACKING_HOME=examples/demo-home python3 scripts/invest.py ledger due --today 2027-01-05
```

## 安裝成 Claude Code plugin

```bash
claude plugin marketplace add byby325/invest-tracking
```

```bash
claude plugin install invest-tracking@invest-tracking
```

裝好後跟 Claude 說你在聽哪些節目（「把這個 podcast 加進來源：…」）。工具本身不內建任何來源。

| skill | 做什麼 | 可以這樣說 |
|---|---|---|
| `invest-collect` | 列出新集數與貼文、下載、轉錄、檢查逐字稿品質 | 「投資來源更新」 |
| `invest-digest` | 讀每個來源，標出哪裡一致、哪裡分歧，把可驗證的說法記進觀點追蹤 | 「大家怎麼看 X」 |
| `invest-review` | 幫到期的說法對答案、更新成績單、補記新交易的理由、檢討到期的決策 | 「投資回顧」 |

## 來源

來源是 `~/.invest-tracking/config.json` 裡的一筆設定（範例見 [`config.example.json`](config.example.json)）：

- **Podcast**：任何 RSS feed。
- **YouTube 頻道**：頻道的 `videos.xml` feed，音檔透過 [yt-dlp](https://github.com/yt-dlp/yt-dlp) 取得。
- **Telegram**：公開頻道的 `t.me/s/<名稱>` 頁面，掛在某個來源底下。
- **自己的文字**：手上已經有的逐字稿，用 `invest.py import` 收進來。

可以指定一個來源為 `"role": "foundation"`（根基）：整理時會先讀它，再標出其他來源跟它一致、分歧或沒提。不指定也可以。

**Preset** 是現成的來源組合。`"presets": ["tw"]` 會開啟五個台股相關的中文節目，連同各節目的轉錄詞彙和誤聽校正表（[`presets/tw/`](presets/tw/)）。歡迎發 PR 補上其他市場的 preset。

## 轉錄

| 環境 | 設定 |
|---|---|
| Apple Silicon，[mlx-whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper)（預設） | 不用設定 |
| [openai-whisper](https://github.com/openai/whisper) 或 [whisper-ctranslate2](https://github.com/Softcatala/whisper-ctranslate2) | `"whisper_flavor": "openai"`；指令不叫 `whisper` 時再設 `"whisper_cmd"` |
| 完全不轉錄 | `invest.py import SOURCE ID transcript.txt` |

每份逐字稿都會檢查 whisper 不會報錯的三種失敗：同一行重複幾十次（模型卡迴圈）、逐字稿比音檔早結束、時間軸出現 30 秒以上的空洞。檢查沒過時 exit code 是 3。

`mlx` 是作者每天在用的路徑。`openai` 目前只用替身指令測過，還沒有實機跑過，歡迎回報。

## 你的交易

交易日誌透過你設定的指令讀取交易，工具不會寫入任何券商帳戶。最簡單的做法是匯出 CSV：

```json
"trades_cmd": "python3 ~/path/to/invest-tracking/scripts/csv_adapter.py trades ~/trades.csv"
```

欄位：`date, symbol, action, quantity, price`（選填 `id, name, market`）。任何會印出 `{"trades": [...]}` 的腳本都可以；`holdings_cmd` 是目前持股的對應設定。

## 命令列

`scripts/invest.py`，只用 Python 標準函式庫，輸出都是 JSON。

```
invest.py sources                         有哪些來源、各自的角色
invest.py episodes [SOURCE]               最新集數，以及哪些還沒有逐字稿
invest.py fetch SOURCE ID                 下載音檔
invest.py transcribe SOURCE ID            轉錄＋誤聽校正＋品質檢查
invest.py import SOURCE ID FILE           收進別處做好的逐字稿
invest.py posts SOURCE [--mark-seen]      Telegram 新貼文
invest.py ledger due | scorecard          到期還沒對答案的說法／各來源、各主題的命中率
invest.py decisions sync | due | list     交易日誌
invest.py config                          目前的設定與檔案位置
```

Exit code 3：逐字稿沒通過品質檢查。Exit code 4：某個 feed 抓不到（其他來源照常列出）。

## 資料放在哪裡

個人的東西全部放在 `~/.invest-tracking/`（或 `$INVEST_TRACKING_HOME`），不在 plugin 裡，所以更新 plugin 不會動到：

| 內容 | 檔案 |
|---|---|
| 設定 | `config.json` |
| 觀點追蹤、交易日誌、每集筆記、回顧 | `views/` |
| 逐字稿 | `transcripts/` |
| 音檔與中間檔 | `work/` |
| skill 學到的判讀教訓 | `lessons.md` |
| 誤聽校正、各來源的轉錄詞彙 | `asr-corrections.tsv`、`prompts/<來源>.txt` |
| 你自己的檢查表（取代內附的） | `principles.md` |

內附的檢查表（[`principles.md`](skills/invest-digest/references/principles.md)）是從巴菲特、蒙格、彼得·林區整理出來的十三個問題，觀點和交易都會拿來對照。

## 成績單能說明什麼、不能說明什麼

- 只算**可以驗證的說法**。講得太模糊的記為「無法驗證」，比例會列在命中率旁邊。
- 已對答案不到 5 筆的來源標為樣本太少，不排名。
- 每筆對過答案的說法都要記下證據來源；成績單會列出缺證據的筆數。
- **沒有基準線**。「大盤一年後會更高」多數年份都會中，所以命中率要搭配說法的類型一起看。分主題的統計有幫助；真正的基準線列在下面的待辦。
- 說法的擷取和對答案有 LLM 參與。請把成績單當成自己的聽後筆記，不要當成對外公布的排名。

逐字稿和貼文是原作者的著作，只留在你的電腦上；觀點追蹤和筆記只放改寫過的內容。請只用在你有權收聽、閱讀的來源上。

## 測試

```bash
python3 -I -m unittest discover -s tests -t .
```

單元測試涵蓋各種解析、校正、品質檢查、紀錄讀取與計分。端對端測試在本機架一個假網站代替 Telegram、feed 和音檔，用替身的 whisper、yt-dlp 和交易指令跑真正的命令列。加上 `INVEST_LIVE=1` 會對真實網站跑 `tw` preset 的煙霧測試，CI 每週跑一次。

## 還沒做的

- 命中率的基準線（這類說法本來有多常說中）。
- 台灣以外市場的 preset。
- `openai` 轉錄路徑的實機驗證。

## 授權

MIT。本專案內容不構成投資建議。
