# AI Usage Dashboard（AI 額度監看器）

[English](README.md) | **繁體中文**

在 Windows 上用圖形介面查詢 AI 服務的額度：

- **📊 網頁額度**：透過你平常的 Chrome（沿用已登入的帳號，需安裝附帶的擴充功能），讀取 Claude、ChatGPT、Grok、Gemini、Google Flow、Antigravity、Gemini Notebook、Copilot、Perplexity、Qwen、Kimi、Manus、Higgsfield 訂閱／免費版的用量頁面，按「🏆 建議用哪家」依剩餘額度與重設時間排出現在該優先用哪家，並顯示訂閱方案名稱（例如 Claude Pro、ChatGPT Plus；偵測不到時可在設定手動填寫）。
- **API 額度**：查詢 DeepSeek 開放平台的 API 帳戶餘額；檢查 TypeSafe（Jev）API 金鑰並列出可用模型。
- **🔄 免費重設與 ⏰ 期限提醒**：顯示 ChatGPT「用量上限重設」、Claude「完整重設」與 Higgsfield 限時優惠的到期時間；3 天內到期紅色、7 天內橘色，分頁頂端列出最急的項目。
- **點數換算**：Google Flow（每天 50＋每月 1,000 點）、Higgsfield（每月點數與重設日）換算成已使用比例。
- **🌐 用量頁面**：右上角按鈕，用平常的瀏覽器一鍵開啟各家官方的用量／帳單頁面。

![網頁額度分頁（測試資料）](docs/screenshot-web.png)

## 📊 網頁額度（訂閱方案／免費版）

各家都沒有提供查詢訂閱額度的官方 API，所以程式改用「讀網頁」，讀出用量頁面上的百分比、剩餘、重置時間等資訊。

### 方式一（預設）：平常的 Chrome ＋ 擴充功能，沿用已登入的帳號

