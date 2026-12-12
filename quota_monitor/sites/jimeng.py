"""即夢（字節跳動，jimeng.jianying.com）：擴充功能先呼叫網頁自己的積分 API（/commerce/v1/benefits/user_credit），
讀不到才讀畫面文字。積分制：卡片顯示剩餘積分（會員／贈送／購買）和最近到期時間。"""
from __future__ import annotations

import re

from . import SiteAdapter

PLANS = [
    (re.compile(r"^(?:即梦|即夢)\s*(?:会员|會員|vip)$", re.I), lambda m: "即夢會員"),
]

ADAPTER = SiteAdapter(
    key="jimeng",
    name="即夢",
    color="#2B5BFF",
    url="https://jimeng.jianying.com/ai-tool/home",
    home="https://jimeng.jianying.com/ai-tool/home",
    plans=PLANS,
)
