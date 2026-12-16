"""Manus 積分：「設定 → 用量與計費」：積分、免費點數、每日刷新積分（免費版每天 16:00 刷新為 300）。"""
from __future__ import annotations

import re

from ..providers.base import Metric
from . import PLAN_SUFFIX, SiteAdapter


# Manus「用量與計費」：標題一行、數字下一行（「積分／1,000」「免費點數／1,000」「每日刷新積分／300」），
# 下面再一行「每天 16:00 刷新為 300」
MANUS_LABELS = (
    (re.compile(r"^(?:積分|积分|credits?)$", re.I), "剩餘積分"),
    (re.compile(r"^(?:每月積分|每月积分|monthly credits?)$", re.I), "每月積分"),
    (re.compile(r"^(?:免費點數|免费点数|免費積分|免费积分|free credits?)$", re.I), "其中免費點數"),
    (re.compile(r"^(?:每日刷新積分|每日刷新积分|daily (?:refresh )?credits?)$", re.I), "每日刷新積分"),
    (re.compile(r"^(?:附加積分|加購積分|额外积分|add-?on credits?|purchased credits?)$", re.I), "加購積分"),
)
# 首頁左下角：「免費計畫／升級／1,247」（方案名稱、升級按鈕、剩餘積分）
MANUS_HOME_PLAN_RE = re.compile(r"^(?:免費計畫|免費方案|免费计划|免费方案|免費|免费|free(?: plan)?|"
                                r"(?:manus\s+)?(?:basic|starter|plus|pro|team|ultra)(?:\s+(?:plan|計畫|方案))?)$", re.I)
MANUS_UPGRADE_RE = re.compile(r"^(?:升級|升级|upgrade)$", re.I)
MANUS_NUM_RE = re.compile(r"^(\d[\d,]*)(?:\s*/\s*(\d[\d,]*))?$")
MANUS_REFRESH_RE = re.compile(r"(?=.*(?:刷新|重設|重置|refresh))(?=.*(?:每天|每日|daily|every day))(?:.*?(\d{1,2}:\d{2}))?", re.I)


def parse_manus(text: str) -> list[Metric]:
    from ..web_reader import _text_lines
    lines = _text_lines(text)
    out: list[Metric] = []
    seen: set[str] = set()
    for i, line in enumerate(lines):
        for label_re, label in MANUS_LABELS:
            if label in seen or not label_re.match(line):
                continue
            # 數字在下一行（中間可能隔一行說明）
            for j in range(i + 1, min(i + 3, len(lines))):
                if nm := MANUS_NUM_RE.match(lines[j]):
                    m = Metric(label, f"{nm.group(1)} 點")
                    if nm.group(2):
                        used = int(nm.group(1).replace(",", ""))
                        total = int(nm.group(2).replace(",", ""))
                        m.value = f"{nm.group(1)} / {nm.group(2)} 點"
                        m.ratio = used / total if total else None
                    if label == "每日刷新積分":
                        for k in range(j + 1, min(j + 3, len(lines))):
                            if (rm := MANUS_REFRESH_RE.match(lines[k])) and len(lines[k]) <= 60:
                                m.hint = lines[k]
                                if rm.group(1):
                                    m.value = f"{nm.group(1)} 點（每天 {rm.group(1)}）"
                                break
                    out.append(m)
                    seen.add(label)
                    break
            break
    if "剩餘積分" not in seen:
        # 沒打開「用量與計費」：改讀首頁左下角方案名稱下面的數字
        for i, line in enumerate(lines):
            if not MANUS_HOME_PLAN_RE.match(line):
                continue
            for nxt in lines[i + 1:i + 3]:
                if MANUS_UPGRADE_RE.match(nxt):
                    continue
                if (nm := MANUS_NUM_RE.match(nxt)) and not nm.group(2):
                    out.insert(0, Metric("剩餘積分", f"{nm.group(1)} 點",
                                         hint="首頁只顯示剩餘積分；每日刷新積分在「用量與計費」裡"))
                    seen.add("剩餘積分")
                break
            if "剩餘積分" in seen:
                break
        return out
    # 「用量與計費」：積分（含免費點數）＋每日刷新積分＝首頁顯示的總數
    by = {m.label: m for m in out}
    credits, daily = by.get("剩餘積分"), by.get("每日刷新積分")
    if credits and daily:
        num = lambda m: int(re.match(r"[\d,]+", m.value).group(0).replace(",", ""))
        total = num(credits) + num(daily)
        credits.label = "　└ 積分"
        if free := by.get("其中免費點數"):
            credits.hint = f"其中免費點數 {free.value}"
            out.remove(free)
        tm = re.search(r"\d{1,2}:\d{2}", daily.hint)
        cm = re.search(r"\d[\d,]*", re.sub(r"\d{1,2}:\d{2}", "", daily.hint))
        if tm and cm:
            cap, left = int(cm.group(0).replace(",", "")), num(daily)
            if cap >= left:
                daily.value = f"剩 {left:,} / {cap:,} 點"
                daily.ratio = (cap - left) / cap if cap else None
                # 進度條一律是「已使用」：說明寫出已用多少，才不會和「剩 …」看起來相反
                daily.hint = f"已用 {cap - left:,} 點；每天 {tm.group(0)} 刷新為 {cap:,}"
        daily.label = "　└ 每日刷新積分"
        out.insert(0, Metric("剩餘積分（合計）", f"{total:,} 點"))
    return out


# 付費方案名稱（整行比對側邊欄、帳戶選單上的方案標籤）
PLANS = [
    (re.compile(r"^(free|free plan|免費|免费|免費計畫|免費方案|免费计划|免费方案)$", re.I), lambda m: "免費方案"),
    (re.compile(r"^(?:manus\s+)?(basic|starter|plus|pro|team|ultra)" + PLAN_SUFFIX + "$", re.I),
     lambda m: "Manus " + m.group(1).title()),
]

ADAPTER = SiteAdapter(
    key="manus",
    name="Manus 積分",
    color="#2B2B2B",
    url="https://manus.im/app#settings/usage",
    home="https://manus.im/app",
    plans=PLANS,
    parse=parse_manus,
)
