"""TypeSafe（Jev）API：用 GET https://api.typesafe.ai/v1/models 檢查金鑰、列出可用模型。

TypeSafe 目前（SDK 0.7.x）沒有查詢餘額／點數／帳單的 API 端點；
回應若帶有速率限制標頭（x-ratelimit-…），就順便顯示目前時段的用量。
列模型不會呼叫 Jev，不會花費額度。
"""
from __future__ import annotations

import re

import requests

from .base import Metric, ProviderResult, bad_key

NAME = "TypeSafe (Jev)"
BASE = "https://api.typesafe.ai"
DASHBOARD = "https://typesafe.ai"

# x-ratelimit-limit-requests / ratelimit-remaining / x-ratelimit-reset-tokens …
RATE_RE = re.compile(r"^(?:x-)?ratelimit-(limit|remaining|reset)(?:-(.+))?$", re.I)
KIND_LABEL = {"": "速率限制", "requests": "請求次數", "tokens": "Token 數",
              "input-tokens": "輸入 Token", "output-tokens": "輸出 Token"}


def _int(value):
    try:
        return int(float(str(value).split(",")[0].split(";")[0].strip()))
    except (TypeError, ValueError):
        return None


def rate_limits(headers) -> list[Metric]:
    """把速率限制標頭整理成「已使用」的進度條。"""
    groups: dict[str, dict[str, str]] = {}
    for name, value in headers.items():
        m = RATE_RE.match(name.strip())
        if m:
            groups.setdefault((m.group(2) or "").lower(), {})[m.group(1).lower()] = value
    out = []
    for kind, g in groups.items():
        limit, left = _int(g.get("limit")), _int(g.get("remaining"))
        if not limit or left is None:
            continue
        used = max(0, limit - left)
        hint = f"速率限制，剩餘 {left:,}"
        if g.get("reset"):
            hint += f"，{g['reset']} 後重設"
        out.append(Metric(f"{KIND_LABEL.get(kind, kind)}（已使用）",
                          f"{used:,} / {limit:,}", ratio=used / limit, hint=hint))
    return out


def fetch(settings: dict, secrets: dict) -> ProviderResult:
    res = ProviderResult(NAME)
    api_key = (secrets.get("api_key") or "").strip()
    if not api_key:
        res.notes.append("尚未設定金鑰：請在「設定」填入 TypeSafe API 金鑰。")
        return res
    if bad_key(api_key):
        res.errors.append(bad_key(api_key))
        return res

    def models_section() -> None:
        r = requests.get(f"{BASE}/v1/models",
                         headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json",
                                  "User-Agent": "AIUsageDashboard"},
                         timeout=30)
        r.raise_for_status()
        body = r.json()
        res.raw["models"] = body
        res.raw["rate_limit_headers"] = {k: v for k, v in r.headers.items() if RATE_RE.match(k)}
        res.metrics.append(Metric("API 金鑰", "有效"))
        models = body.get("models") or []
        res.metrics.append(Metric("可用模型", f"{len(models)} 個"))
        for m in models:
            date = m.get("release_date") or ""
            res.metrics.append(Metric(f"　└ {m.get('name', '?')}",
                                      f"發布 {date}" if date else "—", hint=m.get("description", "")))
        res.metrics.extend(rate_limits(r.headers))

    res.section("模型清單", models_section)
    if res.metrics:
        res.notes.append("TypeSafe API 沒有提供查詢餘額／點數的端點，用量與帳單請到 TypeSafe 主控台查看。")
    return res
