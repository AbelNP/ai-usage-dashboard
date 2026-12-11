"""Copilot 點數：Microsoft 帳戶的服務與訂閱頁。"""
from __future__ import annotations

import re

from . import SiteAdapter


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^copilot\s+pro$", re.I), lambda m: "Copilot Pro"),
    (re.compile(r"^microsoft\s*365\s+(personal|family|basic|premium|個人版|家用版|基本版)$", re.I),
     lambda m: "Microsoft 365 " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="copilot",
    name="Copilot 點數",
    color="#0078D4",
    url="https://account.microsoft.com/services",
    home="https://copilot.cloud.microsoft/",
    plans=PLANS,
)
