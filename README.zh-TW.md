# AI Usage Dashboard（AI 額度監看器）

[English](README.md) | **繁體中文**

Windows 桌面程式（Python＋tkinter）：在一個視窗裡看各家 AI 訂閱和 API 還剩多少額度，並建議現在先用哪家。

![網頁額度分頁（測試資料）](docs/screenshot-web.png)

## 快速開始（Windows）

1. 到 [Releases](https://github.com/AbelNP/ai-usage-dashboard/releases/latest) 下載 `AIUsageDashboard.exe`（不用安裝 Python），直接執行。
   exe 沒有數位簽章，第一次執行時 Windows 可能顯示「Windows 已保護您的電腦」：按「其他資訊 → 仍要執行」。
2. 第一次開啟會自動跳出「❓ 使用說明」。在「📊 網頁額度」分頁按「⋯ 工具」→「🧩 安裝擴充功能」，再到 Chrome 網址列輸入 `chrome://extensions`
   → 打開「開發人員模式」→「載入未封裝項目」→ 選擇安裝視窗裡顯示的資料夾。
3. 在同一個 Chrome 登入你用的 AI 網站，按「▶ 全部讀取」。第一次會先說明會讀什麼，請你同意。
4. 要看 API 額度時，在「⚙ 設定」填入 DeepSeek、TypeSafe 或 Poe 的 API 金鑰。

想從原始碼執行，見[從原始碼執行](#從原始碼執行)。

## 功能

- **📊 網頁額度**：透過你平常的 Chrome（沿用已登入的帳號），讀取各家訂閱／免費版的用量頁面：
  Claude、ChatGPT、Grok、Gemini、Antigravity、Gemini Notebook、Google Flow、Higgsfield、Copilot、Perplexity、Qwen、Kimi、Manus、GitHub Copilot、Muse（muse.ai）、Muse Code（dev.meta.ai）、即夢（jimeng.jianying.com）、Dreamina（dreamina.capcut.com）、可靈（kling.ai）、海螺（hailuoai.video）。
  - 5 小時／每天／每週上限的進度條，附重設時間和倒數。
  - 偵測訂閱方案名稱（例如 Claude Pro、ChatGPT Plus、Google AI Pro）；偵測不到時可在設定手動填寫。
  - 點數制的服務：把「剩餘點數」換算成「已使用／總量」（例如 Google Flow 每天 50＋每月 1,000 點、Higgsfield 每月點數與重設日）。
  - **🔄 免費重設**：ChatGPT「用量上限重設」、Claude「完整重設」，列出每一張的到期時間。
  - **Higgsfield 限時優惠**：小禮物選單裡的優惠和剩幾天。
  - **⏰ 期限提醒**：3 天內到期紅色、7 天內橘色，分頁頂端列出最急的項目。
- **總覽列**：最上面每個服務一格（剩餘額度、重設時間），依建議順序排列，點一格跳到那張卡片。卡片欄數跟著視窗寬度調整。
- **⏹ 停止讀取／↻ 重讀失敗**：讀取中「▶ 全部讀取」會變成「⏹ 停止讀取 (3/14)」，狀態列顯示還在讀的網站；可以隨時停止（Esc），讀完後只重讀沒讀到的。
- **擴充功能狀態**：網頁額度工具列右邊顯示 🟢 已連線／🟡 尚未偵測到／🟠 要重新載入，按一下打開安裝步驟。
- **剩餘為主**：總覽列和卡片的數字、進度條都是「剩餘」，已使用寫在下面一行。
- **快捷鍵**：F5 讀取目前分頁、Esc 停止讀取、Ctrl+, 設定。
- **☑ 選擇項目**：勾選主畫面要顯示哪些服務，沒勾的「全部讀取」也不會讀。依用途分類：對話助理、搜尋與研究、AI 代理、程式開發、影片／圖片創作。
- **🏆 建議用哪家**：依剩餘額度與重設時間排序（快重設的先用掉、快用完的省著用），並算出每天大約可用多少。
- **API 額度**：DeepSeek 帳戶餘額；TypeSafe（Jev）金鑰檢查與可用模型；Poe 點數餘額和最近用掉的點數。
- **🌐 用量頁面**：一鍵用平常的瀏覽器開啟各家官方的用量／帳單頁面。
- **卡片按鈕**：↗ 開啟（服務首頁）、🔑 登入、⟳ 讀取、⋯ 詳細（讀到的完整文字）。
- **每張卡片都寫資料來源與新舊**：數字從哪裡來（網站 API 或畫面文字）、可靠度（高／中／低）、多久前讀的。讀取失敗時保留上次成功的數字，標成舊資料。
- **健康燈號與主動診斷**：每張卡片名稱前有燈號（綠＝正常、黃＝舊資料或可靠度低、紅＝讀不到、灰＝還沒讀），狀態列會統計數量。讀不到時卡片會直接說是哪一種問題、怎麼修：🔐 未登入、🤖 被人機驗證擋住（Cloudflare／CAPTCHA）、🧩 頁面有開但找不到用量（網站可能改版）、⏳ 頁面沒載入完成。
- **網站規則可熱修補**：讀取時要等哪些字、要點哪些選單、怎麼認出登入頁和人機驗證頁，都寫在有版本號的 `chrome_extension/site_rules.json`。網站改版時按「🛠 網站規則 → 檢查更新」從本專案下載最新規則，不用更新程式、也不用重新載入擴充功能。
- **新版本通知**：啟動時（最多一天一次）向本專案查有沒有新的正式版，有的話出現綠色的「⬆ 有新版」按鈕。不會自動下載或安裝，可在「⚙ 設定 → 一般」關閉。
- **指令列版**：`aiud.exe` 在命令列或給 Claude Code 查同樣的資料（見[下方](#指令列版-aiudcli)）。

## 📊 網頁額度怎麼讀

各家都沒有提供查詢訂閱額度的官方 API，所以程式改用「讀網頁」，讀出用量頁面上的百分比、剩餘、重置時間等資訊。

### 方式一（預設）：平常的 Chrome ＋ 擴充功能，沿用已登入的帳號

Chrome 136 起，[不允許外部程式控制平常使用的 Chrome 設定檔](https://developer.chrome.com/blog/remote-debugging-port)，
所以程式附了一個小擴充功能「AI Usage Dashboard 連接器」（`quota_monitor/chrome_extension/`），由它在瀏覽器內部讀取頁面。

1. 網頁額度分頁按「⋯ 工具」→「🧩 安裝擴充功能」，程式會把擴充功能複製到 `%LOCALAPPDATA%\AIQuotaMonitor\chrome-extension`。
2. Chrome 網址列輸入 `chrome://extensions` → 打開「開發人員模式」→「載入未封裝項目」→ 選擇上述資料夾。
3. 之後按「讀取」：程式在 `127.0.0.1`（埠 47821～47823）開一個本機小伺服器，擴充功能會和它保持 WebSocket 連線，
   所以按「讀取」不會開分頁、也不會把 Chrome 拉到前景（還沒連上時才改用觸發頁）。
   擴充功能同時在 3 個背景分頁打開各家用量頁面，把頁面文字回傳給程式（每 10 秒送一次心跳），讀完自動關閉分頁。

擴充功能只讀取 manifest.json 列出的各家網站，只和本機的程式通訊，每次讀取使用新的隨機通行碼。
Gemini Notebook 的用量和 Google Flow 的點數會在已登入的分頁裡直接呼叫網頁自己的 API 讀取，不用點選單（token 每次即時讀取、不會儲存；讀不到才改回點選單）。
Claude、ChatGPT 的用量直接在已登入的分頁裡呼叫網站自己的用量 API（`/api/organizations/{組織}/usage`、`backend-api/wham/usage`），不用等畫面、不用點選單；只回傳數字、重設時間和方案名稱，不回傳帳號名稱、email 或 token。API 讀不到（沒登入、網站改版）才改讀畫面。
Muse（muse.ai）沒有用量 API：擴充功能在已登入的設定頁裡，從網頁自己的程式找出設定視窗用的 Next.js server action（`fetchSubscriptionAction`）並呼叫它，讀出每週已使用 %、重設時間、剩餘 tokens 和加購 tokens。muse.ai 每次改版 action ID 都會換，找不到時改讀畫面。
Muse Code 讀取 `dev.meta.ai` 自己的 API（`/api/portal/teams/{id}/subscription-quota`）：5 小時和每週額度，不回傳團隊名稱和 ID。
即夢、可靈（影片生成，點數制）讀取網站自己的積分 API（`/commerce/v1/benefits/user_credit`、`/api/account/point`）。這兩個 API 是開源社群整理的，不是官方文件；讀不到時改讀畫面。
Dreamina（即夢國際版）先用網頁自己收到的積分回應，沒有才呼叫 `commerce-api-sg.capcut.com`／`commerce.us.capcut.com` 的 `user_credit`（簽章做法參考 dreamina-api，MIT 授權），再不行才讀畫面。
海螺 Hailuo 找不到公開的點數 API，讀網頁畫面上的點數。
GitHub Copilot 讀取 `github.com/settings/copilot` 的 Usage 區塊（本期用了多少 AI Credits）。
ChatGPT 的「用量上限重設」直接在已登入的分頁裡呼叫 ChatGPT 自己的 API（wham/rate-limit-reset-credits）讀取，token 只在網頁裡使用、不回傳也不儲存；失敗才改讀畫面。
Antigravity：電腦有裝官方指令工具 agy 時，優先用 `agy usage --json` 讀取（不必開網頁）；沒裝或失敗才用瀏覽器。瀏覽器讀法是在網頁裡記下網頁自己收到的用量 API 回應（GetUserQuotaSummary），背景分頁也讀得到，不碰 cookie 或 token。
Google Flow、Higgsfield（以及備用時的 Gemini Notebook）的選單會自動點開（只打開選單，不會改設定或領取優惠）；
Google 的按鈕不理會程式模擬的點擊時，會改用 Chrome 偵錯介面送出真正的滑鼠點擊，讀取那幾秒 Chrome 上方會出現「已開始偵錯」提示列。Microsoft Edge 也可以用（設定中改選 Edge，在 `edge://extensions` 安裝）。
程式更新後，請在擴充功能頁按一次「重新載入」；擴充功能是舊版時，卡片上會提醒。

### 擴充功能安全說明：會做什麼、不會做什麼

擴充功能需要的權限聽起來很大，以下清楚說明它實際拿這些權限做什麼。

**資料流**

```mermaid
flowchart LR
    A["AI 網站<br/>（你已登入的 Chrome 分頁）"] -->|"用量頁面文字、<br/>網站自己的用量 API"| B["Chrome 擴充功能<br/>AI Usage Dashboard 連接器"]
    B -->|"只送到 127.0.0.1<br/>（WebSocket／HTTP）"| C["本機 Python 程式<br/>（這台電腦）"]
    C --> D["畫面上的卡片<br/>＋上次成功的數字快取"]
```

```text
AI 網站（已登入的分頁）──► Chrome 擴充功能 ──► 本機 Python 程式（127.0.0.1）──► 你畫面上的卡片
                                                 不會送到任何其他伺服器
```

**會讀取什麼**

- 你勾選的各家用量頁面上看得到的文字（例如 `claude.ai/new#settings/usage`）。
- 部分網站改讀網頁自己會呼叫的用量資料：Claude、ChatGPT、Muse Code、即夢、可靈（網站的用量或積分 API）、Muse（設定視窗的 server action）、Gemini Notebook、Google Flow（網頁的 RPC）、ChatGPT 免費重設（`wham/rate-limit-reset-credits`）、Antigravity（記下網頁收到的 `GetUserQuotaSummary` 回應）。

**不會讀取什麼**

- Cookie：擴充功能沒有 `cookies` 權限，也不讀 `document.cookie`。
- 密碼、付款資料、瀏覽紀錄、書籤。
- 你自己開的分頁，只有一個例外：**Antigravity、即夢、Dreamina、可靈**的網頁一載入，就會放進一小段程式（`capture.js`），你自己開的分頁也一樣。它包住網頁的 `fetch`／`XMLHttpRequest`，只把網址是用量或積分 API 的回應（`GetUserQuotaSummary`、`GetUserAccountSettings`、`user_credit`、`account/point`）複製一份，留在那個分頁的記憶體裡。它不改請求、不讀 cookie 或 token、不存到硬碟、不送到任何地方；擴充功能只在自己開這些網頁讀取時才拿這份複本。
- 呼叫 ChatGPT、Notebook、Flow 自己的用量 API 時，擴充功能是在**那個網站的分頁裡**執行一小段程式，網站的登入 token 只在那個分頁裡使用，用法和網頁自己一樣。token 不會傳回擴充功能、不會送給程式，也不會存下來。

**資料送到哪裡**

- 只送到你電腦上的程式 `127.0.0.1`（埠 47821～47823）。每次讀取都用新的隨機通行碼。
- 程式和擴充功能用一組配對碼互相確認身分。程式第一次使用時產生一組隨機配對碼（`%APPDATA%\AIQuotaMonitor\ext_pair.json`），寫進擴充功能資料夾的 `pair.json`；網頁和其他擴充功能都讀不到這個檔案。工作內容要帶用配對碼算出的簽章，擴充功能才會開始讀；常駐連線也要雙方都答對對方的挑戰才會開始。其他擴充功能、或占用這個埠的其他程式，都不能派工作給擴充功能，也不能冒充擴充功能。
- 擴充功能只會打開 `manifest.json` 列出的網站，收到其他網址也不開。
- 用量頁面的側邊欄可能有你的名字、email 或最近的對話標題，這些文字只會送到本機程式（按「詳細」看得到），**不會寫進硬碟**：快取檔（`%APPDATA%\AIQuotaMonitor\web_cache.json`）只存卡片上的數字。

**絕對不會做的事**

- 購買、升級、訂閱、領取優惠、使用免費重設：這些按鈕一律不點。程式裡寫死了一道限制（`lib/common.js` 的 `NEVER_CLICK`）：按鈕文字或標籤有購買、升級、訂閱、付款、領取、兌換、重設（例如「免費重設」「使用重置」）、登出、刪除、取消等字就拒絕點，網站規則檔改不掉。每一種點擊和滑鼠移過去都套用這道限制，帳戶選單也一樣。改用真正的滑鼠點擊（見下表）之前，會再確認一次那個位置現在是什麼按鈕；畫面重繪後變成被禁止的按鈕就不點。
- 改設定。會點的只有「打開顯示用量的選單」：Gemini Notebook 的設定齒輪和「用量」（備用方法才會點），以及 Google Flow、Higgsfield 右上角的帳戶選單。
- 自己跑去讀。只有你按「讀取」「全部讀取」，或執行 `aiud read`／`aiud recommend --live` 時才會讀頁面。程式開著時，擴充功能會和程式保持本機連線（每 30 秒確認一次），但只是在等你按按鈕。

- 執行規則檔裡的程式：網站規則（`site_rules.json`）只有文字比對和開關，程式和擴充功能使用前都會逐條檢查。只有在你按「檢查更新」時，程式才會下載規則（`raw.githubusercontent.com`，只下載本專案的規則檔）。

**每個權限的用途**

| 權限 | 用途 |
|---|---|
| `scripting` | 讀取它自己開的用量分頁上的文字；在那個分頁裡呼叫網站自己的用量 API。 |
| `debugger` | 只在選單按鈕不理會程式模擬的點擊時（例如 Gemini Notebook 的設定齒輪），先確認那個位置的按鈕，再對那個分頁送出一次真正的滑鼠點擊。那幾秒 Chrome 上方會出現「已開始偵錯」提示列。 |
| `alarms` | 每 30 秒確認一次和本機程式的連線。 |
| 網站權限 | 33 個 AI 網站位址（見下方，用來打開、讀取用量頁面），加上 `http://127.0.0.1`（和程式通訊）。 |

**可以讀取的網站（`manifest.json` 申請的 34 個網站權限）**

- Claude `claude.ai`・ChatGPT `chatgpt.com`・Grok `grok.com`・Perplexity `www.perplexity.ai`
- Gemini `gemini.google.com`・Gemini Notebook `notebook.google.com`・Google Flow `flow.google.com`、`labs.google`・Antigravity `antigravity.google.com`
- Copilot `account.microsoft.com`・GitHub Copilot `github.com`
- 通義千問 `chat.qwen.ai`・Kimi `kimi.ai`、`www.kimi.ai`、`kimi.com`、`www.kimi.com`・Manus `manus.im`
- Muse `muse.ai`・Muse Code `dev.meta.ai`・Higgsfield `higgsfield.ai`
- 即夢 `jimeng.jianying.com`・Dreamina `dreamina.capcut.com`、`commerce-api-sg.capcut.com`、`commerce.us.capcut.com`
- 可靈 `kling.ai`、`*.kling.ai`、`klingai.com`、`*.klingai.com`、`klingai.kuaishou.com`・海螺 `hailuoai.video`、`www.hailuoai.video`
- 本機的程式：`http://127.0.0.1`

所有程式碼都在 [`quota_monitor/chrome_extension/`](quota_monitor/chrome_extension/) 可以檢查；隨時可以在 `chrome://extensions` 移除擴充功能。

### 方式二：專用瀏覽器設定檔

「設定 → 網頁讀取 → 讀取方式」改成「專用瀏覽器設定檔」：程式用 Playwright 啟動獨立的 Chrome 設定檔
（`%LOCALAPPDATA%\AIQuotaMonitor\browser-profile`），每個網站要在那個視窗另外登入一次。不需要擴充功能。

⚠ 多數 AI 服務的使用條款禁止自動化存取網站，可能導致帳號被限制，**風險由使用者自行承擔**；
網站改版或機器人驗證都可能讓讀取失敗，讀到的數字僅供參考。只在按下按鈕時讀取，不會自動定時執行。

## API 額度

| 服務 | 需要的金鑰 | 顯示內容 |
|---|---|---|
| DeepSeek | **API 金鑰** `sk-...`（platform.deepseek.com，一般金鑰即可） | API 是否可用、總餘額、儲值／贈送餘額 |
| Poe | **API 金鑰**（poe.com/api/keys；也可用環境變數 `POE_API_KEY`） | 剩餘點數；今天和最近 30 天用掉多少點。只呼叫 `/usage/current_balance`、`/usage/points_history`，不花費點數 |
| TypeSafe (Jev) | **API 金鑰**（typesafe.ai 主控台；也可用環境變數 `TYPESAFE_API_KEY`） | 金鑰是否有效、可用模型；回應帶速率限制標頭時顯示已使用比例。TypeSafe 沒有查詢餘額的 API，帳單請到主控台查看。只呼叫 `GET /v1/models`，不花費額度 |

「API 額度」分頁上方可以手動更新，或設定自動更新（5／15／30／60 分鐘）；設定裡每家 API 都有「🔌 測試連線」，不用先儲存。

![API 額度分頁（測試資料）](docs/screenshot.png)

## 指令列版 aiud（CLI）

`aiud.exe` 在命令列查額度：`aiud status`、`aiud read claude`、`aiud recommend`、`aiud api`，每個指令都可加 `--json`，
也附 Claude Code skill（`skill/ai-usage`）。和視窗版共用設定、快取和金鑰；結束碼讓腳本知道是全部讀到（0）、
部分沒讀到（3）還是讀取失敗（1）。Releases 頁面有打包好的 `aiud.exe`。所有參數和 JSON 格式見 [CLI.md](CLI.md)。

## 升級

1. 關掉程式，用新版的 `AIUsageDashboard.exe`（和 `aiud.exe`）取代舊檔，再開啟。設定、金鑰、快取都會保留。
2. 程式啟動時會把新版擴充功能檔案複製到 `%LOCALAPPDATA%\AIQuotaMonitor\chrome-extension`。請到 `chrome://extensions`
   在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。擴充功能是舊版時，卡片上會提醒。
3. 從原始碼執行的話：更新程式後，`requirements.txt` 有變時先刪除 `.venv` 資料夾，再執行 `run.bat` 或 `build.bat`。

各版本改了什麼、哪幾版需要重新載入擴充功能，見 [CHANGELOG.md](CHANGELOG.md)。

## 移除

1. 在 `chrome://extensions` 移除「AI Usage Dashboard 連接器」。
2. 刪除 `AIUsageDashboard.exe` 和 `aiud.exe`。
3. 刪除資料夾：`%APPDATA%\AIQuotaMonitor`（設定、快取、配對碼）和 `%LOCALAPPDATA%\AIQuotaMonitor`（擴充功能複本、專用瀏覽器設定檔）。
4. 刪除存起來的 API 金鑰：打開「認證管理員 → Windows 認證」，刪除名稱含有 `AIQuotaMonitor` 的項目（也可以用 `cmdkey /list` 查看）。

## 疑難排解

| 狀況 | 怎麼做 |
|---|---|
| 第一次執行出現「Windows 已保護您的電腦」 | exe 沒有數位簽章。按「其他資訊 → 仍要執行」。想先確認檔案，可以用 `SHA256SUMS.txt` 或 `gh attestation verify` 核對（見[從原始碼執行](#從原始碼執行)）。 |
| 「沒有收到擴充功能的回應」 | 確認 Chrome 開著、`chrome://extensions` 裡擴充功能已啟用、「設定 → 網頁讀取」選的瀏覽器就是裝了擴充功能的那一個。Chrome 有多個設定檔時，要用裝了擴充功能的那個。 |
| 「擴充功能沒有配對碼」「配對碼和本程式不符」 | 按「⋯ 工具」→「🧩 安裝擴充功能」，再到 `chrome://extensions` 按 ⟳ 重新載入。擴充功能是從別的資料夾載入、或刪過程式的資料夾時會這樣。 |
| 「擴充功能正在處理另一次讀取」 | 另一次讀取（視窗版、`aiud` 或上一次）還沒結束，等它讀完。那個程式已經關掉的話，約 10 秒後擴充功能會自己停下來。 |
| 「擴充功能是舊版」 | 到 `chrome://extensions` 按 ⟳ 重新載入。 |
| 🔐 未登入 | 按卡片的「🔑 登入」，在 Chrome 登入後再讀取。 |
| 🤖 人機驗證 | 在 Chrome 打開網站、完成驗證，等幾分鐘再讀。 |
| 🧩 頁面有開，但找不到用量 | 網站可能改版了。按「🛠 網站規則 → 檢查更新」再讀取。 |
| Chrome 上方出現「已開始對這個瀏覽器進行偵錯」 | Google 的選單需要真正的滑鼠點擊時會出現幾秒，屬正常。不要按「取消」。 |
| Chrome 啟動時提示停用開發人員模式擴充功能 | 選擇保留。 |
| 完全連不上 | 程式使用本機 `127.0.0.1` 的 47821～47823 埠。三個埠都被其他程式占用，或防毒軟體擋住本機連線時，擴充功能會連不到程式。 |
| `aiud read` 結束碼 1 | 先在視窗版按一次「讀取」並同意說明；`aiud` 只支援「平常的 Chrome＋擴充功能」模式。 |

## 金鑰存放與安全

- 金鑰存在 **Windows 認證管理員**（服務名稱 `AIQuotaMonitor`），不會寫進任何檔案。
- 也可以改用環境變數 `DEEPSEEK_API_KEY`、`TYPESAFE_API_KEY`、`POE_API_KEY`（優先於認證管理員）。
- 其他設定存在 `%APPDATA%\AIQuotaMonitor\config.json`。（存放位置沿用舊名 AI Quota Monitor，升級後金鑰與設定都還在。）
- 金鑰只會傳送到該服務的官方 API（`api.deepseek.com`、`api.typesafe.ai`、`api.poe.com`），錯誤訊息裡會遮掉金鑰。
- 檢查新版本只會讀取 `api.github.com` 上本專案公開的最新版號，不送出任何資料；可在「⚙ 設定 → 一般」關閉。
- 讀到的頁面文字只留在你的電腦、不寫進硬碟；快取只存卡片上的數字。詳見[擴充功能安全說明](#擴充功能安全說明會做什麼不會做什麼)。

## 從原始碼執行

1. 安裝 [Python 3.10 以上](https://www.python.org/downloads/windows/)（安裝時勾選 *Add python.exe to PATH*，並保留 *tcl/tk* 選項）。
2. 雙擊 `run.bat`。第一次會自動建立虛擬環境並安裝套件，之後直接開啟視窗。

**核對下載的 exe**：Release 裡的檔案是 GitHub Actions 從公開的原始碼自動打包的。可以用同一頁的 `SHA256SUMS.txt` 核對檔案；
每個 exe 另外有 GitHub 的「建置來源證明」，證明它是本專案的 GitHub Actions 從那一版原始碼打包的，裝了 GitHub CLI 可以執行
`gh attestation verify AIUsageDashboard.exe -R AbelNP/ai-usage-dashboard` 檢查。

### 打包成單一 .exe

雙擊 `build.bat` 產生 `dist\AIUsageDashboard.exe`（會先關掉開著的舊版，建好後自動啟動新版），或 `build_cli.bat` 產生 `dist\aiud.exe`，可以複製到沒有安裝 Python 的電腦使用。
打包參數寫在 `tools/build_exe.py`，兩個批次檔和 GitHub Actions 共用同一份。從舊版升級時，請先刪除 `.venv` 資料夾，讓套件重新安裝。

### 發佈新版（維護者）

1. 修改 `quota_monitor/__init__.py` 的 `__version__`，例如 `1.45.0`，在 `CHANGELOG.md` 寫上這版的改變，commit 並推上 `main`。
2. 建立並推送同名標籤：`git tag v1.45.0`、`git push origin v1.45.0`。
3. GitHub Actions（`.github/workflows/release.yml`）會確認標籤和 `__version__` 一致、跑全部測試（含瀏覽器整合測試），
   再在 Windows 上打包、實際開一次打包好的 exe（`tools/smoke_test.ps1`）、產生建置來源證明，
   建立 Release 並附上 exe 與 `SHA256SUMS.txt`。不需要設定任何密碼或金鑰。

每次推送和 Pull Request 也會跑 `.github/workflows/ci.yml`：全部測試（擴充功能在真的 Chromium 裡測），
以及在 Windows 打包並實際開一次 exe。

想先試打包而不發佈：在 GitHub 的 Actions 頁面選「Release」→「Run workflow」，打包好的 exe 會放在該次執行的 Artifacts（保留 7 天）。

## 開發

```bash
pip install -r requirements.txt
python -m unittest discover tests   # 用本機假伺服器測試，不需要真的金鑰
python run_app.py
```

設定 `TEST_CHROMIUM_PATH`（Chromium 執行檔的路徑）時，也會跑端對端測試：用真的擴充功能讀假的網頁。

程式結構、新增網站或 API 服務的完整步驟，見 [CONTRIBUTING.md](CONTRIBUTING.md)。網站改版只要改規則時：
把 `chrome_extension/site_rules.json` 的 `version` 加 1 推到 `main`，使用者按「檢查更新」就拿得到。

## 授權

[MIT](LICENSE)

Claude、ChatGPT（`wham/usage`）、Poe、Muse、Muse Code 的用量 API 網址和回應欄位，參考自 [CodexBar](https://github.com/steipete/CodexBar)（MIT 授權，© Peter Steinberger）。即夢、Dreamina、可靈的積分 API 參考自開源專案 jimeng2api、jimeng-free-api-all、klingCreator、dreamina-api（MIT 授權）。本專案的程式是另外撰寫的，沒有使用 CodexBar 讀取 cookie、token 的做法。

本專案與 Anthropic、OpenAI、xAI、Google、Microsoft、Perplexity、阿里巴巴、Moonshot AI、Higgsfield、DeepSeek、TypeSafe、GitHub、Poe、Meta、字節跳動、快手、MiniMax 無關，各商標屬於其所有人。

