"""擴充功能模式測試：
  • 不開瀏覽器：用 HTTP 模擬擴充功能的回報流程與 token 檢查。
  • 設定 TEST_CHROMIUM_PATH 時：用真的 Chromium 載入擴充功能，從觸發頁一路跑到結果。
"""
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ext_helper import TEST_PORTS, paired_extension_dir  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import ext_bridge, web_reader  # noqa: E402
from quota_monitor.providers.base import Metric  # noqa: E402
from test_web_reader import Handler as SiteHandler  # noqa: E402


def post(url, body, headers=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


class Collector:
    def __init__(self):
        self.results = {}
        self.done = threading.Event()
        self.done_msg = None

    def on_result(self, k, r):
        self.results[k] = r

    def on_done(self, msg):
        self.done_msg = msg
        self.done.set()


SITES = [("claude", "Claude 訂閱", "https://claude.ai/settings/usage"),
         ("grok", "Grok 訂閱", "https://grok.com/dashboard"),
         ("copilot", "Copilot 點數", "https://account.microsoft.com/services")]


class SimulatedExtensionTests(unittest.TestCase):
    def setUp(self):
        os.environ.setdefault("NO_PROXY", "127.0.0.1")
        self.env = mock.patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp(prefix="aiud-pair-")})
        self.env.start()
        self.opened = []
        self.bridge = ext_bridge.Bridge(opener=self.opened.append, ports=TEST_PORTS)

    def tearDown(self):
        self.bridge.shutdown()
        self.env.stop()

    def test_full_flow(self):
        c = Collector()
        url = self.bridge.start(SITES, "chrome", c.on_result, c.on_done)
        self.assertEqual(self.opened, [url])
        page = urllib.request.urlopen(url, timeout=5).read().decode()
        job = json.loads(re.search(r'id="aiqm-job">(.*?)</script>', page).group(1))
        self.assertEqual([s["key"] for s in job["sites"]], ["claude", "grok", "copilot"])
        base, token = job["base"], job["token"]
        self.assertEqual(post(base + "/aiqm/hello", {"token": "wrong"}), 403)
        self.assertEqual(post(base + "/aiqm/hello", {"token": token}), 200)
        post(base + "/aiqm/result", {"token": token, "key": "claude", "url": "x",
                                     "final_url": "https://claude.ai/settings/usage",
                                     "text": "Current session\n45% used\nWeekly\n12% used"})
        post(base + "/aiqm/result", {"token": token, "key": "grok", "offsite": True, "error": "Cannot access"})
        post(base + "/aiqm/done", {"token": token})
        self.assertTrue(c.done.wait(5))
        self.assertEqual(c.results["claude"].status, "ok")
        self.assertIn("平常的瀏覽器", c.results["grok"].errors[0])
        self.assertEqual(c.results["copilot"].status, "error")  # 沒回傳的網站
        # 工作結束後 token 失效
        self.assertEqual(post(base + "/aiqm/hello", {"token": token}), 403)

    def test_no_extension_times_out(self):
        old = ext_bridge.HELLO_TIMEOUT
        ext_bridge.HELLO_TIMEOUT = 0.5
        try:
            c = Collector()
            self.bridge.start(SITES[:1], "chrome", c.on_result, c.on_done)
            self.assertTrue(c.done.wait(5))
            self.assertIn("擴充功能", c.results["claude"].errors[0])
        finally:
            ext_bridge.HELLO_TIMEOUT = old

    def _ws_connect(self, origin: str):
        import base64 as b64
        import socket as sk
        port = int(self.bridge.base.rsplit(":", 1)[1])
        s = sk.create_connection(("127.0.0.1", port), timeout=5)
        key = b64.b64encode(os.urandom(16)).decode()
        s.sendall((f"GET /aiqm/ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
                   f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                   f"Origin: {origin}\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = s.recv(1)
            if not chunk:
                break
            head += chunk
        return s, head.decode()

    @staticmethod
    def _ws_send(s, text: str) -> None:
        import struct as st
        data = text.encode()
        mask = os.urandom(4)
        head = (st.pack("!BB", 0x81, 0x80 | len(data)) if len(data) < 126
                else st.pack("!BBH", 0x81, 0x80 | 126, len(data)))
        s.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    @staticmethod
    def _ws_recv(s) -> str:
        import struct as st
        b1, b2 = s.recv(2)
        n = b2 & 0x7F
        if n == 126:
            n = st.unpack("!H", s.recv(2))[0]
        data = b""
        while len(data) < n:
            data += s.recv(n - len(data))
        return data.decode()

    def _ws_pair(self, secret=None):
        """模擬擴充功能連線並用配對碼完成互相確認身分。"""
        s, head = self._ws_connect("chrome-extension://abcdefghijklmnop")
        self.assertIn("101", head.split("\r\n")[0])
        challenge = json.loads(self._ws_recv(s))
        self.assertEqual(challenge["type"], "challenge")
        secret = secret or ext_bridge.pair_secret()
        self._ws_send(s, json.dumps({"type": "hello", "version": "test", "nonce": "n2",
                                     "proof": ext_bridge.sign(secret, "ext|" + challenge["nonce"])}))
        welcome = json.loads(self._ws_recv(s))
        self.assertEqual(welcome["type"], "welcome")
        self.assertEqual(welcome["proof"], ext_bridge.sign(secret, "app|n2"))  # 程式也證明自己知道配對碼
        self.assertTrue(self.bridge.wait_connected(3))
        return s

    def test_websocket_silent_client_times_out(self):
        """連進來卻不回答配對確認的本機程式：時間到就斷線，不會讓執行緒永遠卡住。"""
        old = ext_bridge.WS_AUTH_TIMEOUT
        ext_bridge.WS_AUTH_TIMEOUT = 0.5
        try:
            s, head = self._ws_connect("chrome-extension://abcdefghijklmnop")
            self.assertIn("101", head.split("\r\n")[0])
            json.loads(self._ws_recv(s))
            s.settimeout(5)
            self.assertEqual(s.recv(10), b"")  # 程式關閉連線
            s.close()
        finally:
            ext_bridge.WS_AUTH_TIMEOUT = old

    def test_post_from_web_page_is_rejected(self):
        """網頁（有自己的 Origin）或不是 JSON 的請求一律拒收，就算猜到 token 也一樣。"""
        url = self.bridge.base + "/aiqm/hello"
        self.assertEqual(post(url, {"token": "x"}, {"Origin": "https://evil.example"}), 403)
        self.assertEqual(post(url, {"token": "x"}, {"Content-Type": "text/plain"}), 415)

    def test_prepare_extension_removes_old_files(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": tempfile.mkdtemp()}):
            dst = ext_bridge.prepare_extension()
            (dst / "sites" / "removed_site.js").write_text("// 舊版的網站", encoding="utf-8")
            dst2 = ext_bridge.prepare_extension()
            self.assertFalse((dst2 / "sites" / "removed_site.js").exists())
            self.assertTrue((dst2 / "manifest.json").exists())
            self.assertTrue((dst2 / ext_bridge.PAIR_FILE).exists())

    def test_websocket_frames(self):
        """分段送來的訊息接起來；讀不滿（中途斷線）、超過 125 位元組的 ping 都當成連線結束。"""
        import io
        import struct as st

        def frame(op, data, fin=True):
            return st.pack("!BB", (0x80 if fin else 0) | op, len(data)) + data

        def read(raw):
            return ext_bridge._WsConn(None, io.BytesIO(raw)).read_message()

        self.assertEqual(read(frame(0x1, b'{"a":', fin=False) + frame(0x0, b'1}')), '{"a":1}')
        self.assertIsNone(read(frame(0x1, b"abcdef")[:-2]))
        self.assertIsNone(read(st.pack("!BBH", 0x89, 126, 200) + b"x" * 200))
        self.assertIsNone(read(frame(0x0, b"orphan")))

    def test_websocket_rejects_unpaired(self):
        """沒有配對碼（舊版）或配對碼不對的連線：不當成自己的擴充功能，也不送工作過去。"""
        for hello, problem in (({"type": "hello", "version": "1.21.0"}, ext_bridge.UNPAIRED),
                               ({"type": "hello", "version": "x", "nonce": "n", "proof": "0" * 64},
                                ext_bridge.PAIR_MISMATCH)):
            s, head = self._ws_connect("chrome-extension://abcdefghijklmnop")
            self.assertIn("101", head.split("\r\n")[0])
            json.loads(self._ws_recv(s))
            self._ws_send(s, json.dumps(hello))
            self.assertEqual(s.recv(10), b"")  # 程式關閉連線
            s.close()
            self.assertFalse(self.bridge.connected())
            self.assertEqual(self.bridge.pair_problem, problem)
        # 沒有收到擴充功能回應時，錯誤訊息說明配對問題
        old = ext_bridge.HELLO_TIMEOUT
        ext_bridge.HELLO_TIMEOUT = 0.5
        try:
            c = Collector()
            self.bridge.start(SITES[:1], "chrome", c.on_result, c.on_done)
            self.assertTrue(c.done.wait(5))
            self.assertIn("配對碼", c.results["claude"].errors[0])
        finally:
            ext_bridge.HELLO_TIMEOUT = old

    def test_busy_extension_reported_quickly(self):
        """擴充功能回覆「正在忙」：馬上結束並說明原因，不用等 30 秒、也不開觸發分頁。"""
        s = self._ws_pair()
        c = Collector()
        t0 = time.monotonic()
        self.bridge.start(SITES[:1], "chrome", c.on_result, c.on_done)
        job = json.loads(self._ws_recv(s))["job"]
        self._ws_send(s, json.dumps({"type": "busy", "token": job["token"]}))
        self.assertTrue(c.done.wait(5))
        self.assertLess(time.monotonic() - t0, 4)
        self.assertIn("正在處理另一次讀取", c.results["claude"].errors[0])
        self.assertEqual(self.opened, [])
        s.close()

    def test_timeout_sends_cancel(self):
        """程式這邊逾時結束：通知擴充功能取消；之後擴充功能再回報，程式會回 403（擴充功能看到就停）。"""
        s = self._ws_pair()
        c = Collector()
        old = ext_bridge.SITE_TIMEOUT
        ext_bridge.SITE_TIMEOUT = 1.0
        try:
            self.bridge.start(SITES[:2], "chrome", c.on_result, c.on_done)
            job = json.loads(self._ws_recv(s))["job"]
            base, token = job["base"], job["token"]
            self.assertEqual(post(base + "/aiqm/hello", {"token": token, "version": "x"}), 200)
            self.assertTrue(c.done.wait(6))
            msg = json.loads(self._ws_recv(s))
            self.assertEqual(msg, {"type": "cancel", "token": token})
            self.assertIn("逾時", c.results["claude"].errors[0])
            self.assertEqual(post(base + "/aiqm/ping", {"token": token}), 403)
        finally:
            ext_bridge.SITE_TIMEOUT = old
        s.close()

    def test_trigger_page_job_is_signed(self):
        c = Collector()
        url = self.bridge.start(SITES[:1], "chrome", c.on_result, c.on_done)
        page = urllib.request.urlopen(url, timeout=5).read().decode()
        job = json.loads(re.search(r'id="aiqm-job">(.*?)</script>', page).group(1))
        self.assertEqual(job["sig"], ext_bridge.sign(ext_bridge.pair_secret(), f"job|{job['token']}|{job['base']}"))

    def test_pair_secret_and_file(self):
        a = ext_bridge.pair_secret()
        self.assertEqual(len(a), 64)
        self.assertEqual(ext_bridge.pair_secret(), a)  # 第二次讀到同一組
        with tempfile.TemporaryDirectory() as d:
            ext_bridge.write_pair(Path(d))
            self.assertEqual(json.loads((Path(d) / "pair.json").read_text())["secret"], a)

    def test_url_allowed(self):
        self.assertTrue(ext_bridge.url_allowed("https://claude.ai/settings/usage"))
        self.assertTrue(ext_bridge.url_allowed("https://app.klingai.com/x"))
        self.assertFalse(ext_bridge.url_allowed("https://evil.example/claude.ai"))
        self.assertFalse(ext_bridge.url_allowed("http://claude.ai/"))
        self.assertFalse(ext_bridge.url_allowed("http://127.0.0.1:8080/admin"))  # 本機網址不是可以讀的網站
        self.assertFalse(ext_bridge.url_allowed("https://claude.ai.evil.example/"))
        self.assertIn("claude.ai", ext_bridge.allowed_hosts())
        self.assertNotIn("127.0.0.1", ext_bridge.allowed_hosts())

    def test_websocket_route(self):
        """擴充功能有常駐連線時：工作直接從 WebSocket 送過去，不開觸發分頁。"""
        s, head = self._ws_connect("http://evil.example")
        self.assertIn("403", head.split("\r\n")[0])  # 網頁不能連
        s.close()
        s = self._ws_pair()
        c = Collector()
        self.bridge.start(SITES[:1], "chrome", c.on_result, c.on_done)
        msg = json.loads(self._ws_recv(s))
        self.assertEqual(msg["type"], "job")
        job = msg["job"]
        self.assertEqual(job["base"], self.bridge.base)
        secret = ext_bridge.pair_secret()
        self.assertEqual(job["sig"], ext_bridge.sign(secret, f"job|{job['token']}|{job['base']}"))
        self.assertEqual(post(job["base"] + "/aiqm/hello", {"token": job["token"], "version": "x"}), 200)
        self.assertEqual(post(job["base"] + "/aiqm/ping", {"token": job["token"]}), 200)
        post(job["base"] + "/aiqm/result", {"token": job["token"], "key": "claude", "url": "x",
                                            "final_url": "https://claude.ai/settings/usage", "text": "Weekly\n12% used"})
        post(job["base"] + "/aiqm/done", {"token": job["token"]})
        self.assertTrue(c.done.wait(5))
        self.assertEqual(self.opened, [])  # 沒有開觸發分頁
        self.assertEqual(self.bridge.last_route, "常駐連線")
        s.close()

    def test_bundled_extension_files(self):
        d = ext_bridge.bundled_extension_dir()
        manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], 3)
        for f in ("background.js", "trigger.js", "capture.js", "site_rules.json", "lib/rules.js", "lib/page.js",
                  "lib/readers.js", "lib/common.js", "sites/_registry.js"):
            self.assertTrue((d / f).exists(), f)
        # background.js 載入的每個檔案都要存在；每個網站都有自己的檔案
        bg = (d / "background.js").read_text(encoding="utf-8")
        imported = re.findall(r'"((?:lib|sites)/[\w.]+\.js)"', bg.split("importScripts(", 1)[1].split(");", 1)[0])
        for f in imported:
            self.assertTrue((d / f).exists(), f)
        for key in web_reader.DEFAULT_SITES:
            self.assertIn(f"sites/{key}.js", imported)

    def test_prepare_extension_copies_subfolders(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"APPDATA": tmp}):
            old = os.environ.get("LOCALAPPDATA")
            os.environ["LOCALAPPDATA"] = tmp
            try:
                dst = ext_bridge.prepare_extension()
            finally:
                if old is None:
                    os.environ.pop("LOCALAPPDATA")
                else:
                    os.environ["LOCALAPPDATA"] = old
            self.assertTrue((dst / "sites" / "claude.js").exists())
            self.assertTrue((dst / "lib" / "page.js").exists())
            pair = json.loads((dst / "pair.json").read_text(encoding="utf-8"))
            self.assertEqual(pair["secret"], ext_bridge.pair_secret())


