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

DEFAULT_SITES = {
    "claude": {"name": "Claude 訂閱", "color": "#D97757", "url": "https://claude.ai/new#settings/usage"},
    "chatgpt": {"name": "ChatGPT", "color": "#10A37F", "url": "https://chatgpt.com/settings/usage?tab=overview"},
    "grok": {"name": "Grok 訂閱", "color": "#3A3A3A", "url": "https://grok.com/dashboard"},
    "gemini": {"name": "Gemini", "color": "#4285F4", "url": "https://gemini.google.com/usage"},
    # Antigravity 網頁版（Remote Control）的「設定 → Models & Usage」
    "antigravity": {"name": "Antigravity", "color": "#202124",
                    "url": "https://antigravity.google.com/remote?settingsOpen=true&settingsScreen=Models"},
    # 用量在「⚙ 設定 → 用量」的視窗裡，擴充功能會自動點開；要讀其他 Google 帳號可在設定改成 ?authuser=1
    "notebook": {"name": "Gemini Notebook", "color": "#3D5AFE", "url": "https://notebook.google.com/"},
    # 點數只在右上角頭像的帳戶選單裡，擴充功能會自動點開選單再讀
    "flow": {"name": "Google Flow 點數", "color": "#7B61FF", "url": "https://flow.google.com"},
    "higgsfield": {"name": "Higgsfield 點數", "color": "#8DC21F",
                   "url": "https://higgsfield.ai/me/settings"},
    "copilot": {"name": "Copilot 點數", "color": "#0078D4",
                "url": "https://account.microsoft.com/services"},
    "perplexity": {"name": "Perplexity", "color": "#20808D",
                   "url": "https://www.perplexity.ai/settings/account"},
    # 「設定 → 用量 → Agent 用量」：Qwen Code、Agent 模式、Coder、深入研究共用的每週額度
    "qwen": {"name": "Qwen", "color": "#615CED", "url": "https://chat.qwen.ai/settings/usage-billing"},
    # 「設定 → 我的訂閱」：方案（Free／Moderato…）、總使用量與重置時間
    "kimi": {"name": "Kimi", "color": "#1F1F1F", "url": "https://kimi.ai/settings/subscription"},
    # 「設定 → 用量與計費」：積分、免費點數、每日刷新積分（免費版每天 16:00 刷新為 300）
    "manus": {"name": "Manus 積分", "color": "#2B2B2B", "url": "https://manus.im/app#settings/usage"},
}

# 卡片「開啟」按鈕：用平常的瀏覽器打開各服務的首頁（聊天頁），不是用量頁
HOME_URLS = {
    "claude": "https://claude.ai/",
    "chatgpt": "https://chatgpt.com/",
    "grok": "https://grok.com/",
    "gemini": "https://gemini.google.com/app",
    "copilot": "https://copilot.cloud.microsoft/",
    "perplexity": "https://www.perplexity.ai/",
    "qwen": "https://chat.qwen.ai/",
    "kimi": "https://www.kimi.ai/",
    "manus": "https://manus.im/app",
    "antigravity": "https://antigravity.google.com/",
    "notebook": "https://notebook.google.com/",
    "flow": "https://flow.google.com/",
    "higgsfield": "https://higgsfield.ai/",
}

KEYWORDS = (
    "usage", "used", "remaining", "left", "reset", "limit", "credit", "quota", "weekly", "session",
    "messages", "queries", "searches", "allowance",
    "用量", "使用", "剩餘", "剩下", "重置", "重設", "額度", "點數", "上限", "每週", "次數", "可用",
)
REMAINING_WORDS = ("remaining", "left", "available", "剩餘", "剩下", "可用")
# 剩餘百分比一律換算成「已使用」，讓每張卡片的意思一致
USED_WORD = {"remaining": "used", "left": "used", "available": "used",
             "剩餘": "已使用", "剩下": "已使用", "可用": "已使用"}
REMAINING_WORD_RE = re.compile("|".join(REMAINING_WORDS), re.IGNORECASE)
LOGIN_URL_HINTS = ("login", "signin", "sign-in", "sign_in", "/auth", "oauth",
                   "accounts.google.", "login.live.com", "login.microsoftonline")
