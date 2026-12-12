"""各 AI 網站的 adapter：一個網站一個檔案，網站改版時只要改那一個檔案。

每個 adapter（SiteAdapter）放：
- 名稱、顏色、用量頁網址（url）、「開啟」按鈕用的首頁（home）
- plans：付費方案名稱的比對規則（整行比對）
- parse：這個網站專屬的用量解析（沒有就用 web_reader 的通用擷取）
- detect_plan：網站專屬的方案判斷（例如 Notebook 從「升級至 X」推回目前方案）
- upgrade_means_free：頁面有「升級」按鈕就代表是免費方案（例如 Qwen）

共用的文字解析、日期／倒數解析、點數處理留在 web_reader.py。
擴充功能裡各網站的讀法（RPC、用量 API、點開選單）在 chrome_extension/sites/<網站>.js。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

# 方案名稱後面可以接「方案」「plan」「訂閱」「會員」等字
PLAN_SUFFIX = r"(?:\s*(?:plan|方案|訂閱|订阅|member|會員))?"


@dataclass(frozen=True)
class SiteAdapter:
    key: str
    name: str
    color: str
    url: str
    home: str
    plans: list = field(default_factory=list)       # [(regex, 顯示格式), ...]
    parse: Callable | None = None                    # (text) -> list[Metric]
    detect_plan: Callable | None = None              # (lines) -> str
    upgrade_means_free: bool = False


# 主畫面卡片的預設順序
ORDER = ("claude", "chatgpt", "grok", "gemini", "antigravity", "notebook", "flow",
         "higgsfield", "copilot", "perplexity", "qwen", "kimi", "manus", "cursor", "github_copilot",
         "muse", "muse_code", "jimeng", "dreamina", "kling", "hailuo")


# 用一般的 import（不要用 importlib 依名稱載入）：PyInstaller 打包時才找得到這些檔案。
# 放在最後面：各網站檔案會用到上面的 SiteAdapter、PLAN_SUFFIX。
from . import (antigravity, chatgpt, claude, copilot, cursor, dreamina, flow, gemini, github_copilot,  # noqa: E402
               grok, hailuo, higgsfield, jimeng, kimi, kling, manus, muse, muse_code, notebook, perplexity, qwen)

_MODULES = {m.ADAPTER.key: m for m in (claude, chatgpt, grok, gemini, antigravity, notebook, flow,
                                         higgsfield, copilot, perplexity, qwen, kimi, manus, cursor,
                                         github_copilot, muse, muse_code, jimeng, kling,
                                         dreamina, hailuo)}
assert set(_MODULES) == set(ORDER), "sites/ 的檔案和 ORDER 對不起來"

# 「☑ 選擇項目」和設定裡的分類（依用途）：每個網站只能在一個分類裡
CATEGORIES = (
    ("對話助理", ("claude", "chatgpt", "grok", "gemini", "copilot", "qwen", "kimi")),
    ("搜尋與研究", ("perplexity", "notebook")),
    ("AI 代理", ("manus", "muse")),
    ("程式開發", ("cursor", "github_copilot", "antigravity", "muse_code")),
    ("影片／圖片創作", ("flow", "higgsfield", "jimeng", "dreamina", "kling", "hailuo")),
)
_in_categories = [k for _name, keys in CATEGORIES for k in keys]
assert sorted(_in_categories) == sorted(ORDER), "CATEGORIES 和 ORDER 對不起來（每個網站要剛好出現一次）"


def category_of(key: str) -> str:
    return next((name for name, keys in CATEGORIES if key in keys), "")
ADAPTERS: dict[str, SiteAdapter] = {key: _MODULES[key].ADAPTER for key in ORDER}
