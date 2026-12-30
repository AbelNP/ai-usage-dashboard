"""指令列版（aiud）的測試。

  • status／recommend／sites／api：用暫存的設定資料夾和快取，不需要瀏覽器。
  • 設定 TEST_CHROMIUM_PATH 時：用真的 Chromium＋擴充功能跑 aiud read（本機假網站的用量 API）。
"""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ext_helper import paired_extension_dir  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import cli, web_reader, config, web_cache  # noqa: E402
from quota_monitor.providers.base import Metric, ProviderResult  # noqa: E402


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class TempAppData(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("APPDATA")
        os.environ["APPDATA"] = tempfile.mkdtemp(prefix="aiud-test-")

    def tearDown(self):
        if self._old is None:
            os.environ.pop("APPDATA", None)
        else:
            os.environ["APPDATA"] = self._old

    def cache(self, key, metrics, minutes_ago=5, plan=""):
        res = ProviderResult(key, metrics=metrics,
                             fetched_at=datetime.now().astimezone() - timedelta(minutes=minutes_ago))
        res.raw = {"plan": plan, "provenance": {"source": "Chrome → 網站用量 API", "level": "high"}}
        web_cache.save(key, res)


class OfflineTests(TempAppData):
    def test_sites(self):
        code, out, _ = run("sites", "--json")
        self.assertEqual(code, 0)
        keys = [s["key"] for s in json.loads(out)["sites"]]
        self.assertIn("claude", keys)
        self.assertIn("muse_code", keys)

    def test_every_json_output_has_schema(self):
        # 格式版本號固定放在最前面，腳本和 Claude Code skill 靠它判斷格式有沒有改
        for args in (("sites",), ("status",), ("recommend",)):
            code, out, _ = run(*args, "--json")
            self.assertEqual(code, 0, args)
            data = json.loads(out)
            self.assertEqual(data["schema"], cli.JSON_SCHEMA, args)
            self.assertEqual(next(iter(data)), "schema", args)

    def test_status_json_from_cache(self):
        reset = (datetime.now() + timedelta(hours=3)).strftime("%-m/%-d（六）%H:%M 重設") if os.name != "nt" else ""
        self.cache("claude", [Metric("方案", "Claude Pro"), Metric("5 小時工作階段（已使用）", "37%", 0.37, hint=reset)])
        code, out, _ = run("status", "claude", "chatgpt", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)["sites"]
        self.assertEqual([d["key"] for d in data], ["claude", "chatgpt"])
        c = data[0]
        self.assertEqual(c["plan"], "Claude Pro")
        self.assertEqual(c["metrics"], [{"label": "5 小時工作階段（已使用）", "value": "37%", "used_ratio": 0.37,
                                         "reset": reset}])
        self.assertTrue(c["stale"])  # 快取一律標成舊資料
        self.assertEqual(c["reliability"], "高")
        self.assertEqual(data[1]["status"], "none")

    def test_status_text_and_names(self):
        self.cache("claude", [Metric("每週（已使用）", "20%", 0.2)])
        code, out, _ = run("status", "Claude 訂閱")
        self.assertEqual(code, 0)
        self.assertIn("■ Claude", out)
        self.assertIn("每週（已使用）：20%", out)

    def test_unknown_site(self):
        code, _, err = run("status", "nope")
        self.assertEqual(code, 2)
        self.assertIn("不認得的網站", err)

    def test_recommend_orders_by_remaining(self):
        self.cache("claude", [Metric("每週（已使用）", "90%", 0.9)])
        self.cache("chatgpt", [Metric("每週上限（已使用）", "20%", 0.2)])
        code, out, _ = run("recommend", "--json")
        self.assertEqual(code, 0)
        ranking = json.loads(out)["ranking"]
        order = [r["key"] for r in ranking if r["tier"] != "未讀取"]
        self.assertEqual(order[:2], ["chatgpt", "claude"])
        self.assertEqual(ranking[0]["remaining"], 0.8)
        code, out, _ = run("recommend")
        self.assertIn("1. ChatGPT【推薦】剩 80%", out)

    def test_read_needs_consent(self):
        code, _, err = run("read", "claude")
        self.assertEqual(code, 1)
        self.assertIn("同意", err)

    def _consent(self, mode="extension"):
        settings = config.load_settings()
        settings["web"]["consent"] = True
        settings["web"]["mode"] = mode
        settings["web"]["sites"] = {k: {"enabled": k in ("claude", "chatgpt")} for k in web_reader.DEFAULT_SITES}
        config.save_settings(settings)

    def test_live_needs_extension_mode(self):
        """專用瀏覽器設定檔模式：read 和 recommend --live 都不能改用平常的 Chrome 讀。"""
        self._consent(mode="profile")
        with mock.patch.object(cli, "read_live") as live:
            for argv in (("read", "claude"), ("recommend", "--live")):
                code, _, err = run(*argv)
                self.assertEqual(code, 1, argv)
                self.assertIn("擴充功能", err)
            live.assert_not_called()

    def test_read_exit_codes(self):
        """全部讀到＝0；部分讀不到＝3；全部讀不到＝1（排程、腳本才察覺得到失敗）。"""
        self._consent()
        good = ProviderResult("Claude", metrics=[Metric("每週（已使用）", "5%", 0.05)])
        bad = ProviderResult("ChatGPT", errors=["尚未登入"])
        cases = [({"claude": good, "chatgpt": good}, "", 0, []),
                 ({"claude": good, "chatgpt": bad}, "", 3, ["chatgpt"]),
                 ({"claude": bad, "chatgpt": bad}, "", 1, ["claude", "chatgpt"]),
                 ({"claude": good}, "", 3, ["chatgpt"]),
                 ({}, "沒有收到擴充功能的回應", 1, ["claude", "chatgpt"])]
        for results, problem, want, failed in cases:
            with mock.patch.object(cli, "read_live", return_value=(dict(results), problem)):
                code, out, _ = run("read", "claude", "chatgpt", "--json", "-q")
                self.assertEqual(code, want, (list(results), problem))
                self.assertEqual(json.loads(out)["failed"], failed)
                code, out, _ = run("recommend", "--live", "--json", "-q")
                self.assertEqual(code, want, ("recommend", list(results), problem))
                self.assertEqual(json.loads(out)["failed"], failed)
        # 沒加 --live：只看快取，不讀，結束碼 0
        code, out, _ = run("recommend", "--json")
        self.assertEqual(code, 0)
        self.assertNotIn("failed", json.loads(out))

    def test_cached_copy_counts_as_failed(self):
        stale = ProviderResult("Claude", metrics=[Metric("每週（已使用）", "5%", 0.05)])
        stale.raw = {"provenance": {"cached": True}}
        self.assertEqual(cli.failed_keys({"claude": stale}, ["claude"]), ["claude"])
        unsubscribed = ProviderResult("Muse Code", metrics=[Metric("方案", "未訂閱")])
        unsubscribed.raw = {"plan": "free"}  # apply_plan：未訂閱＝沒有額度可查，不是讀取失敗
        self.assertEqual(cli.failed_keys({"muse_code": unsubscribed}, ["muse_code"]), [])
        # 手動填了方案、這次卻沒讀到用量：只有方案那一列，算沒讀到（和視窗版的「↻ 重讀失敗的」一致）
        manual_only = ProviderResult("Claude", metrics=[Metric("方案", "Pro")])
        self.assertEqual(cli.failed_keys({"claude": manual_only}, ["claude"]), ["claude"])
        empty = ProviderResult("Notebook")
        self.assertEqual(cli.failed_keys({"notebook": empty}, ["notebook"]), ["notebook"])

    def test_api_uses_providers_without_secrets_in_output(self):
        fake = ProviderResult("DeepSeek", metrics=[Metric("餘額", "US$12.30")])
        with mock.patch.dict(cli.PROVIDERS, {"deepseek": mock.Mock(fetch=mock.Mock(return_value=fake))}), \
                mock.patch.object(config, "get_secrets", return_value={"api_key": "sk-secret-123"}):
            code, out, _ = run("api", "deepseek", "--json")
        self.assertEqual(code, 0)
        self.assertNotIn("sk-secret-123", out)
        self.assertEqual(json.loads(out)["providers"][0]["metrics"][0]["value"], "US$12.30")

    def test_page_text_never_output(self):
        res = ProviderResult("Claude", metrics=[Metric("每週（已使用）", "5%", 0.05)])
        res.raw = {"page_text": "我的對話標題 someone@example.com", "provenance": {"level": "low"}}
        d = cli.result_dict("claude", res)
        self.assertNotIn("someone@example.com", json.dumps(d, ensure_ascii=False))


@unittest.skipUnless(os.environ.get("TEST_CHROMIUM_PATH"), "未設定 TEST_CHROMIUM_PATH")
class RealReadTests(TempAppData):
    def test_read_live_with_extension(self):
        from playwright.sync_api import sync_playwright

        from quota_monitor import ext_bridge
        from test_usage_api import UsageApiHandler

        srv = ThreadingHTTPServer(("127.0.0.1", 0), UsageApiHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        settings = config.load_settings()
        settings["web"]["consent"] = True
        settings["web"]["sites"] = {"claude": {"url": base + "/claude-page"},
                                    "muse_code": {"url": base + "/muse_code-page"}}
        config.save_settings(settings)
        ext = paired_extension_dir()
        with sync_playwright() as p:
            ctx = p.chromium.launch_persistent_context(
                tempfile.mkdtemp(), executable_path=os.environ["TEST_CHROMIUM_PATH"], headless=False,
                args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            try:
                if not ctx.service_workers:
                    ctx.wait_for_event("serviceworker", timeout=15_000)
                box = {}
                pages = []

                def go():
                    # 隨機埠＝模擬「GUI 正在執行、占用固定埠」：用觸發分頁通知擴充功能
                    box["r"] = cli.read_live(["claude", "muse_code"], config.load_settings(), timeout=120,
                                             opener=lambda u: pages.append(u), ports=())

                t = threading.Thread(target=go)
                t.start()
                keep = ctx.pages[0] if ctx.pages else ctx.new_page()
                for _ in range(400):
                    if pages:
                        ctx.new_page().goto(pages.pop())
                    if not t.is_alive():
                        break
                    keep.wait_for_timeout(300)
                t.join(5)
            finally:
                ctx.close()
                srv.shutdown()
        results, problem = box["r"]
        self.assertEqual(problem, "")
        self.assertEqual(set(results), {"claude", "muse_code"})
        d = cli.result_dict("claude", results["claude"])
        self.assertEqual(d["plan"], "Claude Max 5x")
        self.assertEqual(d["source"], "Chrome → 網站用量 API")
        self.assertFalse(d["stale"])
        self.assertEqual(d["metrics"][0]["value"], "37%")
        # 寫進快取：之後 aiud status 就看得到
        code, out, _ = run("status", "muse_code", "--json")
        self.assertEqual(json.loads(out)["sites"][0]["metrics"][0]["label"], "5 小時（已使用）")


class GuiDetectTests(unittest.TestCase):
    def test_gui_running(self):
        import socket
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        try:
            port = srv.getsockname()[1]
            self.assertTrue(cli.gui_running((port,)))
        finally:
            srv.close()
        self.assertFalse(cli.gui_running((port,)))
        self.assertFalse(cli.gui_running(()))


class JsonProblemTests(TempAppData):
    def test_json_output_stays_json_when_read_cannot_start(self):
        """--json 時就算還沒同意或模式不對，stdout 也要是合法 JSON（AI skill 用 json.loads 讀）。"""
        for argv, field in ((("read", "claude", "--json"), "sites"), (("recommend", "--live", "--json"), "ranking")):
            code, out, err = run(*argv)
            self.assertEqual(code, 1, argv)
            data = json.loads(out)
            self.assertEqual(data["schema"], cli.JSON_SCHEMA)
            self.assertIn("同意", data["problem"])
            self.assertEqual(data[field], [])
            self.assertIn("同意", err)

    def test_no_sites_does_not_start_bridge(self):
        with mock.patch.object(cli.ext_bridge, "Bridge") as bridge:
            self.assertEqual(cli.read_live([], config.load_settings()), ({}, ""))
            bridge.assert_not_called()


class SettingsMigrationTests(TempAppData):
    def test_reset_times_have_no_personal_defaults(self):
        """新安裝：Grok／Higgsfield 重設時間是空的；舊使用者升級後保留原本在用的時間。"""
        s = config.load_settings()
        self.assertEqual(s["web"]["weekly_reset"], {})
        self.assertEqual(s["web"]["monthly_reset"], {})
        config.config_path().write_text(json.dumps({"schema": 9, "web": {}}), encoding="utf-8")
        old = config.load_settings()
        self.assertIn("grok", old["web"]["weekly_reset"])
        self.assertIn("higgsfield", old["web"]["monthly_reset"])
        self.assertEqual(config.DEFAULT_SETTINGS["web"]["weekly_reset"], {})  # 預設值沒被改到
        config.config_path().write_text(json.dumps({"schema": config.SCHEMA, "web": {}}), encoding="utf-8")
        self.assertEqual(config.load_settings()["web"]["weekly_reset"], {})


class SettingsFileTests(TempAppData):
    def test_broken_settings_fall_back_to_defaults(self):
        """設定檔被改壞（不是物件、該是物件的欄位是 null）：用預設值，程式照常啟動。"""
        for broken in ([], {"web": None}, {"web": {"sites": None, "weekly_reset": []}}, {"schema": "x"}):
            config.config_path().write_text(json.dumps(broken), encoding="utf-8")
            s = config.load_settings()
            self.assertIsInstance(s["web"], dict, broken)
            self.assertIsInstance(s["web"]["sites"], dict, broken)
            self.assertIsInstance(s["web"]["weekly_reset"], dict, broken)

    def test_save_is_atomic(self):
        s = config.load_settings()
        s["refresh_minutes"] = 30
        config.save_settings(s)
        self.assertEqual(config.load_settings()["refresh_minutes"], 30)
        leftovers = [p.name for p in config.config_dir().iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
