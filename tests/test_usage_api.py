"""網站用量 API（Claude、ChatGPT、Muse、Muse Code、即夢、Dreamina、可靈）、Poe 點數 API、GitHub Copilot 用量頁的測試。

  • 用量 API 區塊（【用量 API】…）的解析：不需要瀏覽器。
  • Poe：用本機假伺服器模擬 api.poe.com。
  • 設定 TEST_CHROMIUM_PATH 時：用真的 Chromium 載入擴充功能，讀本機假網站的用量 API（含沒登入時改讀畫面）。
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from ext_helper import paired_extension_dir  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import web_cache, web_reader  # noqa: E402
from quota_monitor.providers import PROVIDERS, poe_provider  # noqa: E402
from quota_monitor.sites.github_copilot import parse_github_copilot  # noqa: E402

# Claude 設定 → 使用量的畫面文字（數字是假的）：API 讀到後，擴充功能另外送回這段
CLAUDE_SETTINGS_TEXT = """您的使用量
Pro
請注意。照目前的速度，您的額度星期六上午就會用完，撐不到星期一重設。
升級方案
購買使用量額度
目前工作階段
於 上午9:50 重設
22%
本週
星期一上午9:00 重設
20%
由我們為您負擔的使用量
此使用量來自優惠額度，因此不計入您的 5 小時或每週上限。
Claude Duet 額度
週一上午9:00 重設
已使用 US$9.88 / US$500"""

BLOCK = """【用量 API】
Claude Max 5x
百分比｜5 小時工作階段｜37｜2026-12-13T06:08:00Z
百分比｜每週（所有模型）｜12.5｜
金額｜額外用量｜3.2｜50｜USD｜
數量｜進階模型要求｜120｜500｜次｜
數量｜沒有上限的次數｜7｜｜次｜
餘額｜點數餘額｜1234.5｜點
餘額｜方案額度｜不限量｜
奇怪的一行
【/用量 API】
畫面上的其他文字 99%"""


class ApiBlockTests(unittest.TestCase):
    def test_parse(self):
        ms = web_reader.parse_api_block(BLOCK)
        got = [(m.label, m.value) for m in ms]
        self.assertEqual(got, [
            ("5 小時工作階段（已使用）", "37%"),
            ("每週（所有模型，已使用）", "12.5%"),
            ("額外用量（已使用）", "US$3.20 / US$50"),
            ("進階模型要求（已使用）", "120 / 500 次"),
            ("沒有上限的次數（已使用）", "7 次"),
            ("點數餘額", "1,234.50 點"),
            ("方案額度", "不限量"),
        ])
        self.assertAlmostEqual(ms[0].ratio, 0.37)
        self.assertAlmostEqual(ms[2].ratio, 0.064)
        self.assertAlmostEqual(ms[3].ratio, 0.24)
        self.assertIsNone(ms[4].ratio)
        self.assertTrue(ms[0].hint.endswith(" 重設"), ms[0].hint)
        self.assertEqual(ms[1].hint, "")

    def test_same_reset_only_on_first_row(self):
        self.assertEqual(web_reader.parse_api_block("【用量 API】\n百分比｜x｜0.683248｜\n【/用量 API】")[0].value, "0.7%")
        ms = web_reader.parse_api_block("【用量 API】\n百分比｜方案額度｜60｜2027-01-01T00:00:00Z\n"
                                        "百分比｜　└ Auto 模型｜40｜2027-01-01T00:00:00Z\n【/用量 API】")
        self.assertTrue(ms[0].hint)
        self.assertEqual(ms[1].hint, "")
        self.assertEqual(ms[1].label, "　└ Auto 模型（已使用）")  # 全形空白縮排保留

    def test_no_block(self):
        self.assertIsNone(web_reader.parse_api_block("一般頁面 45%"))
        self.assertIsNone(web_reader.api_block_lines(""))

    def test_api_time_local(self):
        t = datetime(2026, 12, 13, 6, 8, tzinfo=timezone.utc)
        local = t.astimezone()
        self.assertEqual(web_reader.api_time("2026-12-13T06:08:00Z"),
                         f"{local.month}/{local.day}（{'一二三四五六日'[local.weekday()]}）{local:%H:%M}")
        self.assertEqual(web_reader.api_time("not a date"), "")
        self.assertEqual(web_reader.api_time(""), "")

    def test_result_from_text_uses_block_only(self):
        res = web_reader.result_from_text("Claude 訂閱", "u", "https://claude.ai/new", BLOCK,
                                          web_reader.LOGIN_HINT_EXTENSION)
        self.assertEqual(res.status, "ok")
        self.assertNotIn("99%", [m.value for m in res.metrics])  # 區塊外的畫面文字不算
        self.assertTrue(web_reader.apply_site_parser(res, "claude"))  # 不會被畫面解析蓋掉
        self.assertEqual(res.metrics[0].value, "37%")
        web_reader.apply_plan(res, "claude")
        self.assertEqual((res.metrics[0].label, res.metrics[0].value), ("方案", "Claude Max 5x"))
        res.raw["click_log"] = "v1.17.0 用用量 API 直接讀到 Claude 用量 API"
        prov = web_cache.describe(res, "claude", "extension", True)
        self.assertEqual(prov, {"source": "Chrome → 網站用量 API", "level": "high"})

    def test_claude_page_extras(self):
        # 擴充功能用 API 讀到後，另外送回設定頁的文字：Duet 金額、速度提醒（數字都是假的）
        block = ("【用量 API】\nClaude Pro\n百分比｜5 小時工作階段｜22｜2026-12-15T01:50:00Z\n"
                 "百分比｜每週（所有模型）｜20｜2026-12-21T01:00:00Z\n百分比｜Claude Duet 額度｜1.98｜\n"
                 "百分比｜其他限制｜7｜\n【/用量 API】\n不認得的用量代號（顯示為「其他限制」）：zz_test")
        res = web_reader.result_from_text("Claude 訂閱", "u", "https://claude.ai/new", block,
                                          web_reader.LOGIN_HINT_EXTENSION)
        res.raw["extra_text"] = CLAUDE_SETTINGS_TEXT
        web_reader.apply_site_parser(res, "claude")
        web_reader.apply_plan(res, "claude")
        web_reader.apply_page_extras(res, "claude")
        web_reader.apply_free_resets(res)
        rows = [(m.label, m.value) for m in res.metrics]
        self.assertEqual(rows, [("方案", "Claude Pro"), ("5 小時工作階段（已使用）", "22%"),
                                ("每週（所有模型，已使用）", "20%"), ("Claude Duet 額度（已使用）", "US$9.88 / US$500"),
                                ("其他限制（已使用）", "7%")])
        duet = res.metrics[3]
        self.assertAlmostEqual(duet.ratio, 9.88 / 500)
        self.assertIn("重設", duet.hint)
        self.assertEqual(res.notes[0], "⚠ 照目前的速度，您的額度星期六上午就會用完，撐不到星期一重設。")
        self.assertIn("zz_test", res.raw["page_text"])  # 不認得的代號：按「詳細」看得到

    def test_claude_week_detail_from_page(self):
        # 設定頁「本週」展開的細項接在 API 的每週那一列後面；API 自己有一列的（每週（Cowork））不重複
        block = ("【用量 API】\nClaude Pro\n百分比｜每週（所有模型）｜17｜\n百分比｜每週（Cowork）｜1｜\n【/用量 API】")
        res = web_reader.result_from_text("Claude 訂閱", "u", "https://claude.ai/new", block,
                                          web_reader.LOGIN_HINT_EXTENSION)
        res.raw["extra_text"] = ("本週\n最高 2 倍\n星期一上午9:00 重設\n目前：第 3 天（共 7 天）\n17%\n"
                                 "Claude Code\n8%\n對話\n8%\nCowork\n1%")
        web_reader.apply_site_parser(res, "claude")
        web_reader.apply_page_extras(res, "claude")
        web_reader.apply_page_extras(res, "claude")  # 讀兩次也不重複
        self.assertEqual([(m.label, m.value) for m in res.metrics if m.label != "方案"],
                         [("每週（所有模型，已使用）", "17%"), ("　└ Claude Code", "8%"), ("　└ 對話", "8%"),
                          ("每週（Cowork，已使用）", "1%")])
        week = next(m for m in res.metrics if m.label.startswith("每週（所有模型"))
        self.assertEqual(week.hint.count("節日加碼 最高 2 倍"), 1)

    def test_claude_holiday_bonus_from_page(self):
        # 節日活動期間：設定頁另有「歲末使用量 可用 2 倍久」，API 讀到時也補在卡片上（只加一次）
        block = ("【用量 API】\nClaude Pro\n百分比｜5 小時工作階段｜15｜2026-12-23T01:50:00Z\n【/用量 API】")
        res = web_reader.result_from_text("Claude 訂閱", "u", "https://claude.ai/new", block,
                                          web_reader.LOGIN_HINT_EXTENSION)
        res.raw["extra_text"] = ("您的使用量\n2 倍使用量及一次免費重設\n目前工作階段\n2 倍\n於 上午9:50 重設\n15%\n"
                                 "由我們為您負擔的使用量\n歲末使用量\n1月3日 結束\n可用 2 倍久")
        web_reader.apply_site_parser(res, "claude")
        web_reader.apply_page_extras(res, "claude")
        web_reader.apply_page_extras(res, "claude")
        bonus = [(m.label, m.value, m.hint) for m in res.metrics if m.label.startswith("🎁")]
        self.assertEqual(bonus, [("🎁 歲末使用量", "2 倍用量", "1月3日 結束")])

    def test_claude_page_extras_only_for_api_reads(self):
        # 沒有設定頁文字、或這次本來就是讀畫面：不動
        res = web_reader.result_from_text("Claude 訂閱", "u", "https://claude.ai/new", BLOCK,
                                          web_reader.LOGIN_HINT_EXTENSION)
        before = [(m.label, m.value) for m in res.metrics]
        web_reader.apply_page_extras(res, "claude")
        self.assertEqual([(m.label, m.value) for m in res.metrics], before)
        res.raw["extra_text"] = CLAUDE_SETTINGS_TEXT
        web_reader.apply_page_extras(res, "chatgpt")
        self.assertEqual(res.notes, [])

    def test_reset_hint_is_understood_by_ranking(self):
        from quota_monitor import ranking
        ms = web_reader.parse_api_block(BLOCK)
        now = datetime(2026, 12, 12, 0, 0)
        hrs = ranking.hours_until(ms[0].hint, now)
        self.assertIsNotNone(hrs)
        self.assertGreater(hrs, 0)


class GithubCopilotTests(unittest.TestCase):
    def test_used_of_total(self):
        text = "Copilot Pro\nUsage\nUsage this cycle\n450 / 1,000 AI credits used\nResets on Jan 1\nFeatures"
        ms = parse_github_copilot(text)
        self.assertEqual((ms[0].label, ms[0].value), ("AI Credits（已使用）", "450 / 1,000"))
        self.assertAlmostEqual(ms[0].ratio, 0.45)
        self.assertEqual(ms[0].hint, "Resets on Jan 1")
        self.assertEqual(web_reader.detect_plan("github_copilot", text), "Copilot Pro")
        self.assertNotIn("Resets on Jan 1", [m.label for m in ms])  # 不重複列出重設時間

    def test_used_only_split_lines(self):
        ms = parse_github_copilot("Usage this cycle\n100\nAI credits used\nOther")
        self.assertEqual((ms[0].label, ms[0].value), ("AI Credits（已使用）", "100 點"))
        self.assertIsNone(ms[0].ratio)

    def test_free_plan_name(self):
        self.assertEqual(web_reader.detect_plan("github_copilot", "Copilot Free"), "免費方案（Copilot Free）")


# ---- Poe：假的 api.poe.com ----
NOW_MS = int(datetime.now(timezone.utc).timestamp() * 1000)


class HailuoTests(unittest.TestCase):
    def parse(self, text):
        res = web_reader.result_from_text("海螺 Hailuo", "u", "https://hailuoai.video/", text,
                                          web_reader.LOGIN_HINT_EXTENSION)
        web_reader.apply_site_parser(res, "hailuo")
        web_reader.apply_plan(res, "hailuo")
        return [(m.label, m.value) for m in res.metrics]

    def test_credit_formats(self):
        self.assertEqual(self.parse("Create\nCredits\n1,250\nSubscribe"), [("剩餘點數", "1,250 點")])
        self.assertEqual(self.parse("Explore\n1,250 Credits\nUpgrade"), [("剩餘點數", "1,250 點")])
        self.assertEqual(self.parse("Pro Plan\nCredits: 860\nRenews on Jan 3"),
                         [("方案", "Hailuo Pro"), ("剩餘點數", "860 點")])

    def test_real_pages(self):
        # 2026-12 的海螺網頁：左側選單「0／升級」；作品的按讚數不能當成點數
        nav = "MiniMax H3 Image 正式上線\n立即探索\n首頁\nDesign\nHot\n資產\n工具\n視頻\n圖像\nH3\n音頻\n0\n升級\n創建視頻\n推薦\n1127\n1277"
        self.assertEqual(self.parse(nav), [("剩餘點數", "0 點")])
        detail = "積分詳情\n剩餘積分\n1,250\n=\n會員積分\n1,000\n+\n補足積分\n0\n+\n獎勵積分\n250\n全部"
        self.assertEqual(self.parse(detail), [("剩餘點數", "1,250 點")])
        self.assertEqual(self.parse("首頁\n推薦\n1127\n1277\n2836"), [])

    def test_ranking_is_credit_based(self):
        from quota_monitor import ranking
        res = web_reader.result_from_text("海螺", "u", "https://hailuoai.video/", "860 Credits",
                                          web_reader.LOGIN_HINT_EXTENSION)
        web_reader.apply_site_parser(res, "hailuo")
        self.assertEqual(ranking.rank_one("hailuo", "海螺", res).tier, "點數制")


class MuseCodeNoSubscriptionTests(unittest.TestCase):
    def test_unsubscribed_is_not_an_error(self):
        from quota_monitor import diagnose, site_rules
        text = ("Skip to content\nModel API\nDashboard\nUsage\nStart building with a Muse Code subscription\n"
                "Build, code and test using high-powered AI agents and more.\nView plans\nNot now\nUsage\n"
                "Date range\nDec 8 – 14, 2026\n$0.00\nSpend\n0\n1\n2")
        res = web_reader.result_from_text("Muse Code", "u", "https://dev.meta.ai/usage", text,
                                          web_reader.LOGIN_HINT_EXTENSION)
        web_reader.apply_site_parser(res, "muse_code")
        web_reader.apply_plan(res, "muse_code")
        self.assertEqual([(m.label, m.value) for m in res.metrics][:1], [("方案", "未訂閱")])
        self.assertIsNone(diagnose.diagnose(res, "muse_code", site_rules.load()))
        self.assertEqual(diagnose.health(res, True), "ok")
        self.assertFalse(any("找不到額度" in n for n in res.notes))
        self.assertEqual(res.metrics[1].value, "$0.00")

    def test_spend_after_dismissing_banner(self):
        from quota_monitor import diagnose, site_rules
        text = ("Skip to content\nModel API\nDashboard\nUsage\nUsage\nNew usage can take up to an hour to appear.\n"
                "Date range\nDec 8 – 14, 2026\nNT$0\nSpend\n12月8日\n0\n1\nInput tokens")
        res = web_reader.result_from_text("Muse Code", "u", "https://dev.meta.ai/usage", text,
                                          web_reader.LOGIN_HINT_EXTENSION)
        web_reader.apply_site_parser(res, "muse_code")
        web_reader.apply_plan(res, "muse_code")
        self.assertEqual([(m.label, m.value, m.hint) for m in res.metrics],
                         [("方案", "未訂閱", ""), ("API 花費", "NT$0", "Dec 8 – 14, 2026")])
        self.assertIsNone(diagnose.diagnose(res, "muse_code", site_rules.load()))
        self.assertFalse(any("找不到額度" in n for n in res.notes))


class KlingPageTests(unittest.TestCase):
    """點數 API 讀不到時，改讀可靈網頁畫面（2026-12 的 kling.ai/app）。"""

    def parse(self, text):
        res = web_reader.result_from_text("可靈 Kling", "u", "https://kling.ai/app/", text,
                                          web_reader.LOGIN_HINT_EXTENSION)
        web_reader.apply_site_parser(res, "kling")
        return [(m.label, m.value) for m in res.metrics]

    def test_sidebar(self):
        page = ("Create Videos, Images and More in One Workspace\nUpgrade Now\nHome\nGenerate\nCanvas\nAssets\n66\n"
                "Plans from\n$6.99\nVideo Generation\nRecommended\nFollows\ncreatorA\n296\ncreatorB\n634")
        self.assertEqual(self.parse(page), [("剩餘靈感值", "66 點")])

    def test_credit_dialog(self):
        page = ("Home\nAssets\n66\nPersonal Workspace - Credit Details\nRemaining Credits\n1,066\n=\n"
                "Membership Credits\n1,000\n+\nTop-up Credits\n0\n+\nBonus Credits\n66\nAll\nConsumed")
        self.assertEqual(self.parse(page), [("剩餘靈感值", "1,066 點"), ("　└ 會員靈感值", "1,000 點"),
                                            ("　└ 贈送靈感值", "66 點")])

    def test_feed_numbers_are_not_credits(self):
        self.assertEqual(self.parse("Home\nRecommended\ncreatorA\n296\ncreatorB\n634"), [])

    def test_ranking_is_credit_based(self):
        from quota_monitor import ranking
        res = web_reader.result_from_text("可靈", "u", "https://kling.ai/app/", "Assets\n66\nPlans from",
                                          web_reader.LOGIN_HINT_EXTENSION)
        web_reader.apply_site_parser(res, "kling")
        self.assertEqual(ranking.rank_one("kling", "可靈", res).tier, "點數制")


class PoeHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer poe-key":
            return self._json(401, {"error": "bad key"})
        u = urlparse(self.path)
        if u.path == "/usage/current_balance":
            return self._json(200, {"current_point_balance": 12345})
        if u.path == "/usage/points_history":
            q = parse_qs(u.query)
            if "starting_after" not in q:
                return self._json(200, {"data": [
                    {"creation_time": NOW_MS * 1000, "cost_points": 100, "query_id": "a"},   # 微秒
                    {"creation_time": NOW_MS - 3 * 86400_000, "cost_points": 50, "query_id": "b"},  # 毫秒
                ], "has_more": True})
            return self._json(200, {"data": [
                {"creation_time": (NOW_MS - 40 * 86400_000) / 1000, "cost_points": 999, "query_id": "c"},  # 30 天前
            ], "has_more": False})
        return self._json(404, {})


class PoeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("NO_PROXY", "127.0.0.1")
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), PoeHandler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.old = poe_provider.BASE
        poe_provider.BASE = f"http://127.0.0.1:{cls.srv.server_port}"

    @classmethod
    def tearDownClass(cls):
        poe_provider.BASE = cls.old
        cls.srv.shutdown()

    def test_in_providers(self):
        self.assertIn("poe", PROVIDERS)

    def test_balance_and_history(self):
        res = poe_provider.fetch({}, {"api_key": "poe-key"})
        self.assertEqual(res.status, "ok", res.errors)
        got = {m.label: m.value for m in res.metrics}
        self.assertEqual(got["剩餘點數"], "12,345 點")
        self.assertEqual(got["今天用掉"], "100 點")
        self.assertEqual(got["最近 30 天用掉"], "150 點")  # 40 天前的不算

    def test_bad_and_missing_key(self):
        res = poe_provider.fetch({}, {"api_key": "wrong"})
        self.assertEqual(res.status, "error")
        self.assertIn("401", res.errors[0])
        self.assertEqual(poe_provider.fetch({}, {}).status, "empty")


# ---- 真的 Chromium＋擴充功能：本機假網站提供 Claude／ChatGPT 等網站的用量 API ----
ORG = "11111111-2222-3333-4444-555555555555"
CLAUDE_USAGE = {
    "five_hour": {"utilization": 37, "resets_at": "2026-12-13T06:08:00.000000+00:00"},
    "seven_day": {"utilization": 12, "resets_at": "2026-12-16T01:00:00Z"},
    "seven_day_opus": None,
    "seven_day_sonnet": {"utilization": 5, "resets_at": "2026-12-16T01:00:00Z"},
    "maple_sundial": {"utilization": 1.98, "resets_at": None},  # Claude Duet 額度
    "zz_new_limit": {"utilization": 7, "resets_at": None},      # 不認得的代號
    "extra_usage": {"is_enabled": True, "monthly_limit": 5000, "used_credits": 320, "currency": "USD"},
}
WHAM_USAGE = {
    "plan_type": "plus",
    "email": "someone@example.com",
    "rate_limit": {"primary_window": {"used_percent": 42, "limit_window_seconds": 18000, "reset_at": 1797138480},
                   "secondary_window": {"used_percent": 18, "limit_window_seconds": 604800, "reset_after_seconds": 3600}},
    "credits": {"has_credits": True, "unlimited": False, "balance": 25.5},
}
MUSE_ACTION = "40" + "ab12" * 10
MUSE_CHUNK = ('(0,r.createServerReference)("%s",r.callServer,void 0,r.findSourceMapURL,"fetchSubscriptionAction");'
              % MUSE_ACTION)
MUSE_PAGE = ('<html><head><title>muse-page</title><script src="/_next/static/chunks/app-1.js"></script>'
             '<script src="/_next/static/chunks/settings-2.js"></script></head><body>muse-page 畫面</body></html>')


def muse_flight():
    sub = {"usage": {"percentUsed": 3, "resetsAt": int(time.time()) + 3 * 86400},
           "usageRowValueLabel": "3% used (2.8B tokens left)", "tier": {"name": "Power"},
           "email": "someone@example.com", "topupBalance": 1_500_000, "topupTotal": 5_000_000,
           "topupRowValueLabel": "1.2M tokens left",
           "agreement": {"currentPeriodEndTime": int(time.time()) + 20 * 86400}}
    return '0:{"a":"$@1","f":"","b":"build"}\n1:' + json.dumps({"success": True, "subscription": sub}) + "\n"


def muse_code_quota():
    now = int(time.time())
    return {"subscription_quota": {"tier": "Muse Code Power Usage",
                                   "window_weighted_used": "250", "window_weighted_limit": "1000",
                                   "window_resets_at": now + 7200, "window_duration_secs": 18000,
                                   "weekly_weighted_used": "1200", "weekly_weighted_limit": "10000",
                                   "weekly_resets_at": now + 4 * 86400}}


# Dreamina：網頁載入時自己查一次積分（擴充功能的 capture.js 旁聽，網址 /jm* 才會注入）
DREAMINA_PAGE = ("<html><head><title>jm-dreamina-page</title></head><body>dreamina 畫面"
                 "<script>fetch('/commerce/v1/benefits/user_credit?aid=513695',{method:'POST',"
                 "headers:{'appid':'513695','Content-Type':'application/json'},body:'{}'})</script></body></html>")
PAGE = "<html><head><title>{t}</title></head><body><h1>{t}</h1><p>畫面上沒有用量數字</p></body></html>"
CLAUDE_PAGE = ("<html><head><title>Claude</title></head><body><h1>claude-page</h1>"
               + "".join(f"<div>{line}</div>" for line in CLAUDE_SETTINGS_TEXT.splitlines()) + "</body></html>")


# 「本週」可以展開的設定頁：整列是一個展開按鈕（文字裡有「重設」時間），點了才出現 Claude Code／對話／Cowork；
# 旁邊的「免費重設」按鈕絕對不能被點到
CLAUDE_WEEK_PAGE = """<html><head><title>Claude</title></head><body>
<div>您的使用量</div><div>Pro</div>
<div>目前工作階段</div><div>2 倍</div><div>於 下午3:30 重設</div><div>19%</div>
<div role="button" aria-expanded="false" id="wk" onclick="this.setAttribute('aria-expanded', this.getAttribute('aria-expanded') === 'true' ? 'false' : 'true');
  document.getElementById('detail').style.display = this.getAttribute('aria-expanded') === 'true' ? 'block' : 'none'">
  <div>本週</div><div>最高 2 倍</div><div>星期一上午9:00 重設</div><div>17%</div></div>
