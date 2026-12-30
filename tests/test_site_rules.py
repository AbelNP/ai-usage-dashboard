import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import site_rules  # noqa: E402


def _variants(base: dict) -> list[tuple[str, dict]]:
    """拿內建規則改出各種對的、錯的版本：程式（Python）和擴充功能（JavaScript）的檢查結果要一樣。"""
    import copy

    def edit(fn):
        d = copy.deepcopy(base)
        fn(d)
        return d

    claude = lambda d: d["sites"].setdefault("claude", {})  # noqa: E731
    return [
        ("內建規則", base),
        ("click_steps: null", edit(lambda d: claude(d).update(click_steps=None))),
        ("hover: null", edit(lambda d: claude(d).update(hover=None))),
        ("must: null", edit(lambda d: claude(d).update(must=None))),
        ("login_url: null", edit(lambda d: d.update(login_url=None))),
        ("沒有步驟", edit(lambda d: claude(d).update(click_steps=[]))),
        ("5 個步驟", edit(lambda d: claude(d).update(click_steps=[{"text": "a"}] * 5))),
        ("步驟沒有 label/text", edit(lambda d: claude(d).update(click_steps=[{"icon": "x"}]))),
        ("步驟不是物件", edit(lambda d: claude(d).update(click_steps=["a"]))),
        ("壞掉的正規表示式", edit(lambda d: claude(d).update(must="("))),
        ("Python 專用的命名群組", edit(lambda d: claude(d).update(must="(?P<n>a)"))),
        ("Python 專用的行內旗標", edit(lambda d: claude(d).update(must="(?i)usage"))),
        ("Python 專用的 \\Z", edit(lambda d: claude(d).update(must="usage\\Z"))),
        ("JS 專用的命名群組", edit(lambda d: claude(d).update(must="(?<n>a)"))),
        ("太長", edit(lambda d: claude(d).update(must="a" * 601))),
        ("開關不是 true/false", edit(lambda d: claude(d).update(strict="yes"))),
        ("version 是小數", edit(lambda d: d.update(version=1.5))),
        ("version 是負數", edit(lambda d: d.update(version=-1))),
        ("hover 少了 wait", edit(lambda d: claude(d).update(hover={"label": "x"}))),
        ("hover 正確", edit(lambda d: claude(d).update(hover={"label": "x", "wait": "y"}))),
        ("tab 正確", edit(lambda d: claude(d).update(tab={"text": "^影片積分$", "wait": "積分"}))),
        ("tab 少了 wait", edit(lambda d: claude(d).update(tab={"text": "x"}))),
        ("tab 不是物件", edit(lambda d: claude(d).update(tab="x"))),
        ("tab 壞掉的正規表示式", edit(lambda d: claude(d).update(tab={"text": "(", "wait": "y"}))),
        ("tab: null", edit(lambda d: claude(d).update(tab=None))),
        ("sites 是陣列", edit(lambda d: d.update(sites=[]))),
    ]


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

    @unittest.skipUnless(__import__("shutil").which("node"), "沒有 node")
    def test_python_and_extension_agree(self):
        """同一份規則，程式和擴充功能要同樣接受或同樣拒絕（以前 click_steps: null 程式收、擴充功能整份拒絕）。"""
        import subprocess

        cases = _variants(self.bundled())
        js = (site_rules.bundled_path().parent / "lib" / "rules.js").read_text(encoding="utf-8")
        script = js + "\nconst cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" \
                      "process.stdout.write(JSON.stringify(cases.map((c) => rulesProblem(c))));"
        out = subprocess.run(["node", "-e", script], input=json.dumps([c for _n, c in cases]),
                             capture_output=True, text=True, timeout=30, check=True).stdout
        js_problems = json.loads(out)
        for (name, data), js_problem in zip(cases, js_problems):
            try:
                site_rules.validate(data)
                py_ok = True
            except ValueError:
                py_ok = False
            self.assertEqual(py_ok, js_problem == "", f"{name}：Python {'收' if py_ok else '拒'}、JS「{js_problem}」")
        self.assertEqual(js_problems[0], "")  # 內建規則兩邊都收


if __name__ == "__main__":
    unittest.main()
