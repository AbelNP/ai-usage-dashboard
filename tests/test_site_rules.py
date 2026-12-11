import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from quota_monitor import site_rules  # noqa: E402


class SiteRulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"APPDATA": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def bundled(self):
        return json.loads(site_rules.bundled_path().read_text(encoding="utf-8"))

    def test_bundled_rules_valid_and_cover_sites(self):
        from quota_monitor.web_reader import DEFAULT_SITES
        data = site_rules.validate(self.bundled())
        self.assertEqual(set(data["sites"]), set(DEFAULT_SITES))
        self.assertIn("bot_text", data["diagnose"])
        self.assertEqual(site_rules.load()["_origin"], "bundled")
        self.assertNotIn("_origin", site_rules.for_extension())

    def test_invalid_rules_rejected(self):
        base = self.bundled()
        bad_regex = dict(base, sites={"claude": {"must": "(unclosed"}})
        too_many = dict(base, sites={"x": {"click_steps": [{"text": "a"}] * 5}})
        bad_flag = dict(base, sites={"x": {"strict": "yes"}})
        future = dict(base, min_app="99.0.0")
        for data in (bad_regex, too_many, bad_flag, future, dict(base, format=2), [1]):
            with self.assertRaises(ValueError):
                site_rules.validate(data)

    def test_override_used_only_when_newer(self):
        base = self.bundled()
        site_rules.install(dict(base, version=base["version"] + 1, updated="2099-01-01"))
        r = site_rules.load()
        self.assertEqual((r["_origin"], r["version"]), ("override", base["version"] + 1))
        self.assertIn("已套用更新", site_rules.summary(r))
        site_rules.install(dict(base))  # 程式更新後內建的一樣新：修補檔不再使用
        self.assertEqual(site_rules.load()["_origin"], "bundled")
        site_rules.reset()
        self.assertFalse(site_rules.override_path().exists())

    def test_check_update(self):
        base = self.bundled()
        newer = dict(base, version=base["version"] + 5)
        ok, msg = site_rules.check_update(fetch=lambda url: json.dumps(newer).encode())
        self.assertTrue(ok, msg)
        self.assertEqual(site_rules.load()["version"], base["version"] + 5)
        ok, msg = site_rules.check_update(fetch=lambda url: json.dumps(newer).encode())
        self.assertFalse(ok)
        self.assertIn("已經是最新", msg)
        ok, msg = site_rules.check_update(fetch=lambda url: b'{"format": 1, "version": 99, "sites": {"a": {"must": "("}}}')
        self.assertFalse(ok)
        self.assertIn("不能用", msg)

        def boom(url):
            raise OSError("offline")
        ok, msg = site_rules.check_update(fetch=boom)
        self.assertFalse(ok)
        self.assertIn("無法下載", msg)
        self.assertTrue(site_rules.UPDATE_URL.startswith("https://raw.githubusercontent.com/"))


if __name__ == "__main__":
    unittest.main()
