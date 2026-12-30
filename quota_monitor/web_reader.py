"""網頁額度讀取。

做法：
  • 用 Playwright 啟動電腦上已安裝的 Google Chrome（或 Edge），
    使用本程式專用的瀏覽器設定檔（與你平常的瀏覽器分開）。
    Chrome 136 起不允許自動化控制預設設定檔，因此無法直接沿用平常 Chrome 的登入狀態。
  • 第一次使用時，按「登入」打開瀏覽器視窗，由你自己登入各網站；程式不會看到或儲存密碼。
  • 按「讀取」時，程式打開各家的用量頁面，讀取「頁面上看得到的文字」，
    挑出含有百分比、剩餘、重置時間等字樣的行顯示出來。

限制：
  • 各網站的服務條款大多禁止自動化存取，使用風險由使用者自行承擔。
  • 網站改版、機器人驗證（例如 Cloudflare）都可能讓讀取失敗；失敗時請改用右上角「🌐 用量頁面」手動查看。
"""
from __future__ import annotations

import calendar
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from .providers.base import Metric, ProviderResult
from .sites import ADAPTERS

# 各網站的設定與專屬解析都在 sites/ 底下（一個網站一個檔案）；這裡只留共用的文字、日期、點數處理
DEFAULT_SITES = {k: {"name": a.name, "color": a.color, "url": a.url} for k, a in ADAPTERS.items()}
# 卡片「開啟」按鈕：用平常的瀏覽器打開各服務的首頁（聊天頁），不是用量頁
HOME_URLS = {k: a.home for k, a in ADAPTERS.items()}

KEYWORDS = (
    "usage", "used", "remaining", "left", "reset", "limit", "credit", "quota", "weekly", "session",
    "messages", "queries", "searches", "allowance",
    "用量", "使用", "剩餘", "剩余", "剩下", "重置", "重設", "額度", "點數", "上限", "每週", "次數", "可用",
)
REMAINING_WORDS = ("remaining", "left", "available", "剩餘", "剩余", "剩下", "可用")
# 剩餘百分比一律換算成「已使用」，讓每張卡片的意思一致
USED_WORD = {"remaining": "used", "left": "used", "available": "used",
             "剩餘": "已使用", "剩余": "已使用", "剩下": "已使用", "可用": "已使用"}
REMAINING_WORD_RE = re.compile("|".join(REMAINING_WORDS), re.IGNORECASE)
LOGIN_URL_HINTS = ("login", "signin", "sign-in", "sign_in", "/auth", "oauth",
                   "accounts.google.", "login.live.com", "login.microsoftonline")
LOGIN_TEXT_HINTS = ("log in", "sign in", "sign up", "登入", "登录", "註冊", "continue with google")
PERCENT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
# 「1,250 credits」「Credits: 1,250」「點數 1,250」這類數量
CREDIT_WORDS = r"(?:credits?|點數|积分|積分)"
# 只有「740 left」「剩餘 740」這種一行，標籤要往上找（例如「Credits」）
LEFT_RE = re.compile(r"^(?:(\d[\d,]*(?:\.\d+)?)\s*(?:left|remaining)|(?:剩餘|剩余|剩下)\s*(\d[\d,]*(?:\.\d+)?))$",
                     re.IGNORECASE)
CREDIT_RE = re.compile(rf"(\d[\d,]*(?:\.\d+)?)\s*{CREDIT_WORDS}|{CREDIT_WORDS}\s*[:：]?\s*(\d[\d,]*(?:\.\d+)?)",
                       re.IGNORECASE)
MAX_METRICS = 14


def profile_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "AIQuotaMonitor" / "browser-profile"


def clear_profile() -> None:
    shutil.rmtree(profile_dir(), ignore_errors=True)


@dataclass
class BrowserOptions:
    channel: Optional[str] = "chrome"      # "chrome"、"msedge"，或 None 搭配 executable_path
    executable_path: Optional[str] = None  # 測試用
    headless: bool = False


# ---------------------------------------------------------------- 文字解析

def _has_keyword(line: str) -> bool:
    low = line.lower()
    return any(k in low for k in KEYWORDS)


HEADING_WORDS = ("limit", "usage", "session", "weekly", "daily", "monthly", "hour",
                 "上限", "用量", "額度", "時段", "每週", "每日", "每月", "小時")
RESET_WORDS = ("reset", "重設", "重置", "後恢復")


GENERIC_LABELS = {"used", "left", "remaining", "available", "usage", "已使用", "使用", "已用",
                  "剩餘", "剩余", "剩下", "可用", "用量"}


def _is_generic(label: str) -> bool:
    """「used」「已使用」這種只說明數字意思、沒有名稱的標籤。"""
    return label.strip(" :：-–—·|()（）").lower() in GENERIC_LABELS


def _is_heading(line: str) -> bool:
    """小標題：長度適中、不是數值或重置時間那一行。
    可以含數字（例如「5 小時用量上限」），但要含有像標題的字。"""
    if not 2 <= len(line) <= 60 or "%" in line or _is_prose(line) or _is_generic(line) or _is_upsell(line):
        return False
    low = line.lower()
    if any(w in low for w in RESET_WORDS):
        return False
    if not any(ch.isdigit() for ch in line):
        return True
    return any(w in low for w in HEADING_WORDS)


UPSELL_WORDS = ("upgrade", "subscribe", "get more", "save up to", "buy ", "purchase", "discount",
                "升級", "訂閱", "即享", "購買", "最高省", "省下", "優惠", "折扣", "折")
PROMO_PCT_RE = re.compile(r"\d\s*%\s*off\b|\boff\s*\d+\s*%", re.IGNORECASE)


def _is_upsell(line: str) -> bool:
    """推銷升級方案的文字（例如「訂閱 AI Ultra 即享 5 倍用量」），不是你的額度。"""
    low = line.lower()
    return any(w in low for w in UPSELL_WORDS) or bool(PROMO_PCT_RE.search(line))


def _is_prose(line: str) -> bool:
    """說明文字（句子），不是數值。"""
    return len(line) > 25 and any(p in line for p in ("，", "。", ", ", ". "))


def _nearest_heading(lines: list[str], i: int, lookback: int = 4) -> str:
    """往上找最近的小標題。"""
    for j in range(i - 1, max(-1, i - 1 - lookback), -1):
        if _is_heading(lines[j]):
            return lines[j]
    return ""


# 「到期時間：12月13日 上午6:08 [GMT+8]」：接在前一行（例如一次重置）後面當作數值
EXPIRY_RE = re.compile(r"^(?:到期時間|到期日(?:期|為)?|有效期限(?:至|到)?|有效期至|使用期限(?:至)?|"
                       r"expires?(?: on| at)?|expiring(?: on)?|valid (?:until|through)|use (?:it )?by)"
                       r"\s*[:：]?\s*(.+)$", re.IGNORECASE)