LOGIN_TEXT_HINTS = ("log in", "sign in", "sign up", "登入", "登录", "註冊", "continue with google")
PERCENT_RE = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%")
# 「1,250 credits」「Credits: 1,250」「點數 1,250」這類數量
CREDIT_WORDS = r"(?:credits?|點數|积分|積分)"
# 只有「740 left」「剩餘 740」這種一行，標籤要往上找（例如「Credits」）
LEFT_RE = re.compile(r"^(?:(\d[\d,]*(?:\.\d+)?)\s*(?:left|remaining)|(?:剩餘|剩下)\s*(\d[\d,]*(?:\.\d+)?))$",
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
                  "剩餘", "剩下", "可用", "用量"}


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


def _text_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ICON_ONLY_RE.match(ln.strip())]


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
    return group_breakdowns(out)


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
_PLAN_SUFFIX = r"(?:\s*(?:plan|方案|訂閱|订阅|member|會員))?"
PLAN_PATTERNS: dict[str, list[tuple[re.Pattern, Callable[[re.Match], str]]]] = {
    "claude": [
        # 「Max plan」「Max 方案 (20x)」「Max 5x」；單獨的「Max」不算
        (re.compile(r"^(?=.*(?:plan|方案|\dx))(?:claude\s+)?max(?:\s*(?:plan|方案))?"
                    r"(?:\s*[(（]?\s*(5|20)\s*x\s*[)）]?)?(?:\s*(?:plan|方案))?$", re.I),
         lambda m: "Claude Max" + (f" {m.group(1)}x" if m.group(1) else "")),
        (re.compile(r"^(?:claude\s+)?(pro|team|enterprise)\s*(?:plan|方案)$|^claude\s+(pro|team|enterprise)$",
                    re.I),
         lambda m: "Claude " + (m.group(1) or m.group(2)).title()),
        # 設定頁側邊欄名字下方只寫「Pro」「Max」
        (re.compile(r"^(pro|max|team)$", re.I), lambda m: "Claude " + m.group(1).title()),
    ],
    "chatgpt": [
        (re.compile(r"^(?:chatgpt\s+)?(pro|plus|business|team|enterprise|edu|go)" + _PLAN_SUFFIX + "$", re.I),
         lambda m: "ChatGPT " + m.group(1).title()),
    ],
    "gemini": [
        (re.compile(r"^(?:google\s+)?ai\s+(ultra|pro|plus)" + _PLAN_SUFFIX + "$|^(ultra|pro)$|"
                    r"^gemini\s+(ultra|pro|advanced)" + _PLAN_SUFFIX + "$", re.I),
         lambda m: "Gemini " + (m.group(1) or m.group(2) or m.group(3)).title()),
    ],
    "grok": [
        (re.compile(r"^supergrok\s+heavy" + _PLAN_SUFFIX + "$", re.I), lambda m: "SuperGrok Heavy"),
        (re.compile(r"^supergrok" + _PLAN_SUFFIX + "$", re.I), lambda m: "SuperGrok"),
        (re.compile(r"^(?:x\s+)?premium\s*(?:\+|plus)" + _PLAN_SUFFIX + "$", re.I), lambda m: "Grok Premium+"),
        (re.compile(r"^(?:x\s+)?premium" + _PLAN_SUFFIX + "$", re.I), lambda m: "Grok Premium"),
    ],
    "flow": [
        (re.compile(r"^(?:google\s+)?(?:ai\s+)?(pro|ultra)" + _PLAN_SUFFIX + "$", re.I),
         lambda m: "Google AI " + m.group(1).title()),
    ],
    "qwen": [
        # 側邊欄名字下方的方案標籤：「Free」「Pro」…
        (re.compile(r"^(free|免費|免费)$", re.I), lambda m: "免費方案"),
        (re.compile(r"^(?:qwen\s+)?(pro|plus|max|ultra|team)" + _PLAN_SUFFIX + "$", re.I),
         lambda m: "Qwen " + m.group(1).title()),
    ],
    "manus": [
        (re.compile(r"^(free|free plan|免費|免费|免費計畫|免費方案|免费计划|免费方案)$", re.I), lambda m: "免費方案"),
        (re.compile(r"^(?:manus\s+)?(basic|starter|plus|pro|team|ultra)" + _PLAN_SUFFIX + "$", re.I),
         lambda m: "Manus " + m.group(1).title()),
    ],
    "kimi": [
        (re.compile(r"^(free|免費|免费)$", re.I), lambda m: "免費方案"),
        # Kimi 付費方案以音樂速度命名
        (re.compile(r"^(?:kimi\s+)?(andante|moderato|allegretto|allegro|vivace|presto)" + _PLAN_SUFFIX + "$", re.I),
         lambda m: "Kimi " + m.group(1).title()),
    ],
    "antigravity": [
        (re.compile(r"^(?:your plan|目前方案|你的方案|您的方案)\s*[:：]\s*(.{2,30})$", re.I), lambda m: m.group(1).strip()),
    ],
    "copilot": [
        (re.compile(r"^copilot\s+pro$", re.I), lambda m: "Copilot Pro"),
        (re.compile(r"^microsoft\s*365\s+(personal|family|basic|premium|個人版|家用版|基本版)$", re.I),
         lambda m: "Microsoft 365 " + m.group(1).title()),
    ],
    "perplexity": [
        (re.compile(r"^(?:perplexity\s+)?(max|enterprise\s+pro|pro)" + _PLAN_SUFFIX + "$", re.I),
         lambda m: "Perplexity " + m.group(1).title()),
    ],
    "higgsfield": [
        (re.compile(r"^(basic|starter|plus|pro|ultimate|ultra|creator|business|team|enterprise)\s*plan$", re.I),
         lambda m: f"Higgsfield {m.group(1).title()} Plan"),
    ],
}
CURRENT_PLAN_RE = re.compile(r"^(?:你的方案|您的方案|目前方案|目前的方案|your plan|current plan|my plan)[:：]?$", re.I)
PRICE_RE = re.compile(r"(?:US\$|NT\$|\$|€|£|¥)\s*\d|/\s*(?:month|mo|月|年|year)\b|每月\s*\$|per month", re.I)


