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

    def test_concurrent_writers_keep_every_site(self):
        """視窗版和 aiud（兩個程式）同時寫快取：每個網站都要留下來，不會被後寫的蓋掉。"""
        import subprocess

        root = str(Path(__file__).resolve().parents[1])
        code = ("import sys; sys.path.insert(0, sys.argv[1]);"
                "from quota_monitor import web_cache;"
                "from quota_monitor.providers.base import Metric, ProviderResult;"
                "[web_cache.save(f'{sys.argv[2]}{i}', ProviderResult('x', metrics=[Metric('a', '1%', 0.01)]))"
                " for i in range(15)]")
        procs = [subprocess.Popen([sys.executable, "-c", code, root, p]) for p in ("a", "b", "c")]
        for p in procs:
            self.assertEqual(p.wait(60), 0)
        data = web_cache.load_all()
        self.assertEqual(len(data), 45, sorted(data))
        self.assertEqual(list(web_cache._path().parent.glob("*.tmp")), [])

    def test_save_failure_is_reported(self):
        res = ProviderResult("x", metrics=[Metric("a", "1%", 0.01)])
        self.assertEqual(web_cache.save("ok", res), "")
        with mock.patch.object(web_cache, "_replace", side_effect=PermissionError("locked")):
            msg = web_cache.save("claude", res)
        self.assertIn("無法寫入快取", msg)
        self.assertEqual(list(web_cache._path().parent.glob("*.tmp")), [])
        self.assertNotIn("claude", web_cache.load_all())

    def test_derived_reset_alone_is_not_good(self):
        """沒讀到用量時：不補每月重設；就算只有推算的重設列，也不算讀取成功、不蓋掉快取。"""
        res = ProviderResult("Higgsfield")
        web_reader.apply_monthly_reset(res, 27, "02:19")
        web_reader.apply_weekly_reset(res, 0, "01:13")
        self.assertEqual(res.metrics, [])
        res = ProviderResult("Higgsfield", metrics=[Metric("方案", "Pro")])
        web_reader.apply_monthly_reset(res, 27, "02:19")
        self.assertEqual([m.label for m in res.metrics], ["方案"])
        res.metrics.append(Metric("點數重設", "12/27（日）02:19"))
        self.assertFalse(web_cache.is_good(res))
        res.metrics.append(Metric("點數", "500 點"))
        self.assertTrue(web_cache.is_good(res))

    def test_state(self):
        now = datetime.now().astimezone()
        r = ProviderResult("x", metrics=[Metric("a", "1%", 0.01)], fetched_at=now - timedelta(minutes=2))
        self.assertEqual(web_cache.state(r, now)[0], "Live")
        r.fetched_at = now - timedelta(minutes=web_cache.STALE_MINUTES + 1)
        self.assertTrue(web_cache.state(r, now)[0].startswith("Stale"))
        only_plan = ProviderResult("x", metrics=[Metric("方案", "免費方案")])
        self.assertFalse(web_cache.is_good(only_plan))


class RankingFieldsCacheTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_merged_into_and_free_resets_survive_cache(self):
        """被轉到別家、免費重設次數：重開程式或 aiud recommend 用快取時，排行要和剛讀到時一樣。"""
        from quota_monitor import ranking
        merged = ProviderResult("Cursor", metrics=[Metric("用量", "見「Grok」卡片")])
        merged.raw = {"merged_into": "grok", "provenance": {"source": "Chrome 用量頁面", "level": "medium"}}
        resets = ProviderResult("ChatGPT", metrics=[Metric("5 小時（剩餘）", "5%", 0.95)])
        resets.raw = {"free_resets": 2, "provenance": {"source": "Chrome → 網站用量 API", "level": "high"}}
        for key, res in (("cursor", merged), ("chatgpt", resets)):
            self.assertEqual(web_cache.save(key, res), "")
            back = web_cache.cached_result(key)
            for f in ("merged_into", "free_resets"):
                self.assertEqual(back.raw.get(f), res.raw.get(f), (key, f))
            a, b = ranking.rank_one(key, key, res), ranking.rank_one(key, key, back)
            self.assertEqual((a.tier, a.advice), (b.tier, b.advice), key)


class CacheSafetyTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def _res(self, name):
        res = ProviderResult(name, metrics=[Metric("每週（已使用）", "5%", 0.05)])
        res.raw = {"provenance": {"source": "Chrome 用量頁面", "level": "high"}}
        return res

    def test_locked_cache_file_is_never_overwritten(self):
        """快取檔暫時讀不到（被鎖住）：寫入要失敗並回報，不能用空的資料蓋掉其他網站的快取。"""
        self.assertEqual(web_cache.save("claude", self._res("Claude")), "")
        before = web_cache._path().read_text(encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("locked")), \
                mock.patch.object(web_cache.time, "sleep"):
            problem = web_cache.save("grok", self._res("Grok"))
        self.assertIn("無法寫入快取", problem)
        self.assertEqual(web_cache._path().read_text(encoding="utf-8"), before)
        self.assertIsNotNone(web_cache.cached_result("claude"))

    def test_naive_fetched_at_does_not_crash(self):
        import json
        web_cache.save("claude", self._res("Claude"))
        data = json.loads(web_cache._path().read_text(encoding="utf-8"))
        data["claude"]["fetched_at"] = "2026-12-10T08:00:00"  # 沒有時區（舊版或手動改過）
        web_cache._path().write_text(json.dumps(data), encoding="utf-8")
        res = web_cache.cached_result("claude")
        self.assertIsNotNone(res)
        self.assertTrue(web_cache.age_text(res.fetched_at))
        self.assertTrue(web_cache.state(res)[0])


if __name__ == "__main__":
    unittest.main()
