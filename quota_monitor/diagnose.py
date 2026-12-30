"""讀不到用量時的「主動診斷」：分辨是哪一種問題，給明確的修復步驟；並算出每張卡片的健康燈號。

診斷種類：
- login     未登入／登入過期（被導到登入頁，或頁面只有登入按鈕）
- bot       被人機驗證擋住（Cloudflare「Just a moment」、CAPTCHA、異常流量）
- selector  頁面有載入，但找不到用量（網站改版、規則失效、要點的選單找不到）
- load      頁面沒載入完成（空白頁、逾時、擴充功能錯誤）
判斷用的文字規則在 site_rules.json 的 diagnose（可熱修補）。
"""
from __future__ import annotations

import re
from typing import Optional

from .providers.base import ProviderResult

KINDS = {
    "login": ("🔐", "未登入或登入已過期"),
    "bot": ("🤖", "被網站的人機驗證擋住"),
    "selector": ("🧩", "頁面有開，但找不到用量（網站可能改版）"),
    "load": ("⏳", "頁面沒有載入完成"),
    "ext_old": ("🔄", "擴充功能是舊版，需要重新載入"),
}

# 健康燈號：(顏色, 文字)
HEALTH = {
    "ok": ("#1E8E3E", "正常"),
    "warn": ("#F9AB00", "注意"),
    "bad": ("#D93025", "異常"),
    "idle": ("#BDC1C6", "未讀取"),
}


def _re(pattern: str) -> Optional[re.Pattern]:
    try:
        return re.compile(pattern, re.I | re.M) if pattern else None
    except re.error:
        return None


def _has_usage(res: ProviderResult) -> bool:
    from .providers.base import has_real_usage
    return has_real_usage(res)


def diagnose(res: ProviderResult, key: str, rules: dict, mode: str = "extension") -> Optional[dict]:
    """讀取成功（有用量、沒有錯誤）或已判斷為免費方案就回傳 None；否則回傳 {kind, title, fix, detail}。"""
    raw = res.raw if isinstance(res.raw, dict) else {}
    if raw.get("system_event"):
        return None  # 按了停止、擴充功能沒裝／忙碌／配對錯誤：不是網站的問題，不診斷網站
    if raw.get("plan") == "free" and not res.errors:
        return None
    if _has_usage(res) and not res.errors:
        return None
    text = str(raw.get("page_text", ""))
    title = str(raw.get("title", ""))
    final_url = str(raw.get("final_url", ""))
    log = str(raw.get("click_log", ""))
    errors = " ".join(res.errors)
    diag = rules.get("diagnose", {}) if isinstance(rules, dict) else {}
    head = (title + "\n" + text[:3000])
    browser = "Chrome" if mode == "extension" else "專用瀏覽器"
    login_btn = "「登入」" if mode == "profile" else "卡片上的「登入」（會用你平常的 Chrome 打開）"

    def out(kind: str, fix: str, detail: str = "") -> dict:
        icon, name = KINDS[kind]
        return {"kind": kind, "icon": icon, "title": name, "fix": fix, "detail": detail}

    # 1) 人機驗證：最先判斷（驗證頁很短，也常常有「登入」字樣）
    if (bot := _re(diag.get("bot_text", ""))) and (m := bot.search(head)):
        return out("bot", f"在 {browser} 打開這個網站，完成畫面上的驗證（例如勾選「我不是機器人」），"
                          "看到正常頁面後再按「讀取」。短時間內不要一直重讀，等幾分鐘再試。",
                   f"頁面出現「{m.group(0)[:30]}」")
    # 2) 未登入
    login_url = _re(rules.get("login_url", "")) if isinstance(rules, dict) else None
    offsite = "其他網域" in errors
    login_err = "尚未登入" in errors
    login_text = _re(diag.get("login_text", ""))
    short_login = (login_text is not None and len(text) < 2500 and not _has_usage(res)
                   and login_text.search(text[:2500]) is not None)
    if offsite or login_err or (login_url and login_url.search(final_url)) or short_login:
        why = ("被導向到其他網域（通常是登入頁）" if offsite else
               f"停在登入網址：{final_url[:80]}" if login_url and login_url.search(final_url) else
               "頁面只有登入按鈕")
        return out("login", f"按{login_btn}，在網站登入後再按「讀取」。"
                            "如果你平常的 Chrome 有好幾個設定檔，要在裝了擴充功能的那一個登入。", why)
    # 3) 沒載入
    if "擴充功能是舊版" in errors:
        return out("ext_old", "到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入，再按「讀取」。",
                   errors[:120])
    if "擴充功能讀取失敗" in errors:
        return out("load", "再按一次「讀取」；如果一直失敗，關掉 Chrome 重開後再試。", errors[:120])
    if len(text.strip()) < 80:
        return out("load", f"在 {browser} 手動打開這個網站，看看是否正常顯示（網路、網站是否當機）；正常的話再按「讀取」。",
                   "讀到的頁面幾乎是空白" + (f"（{final_url[:60]}）" if final_url else ""))
    # 4) 有頁面、沒用量：選擇器／解析失效
    miss = re.findall(r"([^；]*?)：找不到（", log)
    detail = ("要點的選單找不到：" + "、".join(miss[:3])) if miss else "頁面文字裡沒有可辨識的用量數字"
    rv = raw.get("rules_version")
    if rv is not None:
        detail += f"（網站規則第 {rv} 版）"
    return out("selector", "網站可能改版了：先按上方「⋯ 工具」→「🛠 網站規則」→「檢查更新」，再按「讀取」。"
                           "還是不行，按「詳細」把讀到的頁面文字回報給開發者（記得先刪掉名字、email）。", detail)


def health(res: Optional[ProviderResult], is_web: bool, stale: bool = False) -> str:
    """卡片的健康燈號：ok／warn／bad／idle。"""
    if res is None:
        return "idle"
    raw = res.raw if isinstance(res.raw, dict) else {}
    if not is_web:
        return {"ok": "ok", "partial": "warn", "error": "bad", "empty": "idle", "disabled": "idle"}.get(res.status, "warn")
    prov = raw.get("provenance", {}) or {}
    if raw.get("system_event") == "cancelled" and not prov.get("cached"):
        return "idle"  # 按了停止、又沒有舊資料：等於沒讀
    if prov.get("cached"):
        return "warn"  # 這次讀不到，顯示的是舊資料
    if raw.get("diagnosis") or res.errors:
        return "bad"
    if raw.get("plan") == "free" and not _has_usage(res):
        return "ok"
    if not _has_usage(res):
        return "bad"
    if stale or prov.get("level") == "low":
        return "warn"
    return "ok"
