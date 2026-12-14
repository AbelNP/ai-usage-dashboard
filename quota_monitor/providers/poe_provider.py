"""Poe 點數查詢：GET https://api.poe.com/usage/current_balance（Poe API 金鑰，poe.com/api/keys 建立）。

另外讀最近的點數紀錄（/usage/points_history），算出今天和最近 30 天用掉多少點。
網址和欄位參考 CodexBar（github.com/steipete/CodexBar，MIT 授權）的 Poe 外掛；查詢不會花費點數。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import requests

from .base import Metric, ProviderResult, bad_key

NAME = "Poe"
BASE = "https://api.poe.com"
DASHBOARD = "https://poe.com/api/keys"
HISTORY_PAGES = 5  # 最多讀 5 頁（每頁 100 筆）


def _number(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _when(value):
    """紀錄的時間：秒、毫秒、微秒或 ISO 字串 → 有時區的 datetime。"""
    n = _number(value)
    try:
        if n is not None:
            if n > 1e14:
                n /= 1_000_000
            elif n > 1e11:
                n /= 1000
            return datetime.fromtimestamp(n, tz=timezone.utc)
        if isinstance(value, str) and value.strip():
            t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    return None


def fetch(settings: dict, secrets: dict) -> ProviderResult:
    res = ProviderResult(NAME)
    api_key = (secrets.get("api_key") or "").strip()
    if not api_key:
        res.notes.append("尚未設定金鑰：請在「設定」填入 Poe API 金鑰（poe.com/api/keys 建立）。")
        return res
    if bad_key(api_key):
        res.errors.append(bad_key(api_key))
        return res
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json", "User-Agent": "AIUsageDashboard"}

    def balance_section() -> None:
        r = requests.get(f"{BASE}/usage/current_balance", headers=headers, timeout=30)
        r.raise_for_status()
        body = r.json()
        res.raw["balance"] = body
        balance = _number(body.get("current_point_balance"))
        if balance is None:
            res.notes.append("回應中沒有點數餘額。")
            return
        res.metrics.append(Metric("剩餘點數", f"{balance:,.0f} 點"))

    def history_section() -> None:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=30)
        today = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        used_30d = used_today = 0.0
        count = 0
        cursor = None
        for _ in range(HISTORY_PAGES):
            params = {"limit": 100}
            if cursor:
                params["starting_after"] = cursor
            r = requests.get(f"{BASE}/usage/points_history", headers=headers, params=params, timeout=30)
            r.raise_for_status()
            body = r.json()
            rows = body.get("data") or body.get("items") or body.get("results") or []
            oldest = None
            for row in rows:
                if not isinstance(row, dict):
                    continue
                t = _when(row.get("creation_time") or row.get("timestamp") or row.get("created_at"))
                if t is None:
                    continue
                oldest = t if oldest is None or t < oldest else oldest
                if t < cutoff:
                    continue
                pts = max(0.0, _number(row.get("cost_points") or row.get("points") or row.get("point_cost")) or 0.0)
                used_30d += pts
                count += 1
                if t >= today:
                    used_today += pts
            cursor = body.get("next_cursor") or (
                rows[-1].get("query_id") if body.get("has_more") and rows and isinstance(rows[-1], dict) else None)
            if not cursor or (oldest is not None and oldest < cutoff):
                break
        res.raw["history"] = {"count_30d": count, "used_30d": used_30d, "used_today": used_today}
        res.metrics.append(Metric("今天用掉", f"{used_today:,.0f} 點"))
        res.metrics.append(Metric("最近 30 天用掉", f"{used_30d:,.0f} 點", hint=f"{count} 次使用"))

    res.section("點數餘額", balance_section)
    if res.metrics:
        res.section("點數紀錄", history_section)
    return res
