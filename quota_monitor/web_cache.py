"""網頁額度的「資料來源／可靠度」與上次成功讀取的快取。

快取只存卡片上的數字（標籤、數值、比例、提示），不存頁面文字（裡面可能有對話標題、名字或 email）。
檔案位置：%APPDATA%\\AIQuotaMonitor\\web_cache.json
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from typing import Optional

from . import config
from .providers.base import Metric, ProviderResult

STALE_MINUTES = 60  # 超過這麼久沒有重新讀取：顯示 Stale

# 可靠度：高＝網站自己的 API／官方指令回傳的結構化資料；中＝專用解析讀畫面；低＝通用擷取讀畫面
LEVELS = {"high": "高", "medium": "中", "low": "低"}


def describe(res: ProviderResult, key: str, mode: str, parsed_by_site: bool) -> dict:
    """依讀取紀錄判斷這張卡片的資料從哪裡來、可靠度多高。"""
    raw = res.raw if isinstance(res.raw, dict) else {}
    log = str(raw.get("click_log", ""))
    browser = "Chrome" if mode == "extension" else "專用瀏覽器"
    if raw.get("source") == "agy usage --json":
        return {"source": "Antigravity 官方指令（agy usage --json）", "level": "high"}
    if "用 RPC 直接讀到用量" in log:
        return {"source": f"{browser} 已登入分頁 → 網站自己的用量 API", "level": "high"}
    if "旁聽到" in log:
        return {"source": f"{browser} 已登入分頁 → 網頁收到的用量 API 回應", "level": "high"}
    if "用 API 讀到" in log:
        return {"source": f"{browser} 用量頁面＋網站 API（免費重設）",
                "level": "medium" if parsed_by_site else "low"}
    if parsed_by_site:
        return {"source": f"{browser} 用量頁面（畫面文字，專用解析）", "level": "medium"}
    return {"source": f"{browser} 用量頁面（畫面文字，通用擷取）", "level": "low"}


def is_good(res: ProviderResult) -> bool:
    """讀到可用的數字（不只是方案名稱）、沒有錯誤：才算成功，才寫進快取。"""
    useful = [m for m in res.metrics if m.label != "方案"]
    return bool(useful) and not res.errors


def _path():
    return config.config_dir() / "web_cache.json"


def load_all() -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(key: str, res: ProviderResult) -> None:
    data = load_all()
    data[key] = {
        "provider": res.provider,
        "fetched_at": res.fetched_at.isoformat(),
        "metrics": [asdict(m) for m in res.metrics],
        "plan": (res.raw or {}).get("plan", ""),
        "provenance": (res.raw or {}).get("provenance", {}),
    }
    try:
        tmp = _path().with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(_path())
    except OSError:
        pass  # 存不了快取不影響讀取


def cached_result(key: str, now: Optional[datetime] = None, why: str = "") -> Optional[ProviderResult]:
    """把上次成功讀取的資料做成一張「Stale」結果；沒有快取就回傳 None。"""
    entry = load_all().get(key)
    if not entry:
        return None
    try:
        fetched = datetime.fromisoformat(entry["fetched_at"])
        metrics = [Metric(**{k: v for k, v in m.items() if k in Metric.__dataclass_fields__})
                   for m in entry.get("metrics", [])]
    except (KeyError, TypeError, ValueError):
        return None
    now = now or datetime.now().astimezone()
    age_h = max(0.0, (now - fetched).total_seconds() / 3600)
    for m in metrics:
        if m.slices:
            m.slices = [tuple(s) for s in m.slices]
        if m.deadline_hours is not None:  # 到期倒數要扣掉經過的時間
            m.deadline_hours = max(0.0, m.deadline_hours - age_h)
    res = ProviderResult(entry.get("provider", key), metrics=metrics, fetched_at=fetched)
    prov = dict(entry.get("provenance") or {})
    prov["cached"] = True
    res.raw = {"plan": entry.get("plan", ""), "provenance": prov}
    res.notes.append((why + "以下是上次成功讀取的資料，數字可能已經變了，僅供參考。").strip())
    return res


def age_text(fetched: datetime, now: Optional[datetime] = None) -> str:
    secs = max(0, int(((now or datetime.now().astimezone()) - fetched).total_seconds()))
    if secs < 60:
        return "剛剛"
    if secs < 3600:
        return f"{secs // 60} 分鐘前"
    if secs < 86400:
        h, m = divmod(secs // 60, 60)
        return f"{h} 小時前" if h >= 3 or not m else f"{h} 小時 {m} 分鐘前"
    return f"{secs // 86400} 天前"


def state(res: ProviderResult, now: Optional[datetime] = None) -> tuple[str, str]:
    """（狀態文字, 顏色）：Live＝剛讀到；Stale＝快取或太久沒更新。"""
    prov = (res.raw or {}).get("provenance", {}) if isinstance(res.raw, dict) else {}
    age_min = ((now or datetime.now().astimezone()) - res.fetched_at).total_seconds() / 60
    if prov.get("cached"):
        return "Stale：上次成功讀取的快取，僅供參考", "#B06000"
    if age_min >= STALE_MINUTES:
        return "Stale：太久沒更新，請重新讀取", "#B06000"
    if res.errors:
        return "讀取失敗", "#D93025"
    return "Live", "#1E8E3E"
