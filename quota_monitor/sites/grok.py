"""Grok 訂閱：grok.com/dashboard：每週額度、各產品細項、加購用量與點數餘額。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import PLAN_SUFFIX, SiteAdapter


# Grok dashboard：「Premium／1%／used／Resets …／Grok Bot 1%／Weekly included usage」，
# 右邊「Additional usage／$0.00／used this month／Resets …／Credit balance／$0.00」
GROK_MONEY_RE = re.compile(r"^\$\s*[\d,]+(?:\.\d+)?$")


def parse_grok(text: str) -> list[Metric]:
    from ..web_reader import STORAGE_RE, _text_lines, extract_metrics
    out = [m for m in extract_metrics(text) if not STORAGE_RE.search(f"{m.label} {m.value}")]
    weekly = re.search(r"weekly included usage|每週.*用量", text, re.I)
    main = next((m for m in out if m.value.endswith("%") and re.search(r"（used）|（已使用）", m.label)), None)
    if main and weekly:
        main.label = "每週額度（已使用）"
    for m in out:
        # 各產品占比（Grok Bot 1%）：只是總用量的細項
        if m is not main and m.value.endswith("%") and not m.slices and main and m.ratio is not None \
                and m.ratio <= (main.ratio or 0) + 1e-9 and not re.search(r"used|已使用", m.label, re.I):
            m.label, m.ratio = "　└ " + m.label, None
    lines = _text_lines(text)
    for i, line in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if GROK_MONEY_RE.match(line) and re.match(r"^used this month$|^本月已使用$", nxt, re.I):
            reset = next((x for x in lines[i + 2:i + 4] if re.match(r"^resets?\b|重設", x, re.I)), "")
            reset = re.sub(r"\s*·.*$", "", reset)
            if dm := re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+(\d{1,2}),\s*(\d{4})", reset):
                mon = "JanFebMarAprMayJunJulAugSepOctNovDec".index(dm.group(1)) // 3 + 1
                reset = f"{dm.group(3)}/{mon}/{int(dm.group(2))} 重設" + ("（UTC）" if "UTC" in reset else "")
            out.append(Metric("加購用量（本月）", line, hint=reset))
        elif re.match(r"^credit balance$|^點數餘額$", line, re.I) and GROK_MONEY_RE.match(nxt):
            out.append(Metric("預付點數餘額", nxt))
    return out


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^supergrok\s+heavy" + PLAN_SUFFIX + "$", re.I), lambda m: "SuperGrok Heavy"),
    (re.compile(r"^supergrok" + PLAN_SUFFIX + "$", re.I), lambda m: "SuperGrok"),
    (re.compile(r"^(?:x\s+)?premium\s*(?:\+|plus)" + PLAN_SUFFIX + "$", re.I), lambda m: "Grok Premium+"),
    (re.compile(r"^(?:x\s+)?premium" + PLAN_SUFFIX + "$", re.I), lambda m: "Grok Premium"),
]

ADAPTER = SiteAdapter(
    key="grok",
    name="Grok 訂閱",
    color="#3A3A3A",
    url="https://grok.com/dashboard",
    home="https://grok.com/",
    plans=PLANS,
    parse=parse_grok,
)