@unittest.skipUnless(os.environ.get("TEST_CHROMIUM_PATH"), "未設定 TEST_CHROMIUM_PATH")
class RealExtensionTests(unittest.TestCase):
    def test_extension_reads_pages(self):
        from playwright.sync_api import sync_playwright

        srv = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        site = f"http://127.0.0.1:{srv.server_port}"
        sites = [("claude", "Claude 訂閱", site + "/usage"),
                 ("chatgpt", "ChatGPT", site + "/protected"),
                 ("copilot", "Copilot 點數", site + "/other"),
                 ("flow", "Google Flow 點數", site + "/flow"),
                 ("gemini", "Gemini", site + "/slow"),
                 ("notebook", "Gemini Notebook", site + "/notebook"),
                 ("higgsfield", "Higgsfield 點數", site + "/higgs"),
                 ("antigravity", "Antigravity", site + "/ag")]
        ext = paired_extension_dir()
        c = Collector()
        opened = []
        # 先開好固定埠的伺服器：擴充功能一啟動就會連上，讀取時走常駐連線（不開觸發分頁）
        bridge = ext_bridge.Bridge(opener=opened.append, ports=TEST_PORTS)
        bridge.listen()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()  # 觸發頁會被擴充功能關掉，另外留一頁等待
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                self.assertTrue(bridge.wait_connected(20), "擴充功能沒有連上常駐連線")
                t0 = time.monotonic()
                bridge.start(sites, "chrome", c.on_result, c.on_done)
                for _ in range(400):
                    if c.done.is_set():
                        break
                    keep.wait_for_timeout(500)
                bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        self.assertTrue(c.done.is_set(), "擴充功能沒有完成")
        print(f"\n  讀 {len(sites)} 個網站（同時 3 個）花了 {time.monotonic() - t0:.0f} 秒", file=sys.stderr)
        self.assertEqual(opened, [])  # 沒有開觸發分頁
        self.assertEqual(bridge.last_route, "常駐連線")
        claude = c.results["claude"]
        self.assertEqual(claude.status, "ok", claude.errors)
        self.assertIn("45%", [m.value for m in claude.metrics])
        self.assertIn(("Extra credits remaining", "3 點"), [(m.label, m.value) for m in claude.metrics])  # 前端程式產生的文字
        self.assertEqual(web_reader.parse_free_resets(claude.raw["page_text"])[0], 1)  # 7 秒後才出現的「上限重設」也要等到
        self.assertTrue(c.results["chatgpt"].errors)  # 被導向登入頁
        self.assertEqual(c.results["copilot"].status, "empty")
        slow = [m.value for m in c.results["gemini"].metrics]  # 等頁面載完才讀，不會漏掉後出現的數字
        self.assertIn("59%", slow)
        self.assertIn("25%", slow)
        nb = [m.value for m in c.results["notebook"].metrics]  # 自動點「設定 → 用量」才讀得到
        self.assertIn("3%", nb, c.results["notebook"].raw.get("click_log"))
        self.assertIn("12%", nb)
        self.assertIn("齒輪：已點", c.results["notebook"].raw.get("click_log", ""))
        self.assertIn("RPC 讀取失敗", c.results["notebook"].raw.get("click_log", ""))  # 沒有 RPC 時改用點選
        higgs = c.results["higgsfield"]  # 滑鼠停在小禮物上才出現的優惠（只停留，不點擊）
        self.assertIn("Special offers", higgs.raw.get("extra_text", ""))
        self.assertNotIn("CLICKED", higgs.raw.get("extra_text", ""))
        offers = web_reader.parse_offers(higgs.raw["extra_text"])
        self.assertEqual(offers[0].label, "🎁 Higgsfield Isekai")
        ag = c.results["antigravity"]  # 畫面只有外框：旁聽網頁自己呼叫的 GetUserQuotaSummary 讀到
        web_reader.apply_site_parser(ag, "antigravity")
        web_reader.apply_plan(ag, "antigravity")
        got = [(m.label, m.value) for m in ag.metrics]
        self.assertIn(("Gemini・每週（已使用）", "4%"), got, (ag.raw.get("page_text"), ag.raw.get("click_log")))
        self.assertIn(("Gemini・5 小時（已使用）", "5%"), got)
        self.assertIn(("Claude／GPT・每週（已使用）", "0%"), got)
        self.assertIn(("方案", "Google AI Pro"), got)
        self.assertIn("旁聽到 GetUserQuotaSummary", ag.raw.get("click_log", ""))
        self.assertNotIn("切到前景", ag.raw.get("click_log", ""))
        flow = [(m.label, m.value) for m in c.results["flow"].metrics]  # 自動點開頭像選單才讀得到
        self.assertIn(("剩餘點數", "1,050 點"), flow)
        self.assertIn(("點數重設", "12/27 12:47"), flow)
        self.assertIn("RPC 讀取失敗", c.results["flow"].raw.get("click_log", ""))  # 沒有 RPC 時改點頭像選單

    def test_notebook_rpc(self):
        """Notebook 首頁直接呼叫 EylDcb RPC 讀用量，不用點齒輪。"""
        from playwright.sync_api import sync_playwright
        from test_web_reader import NB_RPC_CALLS

        srv = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        sites = [("notebook", "Gemini Notebook", f"http://127.0.0.1:{srv.server_port}/nbrpc"),
                 ("flow", "Google Flow 點數", f"http://127.0.0.1:{srv.server_port}/flowrpc")]
        ext = paired_extension_dir()
        c = Collector()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                # 不用固定埠：擴充功能找不到程式，改走舊的觸發分頁
                bridge = ext_bridge.Bridge(opener=lambda u: ctx.new_page().goto(u), ports=())
                bridge.start(sites, "chrome", c.on_result, c.on_done)
                for _ in range(120):
                    if c.done.is_set():
                        break
                    keep.wait_for_timeout(500)
                bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        self.assertTrue(c.done.is_set(), "擴充功能沒有完成")
        self.assertEqual(bridge.last_route, "觸發分頁")
        nb = c.results["notebook"]
        log = nb.raw.get("click_log", "")
        vals = [(m.label, m.value) for m in nb.metrics]
        self.assertIn("用 RPC 直接讀到用量", log, (log, nb.raw.get("page_text")))
        self.assertNotIn("齒輪", log)
        self.assertIn("9%", [v for _, v in vals], vals)
        self.assertIn("1%", [v for _, v in vals], vals)
        nb_call = [x for x in NB_RPC_CALLS if "EylDcb" in x[1].get("rpcids", [])][-1]
        self.assertEqual(nb_call[1].get("bl"), ["boq_test"])
        nb_call = [x for x in NB_RPC_CALLS if "EylDcb" in x[1].get("rpcids", [])][-1]
        self.assertEqual(nb_call[1].get("f.sid"), ["123"])
        flow = c.results["flow"]  # Flow：直接呼叫 nzlxg 讀點數，不用點頭像
        fv = [(m.label, m.value) for m in flow.metrics]
        self.assertIn(("剩餘點數", "1,050 點"), fv, (flow.raw.get("click_log"), flow.raw.get("page_text")))
        self.assertTrue(any(lbl == "點數重設" for lbl, _ in fv), fv)
        self.assertIn("用 RPC 直接讀到用量", flow.raw.get("click_log", ""))

    def test_manus_ticking_countdown(self):
        """Manus 首頁的倒數每秒在變：不能等「畫面不動」等到逾時。"""
        from playwright.sync_api import sync_playwright

        srv = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        ext = paired_extension_dir()
        times: dict = {}
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                for path in ("/manus-tick", "/manus-home-tick"):
                    c = Collector()
                    bridge = ext_bridge.Bridge(opener=lambda u: ctx.new_page().goto(u), ports=())
                    started = time.time()
                    bridge.start([("manus", "Manus 積分", base + path)], "chrome", c.on_result, c.on_done)
                    for _ in range(120):
                        if c.done.is_set():
                            break
                        keep.wait_for_timeout(250)
                    times[path] = (time.time() - started, c.results.get("manus"))
                    bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        print("\n  Manus：用量與計費 %.0f 秒、首頁 %.0f 秒" % (times["/manus-tick"][0], times["/manus-home-tick"][0]))
        for path, (secs, res) in times.items():
            self.assertIsNotNone(res, path)
            self.assertLess(secs, 20, path)
            web_reader.apply_site_parser(res, "manus")
        got = {m.label: m.value for m in times["/manus-tick"][1].metrics}
        self.assertEqual(got.get("剩餘積分（合計）"), "1,247 點", got)
        got = {m.label: m.value for m in times["/manus-home-tick"][1].metrics}
        self.assertEqual(got.get("剩餘積分"), "1,247 點", got)

    def test_cancel_closes_tabs_and_frees_extension(self):
        """程式取消一次讀取（逾時）：擴充功能關掉分頁、馬上可以接下一次讀取（不會一直「正在忙」）。"""
        from http.server import BaseHTTPRequestHandler

        from playwright.sync_api import sync_playwright

        release = threading.Event()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/hang":
                    release.wait(60)  # 網頁一直載入不完
                body = b"<html><body>Weekly usage<br>12% used</body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        ext = paired_extension_dir()
        bridge = ext_bridge.Bridge(opener=lambda u: None, ports=TEST_PORTS)
        bridge.listen()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                sw = ctx.service_workers[0]
                self.assertTrue(bridge.wait_connected(20), "擴充功能沒有連上常駐連線")
                c1 = Collector()
                bridge.start([("claude", "Claude", base + "/hang")], "chrome", c1.on_result, c1.on_done)
                job1 = next(iter(bridge._jobs.values()))
                self.assertTrue(job1.hello.wait(10))
                keep.wait_for_timeout(1500)
                hang_tabs = sw.evaluate("async () => (await chrome.tabs.query({})).filter(t => (t.url || t.pendingUrl || '').includes('/hang')).length")
                self.assertEqual(hang_tabs, 1)
                bridge._finish(job1, "", error="測試：程式逾時")  # 模擬程式這邊逾時
                left = None
                for _ in range(20):
                    keep.wait_for_timeout(250)
                    left = sw.evaluate("async () => ({ tabs: (await chrome.tabs.query({})).filter(t => (t.url || t.pendingUrl || '').includes('/hang')).length, running })")
                    if left["tabs"] == 0 and not left["running"]:
                        break
                self.assertEqual(left, {"tabs": 0, "running": False})
                c2 = Collector()
                bridge.start([("claude", "Claude", base + "/ok")], "chrome", c2.on_result, c2.on_done)
                for _ in range(120):
                    if c2.done.is_set():
                        break
                    keep.wait_for_timeout(250)
                bridge.shutdown()
            finally:
                release.set()
                ctx.close()
                srv.shutdown()
        self.assertTrue(c2.done.is_set())
        self.assertEqual(c2.results["claude"].errors, [])
        self.assertIn("12%", [m.value for m in c2.results["claude"].metrics])

    def test_safety_checks_in_extension(self):
        """擴充功能裡的檢查：沒簽章／簽章不對的工作被拒絕；不在清單裡的網址不開；真實點擊前座標上若是升級按鈕就不點。"""
        from http.server import BaseHTTPRequestHandler

        from playwright.sync_api import sync_playwright

        page_html = ('<html><body style="margin:0">'
                     '<button style="position:absolute;left:10px;top:10px;width:120px;height:40px">Upgrade plan</button>'
                     '<div style="position:absolute;left:10px;top:100px;width:120px;height:40px">'
                     '<button aria-label="Settings" style="width:100%;height:100%"><span>⚙</span></button></div>'
                     '</body></html>').encode()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page_html)))
                self.end_headers()
                self.wfile.write(page_html)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        ext = paired_extension_dir()
        secret = ext_bridge.pair_secret()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                sw = ctx.service_workers[0]
                page.goto(base + "/trap")
                good = {"base": "http://127.0.0.1:1", "token": "t", "sites": [],
                        "sig": ext_bridge.sign(secret, "job|t|http://127.0.0.1:1")}
                got = sw.evaluate("""async (good) => {
                    const [tab] = await chrome.tabs.query({ url: "http://127.0.0.1/*" });
                    return {
                      good: await jobProblem(good),
                      nosig: await jobProblem({ ...good, sig: undefined }),
                      badsig: await jobProblem({ ...good, sig: "0".repeat(64) }),
                      okUrl: urlAllowed("https://claude.ai/settings/usage"),
                      badUrl: urlAllowed("https://evil.example/"),
                      upgrade: await pointProblem(tab.id, 60, 30),
                      settings: await pointProblem(tab.id, 60, 120),
                    };
                }""", good)
            finally:
                ctx.close()
                srv.shutdown()
        self.assertEqual(got["good"], "")
        self.assertIn("配對碼不符", got["nosig"])
        self.assertIn("配對碼不符", got["badsig"])
        self.assertTrue(got["okUrl"])
        self.assertFalse(got["badUrl"])
        self.assertIn("安全限制", got["upgrade"])
        self.assertEqual(got["settings"], "")

    def test_hot_patched_rules_and_safety(self):
        """程式送來的規則（熱修補）會被使用；但規則叫擴充功能去點「升級」時，安全限制會擋下來。"""
        self._blocked_click("/upgrade-trap", "^(升級|upgrade)$")

    def test_free_reset_button_is_never_clicked(self):
        """規則叫擴充功能去點「免費重設」（會用掉重設券）：安全限制一樣擋下來。"""
        self._blocked_click("/reset-trap", "^(免費重設|使用重置|reset)$")

    def _blocked_click(self, path, text_re):
        from unittest import mock

        from playwright.sync_api import sync_playwright

        from quota_monitor import site_rules

        rules = site_rules.for_extension()
        rules = dict(rules, version=rules["version"] + 1,
                     sites=dict(rules["sites"], kimi={"click_steps": [{"text": text_re}],
                                                      "click_done": "已升級"}))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        ext = paired_extension_dir()
        with sync_playwright() as p, mock.patch.object(site_rules, "for_extension", return_value=rules):
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                c = Collector()
                bridge = ext_bridge.Bridge(opener=lambda u: ctx.new_page().goto(u), ports=())
                bridge.start([("kimi", "Kimi", base + path)], "chrome", c.on_result, c.on_done)
                for _ in range(240):
                    if c.done.is_set():
                        break
                    keep.wait_for_timeout(250)
                bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        res = c.results.get("kimi")
        self.assertIsNotNone(res)
        self.assertIn("安全限制", res.raw.get("click_log", ""))  # 用了熱修補的規則（內建規則沒有 kimi 的點選步驟）
        self.assertNotIn("CLICKED", res.raw.get("page_text", ""))
        self.assertEqual(res.raw.get("rules_version"), rules["version"])

    def test_claude_sidebar_then_reload(self):
        """Claude：第一次只有側邊欄（很長但沒有用量），在背景重新載入後讀到，不切到前景。"""
        from playwright.sync_api import sync_playwright
        from test_web_reader import CLAUDE_LOADS

        CLAUDE_LOADS.clear()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        sites = [("claude", "Claude 訂閱", f"http://127.0.0.1:{srv.server_port}/claude-slow")]
        ext = paired_extension_dir()
        c = Collector()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                bridge = ext_bridge.Bridge(opener=lambda u: ctx.new_page().goto(u), ports=())
                started = time.time()
                bridge.start(sites, "chrome", c.on_result, c.on_done)
                for _ in range(160):
                    if c.done.is_set():
                        break
                    keep.wait_for_timeout(500)
                print(f"\n  Claude 重新載入後讀到，花了 {time.time() - started:.0f} 秒")
                bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        self.assertTrue(c.done.is_set(), "擴充功能沒有完成")
        res = c.results["claude"]
        log = res.raw.get("click_log", "")
        self.assertIn("在背景重新載入", log, (log, res.raw.get("page_text", "")[:200]))
        self.assertIn("重新載入後讀到了", log)
        self.assertNotIn("切到前景", log)
        self.assertIn("51%", [m.value for m in res.metrics], res.metrics)
        self.assertEqual(len(CLAUDE_LOADS), 2)

    def test_qwen_video_tab(self):
        """Qwen：讀完 Agent 用量後點「影片積分」分頁補讀；「剩餘」「100%」分兩行也算剩 100%。"""
        from playwright.sync_api import sync_playwright

        from quota_monitor import pipeline

        srv = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        sites = [("qwen", "Qwen", f"http://127.0.0.1:{srv.server_port}/qwen-usage")]
        ext = paired_extension_dir()
        c = Collector()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                bridge = ext_bridge.Bridge(opener=lambda u: ctx.new_page().goto(u), ports=())
                bridge.start(sites, "chrome", c.on_result, c.on_done)
                for _ in range(120):
                    if c.done.is_set():
                        break
                    keep.wait_for_timeout(500)
                bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        self.assertTrue(c.done.is_set(), "擴充功能沒有完成")
        res = c.results["qwen"]
        log = res.raw.get("click_log", "")
        self.assertIn("影片積分", log, (log, res.raw.get("page_text", "")[:300]))
        self.assertIn("積分記錄", res.raw.get("extra_text", ""), log)
        print("\n  Qwen 點選紀錄：", log)
        self.assertIn("改用真實點擊", log)  # 網頁不理會程式產生的點擊：改用真實點擊
        self.assertIn("分頁內容讀到了", log)
        res = pipeline.finish_web_result(res, "qwen", {"web": {"sites": {}}}, save_cache=False)
        got = {m.label: m.value for m in res.metrics}
        self.assertEqual(got.get("影片積分"), "40 點", got)
        self.assertEqual(got.get("每週額度（已使用）"), "0%", got)

    def test_chatgpt_reset_api(self):
        """ChatGPT：在網頁裡呼叫 wham/rate-limit-reset-credits 讀免費重設（畫面只畫出一張也讀得到兩張）。"""
        from playwright.sync_api import sync_playwright

        srv = ThreadingHTTPServer(("127.0.0.1", 0), SiteHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        sites = [("chatgpt", "ChatGPT", f"http://127.0.0.1:{srv.server_port}/chatgpt-usage")]
        ext = paired_extension_dir()
        c = Collector()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                bridge = ext_bridge.Bridge(opener=lambda u: ctx.new_page().goto(u), ports=())
                bridge.start(sites, "chrome", c.on_result, c.on_done)
                for _ in range(120):
                    if c.done.is_set():
                        break
                    keep.wait_for_timeout(500)
                bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        self.assertTrue(c.done.is_set(), "擴充功能沒有完成")
        res = c.results["chatgpt"]
        log, text = res.raw.get("click_log", ""), res.raw.get("page_text", "")
        self.assertIn("用 API 讀到 rate-limit-reset-credits", log, (log, text))
        self.assertNotIn("test-chatgpt-token", text)  # token 只在網頁裡用，不回傳
        self.assertNotIn("someone@example.com", text)
        web_reader.apply_free_resets(res)
        got = [(m.label, m.value) for m in res.metrics if m.label.startswith(("🔄", "　└"))]
        self.assertEqual(got[0], ("🔄 免費重設", "可用 2 次"), got)
        self.assertEqual(len(got), 3, got)  # 已用掉的那張不算
        self.assertTrue(all(lbl == "　└ 每週+5小時" for lbl, _ in got[1:]), got)  # 全部免費：上面一列已寫「免費重設」


class ProgressAndCancelTests(unittest.TestCase):
    def test_read_progress_text(self):
        from quota_monitor import pipeline
        from quota_monitor.providers.base import ProviderResult
        p = pipeline.ReadProgress()
        p.start(["claude", "chatgpt", "grok", "gemini", "kimi"])
        ok = ProviderResult("Claude", metrics=[Metric("每週（已使用）", "5%", 0.05)])
        p.record("claude", ok)
        p.record("grok", ProviderResult("Grok", errors=["讀不到"]))
        p.record("grok", ProviderResult("Grok"))  # 同一個網站只算一次
        name = str.upper
        self.assertEqual(p.running_text(name), "網頁讀取中：已完成 2／5（失敗 1）。還在讀：CHATGPT、GEMINI、KIMI。")
        self.assertEqual(p.pending(), ["chatgpt", "gemini", "kimi"])
        p.stopped = True
        self.assertIn("已停止讀取（讀完 1 個）", p.summary_text(name))
        self.assertIn("沒讀到：GROK", p.summary_text(name))
        p.add(["antigravity"])
        self.assertIn("antigravity", p.pending())
        keys = ["claude", "chatgpt", "grok", "gemini", "kimi", "antigravity"]
        p.start(keys)  # 全部重讀、都讀到：上次沒讀到的也一起清掉
        for k in keys:
            p.record(k, ok)
        self.assertEqual(p.summary_text(name), "")

    def test_reread_covers_empty_and_carries_over_single_card_reads(self):
        """空白結果、人機驗證／改版（有診斷）、只剩快取都算沒讀到；單張重讀不會把其他沒讀到的忘掉。"""
        from quota_monitor import pipeline
        from quota_monitor.providers.base import ProviderResult
        ok = ProviderResult("A", metrics=[Metric("每週（已使用）", "5%", 0.05)])
        cases = {
            "empty": (ProviderResult("A"), True),
            "diagnosed": (ProviderResult("A", raw={"diagnosis": {"kind": "bot"}}), True),
            "cached": (ProviderResult("A", metrics=ok.metrics, raw={"provenance": {"cached": True}}), True),
            "free": (ProviderResult("A", raw={"plan": "free"}), False),
            "merged": (ProviderResult("A", metrics=[Metric("用量", "見「Grok」卡片")], raw={"merged_into": "grok"}), False),
            "ok": (ok, False),
        }
        for name, (res, want) in cases.items():
            self.assertEqual(pipeline.needs_reread(res), want, name)
        p = pipeline.ReadProgress()
        p.start(["a", "b", "c"])
        p.record("a", ProviderResult("A", errors=["x"]))
        p.record("b", ProviderResult("B", errors=["x"]))
        p.record("c", ok)
        p.start(["b"])  # 單張重讀 b，讀好了
        p.record("b", ok)
        self.assertEqual(p.all_failed(), ["a"])
        p.start(["a"])
        p.record("a", ok)
        self.assertEqual(p.all_failed(), [])

    def test_cancel_keeps_server_and_reports_unread_sites(self):
        got, done = {}, []
        bridge = ext_bridge.Bridge(opener=lambda u: None, ports=())
        try:
            bridge.listen()
            bridge.start(SITES, "chrome", lambda k, r: got.__setitem__(k, r), done.append)
            self.assertTrue(bridge.busy())
            self.assertEqual(bridge.cancel("已停止讀取。"), 1)
            self.assertFalse(bridge.busy())
            self.assertEqual(done, [""])
            self.assertEqual(set(got), {k for k, _n, _u in SITES})
            self.assertTrue(all(r.errors == ["已停止讀取。"] for r in got.values()))
            self.assertEqual(bridge.cancel(), 0)
            # 伺服器照常開著：可以馬上再讀
            bridge.start(SITES[:1], "chrome", lambda k, r: None, lambda m: None)
            self.assertTrue(bridge.busy())
        finally:
            bridge.shutdown()


class StopAndSystemEventTests(unittest.TestCase):
    def test_cancel_while_waiting_for_ws_never_opens_trigger_tab(self):
        """透過常駐連線送出工作、還在等擴充功能回應時按停止：不可以再開 Chrome 觸發分頁。"""
        opened, done = [], []
        bridge = ext_bridge.Bridge(opener=opened.append, ports=())
        try:
            bridge.listen()
            with mock.patch.object(ext_bridge, "WS_HELLO_TIMEOUT", 0.4), \
                    mock.patch.object(bridge, "connected", return_value=True), \
                    mock.patch.object(bridge, "_send_job_ws", return_value=True):
                bridge.start(SITES[:1], "chrome", lambda k, r: None, done.append)
                time.sleep(0.05)
                bridge.cancel("已停止讀取。")
                time.sleep(0.8)
            self.assertEqual(opened, [])
            self.assertEqual(done, [""])
        finally:
            bridge.shutdown()

    def test_unread_sites_are_marked_as_system_events(self):
        """停止、擴充功能沒裝／忙碌：結果標上 system_event，診斷不會誤報「頁面沒有載入完成」。"""
        from quota_monitor import diagnose, site_rules
        from quota_monitor.providers.base import ProviderResult
        got = {}
        bridge = ext_bridge.Bridge(opener=lambda u: None, ports=())
        try:
            bridge.listen()
            bridge.start(SITES[:1], "chrome", lambda k, r: got.__setitem__(k, r), lambda m: None)
            bridge.cancel("已停止讀取。")
        finally:
            bridge.shutdown()
        res = next(iter(got.values()))
        self.assertEqual(res.raw.get("system_event"), "cancelled")
        self.assertIsNone(diagnose.diagnose(res, SITES[0][0], site_rules.load()))
        self.assertEqual(diagnose.health(res, True), "idle")
        for err, kind in ((ext_bridge.EXT_BUSY, "ext_busy"), (ext_bridge.NO_EXTENSION, "no_extension"),
                          (ext_bridge.PAIR_MISMATCH, "pair_error"), (ext_bridge.UNPAIRED, "pair_error"),
                          ("擴充功能讀取逾時（網頁一直沒有載入完成）。", "")):
            self.assertEqual(ext_bridge.system_event(err), kind)
        busy = ProviderResult("Claude", errors=[ext_bridge.EXT_BUSY], raw={"system_event": "ext_busy"})
        self.assertIsNone(diagnose.diagnose(busy, "claude", site_rules.load()))


class BadRequestTests(unittest.TestCase):
    def test_bad_content_length_and_body_are_rejected(self):
        import http.client
        bridge = ext_bridge.Bridge(opener=lambda u: None, ports=())
        try:
            bridge.listen()
            port = int(bridge.base.rsplit(":", 1)[1])
            for length, body, want in (("abc", b"", 400), ("-1", b"", 400), (str(10 ** 9), b"", 413),
                                       ("2", b"[]", 400)):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.putrequest("POST", "/aiqm/hello")
                conn.putheader("Content-Length", length)
                conn.endheaders()
                if body:
                    conn.send(body)
                self.assertEqual(conn.getresponse().status, want, length)
                conn.close()
        finally:
            bridge.shutdown()


if __name__ == "__main__":
    unittest.main()
