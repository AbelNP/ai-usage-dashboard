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


# 「用量 → 影片積分」分頁（擴充功能讀完 Agent 用量後再點這個分頁補讀，放在 extra_text）：
# 「40 積分」下面「訂閱 0 | 獎勵 40」。網頁可能把數字和「積分」、「訂閱」和數字拆成不同行，所以整段一起比對。
VIDEO_TOTAL_RE = re.compile(r"(?<![\d.,])(\d[\d,]*)\s*(?:積分|积分|credits?)(?!\s*(?:紀錄|記錄|记录|history))", re.I)
VIDEO_PARTS_RE = re.compile(r"(訂閱|订阅|subscription|獎勵|奖励|rewards?|bonus)\s*[:：]?\s*(\d[\d,]*)", re.I)
VIDEO_PART_NAMES = {"订阅": "訂閱", "subscription": "訂閱", "奖励": "獎勵", "rewards": "獎勵", "reward": "獎勵",
                    "bonus": "獎勵"}


def parse_video_credits(text: str):
    """回傳「影片積分」那一列（Metric），讀不到就回傳 None。"""
    from ..providers.base import Metric  # 避免循環匯入

    flat = " ".join(ln.strip() for ln in str(text or "").splitlines() if ln.strip())
    m = VIDEO_TOTAL_RE.search(flat)
    if not m:
        return None
    parts, seen = [], set()
    for name, num in VIDEO_PARTS_RE.findall(flat[m.end():m.end() + 120]):
        name = VIDEO_PART_NAMES.get(name.lower(), name)
        if name not in seen:
            seen.add(name)
            parts.append(f"{name} {num}")
    hint = "、".join(parts)
    return Metric("影片積分", f"{m.group(1)} 點", hint=(hint + "（影片積分分頁）") if hint else "影片積分分頁")
