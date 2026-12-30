"""每個測試檔一開頭就匯入：%APPDATA%、%LOCALAPPDATA% 指到暫存資料夾。

測試不會讀到這台電腦上真正的設定、網站規則修補檔或快取（結果才能重現），也不會寫進去。
"""
import atexit
import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="aiud-test-appdata-")
os.environ["APPDATA"] = _TMP
os.environ["LOCALAPPDATA"] = _TMP
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