Chrome 136 起，[不允許外部程式控制平常使用的 Chrome 設定檔](https://developer.chrome.com/blog/remote-debugging-port)，
所以程式附了一個小擴充功能「AI Usage Dashboard 連接器」（`quota_monitor/chrome_extension/`），由它在瀏覽器內部讀取頁面。

1. 網頁額度分頁按「🧩 安裝擴充功能」，程式會把擴充功能複製到 `%LOCALAPPDATA%\AIQuotaMonitor\chrome-extension`。
2. Chrome 網址列輸入 `chrome://extensions` → 打開「開發人員模式」→「載入未封裝項目」→ 選擇上述資料夾。
3. 之後按「讀取」：程式在 `127.0.0.1`（埠 47821～47823）開一個本機小伺服器，擴充功能會和它保持 WebSocket 連線，
   所以按「讀取」不會開分頁、也不會把 Chrome 拉到前景（還沒連上時才改用觸發頁）。
   擴充功能同時在 3 個背景分頁打開各家用量頁面，把頁面文字回傳給程式（每 10 秒送一次心跳），讀完自動關閉分頁。

擴充功能只讀取 manifest.json 列出的各家網站，只和本機的程式通訊，每次讀取使用新的隨機通行碼。
Gemini Notebook 的用量和 Google Flow 的點數會在已登入的分頁裡直接呼叫網頁自己的 API 讀取，不用點選單（token 每次即時讀取、不會儲存；讀不到才改回點選單）。
ChatGPT 的「用量上限重設」直接在已登入的分頁裡呼叫 ChatGPT 自己的 API（wham/rate-limit-reset-credits）讀取，token 只在網頁裡使用、不回傳也不儲存；失敗才改讀畫面。
Antigravity：電腦有裝官方指令工具 agy 時，優先用 `agy usage --json` 讀取（不必開網頁）；沒裝或失敗才用瀏覽器。瀏覽器讀法是在網頁裡記下網頁自己收到的用量 API 回應（GetUserQuotaSummary），背景分頁也讀得到，不碰 cookie 或 token。
Google Flow、Higgsfield（以及備用時的 Gemini Notebook）的選單會自動點開（只打開選單，不會改設定或領取優惠）；
Google 的按鈕不理會程式模擬的點擊時，會改用 Chrome 偵錯介面送出真正的滑鼠點擊，讀取那幾秒 Chrome 上方會出現「已開始偵錯」提示列。Microsoft Edge 也可以用（設定中改選 Edge，在 `edge://extensions` 安裝）。
程式更新後，請在擴充功能頁按一次「重新載入」；擴充功能是舊版時，卡片上會提醒。

### 方式二：專用瀏覽器設定檔

「設定 → 網頁讀取 → 讀取方式」改成「專用瀏覽器設定檔」：程式用 Playwright 啟動獨立的 Chrome 設定檔
（`%LOCALAPPDATA%\AIQuotaMonitor\browser-profile`），每個網站要在那個視窗另外登入一次。不需要擴充功能。

⚠ 多數 AI 服務的使用條款禁止自動化存取網站，可能導致帳號被限制，**風險由使用者自行承擔**；
網站改版或機器人驗證都可能讓讀取失敗，讀到的數字僅供參考。只在按下按鈕時讀取，不會自動定時執行。

## API 額度

| 服務 | 需要的金鑰 | 顯示內容 |
|---|---|---|
| DeepSeek | **API 金鑰** `sk-...`（platform.deepseek.com，一般金鑰即可） | API 是否可用、總餘額、儲值／贈送餘額 |
| TypeSafe (Jev) | **API 金鑰**（typesafe.ai 主控台；也可用環境變數 `TYPESAFE_API_KEY`） | 金鑰是否有效、可用模型；回應帶速率限制標頭時顯示已使用比例。TypeSafe 沒有查詢餘額的 API，帳單請到主控台查看。只呼叫 `GET /v1/models`，不花費額度 |

右上角可設定 API 自動更新（5／15／30／60 分鐘）。

![API 額度分頁（測試資料）](docs/screenshot.png)

## 安裝與執行（Windows）

1. 安裝 [Python 3.10 以上](https://www.python.org/downloads/windows/)（安裝時勾選 *Add python.exe to PATH*，並保留 *tcl/tk* 選項）。
2. 雙擊 `run.bat`。第一次會自動建立虛擬環境並安裝套件，之後直接開啟視窗。
3. 第一次開啟時會自動跳出「❓ 使用說明」。網頁額度照說明安裝擴充功能；
   DeepSeek、TypeSafe 金鑰在右上角「⚙ 設定」填入後按「儲存」。

### 打包成單一 .exe

（從舊版升級時，請先刪除 `.venv` 資料夾，讓套件重新安裝。）
雙擊 `build.bat`，完成後執行檔在 `dist\AIUsageDashboard.exe`，可以複製到沒有安裝 Python 的電腦使用。

## 金鑰存放與安全

- 金鑰存在 **Windows 認證管理員**（服務名稱 `AIQuotaMonitor`），不會寫進任何檔案。
- 其他設定存在 `%APPDATA%\AIQuotaMonitor\config.json`。（存放位置沿用舊名 AI Quota Monitor，升級後金鑰與設定都還在。）
- 也可以改用環境變數 `DEEPSEEK_API_KEY`（優先於認證管理員）。
- 金鑰只會傳送到該服務的官方 API（`api.deepseek.com`、`api.typesafe.ai`）。

## 開發

```bash
pip install -r requirements.txt
python -m unittest discover tests   # 用本機假伺服器測試，不需要真的金鑰
python run_app.py
```

程式結構：

```
quota_monitor/
  app.py                 GUI（tkinter）
  config.py              設定檔與金鑰存取
  help_text.py           程式內「使用說明」
  links.py               「🌐 用量頁面」選單的網址
  ranking.py             「🏆 建議用哪家」排行
  web_reader.py          網頁文字解析；專用瀏覽器模式（Playwright）
  ext_bridge.py          擴充功能模式：本機伺服器、開啟平常的瀏覽器
  chrome_extension/      「AI Usage Dashboard 連接器」擴充功能（Manifest V3）
  providers/
    base.py              共用資料結構
    deepseek_provider.py
    typesafe_provider.py
tests/test_providers.py
tests/test_ranking.py
tests/test_web_reader.py   設定 TEST_CHROMIUM_PATH 時會用真的瀏覽器測試
tests/test_ext_bridge.py   同上，會用真的 Chromium 載入擴充功能跑完整流程
```

新增服務：在 `providers/` 加一個有 `fetch(settings, secrets) -> ProviderResult` 的模組，
並登記到 `providers/__init__.py` 的 `PROVIDERS` 與 `app.py` 的 `BRAND`、`SettingsDialog.FIELDS`。

## 授權

[MIT](LICENSE)

本專案與 Anthropic、OpenAI、xAI、Google、Microsoft、Perplexity、阿里巴巴、Moonshot AI、Higgsfield、DeepSeek、TypeSafe 無關，各商標屬於其所有人。
