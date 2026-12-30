"""設定檔與金鑰存取。

一般設定存在 %APPDATA%\\AIQuotaMonitor\\config.json；
金鑰存在 Windows 認證管理員（透過 keyring），不會寫進設定檔。
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

try:
    import keyring
    from keyring.errors import KeyringError, PasswordDeleteError
except ImportError:  # pragma: no cover
    keyring = None
    KeyringError = Exception
    PasswordDeleteError = Exception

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


def config_dir(create: bool = True) -> Path:
    """設定資料夾。只是要讀檔時傳 create=False：唯讀環境、權限受限的帳號也不會因為建資料夾失敗而當掉。"""
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "AIQuotaMonitor"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def config_path(create: bool = True) -> Path:
    return config_dir(create) / "config.json"


def _merge(default: dict, loaded: dict) -> dict:
    out = json.loads(json.dumps(default))  # 深複製：之後修改設定不會改到 DEFAULT_SETTINGS
    for k, v in loaded.items():
        if isinstance(default.get(k), dict):
            # 預設是一組設定、檔案裡卻不是（null、[]、文字）：用預設值，不讓後面的程式出錯
            out[k] = _merge(default[k], v) if isinstance(v, dict) else out[k]
        else:
            out[k] = v
    return out


# 設定檔讀取有問題時的說明（主視窗啟動後顯示一次）；PROTECT＝原檔還沒備份好，自動儲存一律跳過，免得蓋掉原本的設定
LOAD_PROBLEM = ""
PROTECT = False


def _clean(settings: dict) -> dict:
    """檔案裡被改壞的小地方（某個網站的設定是 null 或文字）：丟掉那一項、用預設，不讓後面的程式出錯。"""
    web = settings.get("web")
    if isinstance(web, dict):
        for sec in ("sites", "weekly_reset", "monthly_reset"):
            if isinstance(web.get(sec), dict):
                web[sec] = {k: v for k, v in web[sec].items() if isinstance(v, dict)}
    return settings


def _backup(p: Path) -> Optional[Path]:
    dst = p.with_name(f"config.json.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
    try:
        shutil.copy2(p, dst)
        return dst
    except OSError:
        return None


def load_settings() -> dict:
    """讀設定。檔案不存在才當成第一次使用；讀不到或壞掉時保留原檔（先備份），不會被預設值蓋掉。"""
    global LOAD_PROBLEM, PROTECT
    LOAD_PROBLEM, PROTECT = "", False
    defaults = json.loads(json.dumps(DEFAULT_SETTINGS))
    p = config_path(create=False)
    if not p.exists():
        return defaults
    text = None
    for i in range(3):  # 防毒軟體、另一個程式剛好在寫：等一下再讀
        try:
            text = p.read_text(encoding="utf-8")
            break
        except OSError:
            time.sleep(0.2 * (i + 1))
    if text is None:
        LOAD_PROBLEM = "讀不到設定檔（可能被其他程式鎖住），這次用預設設定；為了不蓋掉原本的設定，自動儲存會先跳過。"
        PROTECT = True
        defaults["help_shown"] = True
        return defaults
    try:
        raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("不是一組設定")
        schema = raw.get("schema", 1)
        schema = schema if isinstance(schema, int) and not isinstance(schema, bool) else 1
        return _migrate(_clean(_merge(DEFAULT_SETTINGS, raw)), schema)
    except (ValueError, TypeError, AttributeError, KeyError):
        bak = _backup(p)
        if bak:
            LOAD_PROBLEM = f"設定檔損壞，已備份到 {bak.name}（同一個資料夾），這次用預設設定。"
        else:
            LOAD_PROBLEM = "設定檔損壞、也無法備份，這次用預設設定；為了不蓋掉原本的設定，自動儲存會先跳過。"
            PROTECT = True
        defaults["help_shown"] = True  # 不是第一次使用：不要跳出說明、也不要因此自動存檔
        return defaults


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


def atomic_write(path: Path, text: str) -> None:
    """先寫到暫存檔（檔名帶程式和執行緒編號）再取代：寫到一半當機或斷電，原本的檔案不會只剩一半。"""
    tmp = path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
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


def save_settings(settings: dict, force: bool = False) -> None:
    """寫回設定檔（atomic_write）。

    設定檔讀不到或壞掉、又沒備份成功（PROTECT）時，自動儲存（視窗位置、更新檢查時間…）一律跳過；
    只有使用者在設定視窗按「儲存」（force=True）才寫回。"""
    global PROTECT
    if PROTECT and not force:
        return
    atomic_write(config_path(), json.dumps(settings, ensure_ascii=False, indent=2))
    PROTECT = False  # 已經用使用者確認過的內容寫回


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
        try:
            keyring.set_password(SERVICE, key, value)
        except KeyringError as exc:
            raise RuntimeError(f"Windows 認證管理員沒有存下 {key}（{type(exc).__name__}）。") from None
        return
    try:
        keyring.delete_password(SERVICE, key)
        return
    except PasswordDeleteError:
        pass  # 通常是本來就沒有這筆：下面再確認一次
    except KeyringError as exc:
        raise RuntimeError(f"Windows 認證管理員刪不掉 {key}（{type(exc).__name__}）：金鑰可能還在。") from None
    # 刪除失敗時，只有確定已經不存在才算成功；讀不到（權限、後端壞掉）就不能說已刪除
    try:
        still = keyring.get_password(SERVICE, key)
    except KeyringError as exc:
        raise RuntimeError(f"無法確認 {key} 是否已從 Windows 認證管理員刪除（{type(exc).__name__}）。") from None
    if still:
        raise RuntimeError(f"Windows 認證管理員刪不掉 {key}：金鑰還在。")


def get_secrets(provider: str, include_env: bool = True) -> dict:
    from .providers.base import remember_secret

    out = {f: get_secret(provider, f, include_env) for f in SECRET_FIELDS}
    for value in out.values():
        remember_secret(value)  # 之後的錯誤訊息都會遮掉這個金鑰
    return out