# 只能從「升級至 X」推回目前方案的網站：升級目標 → 目前方案
UPGRADE_TARGET_RE = re.compile(r"(?:升級至|升级至|升級到|upgrade to)\s*(?:google\s*)?ai\s*(plus|pro|ultra)", re.I)
PLAN_BELOW = {"plus": "免費方案", "pro": "Google AI Plus", "ultra": "Google AI Pro"}
PLAN_FROM_UPGRADE = {"notebook"}


def detect_plan(key: str, text: str) -> str:
    """從頁面文字找出目前的付費方案名稱（例如「ChatGPT Plus」）；找不到傳回空字串。"""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()][:600]
    if key in PLAN_FROM_UPGRADE:
        # 「升級至 AI Ultra：享有 AI Pro 方案 5 倍…」＝目前是 AI Pro；「升級至 AI Plus」＝目前是免費方案
        for line in lines:
            if m := UPGRADE_TARGET_RE.search(line):
                return PLAN_BELOW[m.group(1).lower()]
    for pattern, fmt in PLAN_PATTERNS.get(key, []):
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


# 有專用解析的網站：key → 函式（解析到東西就取代通用擷取的結果）
def parse_notebook(text: str) -> list[Metric]:
    """一般擷取，但把「Gemini Notebook 目前 AI 用量」縮短成「目前 AI 用量」。"""
    out = extract_metrics(text)
    for m in out:
        m.label = re.sub(r"^Gemini Notebook\s*", "", m.label)
    return out


# Claude 設定 → 使用量：百分比單獨一行（13%）；另有「由我們為您負擔的使用量」的金額額度，
# 例如「Claude Duet 額度／週一上午9:00 重設／已使用 US$0 / US$500」
CLAUDE_MONEY_RE = re.compile(r"^(?:已使用|used)\s*((?:US)?\$\s*[\d,.]+)\s*/\s*((?:US)?\$\s*[\d,.]+)(?:\s*used)?$", re.I)
_RESET_LINE_RE = re.compile(r"(重設|重置|resets?)", re.I)


def parse_claude(text: str) -> list[Metric]:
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


# Grok dashboard：「Premium／1%／used／Resets …／Grok Bot 1%／Weekly included usage」，
# 右邊「Additional usage／$0.00／used this month／Resets …／Credit balance／$0.00」
GROK_MONEY_RE = re.compile(r"^\$\s*[\d,]+(?:\.\d+)?$")


