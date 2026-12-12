"""Dreamina（即夢國際版，字節跳動／CapCut，dreamina.capcut.com）：擴充功能先看網頁自己查積分的回應，
再自己呼叫積分 API（commerce-api-sg／commerce.us.capcut.com），都不行才讀畫面文字。
台灣用戶通常用這個國際版；國內版請用「即夢」卡片。"""
from __future__ import annotations

import re

from . import SiteAdapter

PLANS = [
    (re.compile(r"^dreamina\s*(?:會員|会员|vip|member)$", re.I), lambda m: "Dreamina 會員"),
]

ADAPTER = SiteAdapter(
    key="dreamina",
    name="Dreamina",
    color="#00B2FF",
    url="https://dreamina.capcut.com/ai-tool/home",
    home="https://dreamina.capcut.com/ai-tool/home",
    plans=PLANS,
)
