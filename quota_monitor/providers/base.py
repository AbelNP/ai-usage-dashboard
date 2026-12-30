"""各家供應商共用的資料結構與小工具。"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Optional


@dataclass
class Metric:
    """畫面上的一列數據。ratio 若有值 (0~1)，GUI 會顯示進度條。"""

    label: str
    value: str
    ratio: Optional[float] = None
    hint: str = ""
    # True：比例越高越好（例如剩餘額度）；False：比例越高越危險（例如已花費/預算）
    higher_is_better: bool = False
    # 有值時 GUI 畫甜甜圈圖：[(名稱, 百分比), ...]。ratio 有值表示「總共已使用」，其餘為未使用。
    slices: Optional[list[tuple[str, float]]] = None
    # 有期限的項目（免費重設、限時優惠）：距離到期還有幾小時，GUI 依此用紅／橘色強調
    deadline_hours: Optional[float] = None


@dataclass
class ProviderResult:
    provider: str
    metrics: list[Metric] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    fetched_at: datetime = field(default_factory=lambda: datetime.now().astimezone())

    @property
    def status(self) -> str:
        if not self.metrics and self.errors:
            return "error"
        if self.errors:
            return "partial"
        if not self.metrics:
            return "empty"
        return "ok"

    def section(self, name: str, func: Callable[[], None]) -> None:
        """執行一個查詢區段；失敗只記錄錯誤，不影響其他區段。"""
        try:
            func()
        except Exception as exc:  # noqa: BLE001 - 錯誤要顯示給使用者
            self.errors.append(f"{name}：{describe_error(exc)}")

    def raw_text(self) -> str:
        return json.dumps(self.raw, ensure_ascii=False, indent=2, default=str)


# ---- 錯誤訊息裡不能出現金鑰 ----
# requests 遇到金鑰含換行等字元時，錯誤訊息會把整個標頭值（Bearer sk-…）印出來；
# 程式依設定自己補上的列（不是從網頁讀到的）：只有這些時不算讀到用量。
# 快取、重讀清單、診斷、健康燈號都用這一份判斷，才不會一邊說「沒讀到」、一邊亮綠燈。
DERIVED_LABELS = frozenset({"方案", "點數重設", "下次重設"})


def has_real_usage(res: "ProviderResult") -> bool:
    """有讀到網頁上的用量（不只是方案名稱或依設定推算的重設時間）。"""
    return any(m.label not in DERIVED_LABELS for m in res.metrics)


# 這裡把讀過的金鑰都記下來，錯誤訊息顯示或寫進 JSON 前一律換成「***」。
_SECRETS: set[str] = set()
_SECRETS_LOCK = threading.Lock()
_SECRET_PATTERNS = [
    re.compile(r"(?i)\b(bearer|basic|token)\s+[^\s'\",;]+"),
    re.compile(r"(?i)((?:api[_-]?key|authorization|x-api-key)[\"']?\s*[:=]\s*[\"']?)[^\s'\",;]+"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
]


def remember_secret(value: str) -> None:
    """記下一個金鑰，之後的錯誤訊息都會把它遮掉。"""
    if not value:
        return
    with _SECRETS_LOCK:
        for part in [value, value.strip(), *value.split()]:
            if len(part) >= 6:
                _SECRETS.add(part)
                _SECRETS.add(repr(part)[1:-1])  # 錯誤訊息常用 repr 顯示（換行變成 \\n）


def redact(text: str) -> str:
    with _SECRETS_LOCK:
        known = sorted(_SECRETS, key=len, reverse=True)
    for v in known:
        text = text.replace(v, "***")
    text = _SECRET_PATTERNS[0].sub(lambda m: m.group(1) + " ***", text)
    text = _SECRET_PATTERNS[1].sub(lambda m: m.group(1) + "***", text)
    return _SECRET_PATTERNS[2].sub("sk-***", text)


def bad_key(value: str) -> str:
    """金鑰格式檢查：含空白或換行（通常是複製時多貼了）時回傳錯誤訊息（不含金鑰本身）。"""
    if any(ch.isspace() or ord(ch) < 32 for ch in value):
        return "金鑰裡有空白或換行（可能複製時多貼了）：請到「設定」重新貼上金鑰。"
    return ""


def describe_error(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if status is None:
        resp = getattr(exc, "response", None)
        status = getattr(resp, "status_code", None)
    msg = redact(str(exc) or exc.__class__.__name__)
    if len(msg) > 300:
        msg = msg[:300] + "…"
    hints = {
        401: "金鑰無效或已過期",
        402: "帳戶額度不足或需要付款",
        403: "金鑰權限不足（是否需要 Admin / Management 金鑰？）",
        404: "找不到端點或資源",
        429: "請求太頻繁，請稍後再試",
    }
    if status in hints:
        return f"HTTP {status} {hints[status]} — {msg}"
    return msg
