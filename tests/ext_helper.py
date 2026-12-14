"""測試用：真的 Chromium 載入擴充功能前，先把本機配對碼寫進擴充功能資料夾。"""
from quota_monitor import ext_bridge


def paired_extension_dir() -> str:
    d = ext_bridge.bundled_extension_dir()
    ext_bridge.write_pair(d)
    return str(d)
