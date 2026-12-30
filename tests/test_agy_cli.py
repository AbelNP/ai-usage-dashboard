"""agy usage --json（Antigravity 官方指令）的解析與執行。"""
import json
import os
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _isolate  # noqa: E402,F401（測試一律用暫存的 %APPDATA%）
from quota_monitor import agy_cli, web_reader

SAMPLE = {
    "conversation_id": "", "status": "SUCCESS",
    "response": "Gemini Models\tWeekly Limit Remaining\t96%\t2026-12-15T06:28:14Z\n",
    "command": {"name": "usage", "data": {"description": "Within each group, models share limits.", "groups": [
        {"name": "Gemini Models", "description": "Models within this group: …", "buckets": [
            {"id": "gemini-weekly", "name": "Weekly Limit Remaining", "window": "weekly",
             "description": "You have used some of your weekly limit, it will fully refresh in 4 days, 5 hours.",
             "remaining_fraction": 0.9648850560188293, "reset_time": "2026-12-15T06:28:14Z"},
            {"id": "gemini-5h", "name": "Five Hour Limit Remaining", "window": "5h",
             "description": "You have used some of your 5-hour limit, it will fully refresh in 4 hours, 49 minutes.",
             "remaining_fraction": 0.9899333119392395, "reset_time": "2026-12-11T05:56:16Z"}]},
        {"name": "Claude and GPT models", "description": "Models within this group: …", "buckets": [
            {"id": "3p-weekly", "name": "Weekly Limit Remaining", "window": "weekly",
             "remaining_fraction": 1, "reset_time": "1970-01-01T00:00:00Z"},
            {"id": "3p-5h", "name": "Five Hour Limit Remaining", "window": "5h",
             "remaining_fraction": 0.5, "reset_time": "2026-12-11T03:30:00Z"}]}]}},
}
NOW = datetime(2026, 12, 11, 1, 0, tzinfo=timezone.utc)
URL = "https://antigravity.google.com/"


class AgyParseTests(unittest.TestCase):
    def test_sample(self):
        res = agy_cli.result_from_json(json.dumps(SAMPLE), "Antigravity", URL, now=NOW)
        web_reader.apply_site_parser(res, "antigravity")
        got = {m.label: (m.value, m.hint) for m in res.metrics}
        self.assertEqual(got["Gemini・每週（已使用）"], ("4%", "4 天 5 小時 後完全恢復"))
        self.assertEqual(got["Gemini・5 小時（已使用）"], ("1%", "4 小時 49 分鐘 後完全恢復"))
        self.assertEqual(got["Claude／GPT・每週（已使用）"], ("0%", ""))
        # 沒有說明文字時用 reset_time 算出剩餘時間
        self.assertEqual(got["Claude／GPT・5 小時（已使用）"], ("50%", "2 小時 30 分鐘 後完全恢復"))
        self.assertEqual(res.raw["source"], "agy usage --json")
        self.assertEqual(res.raw["source"], "agy usage --json")  # 來源列會顯示，不另外寫說明
        self.assertFalse(res.errors)

    def test_bad_output(self):
        with self.assertRaises(ValueError):
            agy_cli.result_from_json(json.dumps({"status": "SUCCESS", "command": {}}), "Antigravity", URL)
        with self.assertRaises(ValueError):
            agy_cli.result_from_json(json.dumps({"status": "ERROR"}), "Antigravity", URL)

    def test_missing(self):
        with mock.patch.object(agy_cli, "find_agy", return_value=None):
            with self.assertRaises(FileNotFoundError):
                agy_cli.read_usage("Antigravity", URL)

    @unittest.skipIf(os.name == "nt", "用 shell 腳本模擬 agy")
    def test_run_fake_agy(self):
        with tempfile.TemporaryDirectory() as d:
            data = os.path.join(d, "out.json")
            with open(data, "w", encoding="utf-8") as fh:
                json.dump(SAMPLE, fh)
            exe = os.path.join(d, "agy")
            with open(exe, "w") as fh:
                fh.write(f'#!/bin/sh\n[ "$1 $2" = "usage --json" ] || exit 2\ncat "{data}"\n')
            os.chmod(exe, os.stat(exe).st_mode | stat.S_IEXEC)
            with mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ.get("PATH", "")}):
                res = agy_cli.read_usage("Antigravity", URL)
                self.assertTrue(any(m.value == "4%" for m in res.metrics))
                with open(exe, "w") as fh:
                    fh.write('#!/bin/sh\necho "not logged in" >&2\nexit 1\n')
                with self.assertRaises(RuntimeError) as cm:
                    agy_cli.read_usage("Antigravity", URL)
                self.assertIn("not logged in", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