# 「12月11日 上午6:00 前有效」「請在 12月11日前使用」
EXPIRY_BEFORE_RE = re.compile(r"^(?:請在|需在|須在)?\s*(.+?\d.*?)\s*(?:前有效|前使用|之前有效|之前使用)$")
# Claude 的寫法：「於 12月11日 上午6:00 [GMT+8] 到期」，名稱在上一行（例如「完整重設」）
EXPIRY_SUFFIX_RE = re.compile(r"^(?:於|在)?\s*(.+?)\s*(?:到期|過期)$")
# 「可用 2」「Available 2」：可用的次數（例如用量上限重設）
# Google Flow 帳戶選單：「1,050 點 Google Flow 點數」「1,050 Google Flow credits」
POOL_CREDIT_RE = re.compile(r"^(\d[\d,]*)\s*(?:點|个|個)?\s*(?:google\s+)?flow\s*(?:ai\s*)?(?:點數|积分|credits?)$",
                            re.IGNORECASE)
RESET_AT_RE = re.compile(r"^(?:重設時間|重置時間|resets?(?: on| at)?)\s*[:：]\s*(.+)$", re.IGNORECASE)
AVAILABLE_RE = re.compile(r"^(?:可用|available)\s*[:：]?\s*(\d+)$", re.IGNORECASE)


def _reset_section(lines: list[str], i: int, lookback: int = 4) -> str:
    """往上找「用量上限重設」這類標題（含重設／重置字樣、沒有數字）。"""
    for j in range(i - 1, max(-1, i - 1 - lookback), -1):
        cand = lines[j]
        if (2 <= len(cand) <= 30 and not any(ch.isdigit() for ch in cand)
                and any(w in cand.lower() for w in RESET_WORDS)):
            return cand
    return ""


def _short_time(text: str) -> str:
    """「12月13日 上午6:08 [GMT+8]」→「12/13 06:08」，讓卡片放得下。認不得的格式就原樣（去掉時區）。"""
    text = re.sub(r"\s*[\[(（]\s*(?:GMT|UTC)[^\])）]*[\])）]", "", text).strip()
    m = re.match(r"^(\d{1,2})月(\d{1,2})日\s*(上午|下午|凌晨|中午|晚上)?\s*(\d{1,2}):(\d{2})$", text)
    if not m:
        return text
    hour = int(m.group(4))
    if m.group(3) in ("下午", "晚上") and hour < 12:
        hour += 12
    elif m.group(3) in ("上午", "凌晨") and hour == 12:
        hour = 0
    return f"{int(m.group(1))}/{int(m.group(2))} {hour:02d}:{m.group(5)}"


# 只有圖示、沒有文字的行（例如說明圖示「ⓘ」）：讀取時忽略
ICON_ONLY_RE = re.compile(r"^[\sⓘℹ️ⓘ?？⋮…•·›>＞▾▸▼▲⌄⌃✓✔✕✖×]+$")
# 圖示字型（Material Icons）的圖示名稱：畫面上是圖示，讀成文字卻變成「info」「help」這種字，不是標題
ICON_WORD_RE = re.compile(r"^(?:info|info_outline|help|help_outline|expand_more|expand_less|chevron_right|"
                          r"chevron_left|arrow_drop_down|arrow_forward|more_vert|more_horiz|open_in_new|close|"
                          r"check|check_circle|error|warning|refresh|settings)$")


def _text_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ICON_ONLY_RE.match(ln.strip()) and not ICON_WORD_RE.match(ln.strip())]


