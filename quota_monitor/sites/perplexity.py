"""Perplexity：帳戶設定頁。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(?:perplexity\s+)?(max|enterprise\s+pro|pro)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Perplexity " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="perplexity",
    name="Perplexity",
    color="#20808D",
    url="https://www.perplexity.ai/settings/account",
    home="https://www.perplexity.ai/",
    plans=PLANS,
)
