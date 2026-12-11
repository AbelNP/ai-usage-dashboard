"""卡片的資料來源／可靠度，以及上次成功讀取的快取。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quota_monitor import web_cache, web_reader  # noqa: E402
from quota_monitor.providers.base import Metric, ProviderResult  # noqa: E402


class WebCacheTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_describe_levels(self):
        r = ProviderResult("x")
        self.assertEqual(web_cache.describe(r, "notebook", "extension", False)["level"], "low")
        self.assertEqual(web_cache.describe(r, "claude", "extension", True)["level"], "medium")
        r.raw = {"click_log": "用 RPC 直接讀到用量"}
        d = web_cache.describe(r, "flow", "extension", False)
        self.assertEqual(d["level"], "high")
        self.assertIn("Chrome", d["source"])
        r.raw = {"source": "agy usage --json"}
        self.assertEqual(web_cache.describe(r, "antigravity", "extension", True)["level"], "high")
        r.raw = {}
        self.assertIn("專用瀏覽器", web_cache.describe(r, "grok", "profile", True)["source"])

    def test_cache_roundtrip_and_stale(self):
        now = datetime.now().astimezone()
        res = web_reader.result_from_text("Claude", "u", "https://claude.ai/new#settings/usage",
                                          "目前工作階段\n於 下午2:50 重設\n13%")
        res.metrics.append(Metric("　└ 完整重設", "12/13 06:08 到期", deadline_hours=10))
        res.fetched_at = now - timedelta(hours=5)
        res.raw["provenance"] = {"source": "Chrome 用量頁面", "level": "medium"}
        res.raw["page_text"] = "對話標題 someone@example.com"
        self.assertTrue(web_cache.is_good(res))
        web_cache.save("claude", res)
        self.assertNotIn("someone@example.com", web_cache._path().read_text(encoding="utf-8"))  # 不存頁面文字
        stale = web_cache.cached_result("claude", now=now, why="這次讀取失敗（登入過期）。")
        self.assertEqual([m.value for m in stale.metrics if m.ratio], ["13%"])
        self.assertAlmostEqual(next(m for m in stale.metrics if m.deadline_hours).deadline_hours, 5, places=3)
        self.assertTrue(stale.raw["provenance"]["cached"])
        self.assertIn("上次成功讀取", stale.notes[0])
        self.assertTrue(web_cache.state(stale, now)[0].startswith("Stale"))
        self.assertEqual(web_cache.age_text(stale.fetched_at, now), "5 小時前")
        self.assertIsNone(web_cache.cached_result("grok"))

    def test_state(self):
        now = datetime.now().astimezone()
        r = ProviderResult("x", metrics=[Metric("a", "1%", 0.01)], fetched_at=now - timedelta(minutes=2))
        self.assertEqual(web_cache.state(r, now)[0], "Live")
        r.fetched_at = now - timedelta(minutes=web_cache.STALE_MINUTES + 1)
        self.assertTrue(web_cache.state(r, now)[0].startswith("Stale"))
        only_plan = ProviderResult("x", metrics=[Metric("方案", "免費方案")])
        self.assertFalse(web_cache.is_good(only_plan))


if __name__ == "__main__":
    unittest.main()
