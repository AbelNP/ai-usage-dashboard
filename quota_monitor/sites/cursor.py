"""Cursor：擴充功能先呼叫 cursor.com 自己的用量 API（/api/usage-summary），讀不到才讀 Dashboard → Usage 的畫面文字。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter

# 付費方案名稱（整行比對）：用量 API 會另外送出「Cursor Pro」這種單獨一行的方案名稱
PLANS = [
    (re.compile(r"^cursor\s+(hobby)$", re.I), lambda m: "免費方案（Hobby）"),
    (re.compile(r"^(?:cursor\s+)?(pro\s*\+|pro plus|ultra|pro|teams?|business|enterprise)(\s*試用)?" + PLAN_SUFFIX + "$",
                re.I),
     lambda m: "Cursor " + re.sub(r"\s*\+$|\s+plus$", "+", m.group(1).strip().title().replace(" ", ""))
     + (" 試用" if m.group(2) else "")),
]

ADAPTER = SiteAdapter(
    key="cursor",
    name="Cursor",
    color="#3C3C3C",
    url="https://cursor.com/dashboard?tab=usage",
    home="https://cursor.com/",
    plans=PLANS,
)
