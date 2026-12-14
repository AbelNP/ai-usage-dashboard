"""Muse Code（dev.meta.ai）：擴充功能先呼叫 dev.meta.ai 自己的 API（/api/portal/teams/{id}/subscription-quota）
讀 5 小時和每週額度，讀不到才讀 dev.meta.ai/usage 的畫面文字。"""
from __future__ import annotations

import re

from . import SiteAdapter

PLANS = [
    (re.compile(r"^muse\s+code(?:\s+(.+?))?$", re.I),
     lambda m: "Muse Code" + (" " + m.group(1).strip() if m.group(1) else "")),
]

_NO_SUB_RE = re.compile(r"^start building with a muse code subscription$", re.I)


def detect_muse_code_plan(lines: list[str]) -> str:
    """沒有訂閱時，用量頁上方是「Start building with a Muse Code subscription」的推銷：顯示「未訂閱」。"""
    return "未訂閱" if any(_NO_SUB_RE.match(x) for x in lines[:200]) else ""


ADAPTER = SiteAdapter(
    key="muse_code",
    name="Muse Code",
    color="#1C2B33",
    url="https://dev.meta.ai/usage",
    home="https://dev.meta.ai/",
    plans=PLANS,
    detect_plan=detect_muse_code_plan,
)
