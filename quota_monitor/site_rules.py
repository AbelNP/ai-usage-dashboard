"""網站規則（site_rules.json）：版本化的文字比對規則，網站改版時不用改程式就能「熱修補」。

規則放什麼：讀取時要等哪些字、要點哪些選單、怎麼判斷未登入或被人機驗證擋住。
只能是正規表示式和開關，不能放程式碼；擴充功能點按鈕時的安全限制（不點購買、升級、領取、登出）
寫死在擴充功能裡，規則改不掉。

用哪一份：
- 內建：quota_monitor/chrome_extension/site_rules.json（跟著程式和擴充功能一起發行）
- 修補：%APPDATA%\\AIQuotaMonitor\\site_rules.json（按「🛠 網站規則 → 檢查更新」下載，或手動放進去）
  版本號（version）比內建的新才會用；程式更新後內建的比較新，舊的修補檔就自動不用了。
每次讀取，程式會把目前用的規則送給擴充功能，所以更新規則後不必重新載入擴充功能。
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from . import __version__, config

FORMAT = 1
# 只從這個專案的公開 GitHub 下載（只有按「檢查更新」時才連線）
UPDATE_URL = ("https://raw.githubusercontent.com/AbelNP/ai-usage-dashboard/main/"
              "quota_monitor/chrome_extension/site_rules.json")
MAX_BYTES = 256 * 1024
MAX_PATTERN = 600
SITE_REGEX_KEYS = ("must", "expect", "done", "click_done")
SITE_FLAG_KEYS = ("strict", "bg_reload_first", "menu")


def bundled_path() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "quota_monitor" / "chrome_extension" / "site_rules.json"


def override_path(create: bool = True) -> Path:
    return config.config_dir(create) / "site_rules.json"


def _version_tuple(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:3])


# 只有一邊認得、或兩邊意思不同的正規表示式寫法（擴充功能 lib/rules.js 的 RULE_NOT_SHARED 是同一份）：規則會同時給兩邊用，這些一律不收
_PY_ONLY_REGEX = re.compile(r"\(\?P[<=]|\(\?#|\(\?[aiLmsux-]+[):]|\(\?>|\\[AZz]|[*+?}][+]|\(\?<(?![=!])")


def _check_regex(where: str, pattern) -> None:
    if not isinstance(pattern, str) or len(pattern) > MAX_PATTERN:
        raise ValueError(f"{where} 必須是 {MAX_PATTERN} 字以內的文字")
    try:
        re.compile(pattern, re.I)
    except re.error as exc:
        raise ValueError(f"{where} 不是正確的正規表示式：{exc}") from exc
    if _PY_ONLY_REGEX.search(pattern):
        raise ValueError(f"{where} 用了擴充功能（JavaScript）不支援的寫法（例如 (?P<名稱>…)、(?i)、\\A、\\Z）")


def validate(data) -> dict:
    """檢查規則檔；不對就丟出 ValueError（說明哪裡不對）。"""
    if not isinstance(data, dict):
        raise ValueError("規則檔不是 JSON 物件")
    if data.get("format") != FORMAT:
        raise ValueError(f"規則檔格式 {data.get('format')!r} 不是這個版本的程式能用的（需要 {FORMAT}）")
    if not isinstance(data.get("version"), int) or isinstance(data["version"], bool) or data["version"] < 0:
        raise ValueError("version 必須是整數")
    if data.get("min_app") and _version_tuple(data["min_app"]) > _version_tuple(__version__):
        raise ValueError(f"這份規則需要 {data['min_app']} 以上的程式（目前 {__version__}），請先更新程式")
    if data.get("login_url") is not None:
        _check_regex("login_url", data["login_url"])
    diag = data.get("diagnose", {})
    if not isinstance(diag, dict):
        raise ValueError("diagnose 必須是物件")
    for k, v in diag.items():
        _check_regex(f"diagnose.{k}", v)
    sites = data.get("sites")
    if not isinstance(sites, dict):
        raise ValueError("sites 必須是物件")
    for key, s in sites.items():
        if not isinstance(s, dict):
            raise ValueError(f"sites.{key} 必須是物件")
        for k in SITE_REGEX_KEYS:
            if s.get(k) is not None:
                _check_regex(f"sites.{key}.{k}", s[k])
        for k in SITE_FLAG_KEYS:
            if s.get(k) is not None and not isinstance(s[k], bool):
                raise ValueError(f"sites.{key}.{k} 必須是 true／false")
        steps = s.get("click_steps")
        if steps is not None:
            if not isinstance(steps, list) or not 1 <= len(steps) <= 4:
                raise ValueError(f"sites.{key}.click_steps 必須是 1～4 個步驟")
            for i, st in enumerate(steps):
                if not isinstance(st, dict) or not (st.get("label") or st.get("text")):
                    raise ValueError(f"sites.{key}.click_steps[{i}] 要有 label 或 text")
                for k in ("label", "text", "icon"):
                    if st.get(k) is not None:
                        _check_regex(f"sites.{key}.click_steps[{i}].{k}", st[k])
        hover = s.get("hover")
        if hover is not None:
            if not isinstance(hover, dict):
                raise ValueError(f"sites.{key}.hover 必須是物件")
            for k in ("label", "wait"):
                _check_regex(f"sites.{key}.hover.{k}", hover.get(k))
        tab = s.get("tab")
        if tab is not None:
            # 讀完主畫面後再點一個分頁補讀（例如 Qwen 的「影片積分」）
            if not isinstance(tab, dict):
                raise ValueError(f"sites.{key}.tab 必須是物件")
            for k in ("text", "wait"):
                _check_regex(f"sites.{key}.tab.{k}", tab.get(k))
    return data


def _read(path: Path) -> Optional[dict]:
    try:
        return validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def load() -> dict:
    """目前要用的規則：修補檔比內建新就用修補檔。回傳的 dict 多一個 _origin（bundled／override）。"""
    bundled = _read(bundled_path()) or {"format": FORMAT, "version": 0, "sites": {}, "diagnose": {}}
    rules = dict(bundled, _origin="bundled")
    try:
        patch = _read(override_path(create=False))
    except OSError:
        patch = None  # 設定資料夾讀不到：用內建規則
    if patch and patch["version"] > bundled["version"]:
        rules = dict(patch, _origin="override")
    return rules


def for_extension() -> dict:
    """送給擴充功能的規則（拿掉程式內部用的欄位）。"""
    return {k: v for k, v in load().items() if not k.startswith("_")}


def summary(rules: Optional[dict] = None) -> str:
    r = rules or load()
    origin = "已套用更新（修補檔）" if r.get("_origin") == "override" else "程式內建"
    return f"網站規則 第 {r.get('version', 0)} 版（{r.get('updated', '日期不明')}，{origin}）"


def install(data: dict) -> None:
    """把一份規則存成修補檔（先檢查）。"""
    validate(data)
    config.atomic_write(override_path(), json.dumps(data, ensure_ascii=False, indent=2))


def reset() -> None:
    """刪掉修補檔，回到程式內建的規則。"""
    try:
        override_path().unlink()
    except FileNotFoundError:
        pass


def _download(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "ai-usage-dashboard-rules"})
    with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310（固定的 https 網址）
        data = resp.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("下載的規則檔太大")
    return data


def check_update(fetch: Callable[[str], bytes] = _download) -> tuple[bool, str]:
    """從專案的 GitHub 下載最新規則；比目前用的新就存起來。回傳（有沒有更新, 說明）。"""
    current = load()
    try:
        data = validate(json.loads(fetch(UPDATE_URL).decode("utf-8")))
    except ValueError as exc:
        return False, f"下載到的規則不能用：{exc}"
    except Exception as exc:  # noqa: BLE001（網路錯誤）
        return False, f"無法下載規則：{exc}"
    if data["version"] <= current.get("version", 0):
        return False, f"已經是最新的規則（第 {current.get('version', 0)} 版）。"
    install(data)
    return True, f"已更新到第 {data['version']} 版（{data.get('updated', '')}）。下次按「讀取」就會使用，不用重新載入擴充功能。"
