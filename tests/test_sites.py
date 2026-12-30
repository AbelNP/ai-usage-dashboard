import json
import unittest
from urllib.parse import urlsplit

from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import ext_bridge, links, web_reader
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


class RegistrationTests(unittest.TestCase):
    """新增網站要改好幾個地方（見 CONTRIBUTING.md）：漏掉任何一個，這裡會指出是哪個網站、哪個檔案。"""

    def test_usage_url_allowed_by_manifest(self):
        # 擴充功能和程式都只開 manifest.json 的 host_permissions 列出的網址：沒列到的網站永遠讀不到
        for key, a in ADAPTERS.items():
            self.assertTrue(ext_bridge.url_allowed(a.url),
                            f"{key}：{a.url} 不在 chrome_extension/manifest.json 的 host_permissions")

    def test_site_rules_match_sites(self):
        rules = json.loads((ext_bridge.bundled_extension_dir() / "site_rules.json").read_text(encoding="utf-8"))
        sites = set(rules["sites"])
        for key in ADAPTERS:
            self.assertIn(key, sites, f"{key}：chrome_extension/site_rules.json 的 sites 裡沒有這個網站的規則")
        self.assertEqual(sites - set(ADAPTERS), set(), "site_rules.json 有不存在的網站代號")

    def test_usage_page_menu_has_every_site(self):
        hosts = {urlsplit(url).hostname for _name, _color, items, _desc in links.QUICK_LINKS for _label, url in items}
        for key, a in ADAPTERS.items():
            self.assertIn(urlsplit(a.url).hostname, hosts,
                          f"{key}：links.py 的「🌐 用量頁面」選單沒有 {urlsplit(a.url).hostname} 的連結")


if __name__ == "__main__":
    unittest.main()
