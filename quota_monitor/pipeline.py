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
    elif needs_reread(res):
        # 讀取失敗、空白、或只有手動填的方案沒有用量：有上次的資料就顯示上次的（標示為舊資料）
        reason = (res.errors or [n for n in res.notes if "上次" not in n] or ["讀不到用量"])[0]
        why = "" if res.raw.get("system_event") == "cancelled" else f"這次讀取失敗（{reason[:60]}）。"
        stale: Optional[ProviderResult] = web_cache.cached_result(key, why=why)
        if stale is not None:
            stale.errors = list(res.errors)
            stale.raw["last_attempt"] = res.raw  # 「詳細」裡看得到這次讀到什麼（只在記憶體，不寫進快取）
            if res.raw.get("system_event"):
                stale.raw["system_event"] = res.raw["system_event"]
            if diag:
                stale.raw["diagnosis"] = diag
            res = stale
    return res


def needs_reread(res: ProviderResult) -> bool:
    """這次算不算「沒讀到」：有錯誤、有診斷（未登入、人機驗證、改版、空白頁）、只能顯示上次的快取、
    或只有方案名稱和依設定推算的重設時間（沒有真的讀到用量）。免費方案、併入他家、正常讀到的用量都不算。
    視窗版的「↻ 重讀失敗的」和 aiud 的 failed／結束碼都用這一個規則。"""
    raw = res.raw if isinstance(res.raw, dict) else {}
    if res.errors or raw.get("diagnosis") or (raw.get("provenance") or {}).get("cached"):
        return True
    if raw.get("plan") == "free" or raw.get("merged_into"):
        return False
    return not any(m.label not in web_cache.DERIVED_LABELS for m in res.metrics)


class ReadProgress:
    """一次「讀取」的進度（視窗版狀態列用）：讀完幾個、哪幾個失敗、還在讀哪幾個。"""

    def __init__(self) -> None:
        self.keys: list[str] = []
        self.done: list[str] = []
        self.failed: list[str] = []
        self.carried: list[str] = []  # 之前沒讀到、這次沒有重讀的網站（單張重讀時不要把它們忘掉）
        self.stopped = False

    def start(self, keys: list[str]) -> None:
        old = [k for k in self.carried + self.failed + self.pending() if k not in keys]
        self.carried = list(dict.fromkeys(old))
        self.keys, self.done, self.failed, self.stopped = list(keys), [], [], False

    def all_failed(self) -> list[str]:
        """「↻ 重讀失敗的」要重讀的網站：這次沒讀到的，加上之前沒讀到、還沒重讀的。"""
        return list(dict.fromkeys(self.carried + self.failed))

    def add(self, keys: list[str]) -> None:
        """讀取途中又加進來的網站（例如 agy 指令失敗，改用瀏覽器補讀 Antigravity）。"""
        self.keys += [k for k in keys if k not in self.keys]

    def record(self, key: str, res: ProviderResult) -> None:
        if key not in self.keys or key in self.done:
            return
        self.done.append(key)
        if needs_reread(res):
            self.failed.append(key)

    def pending(self) -> list[str]:
        return [k for k in self.keys if k not in self.done]

    def running_text(self, name) -> str:
        """「網頁讀取中：已完成 3／14（失敗 1）。還在讀：Claude、Gemini 等 11 個」"""
        text = f"網頁讀取中：已完成 {len(self.done)}／{len(self.keys)}"
        if self.failed:
            text += f"（失敗 {len(self.failed)}）"
        left = self.pending()
        if left:
            shown = "、".join(name(k) for k in left[:3])
            text += f"。還在讀：{shown}" + (f" 等 {len(left)} 個" if len(left) > 3 else "")
        return text + "。"

    def summary_text(self, name) -> str:
        """讀完之後：有失敗或按了停止才有字，否則空字串。"""
        parts = []
        if self.stopped:
            parts.append(f"已停止讀取（讀完 {len(self.done) - len(self.failed)} 個）")
        failed = self.all_failed()
        if failed:
            parts.append(f"沒讀到：{'、'.join(name(k) for k in failed)}，可按「↻ 重讀失敗的」")
        return "。".join(parts) + "。" if parts else ""
