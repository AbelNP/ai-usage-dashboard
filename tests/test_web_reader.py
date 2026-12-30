"""網頁讀取測試：文字解析的單元測試，以及（有安裝 Playwright 時）用本機假網頁跑真的瀏覽器。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import web_reader  # noqa: E402

CLAUDE_LIKE = """
Settings
Usage
Plan usage limits
Current session
Resets in 3 hr 12 min
45% used
Weekly limits
All models
Resets Mon 9:00 AM
12% used
Last updated: less than a minute ago
"""

HTML_USAGE = "<html><body><nav>Home Settings</nav><main>" + "".join(
    f"<div>{ln}</div>" for ln in CLAUDE_LIKE.strip().splitlines()) + \
    "<script>document.querySelector('main').insertAdjacentHTML('beforeend','<div>Extra credits: 3 remaining</div>');" \
    "setTimeout(() => document.querySelector('main').insertAdjacentHTML('beforeend'," \
    "'<h3>上限重設</h3><div>完整重設 <span>ⓘ</span></div><div>於 12月11日 上午6:00 [GMT+8] 到期</div>" \
    "<button>免費重設</button>'), 7000);</script>" \
    "</main></body></html>"
HTML_LOGIN = "<html><body><h1>Log in</h1><button>Continue with Google</button></body></html>"


# 點數只在頭像選單裡（點了才出現），模擬 Google Flow
HTML_FLOW = """<html><body><header><span>Google Flow</span>
<button aria-label="Google 帳戶：Alex" style="position:absolute;top:10px;right:10px;width:32px;height:32px"
 onclick="document.getElementById('m').innerHTML='PRO<br>1,050 點 Google Flow 點數<br>重設時間：12月27日中午12:47'">a</button>
</header><main><h1>Meet the new image editor</h1></main><div id="m"></div></body></html>"""


# 分段載入：第一個百分比先出現，每週上限 4 秒後才出現（模擬 Claude 用量頁）
HTML_SLOW = """<html><body><div>目前工作階段</div><div>已使用 59%</div><div id="w"></div>
<script>setTimeout(function(){document.getElementById('w').innerText='本週\\n已使用 25%';}, 4000);</script>
</body></html>"""


# 用量在「⚙ 設定 → 用量」的視窗裡（模擬 Gemini Notebook）
HTML_NOTEBOOK_APP = """<html><body><header style="height:60px">Gemini Notebook 全部 探索 集合
<button style="position:absolute;top:10px;right:140px;width:32px;height:32px"><span>grid_view</span></button>
<button style="position:absolute;top:10px;right:100px;width:32px;height:32px"><span>view_list</span></button>
<extendable-button aria-label="設定" style="position:absolute;top:10px;right:60px;width:32px;height:32px;display:block"><button
 id="gear" style="width:32px;height:32px"><span class="material-symbols">settings</span></button></extendable-button>
<a aria-label="Google 帳戶：F" style="position:absolute;top:10px;right:10px;width:32px;height:32px">F</a></header>
<main><h1>歡迎使用 Gemini Notebook</h1><div>心理學、行為、親職教育</div><div>閱讀進度 80%</div></main>
<script>customElements.define('extendable-button', class extends HTMLElement { constructor() { super();
 this.attachShadow({mode: 'open'}).innerHTML = '<slot></slot>'; }});
document.getElementById('gear').addEventListener('click', (e) => { e.stopPropagation();
  if (!e.isTrusted) return;  // 跟 Google 一樣：只接受真正的滑鼠點擊
  const m = document.getElementById('menu'); m.style.display = m.style.display === 'block' ? 'none' : 'block'; });</script>
<div id="menu" role="menu" style="display:none">
<div role="menuitem"><span>notifications</span><span>通知</span></div>
<div role="menuitem" onclick="if (event.isTrusted) document.getElementById('dlg').style.display='block'"><span>data_usage</span><span>用量</span></div>
<div role="menuitem"><span>edit</span><span>管理訂閱</span></div></div>
<div id="dlg" style="display:none"><h2>Gemini Notebook AI 用量與限制</h2>
<div>Gemini Notebook 目前 AI 用量</div><div>已使用 3%</div><div>重設時間為 上午11:37</div>
<div>每週上限</div><div>已使用 12%</div><div>重設時間為 12月15日 下午1:37</div>
<div>升級至 AI Ultra：享有 AI Pro 方案 5 倍的使用額度</div><button>升級</button></div>
</body></html>"""
# 真實網頁可能把整個介面放在 iframe 裡：外層只有一個框架
HTML_NOTEBOOK = """<html><body style="margin:0"><iframe src="/notebook-app"
 style="border:0;width:100vw;height:100vh"></iframe></body></html>"""

# Antigravity：背景分頁只畫出外框（Skip to main content／feedback），畫面上永遠讀不到用量；
# 但網頁一載入就會自己呼叫 GetUserQuotaSummary，擴充功能旁聽那筆回應就能讀到
AG_RPC = "/$rpc/google.gca.aicode.v1alpha.JetskiRemoteAgentProxyService/"
HTML_AG = """<html><body><a href='#m'>Skip to main content</a><div>feedback</div><script>
const h = {"Content-Type": "application/json+protobuf"};
fetch("%sGetUserAccountSettings", {method: "POST", headers: h, body: "[]"});
setTimeout(() => {
  const x = new XMLHttpRequest();
  x.open("POST", "%sGetUserQuotaSummary");
  x.setRequestHeader("Content-Type", "application/json+protobuf");
  x.send("[]");
}, 1500);
</script></body></html>""" % (AG_RPC, AG_RPC)
AG_QUOTA = """[[[null,[[[["gemini-weekly","Weekly Limit Remaining","weekly",0.9644207,null,["1797316094"],
"You have used some of your weekly limit, it will fully refresh in 4 days, 19 hours."],
["gemini-5h","Five Hour Limit Remaining","5h",0.94986665,null,["1796915634"],
"You have used some of your 5-hour limit, it will fully refresh in 4 hours, 19 minutes."]],
"Gemini Models","Models within this group: Gemini"],
[[["3p-weekly","Weekly Limit Remaining","weekly",1],["3p-5h","Five Hour Limit Remaining","5h",1]],
"Claude and GPT models","Models within this group: Claude"]],"Within each group, models share limits."]]]"""
AG_SETTINGS = '[[null,"Google AI Pro",null,[1]]]'

# Gemini Notebook 首頁：有 WIZ_global_data（at token），用量要呼叫 batchexecute 的 EylDcb RPC 才拿得到
HTML_NB_RPC = """<html><head><script>window.WIZ_global_data = {SNlM0e: "test-at-token", FdrFJe: "123", cfb2h: "boq_test"};
</script></head><body><h1>Gemini Notebook</h1><div>閱讀進度 80%</div></body></html>"""
NB_RPC_CALLS = []
# Google Flow 首頁：點數要呼叫 batchexecute 的 nzlxg RPC 才拿得到（不用點頭像選單）
HTML_FLOW_RPC = """<html><head><script>window.WIZ_global_data = {SNlM0e: "test-at-token", FdrFJe: "456", cfb2h: "boq_flow"};
</script></head><body><header><span>Google Flow</span></header><main><h1>Meet the new image editor</h1></main></body></html>"""


def flow_rpc_response() -> str:
    import json as _json
    import time as _time
    data = [1050, 1, 2, 2, None, 1050, [int(_time.time()) + 17 * 86400, 70000000]]
    line = _json.dumps([["wrb.fr", "nzlxg", _json.dumps(data), None, None, None, "generic"], ["di", 276]])
    return ")]}'\n\n" + str(len(line)) + "\n" + line + "\n25\n[[\"e\",4,null,null,184]]\n"


def nb_rpc_response() -> str:
    import json as _json
    import time as _time
    now = int(_time.time())
    data = [1, [[None, None, None, None, 2, [now + 4 * 86400, 0], 0.8272633940476191, 99.17273660595238],
                [None, None, None, None, 1, [now + 3 * 3600, 0], 8.597016891666666, 91.40298310833333]],
            None, [[1, True, 6, 3, 1, 9.725]]]
    line = _json.dumps([["wrb.fr", "EylDcb", _json.dumps(data), None, None, None, "generic"], ["di", 592]])
    return ")]}'\n\n" + str(len(line)) + "\n" + line + "\n26\n[[\"e\",4,null,null,1260]]\n"


HTML_HIGGS = """<html><body><header style="height:60px">Image Video Audio Arena More
<button style="position:absolute;top:10px;right:60px;width:110px;height:32px">Upgrade</button>
<button id="gift" style="position:absolute;top:10px;right:10px;width:32px;height:32px"><svg width="20" height="20"></svg></button>
</header><main><h2>Plus Plan</h2><div>Credits</div><div>740 left</div></main>
<div id="pop" style="display:none"><div>Special offers</div>
<div><b>Higgsfield Isekai</b> 3 days</div><div>2 Free Generations</div><button>Get</button>
<div>Higgsfield Genjutsu</div><div>2 free generations</div><button>Try</button>
<div>Other</div><div>Higgsfield MCP &amp; CLI</div><div>Generate content with agents</div><button>Try</button>
<div>50 bonus credits</div><div>Connect &amp; verify in Discord</div><button>Connect</button></div>
<script>document.getElementById('gift').addEventListener('mouseenter',
 () => setTimeout(() => { document.getElementById('pop').style.display = 'block'; }, 300));
