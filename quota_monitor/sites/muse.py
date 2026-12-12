"""Meta Muse（muse.ai）：擴充功能先用設定視窗的 server action（fetchSubscriptionAction）讀每週額度，
讀不到才讀 muse.ai 設定頁（?settings_tab=general）的畫面文字。和 Muse Code（dev.meta.ai）是不同的服務。"""
from __future__ import annotations

import re

from . import PLAN_SUFFIX, SiteAdapter

PLANS = [
    (re.compile(r"^(?:meta\s+)?muse\s+(free)" + PLAN_SUFFIX + "$", re.I), lambda m: "免費方案（Muse Free）"),
    (re.compile(r"^(?:meta\s+)?muse\s+(power|max(?:imum)?)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Muse " + ("Max" if m.group(1).lower().startswith("max") else "Power")),
]

ADAPTER = SiteAdapter(
    key="muse",
    name="Muse",
    color="#0866FF",
    url="https://muse.ai/?settings_tab=general",
    home="https://muse.ai/",
    plans=PLANS,
)
