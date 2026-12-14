"""程式內的「如何取得金鑰」說明。"""

GENERAL = """\
本程式有兩個分頁：

【📊 網頁額度】Claude、ChatGPT、Grok、Gemini、Google Flow、Antigravity、Gemini Notebook、Copilot、Perplexity、Qwen、Kimi、Manus、Higgsfield、Cursor、GitHub Copilot、Muse、Muse Code、即夢、Dreamina、可靈、海螺的訂閱／免費版額度
  透過你平常的 Chrome（沿用你已經登入的帳號）打開各家用量頁面，讀出百分比、剩餘量、重置時間。
  第一次使用前，要在 Chrome 安裝本程式附的小擴充功能（只需一次，詳見「網頁額度」分頁的說明）。

【API 額度】DeepSeek 的 API 帳戶餘額、TypeSafe（Jev）的金鑰與可用模型、Poe 的點數餘額
  各需要一把 API 金鑰，設定方式見「DeepSeek」「TypeSafe (Jev)」「Poe」分頁。

另外，主視窗右上角的「🌐 用量頁面」按鈕會用你平常的瀏覽器打開各家官方的用量頁面，
不讀取任何內容，可以隨時手動查看（也包含 Gemini、DeepSeek 網頁版等）。

安全性：
  • API 金鑰存在 Windows 認證管理員（服務名稱 AIQuotaMonitor），不會寫進任何檔案，只會傳送到該服務的官方 API（api.deepseek.com、api.typesafe.ai、api.poe.com）。
  • 擴充功能只和本機（127.0.0.1）上的本程式通訊；程式不會看到或儲存你的密碼。
"""

