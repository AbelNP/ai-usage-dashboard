"""Qwen：「設定 → 用量 → Agent 用量」：Qwen Code、Agent 模式、Coder、深入研究共用的每週額度。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    # 側邊欄名字下方的方案標籤：「Free」「Pro」…
    (re.compile(r"^(free|免費|免费)$", re.I), lambda m: "免費方案"),
    (re.compile(r"^(?:qwen\s+)?(pro|plus|max|ultra|team)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Qwen " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="qwen",
    name="Qwen",
    color="#615CED",
    url="https://chat.qwen.ai/settings/usage-billing",
    home="https://chat.qwen.ai/",
    plans=PLANS,
    upgrade_means_free=True,
)
