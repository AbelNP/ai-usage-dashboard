"""檢查新版本：向 GitHub 查這個專案最新的正式版（Release）。

- 只讀取公開的版本資訊，不送出任何使用者資料，也不自動下載或安裝。
- 有新版時，程式只顯示提示；按下去才用瀏覽器打開下載頁。
- 設定裡可以關閉；預設最多一天查一次。
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Optional

from . import __version__

REPO = "AbelNP/ai-usage-dashboard"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases/latest"
CHECK_INTERVAL = 24 * 3600
MAX_BYTES = 512 * 1024


class NoReleaseYet(Exception):
    """GitHub 上還沒有發佈任何正式版（latest release 回 404）。"""


@dataclass
class Release:
    version: str
    url: str


def version_tuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


def is_newer(latest: str, current: str = __version__) -> bool:
    lt = version_tuple(latest)
    return bool(lt) and lt > version_tuple(current)


def _safe_url(url) -> str:
    # 只打開這個專案自己的 GitHub 頁面
    prefix = f"https://github.com/{REPO}/"
    return url if isinstance(url, str) and url.startswith(prefix) else RELEASES_URL


def parse(data) -> Optional[Release]:
    if not isinstance(data, dict) or data.get("draft") or data.get("prerelease"):
        return None
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not version_tuple(tag):
        return None
    return Release(tag.lstrip("vV"), _safe_url(data.get("html_url")))


def _fetch(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ai-usage-dashboard-update-check",
                                               "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310（固定的 https 網址）
            return resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # 專案存在，但還沒有任何正式版
            raise NoReleaseYet() from exc
        raise


def latest_release(fetch: Callable[[str, float], bytes] = _fetch, timeout: float = 10) -> Optional[Release]:
    raw = fetch(API_URL, timeout)
    if len(raw) > MAX_BYTES:
        raise ValueError("版本資訊太大")
    data = json.loads(raw.decode("utf-8"))
    rel = parse(data)
    if rel is None and not (isinstance(data, dict) and (data.get("draft") or data.get("prerelease"))):
        # 「最新正式版」不會是草稿或預覽版：讀不到版本號就是回應有問題（被擋、格式改了），
        # 當成檢查失敗，不能說「已是最新版」，也不能清掉原本的新版提示
        raise ValueError("GitHub 回傳的版本資訊格式不對（找不到版本號）")
    return rel


def remembered(settings: dict) -> Optional[Release]:
    """上次檢查查到、比目前新的版本（存在設定裡）：啟動時直接顯示提示，不用再連 GitHub。"""
    if not settings.get("check_updates", True):
        return None
    info = settings.get("latest_release")
    if not isinstance(info, dict):
        return None
    version, url = str(info.get("version") or ""), info.get("url")
    return Release(version, _safe_url(url)) if is_newer(version) else None


def remember(settings: dict, rel: Optional[Release]) -> None:
    """記下這次查到的最新版（沒有新版就清掉）。"""
    if rel and is_newer(rel.version):
        settings["latest_release"] = {"version": rel.version, "url": rel.url}
    else:
        settings.pop("latest_release", None)


def due(settings: dict, now: Optional[float] = None) -> bool:
    """自動檢查：有開啟、而且距離上次檢查超過一天。"""
    if not settings.get("check_updates", True):
        return False
    now = time.time() if now is None else now
    try:
        last = float(settings.get("last_update_check") or 0)
    except (TypeError, ValueError):
        last = 0
    return not (0 <= now - last < CHECK_INTERVAL)


def check(settings: dict, fetch: Callable[[str, float], bytes] = _fetch,
          now: Optional[float] = None) -> Optional[Release]:
    """查一次；有比目前新的正式版就回傳它。會更新 settings 裡的上次檢查時間（由呼叫端存檔）。"""
    rel = latest_release(fetch)  # 失敗會丟出例外：不記檢查時間，下次還會再查
    settings["last_update_check"] = int(time.time() if now is None else now)
    return rel if rel and is_newer(rel.version) else None
