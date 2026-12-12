"""可靈 Kling（快手，klingai.com）：擴充功能先呼叫網頁自己的點數 API（/api/account/point），
讀不到才讀畫面文字。點數制：卡片顯示剩餘靈感值。中國大陸版可在「設定 → 網頁讀取」把網址改成 klingai.kuaishou.com。"""
from __future__ import annotations

from . import SiteAdapter

ADAPTER = SiteAdapter(
    key="kling",
    name="可靈 Kling",
    color="#00C2A8",
    url="https://app.klingai.com/global/",
    home="https://app.klingai.com/global/",
)