def parse_grok(text: str) -> list[Metric]:
    out = [m for m in extract_metrics(text) if not STORAGE_RE.search(f"{m.label} {m.value}")]
    weekly = re.search(r"weekly included usage|每週.*用量", text, re.I)
    main = next((m for m in out if m.value.endswith("%") and re.search(r"（used）|（已使用）", m.label)), None)
    if main and weekly:
        main.label = "每週額度（已使用）"
    for m in out:
        # 各產品占比（Grok Bot 1%）：只是總用量的細項
        if m is not main and m.value.endswith("%") and not m.slices and main and m.ratio is not None \
                and m.ratio <= (main.ratio or 0) + 1e-9 and not re.search(r"used|已使用", m.label, re.I):
            m.label, m.ratio = "　└ " + m.label, None
    lines = _text_lines(text)
    for i, line in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if GROK_MONEY_RE.match(line) and re.match(r"^used this month$|^本月已使用$", nxt, re.I):
            reset = next((x for x in lines[i + 2:i + 4] if re.match(r"^resets?\b|重設", x, re.I)), "")
            reset = re.sub(r"\s*·.*$", "", reset)
            if dm := re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*\s+(\d{1,2}),\s*(\d{4})", reset):
                mon = "JanFebMarAprMayJunJulAugSepOctNovDec".index(dm.group(1)) // 3 + 1
                reset = f"{dm.group(3)}/{mon}/{int(dm.group(2))} 重設" + ("（UTC）" if "UTC" in reset else "")
            out.append(Metric("加購用量（本月）", line, hint=reset))
        elif re.match(r"^credit balance$|^點數餘額$", line, re.I) and GROK_MONEY_RE.match(nxt):
            out.append(Metric("預付點數餘額", nxt))
    return out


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
                daily.hint = f"每天 {tm.group(0)} 刷新為 {cap:,}"
        daily.label = "　└ 每日刷新積分"
        out.insert(0, Metric("剩餘積分（合計）", f"{total:,} 點"))
    return out


SITE_PARSERS: dict[str, Callable[[str], list[Metric]]] = {"antigravity": parse_antigravity, "claude": parse_claude, "grok": parse_grok,
                                                         "notebook": parse_notebook,
                                                         "manus": parse_manus}


def apply_site_parser(res: ProviderResult, key: str) -> bool:
    """有專用解析而且讀到東西：取代通用擷取的結果，回傳 True。"""
    parser = SITE_PARSERS.get(key)
    if not parser or (res.errors and not res.metrics):
        return False
    metrics = parser(res.raw.get("page_text", ""))
    if not metrics:
        return False
    if metrics:
        keep = [m for m in res.metrics if m.label == "方案"]
        res.metrics = keep + metrics
        # 專用解析讀到東西了：拿掉「沒有顯示額度資訊」這類提示
        res.notes = [n for n in res.notes if "沒有顯示可讀取的額度資訊" not in n]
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
    if hours is None:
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
                   if not (m.value.endswith("到期") and (m.label in names or m.label == "重設"))
                   and "可用次數" not in m.label]
    res.metrics.append(Metric(RESETS_LABEL, f"可用 {count} 次",
                              hint="用了可以立刻恢復額度" if count else "目前沒有可用的重設"))
    for name, expiry, free in items:
        hrs = hours_until(expiry, now)
        hint = ""
        if hrs is not None:
            d, h = divmod(int(hrs), 24)
            hint = f"還有 {d} 天 {h} 小時到期" if d else f"還有 {h} 小時到期"
            if hrs <= URGENT_HOURS:
                hint += "，快過期了，需要時記得用"
        label = "　└ " + _compact_reset_name(name) + ("（免費）" if free else "")
        res.metrics.append(Metric(label, expiry + " 到期", hint=hint, deadline_hours=hrs))
    res.raw["free_resets"] = count


# 付費方案會在頁面上寫方案名稱；只看到「升級」按鈕就當作免費方案的網站
UPGRADE_MEANS_FREE = {"qwen"}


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
    if plan == "免費方案":
        res.raw["plan"] = "free"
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
    """把「Resets Dec 11」這種只有日期的重設行，換成含時間與倒數的「下次重設」。"""
    if res.errors and not res.metrics:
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
    if res.errors and not res.metrics:
        return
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