document.getElementById('gift').addEventListener('click', () => { document.body.innerHTML = 'CLICKED'; });</script>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        from urllib.parse import parse_qs, urlparse
        n = int(self.headers.get("Content-Length") or 0)
        form = parse_qs(self.rfile.read(n).decode())
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path.startswith(AG_RPC):
            data = (AG_QUOTA if u.path.endswith("GetUserQuotaSummary") else AG_SETTINGS).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json+protobuf; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        NB_RPC_CALLS.append((u.path, q, form))
        good_at = form.get("at") == ["test-at-token"]
        if (u.path == "/_/LabsTailwindUi/data/batchexecute" and q.get("rpcids") == ["EylDcb"] and good_at
                and "EylDcb" in form.get("f.req", [""])[0]):
            ok, text = True, nb_rpc_response()
        elif (u.path == "/_/AiSandboxAngularFrontend/data/batchexecute" and q.get("rpcids") == ["nzlxg"] and good_at
                and form.get("f.req") == ['[[["nzlxg","[]",null,"generic"]]]']):
            ok, text = True, flow_rpc_response()
        else:
            ok, text = False, "bad request"
        data = text.encode()
        self.send_response(200 if ok else 400)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/usage":
            body, status, extra = HTML_USAGE, 200, {}
        elif self.path == "/protected":
            body, status, extra = "", 302, {"Location": "/login?next=/protected"}
        elif self.path == "/notebook":
            body, status, extra = HTML_NOTEBOOK, 200, {}
        elif self.path == "/notebook-app":
            body, status, extra = HTML_NOTEBOOK_APP, 200, {}
        elif self.path == "/flowrpc":
            body, status, extra = HTML_FLOW_RPC, 200, {}
        elif self.path == "/nbrpc":
            body, status, extra = HTML_NB_RPC, 200, {}
        elif self.path == "/ag":
            body, status, extra = HTML_AG, 200, {}
        elif self.path in ("/manus-tick", "/manus-home-tick"):
            body, status, extra = (MANUS_DIALOG if self.path == "/manus-tick" else MANUS_HOME), 200, {}
        elif self.path == "/claude-slow":
            # 第一次只有側邊欄（文字很長、沒有用量），重新載入後才有用量
            CLAUDE_LOADS.append(1)
            body, status, extra = (CLAUDE_SIDEBAR if len(CLAUDE_LOADS) == 1 else CLAUDE_FULL), 200, {}
        elif self.path == "/chatgpt-usage":
            body, status, extra = CHATGPT_PAGE, 200, {}
        elif self.path == "/api/auth/session":
            body, status, extra = json.dumps({"user": {"email": "someone@example.com"},
                                              "accessToken": "test-chatgpt-token"}), 200, {}
        elif self.path == "/backend-api/wham/rate-limit-reset-credits":
            ok = self.headers.get("Authorization") == "Bearer test-chatgpt-token"
            body, status, extra = (json.dumps(chatgpt_reset_credits()) if ok else "{}"), (200 if ok else 401), {}
        elif self.path == "/higgs":
            body, status, extra = HTML_HIGGS, 200, {}
        elif self.path == "/upgrade-trap":
            # 規則要擴充功能去點「升級」：安全限制應該擋下來，頁面不會出現 CLICKED
            body, status, extra = ("<html><body><h1>Kimi 訂閱</h1><p>總使用量 12%</p>"
                                   "<button onclick=\"document.body.insertAdjacentHTML('beforeend','<p>CLICKED</p>')\">升級</button>"
                                   "</body></html>"), 200, {}
        elif self.path == "/qwen-usage":
            body, status, extra = QWEN_PAGE, 200, {}
        elif self.path == "/reset-trap":
            # 規則要擴充功能去點「免費重設」：會用掉使用者的重設券，安全限制應該擋下來
            body, status, extra = ("<html><body><h1>Kimi 訂閱</h1><p>總使用量 12%</p>"
                                   "<button onclick=\"document.body.insertAdjacentHTML('beforeend','<p>CLICKED</p>')\">免費重設</button>"
                                   "</body></html>"), 200, {}
        elif self.path == "/slow":
            body, status, extra = HTML_SLOW, 200, {}
        elif self.path == "/flow":
            body, status, extra = HTML_FLOW, 200, {}
        elif self.path.startswith("/login"):
            body, status, extra = HTML_LOGIN, 200, {}
        else:
            body, status, extra = "<html><body>empty</body></html>", 200, {}
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)


# Qwen：用量頁有「Agent 用量」「影片積分」兩個分頁，點了才換內容；旁邊有「升級」不能點
QWEN_PAGE = ("<html><body><h2>用量</h2><button>升級</button>"
             "<div role='tablist'><div role='tab' onclick=\"show('a',event)\">Agent 用量</div>"
             "<div role='tab' onclick=\"show('v',event)\">影片積分</div></div><div id='c'></div><script>"
             "const C={a:'<p>方案額度</p><p>每週額度</p><p>7 天 0 小時後重置</p><p>剩餘</p><p>100%</p>',"
             "v:'<div><div>40</div><div>積分</div></div><div><span>訂閱 0</span><div>|</div><span>獎勵 40</span></div><h3>積分記錄</h3>'};"
             # 只理會真的滑鼠點擊（event.isTrusted）：程式產生的點擊不會換內容，要改用真實點擊
             "function show(k,e){if(!e.isTrusted)return;setTimeout(()=>{document.getElementById('c').innerHTML=C[k]},300)}"
             "document.getElementById('c').innerHTML=C.a</script></body></html>")


# Manus：首頁有每秒跳動的倒數計時（畫面永遠不會完全不動）
_TICK = ("<p id='cd'>34:05:32</p><script>let n=0;setInterval(()=>{n++;"
         "document.getElementById('cd').textContent='34:05:'+String(59-n%60).padStart(2,'0')},400)</script>")
MANUS_HOME = ("<html><body><nav><p>新建任務</p><p>Alex Chen</p><p>免費計畫</p><p>升級</p><p>1,247</p></nav>"
              "<p>72 小時內每天可獲得 1 份免費簡報</p>" + _TICK + "</body></html>")
MANUS_DIALOG = MANUS_HOME.replace("</body>", "<div role='dialog'><h2>用量與計費</h2><p>免費</p><p>升級</p>"
                                  "<p>積分</p><p>1,000</p><p>免費點數</p><p>1,000</p><p>每日刷新積分</p><p>247</p>"
                                  "<p>每天 16:00 刷新為 300</p></div></body>")
CLAUDE_LOADS: list = []
CLAUDE_SIDEBAR = ("<html><body><nav>導覽 新增 搜尋 專案 成品 最近項目 " +
                  " ".join(f"<p>範例對話標題第 {i} 則，討論一些日常問題與工作上的安排</p>" for i in range(20)) +
                  "</nav></body></html>")
CLAUDE_FULL = CLAUDE_SIDEBAR.replace("</nav>", "</nav><main><h2>方案用量限制</h2><p>目前工作階段</p><p>於 下午3:00 重設</p>"
                                     "<p>已使用 51%</p><p>本週</p><p>星期一上午9:00 重設</p><p>已使用 24%</p>"
                                     "<p>上限重設</p></main>")


