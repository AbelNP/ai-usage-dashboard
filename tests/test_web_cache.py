"""卡片的資料來源／可靠度，以及上次成功讀取的快取。"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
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
        merged = ProviderResult("Kimi", metrics=[Metric("用量", "見「Grok」卡片")])
        merged.raw = {"merged_into": "grok", "provenance": {"source": "Chrome 用量頁面", "level": "medium"}}
        resets = ProviderResult("ChatGPT", metrics=[Metric("5 小時（剩餘）", "5%", 0.95)])
        resets.raw = {"free_resets": 2, "provenance": {"source": "Chrome → 網站用量 API", "level": "high"}}
        for key, res in (("kimi", merged), ("chatgpt", resets)):
            self.assertEqual(web_cache.save(key, res), "")
            back = web_cache.cached_result(key)
            for f in ("merged_into", "free_resets"):
                self.assertEqual(back.raw.get(f), res.raw.get(f), (key, f))
            a, b = ranking.rank_one(key, key, res), ranking.rank_one(key, key, back)
            self.assertEqual((a.tier, a.advice), (b.tier, b.advice), key)


class CountdownCacheTests(unittest.TestCase):
    """快取裡的重設券、優惠：倒數跟著時間重算，過期的不算可用。"""

    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_countdown_and_expiry(self):
        res = ProviderResult("ChatGPT", metrics=[
            Metric("5 小時（已使用）", "99%", 0.99),
            Metric(web_reader.RESETS_LABEL, "可用 2 次"),
            Metric("　└ 每週+5小時", "12月11日 上午6:00 到期", hint="剩 2 天 18 小時", deadline_hours=66),
            Metric("　└ 每週+5小時", "12月20日 上午6:00 到期", hint="剩 9 天 18 小時", deadline_hours=234),
            Metric("🎁 Isekai", "剩 3 天", deadline_hours=72),
        ])
        res.raw = {"free_resets": 2, "provenance": {"source": "x", "level": "high"}}
        self.assertEqual(web_cache.save("chatgpt", res), "")
        later = datetime.now() + timedelta(hours=70)
        back = web_cache.cached_result("chatgpt", now=later)
        rows = {(m.label, m.value): m for m in back.metrics}
        first = back.metrics[2]
        self.assertEqual((first.hint, first.deadline_hours), ("已過期", 0.0))
        self.assertEqual(web_reader.deadline_level(first.deadline_hours), "")  # 過期的不再提醒
        self.assertIn(back.metrics[3].hint, ("剩 6 天 20 小時", "剩 6 天 19 小時"))
        self.assertIn(back.metrics[4].value, ("剩 2 小時", "剩 1 小時"))
        self.assertEqual(back.raw["free_resets"], 1)
        self.assertIn((web_reader.RESETS_LABEL, "可用 1 次"), rows)
        # 都還沒過期：次數不變
        soon = web_cache.cached_result("chatgpt", now=datetime.now() + timedelta(hours=1))
        self.assertEqual(soon.raw["free_resets"], 2)
        self.assertIn(soon.metrics[2].hint, ("剩 2 天 17 小時", "剩 2 天 16 小時"))


class EmptyResultTests(unittest.TestCase):
    """手動填了方案、這次卻讀到空白：視窗版、aiud 都要當成沒讀到，有上次的資料就顯示上次的。"""

    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"APPDATA": tempfile.mkdtemp()})
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def run_empty(self, plan):
        from quota_monitor import cli, pipeline
        empty = web_reader.result_from_text("Gemini Notebook", "u", "https://notebooklm.google.com/", "")
        settings = {"web": {"sites": {"notebook": {"plan": plan}}}}
        res = pipeline.finish_web_result(empty, "notebook", settings)
        return res, pipeline.needs_reread(res), cli.failed_keys({"notebook": res}, ["notebook"])

    def test_manual_plan_without_usage(self):
        from quota_monitor import ranking
        res, reread, failed = self.run_empty("Pro")
        self.assertTrue(reread)
        self.assertEqual(failed, ["notebook"])
        self.assertEqual(ranking.rank_one("notebook", "N", res).tier, "未讀取")
        # 有上次的資料：改顯示上次的（標示為舊資料），排名「待更新」
        good = ProviderResult("Gemini Notebook", metrics=[Metric("每週（已使用）", "5%", 0.05)])
        good.raw = {"provenance": {"source": "x", "level": "high"}}
        self.assertEqual(web_cache.save("notebook", good), "")
        res, reread, failed = self.run_empty("Pro")
        self.assertTrue(res.raw["provenance"].get("cached"))
        self.assertEqual([m.value for m in res.metrics], ["5%"])
        self.assertTrue(reread)
        self.assertEqual(failed, ["notebook"])
        self.assertEqual(ranking.rank_one("notebook", "N", res).tier, "待更新")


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
