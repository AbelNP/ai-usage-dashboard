"""Claude 訂閱：用量在設定視窗（設定 → 使用量），含 Claude Duet 等「由我們為您負擔的使用量」。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter


# Claude 設定 → 使用量：百分比單獨一行（13%）；另有「由我們為您負擔的使用量」的金額額度，
# 例如「Claude Duet 額度／週一上午9:00 重設／已使用 US$0 / US$500」
CLAUDE_MONEY_RE = re.compile(r"^(?:已使用|used)\s*((?:US)?\$\s*[\d,.]+)\s*/\s*((?:US)?\$\s*[\d,.]+)(?:\s*used)?$", re.I)
_RESET_LINE_RE = re.compile(r"(重設|重置|resets?)", re.I)
# 用量列旁邊的裝飾行，會讓名稱認錯（「目前工作階段／2 倍／於 上午9:50 重設／現在：4 小時 13 分（共 5 小時）／15%」）：
# 活動期間的「2 倍」標籤、進度條下的「現在：…（共 5 小時）」「目前：第 3 天（共 7 天）」、活動橫幅的標題
_NOISE_LINE_RE = re.compile(
    r"^(?:\d+(?:\.\d+)?\s*(?:倍|x|×)"
    # 「現在：4 小時 13 分（共 5 小時）」「現在：5 小時中的 14 分鐘」「目前：第 3 天（共 7 天）」「Now: 14 min of 5 hr」
    r"|(?:現在|现在|目前|now|current)\s*[:：]\s*[^%％]{1,40}"
    r"|\d+(?:\.\d+)?\s*(?:倍|x|×)\s*(?:使用量|用量|usage).{0,30})$", re.I)
# 節日活動：「由我們為您負擔的使用量」裡的「歲末使用量／1月3日 結束／可用 2 倍久」
_BONUS_RE = re.compile(r"^(?:可用|可享)?\s*(\d+(?:\.\d+)?)\s*(?:倍久?|x(?:\s*(?:longer|usage))?)$", re.I)
_BONUS_END_RE = re.compile(r"^(?:於\s*)?(.{2,20}?)\s*(?:結束|结束|截止|ends?)$|^ends?\s+(.{2,20})$", re.I)


def parse_claude_bonus(text: str) -> list[Metric]:
    """節日加碼（「歲末使用量 可用 2 倍久，1月3日 結束」）→「🎁 歲末使用量　2 倍用量（1月3日 結束）」。"""
    from ..web_reader import _text_lines
    lines = _text_lines(text)
    out = []
    for i, line in enumerate(lines):
        # 單獨的「2 倍」是用量列旁邊的標籤，不是加碼那一列（加碼寫「可用 2 倍久」）
        if not (m := _BONUS_RE.match(line)) or ("倍" in line and not re.search(r"久|可", line)):
            continue
        name, end = "", ""
        for near in reversed(lines[max(0, i - 3):i]):
            if (e := _BONUS_END_RE.match(near)) and not end:
                end = (e.group(1) or e.group(2)).strip()
            elif 2 <= len(near) <= 30 and not _RESET_LINE_RE.search(near):
                name = near
                break
        if not name:
            continue
        out.append(Metric("🎁 " + name, f"{m.group(1)} 倍用量", hint=f"{end} 結束" if end else "節日加碼"))
    return out


def parse_claude(text: str) -> list[Metric]:
    from ..web_reader import STORAGE_RE, _text_lines, extract_metrics
    bonus = parse_claude_bonus(text)
    text = "\n".join(ln for ln in _text_lines(text) if not _NOISE_LINE_RE.match(ln))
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
    names = {b.label[2:] for b in bonus}
    return [m for m in out if m.label not in names] + bonus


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
