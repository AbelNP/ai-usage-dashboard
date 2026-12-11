"""Higgsfield 點數：設定頁的點數；右上角小禮物裡的限時優惠由 web_reader.parse_offers 處理。"""
from __future__ import annotations

import re

from . import SiteAdapter


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(basic|starter|plus|pro|ultimate|ultra|creator|business|team|enterprise)\s*plan$", re.I),
     lambda m: f"Higgsfield {m.group(1).title()} Plan"),
]

ADAPTER = SiteAdapter(
    key="higgsfield",
    name="Higgsfield 點數",
    color="#8DC21F",
    url="https://higgsfield.ai/me/settings",
    home="https://higgsfield.ai/",
    plans=PLANS,
)
