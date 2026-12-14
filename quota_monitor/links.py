"""「開啟用量頁面」選單：用預設瀏覽器打開各家官方的用量／額度頁面，由使用者自己查看。

這些頁面需要登入，程式不會讀取頁面內容，也不會碰到你的帳號密碼。
網址會隨各家改版變動；若打不開，請從該服務的設定選單手動進入。
"""

# (服務名稱, 品牌色, [(選單項目, 網址), ...], 說明)
QUICK_LINKS = [
    ("Claude", "#D97757", [
        ("訂閱用量（Pro／Max，claude.ai → 設定 → 用量）", "https://claude.ai/new#settings/usage"),
        ("API 花費（Claude Console）", "https://platform.claude.com/spending/cost"),
        ("API 用量（Claude Console）", "https://platform.claude.com/spending/api-usage"),
    ], "訂閱方案可在「設定 → 用量」看到目前 5 小時時段與每週的用量。"),
    ("ChatGPT", "#10A37F", [
        ("使用情況（5 小時／每週上限）", "https://chatgpt.com/settings/usage?tab=overview"),
        ("API 用量（OpenAI Platform）", "https://platform.openai.com/usage"),
    ], "付費方案在「設定 → 使用情況」可看 5 小時與每週上限（Codex、「工作」共用；一般對話不計入）。"),
    ("Grok", "#3A3A3A", [
        ("訂閱用量（grok.com 用量面板）", "https://grok.com/dashboard"),
        ("API 帳單（xAI Console）", "https://console.x.ai"),
    ], "SuperGrok 改為每週共用額度，可在用量面板看到已用比例與重置時間。"),
    ("Gemini", "#4285F4", [
        ("用量限制（目前用量與每週上限）", "https://gemini.google.com/usage"),
        ("各方案額度說明（Google 說明中心）", "https://support.google.com/gemini/answer/16275805"),
        ("Google AI Studio（API）", "https://aistudio.google.com"),
    ], "Gemini App 的「用量限制」頁可看目前用量與每週上限的使用比例。"),
    ("Antigravity", "#202124", [
        ("Models & Usage（網頁版設定）", "https://antigravity.google.com/remote?settingsOpen=true&settingsScreen=Models"),
    ], "Antigravity 的模型額度：Gemini、Claude／GPT 兩組，各有每週與 5 小時上限（桌面版：設定 → Models）。"),
    ("DeepSeek", "#4D6BFE", [
        ("API 用量（DeepSeek 開放平台）", "https://platform.deepseek.com/usage"),
        ("API 餘額與儲值", "https://platform.deepseek.com/top_up"),
    ], "網頁版／App 免費使用，沒有額度頁面；API 餘額可在本程式的 DeepSeek 卡片直接查詢。"),
    ("TypeSafe", "#6D28D9", [
        ("TypeSafe 主控台（API 金鑰、帳單）", "https://typesafe.ai"),
        ("TypeSafe 說明文件", "https://docs.typesafe.ai"),
    ], "TypeSafe（Jev）的 API 沒有查詢餘額的端點；金鑰狀態與可用模型可在本程式的 TypeSafe 卡片查詢。"),
    ("Copilot", "#0078D4", [
        ("Copilot（App 內：設定 → 用量）", "https://copilot.microsoft.com"),
        ("Microsoft 帳戶 → 服務與訂閱（AI 點數）", "https://account.microsoft.com/services"),
    ], "Microsoft 365 個人版／家用版的每月 AI 點數，可在 Copilot 設定或 Microsoft 帳戶中查看。"),
    ("Perplexity", "#20808D", [
        ("帳戶設定（perplexity.ai）", "https://www.perplexity.ai/settings/account"),
        ("API 帳單與點數（API Console）", "https://console.perplexity.ai/project/billing"),
    ], "Pro 搜尋次數沒有官方的剩餘次數頁面；API 點數可在 API Console 查看（需管理員權限）。"),
    ("Qwen", "#615CED", [
        ("用量（設定 → 用量 → Agent 用量）", "https://chat.qwen.ai/settings/usage-billing"),
    ], "Qwen Code、Agent 模式、Coder 和深入研究共用每週額度，不包含一般對話。"),
    ("Kimi", "#1F1F1F", [
        ("我的訂閱（方案與用量進度）", "https://kimi.ai/settings/subscription"),
    ], "Kimi 的「我的訂閱」頁可看方案、總使用量與重置時間。"),
    ("Manus", "#2B2B2B", [
        ("用量與計費（設定 → 用量與計費）", "https://manus.im/app#settings/usage"),
    ], "Manus 的積分在「設定 → 用量與計費」：總積分、免費點數，以及每日刷新積分（免費版每天 16:00 刷新為 300）。"),
    ("Cursor", "#3C3C3C", [
        ("用量（Dashboard → Usage）", "https://cursor.com/dashboard?tab=usage"),
    ], "Cursor 每個計費週期的方案額度（Auto／指定模型）和超額用量，在 Dashboard 的 Usage 分頁。"),
    ("GitHub Copilot", "#8957E5", [
        ("Copilot 設定（Usage：本期 AI Credits）", "https://github.com/settings/copilot"),
        ("AI usage（帳單 → 各模型用量）", "https://github.com/settings/billing"),
    ], "GitHub Copilot 用 AI Credits 計價：Copilot 設定頁的 Usage 區塊顯示本期已用多少點。"),
    ("Muse", "#0866FF", [
        ("設定 → 一般（每週額度）", "https://muse.ai/?settings_tab=general"),
    ], "Meta Muse 的 Free／Power／Max 方案共用每週 token 額度，在 muse.ai 設定的「一般」分頁。"),
    ("Muse Code", "#1C2B33", [
        ("用量（dev.meta.ai/usage）", "https://dev.meta.ai/usage"),
    ], "Muse Code 有 5 小時和每週兩種額度，在 dev.meta.ai 的 Usage 頁查看。"),
    ("即夢", "#2B5BFF", [
        ("即夢首頁（右上角積分）", "https://jimeng.jianying.com/ai-tool/home"),
    ], "即夢（字節跳動）的圖片／影片生成用積分計算，會員每月有積分，免費帳號每天有贈送積分。"),
    ("Dreamina", "#00B2FF", [
        ("Dreamina（即夢國際版）", "https://dreamina.capcut.com/ai-tool/home"),
    ], "Dreamina 是即夢的國際版（CapCut），台灣可以用 email 或 Google 帳號註冊，圖片／影片生成用積分計算。"),
    ("海螺 Hailuo", "#FF6A3D", [
        ("海螺 Hailuo（國際版）", "https://hailuoai.video/"),
        ("訂閱與點數", "https://hailuoai.video/subscribe"),
    ], "海螺（MiniMax）的影片生成用點數計算，免費帳號有贈送點數。"),
    ("可靈 Kling", "#00C2A8", [
        ("可靈（國際版）", "https://kling.ai/app/"),
        ("可靈（中國大陸版）", "https://klingai.kuaishou.com/"),
    ], "可靈（快手）的影片生成用靈感值計算，在網頁右上角可看剩餘靈感值。"),
    ("Poe", "#5D5CDE", [
        ("API 金鑰（建立金鑰）", "https://poe.com/api/keys"),
        ("訂閱與點數", "https://poe.com/settings"),
    ], "Poe 的點數餘額可在本程式的 Poe 卡片直接查詢（需要 API 金鑰）。"),
    ("Notebook", "#3D5AFE", [
        ("Gemini Notebook（⚙ 設定 → 用量）", "https://notebook.google.com/"),
    ], "Gemini Notebook 的用量在右上角 ⚙ 設定 → 用量：目前 AI 用量與每週上限。"),
    ("Flow", "#7B61FF", [
        ("Google Flow（右上角頭像 → 點數與重設時間）", "https://flow.google.com"),
    ], "Google Flow 的 AI 點數顯示在右上角頭像的帳戶選單裡，也會顯示點數重設時間。"),
    ("Higgsfield", "#8DC21F", [
        ("帳戶設定（方案與點數）", "https://higgsfield.ai/me/settings"),
        ("方案與價格", "https://higgsfield.ai/pricing"),
    ], "剩餘點數也會顯示在 higgsfield.ai 上方的導覽列。"),
]
