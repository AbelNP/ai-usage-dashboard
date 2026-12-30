"""用本機假伺服器模擬 DeepSeek、TypeSafe API，測試查詢與解析流程（不需要真的金鑰）。"""
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import config  # noqa: E402
from quota_monitor.providers import PROVIDERS, deepseek_provider, typesafe_provider  # noqa: E402


class FakeAPI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, status=200, headers=None):
        data = json.dumps(body).encode()
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/user/balance":
            if self.headers.get("Authorization") != "Bearer sk-deepseek":
                return self._send({"error": "invalid key"}, 401)
            return self._send({"is_available": True, "balance_infos": [
                {"currency": "CNY", "total_balance": "110.00", "granted_balance": "10.00",
                 "topped_up_balance": "100.00"}]})
        if self.path == "/v1/models":
            if self.headers.get("Authorization") != "Bearer ts-key":
                return self._send({"error": {"message": "Invalid API key"}}, 401)
            return self._send({"models": [
                {"name": "jev-latest", "description": "General-purpose system one model.",
                 "release_date": "2026-09-15"}]},
                headers={"x-ratelimit-limit-requests": "600", "x-ratelimit-remaining-requests": "450",
                         "x-ratelimit-reset-requests": "30s"})
        self._send({"error": "not found"}, 404)


class ProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAPI)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        deepseek_provider.BASE = f"http://127.0.0.1:{cls.server.server_port}"
        typesafe_provider.BASE = deepseek_provider.BASE

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def labels(self, res):
        return {m.label: m for m in res.metrics}

    def test_api_providers(self):
        self.assertEqual(list(PROVIDERS), ["deepseek", "typesafe", "poe"])

    def test_typesafe(self):
        res = typesafe_provider.fetch({}, {"api_key": "ts-key"})
        self.assertEqual(res.errors, [])
        m = self.labels(res)
        self.assertEqual(m["API 金鑰"].value, "有效")
        self.assertEqual(m["可用模型"].value, "1 個")
        self.assertEqual(m["　└ jev-latest"].value, "發布 2026-09-15")
        rl = m["請求次數（已使用）"]
        self.assertEqual(rl.value, "150 / 600")
        self.assertAlmostEqual(rl.ratio, 0.25)
        self.assertIn("30s", rl.hint)
        self.assertTrue(res.notes)

    def test_typesafe_bad_key_and_no_key(self):
        res = typesafe_provider.fetch({}, {"api_key": "wrong"})
        self.assertEqual(res.status, "error")
        self.assertTrue(any("401" in e for e in res.errors))
        self.assertEqual(typesafe_provider.fetch({}, {}).status, "empty")

    def test_deepseek(self):
        res = deepseek_provider.fetch({}, {"api_key": "sk-deepseek"})
        self.assertEqual(res.errors, [])
        m = self.labels(res)
        self.assertEqual(m["API 可用狀態"].value, "正常")
        self.assertEqual(m["餘額（CNY）"].value, "¥110.00")
        self.assertEqual(m["　└ 儲值"].value, "¥100.00")

    def test_deepseek_bad_key(self):
        res = deepseek_provider.fetch({}, {"api_key": "wrong"})
        self.assertEqual(res.status, "error")
        self.assertTrue(any("401" in e for e in res.errors))

    def test_no_keys(self):
        res = deepseek_provider.fetch({}, {})
        self.assertEqual(res.status, "empty")
        self.assertTrue(res.notes)


class SecretRedactionTests(unittest.TestCase):
    """金鑰不能出現在錯誤訊息（GUI 卡片、aiud 的 JSON）裡。"""

    def test_key_with_newline_is_rejected_without_echo(self):
        from quota_monitor.providers import poe_provider

        key = "sk-abcdef1234567890\nxyz"
        for mod in (deepseek_provider, typesafe_provider, poe_provider):
            res = mod.fetch({}, {"api_key": key})
            self.assertEqual(res.status, "error", mod.NAME)
            joined = " ".join(res.errors)
            self.assertIn("空白或換行", joined)
            self.assertNotIn("abcdef1234567890", joined)

    def test_describe_error_redacts(self):
        from quota_monitor.providers.base import describe_error, remember_secret

        remember_secret("my-secret-token-123\n")
        msgs = [
            describe_error(ValueError("Invalid header value b'Bearer my-secret-token-123\\n'")),
            describe_error(ValueError("Invalid return character in header: 'Bearer sk-zzzzzzzzzzzz9'")),
            describe_error(ValueError("bad api_key=abcd1234efgh in request")),
            describe_error(ValueError("leak my-secret-token-123 here")),
        ]
        for m in msgs:
            self.assertNotIn("my-secret-token-123", m)
            self.assertNotIn("zzzzzzzzzzzz9", m)
            self.assertNotIn("abcd1234efgh", m)
            self.assertIn("***", m)

    def test_get_secrets_remembers_keys(self):
        from unittest import mock

        from quota_monitor.providers.base import describe_error

        with mock.patch.dict("os.environ", {"POE_API_KEY": "poe-env-key-777777"}):
            config.get_secrets("poe")
        self.assertNotIn("poe-env-key-777777", describe_error(RuntimeError("x poe-env-key-777777 y")))


class ConfigMigrationTests(unittest.TestCase):
    def test_old_config_migrates_to_chrome_and_deepseek_only(self):
        old = {"refresh_minutes": 30,
               "providers": {"anthropic": {"enabled": True, "budget": 5}, "deepseek": {"enabled": False}},
               "web": {"consent": True, "browser": "msedge", "sites": {}}}
        s = config._migrate(config._merge(config.DEFAULT_SETTINGS, old), 1)
        self.assertEqual(list(s["providers"]), ["deepseek", "typesafe", "poe"])
        self.assertFalse(s["providers"]["deepseek"]["enabled"])
        self.assertEqual(s["web"]["browser"], "chrome")
        self.assertTrue(s["web"]["consent"])
        self.assertEqual(s["web"]["mode"], "extension")
        self.assertEqual(s["refresh_minutes"], 30)
        self.assertEqual(s["schema"], config.SCHEMA)

    def test_old_chatgpt_url_replaced(self):
        old = {"schema": 4, "web": {"sites": {"chatgpt": {"enabled": True,
                                                         "url": "https://chatgpt.com/codex/settings/usage"}}}}
        s = config._migrate(config._merge(config.DEFAULT_SETTINGS, old), 4)
        self.assertEqual(s["web"]["sites"]["chatgpt"]["url"], "")

    def test_higgsfield_total_migrated(self):
        old = {"schema": 5, "web": {"credit_totals": {"higgsfield": 1200}}}
        s = config._migrate(config._merge(config.DEFAULT_SETTINGS, old), 5)
        self.assertEqual(s["web"]["credit_totals"]["higgsfield"], 1000)
        mine = {"schema": 5, "web": {"credit_totals": {"higgsfield": 3000}}}
        s = config._migrate(config._merge(config.DEFAULT_SETTINGS, mine), 5)
        self.assertEqual(s["web"]["credit_totals"]["higgsfield"], 3000)  # 使用者自己改過的不動

    def test_new_config_keeps_browser_choice(self):
        new = {"schema": config.SCHEMA, "web": {"browser": "msedge"}}
        s = config._migrate(config._merge(config.DEFAULT_SETTINGS, new), new["schema"])
        self.assertEqual(s["web"]["browser"], "msedge")


if __name__ == "__main__":
    unittest.main()
