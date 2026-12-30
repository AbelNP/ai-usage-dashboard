"""檢查新版本：版本比較、GitHub 回應解析、只打開本專案網址、一天最多查一次。"""
import json
import unittest

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import __version__, updater


def fake(data):
    def fetch(url, timeout):
        assert url == updater.API_URL
        return json.dumps(data).encode()
    return fetch


class UpdaterTests(unittest.TestCase):
    def test_is_newer(self):
        self.assertTrue(updater.is_newer("1.41.0", "1.40.0"))
        self.assertTrue(updater.is_newer("v2.0", "1.99.9"))
        self.assertFalse(updater.is_newer("1.40.0", "1.40.0"))
        self.assertFalse(updater.is_newer("1.39.9", "1.40.0"))
        self.assertFalse(updater.is_newer("", "1.40.0"))

    def test_latest_release(self):
        url = f"https://github.com/{updater.REPO}/releases/tag/v9.0.0"
        rel = updater.latest_release(fake({"tag_name": "v9.0.0", "html_url": url}))
        self.assertEqual((rel.version, rel.url), ("9.0.0", url))

    def test_only_opens_project_url(self):
        rel = updater.latest_release(fake({"tag_name": "v9.0.0", "html_url": "https://evil.example/x"}))
        self.assertEqual(rel.url, updater.RELEASES_URL)

    def test_ignores_prerelease_and_bad_tags(self):
        self.assertIsNone(updater.latest_release(fake({"tag_name": "v9.0.0", "prerelease": True})))

    def test_bad_response_is_a_failure(self):
        """回應格式不對（空物件、沒有版本號、不是物件）：當成檢查失敗，不清掉原本的新版提示，下次再查。"""
        for bad in ({}, {"tag_name": "nightly"}, [], {"tag_name": None}):
            with self.assertRaises(ValueError, msg=bad):
                updater.latest_release(fake(bad))
        settings = {"latest_release": {"version": "99.0", "url": updater.RELEASES_URL}}
        with self.assertRaises(ValueError):
            updater.check(settings, fake({}), now=1000)
        self.assertNotIn("last_update_check", settings)  # 沒有記檢查時間：下次啟動會再查
        self.assertEqual(updater.remembered(settings).version, "99.0")  # 新版提示還在

    def test_no_release_yet(self):
        import urllib.error
        from unittest import mock

        def not_found(*a, **k):
            raise urllib.error.HTTPError(updater.API_URL, 404, "Not Found", {}, None)
        with mock.patch("urllib.request.urlopen", not_found):
            with self.assertRaises(updater.NoReleaseYet):
                updater.latest_release()

    def test_too_big(self):
        with self.assertRaises(ValueError):
            updater.latest_release(lambda u, t: b" " * (updater.MAX_BYTES + 1))

    def test_check(self):
        s = {}
        self.assertIsNone(updater.check(s, fake({"tag_name": "v" + __version__}), now=1000))
        self.assertEqual(s["last_update_check"], 1000)
        self.assertEqual(updater.check(s, fake({"tag_name": "v99.0.0"}), now=2000).version, "99.0.0")

    def test_remember(self):
        s = {}
        updater.remember(s, updater.Release("99.0.0", updater.RELEASES_URL))
        rel = updater.remembered(s)
        self.assertEqual((rel.version, rel.url), ("99.0.0", updater.RELEASES_URL))
        s["check_updates"] = False
        self.assertIsNone(updater.remembered(s))  # 關閉檢查就不提示
        s["check_updates"] = True
        updater.remember(s, updater.Release(__version__, updater.RELEASES_URL))  # 已是最新：清掉
        self.assertNotIn("latest_release", s)
        s["latest_release"] = {"version": "0.0.1", "url": updater.RELEASES_URL}  # 已經更新過了
        self.assertIsNone(updater.remembered(s))

    def test_due(self):
        day = updater.CHECK_INTERVAL
        self.assertTrue(updater.due({}, now=10 * day))
        self.assertFalse(updater.due({"last_update_check": 10 * day - 60}, now=10 * day))
        self.assertTrue(updater.due({"last_update_check": 8 * day}, now=10 * day))
        self.assertTrue(updater.due({"last_update_check": 20 * day}, now=10 * day))  # 時鐘被調回去
        self.assertFalse(updater.due({"check_updates": False}, now=10 * day))


class BuildToolTests(unittest.TestCase):
    def test_check_version(self):
        import importlib.util
        from pathlib import Path
        spec = importlib.util.spec_from_file_location(
            "check_version", Path(__file__).resolve().parent.parent / "tools" / "check_version.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.main("v" + __version__), 0)
        self.assertEqual(mod.main("refs/tags/v" + __version__), 0)
        self.assertEqual(mod.main("v0.0.1"), 1)


if __name__ == "__main__":
    unittest.main()
