# AI Usage Dashboard 指令列版（aiud）＋ Claude Code skill

`aiud` 在命令提示字元查 AI 額度，和視窗版共用設定、快取和金鑰（`%APPDATA%\AIQuotaMonitor`、Windows 認證管理員）。
適合排程、腳本，或讓 Claude Code 幫你查。

## 取得 aiud.exe

- **下載**：到 [Releases](https://github.com/AbelNP/ai-usage-dashboard/releases/latest) 下載 `aiud.exe`
  （和 `AIUsageDashboard.exe` 在同一份 Release，可以用 `SHA256SUMS.txt` 核對）。
- **自己打包**：在 ai-usage-dashboard 資料夾執行 `build_cli.bat`，會產生 `dist\aiud.exe`。
  打包參數和 `build.bat`、GitHub Actions 相同（`tools\build_exe.py --cli-only`）。
- **不打包**：`python run_cli.py status`。

把 `aiud.exe` 放到已在 PATH 裡的資料夾（或把它所在的資料夾加到 PATH），就能在任何地方打 `aiud`。

## 指令

| 指令 | 用途 | 時間 |
|---|---|---|
| `aiud status [網站…]` | 顯示上次讀到的網頁額度（快取，不開瀏覽器） | 立即 |
| `aiud read [網站…]` | 透過 Chrome 擴充功能重新讀取 | 10 秒～4 分鐘 |
| `aiud api [服務…]` | 查 API 餘額（服務代號：`deepseek`、`typesafe`、`poe`） | 幾秒 |
| `aiud recommend` | 建議現在先用哪家（用快取） | 立即 |
| `aiud recommend --live` | 先重新讀取再建議 | 1～4 分鐘 |
| `aiud sites` | 列出網站代號（`claude`、`chatgpt`、`github_copilot`、`muse_code`…） | 立即 |
| `aiud --version` | 顯示版本 | 立即 |

沒指定網站時，用「☑ 選擇項目」勾選的網站。

### 參數

| 參數 | 可用在 | 意思 |
|---|---|---|
| `--json` | 全部指令 | 輸出 JSON（給程式或 Claude 讀），格式見下方 |
| `--timeout 秒數` | `read`、`recommend` | 最多等幾秒，預設 240 |
| `-q`、`--quiet` | `read`、`recommend` | 不顯示讀取進度（進度印在 stderr） |
| `--live` | `recommend` | 先重新讀取再建議 |

例子：

```
aiud recommend
aiud read claude chatgpt
aiud status --json
aiud recommend --live --json -q --timeout 300
```

## 結束碼

| 結束碼 | 意思 |
|---|---|
| 0 | 成功；`read`／`recommend --live` 是每個網站都讀到新資料 |
| 1 | 錯誤（例如還沒同意使用說明、不是擴充功能模式、擴充功能沒回應），或要讀的網站全部沒讀到；`api` 是有啟用的服務全部失敗，或要查的服務全部停用（停用的服務不算進結束碼） |
| 2 | 指令用法錯誤（例如不認得的網站代號） |
| 3 | 部分網站沒讀到：其他網站照常輸出；`--json` 的 `failed` 列出沒讀到的網站代號 |

讀取失敗、顯示的是上次快取的網站，也算「沒讀到」。排程或腳本可以用結束碼判斷這次有沒有讀到。

## JSON 格式

每個指令的 JSON 最前面都有 `"schema": 1`：格式版本號。欄位改名、刪除或改變意思時才會加 1；只是新增欄位不會改。
腳本可以先檢查 `schema`，不是預期的版本就停下來。

`status`、`read`：

```json
{
  "schema": 1,
  "sites": [
    {
      "key": "claude", "name": "Claude", "status": "ok",
      "fetched_at": "2026-12-14T09:30:00+08:00", "age": "3 分鐘前", "stale": false,
      "plan": "Claude Pro",
      "metrics": [{"label": "目前工作階段", "value": "37%", "used_ratio": 0.37, "reset": "2 小時後重設"}],
      "notes": [], "errors": [],
      "source": "Chrome → 網站用量 API", "reliability": "高"
    }
  ],
  "problem": "",
  "failed": []
}
```

- `status`：`ok`、`partial`（部分失敗）、`error`、`empty`（沒有數字）；從沒讀過是 `none`。
- `used_ratio`：已使用比例 0～1；這一項不是比例（例如剩餘點數）時是 `null`。`reset` 是重設時間的說明文字，可能是空字串。
- `stale`：`true` 表示是舊資料（快取，或超過 60 分鐘沒更新）。
- `source`、`reliability`（高／中／低）在讀過時才有；`diagnosis`（問題）和 `fix`（怎麼修）只在讀不到時才有。
- `problem`、`failed` 只有 `read` 有：`problem` 是整體的問題（例如擴充功能沒回應），`failed` 是這次沒讀到新資料的網站代號。
  還沒同意使用說明、或不是擴充功能模式而不能開始讀時，`--json` 照樣輸出 JSON：`sites` 是空的、`problem` 寫原因，結束碼 1。

`recommend`：

```json
{
  "schema": 1,
  "ranking": [
    {"key": "claude", "name": "Claude", "tier": "快重設", "remaining": 0.63, "basis": "…",
     "reset_in": "3 小時後", "advice": "…", "age": "3 分鐘前"}
  ],
  "problem": ""
}
```

- `ranking` 已依建議順序排好。`tier`：推薦／快重設／可以用／省著用／暫停／免費方案／點數制／待更新／併入他家／未讀取。
- `remaining`：最緊的那個上限還剩多少（0～1），沒有比例時是 `null`。
- 加 `--live` 時另有 `failed`。

`api`：`{"schema": 1, "providers": [...]}`，每一項的欄位同 `sites[]`（沒有 `stale`），另有 `enabled`（是否在設定中啟用）。

`sites`：`{"schema": 1, "sites": [{"key": …, "name": …, "enabled": true, "url": …}]}`。

## 注意

- `read` 需要：Chrome 開著、已啟用「AI Usage Dashboard 連接器」擴充功能、各網站已登入，
  並且已在視窗版按過一次「讀取」、同意使用說明。
- 視窗版開著時，擴充功能已經連在視窗版上：`aiud read` 會偵測到，直接開一個觸發分頁通知擴充功能
  （Chrome 會短暫出現一個分頁），不用等連線。擴充功能一次只做一件工作：另一邊正在讀時，會馬上回報「擴充功能忙碌中」。
- 觸發分頁會開在 Chrome「最後使用的設定檔」：Chrome 有好幾個設定檔時，請先切到裝了擴充功能的那個設定檔。
- 視窗版沒開時，`aiud read` 會先等擴充功能連過來最多 8 秒；沒連上就開觸發分頁（Chrome 會短暫出現一個分頁），不再空等。
- 只支援「平常的 Chrome＋擴充功能」模式：設定成「專用瀏覽器設定檔」時，`read` 和 `recommend --live` 都會拒絕讀取（結束碼 1），
  不會改用平常的 Chrome 讀。
- 輸出只有卡片上的數字、重設時間、方案和資料來源；不輸出頁面文字、token、cookie 或金鑰。

## Claude Code skill

`skill/ai-usage/SKILL.md` 教 Claude Code 在你問「額度還剩多少」「現在該用哪家 AI」時呼叫 `aiud … --json`。

安裝：把 `skill\ai-usage` 資料夾複製到 `%USERPROFILE%\.claude\skills\ai-usage`，並確認在命令提示字元打 `aiud --version` 會顯示版本。
之後在 Claude Code 問「我的 AI 額度還剩多少？」即可。
