---
name: ai-usage
description: 查使用者各家 AI 訂閱（Claude、ChatGPT、Gemini、Grok、Cursor、GitHub Copilot、Muse…）和 API（DeepSeek、TypeSafe、Poe）還剩多少額度、什麼時候重設，並建議現在先用哪家。使用者問「額度還剩多少」「哪個 AI 還能用」「這個工作該用哪家」「Claude 什麼時候重設」時使用。需要使用者 Windows 電腦上的 AI Usage Dashboard 指令列版 aiud.exe。
---

# AI 額度查詢（AI Usage Dashboard CLI）

用使用者電腦上的 `aiud` 指令讀額度。所有指令都加 `--json`，讀 JSON 後再用使用者的語言整理回答。

## 找到指令

1. 先試 `aiud --version`。
2. 找不到時，依序試：`dist\aiud.exe --version`（在 ai-usage-dashboard 資料夾裡）、
   `python -m quota_monitor.cli --version`（在 ai-usage-dashboard 資料夾裡）。
3. 都找不到：告訴使用者從 AI Usage Dashboard 的 GitHub Releases 頁面下載 `aiud.exe`
   （或在 ai-usage-dashboard 資料夾執行 `build_cli.bat` 產生 `dist\aiud.exe`），並放到 PATH 裡的資料夾。
   不要自己下載或安裝任何東西。

## 選擇指令

| 使用者想知道 | 指令 | 時間 |
|---|---|---|
| 現在該用哪家 | `aiud recommend --json` | 立即（用上次讀到的資料） |
| 各家剩多少（不急） | `aiud status --json` | 立即 |
| 某幾家的最新數字 | `aiud read claude chatgpt --json -q` | 10–60 秒，會用到 Chrome |
| 全部重新讀再建議 | `aiud recommend --live --json -q` | 1–4 分鐘 |
| API 餘額 | `aiud api --json` | 幾秒 |
| 網站代號 | `aiud sites --json` | 立即 |

- 預設先用 `status` 或 `recommend`（不開瀏覽器）。資料超過 1 小時（`stale: true` 或 `age` 寫幾小時前）、
  或使用者要「最新」數字時，才用 `read` 或 `--live`。
- `read` 會讓使用者的 Chrome 在背景開分頁讀用量頁；執行前先跟使用者說一聲。
- `read` 需要：Chrome 開著、已安裝並啟用「AI Usage Dashboard 連接器」擴充功能、各網站已登入、
  而且使用者已在 AI Usage Dashboard 視窗裡同意過網頁讀取的說明。

## 讀 JSON

- 每個輸出最前面都有 `schema`（格式版本號）。這份說明對應 `schema: 1`；不是 1 時，欄位可能不同，先照實際的 JSON 判讀並提醒使用者更新這個 skill。
- `status`／`read`：`sites[]`，每個有 `key`、`name`、`status`（ok／partial／error／empty；沒讀過是 none）、`plan`、
  `metrics[]`（`label`、`value`、`used_ratio` 0–1 或 null、`reset` 重設時間的文字）、`fetched_at`、`age`、`stale`、
  `notes`、`errors`；讀過的另有 `source`、`reliability`（高／中／低）；讀不到時另有 `diagnosis`（問題）和 `fix`（怎麼修）。
- `recommend`：`ranking[]` 已依建議順序排好，有 `tier`（推薦／快重設／可以用／省著用／暫停／免費方案／點數制／待更新／併入他家／未讀取）、
  `remaining`（最緊的上限剩餘比例 0–1 或 null）、`reset_in`、`advice`、`age`。
- `api`：`providers[]`，格式同 `sites[]`（沒有 `stale`）。
- `read`、`recommend` 有 `problem`：不是空字串時讀取沒有完整成功，把原因告訴使用者（常見：Chrome 沒開、擴充功能沒啟用、擴充功能忙碌中）。
- `read`、`recommend --live` 另有 `failed[]`：這次沒讀到新資料的網站代號（顯示的是上次的數字或沒有資料）。
- 結束碼：`0` 全部讀到；`3` 部分網站沒讀到（其他照常輸出）；`1` 錯誤或全部沒讀到；`2` 指令用法錯誤。

## 回答方式

- 先講結論（例如「現在先用 Claude，剩 63%，3 小時後重設」），再列各家重點，不要把 JSON 整段貼出來。
- 標出舊資料（`stale`）和讀取失敗的項目，以及 `fix` 的建議。
- 輸出裡沒有 token、cookie、金鑰或頁面內容；也不要要求使用者貼這些東西。
