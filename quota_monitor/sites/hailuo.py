"""海螺 Hailuo（MiniMax，hailuoai.video）：目前找不到公開整理的點數 API，讀網頁畫面上的點數（credits）。
網頁改版或點數在別頁時，可在「設定 → 網頁讀取」改網址。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import PLAN_SUFFIX, SiteAdapter

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_WORD = r"(?:credits?|點數|点数|积分|積分)"
_NUM_WORD_RE = re.compile(r"^" + _NUM + r"\s*" + _WORD + r"(?:\s+(?:left|remaining|剩餘|剩余))?$", re.I)  # 1,250 Credits
_WORD_NUM_RE = re.compile(r"^" + _WORD + r"\s*[:：]?\s*" + _NUM + r"$", re.I)                              # Credits: 1,250
_WORD_ONLY_RE = re.compile(r"^(?:剩餘|剩余|remaining\s+|total\s+)?" + _WORD + r"$", re.I)  # 積分詳情：「剩餘積分」下一行是數字
# 左側選單的升級按鈕：「0」下一行是「升級」（數字就是剩餘積分）
_UPGRADE_RE = re.compile(r"^(?:升級|升级|upgrade)$", re.I)
_NUM_ONLY_RE = re.compile(r"^" + _NUM + r"$")
_RENEW_RE = re.compile(r"(renews?|resets?|refresh(?:es)?|expires?)\b|重設|重置|刷新|到期|续费|續訂", re.I)


def parse_hailuo(text: str) -> list[Metric]:
    """找剩餘點數：「1,250 Credits」「Credits: 1,250」、「剩餘積分」和數字分在上下兩行，
    或左側選單升級按鈕上的數字（「0」下一行是「升級」）。"""
    from ..web_reader import _text_lines
    lines = _text_lines(text)
    value = ""
    for i, line in enumerate(lines):
        if m := (_NUM_WORD_RE.match(line) or _WORD_NUM_RE.match(line)):
            value = m.group(1)
        elif _WORD_ONLY_RE.match(line):
            near = [x for x in (lines[i + 1:i + 2] + lines[max(0, i - 1):i]) if _NUM_ONLY_RE.match(x)]
            value = _NUM_ONLY_RE.match(near[0]).group(1) if near else ""
        elif (i < 80 and _NUM_ONLY_RE.match(line) and i + 1 < len(lines)
              and _UPGRADE_RE.match(lines[i + 1])):
            value = _NUM_ONLY_RE.match(line).group(1)
        if value:
            renew = next((x for x in lines[i + 1:i + 5] if _RENEW_RE.search(x) and len(x) <= 60), "")
            return [Metric("剩餘點數", f"{value} 點", hint=renew)]
    return []

PLANS = [
    (re.compile(r"^(?:hailuo\s+)?(standard|pro|master|max|unlimited)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Hailuo " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="hailuo",
    name="海螺 Hailuo",
    color="#FF6A3D",
    url="https://hailuoai.video/",
    home="https://hailuoai.video/",
    plans=PLANS,
    parse=parse_hailuo,
)