# ChatGPT 用量頁（畫面上只畫出一張重設卡）＋免費重設 API（兩張）
CHATGPT_PAGE = ("<html><body><h1>使用情況</h1><p>每週上限</p><p>16 小時 13 分鐘 後重設</p><p>剩餘 91%</p>"
                "<p>用量上限重設</p><p>可用 2</p><p>完整重置（每週 + 5 小時）</p>"
                "<p>到期時間：12月13日 上午6:08 [GMT+8]</p></body></html>")


def chatgpt_reset_credits():
    now = datetime.now(timezone.utc)
    def credit(days):
        return {"id": "RateLimitResetCredit_test", "reset_type": "codex_rate_limits", "is_supported_by_plan": True,
                "status": "available", "granted_at": now.isoformat(),
                "expires_at": (now + timedelta(days=days)).isoformat().replace("+00:00", "Z"),
                "title": "完整重置（每週 + 5 小時）", "description": "感謝使用 Codex！您已獲得一次免費的速率限制重置。"}
    used = dict(credit(9), status="redeemed")
    return {"credits": [credit(2), credit(15), used], "available_count": 2, "total_earned_count": 0}


CHATGPT_LIKE = """
使用情況
追蹤你的使用量並檢視使用上限
你的方案
ChatGPT Plus
$690/月
方案限制
Codex、「工作」、工作區代理程式和 ChatGPT for Excel 共用此用量。不包含「對話」模式中的對話。如需增加用量，請升級你的方案
5 小時用量上限
3 小時 27 分鐘 後重設
剩餘 96%
每週上限
1 天 17 小時 後重設
剩餘 94%
用量上限重設
使用一次重置，即可恢復你的 5 小時或每週用量額度，或同時恢復兩者
可用 2
完整重置（每週 + 5 小時）
到期時間：12月13日 上午6:08 [GMT+8]
完整重置（每週 + 5 小時）
到期時間：12月26日 下午12:28 [GMT+8]
"""


