"""測試用：真的 Chromium 載入擴充功能前，先把本機配對碼寫進擴充功能資料夾。

測試用的是擴充功能的「複本」，並把它連線的固定埠換成測試專用的 TEST_PORTS：
視窗版開著（占用 47821～47823）時照樣能跑測試，測試也不會連到你平常的程式。
"""
import shutil
import tempfile
from pathlib import Path

from quota_monitor import ext_bridge

# 測試專用的固定埠（正式版是 ext_bridge.APP_PORTS＝47821～47823）
TEST_PORTS = (47931, 47932, 47933)
_PORTS_LINE = "const APP_PORTS = [" + ", ".join(map(str, ext_bridge.APP_PORTS)) + "];"


def paired_extension_dir() -> str:
    src = ext_bridge.bundled_extension_dir()
    d = Path(tempfile.mkdtemp(prefix="aiud-ext-")) / "chrome_extension"
    shutil.copytree(src, d, ignore=shutil.ignore_patterns("pair.json"))
    bg = d / "background.js"
    text = bg.read_text(encoding="utf-8")
    assert _PORTS_LINE in text, "background.js 的 APP_PORTS 寫法變了：要一起改 tests/ext_helper.py"
    bg.write_text(text.replace(_PORTS_LINE, "const APP_PORTS = [" + ", ".join(map(str, TEST_PORTS)) + "];"),
                  encoding="utf-8")
    ext_bridge.write_pair(d)
    return str(d)
