"""可靈 Kling（快手，kling.ai／klingai.com）：擴充功能先用網頁自己的點數 API（/api/account/point），
讀不到才讀畫面文字。點數制：卡片顯示剩餘靈感值。中國大陸版可在「設定 → 網頁讀取」把網址改成 klingai.kuaishou.com。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import SiteAdapter

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
_NUM_ONLY_RE = re.compile(r"^" + _NUM + r"$")
# 點數視窗：「Remaining Credits 66 = Membership Credits 0 + Top-up Credits 0 + Bonus Credits 66」
_TOTAL_RE = re.compile(r"^(?:remaining (?:inspiration )?credits|剩餘靈感值|剩余灵感值)$", re.I)
_PARTS = (
    (re.compile(r"^(?:membership (?:inspiration )?credits|會員靈感值|会员灵感值)$", re.I), "會員靈感值"),
    (re.compile(r"^(?:top-?up (?:inspiration )?credits|購買靈感值|购买灵感值|充值灵感值)$", re.I), "購買靈感值"),
    (re.compile(r"^(?:bonus (?:inspiration )?credits|贈送靈感值|赠送灵感值|獎勵靈感值|奖励灵感值)$", re.I), "贈送靈感值"),
)
# 左側選單：「Assets」下面那個數字就是剩餘靈感值（再下面是「Plans from $6.99」之類的升級按鈕）
_NAV_RE = re.compile(r"^(?:assets|資產|资产|素材)$", re.I)


def _num_after(lines: list[str], i: int):
    nxt = lines[i + 1] if i + 1 < len(lines) else ""
    m = _NUM_ONLY_RE.match(nxt)
    return m.group(1) if m else None


def _fmt(v: str) -> str:
    n = float(v.replace(",", ""))
    return f"{n:,.0f} 點" if n == int(n) else f"{n:,.2f} 點"


def parse_kling(text: str) -> list[Metric]:
    from ..web_reader import _text_lines
    lines = _text_lines(text)
    for i, line in enumerate(lines):  # 有打開點數視窗：總數＋各類
        if _TOTAL_RE.match(line) and (v := _num_after(lines, i)) is not None:
            out = [Metric("剩餘靈感值", _fmt(v))]
            for rx, label in _PARTS:
                for j, x in enumerate(lines):
                    if rx.match(x) and (p := _num_after(lines, j)) is not None:
                        if float(p.replace(",", "")) > 0:
                            out.append(Metric("　└ " + label, _fmt(p)))
                        break
            return out
    for i, line in enumerate(lines[:80]):  # 只看選單（頁面前段），避免抓到作品的按讚數
        if _NAV_RE.match(line) and (v := _num_after(lines, i)) is not None:
            return [Metric("剩餘靈感值", _fmt(v))]
    return []


ADAPTER = SiteAdapter(
    key="kling",
    name="可靈 Kling",
    color="#00C2A8",
    url="https://kling.ai/app/",
    home="https://kling.ai/app/",
    parse=parse_kling,
)
