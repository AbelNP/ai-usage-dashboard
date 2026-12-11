"""ChatGPT：用量頁：5 小時／每週上限；免費重設由擴充功能呼叫 wham/rate-limit-reset-credits 讀取。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import PLAN_SUFFIX, SiteAdapter

# 「3 小時 27 分鐘 後重設」「Resets in 2 days」：是下一個用量條的重設時間，不是單獨一列
_RESET_IN_RE = re.compile(r"(後重設|後重置|resets? in)", re.I)
# 免費重設卡的名稱（API 清單和畫面都有）：交給 apply_free_resets 整理，這裡不列
_RESET_CARD_RE = re.compile(r"^(完整重置|完整重設|full reset|用量上限重設|usage limit reset)", re.I)


def parse_chatgpt(text: str) -> list[Metric]:
    """一般擷取，再把「X 後重設」併到下一個用量條的說明（頁面順序：名稱、X 後重設、已使用 N%）。"""
    from ..web_reader import STORAGE_RE, extract_metrics
    out: list[Metric] = []
    pending = ""
    for m in extract_metrics(text):
        if STORAGE_RE.search(f"{m.label} {m.value}"):
            continue
        if not m.value and _RESET_IN_RE.search(m.label):
            pending = m.label
            continue
        if not m.value and _RESET_CARD_RE.match(m.label):
            continue
        if m.value.endswith("%") and pending and not m.hint:
            m.hint = pending
        pending = ""
        out.append(m)
    return out


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(?:chatgpt\s+)?(pro|plus|business|team|enterprise|edu|go)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "ChatGPT " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="chatgpt",
    name="ChatGPT",
    color="#10A37F",
    url="https://chatgpt.com/settings/usage?tab=overview",
    home="https://chatgpt.com/",
    plans=PLANS,
    parse=parse_chatgpt,
)