<div id="detail" style="display:none"><div>Claude Code</div><div>8%</div><div>對話</div><div>8%</div><div>Cowork</div><div>1%</div></div>
<div>上限重設次數</div><div>完整重設</div><div>於 12月25日 下午3:59 [GMT+8] 到期</div>
<button onclick="document.body.insertAdjacentHTML('beforeend', '<div>CLICKED</div>')">免費重設</button>
</body></html>"""


# 「本週」同一列有兩個沒有文字的圖示按鈕：看不出哪個是展開，一個都不能點
CLAUDE_WEEK_AMBIGUOUS = """<html><head><title>Claude</title></head><body>
<div>您的使用量</div><div>目前工作階段</div><div>於 下午3:30 重設</div><div>19%</div>
<div style="display:flex;gap:8px"><div>本週</div>
  <button style="width:20px;height:20px" onclick="document.body.insertAdjacentHTML('beforeend', '<div>CLICKED-A</div>')"></button>
  <button style="width:20px;height:20px" onclick="document.body.insertAdjacentHTML('beforeend', '<div>CLICKED-B</div>')"></button></div>
<div>星期一上午9:00 重設</div><div>17%</div>
</body></html>"""


class UsageApiHandler(BaseHTTPRequestHandler):
    logged_in = True

    def log_message(self, *a):
        pass

    def _send(self, status, body, ctype="application/json"):
        data = (body if isinstance(body, str) else json.dumps(body)).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path in ("/claude-page", "/settings/usage"):
            return self._send(200, CLAUDE_PAGE, "text/html")
        if u.path == "/claude-week-ambiguous":
            return self._send(200, CLAUDE_WEEK_AMBIGUOUS, "text/html")
        if u.path == "/claude-week":
            return self._send(200, CLAUDE_WEEK_PAGE, "text/html")
        if u.path == "/claude-no-dialog":  # 網址的 #settings/usage 沒有打開設定視窗
            return self._send(200, PAGE.format(t="claude-no-dialog"), "text/html")
        if u.path in ("/chatgpt-page", "/muse_code-page", "/jimeng-page", "/kling-page"):
            return self._send(200, PAGE.format(t=u.path.strip("/")), "text/html")
        if u.path == "/jm-dreamina-page":
            return self._send(200, DREAMINA_PAGE, "text/html")
        if u.path == "/muse-page":
            return self._send(200, MUSE_PAGE, "text/html")
        if u.path.startswith("/_next/static/chunks/"):  # 網站的 JS 檔：不需要登入
            return self._send(200, MUSE_CHUNK if "settings" in u.path else "console.log(1)", "application/javascript")
        if not self.logged_in:
            return self._send(401, {"error": "not logged in"})
        bearer = self.headers.get("Authorization") == "Bearer test-chatgpt-token"
        routes = {
            "/api/organizations": [{"uuid": "api-only", "name": "Console", "capabilities": ["api"]},
                                   {"uuid": ORG, "name": "Alex's Org", "capabilities": ["chat", "claude_max"],
                                    "rate_limit_tier": "default_claude_max_5x"}],
            f"/api/organizations/{ORG}/usage": CLAUDE_USAGE,
            "/api/auth/session": {"accessToken": "test-chatgpt-token", "user": {"email": "someone@example.com"}},
            "/backend-api/wham/usage": WHAM_USAGE if bearer else None,
            "/backend-api/wham/rate-limit-reset-credits": {"available_count": 1, "credits": [
                {"status": "available", "title": "完整重置（每週 + 5 小時）", "description": "免費",
                 "expires_at": "2026-12-20T04:00:00Z", "is_supported_by_plan": True}]} if bearer else None,
            "/api/account/point": {"status": 200, "result": 1, "data": {"total": 6650, "uid": "12345678"}},
            "/api/portal/teams": {"teams": [{"team_id": 987654, "team_name": "Alex's Team"}]},
            "/api/portal/teams/987654/subscription-quota": muse_code_quota(),
        }
        body = routes.get(u.path)
        if body is None:
            return self._send(404, {"error": "not found"})
        self._send(200, body)

    def do_POST(self):
        # muse.ai 的 server action：要帶對的 Next-Action 才回訂閱資料
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"null")
        if not self.logged_in:
            return self._send(401, "not logged in", "text/plain")
        if urlparse(self.path).path == "/commerce/v1/benefits/user_credit":
            q = parse_qs(urlparse(self.path).query)
            if q.get("aid") != ["513695"] or self.headers.get("appid") != "513695":
                return self._send(200, {"ret": "1000", "errmsg": "invalid param"})
            return self._send(200, {"ret": "0", "data": {
                "credit": {"gift_credit": 66, "purchase_credit": 0, "vip_credit": 100},
                "expiring_credits": [{"expire_time": int(time.time()) + 86400, "credit": 66}],
                "user_id": "12345678"}})
        if self.path != "/" or self.headers.get("Next-Action") != MUSE_ACTION or body != [{"includeAgreement": True}]:
            return self._send(404, "unknown action", "text/plain")
        self._send(200, muse_flight(), "text/x-component")


@unittest.skipUnless(os.environ.get("TEST_CHROMIUM_PATH"), "未設定 TEST_CHROMIUM_PATH")
class RealUsageApiTests(unittest.TestCase):
    def _read(self, logged_in, only=None):
        from playwright.sync_api import sync_playwright

        from quota_monitor import ext_bridge
        from test_ext_bridge import Collector

        handler = type("H", (UsageApiHandler,), {"logged_in": logged_in})
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        sites = [("claude", "Claude 訂閱", base + "/claude-page"),
                 ("chatgpt", "ChatGPT", base + "/chatgpt-page"),
                 ("muse", "Muse", base + "/muse-page"),
                 ("muse_code", "Muse Code", base + "/muse_code-page"),
                 ("jimeng", "即夢", base + "/jimeng-page"),
                 ("kling", "可靈 Kling", base + "/kling-page"),
                 ("dreamina", "Dreamina", base + "/jm-dreamina-page")]
        if only:
            sites = [(k, n, base + path) for k, n, path in only]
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
                for _ in range(1100):
                    if c.done.is_set():
                        break
                    keep.wait_for_timeout(500)
                bridge.shutdown()
            finally:
                ctx.close()
                srv.shutdown()
        self.assertTrue(c.done.is_set(), "擴充功能沒有完成")
        return c.results

    def test_claude_settings_fallback_url(self):
        """設定視窗沒有自己打開：改開 /settings/usage 讀到 Duet 金額和免費重設（不必切到前景）。"""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        res = self._read(True, only=[("claude", "Claude 訂閱", "/claude-no-dialog#settings/usage")])["claude"]
        log = res.raw.get("click_log", "")
        self.assertIn("改開設定頁網址後另外讀到設定頁文字", log)
        self.assertNotIn("切到前景", log)
        web_reader.apply_site_parser(res, "claude")
        web_reader.apply_page_extras(res, "claude")
        self.assertIn("Claude Duet 額度（已使用）", [m.label for m in res.metrics if "$" in m.value])

    def test_claude_week_detail_expand(self):
        """展開「本週」讀到依產品分開的用量；整列文字有「重設」時間也點得到展開，「免費重設」按鈕絕不點。"""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        res = self._read(True, only=[("claude", "Claude 訂閱", "/claude-week#settings/usage")])["claude"]
        log = res.raw.get("click_log", "")
        self.assertIn("展開了本週明細", log)
        self.assertNotIn("CLICKED", res.raw.get("extra_text", ""))
        web_reader.apply_site_parser(res, "claude")
        web_reader.apply_page_extras(res, "claude")
        rows = [(m.label, m.value) for m in res.metrics]
        k = next(i for i, (lb, _) in enumerate(rows) if lb.startswith("每週（所有模型"))
        self.assertEqual(rows[k + 1:k + 4], [("　└ Claude Code", "8%"), ("　└ 對話", "8%"), ("　└ Cowork", "1%")])
        self.assertIn("節日加碼 最高 2 倍", res.metrics[k].hint)

    def test_claude_week_ambiguous_toggle_is_not_clicked(self):
        """同一列有兩個圖示按鈕：不點任何一個，只記錄原因；主額度照樣顯示。"""
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        res = self._read(True, only=[("claude", "Claude 訂閱", "/claude-week-ambiguous#settings/usage")])["claude"]
        log = res.raw.get("click_log", "")
        self.assertIn("看不出是哪一個", log)
        self.assertNotIn("CLICKED", res.raw.get("extra_text", ""))

    def test_usage_apis(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        results = self._read(True)
        for key, res in results.items():
            text = res.raw.get("page_text", "")
            self.assertIn("用用量 API 直接讀到", res.raw.get("click_log", ""), (key, res.raw.get("click_log")))
            for secret in ("test-chatgpt-token", "someone@example.com", "Alex", ORG, "api-only", "987654", MUSE_ACTION, "12345678"):
                self.assertNotIn(secret, text, key)  # token、帳號、組織名稱都不回傳
            web_reader.apply_site_parser(res, key)
            web_reader.apply_plan(res, key)
            web_reader.apply_page_extras(res, key)
            web_reader.apply_free_resets(res)

        claude = [(m.label, m.value) for m in results["claude"].metrics]
        self.assertEqual(claude[:7], [("方案", "Claude Max 5x"), ("5 小時工作階段（已使用）", "37%"),
                                      ("每週（所有模型，已使用）", "12%"), ("每週（Sonnet，已使用）", "5%"),
                                      ("Claude Duet 額度（已使用）", "US$9.88 / US$500"),
                                      ("其他限制（已使用）", "7%"), ("額外用量（已使用）", "US$3.20 / US$50")])
        self.assertTrue(results["claude"].notes[0].startswith("⚠ 照目前的速度"))
        self.assertIn("zz_new_limit", results["claude"].raw["page_text"])
        self.assertTrue(results["claude"].metrics[1].hint.endswith("重設"))

        chatgpt = [(m.label, m.value) for m in results["chatgpt"].metrics]
        self.assertEqual(chatgpt[:4], [("方案", "ChatGPT Plus"), ("5 小時上限（已使用）", "42%"),
                                       ("每週上限（已使用）", "18%"), ("點數餘額", "25.50 點")])
        self.assertIn(("🔄 免費重設", "可用 1 次"), chatgpt)
        self.assertTrue(results["chatgpt"].metrics[2].hint.endswith("重設"))  # reset_after_seconds 也換算成時間

        muse = [(m.label, m.value) for m in results["muse"].metrics]
        self.assertEqual(muse[:5], [("方案", "Muse Power"), ("每週額度（已使用）", "3%"), ("本週剩餘", "2.8B tokens"),
                                    ("額外 tokens", "1.2M tokens"), ("方案續訂", muse[4][1])])
        self.assertRegex(muse[4][1], r"^\d{1,2}/\d{1,2}$")
        self.assertTrue(results["muse"].metrics[1].hint.endswith("重設"))

        from quota_monitor import ranking

        mc = [(m.label, m.value) for m in results["muse_code"].metrics]
        self.assertEqual(mc[:3], [("方案", "Muse Code Power Usage"), ("5 小時（已使用）", "25%"), ("每週（已使用）", "12%")])
        r = ranking.rank_one("muse_code", "Muse Code", results["muse_code"])
        self.assertIsNotNone(r)

        jm = [(m.label, m.value) for m in results["jimeng"].metrics]
        self.assertEqual(jm[:4], [("方案", "即夢會員"), ("剩餘積分", "166 點"), ("　└ 會員積分", "100 點"),
                                  ("　└ 贈送積分", "66 點")])
        self.assertEqual(jm[4][0], "最近到期")
        self.assertEqual(ranking.rank_one("jimeng", "即夢", results["jimeng"]).tier, "點數制")

        dm = [(m.label, m.value) for m in results["dreamina"].metrics]
        self.assertEqual(dm[:4], [("方案", "Dreamina 會員"), ("剩餘積分", "166 點"), ("　└ 會員積分", "100 點"),
                                  ("　└ 贈送積分", "66 點")])

        kl = [(m.label, m.value) for m in results["kling"].metrics]
        self.assertEqual(kl, [("剩餘靈感值", "66.50 點")])
        self.assertEqual(ranking.rank_one("kling", "可靈", results["kling"]).tier, "點數制")

    def test_falls_back_to_page_when_not_logged_in(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        results = self._read(False)
        for key, res in results.items():
            log = res.raw.get("click_log", "")
            self.assertIn("API 讀取失敗", log, (key, log, res.errors, res.notes[:2]))
            self.assertIn("改讀畫面", log, key)
            self.assertNotIn("【用量 API】", res.raw.get("page_text", ""), key)
            self.assertIn(key, res.raw.get("page_text", ""))  # 照原本的方式讀到畫面文字


if __name__ == "__main__":
    unittest.main()
