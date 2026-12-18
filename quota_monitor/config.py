"""設定檔與金鑰存取。

一般設定存在 %APPDATA%\\AIQuotaMonitor\\config.json；
金鑰存在 Windows 認證管理員（透過 keyring），不會寫進設定檔。
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

try:
    import keyring
    from keyring.errors import KeyringError
except ImportError:  # pragma: no cover
    keyring = None
    KeyringError = Exception

# 程式已改名為 AI Usage Dashboard，但存放位置與認證管理員的服務名稱保留舊名 AIQuotaMonitor：
# 改了會讓舊使用者的金鑰、設定、已載入的擴充功能路徑全部找不到。
SERVICE = "AIQuotaMonitor"
SECRET_FIELDS = ("api_key", "admin_key")

SCHEMA = 11  # 11：拿掉 Cursor（用量頁轉到 Grok，沒有自己的額度）；10：Grok／Higgsfield 重設時間不再有預設值（舊使用者保留原本的）；9：Claude 用量改在設定視窗（/new#settings/usage）； 8：Manus 改開「用量與計費」； 7：Google Flow 每日＋每月點數、Higgsfield 每月重設；6：Higgsfield 每月點數改為 1000；2：API 只保留 DeepSeek、改用 Chrome；3：預設用擴充功能；4、5：ChatGPT 改讀用量頁

DEFAULT_SETTINGS = {
    "schema": SCHEMA,
    "refresh_minutes": 15,
    "help_shown": False,
    "check_updates": True,  # 啟動時（最多一天一次）向 GitHub 查有沒有新版，只提示不自動安裝
    "last_update_check": 0,
    "providers": {
        "deepseek": {"enabled": True},
        "typesafe": {"enabled": True},
        "poe": {"enabled": True},
    },
    "web": {
        "consent": False,
        "mode": "extension",  # "extension"：平常的瀏覽器＋擴充功能；"profile"：專用瀏覽器設定檔
        "browser": "chrome",
        "headless": False,
        "sites": {},  # {key: {"enabled": bool, "url": str}}；空的就用 web_reader.DEFAULT_SITES
        # 網頁只寫日期、沒寫時間的每週重設：{key: {"weekday": 0~6（0＝週一）, "time": "HH:MM"}}
        # 每個帳號依訂閱時間不同：預設空白，由使用者在「設定 → 網頁讀取」填
        "weekly_reset": {},
        # 只顯示剩餘點數的網站：方案每月總點數，用來算出已使用的比例
        "credit_totals": {"higgsfield": 1000, "flow": 1000},
        # 每天另外送的點數（Google AI Pro：Flow 每天 50 點＋每月 1,000 點）
        "credit_daily": {"flow": 50},
        # 網頁沒寫重設時間的點數制網站：每月幾號幾點重設（本機時間）
        "monthly_reset": {},
    },
}

# 讓使用者也能用環境變數提供金鑰（優先於認證管理員）
ENV_VARS = {
    ("deepseek", "api_key"): "DEEPSEEK_API_KEY",
    ("typesafe", "api_key"): "TYPESAFE_API_KEY",
    ("poe", "api_key"): "POE_API_KEY",
}


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "AIQuotaMonitor"
    d.mkdir(parents=True, exist_ok=True)
    return d


def config_path() -> Path:
    return config_dir() / "config.json"


def _merge(default: dict, loaded: dict) -> dict:
    out = json.loads(json.dumps(default))  # 深複製：之後修改設定不會改到 DEFAULT_SETTINGS
    for k, v in loaded.items():
        if isinstance(default.get(k), dict):
            # 預設是一組設定、檔案裡卻不是（null、[]、文字）：用預設值，不讓後面的程式出錯
            out[k] = _merge(default[k], v) if isinstance(v, dict) else out[k]
        else:
            out[k] = v
    return out


def load_settings() -> dict:
    p = config_path()
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                schema = raw.get("schema", 1)
                return _migrate(_merge(DEFAULT_SETTINGS, raw), schema if isinstance(schema, int) else 1)
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            pass  # 設定檔壞掉：用預設值（不會覆寫，按「儲存」時才寫回）
    return json.loads(json.dumps(DEFAULT_SETTINGS))


# 舊版（schema 9 以前）的預設值：只用來讓已經在用的人升級後維持原樣，新安裝的不會有
_OLD_GROK_RESET = {"weekday": 4, "time": "01:13"}
_OLD_HIGGSFIELD_RESET = {"day": 27, "time": "02:19"}


def _migrate(settings: dict, schema: int) -> dict:
    if schema < 2:
        # 舊版的 Claude／ChatGPT／Grok API 卡片已移除；網頁讀取改用 Chrome
        settings["providers"] = {k: v for k, v in settings["providers"].items()
                                 if k in DEFAULT_SETTINGS["providers"]}
        settings["web"]["browser"] = "chrome"
        settings["help_shown"] = True  # 舊使用者不必再自動跳出說明
    if schema < 3:
        settings["web"]["mode"] = "extension"
    if schema < 5:
        chatgpt = settings["web"]["sites"].get("chatgpt")
        old = ("https://chatgpt.com/#settings", "https://chatgpt.com/codex/settings/usage", "")
        if chatgpt and chatgpt.get("url") in old:
            chatgpt["url"] = ""  # 空白＝使用新的預設網址
    if schema < 6:
        totals = settings["web"].setdefault("credit_totals", {})
        if totals.get("higgsfield") in (None, 1200):
            totals["higgsfield"] = 1000
    if schema < 7:
        web = settings["web"]
        web.setdefault("credit_totals", {}).setdefault("flow", 1000)
        web.setdefault("credit_daily", {}).setdefault("flow", 50)
        web.setdefault("monthly_reset", {}).setdefault("higgsfield", dict(_OLD_HIGGSFIELD_RESET))
    if schema < 8:
        manus = settings["web"]["sites"].get("manus")
        if manus and manus.get("url") in ("https://manus.im/app", "https://manus.im/app/"):
            manus["url"] = ""  # 空白＝使用新的預設網址（直接打開用量與計費）
    if schema < 9:
        claude = settings["web"]["sites"].get("claude")
        if claude and claude.get("url") in ("https://claude.ai/settings/usage", "https://claude.ai/settings/usage/"):
            claude["url"] = ""  # 空白＝使用新的預設網址
    if schema < 10:
        # 舊版把 Grok／Higgsfield 的重設時間寫成預設值、不一定有存進 config.json：照舊保留，升級後卡片不會突然變樣
        web = settings["web"]
        web.setdefault("weekly_reset", {}).setdefault("grok", dict(_OLD_GROK_RESET))
        web.setdefault("monthly_reset", {}).setdefault("higgsfield", dict(_OLD_HIGGSFIELD_RESET))
    if schema < 11:
        settings["web"]["sites"].pop("cursor", None)  # Cursor 已從網站清單拿掉
    settings["schema"] = SCHEMA
    return settings


def save_settings(settings: dict) -> None:
    """先寫到暫存檔再取代：寫到一半當機或斷電，原本的設定檔不會只剩一半。"""
    path = config_path()
    tmp = path.with_name(f"config.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        for i in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:  # Windows：另一個程式（aiud、防毒軟體）剛好在讀
                if i == 9:
                    raise
                time.sleep(0.05)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def get_secret(provider: str, field: str, include_env: bool = True) -> str:
    env = ENV_VARS.get((provider, field))
    if include_env and env and os.environ.get(env):
        return os.environ[env]
    if keyring is None:
        return ""
    try:
        return keyring.get_password(SERVICE, f"{provider}.{field}") or ""
    except KeyringError:
        return ""


def set_secret(provider: str, field: str, value: str) -> None:
    if keyring is None:
        raise RuntimeError("未安裝 keyring 套件，無法安全儲存金鑰。")
    key = f"{provider}.{field}"
    if value:
        keyring.set_password(SERVICE, key, value)
    else:
        try:
            keyring.delete_password(SERVICE, key)
        except KeyringError:
            pass


def get_secrets(provider: str, include_env: bool = True) -> dict:
    from .providers.base import remember_secret

    out = {f: get_secret(provider, f, include_env) for f in SECRET_FIELDS}
    for value in out.values():
        remember_secret(value)  # 之後的錯誤訊息都會遮掉這個金鑰
    return out
