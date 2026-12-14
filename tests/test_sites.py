import unittest

from quota_monitor import web_reader
from quota_monitor.sites import ADAPTERS, ORDER


class SitesTest(unittest.TestCase):
    def test_every_adapter_complete(self):
        self.assertEqual(tuple(ADAPTERS), ORDER)
        for key, a in ADAPTERS.items():
            self.assertEqual(a.key, key)
            self.assertTrue(a.name and a.color.startswith("#"), key)
            self.assertTrue(a.url.startswith("https://") and a.home.startswith("https://"), key)
            for pattern, fmt in a.plans:
                self.assertTrue(hasattr(pattern, "search") and callable(fmt), key)

    def test_web_reader_tables_built_from_adapters(self):
        self.assertEqual(list(web_reader.DEFAULT_SITES), list(ORDER))
        self.assertEqual(web_reader.HOME_URLS["claude"], "https://claude.ai/")
        self.assertEqual(web_reader.UPGRADE_MEANS_FREE, {"qwen"})
        self.assertEqual({k for k, a in ADAPTERS.items() if a.parse},
                         {"antigravity", "chatgpt", "claude", "grok", "higgsfield", "notebook", "manus",
                          "github_copilot", "hailuo", "kling", "muse_code"})

    def test_notebook_plan_from_upgrade(self):
        self.assertEqual(web_reader.detect_plan("notebook", "升級至 Google AI Ultra：享有 AI Pro 方案 5 倍用量"),
                         "Google AI Pro")


class CategoryTests(unittest.TestCase):
    def test_every_site_in_one_category(self):
        from quota_monitor.sites import CATEGORIES, ORDER, category_of
        keys = [k for _n, ks in CATEGORIES for k in ks]
        self.assertEqual(sorted(keys), sorted(ORDER))
        self.assertEqual(category_of("jimeng"), "影片／圖片創作")
        self.assertEqual(category_of("kling"), "影片／圖片創作")


if __name__ == "__main__":
    unittest.main()
