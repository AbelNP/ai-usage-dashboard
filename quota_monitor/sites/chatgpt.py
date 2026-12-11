"""ChatGPT：用量頁：5 小時／每週上限；免費重設由擴充功能呼叫 wham/rate-limit-reset-credits 讀取。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter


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
)
