"""Gemini：gemini.google.com/usage：目前用量與每週上限（沒有可直接呼叫的用量 API，讀畫面）。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(?:google\s+)?ai\s+(ultra|pro|plus)" + PLAN_SUFFIX + "$|^(ultra|pro)$|"
                r"^gemini\s+(ultra|pro|advanced)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Gemini " + (m.group(1) or m.group(2) or m.group(3)).title()),
]

ADAPTER = SiteAdapter(
    key="gemini",
    name="Gemini",
    color="#4285F4",
    url="https://gemini.google.com/usage",
    home="https://gemini.google.com/app",
    plans=PLANS,
)