# 「重設時間：下午12:32」「7 天 0 小時後重置」「Resets Dec 17, 2026」：只有重設時間、沒有數值的一列
RESET_TIME_RE = re.compile(r"\d{1,2}:\d{2}|\d+\s*月\s*\d+|\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d+\s*(?:天|小時|分鐘)|"
                           r"\b\d+\s*(?:days?|hours?|hrs?|minutes?|mins?)\b|"
                           r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d", re.IGNORECASE)


def _is_reset_row(m: Metric) -> bool:
    label = m.label
    return (not m.value and m.ratio is None and not m.slices and not label.startswith(("🔄", "　└"))
            and any(w in label.lower() for w in RESET_WORDS) and bool(RESET_TIME_RE.search(label))
            and not re.search(r"完整|免費|免费|full|free", label, re.IGNORECASE))


def attach_reset_rows(metrics: list[Metric]) -> list[Metric]:
    """把只有重設時間的一列，併到它說明的那個上限，顯示在那一列下面（不再單獨一列、後面空白）。

    先給上一個還沒有重設時間的百分比；上一個已經有了（或前面沒有）就給下一個。找不到就維持原樣。
    """
    out = list(metrics)
    i = 0
    while i < len(out):
        m = out[i]
        if not _is_reset_row(m):
            i += 1
            continue
        text = m.label.strip(" :：")
        prev = next((j for j in range(i - 1, -1, -1) if out[j].ratio is not None), None)
        nxt = next((j for j in range(i + 1, len(out)) if out[j].ratio is not None or _is_reset_row(out[j])), None)
        if nxt is not None and out[nxt].ratio is None:
            nxt = None  # 下一個又是重設時間：這一列不屬於後面那個上限
        target = prev if prev is not None and not out[prev].hint else (
            nxt if nxt is not None and not out[nxt].hint else None)
        if target is None:
            i += 1
            continue
        out[target].hint = text
        del out[i]
    return out


def extract_metrics(text: str) -> list[Metric]:
    """從頁面文字挑出和額度有關的行。只保留含數字的行，避免抓到純標題。"""
    lines = _text_lines(text)
    out: list[Metric] = []
    seen: set[tuple[str, str]] = set()
    used_headings: set[str] = set()
    skip: set[int] = set()
    for i, line in enumerate(lines):
        if i in skip or len(line) > 160 or not any(ch.isdigit() for ch in line):
            continue
        if pc := POOL_CREDIT_RE.match(line):
            out.append(Metric("剩餘點數", f"{pc.group(1)} 點"))
            if i + 1 < len(lines) and (rm := RESET_AT_RE.match(lines[i + 1])):
                out.append(Metric("點數重設", _short_time(rm.group(1))))
                skip.add(i + 1)
            continue
        if EXPIRY_RE.match(line):
            continue  # 已經併進上一行
        if (em := EXPIRY_SUFFIX_RE.match(line)) and len(line) <= 50:
            prev = lines[i - 1] if i > 0 else ""
            label = prev if prev and len(prev) <= 30 and not any(ch.isdigit() for ch in prev) else "重設"
            m = Metric(label, _short_time(em.group(1)) + " 到期")
            if (m.label, m.value) not in seen:
                seen.add((m.label, m.value))
                out.append(m)
            continue
        pct = PERCENT_RE.search(line)
        if _is_upsell(line):
            continue  # 「購買使用量額度，最高省 30%」「70% OFF」這類推銷不是你的額度
        if not pct and (not _has_keyword(line) or _is_prose(line)):
            continue
        if pct:
            value = f"{pct.group(1)}%"
            label = PERCENT_RE.sub("", line).strip(" :：-–—·|()（）<>＜＞≤≥~約")
            if not label and i + 1 < len(lines) and _is_generic(lines[i + 1]):
                label = lines[i + 1]
            elif not label and i > 0 and _is_generic(lines[i - 1]):
                # 「剩餘」和「100%」在網頁上是兩個元素、分成兩行（Qwen）：上一行就是說明，
                # 不然 100% 會被當成「已使用」
                label = lines[i - 1]
            # 標籤太籠統（例如「45% used」只剩「used」）或沒有標籤，往上找最近的小標題組合起來；
            # 「Grok Bot 42%」這種本身就是名稱的，不加小標題
            if len(label) < 2 or _is_generic(label):
                heading = _nearest_heading(lines, i)
                if heading:
                    used_headings.add(heading)
                    label = f"{heading}（{label}）" if len(label) >= 2 else heading
                elif _is_generic(label):
                    label = f"總用量（{label}）"
            if len(label) < 2 and i + 1 < len(lines):
                label = lines[i + 1]
            ratio = min(max(float(pct.group(1)) / 100.0, 0.0), 1.0)
            if REMAINING_WORD_RE.search(label):
                used = round(100.0 - float(pct.group(1)), 1)
                value = f"{used:g}%"
                ratio = min(max(used / 100.0, 0.0), 1.0)
                label = REMAINING_WORD_RE.sub(lambda x: USED_WORD[x.group(0).lower()], label)
            m = Metric(label or "（未命名）", value, ratio)
        elif am := AVAILABLE_RE.match(line):
            section = _reset_section(lines, i)
            m = Metric(f"{section}（可用次數）" if section else "可用次數", f"{am.group(1)} 次")
        elif lm := LEFT_RE.match(line):
            heading = _nearest_heading(lines, i)
            if heading:
                used_headings.add(heading)
            m = Metric(f"{heading or '剩餘'}（剩餘）", lm.group(1) or lm.group(2))
        elif (cm := CREDIT_RE.search(line)) and len(line) <= 60:
            value = (cm.group(1) or cm.group(2)) + " 點"
            label = CREDIT_RE.sub(lambda x: re.sub(r"[\d,.\s:：]", "", x.group(0)), line).strip(" :：-–—·|()（）")
            if len(label) < 6 or re.fullmatch(CREDIT_WORDS, label, re.IGNORECASE):
                heading = _nearest_heading(lines, i)
                if heading:
                    used_headings.add(heading)
                    label = f"{heading}（{label}）" if label and label.lower() not in heading.lower() else heading
            m = Metric(label or "點數", value)
        else:
            value = ""
            nxt = EXPIRY_RE.match(lines[i + 1]) if i + 1 < len(lines) else None
            label = line
            if nxt:
                value = _short_time(nxt.group(1)) + " 到期"
                # 旁邊有到期時間，標籤要精簡才放得下一行：「完整重置（每週 + 5 小時）」→「完整重置(每週+5小時)」
                label = re.sub(r"\s+", "", line).replace("（", "(").replace("）", ")")
            elif not any(w in line.lower() for w in RESET_WORDS) or _is_prose(line):
                continue  # 「使用 Microsoft 365 網頁版」這種沒有數值、也不是重設時間的字，不是額度
            m = Metric(label, value)
        key = (m.label, m.value)
        if key in seen:
            continue
        seen.add(key)
        out.append(m)
        if len(out) >= MAX_METRICS:
            break
    # 已經併進百分比標籤的小標題，不必再單獨列一行
    out = [m for m in out if m.value or m.label not in used_headings]
    return attach_reset_rows(group_breakdowns(out))


def _pct(m: Metric) -> Optional[float]:
    if m.ratio is None or not m.value.endswith("%"):
        return None
    try:
        return float(m.value[:-1])
    except ValueError:
        return None


def group_breakdowns(metrics: list[Metric], tol: float = 2.0) -> list[Metric]:
    """把「用量分配」合併成一個甜甜圈圖：
      • 總數＋各項（例如 Grok：72% used = Grok Bot 42% + Build 12% + Imagine 11% + Chat 7%）
      • 至少三項加起來是 100%（例如 Claude：Claude Code 30% + 對話 1% + Cowork 69%）
    各自獨立的上限（例如目前工作階段 51%、本週 24%）維持進度條。
    中間夾著的「Resets Dec 11」這種沒有數值的行不影響判斷，會放在圖的前面。"""
    out: list[Metric] = []
    i = 0
    n = len(metrics)
    while i < n:
        if _pct(metrics[i]) is None:
            out.append(metrics[i])
            i += 1
            continue
        # 一段：百分比，中間可以夾沒有數值的行；結尾一定是百分比
        j, last = i, i
        while j < n and (_pct(metrics[j]) is not None or metrics[j].value == ""):
            if _pct(metrics[j]) is not None:
                last = j
            j += 1
        run = metrics[i:last + 1]
        pidx = [x for x, m in enumerate(run) if _pct(m) is not None]
        vals = [_pct(run[x]) for x in pidx]
        grouped: Optional[list[Metric]] = None
        for k in range(len(pidx) - 2):  # 總數在前，後面至少兩項加起來等於它
            parts = vals[k + 1:]
            if vals[k] > 0 and abs(sum(parts) - vals[k]) <= tol:
                total = run[pidx[k]]
                donut = Metric(total.label, total.value, total.ratio,
                               slices=[(run[x].label, _pct(run[x])) for x in pidx[k + 1:]])
                grouped = (run[:pidx[k]] + [m for m in run[pidx[k] + 1:] if _pct(m) is None] + [donut])
                break
        if grouped is None:
            for k in range(len(pidx) - 2):  # 至少三項加起來是 100%
                if abs(sum(vals[k:]) - 100) <= tol:
                    donut = Metric("用量分配", "", None,
                                   slices=[(run[x].label, _pct(run[x])) for x in pidx[k:]])
                    grouped = (run[:pidx[k]] + [m for m in run[pidx[k]:] if _pct(m) is None] + [donut])
                    break
        out.extend(grouped if grouped is not None else run)
        i = last + 1
    return out


# 免費方案的字樣。只比對「整行」或很短的行，避免把價目表、「2 Free Generations」這類文字誤認。
FREE_PLAN_RE = re.compile(
    r"^(?:目前方案[:：]?\s*)?(?:免費方案|免費版|免费方案|免费版|免費|免费|free|free plan|free tier|"
    r"current plan[:：]?\s*free|you(?:'re| are) on the free plan)"
    r"(?:\s*[·•|・]\s*(?:升級|升级|upgrade))?$",
    re.IGNORECASE)
# 推銷「免費試用」付費方案，表示目前沒有訂閱（例如 Microsoft 帳戶的「您的首月為免費／免費試用」）
TRIAL_OFFER_RE = re.compile(
    r"^(?:免費試用|开始免费试用|開始免費試用|免费试用|您的首月為免費|首月免費|try (?:it )?(?:for )?free|"
    r"start (?:your )?free trial|try free for (?:1|one) month)$", re.IGNORECASE)
# 雲端儲存空間（OneDrive 等）不是 AI 額度
STORAGE_RE = re.compile(r"儲存空間|存储空间|storage|onedrive|outlook|\d\s*[GMT]B\b", re.IGNORECASE)
UPGRADE_LINE_RE = re.compile(r"^(?:升級|升级|upgrade|upgrade plan|升級方案)$", re.IGNORECASE)


def has_trial_offer(text: str) -> bool:
    """頁面在推銷付費方案的免費試用（單獨一行的「免費試用」等），表示目前沒有付費訂閱。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return any(TRIAL_OFFER_RE.match(line) for line in lines[:400])


def detect_free_plan(text: str) -> bool:
    """頁面上有沒有顯示「免費方案」。單獨一行的「Free」只有在旁邊有「升級」時才算。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if any(TRIAL_OFFER_RE.match(line) for line in lines[:400]):
        return True
    for i, line in enumerate(lines[:400]):
        if len(line) > 40 or not FREE_PLAN_RE.match(line):
            continue
        if line.lower() in ("free", "免費", "免费"):
            near = lines[max(0, i - 2): i + 3]
            if not any(UPGRADE_LINE_RE.match(x) for x in near):
                continue
        return True
    return False


# 付費方案名稱。只比對「整行」很短的文字（側邊欄、帳戶選單上的方案標籤），
# 並略過推銷文字與價目表（旁邊有價格的方案名稱），避免把「升級到 Pro」誤認成目前方案。
CURRENT_PLAN_RE = re.compile(r"^(?:你的方案|您的方案|目前方案|目前的方案|your plan|current plan|my plan)[:：]?$", re.I)
PRICE_RE = re.compile(r"(?:US\$|NT\$|\$|€|£|¥)\s*\d|/\s*(?:month|mo|月|年|year)\b|每月\s*\$|per month", re.I)


def detect_plan(key: str, text: str) -> str:
    """從頁面文字找出目前的付費方案名稱（例如「ChatGPT Plus」）；找不到傳回空字串。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:600]
    adapter = ADAPTERS.get(key)
    if adapter and adapter.detect_plan and (plan := adapter.detect_plan(lines)):
        return plan  # 網站專屬的判斷（例如 Notebook 從「升級至 AI Ultra」推回目前方案）
    for pattern, fmt in (ADAPTERS[key].plans if key in ADAPTERS else []):
        for i, line in enumerate(lines):
            if len(line) > 30 or _is_upsell(line):
                continue
            m = pattern.match(line)
            if not m:
                continue
            near = lines[max(0, i - 2): i + 3]
            mine = any(CURRENT_PLAN_RE.match(x) for x in lines[max(0, i - 2): i])
            if not mine and any(PRICE_RE.search(x) for x in near):
                continue  # 價目表裡的方案名稱（旁邊有價格）；「你的方案」底下的價格是自己的訂閱費，不算
            return fmt(m)
    return ""


# ---- 擴充功能用「網站自己的用量 API」讀到的資料（chrome_extension/lib/readers.js 的 apiBlock）----
# 一行一筆、欄位用「｜」分開，格式固定，不用猜畫面文字：
#   百分比｜名稱｜已使用 %｜重設時間（ISO）
#   金額｜名稱｜已使用｜上限（可空白）｜幣別｜重設時間
#   數量｜名稱｜已使用｜上限（可空白）｜單位｜重設時間
#   餘額｜名稱｜數值｜單位
API_BLOCK_BEGIN, API_BLOCK_END = "【用量 API】", "【/用量 API】"
CURRENCY = {"USD": "US$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "TWD": "NT$"}


def api_block_lines(text: str) -> Optional[list[str]]:
    """文字裡有用量 API 區塊就回傳區塊內的各行，沒有就回傳 None。"""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if API_BLOCK_BEGIN not in lines:
        return None
    start = lines.index(API_BLOCK_BEGIN) + 1
    end = lines.index(API_BLOCK_END, start) if API_BLOCK_END in lines[start:] else len(lines)
    return lines[start:end]


def api_time(value: str, now: Optional[datetime] = None) -> str:
    """ISO 時間 → 本機時間「12/13（六）06:08」；看不懂就回傳空字串。"""
    value = (value or "").strip()
    if not value:
        return ""
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if t.tzinfo is not None:
        t = t.astimezone().replace(tzinfo=None)
    return f"{t.month}/{t.day}（{WEEKDAYS[t.weekday()]}）{t:%H:%M}"


def _num(value: str) -> Optional[float]:
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


def _fmt_num(x: float) -> str:
    return f"{x:,.0f}" if abs(x - round(x)) < 1e-9 else f"{x:,.2f}"


def _money(x: float, currency: str) -> str:
    cur = (currency or "USD").upper()
    sym = CURRENCY.get(cur)
    n = f"{x:,.0f}" if abs(x - round(x)) < 1e-9 else f"{x:,.2f}"  # 整數不寫小數：US$50
    return f"{sym}{n}" if sym else f"{n} {cur}"


def _used_label(name: str) -> str:
    """「5 小時工作階段」→「5 小時工作階段（已使用）」；名稱已經有括號就併進去：「每週（Sonnet，已使用）」。"""
    if name.endswith("）") and "（" in name:
        return name[:-1] + "，已使用）"
    return f"{name}（已使用）"


def parse_api_block(text: str) -> Optional[list[Metric]]:
    """把用量 API 區塊轉成卡片的各列；沒有區塊就回傳 None（照一般方式讀畫面）。"""
    lines = api_block_lines(text)
    if lines is None:
        return None
    out: list[Metric] = []
    for line in lines:
        f = [x.strip(" \t") for x in line.split("｜")]  # 名稱開頭的全形空白（「　└」縮排）要留著
        kind, name = f[0], (f[1] if len(f) > 1 else "")
        if not name:
            continue
        if kind == "百分比" and len(f) >= 3 and (pct := _num(f[2])) is not None:
            reset = api_time(f[3]) if len(f) > 3 else ""
            # API 可能給很長的小數（例如 0.683248）：最多留一位小數
            shown = f"{round(pct, 1):g}"
            out.append(Metric(_used_label(name), f"{shown}%", min(max(pct / 100, 0.0), 1.0),
                              hint=f"{reset} 重設" if reset else ""))
        elif kind in ("金額", "數量") and len(f) >= 3 and (used := _num(f[2])) is not None:
            limit = _num(f[3]) if len(f) > 3 and f[3] else None
            unit = f[4] if len(f) > 4 else ""
            reset = api_time(f[5]) if len(f) > 5 else ""
            if kind == "金額":
                value = _money(used, unit) + (f" / {_money(limit, unit)}" if limit else "")
            else:
                value = _fmt_num(used) + (f" / {_fmt_num(limit)}" if limit else "") + (f" {unit}" if unit else "")
            ratio = min(max(used / limit, 0.0), 1.0) if limit else None
            out.append(Metric(_used_label(name), value, ratio, hint=f"{reset} 重設" if reset else ""))
        elif kind == "餘額" and len(f) >= 3:
            v = _num(f[2])
            unit = f[3] if len(f) > 3 else ""
            value = (_fmt_num(v) if v is not None else f[2]) + (f" {unit}" if unit else "")
            out.append(Metric(name, value))
    # 和上一列同一個重設時間（例如整個計費週期一起重設）：只寫在第一列，版面才不會重複
    last = ""
    for m in out:
        if m.hint and m.hint == last:
            m.hint = ""
        elif m.hint:
            last = m.hint
    return out


def apply_site_parser(res: ProviderResult, key: str) -> bool:
    """有專用解析（sites/<網站>.py 的 parse）而且讀到東西：取代通用擷取的結果，回傳 True。"""
    if api_block_lines(res.raw.get("page_text", "")) is not None and res.metrics:
        return True  # 用量 API 的資料：result_from_text 已經照固定格式解析好了
    parser = ADAPTERS[key].parse if key in ADAPTERS else None
    if not parser or (res.errors and not res.metrics):
        return False
    metrics = parser(res.raw.get("page_text", ""))
    if not metrics:
        return False
    if metrics:
        keep = [m for m in res.metrics if m.label == "方案"]
        res.metrics = keep + metrics
        # 專用解析讀到東西了：拿掉「沒有顯示額度資訊」這類提示
        res.notes = [n for n in res.notes if "沒有顯示可讀取的額度資訊" not in n and "找不到額度相關的文字" not in n]
    return True


# Higgsfield 右上角小禮物（滑鼠停留才出現）的優惠清單
OFFERS_HEAD_RE = re.compile(r"^(special offers|特別優惠|特别优惠|限時優惠)$", re.I)
OFFERS_OTHER_RE = re.compile(r"^(other|others|其他)$", re.I)
OFFER_BUTTON_RE = re.compile(r"^(get|try|connect|claim|join|open|use|redeem|activate|start|"
                             r"領取|試用|試試|連結|加入|開啟|使用|兌換)$", re.I)
OFFER_DAYS_RE = re.compile(r"\s*(\d+)\s*(days?|hours?|天|小時)(?:\s*(?:left|剩餘))?\s*$", re.I)


def parse_offers(text: str) -> list[Metric]:
    """把「Special offers」選單整理成卡片列：🎁 名稱（剩幾天）＋說明。按鈕文字（Get／Try）不顯示。"""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    start = next((i for i, x in enumerate(lines) if OFFERS_HEAD_RE.match(x)), None)
    if start is None:
        return []
    out: list[Metric] = []
    icon, item = "🎁", []
    for line in lines[start + 1:]:
        if OFFERS_OTHER_RE.match(line):
            icon, item = "🔗", []
            continue
        if OFFER_BUTTON_RE.match(line):
            if item:
                title, rest = item[0], item[1:]
                left = ""
                if m := OFFER_DAYS_RE.search(title):  # 「Higgsfield Isekai 3 days」
                    title, left = title[:m.start()].strip(), m.group(0).strip()
                elif rest and OFFER_DAYS_RE.fullmatch(rest[0]):
                    left, rest = rest[0], rest[1:]
                deadline = None
                if left:
                    n, unit = OFFER_DAYS_RE.fullmatch(" " + left).group(1, 2)
                    is_day = unit.lower().startswith("day") or unit == "天"
                    left = f"剩 {n} " + ("天" if is_day else "小時")
                    deadline = int(n) * (24 if is_day else 1)
                out.append(Metric(f"{icon} {title}", left, hint="、".join(rest)[:120], deadline_hours=deadline))
            item = []
            if len(out) >= 12:
                break
            continue
        item.append(line)
        if len(item) > 4:  # 太久沒遇到按鈕：選單已經結束
            break
    return out


# Claude 設定頁最上面的提醒：「請注意。照目前的速度，您的額度星期六上午就會用完，撐不到星期一重設。」
PACE_RE = re.compile(r"(照目前的速度|按照目前的速度|按目前的速度|依目前的速度|以目前的速度|"
                     r"at (?:your|this|the) current (?:pace|rate)|at this rate)", re.I)
PACE_PREFIX_RE = re.compile(r"^(?:請注意|注意|heads up|note)\s*[。.:：,，!！]\s*", re.I)


def _host(url: str) -> str:
    from urllib.parse import urlparse
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def redirected_to_site(key: str, final_url: str) -> Optional[str]:
    """用量頁被轉到「另一個」有卡片的網站（例如 A 網站的用量頁轉到 grok.com）：回傳那個網站的代號，否則 None。

    只比對其他網站自己的網域；轉到登入頁（accounts.google.com 等）或同一家的其他網址都不算。
    """
    final = _host(final_url)
    own = _host(ADAPTERS[key].url) if key in ADAPTERS else ""
    if not final or not own or final == own or final.endswith("." + own) or own.endswith("." + final):
        return None
    for other, a in ADAPTERS.items():
        if other == key:
            continue
        hosts = {_host(a.url), _host(a.home)} - {""}
        if any(final == h or final.endswith("." + h) for h in hosts):
            return other
    return None


def apply_redirect(res: ProviderResult, key: str) -> None:
    """用量頁被轉到另一家：畫面上的數字是那一家的，不能當成這張卡片的用量（例如用量算在 Grok 帳號裡）。"""
    if res.errors or API_BLOCK_BEGIN in str(res.raw.get("page_text", "")):
        return  # 網站自己的用量 API 讀到的數字是對的
    other = redirected_to_site(key, str(res.raw.get("final_url", "")))
    if not other:
        return
    me, them = ADAPTERS[key].name, ADAPTERS[other].name
    res.raw["merged_into"] = other
    res.metrics = [Metric("用量", f"見「{them}」卡片",
                          hint=f"{me} 的用量頁被轉到 {_host(str(res.raw.get('final_url', '')))}，"
                               f"用量算在 {them} 的帳號裡，不重複顯示。")]
    res.notes = [f"{me} 的用量頁被轉到 {them}：頁面上的數字是 {them} 的（和 {them} 卡片相同），所以這裡不顯示，"
                 f"也不列入「建議用哪家」。按「詳細」可看讀到的頁面。"]


def apply_page_extras(res: ProviderResult, key: str) -> None:
    """用量 API 沒有、設定頁上才有的資料（Claude）；Qwen 的「影片積分」分頁。

    Claude：Duet 的金額與重設時間、「照目前的速度…」提醒、完整重設。

    擴充功能用 API 讀到之後，另外把設定頁的文字放在 extra_text；沒有就什麼都不做（只顯示 API 的資料）。
    """
    extra = res.raw.get("extra_text", "")
    if key == "qwen" and extra and not (res.errors and not res.metrics):
        # Qwen「影片積分」分頁：Agent 用量之外另一種額度，補在卡片最後面
        from .sites.qwen import parse_video_credits  # 避免循環匯入
        video = parse_video_credits(extra)
        if video is not None:
            res.metrics = [m for m in res.metrics if m.label != video.label] + [video]
        return
    if key != "claude" or not extra or (res.errors and not res.metrics):
        return
    if api_block_lines(res.raw.get("page_text", "")) is None:
        return  # 這次是讀畫面：整頁已經解析過了
    from .sites.claude import parse_claude  # 避免循環匯入
    # 金額額度（例如「Claude Duet 額度／週一上午9:00 重設／已使用 US$9.88 / US$500」）：
    # 取代 API 只有百分比的那一列，名稱一樣才取代；Duet 沒有對應的列時補在後面
    for m in (x for x in parse_claude(extra) if "$" in x.value):
        base = m.label.replace("（已使用）", "")
        idx = next((i for i, x in enumerate(res.metrics) if x.label.startswith(base)), None)
        if idx is not None:
            res.metrics[idx] = m
        elif "duet" in base.lower():
            res.metrics.append(m)
    for line in _text_lines(extra):
        if PACE_RE.search(line) and len(line) <= 160:
            res.notes.insert(0, "⚠ " + PACE_PREFIX_RE.sub("", line))
            break
    # 「本週」展開的細項（Claude Code／對話／Cowork）和「最高 2 倍」標籤：接在 API 的每週（所有模型）那一列
    from .sites.claude import parse_claude_week  # 避免循環匯入
    rows, peak, _ = parse_claude_week(extra)
    week = next((i for i, m in enumerate(res.metrics) if m.label.startswith(("每週（所有模型", "本週"))), None)
    if week is not None and (rows or peak):
        w = res.metrics[week]
        if peak and peak not in (w.hint or ""):
            w.hint = f"{w.hint}；{peak}" if w.hint else peak
        have = {m.label for m in res.metrics}
        api_names = {m.label.split("（")[1].split("，")[0].rstrip("）") for m in res.metrics
                     if m.label.startswith("每週（") and "（" in m.label}
        # API 已經有自己一列的（例如「每週（Cowork）」）不再重複
        add = [r for r in rows if r.label not in have and r.label[3:] not in api_names]
        res.metrics[week + 1:week + 1] = add
    # 節日加碼（「歲末使用量 可用 2 倍久」）也只在設定頁上
    from .sites.claude import parse_claude_bonus  # 避免循環匯入
    have = {m.label for m in res.metrics}
    res.metrics.extend(b for b in parse_claude_bonus(extra) if b.label not in have)
    # 「完整重設（免費重設）」也只在設定頁上：接到 page_text 後面，讓 apply_free_resets 讀得到
    if parse_free_resets(extra)[0] is not None:
        res.raw["page_text"] = (res.raw.get("page_text", "") + "\n" + extra)[:40_000]


def apply_offers(res: ProviderResult, key: str) -> None:
    """有讀到滑鼠停留選單（extra_text）時，把優惠清單加在卡片最後面。"""
    if key != "higgsfield" or (res.errors and not res.metrics):
        return
    offers = parse_offers(res.raw.get("extra_text", ""))
    if offers:
        res.metrics.extend(offers)


# 「用量上限重設」：ChatGPT「可用 2 ／ 完整重置（每週 + 5 小時）／到期時間：12月13日 上午6:08」、
# Claude「完整重設／於 12月11日 上午6:00 [GMT+8] 到期／免費重設」
FREE_TAG_RE = re.compile(r"^(免費重設|免費重置|免費|free reset|free|complimentary|reset for free|免費使用)$", re.I)
RESET_BUTTON_RE = re.compile(r"^(使用重置|使用重設|立即重設|立即重置|use reset|reset now|apply reset)$", re.I)
# 頁面上有這種按鈕／標籤，就代表有可用的免費重設
FREE_PRESENT_RE = re.compile(r"^(免費重設|免費重置|使用免費重設|reset for free|free reset|use free reset|"
                             r"claim (?:your )?free reset|領取免費重設)$", re.I)
COUNT_ONLY_RE = re.compile(r"^(?:可用|available)$", re.I)
COUNT_AFTER_RE = re.compile(r"^(\d+)\s*(?:次|個)?\s*(?:可用|available|resets? available|次免費重設|free resets?)$", re.I)
RESET_ITEM_WORDS = ("重置", "重設", "reset")
RESETS_LABEL = "🔄 免費重設"
API_RESETS_BEGIN, API_RESETS_END = "【ChatGPT 免費重設 API】", "【/ChatGPT 免費重設 API】"
URGENT_HOURS = 72     # 3 天內到期：紅色＋⏰
SOON_HOURS = 24 * 7   # 7 天內到期：橘色


def deadline_level(hours: Optional[float]) -> str:
    """'urgent'（3 天內）、'soon'（7 天內）或 ''。"""
    if hours is None or hours <= 0:  # 已經過期：不再提醒
        return ""
    return "urgent" if hours <= URGENT_HOURS else "soon" if hours <= SOON_HOURS else ""


def fmt_left(hours: float) -> str:
    if hours < 1:
        return f"{max(1, round(hours * 60))} 分鐘"
    d, h = divmod(int(hours), 24)
    return f"{d} 天 {h} 小時" if d and h else f"{d} 天" if d else f"{h} 小時"


def deadlines(res: ProviderResult) -> list[tuple[str, float]]:
    """卡片上 7 天內到期的項目：[(名稱, 剩幾小時)]，越急越前面。"""
    out = []
    for m in res.metrics:
        if deadline_level(m.deadline_hours):
            name = m.label.replace("　└ ", "").lstrip("🎁🔗 ").strip()
            if m.value.endswith("到期") and m.label.startswith("　└") and "重設" not in name and "重置" not in name:
                name = "免費重設 " + name
            out.append((name, float(m.deadline_hours)))
    return sorted(out, key=lambda x: x[1])


def parse_free_resets(text: str) -> tuple[Optional[int], list[tuple[str, str, bool]]]:
    """回傳（可用次數或 None, [(名稱, 到期時間, 是否標示免費)]）。"""
    lines = [re.sub(r"\s*[ⓘℹ]\ufe0f?$", "", x) for x in _text_lines(text)]
    # 擴充功能用 API 讀到的重設清單（前後有標記）：有就只用這一段，不和畫面上的重複
    if API_RESETS_BEGIN in lines:
        start = lines.index(API_RESETS_BEGIN) + 1
        end = lines.index(API_RESETS_END, start) if API_RESETS_END in lines[start:] else len(lines)
        lines = lines[start:end]
    count: Optional[int] = None
    items: list[tuple[str, str, bool]] = []
    for i, line in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if count is None:
            if m := AVAILABLE_RE.match(line):
                count = int(m.group(1))
            elif COUNT_ONLY_RE.match(line) and nxt.isdigit():
                count = int(nxt)
            elif m := COUNT_AFTER_RE.match(line):
                count = int(m.group(1))
        if not (2 <= len(line) <= 30) or not any(w in line.lower() for w in RESET_ITEM_WORDS):
            continue
        if FREE_TAG_RE.match(line) or FREE_PRESENT_RE.match(line) or RESET_BUTTON_RE.match(line):
            continue  # 「免費重設」是標籤或按鈕，不是另一張重設卡
        if any(ch.isdigit() for ch in re.sub(r"\d+\s*小時|\d+\s*hours?", "", line)):
            continue  # 「16 小時 13 分鐘 後重設」這種倒數不是重設卡
        # 到期時間通常在下一行，但中間可能夾著「免費重設」標籤或按鈕：往下看 3 行
        em = None
        for nxt in lines[i + 1:i + 4]:
            em = (EXPIRY_RE.match(nxt) or EXPIRY_BEFORE_RE.match(nxt)
                  or (EXPIRY_SUFFIX_RE.match(nxt) if len(nxt) <= 50 and any(ch.isdigit() for ch in nxt) else None))
            if em:
                break
            if any(w in nxt.lower() for w in RESET_ITEM_WORDS) and not FREE_TAG_RE.match(nxt):
                break  # 下一張重設卡或按鈕了
        if not em:
            continue
        near = lines[max(0, i - 1):i] + lines[i + 1:i + 5]
        free = any(FREE_TAG_RE.match(x) for x in near) or bool(re.search(r"免費|free", line, re.I))
        items.append((line, _short_time(em.group(1)), free))
    if count is None and items:
        count = len(items)
    if count is None and any(FREE_PRESENT_RE.match(x) for x in lines):
        count = 1  # 有「免費重設」按鈕，但讀不到到期時間：至少提醒有一次可用
    return count, items


def _compact_reset_name(name: str) -> str:
    name = re.sub(r"\s*\+\s*", "+", name)
    return re.sub(r"\s*[（(]\s*(.+?)\s*[)）]\s*$", lambda m: "(" + m.group(1).replace(" ", "") + ")", name)


def _short_reset_name(name: str) -> str:
    """「完整重置（每週 + 5 小時）」→「每週+5小時」；沒有括號就用原本的名稱。"""
    full = _compact_reset_name(name)
    m = re.match(r"^(?:完整重置|完整重設|full reset)\s*\((.+)\)$", full, re.I)
    return m.group(1) if m else full


def apply_free_resets(res: ProviderResult, now: Optional[datetime] = None) -> None:
    """把頁面上的「用量上限重設／完整重設」整理成卡片最後的一組：可用次數＋每一張的到期時間與倒數。"""
    if res.errors and not res.metrics:
        return
    count, items = parse_free_resets(res.raw.get("page_text", ""))
    if count is None:
        return
    from .ranking import hours_until  # 避免循環匯入
    now = now or datetime.now()
    names = {n for n, _e, _f in items} | {_compact_reset_name(n) for n, _e, _f in items}
    # 拿掉一般擷取已經抓到的同一批資料，改成整理過的一組
    res.metrics = [m for m in res.metrics
                   if not ((m.value.endswith("到期") or not m.value) and (m.label in names or m.label == "重設"))
                   and "可用次數" not in m.label]
    res.metrics.append(Metric(RESETS_LABEL, f"可用 {count} 次", hint="" if count else "目前沒有可用的重設"))
    all_free = all(free for _n, _e, free in items)
    for name, expiry, free in items:
        hrs = hours_until(expiry, now)
        hint = ""
        if hrs is not None:
            d, h = divmod(int(hrs), 24)
            hint = f"剩 {d} 天 {h} 小時" if d else f"剩 {h} 小時"
            if hrs <= URGENT_HOURS:
                hint += "，快過期了"
        # 上面一列已經寫「免費重設」：每一張只寫種類（每週+5小時），版面才不會換行
        label = "　└ " + _short_reset_name(name) + ("（免費）" if free and not all_free else "")
        res.metrics.append(Metric(label, expiry + " 到期", hint=hint, deadline_hours=hrs))
    res.raw["free_resets"] = count


# 付費方案會在頁面上寫方案名稱；只看到「升級」按鈕就當作免費方案的網站
UPGRADE_MEANS_FREE = {k for k, a in ADAPTERS.items() if a.upgrade_means_free}


def apply_plan(res: ProviderResult, key: str, manual: str = "") -> None:
    """在卡片最上面加一列「方案」：設定裡手動填的優先，否則從頁面文字自動偵測。"""
    manual = (manual or "").strip()
    if res.errors and not res.metrics:
        return  # 沒登入或讀取失敗：不顯示方案，避免看起來像讀到了
    if res.metrics and res.metrics[0].label == "方案":
        if not manual:
            return  # 已偵測到免費方案
        res.metrics.pop(0)  # 手動填寫的方案優先
        res.raw.pop("plan", None)
    text = res.raw.get("page_text", "")
    plan = manual or detect_plan(key, text)
    if not plan and key in UPGRADE_MEANS_FREE and any(UPGRADE_LINE_RE.match(ln.strip()) for ln in text.splitlines()):
        plan = "免費方案"  # 頁面上方只有「升級」按鈕、沒有付費方案名稱
    if plan in ("免費方案", "未訂閱"):
        res.raw["plan"] = "free"  # 沒有付費額度可查：不是讀取失敗
    if plan == "未訂閱":
        res.notes = [n for n in res.notes if "找不到額度相關的文字" not in n]
        res.notes.insert(0, "這個帳號沒有訂閱，沒有額度可查。")
    if plan:
        res.raw["plan_name"] = plan
        res.metrics.insert(0, Metric("方案", plan))


def looks_like_login(final_url: str, text: str, found_metrics: bool) -> bool:
    url = final_url.lower()
    if any(h in url for h in LOGIN_URL_HINTS):
        return True
    if found_metrics:
        return False
    head = text[:600].lower()
    return any(h in head for h in LOGIN_TEXT_HINTS)


# ---------------------------------------------------------------- 瀏覽器操作

def _launch(p, opts: BrowserOptions, headless: bool):
    kwargs = dict(user_data_dir=str(profile_dir()), headless=headless, no_viewport=True)
    if opts.executable_path:
        kwargs["executable_path"] = opts.executable_path
    elif opts.channel:
        kwargs["channel"] = opts.channel
    profile_dir().mkdir(parents=True, exist_ok=True)
    try:
        return p.chromium.launch_persistent_context(**kwargs)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "ProcessSingleton" in msg or "already in use" in msg or "lock" in msg.lower():
            raise RuntimeError("專用瀏覽器已經開著（例如登入視窗），請先關閉它再試一次。") from exc
        if "Executable doesn't exist" in msg or "is not found" in msg or "not installed" in msg.lower():
            name = {"msedge": "Microsoft Edge", "chrome": "Google Chrome"}.get(opts.channel or "", "瀏覽器")
            raise RuntimeError(f"找不到 {name}，請安裝或在「設定 → 網頁讀取」改用其他瀏覽器。") from exc
        raise


def open_login_window(url: str, opts: BrowserOptions) -> None:
    """打開專用瀏覽器讓使用者登入；使用者關閉瀏覽器視窗後才返回。"""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        ctx = _launch(p, opts, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        ctx.wait_for_event("close", timeout=0)


def read_sites(sites: list[tuple[str, str, str]], opts: BrowserOptions,
               on_result: Callable[[str, ProviderResult], None]) -> None:
    """依序讀取 (key, 名稱, 網址)；每讀完一個就呼叫 on_result。"""
    from playwright.sync_api import sync_playwright

    done: set[str] = set()
    try:
        with sync_playwright() as p:
            ctx = _launch(p, opts, headless=opts.headless)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                for key, name, url in sites:
                    on_result(key, _read_one(page, name, url))
                    done.add(key)
            finally:
                ctx.close()
    except Exception as exc:  # noqa: BLE001
        for key, name, _url in sites:
            if key not in done:
                on_result(key, ProviderResult(name, errors=[f"瀏覽器錯誤：{exc}"]))


def _read_one(page, name: str, url: str) -> ProviderResult:
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        try:
            page.wait_for_load_state("networkidle", timeout=15_000)
        except Exception:  # noqa: BLE001 - 有些網站一直有連線，不會 idle
            pass
        page.wait_for_timeout(2_500)  # 讓前端程式把數字畫出來
        text = page.inner_text("body", timeout=10_000)
    except Exception as exc:  # noqa: BLE001
        return ProviderResult(name, errors=[f"讀取頁面失敗：{str(exc).splitlines()[0][:200]}"])

    return result_from_text(name, url, page.url, text, LOGIN_HINT_PROFILE)


WEEKDAYS = "一二三四五六日"


def next_weekly_reset(weekday: int, hhmm: str, now: Optional[datetime] = None) -> datetime:
    """下一次「每週 weekday 的 hh:mm」（本機時間）。"""
    now = now or datetime.now()
    hour, minute = (int(x) for x in hhmm.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    target += timedelta(days=(weekday - now.weekday()) % 7)
    if target <= now:
        target += timedelta(days=7)
    return target


def apply_weekly_reset(res: ProviderResult, weekday: int, hhmm: str,
                       now: Optional[datetime] = None) -> None:
    """把「Resets Dec 11」這種只有日期的重設行，換成含時間與倒數的「下次重設」。

    這次什麼都沒讀到（例如停在人機驗證頁）就不加：否則只有設定算出來的重設時間，
    卡片會被當成讀取成功（顯示「正常」、不改顯示上次的數字、也不顯示讀不到的原因）。
    """
    if not any(m.label != "方案" for m in res.metrics):
        return
    now = now or datetime.now()
    t = next_weekly_reset(weekday, hhmm, now)
    left = t - now
    days, hours = left.days, left.seconds // 3600
    mins = (left.seconds % 3600) // 60
    countdown = f"還有 {days} 天 {hours} 小時" if days else f"還有 {hours} 小時 {mins} 分"
    m = Metric("下次重設",
               f"{t.month}/{t.day}（{WEEKDAYS[t.weekday()]}）{t:%H:%M}", hint=countdown)
    for i, old in enumerate(res.metrics):
        if not old.value and any(w in old.label.lower() for w in RESET_WORDS):
            res.metrics[i] = m
            return
    res.metrics.insert(0, m)


def _number(text: str) -> Optional[float]:
    m = re.match(r"^\s*(\d[\d,]*(?:\.\d+)?)\s*(?:點|credits?)?\s*$", text, re.IGNORECASE)
    return float(m.group(1).replace(",", "")) if m else None


def apply_credit_total(res: ProviderResult, total: float, daily: float = 0) -> None:
    """網站只寫剩餘點數（例如「740 left」）時，用方案每月總點數換算成已使用，並顯示進度條。

    daily：每天另外送的點數（例如 Google AI Pro 的 Flow 每天 50 點＋每月 1,000 點），
    滿額＝每月＋每日。
    """
    if total <= 0:
        return
    monthly = total
    total = monthly + max(0.0, daily)
    for i, m in enumerate(res.metrics):
        left = _number(m.value)
        if left is None or m.ratio is not None:
            continue
        if left > total:
            res.notes.append(f"剩餘點數（{left:,.0f}）比設定的每月點數（{total:,.0f}）多，"
                             "可能含加購點數；請在「設定 → 網頁讀取」確認每月點數。")
            return
        used = total - left
        detail = f"（每日 {daily:,.0f}＋每月 {monthly:,.0f}）" if daily > 0 else ""
        res.metrics[i] = Metric("點數（已使用）", f"{used:,.0f} / {total:,.0f}", used / total,
                                hint=f"剩餘 {left:,.0f} 點{detail}")
        # 已經換算成「已使用 / 總點數」：網站自己的「點數池剩餘 %」就重複了，不再另外列
        res.metrics = [x for x in res.metrics if x.label != "點數池（剩餘）"]
        return


def next_monthly_reset(day: int, hhmm: str, now: Optional[datetime] = None) -> datetime:
    """下一次「每月 day 號 hh:mm」（本機時間）；月份沒有那一天時用該月最後一天。"""
    now = now or datetime.now()
    hour, minute = (int(x) for x in hhmm.split(":"))
    year, month = now.year, now.month
    for _ in range(3):
        last = calendar.monthrange(year, month)[1]
        t = datetime(year, month, min(day, last), hour, minute)
        if t > now:
            return t
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return t


def apply_monthly_reset(res: ProviderResult, day: int, hhmm: str,
                        now: Optional[datetime] = None) -> None:
    """網頁沒寫重設時間的點數制網站：依設定的「每月幾號幾點」顯示下次重設與倒數。"""
    if not any(m.label != "方案" for m in res.metrics):
        return  # 沒讀到用量：不補「點數重設」（不然這張卡片會被當成讀取成功、蓋掉上次的點數）
    if any(any(w in f"{m.label} {m.hint}".lower() for w in RESET_WORDS) and m.value
           for m in res.metrics):
        return  # 網頁自己有寫重設時間，就照網頁
    now = now or datetime.now()
    t = next_monthly_reset(day, hhmm, now)
    left = t - now
    days, hours = left.days, left.seconds // 3600
    mins = (left.seconds % 3600) // 60
    countdown = f"還有 {days} 天 {hours} 小時" if days else f"還有 {hours} 小時 {mins} 分"
    m = Metric("點數重設", f"{t.month}/{t.day}（{WEEKDAYS[t.weekday()]}）{t:%H:%M}", hint=countdown)
    for i, old in enumerate(res.metrics):
        if not old.value and any(w in old.label.lower() for w in RESET_WORDS):
            res.metrics[i] = m
            return
    for i, old in enumerate(res.metrics):
        if "點" in old.label or "credit" in old.label.lower():
            res.metrics.insert(i + 1, m)
            return
    res.metrics.append(m)


LOGIN_HINT_PROFILE = "尚未登入或登入已過期：請按「登入」，在跳出的瀏覽器視窗登入後關閉視窗。"
LOGIN_HINT_EXTENSION = "尚未登入或登入已過期：請按「登入」，在你平常的瀏覽器登入該網站後，再按「讀取」。"


def result_from_text(name: str, url: str, final_url: str, text: str,
                     login_hint: str = LOGIN_HINT_PROFILE) -> ProviderResult:
    """把讀到的頁面文字整理成卡片要顯示的結果（專用瀏覽器與擴充功能共用）。"""
    res = ProviderResult(name)
    res.raw = {"url": url, "final_url": final_url, "page_text": text[:20_000]}
    api_metrics = parse_api_block(text)
    if api_metrics:
        # 網站自己的用量 API 回傳的數字：格式固定，不用通用擷取，也不必判斷登入頁、免費方案
        res.metrics.extend(api_metrics)
        return res
    metrics = [m for m in extract_metrics(text) if not STORAGE_RE.search(f"{m.label} {m.value}")]
    url_low = final_url.lower()
    if has_trial_offer(text) and not any(h in url_low for h in LOGIN_URL_HINTS):
        # 有「免費試用」推銷＝沒有付費訂閱：一律顯示免費方案，頁面上其他數字（若有）列在下面
        res.raw["plan"] = "free"
        res.metrics.append(Metric("方案", "免費方案"))
        res.metrics.extend(metrics)
        res.notes.append("這個帳號使用免費方案（頁面在推銷付費方案的免費試用），沒有付費方案的額度可查。")
        return res
    if looks_like_login(final_url, text, bool(metrics)):
        res.errors.append(login_hint)
        return res
    if not metrics and detect_free_plan(text):
        res.raw["plan"] = "free"
        res.metrics.append(Metric("方案", "免費方案"))
        res.notes.append("這個帳號使用免費方案，網站沒有顯示可讀取的額度資訊。"
                         "免費方案的額度通常要等用完時才會提示。")
        return res
    if not metrics:
        res.notes.append("頁面上找不到額度相關的文字。可能是網站改版、需要點選分頁，或此方案沒有額度資訊。"
                         "按「詳細」可看讀到的完整文字。")
    res.metrics.extend(metrics)
    res.notes.append("以上為從頁面文字自動擷取，僅供參考。")
    return res