class ExtractTests(unittest.TestCase):
    def test_extract_gemini_like(self):
        text = ("用量限制\nPRO\n方案限制決定了你在一段時間內可使用的 Gemini 額度。進階模型和功能可能需要更高的用量。瞭解詳情\n"
                "剛才更新\n目前用量\n已使用 0%\n重設時間：下午4:32\n每週上限\n重設時間：12月11日下午5:32\n已使用 2%\n"
                "訂閱 AI Ultra 即享 5 倍用量\n每月 $3,300\n升級\n用量設定\n額外用量\n關閉")
        ms = web_reader.extract_metrics(text)
        pct = {m.label: m.value for m in ms if m.value}
        self.assertEqual(pct, {"目前用量（已使用）": "0%", "每週上限（已使用）": "2%"})
        self.assertFalse(any("Ultra" in m.label for m in ms))  # 升級廣告不列入
        # 重設時間併到它說明的上限下面（目前用量的寫在後面、每週上限的寫在前面），不再單獨一列
        hints = {m.label: m.hint for m in ms if m.value}
        self.assertEqual(hints, {"目前用量（已使用）": "重設時間：下午4:32", "每週上限（已使用）": "重設時間：12月11日下午5:32"})
        self.assertFalse(any(not m.value for m in ms))

    def test_extract_left(self):
        ms = web_reader.extract_metrics("user2026\nPlus Plan\nAdd members\nCredits\n740 left\nTop-up credits\nGet")
        self.assertIn(("Credits（剩餘）", "740"), [(m.label, m.value) for m in ms])

    def test_free_plan_detected(self):
        for text in ("perplexity\n免費方案 · 升級\n首頁\n探索",
                     "Account\nFree\nUpgrade\nSettings",
                     "Settings\nCurrent plan: Free\nPreferences"):
            res = web_reader.result_from_text("X", "https://x/", "https://x/settings", text)
            self.assertEqual(res.raw.get("plan"), "free", text)
            self.assertEqual([(m.label, m.value) for m in res.metrics], [("方案", "免費方案")])

    def test_copilot_free(self):
        text = ("Microsoft 帳戶\nChen Alex\n檢視我的權益\n帳戶\n訂用帳戶\n訂閱\n您的首月為免費\n"
                "在單一便利的訂閱中，在線上或離線存取生產力應用程式、安全雲端儲存空間、進階安全性等。\n免費試用\n深入了解\n"
                "有預付產品金鑰嗎? 開始您的訂閱\nMicrosoft 儲存空間\n包含 Microsoft 帳戶中的檔案、相片、附件等其他內容\n"
                "總計已使用\n< 0.1GB / 5 GB\n取得更多儲存空間\n已使用 < 1%\nOneDrive\nOutlook (Attachments)")
        res = web_reader.result_from_text("Copilot", "https://account.microsoft.com/services",
                                          "https://account.microsoft.com/services", text)
        self.assertEqual(res.raw.get("plan"), "free")
        self.assertEqual([(m.label, m.value) for m in res.metrics], [("方案", "免費方案")])

    def test_copilot_free_with_other_numbers(self):
        # 頁面下方還有其他數字（例如 Rewards 點數）、頁首有「登入」字樣，仍要判斷為免費方案
        text = ("Microsoft 帳戶\n使用其他帳戶登入\n訂閱\n您的首月為免費\n免費試用\n深入了解\n"
                "Microsoft Rewards\n可用點數 1,234 點\nMicrosoft 儲存空間\n已使用 < 1%")
        res = web_reader.result_from_text("Copilot", "https://account.microsoft.com/services",
                                          "https://account.microsoft.com/services", text)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.raw.get("plan"), "free")
        self.assertEqual((res.metrics[0].label, res.metrics[0].value), ("方案", "免費方案"))
        self.assertFalse(any("儲存" in m.label for m in res.metrics))

    def test_free_plan_not_misdetected(self):
        for text in ("Offers\n2 Free Generations\nGet", "Pricing\nFree\n$0\nPro\n$20",
                     "Plus Plan\nCredits\n740 left"):
            res = web_reader.result_from_text("X", "https://x/", "https://x/settings", text)
            self.assertNotEqual(res.raw.get("plan"), "free", text)

    def test_extract_credits(self):
        ms = web_reader.extract_metrics("Subscription\nCreator plan\nCredits\n1,250 credits\nAuto-Refill\nCredits: 300\nUpgrade")
        vals = {m.label: m.value for m in ms}
        self.assertEqual(vals.get("Credits"), "1,250 點")
        self.assertEqual(vals.get("Auto-Refill（Credits）"), "300 點")

    def test_extract_claude_reset(self):
        text = ("您的使用量\nPro\n進度正常。到星期一重設時，您的額度應仍綽綽有餘。\n目前工作階段\n於 下午3:00 重設\n已使用 59%\n"
                "本週\n星期一上午9:00 重設\n已使用 25%\n上限重設\n完整重設\n於 12月11日 上午6:00 [GMT+8] 到期\n免費重設")
        ms = web_reader.extract_metrics(text)
        vals = [(m.label, m.value) for m in ms]
        self.assertIn(("目前工作階段（已使用）", "59%"), vals)
        self.assertIn(("本週（已使用）", "25%"), vals)
        self.assertIn(("完整重設", "12/11 06:00 到期"), vals)

    def test_claude_settings_dialog_duet(self):
        """Claude 設定視窗的使用量：百分比單獨一行，另有 Claude Duet 的金額額度。"""
        text = ("設定\n您的使用量\nPro\n進度正常。到星期一重設時，您的額度應仍綽綽有餘。\n目前工作階段\n於 下午2:50 重設\n13%\n"
                "本週\n星期一上午9:00 重設\n13%\n由我們為您負擔的使用量\n此使用量來自優惠額度，因此不計入您的 5 小時或每週上限。\n"
                "Claude Duet 額度\n週一上午9:00 重設\n已使用 US$120 / US$500\n涵蓋大部分 Claude Duet 工作。")
        url = "https://claude.ai/new#settings/usage"
        res = web_reader.result_from_text("Claude", url, url, text)
        web_reader.apply_site_parser(res, "claude")
        web_reader.apply_plan(res, "claude")
        ms = {m.label: m for m in res.metrics}
        self.assertEqual(ms["方案"].value, "Claude Pro")
        self.assertEqual(ms["目前工作階段（已使用）"].value, "13%")
        self.assertEqual(ms["本週（已使用）"].value, "13%")
        duet = ms["Claude Duet 額度（已使用）"]
        self.assertEqual((duet.value, duet.hint), ("US$120 / US$500", "週一上午9:00 重設"))
        self.assertAlmostEqual(duet.ratio, 0.24)
        self.assertNotIn("已使用 US$120 / US$500", ms)
        self.assertNotIn("週一上午9:00 重設", ms)

    def test_claude_holiday_page(self):
        """節日活動：用量列旁多了「2 倍」標籤和「現在：…（共 5 小時）」，上方有活動橫幅；名稱不能認錯，橫幅不當成額度。"""
        text = ("您的使用量\nPro\n2 倍使用量及一次免費重設\n作為節日禮物，在 1月3日 下午4:00 [PT] 前您最多可享有 2 倍的使用量，"
                "另可獲得一次使用量限制重設，須於 12月25日 下午3:59 [GMT+8] 前使用。\n免費重設\n"
                "目前工作階段\n2 倍\n於 上午9:50 重設\n現在：4 小時 13 分（共 5 小時）\n15%\n"
                "本週\n星期一上午9:00 重設\n目前：第 3 天（共 7 天）\n34%\n由我們為您負擔的使用量\n"
                "歲末使用量\n1月3日 結束\n可用 2 倍久\nClaude Duet 額度\n週一上午9:00 重設\n已使用 US$10.25 / US$500\n"
                "上限重設次數\n完整重設\n於 12月25日 下午3:59 [GMT+8] 到期\n免費重設")
        url = "https://claude.ai/new#settings/usage"
        res = web_reader.result_from_text("Claude", url, url, text)
        web_reader.apply_site_parser(res, "claude")
        got = [(m.label, m.value, m.hint) for m in res.metrics if not m.value.endswith("到期")]
        self.assertEqual(got, [("目前工作階段（已使用）", "15%", "於 上午9:50 重設"),
                               ("本週（已使用）", "34%", "星期一上午9:00 重設"),
                               ("Claude Duet 額度（已使用）", "US$10.25 / US$500", "週一上午9:00 重設"),
                               ("🎁 歲末使用量", "2 倍用量", "1月3日 結束")])
        web_reader.apply_free_resets(res)
        self.assertEqual(res.raw["free_resets"], 1)
        # 另一種進度說明的寫法
        other = text.replace("現在：4 小時 13 分（共 5 小時）", "現在：5 小時中的 14 分鐘")
        res = web_reader.result_from_text("Claude", url, url, other)
        web_reader.apply_site_parser(res, "claude")
        self.assertEqual(res.metrics[0].label, "目前工作階段（已使用）")

    def test_claude_week_detail(self):
        """「本週」展開後的 Claude Code／對話／Cowork 是細項，不能把本週變成圓餅圖；「最高 2 倍」寫在說明。"""
        base = ("您的使用量\nPro\n目前工作階段\n2 倍\n於 下午3:30 重設\n現在：1 小時 30 分（共 5 小時）\n19%\n"
                "本週\n最高 2 倍\n星期一上午9:00 重設\n目前：第 3 天（共 7 天）\n17%\n")
        url = "https://claude.ai/new#settings/usage"
        for text, detail in ((base, []), (base + "Claude Code\n8%\n對話\n8%\nCowork\n1%\n",
                                          [("　└ Claude Code", "8%"), ("　└ 對話", "8%"), ("　└ Cowork", "1%")])):
            res = web_reader.result_from_text("Claude", url, url, text)
            web_reader.apply_site_parser(res, "claude")
            got = [(m.label, m.value) for m in res.metrics]
            self.assertEqual(got, [("目前工作階段（已使用）", "19%"), ("本週（已使用）", "17%")] + detail)
            self.assertEqual(res.metrics[1].hint, "星期一上午9:00 重設；節日加碼 最高 2 倍")
            self.assertFalse(res.metrics[1].slices)

    def test_grok_dashboard(self):
        text = ("Welcome, alex.\nPremium\nRenews Jan 26, 2027\nUpgrade\n1%\nused\nResets Dec 17, 2026 (UTC)\n"
                "Grok Bot 1%\nWeekly included usage\nAdditional usage\nAuto top-up\nBuy credits\n$0.00\n"
                "used this month\nResets Jan 1, 2027 (UTC) · Set monthly limit\nCredit balance\n$12.50\nGrok Build")
        url = "https://grok.com/dashboard"
        res = web_reader.result_from_text("Grok", url, url, text)
        web_reader.apply_site_parser(res, "grok")
        web_reader.apply_plan(res, "grok")
        got = [(m.label, m.value, m.hint) for m in res.metrics]
        self.assertIn(("方案", "Grok Premium", ""), got)
        self.assertIn(("每週額度（已使用）", "1%", "Resets Dec 17, 2026 (UTC)"), got)
        self.assertIn(("　└ Grok Bot", "1%", ""), got)
        self.assertIn(("加購用量（本月）", "$0.00", "2027/1/1 重設（UTC）"), got)
        self.assertIn(("預付點數餘額", "$12.50", ""), got)

    def test_grok_breakdown_donut(self):
        text = ("Welcome, alex.\nPremium\nRenews Jan 26, 2027\nUpgrade\n72%\nused\nResets Dec 11\n"
                "Grok Bot 42%\nGrok Build 12%\nImagine 11%\nChat 7%\nWeekly included usage")
        ms = web_reader.extract_metrics(text)
        donut = [m for m in ms if m.slices]
        self.assertEqual(len(donut), 1)
        self.assertEqual((donut[0].label, donut[0].value), ("Premium（used）", "72%"))
        self.assertEqual(donut[0].slices, [("Grok Bot", 42.0), ("Grok Build", 12.0), ("Imagine", 11.0), ("Chat", 7.0)])
        self.assertEqual(donut[0].hint, "Resets Dec 11")

    def test_claude_share_donut(self):
        text = ("目前工作階段\n於 下午3:00 重設\n已使用 51%\n本週\n星期一上午9:00 重設\n已使用 24%\n"
                "Claude Code\n30%\n對話\n1%\nCowork\n69%")
        ms = web_reader.extract_metrics(text)
        vals = [(m.label, m.value) for m in ms if not m.slices]
        self.assertIn(("目前工作階段（已使用）", "51%"), vals)
        self.assertIn(("本週（已使用）", "24%"), vals)
        donut = [m for m in ms if m.slices]
        self.assertEqual(donut[0].slices, [("Claude Code", 30.0), ("對話", 1.0), ("Cowork", 69.0)])
        self.assertIsNone(donut[0].ratio)

    def test_independent_limits_not_grouped(self):
        for text in (CHATGPT_LIKE, CLAUDE_LIKE, "目前用量\n已使用 50%\n每週上限\n已使用 50%"):
            self.assertFalse(any(m.slices for m in web_reader.extract_metrics(text)), text)

    def test_weekly_reset(self):
        from datetime import datetime
        from quota_monitor.providers.base import Metric, ProviderResult
        now = datetime(2026, 12, 9, 4, 30)  # 週三
        self.assertEqual(web_reader.next_weekly_reset(4, "01:13", now), datetime(2026, 12, 11, 1, 13))
        # 剛好過了重設時間 → 下週
        self.assertEqual(web_reader.next_weekly_reset(4, "01:13", datetime(2026, 12, 11, 1, 14)),
                         datetime(2026, 12, 18, 1, 13))
        res = ProviderResult("Grok", metrics=[Metric("Resets Dec 11", ""), Metric("Premium（used）", "72%", 0.72)])
        web_reader.apply_weekly_reset(res, 4, "01:13", now)
        m = res.metrics[0]
        self.assertEqual((m.label, m.value), ("下次重設", "12/11（五）01:13"))
        self.assertEqual(m.hint, "還有 1 天 20 小時")
        # 什麼都沒讀到（人機驗證頁）：不要只靠設定補一行「下次重設」，否則會被當成讀取成功
        empty = ProviderResult("Grok", notes=["頁面上找不到額度相關的文字"])
        web_reader.apply_weekly_reset(empty, 4, "01:13", now)
        self.assertEqual(empty.metrics, [])

    def test_credit_total(self):
        from quota_monitor.providers.base import ProviderResult
        res = ProviderResult("Higgsfield", metrics=web_reader.extract_metrics("Plus Plan\nCredits\n740 left\nTop-up credits"))
        web_reader.apply_credit_total(res, 1000)
        m = res.metrics[0]
        self.assertEqual((m.label, m.value, m.hint), ("點數（已使用）", "260 / 1,000", "剩餘 740 點"))
        self.assertAlmostEqual(m.ratio, 0.26)
        res = ProviderResult("Higgsfield", metrics=web_reader.extract_metrics("Credits\n1,250 credits"))
        web_reader.apply_credit_total(res, 1000)
        self.assertIsNone(res.metrics[0].ratio)  # 剩餘比總數多：不換算，提示使用者
        self.assertTrue(res.notes)

    def test_flow_daily_plus_monthly(self):
        text = "PRO\n切換帳戶\n800 點 Google Flow 點數\n重設時間：12月27日中午12:47\n升級"
        res = web_reader.result_from_text("Google Flow 點數", "https://flow.google.com",
                                          "https://flow.google.com/", text, web_reader.LOGIN_HINT_EXTENSION)
        web_reader.apply_credit_total(res, 1000, 50)
        m = res.metrics[0]
        self.assertEqual((m.label, m.value, m.hint),
                         ("點數（已使用）", "250 / 1,050", "剩餘 800 點（每日 50＋每月 1,000）"))
        self.assertIn("點數重設", [x.label for x in res.metrics])  # 網頁自己的重設時間保留
        web_reader.apply_monthly_reset(res, 27, "02:19")
        self.assertEqual([x.label for x in res.metrics].count("點數重設"), 1)  # 不重複加

    def test_free_resets(self):
        now = datetime(2026, 12, 10, 12, 0)
        for avail in ("可用 2", "可用\n2", "可用2"):
            text = ("每週上限\n16 小時 13 分鐘 後重設\n剩餘 91%\n用量上限重設\n"
                    "使用一次重置，即可恢復你的 5 小時或每週用量額度，或同時恢復兩者\n" + avail + "\n歷史紀錄\n"
                    "完整重置（每週 + 5 小時）\n到期時間：12月13日 上午6:08 [GMT+8]\n使用重置\n"
                    "完整重置（每週 + 5 小時）\n到期時間：12月26日 下午12:28 [GMT+8]\n使用重置")
            res = web_reader.result_from_text("ChatGPT", "u", "https://chatgpt.com/settings/usage", text)
            web_reader.apply_free_resets(res, now)
            got = [(m.label, m.value) for m in res.metrics if m.label.startswith(("🔄", "　└"))]
            self.assertEqual(got, [("🔄 免費重設", "可用 2 次"),
                                   ("　└ 每週+5小時", "12/13 06:08 到期"),
                                   ("　└ 每週+5小時", "12/26 12:28 到期")], avail)
            self.assertEqual(sum(m.value.endswith("到期") for m in res.metrics), 2)  # 不重複
            self.assertEqual(res.raw["free_resets"], 2)
        # 擴充功能用 API 讀到的清單（有標記）優先，畫面上的同一批不重複算
        api = ("【ChatGPT 免費重設 API】\n可用 2\n完整重置（每週 + 5 小時）\n免費重設\n到期時間：12/13 06:08\n"
               "完整重置（每週 + 5 小時）\n免費重設\n到期時間：12/26 12:28\n【/ChatGPT 免費重設 API】\n")
        page = ("每週上限\n16 小時 13 分鐘 後重設\n剩餘 91%\n用量上限重設\n可用 2\n"
                "完整重置（每週 + 5 小時）\n到期時間：12月13日 上午6:08 [GMT+8]\n使用重置\n")
        res = web_reader.result_from_text("ChatGPT", "u", "https://chatgpt.com/settings/usage", api + page)
        web_reader.apply_free_resets(res, now)
        got = [(m.label, m.value) for m in res.metrics if m.label.startswith(("🔄", "　└"))]
        self.assertEqual(got, [("🔄 免費重設", "可用 2 次"),
                               ("　└ 每週+5小時", "12/13 06:08 到期"),
                               ("　└ 每週+5小時", "12/26 12:28 到期")])
        self.assertEqual(sum(m.value.endswith("到期") for m in res.metrics), 2)
        self.assertTrue(any(m.label == "每週上限" or "91" in m.value or "9%" in m.value for m in res.metrics))
        # ChatGPT 專用解析：「X 後重設」併進用量條的說明；API 清單的重設名稱不另外多一列空白列
        page2 = ("5 小時用量上限\n1 小時 52 分鐘 後重設\n已使用 5%\n每週上限\n6 天 20 小時 後重設\n已使用 1%\n")
        res = web_reader.result_from_text("ChatGPT", "u", "https://chatgpt.com/settings/usage", api + page2)
        self.assertTrue(web_reader.apply_site_parser(res, "chatgpt"))
        web_reader.apply_free_resets(res, now)
        rows = [(m.label, m.value, m.hint) for m in res.metrics]
        self.assertEqual(rows[:2], [("5 小時用量上限（已使用）", "5%", "1 小時 52 分鐘 後重設"),
                                    ("每週上限（已使用）", "1%", "6 天 20 小時 後重設")])
        self.assertFalse([r for r in rows if not r[1]], rows)  # 沒有空白值的多餘列
        text = "本週\n已使用 25%\n上限重設\n完整重設\n於 12月11日 上午6:00 [GMT+8] 到期\n免費重設"
        res = web_reader.result_from_text("Claude", "u", "https://claude.ai/settings/usage", text)
        web_reader.apply_free_resets(res, now)
        got = [(m.label, m.value, m.hint) for m in res.metrics if m.label.startswith(("🔄", "　└"))]
        self.assertEqual(got, [("🔄 免費重設", "可用 1 次", ""),
                               ("　└ 完整重設", "12/11 06:00 到期", "剩 18 小時，快過期了")])
        self.assertEqual(web_reader.deadlines(res)[0][0], "完整重設")
        res = web_reader.result_from_text("Claude", "u", "https://claude.ai/settings/usage", "本週\n已使用 25%")
        web_reader.apply_free_resets(res, now)
        self.assertEqual(len(res.metrics), 1)  # 沒有重設卡就不加

    def test_free_reset_layouts(self):
        p = web_reader.parse_free_resets
        self.assertEqual(p("上限重設\n完整重設\n免費重設\n於 12月11日 上午6:00 [GMT+8] 到期"),
                         (1, [("完整重設", "12/11 06:00", True)]))  # 標籤夾在中間
        self.assertEqual(p("Limit resets\nFull reset\nFree\nExpires Dec 11, 6:00 AM\nReset for free"),
                         (1, [("Full reset", "Dec 11, 6:00 AM", True)]))
        self.assertEqual(p("完整重設\n有效期限至 12月11日 上午6:00\n使用"), (1, [("完整重設", "12/11 06:00", False)]))
        self.assertEqual(p("本週\n已使用 25%\n免費重設"), (1, []))  # 只有按鈕：至少提醒有一次
        self.assertEqual(p("本週\n已使用 25%\n星期一上午9:00 重設"), (None, []))

    def test_offers(self):
        from quota_monitor.providers.base import ProviderResult
        text = ("Image\nSpecial offers\nHiggsfield Isekai 3 days\n2 Free Generations\nGet\n"
                "Higgsfield Genjutsu\n2 free generations\nTry\nOther\nHiggsfield MCP & CLI\n"
                "Generate content with agents\nTry\n50 bonus credits\nConnect & verify in Discord\nConnect\n"
                "Explore\nCommunity\nTrending\nPricing\nAbout\nCareers")
        got = [(m.label, m.value, m.hint) for m in web_reader.parse_offers(text)]
        self.assertEqual(got, [("🎁 Higgsfield Isekai", "剩 3 天", "2 Free Generations"),
                               ("🎁 Higgsfield Genjutsu", "", "2 free generations"),
                               ("🔗 Higgsfield MCP & CLI", "", "Generate content with agents"),
                               ("🔗 50 bonus credits", "", "Connect & verify in Discord")])
        self.assertEqual(web_reader.parse_offers("Credits\n740 left"), [])
        res = ProviderResult("Higgsfield", metrics=web_reader.extract_metrics("Credits\n740 left"))
        res.raw = {"extra_text": text}
        web_reader.apply_credit_total(res, 1000)
        web_reader.apply_offers(res, "higgsfield")
        self.assertEqual(res.metrics[0].label, "點數（已使用）")  # 「50 bonus credits」不會被當成剩餘點數
        self.assertEqual(len(res.metrics), 5)

    def test_monthly_reset(self):
        from quota_monitor.providers.base import ProviderResult
        nxt = web_reader.next_monthly_reset
        self.assertEqual(nxt(27, "02:19", datetime(2026, 12, 10, 12, 0)), datetime(2026, 12, 27, 2, 19))
        self.assertEqual(nxt(27, "02:19", datetime(2026, 12, 27, 2, 20)), datetime(2027, 1, 27, 2, 19))
        self.assertEqual(nxt(31, "00:00", datetime(2027, 2, 1)), datetime(2027, 2, 28, 0, 0))  # 2 月沒有 31 號
        res = ProviderResult("Higgsfield", metrics=web_reader.extract_metrics("Plus Plan\nCredits\n740 left"))
        web_reader.apply_credit_total(res, 1000)
        web_reader.apply_monthly_reset(res, 27, "02:19", datetime(2026, 12, 10, 12, 0))
        m = res.metrics[1]
        self.assertEqual((m.label, m.value, m.hint), ("點數重設", "12/27（日）02:19", "還有 16 天 14 小時"))
        from quota_monitor import ranking
        r = ranking.rank_one("higgsfield", "Higgsfield", res, datetime(2026, 12, 10, 12, 0))
        self.assertAlmostEqual(r.reset_hours, 16 * 24 + 14 + 19 / 60, places=2)

    def test_promo_lines_ignored(self):
        for promo in ("購買使用量額度\n最高省 30%", "購買使用量額度 最高省 30%", "Upgrade Plan 65% OFF",
                      "Save up to 20%"):
            text = "本週\n已使用 25%\n" + promo
            ms = web_reader.extract_metrics(text)
            self.assertEqual([(m.label, m.value) for m in ms], [("本週（已使用）", "25%")], promo)

    def test_detect_plan(self):
        d = web_reader.detect_plan
        self.assertEqual(d("claude", "設定\nAlex\nPro plan\n使用量"), "Claude Pro")
        self.assertEqual(d("claude", "Alex\nMax plan (5x)\n"), "Claude Max 5x")
        self.assertEqual(d("chatgpt", "Alex Chen\nPlus\n使用情況"), "ChatGPT Plus")
        self.assertEqual(d("chatgpt", CHATGPT_LIKE), "ChatGPT Plus")
        self.assertEqual(d("gemini", "Gemini\nPRO\n用量限制"), "Gemini Pro")
        self.assertEqual(d("grok", "Premium\n72%\nused"), "Grok Premium")
        self.assertEqual(d("grok", "Welcome\nPremium\nRenews Jan 26, 2027\nUpgrade\n72%"), "Grok Premium")
        self.assertEqual(d("claude", "您的使用量\nPro\n目前工作階段"), "Claude Pro")
        self.assertEqual(d("grok", "SuperGrok Heavy\n10%"), "SuperGrok Heavy")
        self.assertEqual(d("higgsfield", "user2026\nPlus Plan\nCredits\n740 left"), "Higgsfield Plus Plan")
        self.assertEqual(d("perplexity", "帳戶\nPerplexity Pro\n"), "Perplexity Pro")
        self.assertEqual(d("copilot", "Microsoft 365 Family\n管理"), "Microsoft 365 Family")

    def test_google_flow_credits(self):
        text = ("Google Flow\nFlow Music\nFlow TV\nMeet the new image editor\nGoogle\nAlex\nalex@example.com\n"
                "PRO\n切換帳戶\n1,050 點 Google Flow 點數\n重設時間：12月27日中午12:47\n升級\n管理訂閱項目")
        res = web_reader.result_from_text("Google Flow 點數", "https://flow.google.com",
                                          "https://flow.google.com/", text)
        web_reader.apply_plan(res, "flow")
        got = [(m.label, m.value) for m in res.metrics]
        self.assertEqual(got, [("方案", "Google AI Pro"), ("剩餘點數", "1,050 點"), ("點數重設", "12/27 12:47")])

    def test_antigravity(self):
        text = ("Models & Usage\nManage your model quota and credits.\nPlan\nYour plan: Google AI Pro\n"
                "You can upgrade to a Google AI Ultra plan to receive higher rate limits.\nUpgrade to AI Ultra\n"
                "Gemini Models\nWeekly Limit Remaining\n"
                "You have used some of your weekly limit, it will fully refresh in 5 days, 4 hours.\n99%\n"
                "Five Hour Limit Remaining\n100%\nClaude and GPT models\nWeekly Limit Remaining\n100%\n"
                "Five Hour Limit Remaining\n70%")
        url = "https://antigravity.google.com/remote?settingsOpen=true&settingsScreen=Models"
        res = web_reader.result_from_text("Antigravity", url, url, text)
        web_reader.apply_site_parser(res, "antigravity")
        web_reader.apply_plan(res, "antigravity")
        got = [(m.label, m.value) for m in res.metrics]
        self.assertEqual(got, [("方案", "Google AI Pro"), ("Gemini・每週（已使用）", "1%"),
                               ("Gemini・5 小時（已使用）", "0%"), ("Claude／GPT・每週（已使用）", "0%"),
                               ("Claude／GPT・5 小時（已使用）", "30%")])
        self.assertEqual(res.metrics[1].hint, "5 天 4 小時 後完全恢復")
        self.assertAlmostEqual(res.metrics[4].ratio, 0.3)

    def test_manus(self):
        text = ("Alex\n個人版\n用量與計費\n任務\n網站與遊戲\n電腦\n電話\n免費\n升級\n積分\n1,000\n免費點數\n1,000\n"
                "每日刷新積分\n300\n每天 16:00 刷新為 300\n積分歷史")
        url = "https://manus.im/app"
        res = web_reader.result_from_text("Manus", url, url, text)
        web_reader.apply_site_parser(res, "manus")
        web_reader.apply_plan(res, "manus")
        got = [(m.label, m.value) for m in res.metrics]
        self.assertEqual(got, [("方案", "免費方案"), ("剩餘積分（合計）", "1,300 點"), ("　└ 積分", "1,000 點"),
                               ("　└ 每日刷新積分", "剩 300 / 300 點")])
        # 實際畫面：積分 1,000、每日刷新積分 247（每天 16:00 刷新為 300）
        text = ("免費\n升級\n積分\n1,000\n免費點數\n1,000\n每日刷新積分\n247\n每天 16:00 刷新為 300")
        res = web_reader.result_from_text("Manus", url, url, text)
        web_reader.apply_site_parser(res, "manus")
        ms = {m.label: m for m in res.metrics}
        self.assertEqual(ms["剩餘積分（合計）"].value, "1,247 點")
        self.assertEqual(ms["　└ 積分"].hint, "其中免費點數 1,000 點")
        self.assertEqual((ms["　└ 每日刷新積分"].value, ms["　└ 每日刷新積分"].hint), ("剩 247 / 300 點", "已用 53 點；每天 16:00 刷新為 300"))
        self.assertAlmostEqual(ms["　└ 每日刷新積分"].ratio, 53 / 300)
        self.assertFalse([n for n in res.notes if "沒有顯示" in n])
        # 首頁（沒打開用量與計費）：左下角「免費計畫／升級／1,247」
        home = ("新建任務\nCtrl+⇧+O\n資料庫\n任務\n請介紹某工具\n1\n賺取 2,500 點數\n每邀請一位好友\nAlex Chen\n"
                "Manus 2.0 Lite\n免費計畫\n升級\n1,247\n72 小時內每天可獲得 1 份免費簡報\n34\n:\n05\n:\n32\n我能為你做什麼？")
        res = web_reader.result_from_text("Manus", url, url, home)
        web_reader.apply_site_parser(res, "manus")
        web_reader.apply_plan(res, "manus")
        got = [(m.label, m.value) for m in res.metrics]
        self.assertEqual(got, [("方案", "免費方案"), ("剩餘積分", "1,247 點")])
        en = "Free\nUpgrade\nCredits\n2,350\nFree credits\n350\nDaily refresh credits\n300\nRefreshes to 300 at 16:00 every day"
        res = web_reader.result_from_text("Manus", url, url, en)
        web_reader.apply_site_parser(res, "manus")
        got = dict((m.label, m.value) for m in res.metrics)
        self.assertEqual(got.get("剩餘積分（合計）"), "2,650 點")
        self.assertEqual(got.get("　└ 積分"), "2,350 點")
        self.assertEqual(got.get("　└ 每日刷新積分"), "剩 300 / 300 點")

    def test_qwen_free(self):
        text = ("設定\n通用\n用量\n帳單\n用量\n升級\nAgent 用量\n影片積分\n方案額度\n"
                "Qwen Code、Agent 模式、Coder 和深入研究共享使用額度，不包含一般對話，如需取得更多額度，請升級方案。\n"
                "每週額度\n7 天 1 小時後重置\n剩餘 100%\n額度重置\n使用重置卡恢復每週額度\n暫無重置次數\n歷史紀錄")
        url = "https://chat.qwen.ai/settings/usage-billing"
        res = web_reader.result_from_text("Qwen", url, url, text)
        web_reader.apply_plan(res, "qwen")
        got = [(m.label, m.value) for m in res.metrics]
        self.assertEqual(got[0], ("方案", "免費方案"))
        self.assertIn(("每週額度（已使用）", "0%"), got)
        self.assertIn(("每週額度（已使用）", "7 天 1 小時後重置"), [(m.label, m.hint) for m in res.metrics])
        self.assertNotIn(("7 天 1 小時後重置", ""), got)
        self.assertEqual(res.raw.get("plan"), "free")
        # 側邊欄寫 Free，或付費方案名稱
        self.assertEqual(web_reader.detect_plan("qwen", "Alex Chen\nFree\n升級"), "免費方案")
        self.assertEqual(web_reader.detect_plan("qwen", "Alex Chen\nPro"), "Qwen Pro")

    def test_kimi_free(self):
        text = ("返回\n帳號與安全\n我的訂閱\nFree\n升級以解鎖更多功能\n升級訂閱\n用量進度\n總使用量  2.25%\n"
                "檢視明細\nKimi\n2027-01-10 10:09 後重置")
        url = "https://kimi.ai/settings/subscription"
        res = web_reader.result_from_text("Kimi", url, url, text)
        web_reader.apply_plan(res, "kimi")
        got = [(m.label, m.value) for m in res.metrics]
        self.assertEqual(got[0], ("方案", "免費方案"))
        self.assertIn(("總使用量", "2.25%"), got)
        self.assertIn(("總使用量", "2027-01-10 10:09 後重置"), [(m.label, m.hint) for m in res.metrics])
        self.assertEqual(res.raw.get("plan"), "free")
        self.assertEqual(web_reader.detect_plan("kimi", "我的訂閱\nAllegretto\n用量進度"), "Kimi Allegretto")

    def test_every_site_has_home_url(self):
        for key in web_reader.DEFAULT_SITES:
            self.assertTrue(web_reader.HOME_URLS.get(key, "").startswith("https://"), key)

    def test_gemini_notebook(self):
        def run(upgrade):
            text = ("Gemini Notebook\n我的筆記本\n除濕機韌體研發外包...\n2026年11月8日 · 1 個來源\n"
                    "Gemini Notebook AI 用量與限制\nGemini Notebook 在一段時間內的用量上限，視方案限制而定。\n"
                    "Gemini Notebook 目前 AI 用量\n已使用 0%\n重設時間為 上午11:37\n每週上限\n已使用 0%\n"
                    f"重設時間為 12月15日 下午1:37\n{upgrade}\n升級")
            u = "https://notebook.google.com/"
            res = web_reader.result_from_text("Gemini Notebook", u, u, text)
            web_reader.apply_site_parser(res, "notebook")
            web_reader.apply_plan(res, "notebook")
            return res
        pro = run("升級至 AI Ultra：享有 AI Pro 方案 5 倍的使用額度")
        got = [(m.label, m.value, m.hint) for m in pro.metrics]
        self.assertEqual(got, [("方案", "Google AI Pro", ""), ("目前 AI 用量（已使用）", "0%", "重設時間為 上午11:37"),
                               ("每週上限（已使用）", "0%", "重設時間為 12月15日 下午1:37")])
        free = run("升級至 AI Plus：享有目前方案兩倍的使用額度")
        self.assertEqual(free.metrics[0].value, "免費方案")
        self.assertEqual(free.raw.get("plan"), "free")

    def test_plan_not_from_upsell_or_price_table(self):
        d = web_reader.detect_plan
        self.assertEqual(d("gemini", "訂閱 AI Ultra 即享 5 倍用量\n已使用 2%"), "")
        self.assertEqual(d("chatgpt", "Plus\nUS$20 / month\nPro\nUS$200 / month"), "")
        self.assertEqual(d("claude", "Upgrade to Pro plan\n"), "")

    def test_apply_plan(self):
        res = web_reader.result_from_text("ChatGPT", "https://chatgpt.com/x", "https://chatgpt.com/x",
                                          "Plus\n5 小時用量上限\n剩餘 96%")
        web_reader.apply_plan(res, "chatgpt")
        self.assertEqual((res.metrics[0].label, res.metrics[0].value), ("方案", "ChatGPT Plus"))
        web_reader.apply_plan(res, "chatgpt", "ChatGPT Pro")  # 手動填寫的優先
        self.assertEqual([m.value for m in res.metrics if m.label == "方案"], ["ChatGPT Pro"])
        free = web_reader.result_from_text("P", "https://a.b/s", "https://a.b/s", "免費方案 · 升級")
        web_reader.apply_plan(free, "perplexity")
        self.assertEqual([m.value for m in free.metrics if m.label == "方案"], ["免費方案"])

    def test_extract_chatgpt_like(self):
        ms = web_reader.extract_metrics(CHATGPT_LIKE)
        pct = {m.label: m for m in ms if m.value.endswith("%")}
        self.assertEqual({k: m.value for k, m in pct.items()},
                         {"5 小時用量上限（已使用）": "4%", "每週上限（已使用）": "6%"})
        self.assertAlmostEqual(pct["5 小時用量上限（已使用）"].ratio, 0.04)
        self.assertFalse(pct["每週上限（已使用）"].higher_is_better)
        labels = [m.label for m in ms]
        self.assertEqual(pct["5 小時用量上限（已使用）"].hint, "3 小時 27 分鐘 後重設")
        self.assertEqual(pct["每週上限（已使用）"].hint, "1 天 17 小時 後重設")
        self.assertNotIn("3 小時 27 分鐘 後重設", labels)
        vals = [(m.label, m.value) for m in ms]
        self.assertIn(("用量上限重設（可用次數）", "2 次"), vals)
        self.assertIn(("完整重置(每週+5小時)", "12/13 06:08 到期"), vals)
        self.assertIn(("完整重置(每週+5小時)", "12/26 12:28 到期"), vals)
        self.assertFalse(any(lb.startswith("到期時間") for lb in labels))
        self.assertFalse(any("即可恢復" in lb for lb in labels))  # 說明句子不列入
        self.assertEqual(labels.count("5 小時用量上限"), 0)  # 小標題已併進百分比那一行

    def test_extract_claude_like(self):
        ms = web_reader.extract_metrics(CLAUDE_LIKE)
        pct = [m for m in ms if m.value.endswith("%")]
        self.assertEqual([m.value for m in pct], ["45%", "12%"])
        self.assertAlmostEqual(pct[0].ratio, 0.45)
        self.assertFalse(pct[0].higher_is_better)
        self.assertEqual(pct[0].label, "Current session（used）")
        self.assertEqual(pct[1].label, "All models（used）")
        labels = [m.label for m in ms]
        self.assertEqual(pct[0].hint, "Resets in 3 hr 12 min")
        self.assertNotIn("Settings", labels)  # 純標題（沒有數字）不顯示

    def test_percent_label_from_previous_line(self):
        ms = web_reader.extract_metrics("每週額度\n80%\n")
        self.assertEqual(ms[0].label, "每週額度")
        self.assertEqual(ms[0].value, "80%")

    def test_remaining_converted_to_used(self):
        ms = web_reader.extract_metrics("剩餘額度 30%")
        self.assertEqual((ms[0].label, ms[0].value), ("已使用額度", "70%"))
        self.assertAlmostEqual(ms[0].ratio, 0.7)
        self.assertFalse(ms[0].higher_is_better)
        ms = web_reader.extract_metrics("Weekly limit\n12.5% left")
        self.assertEqual((ms[0].label, ms[0].value), ("Weekly limit（used）", "87.5%"))

    def test_login_detection(self):
        self.assertTrue(web_reader.looks_like_login("https://x.com/login", "", False))
        self.assertTrue(web_reader.looks_like_login("https://x.com/a", "Log in to continue", False))
        self.assertFalse(web_reader.looks_like_login("https://x.com/a", "Log in\n45% used", True))


