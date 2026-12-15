"""網頁讀取結果的後處理（視窗版和 aiud 共用同一份）。

步驟：網站專屬解析 → 被轉到別家網站 → 每週重設／每月點數／每月重設設定 → 方案 → 優惠 → 免費重設 → 資料來源 → 診斷 →
寫入快取（讀不到時改用上次成功的資料）。
"""
from __future__ import annotations

from typing import Optional

from . import diagnose, site_rules, web_cache, web_reader
from .providers.base import ProviderResult


def web_mode(settings: dict) -> str:
    return settings["web"].get("mode") or "extension"


def site_tuple(settings: dict, key: str) -> tuple[str, str, str]:
    """(key, 名稱, 網址)：網址可在設定裡改（例如 Notebook 用 ?authuser=1）。"""
    site = web_reader.DEFAULT_SITES[key]
    url = settings["web"]["sites"].get(key, {}).get("url") or site["url"]
    return key, site["name"], url


def enabled_sites(settings: dict) -> list[str]:
    sites_cfg = settings["web"]["sites"]
    return [k for k in web_reader.DEFAULT_SITES if sites_cfg.get(k, {}).get("enabled", True)]


def finish_web_result(res: ProviderResult, key: str, settings: dict,
                      save_cache: bool = True, lead_note: str = "") -> ProviderResult:
    """把擴充功能回傳的原始結果整理成卡片上的樣子；回傳最後要顯示的結果（可能是上次的快取）。

    lead_note：放在說明最前面的一句話（例如視窗版的「agy 指令讀取失敗，改用瀏覽器讀取」）。
    """
    web = settings["web"]
    mode = web_mode(settings)
    parsed = web_reader.apply_site_parser(res, key)
    web_reader.apply_redirect(res, key)
    wr = web.get("weekly_reset", {}).get(key)
    if wr and wr.get("time"):
        try:
            web_reader.apply_weekly_reset(res, int(wr.get("weekday", 0)), wr["time"])
        except (ValueError, TypeError):
            pass
    total = web.get("credit_totals", {}).get(key)
    if total:
        try:
            daily = web.get("credit_daily", {}).get(key) or 0
            web_reader.apply_credit_total(res, float(total), float(daily))
        except (ValueError, TypeError):
            pass
    mr = web.get("monthly_reset", {}).get(key)
    if mr and mr.get("day") and mr.get("time"):
        try:
            web_reader.apply_monthly_reset(res, int(mr["day"]), mr["time"])
        except (ValueError, TypeError):
            pass
    if lead_note:
        res.notes.insert(0, lead_note)
    plan = web["sites"].get(key, {}).get("plan", "")
    web_reader.apply_plan(res, key, plan)
    web_reader.apply_offers(res, key)
    web_reader.apply_page_extras(res, key)
    web_reader.apply_free_resets(res)
    res.raw["provenance"] = web_cache.describe(res, key, mode, parsed)
    res.notes = [n for n in res.notes if "從頁面文字自動擷取" not in n]
    diag = diagnose.diagnose(res, key, site_rules.load(), mode)
    if diag:
        res.raw["diagnosis"] = diag
        res.notes = [n for n in res.notes if "找不到額度相關的文字" not in n]
    if web_cache.is_good(res):
        if save_cache:
            problem = web_cache.save(key, res)
            if problem:
                res.notes.append(problem + "（這次的數字照常顯示，但下次讀不到時沒有備用資料）")
    elif res.errors or not res.metrics:
        reason = (res.errors or res.notes or ["讀不到用量"])[0]
        stale: Optional[ProviderResult] = web_cache.cached_result(key, why=f"這次讀取失敗（{reason[:60]}）。")
        if stale is not None:
            stale.errors = list(res.errors)
            stale.raw["last_attempt"] = res.raw  # 「詳細」裡看得到這次讀到什麼（只在記憶體，不寫進快取）
            if diag:
                stale.raw["diagnosis"] = diag
            res = stale
    return res
