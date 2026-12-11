"""Kimi：「設定 → 我的訂閱」：方案（Free／Moderato…）、總使用量與重置時間。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(free|免費|免费)$", re.I), lambda m: "免費方案"),
    # Kimi 付費方案以音樂速度命名
    (re.compile(r"^(?:kimi\s+)?(andante|moderato|allegretto|allegro|vivace|presto)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Kimi " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="kimi",
    name="Kimi",
    color="#1F1F1F",
    url="https://kimi.ai/settings/subscription",
    home="https://www.kimi.ai/",
    plans=PLANS,
)