CHROMIUM = os.environ.get("TEST_CHROMIUM_PATH")


@unittest.skipUnless(CHROMIUM, "設定 TEST_CHROMIUM_PATH 才跑瀏覽器測試")
class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        os.environ["LOCALAPPDATA"] = cls.tmp
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def test_read_sites(self):
        got = {}
        opts = web_reader.BrowserOptions(channel=None, executable_path=CHROMIUM, headless=True)
        web_reader.read_sites([("a", "A", self.base + "/usage"), ("b", "B", self.base + "/protected")],
                              opts, lambda k, r: got.__setitem__(k, r))
        a, b = got["a"], got["b"]
        self.assertEqual(a.errors, [])
        values = {m.label: m.value for m in a.metrics}
        self.assertEqual(values.get("Current session（used）"), "45%")
        self.assertEqual(values.get("All models（used）"), "12%")
        self.assertEqual(values.get("Extra credits remaining"), "3 點")  # JavaScript 產生的內容也讀得到
        self.assertTrue(b.errors and "尚未登入" in b.errors[0])
        self.assertTrue(Path(self.tmp, "AIQuotaMonitor", "browser-profile").exists())

    def test_missing_browser_reports_error(self):
        got = {}
        opts = web_reader.BrowserOptions(channel=None, executable_path="/nonexistent/chrome", headless=True)
        web_reader.read_sites([("a", "A", self.base + "/usage")], opts, lambda k, r: got.__setitem__(k, r))
        self.assertEqual(got["a"].status, "error")