WEB = """\
「📊 網頁額度」分頁：讀取訂閱方案／免費版的額度頁面

各家都沒有提供查詢訂閱額度的官方 API，所以這個功能改用「讀網頁」的方式。

━━ 方式一（預設、建議）：平常的 Chrome ＋ 擴充功能，沿用你已經登入的帳號 ━━

Chrome 136 起，為了安全，不允許外部程式直接控制你平常使用的 Chrome。
所以本程式附了一個小擴充功能「AI Usage Dashboard 連接器」，由它在 Chrome「內部」讀取頁面。

安裝（只需一次）：
  1. 按網頁額度分頁上方的「🧩 安裝擴充功能」。
  2. 在 Chrome 網址列輸入 chrome://extensions，打開右上角的「開發人員模式」。
  3. 按「載入未封裝項目」，選擇安裝視窗裡顯示的資料夾。
  4. 列表中出現「AI Usage Dashboard 連接器」且已啟用，就完成了。

使用：
  • 按上方的「▶ 全部讀取」，或卡片右上角的 ⟳（讀取）。卡片右上角的小按鈕：↗ 開啟、🔑 登入、⟳ 讀取、⋯ 詳細，
    滑鼠停在按鈕、燈號或最下面的來源列上，會顯示說明。
  • 最上面的總覽列：每個服務一格（剩餘額度、重設時間），依建議優先順序排列，點一格會跳到那張卡片。
  • 卡片欄數會跟著視窗寬度自動調整；程式會記住上次的視窗大小和位置。
  • 每張卡片下方會寫這份數字有多可信：
      來源：例如「Chrome → 網站用量 API」或「Chrome 用量頁」
      可靠度：高＝網站 API 資料；中＝專用解析讀畫面；低＝通用擷取，改版可能讀錯
      更新：幾分鐘前；最後一行是健康燈號和狀態：Live（剛讀到）或 Stale（快取或超過 60 分鐘沒更新）
    讀取失敗時會改顯示上次成功讀到的數字並標成「舊資料／Stale」；程式剛開時也先顯示上次的數字。
    快取只存卡片上的數字，不存頁面文字：%APPDATA%\\AIQuotaMonitor\\web_cache.json
  • Grok（grok.com/dashboard）：每週額度、各產品細項（例如 Grok Bot），以及右邊的加購用量（本月）和預付點數餘額。
  • Claude 的用量在設定視窗（claude.ai/new#settings/usage），1.32.0 起改開這個網址；
    「由我們為您負擔的使用量」裡的 Claude Duet 額度（已使用 US$0 / US$500、每週重設）也會列出。
  • 1.37.0（擴充功能 1.17.0）起，Claude、ChatGPT、Cursor 先直接呼叫網站自己的用量 API（在網頁裡、沿用登入），
    不用等畫面、不用點選單，卡片來源會寫「Chrome → 網站用量 API」、可靠度高。API 讀不到才改讀畫面，
    卡片的「自動處理紀錄」會寫「… API 讀取失敗（原因），改讀畫面」。
    API 網址和欄位參考開源專案 CodexBar（MIT 授權）；token 只在網頁裡即時使用，不會存下來或送出。
  • 1.38.0（擴充功能 1.18.0）起，Muse（muse.ai）和 Muse Code（dev.meta.ai）也先用網站自己的資料讀取。
  • 1.39.0（擴充功能 1.19.0）起，加入影片生成的即夢和可靈（點數制）。
  • 1.40.0（擴充功能 1.20.0）起，加入 Dreamina（即夢國際版）和海螺 Hailuo。
  • Claude、Grok 的網頁常常先畫出左邊的對話清單、用量區塊晚很多才出現：擴充功能 1.15.0 起會等到用量出現，
    還沒出現就先在背景重新載入一次（不打擾你），仍不行才短暫切到前景。
  • 健康燈號：每張卡片名稱前的圓點，綠＝正常、黃＝注意（顯示的是舊資料，或可靠度低／太久沒更新）、
    紅＝異常（這次讀不到）、灰＝還沒讀。下方狀態列會統計「健康：正常 8、注意 1、異常 2」。
  • 讀不到時，卡片會直接說是哪一種問題、怎麼修：
      🔐 未登入或登入已過期：按「登入」，在網站登入後再讀取（Chrome 有多個設定檔時，要登入裝了擴充功能的那個）
      🤖 被網站的人機驗證擋住：在 Chrome 打開網站、完成驗證（例如「我不是機器人」），等幾分鐘再讀
      🧩 頁面有開，但找不到用量：網站可能改版了，先按「🛠 網站規則」→「檢查更新」再讀取
      ⏳ 頁面沒有載入完成：在 Chrome 手動打開網站看看是否正常
  • 「🛠 網站規則」：讀取時要等哪些字、要點哪些選單、怎麼判斷上面幾種問題，都寫在一份有版本號的規則檔。
    網站改版時，按「檢查更新」從本專案的 GitHub 下載新規則就能修好（不用更新程式、不用重新載入擴充功能）。
    規則只有文字比對，不含程式碼；擴充功能不點購買、升級、領取、登出按鈕的限制寫在程式裡，規則改不掉。
    只有按「檢查更新」時才會下載規則；不想用了可按「還原內建規則」。
  • 新版本通知：程式啟動時（最多一天一次）會向本專案的 GitHub 查有沒有新的正式版，
    有的話上方會出現綠色的「⬆ 有新版」按鈕，按下去用瀏覽器打開下載頁。不會自動下載或安裝，也不會送出你的任何資料；
    可在「⚙ 設定 → 一般」關閉，或按「立即檢查」。
  • 按上方的「☑ 選擇項目」可以勾選主畫面要顯示的 AI 項目：沒勾的會隱藏，「全部讀取」也不會讀它。
    項目依用途分類：對話助理、搜尋與研究、AI 代理、程式開發、影片／圖片創作；勾分類名稱可以整組選取或取消。
    擴充功能會在背景分頁打開各家用量頁面（同時 3 個），讀完會自動關閉。
    擴充功能 1.12.0 起，程式開著時擴充功能會自動和程式保持連線，按「讀取」不會再跳出分頁、也不會把 Chrome
    拉到前景；剛開 Chrome 或程式（約 30 秒內）還沒連上時，才會像以前一樣先出現一個「AI Usage Dashboard」分頁。
  • 卡片顯示「尚未登入」時，按「登入」會在你平常的 Chrome 打開該網站，登入後再按「讀取」。
  • 使用 Microsoft Edge 的話：在「設定 → 網頁讀取」把瀏覽器改成 Edge，
    並在 edge://extensions 用同樣方式安裝（「開發人員模式」在左下角）。

擴充功能做什麼、不做什麼：
  • 只能讀取 manifest.json 列出的 33 個 AI 網站網址（完整清單在「🧩 安裝擴充功能」視窗和 README），
    程式送來其他網址也不會打開。
  • 只在你按「讀取」（或執行 aiud read）時動作；讀到的頁面文字只送回本機（127.0.0.1）上的本程式。
  • Antigravity、即夢、Dreamina、可靈的網頁一載入（包括你自己開的分頁），會放一小段程式（capture.js），
    只把網頁自己收到的用量／積分 API 回應複製一份留在那個分頁的記憶體裡；不改請求、不讀 cookie、不存檔、不外傳。
  • 程式和擴充功能用本機配對碼互相確認身分：其他程式、其他擴充功能都不能派工作給它或冒充它。
    每次讀取也都使用新的隨機通行碼（本機埠 47821～47823）。
  • 購買、升級、訂閱、付款、領取、兌換、登出、刪除、取消這類按鈕一律不點（寫死在程式裡）。
  • Chrome 啟動時若提示「停用開發人員模式擴充功能」，選擇保留即可。
  • 程式更新後，請到 chrome://extensions 在該擴充功能上按一次「重新載入」。

━━ 方式二：專用瀏覽器設定檔 ━━

在「設定 → 網頁讀取 → 讀取方式」可改成「專用瀏覽器設定檔」：
程式會另外啟動一個獨立的 Chrome 設定檔，每個網站要在那個視窗另外登入一次（按「登入」、登入後關閉視窗）。
不需要安裝擴充功能，但不會沿用平常的登入狀態。

各網站能讀到什麼：
  • Claude 訂閱：設定 → 用量頁面，有目前時段與每週用量的百分比。
  • Grok 訂閱：用量面板，有每週額度的使用比例與重置時間。
    Grok 頁面只寫重設日期；時間請在「設定 → 網頁讀取 → Grok 每週重設」設定（預設週五 01:13），
    卡片會顯示下次重設的時間與倒數。
  • Gemini：用量限制頁，有目前用量與每週上限的使用比例與重設時間。
  • Copilot 點數：Microsoft 帳戶的服務與訂閱頁（Microsoft 365 個人版／家用版）。
  • ChatGPT：用量頁（Plus／Pro 等付費方案），有 5 小時與每週上限的剩餘百分比與重設時間。
    「用量上限重設」從擴充功能 1.14.0 起直接呼叫 ChatGPT 自己的 API（wham/rate-limit-reset-credits）讀取，
    畫面沒畫完也讀得到每一張的到期時間；登入 token 只在 ChatGPT 網頁裡即時使用，不會存下來或送出。
    API 讀不到時自動改讀畫面。⚠ 需到 chrome://extensions 重新載入擴充功能到 1.14.0。
    （Codex、「工作」等共用這個額度；一般對話不計入。）
  • Perplexity：帳戶設定頁；Pro 搜尋次數不一定會顯示。
  • Higgsfield 點數：帳戶設定頁（Manage Account），有方案與剩餘點數。
    網站只寫剩餘點數；在「設定 → 網頁讀取 → Higgsfield 點數」填入方案的每月點數（Plus 方案 1000），
    卡片就會顯示已使用點數與進度條。
    網頁沒寫重設時間：同一列填「每月 27 號 02:19」（依你的訂閱日），卡片會顯示下次重設與倒數，
    「🏆 建議用哪家」也會參考它。
    右上角小禮物的「Special offers」（滑鼠停在上面才會出現）：擴充功能會模擬滑鼠停在禮物上（不會點擊、不會領取），
    把優惠列在卡片最後面：🎁＝Special offers（例如「Higgsfield Isekai　剩 3 天」），🔗＝Other。
    ⚠ 需要擴充功能 1.7.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。
    若點數在「Subscription」分頁才看得到，請在「設定 → 網頁讀取」把網址改成該分頁的網址。

Google Flow：
  擴充功能 1.11.0 起，打開 flow.google.com 後直接呼叫網頁自己用的點數 API（nzlxg）讀取剩餘點數與重設時間，
  不用點頭像選單。登入用的 token 每次從網頁即時讀取，不會存下來。
  如果 Google 改了 API 讀不到，會自動改回舊方法：點開右上角頭像的帳戶選單再讀「1,050 點 Google Flow 點數」。
  Google AI Pro 的點數＝每天 50 點＋每月 1,000 點（滿額 1,050 點）。
  「設定 → 網頁讀取 → Google Flow 點數」預設填好每天 50、每月 1000，卡片會換算成已使用點數與進度條；
  換方案時改這兩格即可（留空則只顯示剩餘點數）。
  ⚠ 從舊版升級時，請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入（需要 1.11.0 版才能用 API 讀 Flow）。

Antigravity：
  電腦有裝 Antigravity 的指令工具 agy（命令提示字元打 agy --version 有顯示版本）時，優先執行
  agy usage --json 讀用量：不必開網頁、不必切分頁，卡片下方會註明「用 Antigravity 官方指令讀取」。
  沒裝 agy、未登入或指令失敗時，自動改用下面的瀏覽器方法，卡片下方會寫失敗原因。
  讀取網頁版 antigravity.google.com 的「設定 → Models & Usage」。網頁寫的是「剩餘」，卡片換算成已使用：
  Gemini、Claude／GPT 兩組，各有「每週」與「5 小時」上限，並顯示多久後完全恢復；方案顯示 Your plan（例如 Google AI Pro）。
  擴充功能 1.10.0 起改用「旁聽」：網頁打開設定時會自己呼叫用量 API（GetUserQuotaSummary），擴充功能只在網頁裡
  記下那筆回應的內容來讀，不碰 cookie 或 token，背景分頁也讀得到，不用等畫面畫出來。
  旁聽不到時才用舊方法：把 Antigravity 分頁短暫切到前景（約幾秒）讀畫面，讀完自動切回你原本的分頁。
  ⚠ 需要擴充功能 1.10.0 版以上：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Qwen：
  讀取 chat.qwen.ai「設定 → 用量 → Agent 用量」的每週額度（Qwen Code、Agent 模式、Coder、深入研究共用，
  不含一般對話）。網頁寫「剩餘」，卡片換算成已使用；免費帳號會顯示「免費方案」。
  ⚠ 需要擴充功能 1.4.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Kimi：
  讀取 kimi.ai「設定 → 我的訂閱」的方案（Free 顯示「免費方案」；付費方案如 Moderato、Allegretto）、
  總使用量與重置時間。
  ⚠ 需要擴充功能 1.5.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Gemini Notebook：
  擴充功能 1.9.0 起，打開 notebook.google.com 首頁後直接呼叫網頁自己用的用量 API（EylDcb）讀取：
  目前 AI 用量、每週上限與重設時間，不用點選單，也不會出現偵錯提示列。登入用的 token 每次從網頁即時讀取，
  不會存下來，資料只傳回你電腦上的程式。方案從「升級至 …」推算（升級至 AI Plus＝免費方案、升級至 AI Ultra＝Google AI Pro）。
  有多個 Google 帳號時，可在「設定 → 網頁讀取」把網址改成 https://notebook.google.com/?authuser=1。
  如果 Google 改了 API 讀不到，會自動改回舊方法：點右上角「⚙ 設定 → 用量」再讀。
  Google 的設定按鈕不理會程式模擬的點擊，這時會改用 Chrome 偵錯介面送出「真正的滑鼠點擊」：
  那幾秒 Chrome 上方會出現「已開始對這個瀏覽器進行偵錯」提示列，點完會自動消失（不要按「取消」）。
  卡片的「自動處理紀錄」會寫「用 RPC 直接讀到用量」或「RPC 讀取失敗…改用點選」，可看出用了哪個方法。
  ⚠ 需要擴充功能 1.9.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Cursor：
  呼叫 cursor.com 自己的用量 API（/api/usage-summary）：本期方案額度已使用多少（總計、Auto 模型、指定模型）、
  超額用量、計費週期結束（重設）時間；舊的「按次數」方案顯示本月進階模型要求次數。方案顯示 Cursor Pro／Pro+／Ultra，
  免費帳號顯示「免費方案（Hobby）」。API 讀不到時改讀 cursor.com/dashboard 的 Usage 分頁。
  ⚠ 需要擴充功能 1.17.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

GitHub Copilot：
  讀取 github.com/settings/copilot（Copilot 設定）的 Usage 區塊：本期已用多少 AI Credits
  （有上限時顯示「已使用 / 總量」和進度條；沒有上限時只顯示已使用量）。
  方案顯示 Copilot Pro／Pro+／Max；Copilot Free、Student 顯示「免費方案」。
  註：和「Copilot 點數」卡片（Microsoft 365 的 Copilot）是不同的服務。
  ⚠ 需要擴充功能 1.17.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Muse（Meta，muse.ai）：
  muse.ai 沒有用量 API。擴充功能打開 muse.ai 設定頁（?settings_tab=general），從網頁已載入的程式找出
  設定視窗用來讀訂閱資料的 server action（fetchSubscriptionAction），在網頁裡呼叫它（沿用登入）：
  每週額度已使用幾 %、重設時間、本週剩餘 tokens（付費方案）、額外加購的 tokens 和方案續訂日。
  方案顯示 Muse Power／Max；免費帳號顯示「免費方案（Muse Free）」。muse.ai 每次改版這個 action 都會換，
  找不到時會改讀設定頁的畫面文字（自動處理紀錄會寫「Muse 訂閱額度 API 讀取失敗…改讀畫面」）。
  ⚠ 需要擴充功能 1.18.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Muse Code（Meta，dev.meta.ai）：
  呼叫 dev.meta.ai 自己的 API（/api/portal/teams → subscription-quota）：5 小時額度和每週額度已使用幾 %
  與重設時間；5 小時視窗閒置時顯示 0%。需要先在 Chrome 登入 dev.meta.ai。
  帳號屬於多個團隊、且不只一個團隊有訂閱時，會分別列出「團隊 1」「團隊 2」（不顯示團隊名稱）。
  讀不到時改讀 dev.meta.ai/usage 的畫面文字。
  註：只讀網頁版的團隊額度，不讀 muse 指令列工具（muse login）的登入資料。
  ⚠ 需要擴充功能 1.18.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

即夢（字節跳動，jimeng.jianying.com）：
  先記下網頁自己查積分的回應，沒有才呼叫積分 API（/commerce/v1/benefits/user_credit）：剩餘積分合計，以及會員、贈送、購買積分各多少，
  和最近一批積分的到期時間。只讀取，不會幫你領取每日贈送積分（要領請自己到網站上領）。
  API 網址和欄位是開源社群整理的（非官方文件），即夢改版時會改讀畫面文字。
  ⚠ 需要擴充功能 1.19.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Dreamina（即夢國際版，dreamina.capcut.com）：
  台灣用戶通常用這個國際版（國內版即夢可能要中國手機號碼）。顯示的內容和即夢一樣：剩餘積分、
  會員／贈送／購買積分、最近到期時間。讀法：先記下網頁自己查積分時收到的回應；沒有的話自己呼叫
  積分 API（亞洲 commerce-api-sg.capcut.com、美國 commerce.us.capcut.com）；都不行才讀畫面。
  做法參考開源專案 dreamina-api（MIT 授權）。只讀取，不會領取每日積分。
  ⚠ 需要擴充功能 1.20.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

海螺 Hailuo（MiniMax，hailuoai.video）：
  目前找不到公開整理的點數 API，所以讀網頁畫面上的點數：左側選單「升級」按鈕上的數字、
  積分詳情的「剩餘積分」，或「1,250 Credits」「Credits: 860」這類文字。
  讀不到時，請在「設定 → 網頁讀取」把網址改成會顯示點數的那一頁（例如訂閱或帳戶頁）。
  ⚠ 需要擴充功能 1.20.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

可靈 Kling（快手，kling.ai）：
  1.41.2 起：先用網頁自己查點數時收到的回應，再呼叫點數 API（/api/account/point）；
  都讀不到時改讀畫面：點數視窗的 Remaining Credits，或左側選單 Assets 下面的數字。
  卡片顯示剩餘靈感值（有打開點數視窗時另列會員、購買、贈送靈感值）。
  中國大陸版請在「設定 → 網頁讀取」把網址改成 https://klingai.kuaishou.com/。
  API 網址和欄位是開源社群整理的（非官方文件）。
  ⚠ 需要擴充功能 1.21.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

Manus：
  讀取 manus.im「設定 → 用量與計費」：剩餘積分、其中的免費點數，以及每日刷新積分與刷新時間
  （免費版每天 16:00 刷新為 300 點）。方案顯示「免費方案」或 Manus Basic／Plus／Pro。
  1.31.0 起直接打開 manus.im/app#settings/usage（用量與計費），顯示剩餘積分合計、積分（含免費點數）、
  每日刷新積分（剩幾點／300，每天 16:00 刷新）。沒打開用量與計費時，改讀首頁左下角的剩餘積分。
  ⚠ 需要擴充功能 1.13.0 版：請到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。

方案名稱：
  • 卡片最上面的「方案」會從頁面文字自動偵測，例如 Claude Pro、ChatGPT Plus、Gemini Pro、
    Grok Premium、Higgsfield Plus Plan；免費方案顯示「免費方案」。
  • 方案名稱只出現在帳戶選單、或頁面上沒寫時會偵測不到：請在「設定 → 網頁讀取」該網站右邊的
    「方案」欄自己填（例如 Higgsfield Plus Plan），填了就以你填的為準；留空則自動偵測。

圖表：
  • 進度條：各自獨立的上限（例如目前工作階段、每週上限），一律顯示「已使用」的比例；
    網站寫「剩餘」時會自動換算成已使用。快用完時會變黃、變紅。
  • 甜甜圈圖：用量怎麼分配到各功能。
    – Grok：中間是總共已使用（例如 72%），彩色是各功能（Grok Bot、Build…），灰色是未使用。
    – Claude：Claude Code、對話、Cowork 加起來是 100%，表示各佔多少。

🔄 免費重設與 ⏰ 期限提醒：
  • ChatGPT 用量頁的「用量上限重設」（可用 N 次，完整重置每週＋5 小時）、Claude 的「完整重設（免費重設）」，
    會整理在卡片下方：「🔄 免費重設　可用 2 次」，每一張列出到期時間與倒數。
  • Higgsfield 小禮物裡的限時優惠（例如「剩 3 天」）也一起提醒。
  • 3 天內到期：紅字加 ⏰；7 天內到期：橘字。卡片最上面有一行提醒，
    分頁頂端的紅色橫列「⏰ 快到期，記得用」會列出所有服務中最急的 5 項。
  • 重設本身要在網頁上按「使用重置」，本程式只讀取、不會替你使用。
  • 額度快用完（省著用／暫停）而且還有免費重設時，「🏆 建議用哪家」會提醒你可以用重設。

🏆 建議用哪家：
  依最近一次讀取的結果排序：以每家「最緊的上限」為準，剩餘越多越前面；24 小時內會重設、
  還剩 10% 以上的標示「快重設」優先用掉（不用就浪費了）；快用完的顯示「省著用」並算出到重設前
  每天大約可用多少；同樣有額度時，付費方案排在免費方案前面。讀取後工具列會顯示前三名。

卡片按鈕：
  • 開啟：用你平常的 Chrome 打開該服務的首頁（例如 Copilot 開 copilot.cloud.microsoft），直接使用。
  • 登入：打開用量頁面，確認已登入。
  • 讀取：讀取這一張卡片的額度。　• 詳細：看讀到的完整文字。

卡片狀態：
  • 「免費方案」：頁面上沒有額度數字，但看到「免費方案」字樣（例如 Perplexity 的「免費方案 · 升級」）。
    免費方案通常沒有可查的剩餘額度，用完時網站才會提示。
  • 「讀不到資料」：頁面上找不到額度，也沒看到免費方案字樣；可按「詳細」看讀到的文字。
  • 「失敗」：通常是尚未登入，按「登入」在瀏覽器登入後再讀取。

請注意：
  • 多數 AI 服務的使用條款禁止自動化存取網站，可能導致帳號被限制，風險由你自行承擔。
  • 程式只在你按下按鈕時讀取，不會自動定時執行。
  • 遇到機器人驗證（例如「確認你是真人」），請在瀏覽器中手動完成後再讀取。
  • 網站改版後可能讀不到；按卡片的「詳細」可看讀到的完整文字，網址可在「設定 → 網頁讀取」修改。
"""

