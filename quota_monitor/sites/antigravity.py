"""Antigravity：網頁版（Remote Control）的「設定 → Models & Usage」；電腦有裝 agy 時改用 agy usage --json（agy_cli.py）。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter


# ---- Antigravity「Models & Usage」：每個模型群組各有每週與 5 小時上限，網頁寫的是「剩餘」
AG_GROUP_RE = re.compile(r"^(.{2,40}?)\s+models?$", re.I)
AG_LIMIT_RE = re.compile(r"^(weekly|five[- ]hour|5[- ]hour)\s+limit\s+remaining\s*(?:(\d{1,3})\s*%)?$", re.I)
AG_REFRESH_RE = re.compile(r"fully refresh in\s+(.+?)\.?$", re.I)
AG_PCT_RE = re.compile(r"^(\d{1,3})\s*%$")
_DURATION = (("days", "天"), ("day", "天"), ("hours", "小時"), ("hour", "小時"),
             ("minutes", "分鐘"), ("minute", "分鐘"), ("mins", "分鐘"), ("min", "分鐘"))


def _zh_duration(text: str) -> str:
    """「5 days, 4 hours」→「5 天 4 小時」"""
    out = text.replace(",", " ").replace(" and ", " ")
    for en, zh in _DURATION:
        out = re.sub(rf"\b{en}\b", zh, out, flags=re.I)
    return re.sub(r"\s+", " ", out).strip()


def parse_antigravity(text: str) -> list[Metric]:
    """把 Antigravity 的剩餘百分比換成「已使用」，標籤帶上模型群組（Gemini、Claude／GPT）。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out: list[Metric] = []
    group, kind, hint = "", "", ""

    def add(pct: str) -> None:
        nonlocal kind, hint
        used = max(0, min(100, 100 - int(pct)))
        name = "每週" if kind.lower().startswith("weekly") else "5 小時"
        label = f"{group}・{name}（已使用）" if group else f"{name}（已使用）"
        out.append(Metric(label, f"{used}%", used / 100, hint=f"{hint} 後完全恢復" if hint else ""))
        kind, hint = "", ""

    for line in lines:
        if lm := AG_LIMIT_RE.match(line):
            kind, hint = lm.group(1), ""
            if lm.group(2):
                add(lm.group(2))
            continue
        if gm := AG_GROUP_RE.match(line):
            if len(line) <= 40 and not AG_LIMIT_RE.match(line):
                group = re.sub(r"\s+and\s+", "／", gm.group(1).strip(), flags=re.I)
                kind, hint = "", ""
            continue
        if kind and (rm := AG_REFRESH_RE.search(line)):
            hint = _zh_duration(rm.group(1))
            continue
        if kind and (pm := AG_PCT_RE.match(line)):
            add(pm.group(1))
    return out


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(?:your plan|目前方案|你的方案|您的方案)\s*[:：]\s*(.{2,30})$", re.I), lambda m: m.group(1).strip()),
]

ADAPTER = SiteAdapter(
    key="antigravity",
    name="Antigravity",
    color="#202124",
    url="https://antigravity.google.com/remote?settingsOpen=true&settingsScreen=Models",
    home="https://antigravity.google.com/",
    plans=PLANS,
    parse=parse_antigravity,
)
