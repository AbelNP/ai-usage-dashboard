"""Claude 訂閱：用量在設定視窗（設定 → 使用量），含 Claude Duet 等「由我們為您負擔的使用量」。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter


# Claude 設定 → 使用量：百分比單獨一行（13%）；另有「由我們為您負擔的使用量」的金額額度，
# 例如「Claude Duet 額度／週一上午9:00 重設／已使用 US$0 / US$500」
CLAUDE_MONEY_RE = re.compile(r"^(?:已使用|used)\s*((?:US)?\$\s*[\d,.]+)\s*/\s*((?:US)?\$\s*[\d,.]+)(?:\s*used)?$", re.I)
_RESET_LINE_RE = re.compile(r"(重設|重置|resets?)", re.I)


def parse_claude(text: str) -> list[Metric]:
    from ..web_reader import STORAGE_RE, _text_lines, extract_metrics
    out = [m for m in extract_metrics(text) if not STORAGE_RE.search(f"{m.label} {m.value}")]
    for m in out:
        if m.value.endswith("%") and not m.slices and not re.search(r"已使用|used", m.label, re.I):
            m.label += "（已使用）"
    lines = _text_lines(text)
    for i, line in enumerate(lines):
        if not (mm := CLAUDE_MONEY_RE.match(line)):
            continue
        reset, name = "", ""
        for prev in reversed(lines[max(0, i - 3):i]):
            if _RESET_LINE_RE.search(prev) and len(prev) <= 30 and not reset:
                reset = prev
            elif 2 <= len(prev) <= 40:
                name = prev
                break
        if not name:
            continue
        amount = lambda s: float(re.sub(r"[^\d.]", "", s) or 0)
        used, total = amount(mm.group(1)), amount(mm.group(2))
        drop = {line, reset, name}
        out = [m for m in out if m.label not in drop]
        out.append(Metric(f"{name}（已使用）", f"{mm.group(1)} / {mm.group(2)}",
                          used / total if total else None, hint=reset))
    return out


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    # 「Max plan」「Max 方案 (20x)」「Max 5x」；單獨的「Max」不算
    (re.compile(r"^(?=.*(?:plan|方案|\dx))(?:claude\s+)?max(?:\s*(?:plan|方案))?"
            r"(?:\s*[(（]?\s*(5|20)\s*x\s*[)）]?)?(?:\s*(?:plan|方案))?$", re.I),
     lambda m: "Claude Max" + (f" {m.group(1)}x" if m.group(1) else "")),
    (re.compile(r"^(?:claude\s+)?(pro|team|enterprise)\s*(?:plan|方案)$|^claude\s+(pro|team|enterprise)$",
            re.I),
     lambda m: "Claude " + (m.group(1) or m.group(2)).title()),
    # 設定頁側邊欄名字下方只寫「Pro」「Max」
    (re.compile(r"^(pro|max|team)$", re.I), lambda m: "Claude " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="claude",
    name="Claude 訂閱",
    color="#D97757",
    url="https://claude.ai/new#settings/usage",
    home="https://claude.ai/",
    plans=PLANS,
    parse=parse_claude,
)
