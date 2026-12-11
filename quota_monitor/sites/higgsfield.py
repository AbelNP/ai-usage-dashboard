"""Higgsfield 點數：設定頁的點數；右上角小禮物裡的限時優惠由 web_reader.parse_offers 處理。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter

# 「74% of maximum credit pool」：剩餘點數佔點數池的比例（是剩餘，不是已使用）。
# 百分比和說明可能在同一行，也可能分成上下兩行（前後都可能）
POOL_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:of\s+)?(?:maximum\s+|max\s+)?credit pool"
                     r"|credit pool\s*[:：]?\s*(\d{1,3}(?:\.\d+)?)\s*%"
                     r"|(?:點數池|积分池)\D{0,6}?(\d{1,3}(?:\.\d+)?)\s*%", re.I)


def parse_higgsfield(text: str) -> list[Metric]:
    from ..web_reader import STORAGE_RE, extract_metrics
    out = [m for m in extract_metrics(text) if not STORAGE_RE.search(f"{m.label} {m.value}")]
    pm = POOL_RE.search(re.sub(r"\s+", " ", text))
    if not pm:
        return out
    pct = next(g for g in pm.groups() if g)
    keep = []
    for m in out:
        if m.value.replace(" ", "") == pct + "%" or (m.label and re.search(r"credit pool", m.label, re.I)
                                                    and m.value.endswith("%")):
            continue  # 原本被當成「已使用」的那一列
        keep.append(m)
    keep.append(Metric(POOL_LABEL, pct + "%", float(pct) / 100, higher_is_better=True))
    return keep


POOL_LABEL = "點數池（剩餘）"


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
    parse=parse_higgsfield,
)
