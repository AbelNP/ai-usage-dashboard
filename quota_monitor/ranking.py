"""「現在建議用哪家」排行：依各家網頁額度的剩餘比例與重設時間排序。

原則：
  • 先看「最緊的那個上限」（例如 5 小時上限還很空，但每週上限已用 72%，就以每週為準）。
  • 剩餘越多越前面；快重設、而且還剩不少的，優先用掉（不用就浪費了）。
  • 快用完的排後面，並算出「到重設前每天大約可以用多少」。
  • 免費方案、只顯示點數的網站放在中間，適合簡單工作或打草稿。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from .providers.base import Metric, ProviderResult

RESET_WORDS_RE = re.compile(r"重設|重置|reset|恢復|還有|到期", re.IGNORECASE)
DAYS_RE = re.compile(r"(\d+)\s*(?:天|days?)", re.IGNORECASE)
HOURS_RE = re.compile(r"(\d+)\s*(?:小時|hours?|hrs?)", re.IGNORECASE)
MINS_RE = re.compile(r"(\d+)\s*(?:分鐘|分|minutes?|mins?)", re.IGNORECASE)
ISO_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{2})")
MD_SLASH_RE = re.compile(r"(\d{1,2})/(\d{1,2})(?:\s*[（(][^）)]*[）)])?\s*(\d{1,2}):(\d{2})")
MD_ZH_RE = re.compile(r"(\d{1,2})月(\d{1,2})日\s*(上午|下午|中午|晚上|凌晨)?\s*(\d{1,2}):(\d{2})")
WEEKDAY_RE = re.compile(r"(?:星期|週|周)([一二三四五六日天])\s*(上午|下午|中午|晚上|凌晨)?\s*(\d{1,2}):(\d{2})")
TIME_RE = re.compile(r"(上午|下午|中午|晚上|凌晨)?\s*(\d{1,2}):(\d{2})")
WEEKDAYS = "一二三四五六日"
EXTRA_SPEND_RE = re.compile(r"^(額外用量|超額用量)")


def _hour24(period: Optional[str], hour: int) -> int:
    if period in ("下午", "晚上") and hour < 12:
        return hour + 12
    if period in ("上午", "凌晨") and hour == 12:
        return 0
    return hour


AMPM_RE = re.compile(r"(\d{1,2}:\d{2})\s*([AaPp])\.?\s*[Mm]\b\.?")


def hours_until(text: str, now: Optional[datetime] = None) -> Optional[float]:
    """從「1 天 17 小時 後重設」「12/11（五）01:13」「2027-01-10 10:09」這類文字算出距今幾小時。

    網頁上的日期時間不合理（2/30、25:00、12:99）就回傳 None，不會讓整張卡片或 aiud 出錯。
    """
    # 英文介面的「3:00 PM」：換成「下午 3:00」再算
    text = AMPM_RE.sub(lambda m: ("下午 " if m.group(2) in "Pp" else "上午 ") + m.group(1), text)
    try:
        return _hours_until(text, now or datetime.now())
    except (ValueError, OverflowError):
        return None


def _hours_until(text: str, now: datetime) -> Optional[float]:
    d, h, mi = DAYS_RE.search(text), HOURS_RE.search(text), MINS_RE.search(text)
    if (d or h or mi) and not ISO_RE.search(text) and not re.search(r"\d:\d{2}", text):
        return ((int(d.group(1)) * 24 if d else 0) + (int(h.group(1)) if h else 0)
                + (int(mi.group(1)) / 60 if mi else 0))
    target = None
    if m := ISO_RE.search(text):
        target = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)))
    elif m := MD_ZH_RE.search(text):
        target = _month_day(now, int(m.group(1)), int(m.group(2)), _hour24(m.group(3), int(m.group(4))), int(m.group(5)))
    elif m := MD_SLASH_RE.search(text):
        target = _month_day(now, int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
    elif m := WEEKDAY_RE.search(text):
        wd = WEEKDAYS.index("日" if m.group(1) == "天" else m.group(1))
        base = now.replace(hour=_hour24(m.group(2), int(m.group(3))), minute=int(m.group(4)), second=0, microsecond=0)
        target = base + timedelta(days=(wd - now.weekday()) % 7)
        if target <= now:
            target += timedelta(days=7)
    elif m := TIME_RE.search(text):
        hour, minute = _hour24(m.group(1), int(m.group(2))), int(m.group(3))
        # 只有「24:00」當成隔天 0 點；25:00 這種不合理的時間交給 replace 拋出 ValueError（回傳 None）
        extra = timedelta(days=1) if (hour, minute) == (24, 0) else timedelta()
        target = now.replace(hour=0 if extra else hour, minute=minute, second=0, microsecond=0) + extra
        if target <= now:
            target += timedelta(days=1)
    if target is None:
        return None
    return max(0.0, (target - now).total_seconds() / 3600)


def _month_day(now: datetime, month: int, day: int, hour: int, minute: int) -> Optional[datetime]:
    try:
        if (hour, minute) == (24, 0):  # 「12/11 24:00」＝12/12 0 點
            t = datetime(now.year, month, day) + timedelta(days=1)
        else:
            t = datetime(now.year, month, day, hour, minute)  # 25:00、12:99 → ValueError
    except ValueError:
        return None
    if t < now - timedelta(days=1):  # 12 月看到「1/10」＝明年
        try:
            t = t.replace(year=now.year + 1)
        except ValueError:  # 2/29 跨到平年：日期不存在
            return None
    return t


def _reset_text(m: Metric) -> str:
    return " ".join(x for x in (m.label, m.value, m.hint) if x)


def _find_reset(metrics: list[Metric], i: int, now: datetime,
                read_at: Optional[datetime] = None) -> tuple[str, Optional[float]]:
    """找出第 i 列上限對應的重設時間：自己的說明 → 上一列 → 下一列 → 上兩列。

    read_at：資料是什麼時候讀的。「還有 2 天 15 小時」這種相對時間是從讀取當時算的，所以先用讀取時間算，
    再扣掉資料的年紀；回傳 0 或負數＝讀取之後已經重設過了。
    """
    ref = min(read_at, now) if read_at else now
    age = (now - ref).total_seconds() / 3600

    def until(text: str) -> Optional[float]:
        hrs = hours_until(text, ref)
        return None if hrs is None else hrs - age

    m = metrics[i]
    if m.hint and RESET_WORDS_RE.search(m.hint):
        hrs = until(m.hint)
        if hrs is not None:
            return m.hint, hrs
    for j in (i - 1, i + 1, i - 2):
        if (0 <= j < len(metrics) and metrics[j].ratio is None and metrics[j].label != "方案"
                and not metrics[j].label.startswith(("🔄", "　└"))):
            text = _reset_text(metrics[j])
            if RESET_WORDS_RE.search(text):
                hrs = until(text)
                if hrs is not None:
                    return text, hrs
    return "", None


def _site_name(key: str) -> str:
    from .sites import ADAPTERS  # 避免循環匯入
    a = ADAPTERS.get(key)
    return a.name if a else key


def fmt_hours(hrs: Optional[float]) -> str:
    if hrs is None:
        return "—"
    if hrs < 1:
        return f"{max(1, round(hrs * 60))} 分鐘後"
    if hrs < 24:
        return f"{hrs:.0f} 小時後"
    days, rest = divmod(round(hrs), 24)
    return f"{days} 天 {rest} 小時後" if rest else f"{days} 天後"


@dataclass
class Rank:
    key: str
    name: str
    tier: str            # 推薦／快重設／可以用／省著用／暫停／免費方案／點數制／待更新／併入他家／未讀取
    remaining: Optional[float]  # 0~1；None＝不知道
    basis: str           # 以哪個上限為準
    reset_hours: Optional[float]
    advice: str
    score: float

    @property
    def remaining_text(self) -> str:
        return "—" if self.remaining is None else f"{self.remaining * 100:.0f}%"


def _stale_reason(res: ProviderResult, now: datetime, read_at: Optional[datetime]) -> str:
    """舊資料回傳說明（「3 小時前、這次讀取失敗」），新資料回傳空字串。"""
    from .web_cache import STALE_MINUTES, age_text  # 和卡片的「Stale：太久沒更新」同一個門檻；避免循環匯入

    raw = res.raw if isinstance(res.raw, dict) else {}
    # 這次有去讀、但失敗了，只能顯示上次的快取（單純開程式、aiud recommend 顯示快取不算失敗）
    failed = bool((raw.get("provenance") or {}).get("cached")) and bool(res.errors or raw.get("last_attempt"))
    age_min = (now - read_at).total_seconds() / 60 if read_at else 0.0
    if not failed and age_min < STALE_MINUTES:
        return ""
    when = age_text(read_at, now) if read_at else "上次"
    return when + ("、這次讀取失敗" if failed else "")


def rank_one(key: str, name: str, res: Optional[ProviderResult], now: Optional[datetime] = None) -> Rank:
    now = now or datetime.now()
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)  # 統一成本地時間（read_at 也是），才能相減
    if res is None or (res.errors and not res.metrics):
        return Rank(key, name, "未讀取", None, "", None, "尚未讀取或讀取失敗，按「讀取」後再看。", -1.0)
    if (other := res.raw.get("merged_into")):
        return Rank(key, name, "併入他家", None, "", None,
                    f"用量算在「{_site_name(other)}」裡，看那一家的建議。", -0.5)
    metrics = res.metrics
    # 細項（「　└ Auto 模型」）和付費加購（額外用量、超額用量）不算：要看的是方案本身的額度
    limits = [(i, m) for i, m in enumerate(metrics) if m.ratio is not None and m.label != "方案"
              and not m.label.lstrip().startswith("└") and not EXTRA_SPEND_RE.search(m.label)]
    if limits:
        # ratio 的意思看 higher_is_better：False＝已使用比例；True＝剩餘比例（例如 Higgsfield 的點數池 74%）
        read_at = res.fetched_at.astimezone().replace(tzinfo=None) if res.fetched_at else None
        resets = {i: _find_reset(metrics, i, now, read_at)[1] for i, _m in limits}
        # 讀取之後已經重設過的上限：現在其實是 0%，顯示的百分比是重設前的舊數字
        passed = {i for i, h in resets.items() if h is not None and h <= 0}
        used = lambda i, m: 0.0 if i in passed else (  # noqa: E731
            (1.0 - float(m.ratio)) if m.higher_is_better else float(m.ratio))
        i, worst = max(limits, key=lambda x: used(*x))
        # 四捨五入到 0.01%：1 - 0.9 在電腦裡是 0.0999…，不四捨五入的話「剩 10%」會被當成不到 10%
        remaining = round(max(0.0, 1.0 - used(i, worst)), 4)
        hrs = resets[i]
        if hrs is not None and hrs <= 0:
            hrs = None  # 已經過了的重設時間不顯示成「1 分鐘後」
        basis = worst.label.replace("（已使用）", "").replace("(used)", "").strip() or "總用量"
        score = remaining
        soon = hrs is not None and hrs <= 24
        if remaining < 0.1:
            tier, advice = "暫停", "快用完了，先改用其他家，等重設。"
            score -= 1.0
        elif remaining < 0.3:
            tier, advice = "省著用", "只用在它最擅長的工作。"
            score -= 0.1  # 排在免費方案、點數制後面
        elif remaining < 0.5:
            tier, advice = "可以用", "還有一些額度。"
        else:
            tier, advice = "推薦", "額度充足。"
        if soon and remaining >= 0.1:
            score += 0.3 + (0.1 if tier == "省著用" else 0)  # 快重設時不必再省
            advice = "快重設了，剩下的額度不用會浪費，優先用！"
            tier = "快重設"
        elif hrs is not None and hrs > 24 and remaining < 0.5:
            days = math.ceil(hrs / 24)
            advice += f"到重設前每天約 {remaining * 100 / days:.0f}%（{days} 天）。"
        stale = _stale_reason(res, now, read_at)
        if passed and tier != "暫停":
            # 重設後應該有額度，但那只是推算、沒有真的讀到：不能排在剛讀到的服務前面
            names = "、".join(metrics[j].label.replace("（已使用）", "").replace("(used)", "").strip()
                             for j in sorted(passed))
            tier = "待更新"
            advice = f"讀取之後已經重設過（{names}），現在的額度要重新讀取才知道，按「讀取」更新。"
            score = min(score, 0.25)  # 排在有新資料的服務、免費方案、點數制後面
            if len(passed) == len(limits):
                remaining, basis = None, ""  # 全部都重設過：剩多少不知道，不顯示 100%
        elif passed:
            advice = "（部分上限讀取後已重設，按「讀取」更新。）" + advice
        if stale and tier not in ("暫停", "待更新"):
            # 舊資料（這次讀取失敗只能顯示快取、或太久沒讀）：上次看到的額度現在不一定還在，
            # 不能排在剛讀到的服務前面；數字照樣顯示，但不推薦
            tier = "待更新"
            advice = f"這是{stale}的資料，現在的額度不一定還一樣，按「讀取」更新。（上次：{advice}）"
            score = min(score, 0.25) - 0.05
        elif stale:
            advice = f"這是{stale}的資料。" + advice
        if res.raw.get("plan") == "free":
            score -= 0.15  # 免費方案的模型通常較弱：同樣有額度時，付費方案優先
            advice = "免費方案：" + advice
        resets = res.raw.get("free_resets") or 0
        if resets and tier in ("暫停", "省著用"):
            advice += f"還有 {resets} 次免費重設可用（卡片下方），急用時可以按網頁上的「使用重置」。"
            if tier == "暫停":
                score += 0.5  # 有重設可用：不必完全停用
        return Rank(key, name, tier, remaining, basis, hrs, advice, score)
    if res.raw.get("plan") == "free":
        return Rank(key, name, "免費方案", None, "免費方案", None, "適合簡單工作、打草稿、查資料。", 0.28)
    credit = next((m for m in metrics if m.value.endswith("點") and m.label != "方案"), None)
    if credit:
        reset = next((m for m in metrics if RESET_WORDS_RE.search(m.label)), None)
        hrs = hours_until(_reset_text(reset), now) if reset else None
        return Rank(key, name, "點數制", None, f"{credit.label} {credit.value}", hrs,
                    "依剩餘點數決定，生成圖片／影片時使用。", 0.27)
    return Rank(key, name, "未讀取", None, "", None, "讀不到額度資料。", -1.0)


def rank_all(entries: list[tuple[str, str, Optional[ProviderResult]]],
             now: Optional[datetime] = None) -> list[Rank]:
    """entries：[(key, 名稱, 結果)]。依建議優先順序排序（同分時先重設的在前）。"""
    now = now or datetime.now()
    ranks = [rank_one(k, n, r, now) for k, n, r in entries]
    return sorted(ranks, key=lambda r: (-r.score, r.reset_hours if r.reset_hours is not None else 1e9))
