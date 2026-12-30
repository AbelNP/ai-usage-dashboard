"""v1.56 操作便利性：卡片以「剩餘」為主、去敏複製。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from quota_monitor import app  # noqa: E402
except ImportError:  # 沒有 tkinter 的環境
    app = None
from quota_monitor.providers.base import Metric  # noqa: E402


@unittest.skipIf(app is None, "需要 tkinter")
class RemainingViewTests(unittest.TestCase):
    def test_used_percent_becomes_remaining(self):
        label, value, hint, left = app.remaining_view(Metric("本週（已使用）", "34%", 0.34, hint="星期一重設"))
        self.assertEqual((label, value, hint), ("本週", "剩 66%", "已用 34%；星期一重設"))
        self.assertAlmostEqual(left, 0.66)

    def test_site_remaining_percent(self):
        _l, value, hint, left = app.remaining_view(Metric("點數池（剩餘）", "74%", 0.74, higher_is_better=True))
        self.assertEqual((value, hint), ("剩 74%", "已用 26%"))
        self.assertAlmostEqual(left, 0.74)

    def test_amounts_keep_their_text(self):
        _l, value, hint, _ = app.remaining_view(Metric("額度（已使用）", "US$10.25 / US$500", 10.25 / 500))
        self.assertEqual((value, hint), ("US$10.25 / US$500", "剩 98%"))
        _l, value, hint, _ = app.remaining_view(Metric("點數", "剩 100 / 300 點", 200 / 300))
        self.assertEqual((value, hint), ("剩 100 / 300 點", "已用 67%"))

    def test_edges(self):
        self.assertEqual(app.remaining_view(Metric("a", "100%", 1.0))[1], "剩 0%")
        self.assertEqual(app.remaining_view(Metric("a", "0%", 0.0))[1], "剩 100%")
        self.assertEqual(app.remaining_view(Metric("a", "99.8%", 0.998))[1], "剩 <1%")
        self.assertEqual(app.remaining_view(Metric("a", "x", None))[3], None)

    def test_redact(self):
        out = app.redact("me@example.com 0912345678 id 3f2504e0-4f89-11d3-9a0c-0305e82c3301 "
                         "abcdefghijklmnopqrstuvwxyz12 https://x/y?token=abc&x=1 用量 37% 1,050 點")
        for secret in ("me@example.com", "0912345678", "3f2504e0", "abcdefghijklmnop", "token=abc"):
            self.assertNotIn(secret, out)
        self.assertIn("用量 37% 1,050 點", out)


if __name__ == "__main__":
    unittest.main()