PROVIDERS = {
    "deepseek": {
        "title": "DeepSeek",
        "links": [
            ("開啟 API keys 頁面", "https://platform.deepseek.com/api_keys"),
            ("官方說明文件（查詢餘額）", "https://api-docs.deepseek.com/zh-cn/api/get-user-balance"),
        ],
        "text": """\
【必填】API 金鑰（開頭為 sk-）—— 一般金鑰即可，不需要管理員權限

  1. 登入 DeepSeek 開放平台（platform.deepseek.com），不是聊天網頁 chat.deepseek.com。
  2. 左側選單 → API keys → 「創建 API key」。
  3. 輸入名稱（例如 AIUsageDashboard）後建立，複製金鑰（只會顯示這一次）。
  4. 本程式 →「⚙ 設定」→「DeepSeek」分頁 → 貼到「API 金鑰」→ 儲存。

會顯示：
  • API 是否可用（餘額是否足夠）
  • 總餘額、儲值餘額、贈送餘額（依幣別：人民幣或美元）

注意：
  • 查詢餘額不會花錢。
  • DeepSeek 網頁版／App 是免費使用，沒有額度可查；這裡查的是 API 帳戶餘額。
""",
    },
    "typesafe": {
        "title": "TypeSafe (Jev)",
        "links": [
            ("開啟 TypeSafe 網站（主控台／API 金鑰）", "https://typesafe.ai"),
            ("官方說明文件", "https://docs.typesafe.ai"),
        ],
        "text": """\
【必填】TypeSafe API 金鑰

  1. 登入 TypeSafe 主控台（typesafe.ai）。
  2. 找到 API keys（API 金鑰）→ 建立新的金鑰，名稱可填 AIUsageDashboard。
  3. 複製金鑰（通常只會顯示這一次）。
  4. 本程式 →「⚙ 設定」→「TypeSafe (Jev) API」分頁 → 貼到「API 金鑰」→ 儲存。
  （也可以改用環境變數 TYPESAFE_API_KEY，和官方 SDK 相同。）

會顯示：
  • 金鑰是否有效
  • 帳戶可用的模型（例如 jev-latest）與發布日期
  • 若 API 回應帶有速率限制資訊，顯示目前時段的請求次數／Token 已使用比例

注意：
  • TypeSafe 目前沒有提供查詢餘額、點數或帳單的 API，所以這張卡片看不到剩餘金額；
    請到 TypeSafe 主控台查看帳單與用量。
  • 本程式只呼叫「列出模型」（GET /v1/models），不會呼叫 Jev，不會花費額度。
""",
    },
    "poe": {
        "title": "Poe",
        "links": [
            ("開啟 Poe API 金鑰頁面", "https://poe.com/api/keys"),
            ("Poe 訂閱與點數", "https://poe.com/settings"),
        ],
        "text": """\
【必填】Poe API 金鑰

  1. 登入 poe.com，打開 poe.com/api/keys（API 金鑰頁面）。
  2. 建立或複製你的 API 金鑰（Poe 每個帳號有一把金鑰，可以重新產生）。
  3. 本程式 →「⚙ 設定」→「Poe API」分頁 → 貼到「API 金鑰」→ 儲存。
  （也可以改用環境變數 POE_API_KEY。）

會顯示：
  • 剩餘點數（訂閱點數＋加購點數）
  • 今天和最近 30 天用掉多少點（從點數使用紀錄加總）

注意：
  • 查詢點數不會花費點數；本程式只呼叫 api.poe.com 的 /usage/current_balance 和 /usage/points_history。
  • 金鑰等於你帳號的點數使用權，不要分享給別人；金鑰外洩時到 poe.com/api/keys 重新產生。
""",
    },
}
