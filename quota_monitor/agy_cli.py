"""用 Antigravity 官方指令 `agy usage --json` 讀用量（不必開網頁）。

電腦有裝 agy 就優先用它；找不到指令、逾時或格式不對時回傳錯誤原因，
由呼叫端改用原本的瀏覽器擴充功能讀取。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from typing import Optional

from . import web_reader
from .providers.base import ProviderResult

TIMEOUT = 20  # 秒


def find_agy() -> Optional[str]:
    return shutil.which("agy")


def _refresh_phrase(reset_time: str, now: Optional[datetime] = None) -> str:
    """「2026-12-15T06:28:14Z」→「it will fully refresh in 4 days, 5 hours.」（1970 年＝沒有重設時間）"""
    try:
        t = datetime.fromisoformat(reset_time.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return ""
    if t.year < 2000:
        return ""
    secs = int((t - (now or datetime.now(timezone.utc))).total_seconds())
    if secs <= 0:
        return ""
    d, h, m = secs // 86400, secs % 86400 // 3600, secs % 3600 // 60
    parts = [f"{d} days"] if d else []
    if h:
        parts.append(f"{h} hours")
    if not d and m:
        parts.append(f"{m} minutes")
    return f"it will fully refresh in {', '.join(parts)}." if parts else ""


def usage_text(data: dict, now: Optional[datetime] = None) -> str:
    """把 agy 的 JSON 轉成和 Antigravity 設定頁一樣的文字，交給 parse_antigravity。"""
    groups = ((data.get("command") or {}).get("data") or {}).get("groups") or []
    out: list[str] = []
    for g in groups:
        buckets = [b for b in g.get("buckets") or [] if isinstance(b.get("remaining_fraction"), (int, float))]
        if not g.get("name") or not buckets:
            continue
        out.append(str(g["name"]))
        for b in buckets:
            out.append(str(b.get("name") or ("Weekly Limit Remaining" if b.get("window") == "weekly"
                                              else "Five Hour Limit Remaining")))
            desc = b.get("description") or _refresh_phrase(b.get("reset_time", ""), now)
            if desc:
                out.append(str(desc))
            out.append(f"{round(max(0.0, min(1.0, float(b['remaining_fraction']))) * 100)}%")
    return "Models & Usage\n" + "\n".join(out) if out else ""


def result_from_json(raw: str, name: str, url: str, now: Optional[datetime] = None) -> ProviderResult:
    data = json.loads(raw)
    if data.get("status") not in (None, "SUCCESS"):
        raise ValueError(f"agy 回報狀態 {data.get('status')}")
    text = usage_text(data, now)
    if not text:
        raise ValueError("agy 的回應裡沒有用量資料")
    res = web_reader.result_from_text(name, url, url, text)
    res.raw["source"] = "agy usage --json"
    res.notes = [n for n in res.notes if "從頁面文字自動擷取" not in n]
    res.notes.append("用 Antigravity 官方指令 agy usage --json 讀取（不必開網頁）。")
    return res


def read_usage(name: str, url: str) -> ProviderResult:
    """執行 agy usage --json。失敗時丟出例外（訊息是給使用者看的原因）。"""
    exe = find_agy()
    if not exe:
        raise FileNotFoundError("找不到 agy 指令")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        p = subprocess.run([exe, "usage", "--json"], capture_output=True, stdin=subprocess.DEVNULL,
                           timeout=TIMEOUT, encoding="utf-8", errors="replace", creationflags=flags)
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"agy 超過 {TIMEOUT} 秒沒有回應") from None
    out = (p.stdout or "").strip()
    start = out.find("{")
    if p.returncode != 0 or start < 0:
        err = (p.stderr or out or "").strip().splitlines()
        raise RuntimeError(f"agy 執行失敗（{err[-1][:120] if err else f'結束碼 {p.returncode}'}）")
    return result_from_json(out[start:], name, url)