class CleanupTests(unittest.TestCase):
    def test_icon_words_and_empty_rows_dropped(self):
        # 圖示字型的「info」不是標題；「使用 Microsoft 365 網頁版」沒有數值也不是重設時間
        ms = web_reader.extract_metrics("目前用量\ninfo\n已使用 2%\n重設時間：下午12:32\n使用 Microsoft 365 網頁版")
        self.assertEqual([(m.label, m.value, m.hint) for m in ms],
                         [("目前用量（已使用）", "2%", "重設時間：下午12:32")])

    def test_qwen_video_credits(self):
        from quota_monitor.sites.qwen import parse_video_credits

        m = parse_video_credits("Agent 用量\n影片積分\n40 積分\n訂閱 0 | 獎勵 40\n積分紀錄")
        self.assertEqual((m.label, m.value), ("影片積分", "40 點"))
        self.assertIn("訂閱 0、獎勵 40", m.hint)
        m = parse_video_credits("影片积分\n1,200 积分\n订阅 1000 | 奖励 200")
        self.assertEqual(m.value, "1,200 點")
        self.assertIn("訂閱 1000、獎勵 200", m.hint)
        m = parse_video_credits("影片積分\n40\n積分\n訂閱\n0\n|\n獎勵\n40\n積分紀錄")  # 數字和單位分成不同行
        self.assertEqual(m.value, "40 點")
        self.assertIn("訂閱 0、獎勵 40", m.hint)
        self.assertIsNone(parse_video_credits("Agent 用量\n影片積分\n剩餘 100%\n積分紀錄"))
        self.assertIsNone(parse_video_credits(""))

        res = web_reader.result_from_text("Qwen", "u", "https://chat.qwen.ai/settings/usage-billing",
                                          "Agent 用量\n每週額度\n剩餘 100%")
        res.raw["extra_text"] = "影片積分\n40 積分\n訂閱 0 | 獎勵 40"
        web_reader.apply_page_extras(res, "qwen")
        web_reader.apply_page_extras(res, "qwen")  # 不會重複加
        self.assertEqual([x.label for x in res.metrics].count("影片積分"), 1)

    def test_remaining_word_on_its_own_line(self):
        """Qwen：「剩餘」和「100%」分成兩行、或寫簡體「剩余」：都是剩餘，不能當成已使用 100%。"""
        for tail, used in (("剩餘\n100%", "0%"), ("剩余 100%", "0%"), ("剩余\n35%", "65%"), ("剩餘 100%", "0%")):
            ms = web_reader.extract_metrics("每週額度\n7 天 0 小時後重置\n" + tail)
            self.assertEqual([(m.label, m.value) for m in ms], [("每週額度（已使用）", used)], tail)

    def test_free_reset_cards_not_attached(self):
        ms = web_reader.extract_metrics("每週上限\n已使用 5%\n完整重置（每週 + 5 小時）")
        self.assertEqual(ms[0].hint, "")

    def test_redirect_to_other_site(self):
        from quota_monitor import pipeline, ranking
        text = "Weekly included usage\n18%\nused\nResets Dec 17, 2026 (UTC)"
        res = web_reader.result_from_text("Kimi", "https://kimi.ai/settings/subscription",
                                          "https://grok.com/dashboard/usage?product=kimi", text)
        settings = {"web": {"sites": {}, "mode": "extension"}}
        out = pipeline.finish_web_result(res, "kimi", settings, save_cache=False)
        self.assertEqual(out.raw.get("merged_into"), "grok")
        self.assertEqual([(m.label, m.value) for m in out.metrics], [("用量", "見「Grok 訂閱」卡片")])
        r = ranking.rank_one("kimi", "Kimi", out)
        self.assertEqual(r.tier, "併入他家")
        self.assertIsNone(r.remaining)
        self.assertIn("Grok", r.advice)

    def test_no_redirect_for_own_or_login_host(self):
        f = web_reader.redirected_to_site
        self.assertIsNone(f("kimi", "https://kimi.ai/settings/subscription"))
        self.assertIsNone(f("kimi", "https://kimi.com/"))
        self.assertIsNone(f("github_copilot", "https://github.com/login"))
        self.assertIsNone(f("gemini", "https://accounts.google.com/signin"))
        self.assertEqual(f("kimi", "https://grok.com/dashboard/usage"), "grok")



