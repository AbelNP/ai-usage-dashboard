"""Muse Code（dev.meta.ai）：擴充功能先呼叫 dev.meta.ai 自己的 API（/api/portal/teams/{id}/subscription-quota）
讀 5 小時和每週額度，讀不到才讀 dev.meta.ai/usage 的畫面文字。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter

PLANS = [
    (re.compile(r"^muse\s+code(?:\s+(.+?))?$", re.I),
     lambda m: "Muse Code" + (" " + m.group(1).strip() if m.group(1) else "")),
]

# 用量頁（Model API 的花費）：「Date range／Dec 8 – 14, 2026／NT$0（或 $0.00）／Spend」
_MONEY_RE = re.compile(r"^((?:[A-Z]{2,3})?\$|US\$|NT\$|€|£|¥)\s*(\d[\d,]*(?:\.\d+)?)$")
_SPEND_RE = re.compile(r"^(spend|花費|花费|支出)$", re.I)
_RANGE_HEAD_RE = re.compile(r"^(date range|日期範圍|日期范围)$", re.I)


def parse_muse_code(text: str) -> list[Metric]:
    """沒有訂閱額度（API 讀不到）時：讀用量頁的 Model API 花費。"""
    from ..web_reader import _text_lines
    lines = _text_lines(text)
    for i, line in enumerate(lines):
        if _SPEND_RE.match(line) and i and (m := _MONEY_RE.match(lines[i - 1])):
            rng = ""
            for j in range(i - 2, max(-1, i - 5), -1):
                if _RANGE_HEAD_RE.match(lines[j]) and j + 1 < i - 1:
                    rng = lines[j + 1]
                    break
            return [Metric("API 花費", f"{m.group(1)}{m.group(2)}", hint=rng)]
    return []


_NO_SUB_RE = re.compile(r"^start building with a muse code subscription$", re.I)


_QUOTA_WORD_RE = re.compile(r"5[- ]?hour|weekly|quota|5 小時|每週|額度", re.I)


def detect_muse_code_plan(lines: list[str]) -> str:
    """沒有訂閱時顯示「未訂閱」：用量頁上方有「Start building with a Muse Code subscription」的推銷，
    或（推銷按過 Not now 之後）頁面只有 Model API 的花費（Spend），沒有任何訂閱額度。
    有訂閱的帳號平常由擴充功能的訂閱額度 API 讀到，不會走到這裡。"""
    if any(_NO_SUB_RE.match(x) for x in lines[:200]):
        return "未訂閱"
    if any(_SPEND_RE.match(x) for x in lines[:200]) and not any(_QUOTA_WORD_RE.search(x) for x in lines[:400]):
        return "未訂閱"
    return ""


ADAPTER = SiteAdapter(
    key="muse_code",
    name="Muse Code",
    color="#1C2B33",
    url="https://dev.meta.ai/usage",
    home="https://dev.meta.ai/",
    plans=PLANS,
    detect_plan=detect_muse_code_plan,
    parse=parse_muse_code,
)
