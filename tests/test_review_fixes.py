"""v1.54.0 程式碼審查找到的問題：每一項都有一個重現測試，修好後不會再壞回去。"""
import io
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import cli, config, diagnose, ext_bridge, pipeline, ranking, web_cache, web_reader  # noqa: E402
from quota_monitor.providers.base import Metric, ProviderResult  # noqa: E402


class TempAppData(unittest.TestCase):
    """測試用的 %APPDATA%／%LOCALAPPDATA%：不碰到真正的設定。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._env = mock.patch.dict(os.environ, {"APPDATA": self._tmp.name, "LOCALAPPDATA": self._tmp.name})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()
        config.LOAD_PROBLEM, config.PROTECT = "", False


class ResultDoneRaceTests(unittest.TestCase):
    """最後一個網站的結果還在處理時，「讀完」不能先送出（CLI 會漏掉、App 會誤標失敗）。"""

    def test_done_waits_for_result_in_progress(self):
        order = []
        started = threading.Event()

        def on_result(key, res):
            started.set()
            time.sleep(0.4)  # 模擬解析、寫快取很慢
            order.append("result")

        bridge = ext_bridge.Bridge(opener=lambda u: None, ports=())
        job = ext_bridge.Job("t", {"claude": ("Claude", "https://claude.ai/")}, on_result,
                             lambda msg: order.append("done"), pending={"claude"})
        t = threading.Thread(target=bridge._handle_result, args=(job, {"key": "claude", "text": "本週 12%"}))
        t.start()
        started.wait(2)
        bridge._finish(job, "")
        t.join(2)
        self.assertEqual(order, ["result", "done"])


class RealUsageTests(unittest.TestCase):
    """只讀到「方案／下次重設」這類推算欄位：快取、重讀清單、診斷、燈號都要說「沒讀到」。"""

    def test_derived_only_is_not_ok(self):
        res = ProviderResult("x", metrics=[Metric("方案", "Pro"), Metric("點數重設", "1/15（五）09:00")])
        self.assertTrue(pipeline.needs_reread(res))
        self.assertFalse(web_cache.is_good(res))
        self.assertNotEqual(diagnose.health(res, True), "ok")


class SecretTests(unittest.TestCase):
    def _keyring(self, **kw):
        kr = types.SimpleNamespace(set_password=mock.Mock(), get_password=mock.Mock(return_value=None),
                                   delete_password=mock.Mock())
        for k, v in kw.items():
            setattr(kr, k, v)
        return mock.patch.object(config, "keyring", kr)

    def test_delete_failure_is_reported(self):
        with self._keyring(delete_password=mock.Mock(side_effect=config.KeyringError("拒絕存取"))):
            with self.assertRaises(RuntimeError):
                config.set_secret("deepseek", "api_key", "")

    def test_delete_missing_is_ok(self):
        with self._keyring(delete_password=mock.Mock(side_effect=config.PasswordDeleteError("not found"))):
            config.set_secret("deepseek", "api_key", "")  # 本來就沒有：算成功

    def test_delete_that_leaves_the_key_is_reported(self):
        with self._keyring(delete_password=mock.Mock(side_effect=config.PasswordDeleteError("x")),
                           get_password=mock.Mock(return_value="still-there")):
            with self.assertRaises(RuntimeError):
                config.set_secret("deepseek", "api_key", "")

    def test_unknown_state_is_reported(self):
        with self._keyring(delete_password=mock.Mock(side_effect=config.PasswordDeleteError("x")),
                           get_password=mock.Mock(side_effect=config.KeyringError("後端壞掉"))):
            with self.assertRaises(RuntimeError):
                config.set_secret("deepseek", "api_key", "")


class StaleApiResultTests(unittest.TestCase):
    """停用服務或換了金鑰之後才回來的舊 API 結果，不能更新卡片。"""

    def _app(self):
        from quota_monitor.app import App
        fake = types.SimpleNamespace(lock=threading.Lock(), pending={"deepseek"}, api_gen={"deepseek": 2},
                                     api_inflight={}, api_rerun=set(), after=mock.Mock())
        return fake, (lambda res: App._api_done(fake, "deepseek", res))

    def test_old_generation_is_dropped(self):
        try:
            fake, done = self._app()
        except ImportError:  # 沒有 tkinter 的環境
            self.skipTest("需要 tkinter")
        old = ProviderResult("DeepSeek", raw={"api_gen": 1})
        self.assertFalse(done(old))
        self.assertNotIn("deepseek", fake.pending)  # 舊查詢也要清掉等待標記
        self.assertTrue(done(ProviderResult("DeepSeek", raw={"api_gen": 2})))

    def test_rerun_after_settings_change(self):
        try:
            fake, done = self._app()
        except ImportError:
            self.skipTest("需要 tkinter")
        fake.api_rerun.add("deepseek")
        self.assertFalse(done(ProviderResult("DeepSeek", raw={"api_gen": 2})))
        fake.after.assert_called_once()


class ConfigLoadTests(TempAppData):
    def test_corrupt_file_is_backed_up_not_overwritten(self):
        p = config.config_path()
        p.write_text('{"refresh_minutes": 5, "web": {', encoding="utf-8")
        before = p.read_bytes()
        s = config.load_settings()
        self.assertTrue(s["help_shown"])  # 不會被當成第一次使用（自動存檔）
        self.assertIn("損壞", config.LOAD_PROBLEM)
        backups = list(p.parent.glob("config.json.corrupt-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before)

    def test_unreadable_file_is_protected(self):
        p = config.config_path()
        p.write_text('{"refresh_minutes": 5}', encoding="utf-8")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError("locked")), \
             mock.patch.object(config.time, "sleep"):
            s = config.load_settings()
        self.assertTrue(config.PROTECT)
        config.save_settings(s)  # 自動儲存：跳過
        self.assertEqual(json.loads(p.read_text(encoding="utf-8")), {"refresh_minutes": 5})
        config.save_settings(s, force=True)  # 使用者按了儲存：寫回
        self.assertFalse(config.PROTECT)
        self.assertIn("web", json.loads(p.read_text(encoding="utf-8")))

    def test_missing_file_is_first_run(self):
        s = config.load_settings()
        self.assertFalse(s["help_shown"])
        self.assertEqual(config.LOAD_PROBLEM, "")

    def test_bad_entries_and_bool_schema(self):
        config.config_path().write_text(json.dumps({"schema": True, "web": {"sites": {"claude": None, "grok": "x"}}}),
                                        encoding="utf-8")
        s = config.load_settings()
        self.assertNotIn("claude", s["web"]["sites"])
        self.assertNotIn("grok", s["web"]["sites"])
        self.assertEqual(config.LOAD_PROBLEM, "")


class CliApiExitTests(TempAppData):
    def _run(self, enabled, fetch):
        settings = config.load_settings()
        for k in settings["providers"]:
            settings["providers"][k]["enabled"] = k in enabled
        fakes = {k: types.SimpleNamespace(fetch=fetch.get(k, lambda s, x: ProviderResult(k))) for k in cli.PROVIDERS}
        args = types.SimpleNamespace(providers=list(fakes)[:2], json=True)
        with mock.patch.dict(cli.PROVIDERS, fakes), mock.patch.object(config, "get_secrets", return_value={}):
            return cli.cmd_api(args, settings, io.StringIO())

    def test_disabled_does_not_hide_failure(self):
        a, b = list(cli.PROVIDERS)[:2]
        fail = {a: lambda s, x: ProviderResult(a, errors=["HTTP 500"])}
        ok = {a: lambda s, x: ProviderResult(a, metrics=[Metric("餘額", "$1")])}
        self.assertEqual(self._run({a}, fail), cli.EXIT_ERROR)  # 啟用的失敗、另一個停用
        self.assertEqual(self._run({a}, ok), cli.EXIT_OK)
        self.assertEqual(self._run(set(), ok), cli.EXIT_ERROR)  # 全部停用：沒有查詢


class ClaudeWeekBoundaryTests(unittest.TestCase):
    def test_next_metric_is_not_swallowed(self):
        from quota_monitor.sites.claude import parse_claude_week
        rows, _, _ = parse_claude_week("本週\n17%\nClaude Code\n8%\n額外用量\n62%")
        self.assertEqual([r.label for r in rows], ["　└ Claude Code"])


class BadTimeTests(unittest.TestCase):
    def test_impossible_times_are_none(self):
        now = datetime(2026, 12, 30, 10, 0)
        self.assertIsNone(ranking.hours_until("於 25:00 重設", now))
        self.assertIsNone(ranking.hours_until("12/11 25:00", now))
        self.assertEqual(ranking.hours_until("於 24:00 重設", now), 14.0)

    def test_aware_now(self):
        res = ProviderResult("x", metrics=[Metric("本週（已使用）", "40%", 0.4)])
        res.fetched_at = datetime.now(timezone.utc)
        ranking.rank_one("claude", "Claude", res, datetime.now().astimezone())  # 不會 TypeError


if __name__ == "__main__":
    unittest.main()


class ReadOnlyConfigDirTests(unittest.TestCase):
    def test_rules_and_settings_load_without_creating_folder(self):
        from quota_monitor import site_rules
        with tempfile.TemporaryDirectory() as d:
            blocker = Path(d) / "not-a-folder"
            blocker.write_text("x", encoding="utf-8")  # %APPDATA% 指到一個檔案：資料夾建不起來
            with mock.patch.dict(os.environ, {"APPDATA": str(blocker)}):
                self.assertEqual(site_rules.load()["_origin"], "bundled")
                self.assertIn("web", config.load_settings())
                self.assertEqual(web_cache._read_all(), {})


class BrokenCacheEntryTests(TempAppData):
    def test_one_bad_site_does_not_break_others(self):
        now = datetime.now().astimezone().isoformat()
        good = {"provider": "Claude", "fetched_at": now, "metrics": [{"label": "本週（已使用）", "value": "17%", "ratio": 0.17}]}
        bad = {"provider": "Grok", "fetched_at": now, "metrics": [{"label": "x", "value": "y", "deadline_hours": "2"}]}
        bad2 = {"provider": "Qwen", "fetched_at": now, "metrics": [{"label": "x", "value": "y", "slices": [["a"]]}]}
        web_cache._path().write_text(json.dumps({"claude": good, "grok": bad, "qwen": bad2, "kling": [1]}),
                                     encoding="utf-8")
        self.assertEqual(web_cache.cached_result("claude").metrics[0].value, "17%")
        for k in ("grok", "qwen", "kling"):
            self.assertIsNone(web_cache.cached_result(k))
