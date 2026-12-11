"""GitHub Copilot：github.com/settings/copilot 的「Usage」區塊（AI Credits，例如「450 / 1,000 AI credits used」）。

GitHub Copilot 改用 AI Credits 計價後，個人方案（Free／Pro／Pro+／Max）的用量顯示在 Copilot 設定頁；
沒有設定上限時只寫「100 AI credits used」（只有已使用量，沒有總量）。
"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
# 「450 / 1,000 AI credits used」「450 of 1,000 credits used」
_USED_OF_RE = re.compile(_NUM + r"\s*(?:/|of)\s*" + _NUM + r"\s*(?:github\s+)?(?:ai\s+)?credits?\s+used", re.I)
# 「100 AI credits used」
_USED_RE = re.compile(_NUM + r"\s*(?:github\s+)?(?:ai\s+)?credits?\s+used", re.I)
_RESET_RE = re.compile(r"(resets?|renews?)\s+(on\s+)?|重設|重置", re.I)


def _f(s: str) -> float:
    return float(s.replace(",", ""))


def parse_github_copilot(text: str) -> list[Metric]:
    """先找「已使用 / 總量 AI credits」；找不到再用一般擷取（例如百分比）。"""
    from ..web_reader import STORAGE_RE, _text_lines, extract_metrics
    lines = _text_lines(text)
    out: list[Metric] = []
    for i, line in enumerate(lines):
        joined = line if len(line) > 12 else " ".join(lines[i:i + 3])  # 數字和文字可能分在相鄰幾行
        reset = next((x for x in lines[i + 1:i + 4] if _RESET_RE.search(x) and len(x) <= 60), "")
        if m := _USED_OF_RE.search(joined):
            used, total = _f(m.group(1)), _f(m.group(2))
            out.append(Metric("AI Credits（已使用）", f"{m.group(1)} / {m.group(2)}",
                              min(used / total, 1.0) if total else None, hint=reset))
            break
        if m := _USED_RE.search(joined):
            out.append(Metric("AI Credits（已使用）", f"{m.group(1)} 點", hint=reset or "沒有設定上限，只顯示已使用量"))
            break
    shown = {m.hint for m in out}
    others = [m for m in extract_metrics(text) if not STORAGE_RE.search(f"{m.label} {m.value}")
              and not re.search(r"credits?\s+used", f"{m.label} {m.value}", re.I)
              and m.label not in shown]  # 重設時間已經寫在 AI Credits 那一列
    return out + others if out else others


PLANS = [
    (re.compile(r"^(?:github\s+)?copilot\s+(free|student)$", re.I), lambda m: "免費方案（Copilot " + m.group(1).title() + "）"),
    (re.compile(r"^(?:github\s+)?copilot\s+(pro\s*\+|pro\+|pro|max|business|enterprise)$", re.I),
     lambda m: "Copilot " + m.group(1).replace(" ", "").title()),
]

ADAPTER = SiteAdapter(
    key="github_copilot",
    name="GitHub Copilot",
    color="#8957E5",
    url="https://github.com/settings/copilot",
    home="https://github.com/copilot",
    plans=PLANS,
    parse=parse_github_copilot,
)
