"""Google Flow 點數：點數在右上角頭像的帳戶選單裡；擴充功能先用 RPC（nzlxg）讀，失敗才點開選單。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(?:google\s+)?(?:ai\s+)?(pro|ultra)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Google AI " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="flow",
    name="Google Flow 點數",
    color="#7B61FF",
    url="https://flow.google.com",
    home="https://flow.google.com/",
    plans=PLANS,
)
