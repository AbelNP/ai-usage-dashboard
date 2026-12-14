"""DeepSeek API 餘額查詢：GET https://api.deepseek.com/user/balance（一般 API 金鑰即可）。"""
from __future__ import annotations

import requests

from .base import Metric, ProviderResult, bad_key

NAME = "DeepSeek"
BASE = "https://api.deepseek.com"
CURRENCY_SYMBOL = {"CNY": "¥", "USD": "$"}


def fmt_money(currency: str, value) -> str:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return f"{value} {currency}"
    return f"{CURRENCY_SYMBOL.get(currency, currency + ' ')}{amount:,.2f}"


def fetch(settings: dict, secrets: dict) -> ProviderResult:
    res = ProviderResult(NAME)
    api_key = (secrets.get("api_key") or "").strip()
    if not api_key:
        res.notes.append("尚未設定金鑰：請在「設定」填入 DeepSeek API 金鑰（sk-...）。")
        return res
    if bad_key(api_key):
        res.errors.append(bad_key(api_key))
        return res

    def balance_section() -> None:
        r = requests.get(f"{BASE}/user/balance",
                         headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
                         timeout=30)
        r.raise_for_status()
        body = r.json()
        res.raw["balance"] = body
        available = body.get("is_available")
        res.metrics.append(Metric("API 可用狀態", "正常" if available else "⚠ 餘額不足，無法呼叫 API"))
        infos = body.get("balance_infos") or []
        if not infos:
            res.notes.append("回應中沒有餘額資料。")
        for info in infos:
            cur = info.get("currency", "")
            res.metrics.append(Metric(f"餘額（{cur}）", fmt_money(cur, info.get("total_balance"))))
            res.metrics.append(Metric("　└ 儲值", fmt_money(cur, info.get("topped_up_balance"))))
            res.metrics.append(Metric("　└ 贈送（未過期）", fmt_money(cur, info.get("granted_balance"))))

    res.section("餘額", balance_section)
    return res
