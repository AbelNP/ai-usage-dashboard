import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import diagnose, site_rules  # noqa: E402
from quota_monitor.providers.base import Metric, ProviderResult  # noqa: E402
from quota_monitor.web_reader import LOGIN_HINT_EXTENSION, result_from_text  # noqa: E402

RULES = site_rules.load()
SIDEBAR = "\n".join(f"對話 {i}：整理會議紀錄與待辦事項" for i in range(30))


def page(text, final_url="https://claude.ai/new", title="", log=""):
    res = result_from_text("Claude", "https://claude.ai/new", final_url, text, LOGIN_HINT_EXTENSION)
    res.raw["title"] = title
    if log:
        res.raw["click_log"] = log
    return res


class DiagnoseTest(unittest.TestCase):
    def kind(self, res):
        d = diagnose.diagnose(res, "claude", RULES)
        return d and d["kind"]

    def test_ok_and_free(self):
        self.assertIsNone(self.kind(page("本週\n已使用 12%")))
        free = ProviderResult("x", metrics=[Metric("方案", "免費方案")])
        free.raw = {"plan": "free"}
        self.assertIsNone(self.kind(free))

    def test_login(self):
        self.assertEqual(self.kind(page("Welcome back\nContinue with Google", "https://claude.ai/login")), "login")
        self.assertEqual(self.kind(page("Claude\n登入\n使用 Google 繼續\n" + "x" * 100)), "login")
        off = ProviderResult("x", errors=[LOGIN_HINT_EXTENSION + "（頁面被導向到其他網域，通常是登入頁）"])
        off.raw = {"url": "u"}
        d = diagnose.diagnose(off, "claude", RULES)
        self.assertEqual(d["kind"], "login")
        self.assertIn("登入", d["fix"])

    def test_bot(self):
        d = diagnose.diagnose(page("Checking if the site connection is secure\nRay ID: 123", title="Just a moment..."),
                              "claude", RULES)
        self.assertEqual(d["kind"], "bot")
        self.assertIn("驗證", d["fix"])
        self.assertEqual(self.kind(page("請確認您是真人\n" + SIDEBAR)), "bot")
        # Cloudflare Turnstile 的中文頁（Grok 遇到過）
        cf = page("grok.com\n正在執行安全驗證\n此網站使用安全服務抵禦惡意機器人。當網站驗證並確認您不是機器人時，便會顯示此頁面。",
                  "https://grok.com/")
        self.assertEqual(self.kind(cf), "bot")
        self.assertEqual(self.kind(page("grok.com\nPerforming security verification\nThis website uses a security "
                                        "service to protect against malicious bots.", "https://grok.com/")), "bot")

    def test_old_extension(self):
        res = page("x" * 200)
        res.errors.insert(0, "擴充功能是舊版（1.0.0），請到 chrome://extensions 重新載入")
        d = diagnose.diagnose(res, "claude", RULES)
        self.assertEqual(d["kind"], "ext_old")
        self.assertIn("重新載入", d["fix"])

    def test_selector(self):
        d = diagnose.diagnose(page(SIDEBAR, log="v1.16.0 齒輪：找不到（畫面上有：x）"), "notebook", RULES)
        self.assertEqual(d["kind"], "selector")
        self.assertIn("網站規則", d["fix"])
        self.assertIn("齒輪", d["detail"])

    def test_load(self):
        self.assertEqual(self.kind(page("Skip to main content")), "load")
        err = ProviderResult("x", errors=["擴充功能讀取失敗：No tab with id"])
        err.raw = {}
        self.assertEqual(self.kind(err), "load")

    def test_health(self):
        good = page("本週\n已使用 12%")
        good.raw["provenance"] = {"level": "medium"}
        self.assertEqual(diagnose.health(good, True), "ok")
        good.raw["provenance"] = {"level": "low"}
        self.assertEqual(diagnose.health(good, True), "warn")
        good.raw["provenance"] = {"level": "high", "cached": True}
        self.assertEqual(diagnose.health(good, True), "warn")
        bad = page(SIDEBAR)
        bad.raw["diagnosis"] = diagnose.diagnose(bad, "claude", RULES)
        self.assertEqual(diagnose.health(bad, True), "bad")
        self.assertEqual(diagnose.health(None, True), "idle")
        api = ProviderResult("DeepSeek", metrics=[Metric("餘額", "1")])
        self.assertEqual(diagnose.health(api, False), "ok")


if __name__ == "__main__":
    unittest.main()
