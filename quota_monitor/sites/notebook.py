"""Gemini Notebook：用量在「⚙ 設定 → 用量」的視窗裡；擴充功能先用 RPC（EylDcb）讀，失敗才自動點開。要讀其他 Google 帳號可在設定改成 ?authuser=1。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter


def parse_notebook(text: str) -> list[Metric]:
    """一般擷取，但把「Gemini Notebook 目前 AI 用量」縮短成「目前 AI 用量」。"""
    from ..web_reader import extract_metrics
    out = extract_metrics(text)
    for m in out:
        m.label = re.sub(r"^Gemini Notebook\s*", "", m.label)
    return out


# 只能從「升級至 X」推回目前方案的網站：升級目標 → 目前方案
UPGRADE_TARGET_RE = re.compile(r"(?:升級至|升级至|升級到|upgrade to)\s*(?:google\s*)?ai\s*(plus|pro|ultra)", re.I)
PLAN_BELOW = {"plus": "免費方案", "pro": "Google AI Plus", "ultra": "Google AI Pro"}


def detect_plan(lines: list[str]) -> str:
    """「升級至 AI Ultra：享有 AI Pro 方案 5 倍…」＝目前是 AI Pro；「升級至 AI Plus」＝目前是免費方案。"""
    for line in lines:
        if m := UPGRADE_TARGET_RE.search(line):
            return PLAN_BELOW[m.group(1).lower()]
    return ""


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = []

ADAPTER = SiteAdapter(
    key="notebook",
    name="Gemini Notebook",
    color="#3D5AFE",
    url="https://notebook.google.com/",
    home="https://notebook.google.com/",
    plans=PLANS,
    parse=parse_notebook,
    detect_plan=detect_plan,
)
