"""網頁額度的「資料來源／可靠度」與上次成功讀取的快取。

快取只存卡片上的數字（標籤、數值、比例、提示），不存頁面文字（裡面可能有對話標題、名字或 email）。
檔案位置：%APPDATA%\\AIQuotaMonitor\\web_cache.json
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from typing import Optional

from . import config
from .providers.base import DERIVED_LABELS, Metric, ProviderResult, has_real_usage  # noqa: F401

STALE_MINUTES = 60  # 超過這麼久沒有重新讀取：顯示 Stale

# 可靠度：高＝網站自己的 API／官方指令回傳的結構化資料；中＝專用解析讀畫面；低＝通用擷取讀畫面
LEVELS = {"high": "高", "medium": "中", "low": "低"}


def describe(res: ProviderResult, key: str, mode: str, parsed_by_site: bool) -> dict:
    """依讀取紀錄判斷這張卡片的資料從哪裡來、可靠度多高。"""
    raw = res.raw if isinstance(res.raw, dict) else {}
    log = str(raw.get("click_log", ""))
    browser = "Chrome" if mode == "extension" else "專用瀏覽器"
    if raw.get("source") == "agy usage --json":
        return {"source": "agy usage --json（官方指令）", "level": "high"}
    if "用 RPC 直接讀到用量" in log or "用用量 API 直接讀到" in log:
        return {"source": f"{browser} → 網站用量 API", "level": "high"}
    if "旁聽到" in log:
        return {"source": f"{browser} → 網頁的用量 API 回應", "level": "high"}
    if "用 API 讀到" in log:
        return {"source": f"{browser} 用量頁＋重設 API",
                "level": "medium" if parsed_by_site else "low"}
    if parsed_by_site:
        return {"source": f"{browser} 用量頁", "level": "medium"}
    return {"source": f"{browser} 用量頁", "level": "low"}


# 「只有方案／推算的重設時間不算讀到」：DERIVED_LABELS、has_real_usage 在 providers/base.py（大家共用）


def is_good(res: ProviderResult) -> bool:
    """讀到可用的數字（不只是方案名稱或依設定推算的重設時間）、沒有錯誤：才算成功，才寫進快取。"""
    return has_real_usage(res) and not res.errors


def _path(create: bool = True):
    return config.config_dir(create) / "web_cache.json"


class CacheUnreadable(OSError):
    """快取檔存在但暫時讀不到（被防毒軟體或另一個程式鎖住）：這時不可以當成「沒有快取」而覆寫掉。"""


def _read_all() -> dict:
    """讀整份快取。檔案不存在或內容壞掉＝空的；暫時讀不到（鎖住、權限）稍等重試，還是不行就丟 CacheUnreadable。"""
    for i in range(10):
        try:
            data = json.loads(_path(create=False).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, NotADirectoryError):
            return {}
        except ValueError:
            return {}
        except OSError as exc:  # Windows：另一個程式剛好在寫，或防毒軟體在掃
            if i == 9:
                raise CacheUnreadable(f"快取檔暫時讀不到：{exc}") from exc
            time.sleep(0.05)
    return {}


def load_all() -> dict:
    try:
        return _read_all()
    except OSError:
        return {}


LOCK_TIMEOUT = 5.0


@contextmanager
def _locked(timeout: float = LOCK_TIMEOUT):
    """跨程序鎖：視窗版和 aiud 同時寫快取時，一次只讓一個寫（不然後寫的會蓋掉先寫的網站）。"""
    f = open(config.config_dir() / "web_cache.lock", "a+b")
    locked = False
    try:
        end = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() > end:
                    raise TimeoutError("快取檔正被另一個程式使用（等了 5 秒）") from None
                time.sleep(0.05)
        yield
    finally:
        if locked:
            try:
                if os.name == "nt":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


def _replace(src, dst) -> None:
    # Windows：另一個程式剛好在讀快取檔時，取代會暫時失敗，稍等再試
    for i in range(10):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == 9:
                raise
            time.sleep(0.05)


def save(key: str, res: ProviderResult) -> str:
    """寫入快取；成功回傳空字串，失敗回傳原因（讀取結果照常顯示，只是下次不能拿來當備用資料）。"""
    entry = {
        "provider": res.provider,
        "fetched_at": res.fetched_at.isoformat(),
        "metrics": [asdict(m) for m in res.metrics],
        "plan": (res.raw or {}).get("plan", ""),
        "provenance": (res.raw or {}).get("provenance", {}),
    }
    # 排行要用的兩個欄位（不是頁面原文、沒有個人資料）：被轉到別家網站、還有幾次免費重設
    raw = res.raw or {}
    if raw.get("merged_into"):
        entry["merged_into"] = str(raw["merged_into"])
    if isinstance(raw.get("free_resets"), int) and not isinstance(raw.get("free_resets"), bool):
        entry["free_resets"] = raw["free_resets"]
    tmp = None
    try:
        with _locked():
            data = _read_all()  # 讀不到就不寫：不能拿空的字典蓋掉其他網站的快取
            data[key] = entry
            # 每個程式、每個執行緒用自己的暫存檔，不會互相蓋掉
            tmp = _path().with_name(f"web_cache.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            _replace(tmp, _path())
            tmp = None
        return ""
    except (OSError, TimeoutError) as exc:
        return f"無法寫入快取：{exc}"
    finally:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass


def _aware(dt: datetime) -> datetime:
    """沒有時區的時間（舊快取、手動改過的檔案）當成本機時間，才能和有時區的時間相減。"""
    return dt.astimezone() if dt.tzinfo is None else dt


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _metric(m) -> Metric:
    """快取裡的一列 → Metric；型別不對（檔案被改壞）就丟 ValueError，這個網站當成沒有快取。"""
    if not isinstance(m, dict) or not isinstance(m.get("label"), str) or not isinstance(m.get("value", ""), str):
        raise ValueError("快取的一列格式不對")
    out = Metric(**{k: v for k, v in m.items() if k in Metric.__dataclass_fields__})
    for f in ("ratio", "deadline_hours"):
        if getattr(out, f) is not None and not _num(getattr(out, f)):
            raise ValueError(f"快取的 {f} 不是數字")
    if out.slices:
        if not isinstance(out.slices, list) or not all(
                isinstance(s, (list, tuple)) and len(s) == 2 and isinstance(s[0], str) and _num(s[1])
                for s in out.slices):
            raise ValueError("快取的圓餅圖資料格式不對")
        out.slices = [tuple(s) for s in out.slices]
    if not isinstance(out.hint, str):
        raise ValueError("快取的說明不是文字")
    return out


def cached_result(key: str, now: Optional[datetime] = None, why: str = "") -> Optional[ProviderResult]:
    """把上次成功讀取的資料做成一張「Stale」結果；沒有快取（或這個網站的快取壞掉）就回傳 None。

    每個網站各自檢查：一個網站的快取被改壞，只有它要重新讀，其他網站照常顯示、程式也照常啟動。"""
    try:
        return _cached_result(key, now, why)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return None


def _cached_result(key: str, now: Optional[datetime], why: str) -> Optional[ProviderResult]:
    entry = load_all().get(key)
    if not entry or not isinstance(entry, dict):
        return None
    fetched = _aware(datetime.fromisoformat(entry["fetched_at"]))
    metrics = [_metric(m) for m in entry.get("metrics", [])]
    now = _aware(now or datetime.now())
    age_h = max(0.0, (now - fetched).total_seconds() / 3600)
    expired = 0
    for m in metrics:
        if m.deadline_hours is not None:  # 到期倒數要扣掉經過的時間，文字也跟著重算
            was = m.deadline_hours
            m.deadline_hours = max(0.0, m.deadline_hours - age_h)
            expired += _refresh_countdown(m, was)
    res = ProviderResult(entry.get("provider", key), metrics=metrics, fetched_at=fetched)
    prov = dict(entry["provenance"]) if isinstance(entry.get("provenance"), dict) else {}
    prov["cached"] = True
    res.raw = {"plan": entry.get("plan", ""), "provenance": prov}
    if isinstance(entry.get("merged_into"), str) and entry["merged_into"]:
        res.raw["merged_into"] = entry["merged_into"]
    if isinstance(entry.get("free_resets"), int) and not isinstance(entry.get("free_resets"), bool):
        # 讀取之後已經過期的重設券不能再算可用
        count = max(0, entry["free_resets"] - expired)
        res.raw["free_resets"] = count
        for m in metrics:
            if m.label == RESETS_LABEL:
                m.value = f"可用 {count} 次"
                m.hint = "" if count else "目前沒有可用的重設"
    res.notes.append((why + "以下是上次成功讀取的資料，數字可能已經變了，僅供參考。").strip())
    return res


RESETS_LABEL = "🔄 免費重設"  # 和 web_reader.RESETS_LABEL 一樣（web_reader 會匯入本模組，不能反過來匯入）
_LEFT_RE = re.compile(r"剩 (?:\d+ 天(?: \d+ 小時)?|\d+ 小時|\d+ 分鐘)")


def _left(hours: float) -> str:
    if hours < 1:
        return f"剩 {max(1, round(hours * 60))} 分鐘"
    d, h = divmod(int(hours), 24)
    return f"剩 {d} 天 {h} 小時" if d and h else f"剩 {d} 天" if d else f"剩 {h} 小時"


def _refresh_countdown(m: Metric, was: float) -> int:
    """把「剩 2 天 18 小時」改成現在的倒數；讀取之後才過期的寫「已過期」。回傳 1＝這一列剛過期的重設券。"""
    gone = was > 0 and m.deadline_hours <= 0
    for attr in ("value", "hint"):
        text = getattr(m, attr) or ""
        if _LEFT_RE.search(text):
            new = "已過期" if gone else _LEFT_RE.sub(_left(m.deadline_hours), text, count=1)
            if not gone and m.deadline_hours > 72:
                new = new.replace("，快過期了", "")
            setattr(m, attr, new)
    return int(gone and m.label.startswith("　└") and (m.value or "").endswith("到期"))


def age_text(fetched: datetime, now: Optional[datetime] = None) -> str:
    secs = max(0, int((_aware(now or datetime.now()) - _aware(fetched)).total_seconds()))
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
    age_min = (_aware(now or datetime.now()) - _aware(res.fetched_at)).total_seconds() / 60
    if prov.get("cached"):
        return "Stale：舊資料，僅供參考", "#B06000"
    if age_min >= STALE_MINUTES:
        return "Stale：太久沒更新", "#B06000"
    if res.errors:
        return "讀取失敗", "#D93025"
    return "Live", "#1E8E3E"
