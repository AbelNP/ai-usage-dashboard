"""「建議用哪家」排行的測試。"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import ranking  # noqa: E402
from quota_monitor.providers.base import Metric, ProviderResult  # noqa: E402

NOW = datetime(2026, 12, 10, 2, 0)  # 星期四


def result(*metrics, plan=None):
    r = ProviderResult("x", metrics=list(metrics))
    if plan:
        r.raw["plan"] = plan
    return r


class HoursTests(unittest.TestCase):
    def test_formats(self):
        h = ranking.hours_until
        self.assertAlmostEqual(h("1 天 17 小時 後重設", NOW), 41)
        self.assertAlmostEqual(h("3 小時 27 分鐘 後重設", NOW), 3.45)
        self.assertAlmostEqual(h("5 天 4 小時 後完全恢復", NOW), 124)
        self.assertAlmostEqual(h("下次重設 12/11（五）01:13", NOW), 23 + 13 / 60)
        self.assertAlmostEqual(h("2026-12-11 02:00 後重置", NOW), 24)
        self.assertAlmostEqual(h("重設時間：12月11日下午5:32", NOW), 39 + 32 / 60)
        self.assertAlmostEqual(h("星期一上午9:00 重設", NOW), 4 * 24 + 7)
        self.assertAlmostEqual(h("於 下午3:00 重設", NOW), 13)
        self.assertAlmostEqual(h("2027-01-10 10:09 後重置", NOW), (datetime(2027, 1, 10, 10, 9) - NOW).total_seconds() / 3600)
        self.assertIsNone(h("沒有時間", NOW))


class RankTests(unittest.TestCase):
    def test_order_and_advice(self):
        grok = result(Metric("方案", "Grok Premium"),
                      Metric("下次重設", "12/14（日）01:13", hint="還有 3 天 23 小時"),
                      Metric("Premium（used）", "72%", 0.72, slices=[("Grok Bot", 42.0)]))
        chatgpt = result(Metric("3 小時 27 分鐘 後重設", ""), Metric("5小時用量上限（已使用）", "4%", 0.04),
                         Metric("1 天 17 小時 後重設", ""), Metric("每週上限（已使用）", "6%", 0.06))
        soon = result(Metric("於 下午3:00 重設", ""), Metric("目前工作階段（已使用）", "59%", 0.59))
        empty = result(Metric("每週（已使用）", "95%", 0.95))
        free = result(Metric("方案", "免費方案"), plan="free")
        flow = result(Metric("方案", "Google AI Pro"), Metric("剩餘點數", "1,050 點"), Metric("點數重設", "12/27 12:47"))
        ranks = ranking.rank_all([("grok", "Grok", grok), ("chatgpt", "ChatGPT", chatgpt), ("claude", "Claude", soon),
                                  ("x", "滿了", empty), ("qwen", "Qwen", free), ("flow", "Flow", flow),
                                  ("none", "沒讀", None)], NOW)
        order = [r.key for r in ranks]
        self.assertEqual(order, ["chatgpt", "claude", "qwen", "flow", "grok", "x", "none"])
        self.assertEqual(order[0], "chatgpt")            # 剩 94%
        self.assertEqual(order[1], "claude")             # 剩 41%，但 13 小時後重設 → 加分
        self.assertLess(order.index("qwen"), order.index("grok"))  # 免費方案 > 只剩 28%
        self.assertEqual(order[-2:], ["x", "none"])      # 快用完、沒讀取
        by = {r.key: r for r in ranks}
        self.assertEqual(by["chatgpt"].basis, "每週上限")
        self.assertAlmostEqual(by["chatgpt"].reset_hours, 41)
        self.assertEqual(by["grok"].tier, "省著用")
        self.assertIn("每天約 7%", by["grok"].advice)  # 28% / 4 天
        self.assertIn("優先用", by["claude"].advice)
        self.assertEqual(by["x"].tier, "暫停")
        # 快重設時，只剩 28% 也要優先用掉；有額度的免費方案排在同樣額度的付費方案後面
        soon_grok = result(Metric("下次重設", "12/11（五）01:13"), Metric("Premium（used）", "72%", 0.72))
        qwen = result(Metric("方案", "免費方案"), Metric("每週額度（已使用）", "5%", 0.05), plan="free")
        r2 = ranking.rank_all([("grok", "Grok", soon_grok), ("qwen", "Qwen", qwen), ("chatgpt", "ChatGPT", chatgpt)], NOW)
        self.assertEqual([r.key for r in r2], ["chatgpt", "qwen", "grok"])
        self.assertIn("優先用", r2[2].advice)
        self.assertEqual(r2[2].tier, "快重設")
        self.assertTrue(r2[1].advice.startswith("免費方案"))
        self.assertEqual(by["flow"].tier, "點數制")
        self.assertEqual(ranking.fmt_hours(41), "1 天 17 小時後")


class FreeResetRankTests(unittest.TestCase):
    def test_resets_soften_pause(self):
        from quota_monitor import ranking
        from quota_monitor.providers.base import Metric, ProviderResult
        now = datetime(2026, 12, 10, 12, 0)
        res = ProviderResult("ChatGPT", metrics=[Metric("每週上限（已使用）", "95%", 0.95)])
        base = ranking.rank_one("chatgpt", "ChatGPT", res, now)
        res.raw["free_resets"] = 2
        r = ranking.rank_one("chatgpt", "ChatGPT", res, now)
        self.assertIn("2 次免費重設", r.advice)
        self.assertGreater(r.score, base.score)


class StaleResetTests(unittest.TestCase):
    def test_reset_passed_after_read(self):
        """讀取 2 小時後才看：「1 小時後重設」那個上限已經重設，不能再顯示「1 分鐘後」。"""
        from datetime import timedelta
        res = result(Metric("1 小時 後重設", ""), Metric("5小時用量上限（已使用）", "90%", 0.9),
                     Metric("2 天 後重設", ""), Metric("每週上限（已使用）", "30%", 0.3))
        res.fetched_at = (NOW - timedelta(hours=2)).astimezone()
        r = ranking.rank_one("chatgpt", "ChatGPT", res, NOW)
        self.assertIn("已經重設過", r.advice)
        self.assertIn("5小時用量上限", r.advice)
        self.assertEqual(r.basis, "每週上限")        # 已重設的 90% 不算數
        self.assertAlmostEqual(r.remaining, 0.7)
        self.assertAlmostEqual(r.reset_hours, 46)    # 48 − 讀取後過了 2 小時
        self.assertEqual(r.tier, "待更新")

    def test_passed_reset_not_ranked_above_fresh_data(self):
        """審查報告：舊資料跨過重設時間後不能以「剩 100%」排在剛讀到的 80% 前面。"""
        from datetime import timedelta
        stale = result(Metric("1 小時 後重設", ""), Metric("每週上限（已使用）", "90%", 0.9))
        stale.fetched_at = (NOW - timedelta(hours=3)).astimezone()
        fresh = result(Metric("每週上限（已使用）", "20%", 0.2))
        fresh.fetched_at = NOW.astimezone()
        ranks = ranking.rank_all([("old", "舊", stale), ("new", "新", fresh)], NOW)
        self.assertEqual([r.key for r in ranks], ["new", "old"])
        self.assertEqual(ranks[1].tier, "待更新")
        self.assertIsNone(ranks[1].remaining)       # 全部上限都重設過：不顯示 100%
        self.assertEqual(ranks[1].remaining_text, "—")

    def test_fresh_read_unchanged(self):
        res = result(Metric("1 小時 後重設", ""), Metric("5小時用量上限（已使用）", "90%", 0.9))
        res.fetched_at = NOW.astimezone()
        r = ranking.rank_one("chatgpt", "ChatGPT", res, NOW)
        self.assertNotIn("已經重設過", r.advice)
        self.assertAlmostEqual(r.reset_hours, 1)



class SubRowTests(unittest.TestCase):
    def test_plan_total_not_sub_rows_or_overage(self):
        """有總額度時看總額度：不看「　└」細項，也不看超額用量。"""
        res = ProviderResult("X", metrics=[Metric("方案", "Pro"), Metric("方案額度（已使用）", "60%", 0.6),
                                           Metric("　└ Auto 模型（已使用）", "40%", 0.4),
                                           Metric("　└ 指定模型（已使用）", "80%", 0.8),
                                           Metric("超額用量（已使用）", "US$2.50 / US$10", 0.25)])
        self.assertAlmostEqual(ranking.rank_one("x", "X", res).remaining, 0.4)


class HigherIsBetterTests(unittest.TestCase):
    def test_remaining_ratio_not_treated_as_used(self):
        from quota_monitor.providers.base import Metric, ProviderResult
        res = ProviderResult("X", metrics=[Metric("剩餘", "80%", 0.8, higher_is_better=True),
                                           Metric("每週（已使用）", "30%", 0.3)])
        r = ranking.rank_one("x", "X", res)
        self.assertEqual(r.remaining_text, "70%")  # 以用得比較多的「每週已使用 30%」為準
        self.assertEqual(r.basis, "每週")


class ThresholdTests(unittest.TestCase):
    """剩 10%、30%、50% 的邊界：已使用和剩餘兩種寫法的結果要一樣（不受小數誤差影響）。"""

    def tier(self, ratio, higher=False):
        res = ProviderResult("X", metrics=[Metric("每週（已使用）", "", ratio, higher_is_better=higher)])
        return ranking.rank_one("x", "X", res).tier

    def test_boundaries(self):
        cases = [(0.0999, "暫停"), (0.1, "省著用"), (0.1001, "省著用"), (0.2999, "省著用"), (0.3, "可以用"),
                 (0.4999, "可以用"), (0.5, "推薦")]
        for left, want in cases:
            self.assertEqual(self.tier(1 - left), want, ("已使用", left))
            self.assertEqual(self.tier(left, higher=True), want, ("剩餘", left))
        self.assertEqual(self.tier(0.9), "省著用")  # 1 - 0.9 = 0.0999…：以前被當成不到 10%
        self.assertEqual(self.tier(0.7), "可以用")
        self.assertEqual(self.tier(0.5), "推薦")


class StaleDataRankTests(unittest.TestCase):
    """舊資料（超過 60 分鐘，或這次讀取失敗只能顯示快取）不能排在剛讀到的前面。"""

    def res(self, used, minutes_ago, failed=False):
        from datetime import timedelta

        r = ProviderResult("X", metrics=[Metric("每週（已使用）", "", used)],
                           fetched_at=(NOW - timedelta(minutes=minutes_ago)).astimezone())
        r.raw = {"provenance": {"cached": True} if failed or minutes_ago else {}}
        if failed:
            r.errors = ["擴充功能讀取逾時"]
        return r

    def test_age_boundary(self):
        self.assertEqual(ranking.rank_one("a", "A", self.res(0.05, 59), NOW).tier, "推薦")
        old = ranking.rank_one("a", "A", self.res(0.05, 60), NOW)
        self.assertEqual(old.tier, "待更新")
        self.assertIn("1 小時前", old.advice)
        self.assertEqual(old.remaining_text, "95%")  # 數字照樣顯示

    def test_failed_refresh_and_mixed_order(self):
        failed = ranking.rank_one("a", "A", self.res(0.05, 5, failed=True), NOW)
        self.assertEqual(failed.tier, "待更新")
        self.assertIn("這次讀取失敗", failed.advice)
        # 剛開程式、單純顯示 5 分鐘前的快取（沒有讀取失敗）：照常推薦
        self.assertEqual(ranking.rank_one("a", "A", self.res(0.05, 5), NOW).tier, "推薦")
        week_old = self.res(0.05, 7 * 24 * 60, failed=True)
        fresh = ProviderResult("B", metrics=[Metric("每週（已使用）", "", 0.2)], fetched_at=NOW.astimezone())
        order = [r.key for r in ranking.rank_all([("old", "Old", week_old), ("new", "New", fresh)], NOW)]
        self.assertEqual(order, ["new", "old"])


class BadDateTests(unittest.TestCase):
    def test_impossible_dates_return_none(self):
        """網頁上的日期時間不合理（或 2/29 跨到平年）：回傳 None，不讓卡片或 aiud recommend 出錯。"""
        now = datetime(2028, 3, 2, 12, 0)
        for text in ("2026-02-30 10:00 重設", "週一 25:00 重設", "12:99 重設", "2/29 10:00 重設"):
            self.assertIsNone(ranking.hours_until(text, now), text)

    def test_english_am_pm(self):
        now = datetime(2026, 12, 10, 12, 0)
        self.assertAlmostEqual(ranking.hours_until("Resets at 3:00 PM", now), 3.0)
        self.assertAlmostEqual(ranking.hours_until("Resets at 12:30 am", now), 12.5)
        self.assertAlmostEqual(ranking.hours_until("Resets at 9:15 a.m.", now), 21.25)


if __name__ == "__main__":
    unittest.main()