class HiggsfieldPoolTests(unittest.TestCase):
    """「74% of maximum credit pool」是剩餘比例，不是已使用（之前被當成已使用 74%，總覽顯示只剩 26%）。"""

    def test_pool_is_remaining(self):
        from quota_monitor import ranking
        for text in ("Plus Plan\nCredits\n741 left\n74%\nof maximum credit pool",
                     "Plus Plan\nCredits\n741 left\n74% of maximum credit pool",
                     "Plus Plan\n741 credits\nof maximum credit pool\n74%"):
            res = web_reader.result_from_text("Higgsfield", "u", "https://higgsfield.ai/me/settings", text)
            self.assertTrue(web_reader.apply_site_parser(res, "higgsfield"))
            pool = [m for m in res.metrics if m.label == "點數池（剩餘）"]
            self.assertEqual(len(pool), 1, text)
            self.assertTrue(pool[0].higher_is_better)
            self.assertFalse([m for m in res.metrics if m.value == "74%" and not m.higher_is_better], text)
            r = ranking.rank_one("higgsfield", "Higgsfield", res)
            self.assertEqual((r.remaining_text, r.tier), ("74%", "推薦"), text)
            web_reader.apply_credit_total(res, 1000)  # 換算成「已使用 / 總點數」後，點數池那列就重複了
            self.assertEqual([m.label for m in res.metrics if m.ratio is not None], ["點數（已使用）"])


if __name__ == "__main__":
    unittest.main()
