# AI Usage Dashboard 指令列版（aiud）＋ Claude Code skill

> 測試中的分支功能：和視窗版共用設定、快取和金鑰，但不改視窗版的任何程式。

## 打包

在 ai-usage-dashboard 資料夾執行 `build_cli.bat`，會產生 `dist\aiud.exe`（主控台程式）。
原本的 `build.bat`／`AIUsageDashboard.exe` 不受影響。

不打包也可以直接執行：`python run_cli.py status`。

## 指令

| 指令 | 用途 |
|---|---|
| `aiud status [網站…]` | 顯示上次讀到的網頁額度（快取，不開瀏覽器，立即） |
| `aiud read [網站…]` | 透過 Chrome 擴充功能重新讀取（10–60 秒） |
| `aiud api [服務…]` | 查 DeepSeek、TypeSafe、Poe 的 API 餘額 |
| `aiud recommend [--live]` | 建議現在先用哪家（`--live`：先重新讀取） |
| `aiud sites` | 列出網站代號（claude、chatgpt、cursor、muse_code…） |

每個指令都可加 `--json`。`read`／`recommend --live` 可加 `--timeout 秒數`、`-q`（不顯示進度）。

## 結束碼

| 結束碼 | 意思 |
|---|---|
| 0 | 成功；`read`／`recommend --live` 是每個網站都讀到新資料 |
| 1 | 錯誤（例如還沒同意使用說明、不是擴充功能模式、擴充功能沒回應），或要讀的網站全部沒讀到 |
| 2 | 指令用法錯誤（例如不認得的網站代號） |
| 3 | 部分網站沒讀到：其他網站照常輸出；`--json` 的 `failed` 列出沒讀到的網站代號 |

排程或腳本可以用結束碼判斷這次有沒有讀到。

例子：

```
aiud recommend
aiud read claude chatgpt
aiud status --json
```

## 注意

- `read` 需要：Chrome 開著、已啟用「AI Usage Dashboard 連接器」擴充功能、各網站已登入，
  並且已在視窗版按過一次「讀取」、同意使用說明。
- 視窗版開著時，擴充功能已經連在視窗版上：`aiud read` 會偵測到，直接開一個觸發分頁通知擴充功能
  （Chrome 會短暫出現一個分頁），不用等連線。請避免兩邊同時按讀取（擴充功能一次只做一件工作）。
- 觸發分頁會開在 Chrome「最後使用的設定檔」：Chrome 有好幾個設定檔時，請先切到裝了擴充功能的那個設定檔。
- 視窗版沒開時，`aiud read` 會等擴充功能連過來（擴充功能每 30 秒試一次，最多等 35 秒）。
- 只支援「平常的 Chrome＋擴充功能」模式：設定成「專用瀏覽器設定檔」時，`read` 和 `recommend --live` 都會拒絕讀取（結束碼 1），
  不會改用平常的 Chrome 讀。
- 輸出只有卡片上的數字、重設時間、方案和資料來源；不輸出頁面文字、token、cookie 或金鑰。

## Claude Code skill

`skill/ai-usage/SKILL.md` 教 Claude Code 在你問「額度還剩多少」「現在該用哪家 AI」時呼叫 `aiud … --json`。

安裝：把 `skill\ai-usage` 資料夾複製到 `%USERPROFILE%\.claude\skills\ai-usage`，
並把 `dist` 資料夾加到 PATH（或把 `aiud.exe` 放到已在 PATH 裡的資料夾）。
之後在 Claude Code 問「我的 AI 額度還剩多少？」即可。
