"""AI Usage Dashboard — Windows 桌面 GUI（tkinter）。"""
from __future__ import annotations

import copy
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from tkinter import messagebox, ttk

from . import __version__
from . import (agy_cli, config, diagnose, ext_bridge, help_text, links, pipeline, ranking, site_rules, updater,
               web_cache, web_reader)
from .sites import CATEGORIES as SITE_CATEGORIES
from .providers import PROVIDERS
from .providers.base import Metric, ProviderResult, bad_key, describe_error

BRAND = {
    "deepseek": ("DeepSeek", "#4D6BFE"),
    "typesafe": ("TypeSafe (Jev)", "#6D28D9"),
    "poe": ("Poe", "#5D5CDE"),
}
STATUS_TEXT = {
    "ok": ("● 正常", "#1E8E3E"),
    "partial": ("● 部分失敗", "#E37400"),
    "error": ("● 失敗", "#D93025"),
    "empty": ("● 未設定", "#80868B"),
    "loading": ("● 查詢中…", "#1A73E8"),
    "disabled": ("● 已停用", "#80868B"),
    "nodata": ("● 讀不到資料", "#E37400"),
    "free": ("● 免費方案", "#1A73E8"),
    "stale": ("● 舊資料", "#B06000"),
}
DONUT_COLORS = ["#F29900", "#12B5CB", "#1A73E8", "#9334E6", "#E8710A", "#D01884", "#188038", "#A142F4"]
UNUSED_COLOR = "#E3E5E8"
REFRESH_CHOICES = {"關閉": 0, "5 分鐘": 5, "15 分鐘": 15, "30 分鐘": 30, "60 分鐘": 60}


def pick_font() -> str:
    return "Microsoft JhengHei UI" if sys.platform == "win32" else "TkDefaultFont"


def pct_text(x: float) -> str:
    """0.004 → 「<1%」（還沒用完／還有一點，不要四捨五入成 0% 或 100%）。"""
    if 0 < x < 0.005:
        return "<1%"
    if 0.995 < x < 1:
        return ">99%"
    return f"{x * 100:.0f}%"


_PCT_VALUE_RE = re.compile(r"^(?:已使用|剩餘?)?\s*\d+(?:\.\d+)?\s*%$")
_USED_TAG_RE = re.compile(r"\s*（(?:已使用|剩餘)）")


def remaining_view(m: Metric) -> tuple[str, str, str, float | None]:
    """卡片上一列要顯示的（標籤, 數值, 說明, 剩餘比例）。

    和總覽列一致：有比例的上限一律以「剩餘」為主（進度條越長＝剩越多），已使用寫在說明裡。
    資料本身（m.ratio、CLI 的 used_ratio）不變，只有畫面換算。"""
    if m.ratio is None:
        return m.label, m.value, m.hint, None
    used = max(0.0, min(1.0, (1 - m.ratio) if m.higher_is_better else m.ratio))
    left = 1 - used
    label = _USED_TAG_RE.sub("", m.label).rstrip() or m.label
    if not m.value or _PCT_VALUE_RE.match(m.value.strip()):
        value, extra = f"剩 {pct_text(left)}", f"已用 {pct_text(used)}"
    else:  # 金額、點數（「US$10.25 / US$500」「剩 100 / 300 點」）：原文保留，比例寫在說明
        value, extra = m.value, (f"已用 {pct_text(used)}" if m.value.lstrip().startswith("剩") else f"剩 {pct_text(left)}")
    hint = f"{extra}；{m.hint}" if m.hint else extra
    return label, value, hint, left


_REDACT = [
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "<email>"),
    (re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I), "<id>"),
    (re.compile(r"(?<![\w-])[A-Za-z0-9_\-]{24,}(?![\w-])"), "<長字串>"),
    (re.compile(r"(?<!\d)\d{9,}(?!\d)"), "<數字>"),
    (re.compile(r"((?:token|key|secret|session|sid|auth)[\w-]*=)[^&\s]+", re.I), r"\1<略>"),
]


def redact(text: str) -> str:
    """回報用：遮掉 email、長 ID／token、長數字（帳號、電話）。名字、對話標題程式認不出來，要自己看一下。"""
    for pat, rep in _REDACT:
        text = pat.sub(rep, text)
    return text


def close_on_escape(win) -> None:
    win.bind("<Escape>", lambda _e: win.destroy())


def enable_hi_dpi() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 卡片

class Tooltip:
    """滑鼠停在元件上時顯示的小說明框；text 可以是字串或回傳字串的函式。"""

    def __init__(self, widget, text):
        self.widget, self.text, self.tip, self._job = widget, text, None, None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._job = self.widget.after(450, self._show)

    def _show(self):
        text = self.text() if callable(self.text) else self.text
        if not text or self.tip:
            return
        x = self.widget.winfo_rootx() + 8
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=text, justify="left", background="#FFFFE8", foreground="#202124",
                 relief="solid", borderwidth=1, padx=6, pady=4, wraplength=360).pack()

    def _hide(self, _e=None):
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None
        if self.tip:
            self.tip.destroy()
            self.tip = None


class ProviderCard(ttk.Frame):
    def __init__(self, master, key: str, on_refresh, font: str, name: str | None = None,
                 color: str | None = None, extra_buttons=(), refresh_text: str = "⟳",
                 is_web: bool = False, actions: dict | None = None):
        super().__init__(master, style="Card.TFrame", padding=10)
        self.key = key
        self.on_refresh = on_refresh
        self.actions = actions or {}  # 診斷旁的修復按鈕要做的事：login、open、rules、ext
        self.font = font
        self.result: ProviderResult | None = None
        self.disabled = False  # 顯示「已停用」中：重新啟用時要換回正常的樣子
        self.loading = False  # 讀取中（燈號維持灰色）
        if name is None:
            name, color = BRAND[key]
        self.name = name
        self.is_web = is_web

        head = ttk.Frame(self, style="Inner.TFrame")
        head.pack(fill="x")
        tk.Frame(head, bg=color, width=5, height=24).pack(side="left", padx=(0, 7))
        # 健康燈號：綠＝正常、黃＝注意（舊資料／可靠度低）、紅＝異常（讀不到）、灰＝還沒讀
        self.lamp = tk.Canvas(head, width=14, height=14, bg="#FFFFFF", highlightthickness=0)
        self.lamp.pack(side="left", padx=(0, 6))
        self._lamp_dot = self.lamp.create_oval(2, 2, 12, 12, fill=diagnose.HEALTH["idle"][0], outline="")
        self.health = "idle"
        # 小圖示按鈕放在標題同一行（由右往左排，先排按鈕：卡片窄時被截的是名稱，不是按鈕）；滑鼠停在上面會顯示說明
        buttons = [("⋯", "詳細：讀到的原始資料、診斷", self.show_details),
                   ("⟳", "讀取" if is_web else "重新查詢", lambda: on_refresh(key))]
        buttons += [(icon, tip, cmd) for icon, tip, cmd in extra_buttons]
        for icon, tip, cmd in buttons:
            b = ttk.Button(head, text=icon, width=2, style="Icon.TButton", command=cmd)
            b.pack(side="right", padx=(2, 0))
            Tooltip(b, tip)
            if icon == "⟳":
                self.refresh_btn = b
        Tooltip(self.lamp, lambda: "健康：" + diagnose.HEALTH[self.health][1]
                + "（綠＝正常、黃＝舊資料或可靠度低、紅＝讀不到、灰＝還沒讀）")
        ttk.Label(head, text=name, style="CardTitle.TLabel").pack(side="left")
        self.status = ttk.Label(head, text="", style="CardStatus.TLabel")
        self.status.pack(side="left", padx=(6, 0))

        ttk.Separator(self).pack(fill="x", pady=(8, 6))
        self.body = ttk.Frame(self, style="Inner.TFrame")
        self.body.pack(fill="both", expand=True)
        self.footer = ttk.Label(self, text="", style="Note.TLabel", wraplength=320, justify="left")
        self.footer.pack(fill="x", pady=(8, 0))
        # 資料來源・可靠度・更新時間：一行；完整說明在滑鼠提示（讓人知道這張卡片的數字有多可信）
        self.prov_text = ttk.Label(self, text="", style="Note.TLabel", justify="left", wraplength=320)
        self.prov_text.pack(fill="x", pady=(6, 0))
        self._prov_tip = ""
        Tooltip(self.prov_text, lambda: self._prov_tip)
        self.time_label = ttk.Label(self, text="", style="Note.TLabel")
        self.time_label.pack(anchor="e")
        self.bind("<Configure>", self._rewrap)

    def _rewrap(self, event) -> None:
        wrap = max(200, event.width - 30)
        self.footer.configure(wraplength=wrap)
        self.prov_text.configure(wraplength=wrap)
        for child in self.body.winfo_children():
            if isinstance(child, ttk.Label) and str(child.cget("style")) in ("Error.TLabel", "Note.TLabel"):
                child.configure(wraplength=wrap)

    def set_health(self, health: str) -> None:
        self.health = health
        self.lamp.itemconfigure(self._lamp_dot, fill=diagnose.HEALTH[health][0])

    def set_status(self, status: str) -> None:
        text, color = STATUS_TEXT[status]
        self.status.configure(text=text.lstrip("● "), foreground=color)  # 圓點只留健康燈號那一個

    def set_loading(self) -> None:
        self.disabled = False
        self.loading = True
        self.set_status("loading")
        # 讀取中：燈號先變灰色（不是上次的結果）；讀完 show_result 會重新上色
        self.lamp.itemconfigure(self._lamp_dot, fill=diagnose.HEALTH["idle"][0])

    def set_disabled(self) -> None:
        self.set_idle()  # 清掉上次的結果、燈號和說明，健康總覽才不會算到停用的卡片
        self.footer.configure(text="")
        self.disabled = True
        self.set_status("disabled")
        ttk.Label(self.body, text="此服務已在設定中停用。", style="Note.TLabel").grid(sticky="w")

    def set_refresh_enabled(self, enabled: bool) -> None:
        """讀取中：⟳ 變灰色不能按（讀完才能再讀）。"""
        self.refresh_btn.configure(state="normal" if enabled else "disabled")

    def set_idle(self) -> None:
        """回到「還沒讀」的樣子（例如在設定裡重新啟用、又沒有上次的資料可顯示）。"""
        self.disabled = False
        self.loading = False
        self.result = None
        self.status.configure(text="")
        self.set_health("idle")
        self._clear()
        self.footer.configure(text="ℹ 尚未讀取。" if self.is_web else "")
        self.prov_text.configure(text="")
        self._prov_tip = ""

    def _clear(self) -> None:
        for w in self.body.winfo_children():
            w.destroy()

    def show_result(self, res: ProviderResult) -> None:
        self.disabled = False
        self.loading = False
        self.result = res
        status = res.status
        if self.is_web and isinstance(res.raw, dict) and res.raw.get("plan") == "free":
            status = "free"
        elif self.is_web and status == "empty":
            status = "nodata"
        if (res.raw or {}).get("provenance", {}).get("cached") if isinstance(res.raw, dict) else False:
            status = "stale"
        self.set_status(status)
        self._clear()
        self.body.columnconfigure(1, weight=1)
        row = 0
        due = web_reader.deadlines(res) if self.is_web else []
        if due:
            # 期限提醒放在卡片最上面：免費重設、限時優惠快到期了
            name, hrs = due[0]
            more = f"（另有 {len(due) - 1} 項）" if len(due) > 1 else ""
            style = "UrgentBanner.TLabel" if web_reader.deadline_level(hrs) == "urgent" else "SoonBanner.TLabel"
            ttk.Label(self.body, text=f"⏰ {name}：{web_reader.fmt_left(hrs)}後到期{more}", style=style,
                      wraplength=320, padding=(6, 3)).grid(row=row, column=0, columnspan=2, sticky="ew", pady=(2, 4))
            row += 1
        diag = res.raw.get("diagnosis") if isinstance(res.raw, dict) else None
        errors = list(res.errors)
        stopped = isinstance(res.raw, dict) and res.raw.get("system_event") == "cancelled"
        if stopped:
            errors = []  # 使用者自己按了停止：不用紅字，寫在下方說明
        if diag:
            # 主動診斷：哪一種問題＋怎麼修
            ttk.Label(self.body, text=f"{diag['icon']} {diag['title']}", style="UrgentBanner.TLabel",
                      wraplength=320, padding=(6, 3)).grid(row=row, column=0, columnspan=2, sticky="ew", pady=(2, 0))
            row += 1
            tip = "修復：" + diag["fix"] + (f"\n（{diag['detail']}）" if diag.get("detail") else "")
            ttk.Label(self.body, text=tip, style="Fix.TLabel", wraplength=320, justify="left",
                      padding=(6, 3)).grid(row=row, column=0, columnspan=2, sticky="ew", pady=(0, 4))
            row += 1
            fixes = self._fix_buttons(diag["kind"])
            if fixes:
                box = ttk.Frame(self.body, style="Inner.TFrame")
                box.grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 6))
                for text, cmd in fixes:
                    ttk.Button(box, text=text, command=cmd).pack(side="left", padx=(0, 6))
                row += 1
            if diag["kind"] == "login":  # 已經在診斷裡說了，不再重複「尚未登入…」
                errors = [e for e in errors if not e.startswith("尚未登入")]
        for m in res.metrics:
            row = self._add_metric(row, m)
        for err in errors:
            ttk.Label(self.body, text="✖\u00a0" + err, style="Error.TLabel", wraplength=320,
                      justify="left").grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            row += 1
        notes = list(res.notes)
        if stopped:
            notes.insert(0, "已停止讀取。" if res.metrics else "已停止讀取，這次沒有讀取。")
        if res.status == "empty" and not self.is_web:
            notes.append("不知道怎麼取得金鑰？按右上角「❓ 使用說明」。")
        self.footer.configure(text="\n".join("ℹ\u00a0" + n for n in notes))
        self.time_label.configure(text="")  # 更新時間已經寫在最下面的來源列
        self.refresh_age()

    def flash(self, ms: int = 1500) -> None:
        """外框亮藍色一下（從總覽列跳過來時，4 欄的卡片裡一眼看出是哪一張）。"""
        for f in getattr(self, "_flash_edges", []):
            f.destroy()
        edges = [dict(relx=0, rely=0, relwidth=1, height=3), dict(relx=0, rely=1, relwidth=1, height=3, anchor="sw"),
                 dict(relx=0, rely=0, relheight=1, width=3), dict(relx=1, rely=0, relheight=1, width=3, anchor="ne")]
        self._flash_edges = []
        for e in edges:
            f = tk.Frame(self, bg="#1A73E8")
            f.place(**e)
            self._flash_edges.append(f)
        self.after(ms, lambda: [f.destroy() for f in self._flash_edges])

    def _fix_buttons(self, kind: str) -> list:
        """診斷下方的修復按鈕（有文字，不用去猜右上角的小圖示）。"""
        a = self.actions
        reread = ("⟳ 重新讀取", lambda: self.on_refresh(self.key))
        table = {
            "login": [("🔑 開啟登入頁", a.get("login")), reread],
            "bot": [("🌐 開啟網站完成驗證", a.get("open")), reread],
            "selector": [("🛠 檢查規則更新", a.get("rules")), ("⋯ 查看詳細", self.show_details)],
            "load": [reread, ("⋯ 查看詳細", self.show_details)],
            "ext_old": [("🧩 擴充功能說明", a.get("ext")), reread],
        }
        return [(t, c) for t, c in table.get(kind, []) if c]

    def refresh_age(self) -> None:
        """更新「最後更新：幾分鐘前」和 Live／Stale（每分鐘呼叫一次）。"""
        res = self.result
        if res is None:
            return
        self.set_health(diagnose.health(res, self.is_web, stale=self.is_web and web_cache.state(res)[0].startswith("Stale")))
        if self.loading:  # 讀取中：燈號維持灰色
            self.lamp.itemconfigure(self._lamp_dot, fill=diagnose.HEALTH["idle"][0])
        age = web_cache.age_text(res.fetched_at)
        when = res.fetched_at.strftime("%m-%d %H:%M")
        if not self.is_web:
            self.prov_text.configure(text=f"官方 API・可靠度高・{age}", foreground="#5F6368")
            self._prov_tip = f"來源：官方 API\n可靠度：高\n更新：{age}（{when}）"
            return
        prov = res.raw.get("provenance", {}) if isinstance(res.raw, dict) else {}
        if not prov:
            self.prov_text.configure(text="")
            self._prov_tip = ""
            return
        level = prov.get("level", "low")
        why = {"high": "網站 API 資料", "medium": "專用解析", "low": "通用擷取，改版可能讀錯"}[level]
        state, color = web_cache.state(res)
        stale = state.startswith("Stale")
        source = ("快取：" if prov.get("cached") else "") + prov.get("source", "")
        line = f"{source}・可靠度{web_cache.LEVELS[level]}・{age}" + ("・舊資料" if stale else "")
        self.prov_text.configure(text=line, foreground=color if stale or res.errors else "#5F6368")
        self._prov_tip = (f"來源：{source}\n可靠度：{web_cache.LEVELS[level]}（{why}）\n"
                          f"更新：{age}（{when}）\n狀態：{state}\n健康：{diagnose.HEALTH[self.health][1]}")

    def _add_donut(self, row: int, m: Metric) -> int:
        """用量分配：甜甜圈圖＋圖例。m.ratio 有值時，圖中間是總共已使用，灰色是未使用。"""
        label, value, hint, left = remaining_view(m)
        ttk.Label(self.body, text=label, style="Card.TLabel", wraplength=250, justify="left").grid(
            row=row, column=0, sticky="w", pady=(4, 2))
        if value:
            ttk.Label(self.body, text=value, style="Value.TLabel").grid(row=row, column=1, sticky="e", pady=(4, 2))
        row += 1
        if left is not None:  # 和其他上限一樣顯示一條「剩餘」進度條；圓餅圖是已使用怎麼分配
            row = self._add_bar(row, left)  # 已使用寫在圓餅圖中間
        box = ttk.Frame(self.body, style="Inner.TFrame")
        box.grid(row=row, column=0, columnspan=2, sticky="w", pady=(0, 6))
        size, hole = 92, 26
        c = tk.Canvas(box, width=size, height=size, bg="#FFFFFF", highlightthickness=0)
        c.pack(side="left")
        legend = ttk.Frame(box, style="Inner.TFrame")
        legend.pack(side="left", padx=(12, 0))
        items = [(name, v, DONUT_COLORS[i % len(DONUT_COLORS)]) for i, (name, v) in enumerate(m.slices or [])]
        if m.ratio is not None:  # 總數模式：剩下的是未使用
            unused = max(0.0, 100.0 - sum(v for _n, v, _c in items))
            if unused >= 0.5:
                items.append(("未使用", unused, UNUSED_COLOR))
        total = sum(v for _n, v, _c in items) or 1.0
        start = 90.0
        for _name, v, color in items:
            extent = -359.99 * v / total
            if abs(extent) >= 0.3:
                c.create_arc(3, 3, size - 3, size - 3, start=start, extent=extent, fill=color,
                             outline="#FFFFFF", width=1, style="pieslice")
            start += extent
        c.create_oval(hole, hole, size - hole, size - hole, fill="#FFFFFF", outline="")
        center = ("已用\n" + m.value) if m.ratio is not None and m.value else (m.value or "分配")
        c.create_text(size / 2, size / 2, text=center, font=(self.font, 10, "bold"), fill="#202124")
        for name, v, color in items:
            line = ttk.Frame(legend, style="Inner.TFrame")
            line.pack(anchor="w", pady=1)
            tk.Label(line, text="●", fg=color, bg="#FFFFFF", font=(self.font, 10)).pack(side="left")
            ttk.Label(line, text=f"{name}  {v:g}%", style="Card.TLabel").pack(side="left", padx=(2, 0))
        return row + 1

    def _add_bar(self, row: int, left: float) -> int:
        # 進度條一律畫「剩餘」（和總覽列同方向、同顏色門檻）：越短越接近上限
        style = ("Green" if left >= 0.3 else "Amber" if left >= 0.1 else "Red") + ".Horizontal.TProgressbar"
        bar = ttk.Progressbar(self.body, style=style, maximum=1.0, value=max(0.0, min(1.0, left)))
        bar.grid(row=row, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        return row + 1

    def _add_metric(self, row: int, m: Metric) -> int:
        if m.slices:
            return self._add_donut(row, m)
        label, value, hint, left = remaining_view(m)
        m = Metric(label, value, None, hint=hint, deadline_hours=m.deadline_hours)
        # 數值較長時（例如「12/13 06:08 到期」），標籤換行讓出空間；很長的（「US$10.25 / US$500」）再把字縮小
        long_value = len(m.value) > 12
        wrap = 110 if long_value else 175 if len(m.value) > 8 else 250
        ttk.Label(self.body, text=m.label, style="Card.TLabel", wraplength=wrap, justify="left").grid(
            row=row, column=0, sticky="w", pady=2)
        level = web_reader.deadline_level(m.deadline_hours)
        value_style = {"urgent": "UrgentValue.TLabel", "soon": "SoonValue.TLabel"}.get(level, "Value.TLabel")
        if long_value:
            value_style = "Small" + value_style
        value_text = ("⏰ " + m.value) if level == "urgent" and m.value else m.value
        val = ttk.Label(self.body, text=value_text, style=value_style, anchor="e", justify="right")
        if long_value:
            # 很長的數值：可以延伸到左欄（標籤已換行縮到 110 寬），不受其他列的長標籤影響而被切掉
            val.grid(row=row, column=0, columnspan=2, sticky="e", pady=2, padx=(118, 0))
        elif len(m.label) <= 4:
            # 標籤很短（例如「方案」）：數值可以延伸到左欄，長的方案名稱（Google AI Pro）才不會被其他列的長標籤擠掉
            val.grid(row=row, column=0, columnspan=2, sticky="e", pady=2, padx=(48, 0))
        else:
            val.grid(row=row, column=1, sticky="e", pady=2, padx=(12, 0))
        row += 1
        if left is not None:
            row = self._add_bar(row, left)
        if m.hint:
            note_style = {"urgent": "UrgentNote.TLabel", "soon": "SoonNote.TLabel"}.get(level, "Note.TLabel")
            ttk.Label(self.body, text=m.hint, style=note_style, wraplength=320).grid(
                row=row, column=0, columnspan=2, sticky="w")
            row += 1
        return row

    def show_details(self) -> None:
        win = tk.Toplevel(self)
        win.title(f"{self.name} — 原始資料")
        win.geometry("720x560")
        close_on_escape(win)
        tools = ttk.Frame(win, padding=(8, 6))
        tools.pack(side="bottom", fill="x")
        text = tk.Text(win, wrap="none", font=("Consolas", 10))
        ys = ttk.Scrollbar(win, orient="vertical", command=text.yview)
        xs = ttk.Scrollbar(win, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side="right", fill="y")
        xs.pack(side="bottom", fill="x")
        text.pack(fill="both", expand=True)
        if self.result is None:
            text.insert("1.0", "尚未查詢。")
        else:
            parts = []
            if self.result.errors:
                parts.append("【錯誤】\n" + "\n".join(self.result.errors))
            if self.result.notes:
                parts.append("【說明】\n" + "\n".join(self.result.notes))
            raw = self.result.raw
            diag = raw.get("diagnosis") if isinstance(raw, dict) else None
            if diag:
                parts.insert(0, f"【診斷】\n{diag['icon']} {diag['title']}\n{diag.get('detail', '')}\n修復：{diag['fix']}")
            prov = raw.get("provenance") if isinstance(raw, dict) else None
            if prov:
                parts.append("【資料來源】\n" + str(prov.get("source", "")) + "\n可靠度："
                             + web_cache.LEVELS.get(prov.get("level", "low"), "低")
                             + ("（上次成功讀取的快取）" if prov.get("cached") else ""))
            if isinstance(raw, dict) and isinstance(raw.get("last_attempt"), dict):
                raw = raw["last_attempt"]  # 快取卡片：顯示這次失敗讀取的內容
            if "page_text" in raw:
                parts.append(f"【網址】\n{raw.get('url')}\n實際停留：{raw.get('final_url')}")
                parts.append("【讀到的頁面文字】\n" + raw["page_text"])
                if raw.get("extra_text"):
                    parts.append("【補讀的分頁／選單文字】\n" + str(raw["extra_text"]))
                if raw.get("click_log"):
                    parts.append("【點選紀錄】\n" + str(raw["click_log"]).replace("；", "\n"))
            else:
                parts.append("【原始回應】\n" + self.result.raw_text())
            text.insert("1.0", "\n\n".join(parts))
        text.configure(state="disabled")
        content = text.get("1.0", "end-1c")

        def copy(value: str, what: str) -> None:
            win.clipboard_clear()
            win.clipboard_append(value)
            done.configure(text=what)

        ttk.Button(tools, text="📋 複製全部", command=lambda: copy(content, "已複製全部內容。")).pack(side="left")
        ttk.Button(tools, text="🛡 去敏複製（回報用）", command=lambda: copy(
            redact(content), "已複製：email、長 ID／token、長數字已遮掉；貼出去前請再看一下有沒有名字或對話標題。")).pack(
            side="left", padx=6)
        ttk.Button(tools, text="關閉", command=win.destroy).pack(side="right")
        done = ttk.Label(tools, text="", foreground="#1E8E3E", wraplength=360)
        done.pack(side="left", padx=6)


# ---------------------------------------------------------------- 說明視窗

class HelpDialog(tk.Toplevel):
    def __init__(self, master, font: str, select: str | None = None, on_open_settings=None):
        super().__init__(master)
        self.title("使用說明")
        self.geometry("760x600")
        self.transient(master)
        close_on_escape(self)
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=(10, 0))
        tabs = {"general": self._tab(nb, help_text.GENERAL, [], font)}
        nb.add(tabs["general"], text="總覽")
        tabs["web"] = self._tab(nb, help_text.WEB, [], font)
        nb.add(tabs["web"], text="網頁額度")
        nb.select(tabs["web"])
        for key, info in help_text.PROVIDERS.items():
            tabs[key] = self._tab(nb, info["text"], info["links"], font)
            nb.add(tabs[key], text=info["title"])
        if select in tabs:
            nb.select(tabs[select])
        bottom = ttk.Frame(self, padding=10)
        bottom.pack(fill="x")
        ttk.Button(bottom, text="關閉", command=self.destroy).pack(side="right")
        if on_open_settings:
            ttk.Button(bottom, text="⚙ 前往設定",
                       command=lambda: (self.destroy(), on_open_settings())).pack(side="right", padx=6)

    @staticmethod
    def _tab(nb, body: str, links, font: str) -> ttk.Frame:
        f = ttk.Frame(nb, padding=10)
        if links:
            bar = ttk.Frame(f)
            bar.pack(fill="x", pady=(0, 8))
            for label, url in links:
                ttk.Button(bar, text="🌐 " + label,
                           command=lambda u=url: webbrowser.open(u)).pack(side="left", padx=(0, 6))
        text = tk.Text(f, wrap="word", font=(font, 10), relief="flat", padx=8, pady=6,
                       background="#FFFFFF")
        sb = ttk.Scrollbar(f, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        text.insert("1.0", body)
        text.configure(state="disabled")
        return f


class ExtensionDialog(tk.Toplevel):
    """一步步安裝「AI Usage Dashboard 連接器」擴充功能（載入未封裝項目）。"""

    def __init__(self, master, font: str, browser: str):
        super().__init__(master)
        self.title("安裝擴充功能")
        self.transient(master)
        self.resizable(False, False)
        close_on_escape(self)
        self.browser = browser
        name = "Microsoft Edge" if browser == "msedge" else "Google Chrome"
        page = "edge://extensions" if browser == "msedge" else "chrome://extensions"
        dev = "左下角" if browser == "msedge" else "右上角"
        try:
            self.ext_dir = ext_bridge.prepare_extension()
            err = ""
        except Exception as exc:  # noqa: BLE001
            self.ext_dir = ext_bridge.bundled_extension_dir()
            err = f"（無法複製擴充功能：{describe_error(exc)}）"
        f = ttk.Frame(self, padding=16)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"在你平常的 {name} 安裝「AI Usage Dashboard 連接器」（只需一次）",
                  font=(font, 12, "bold")).pack(anchor="w")
        ttk.Label(f, wraplength=620, justify="left", text=(
            f"安裝後，程式按「讀取」時會請 {name} 在背景分頁打開各家用量頁面，"
            "直接沿用你平常的登入狀態，不需要再登入一次。")).pack(anchor="w", pady=(4, 10))
        steps = [
            (f"① 在 {name} 的網址列輸入 {page} 並按 Enter（可按右邊按鈕複製網址）",
             "複製網址", lambda: self._copy(page)),
            (f"② 打開{dev}的「開發人員模式」", None, None),
            ("③ 按「載入未封裝項目」，選擇下面這個資料夾（可按右邊按鈕開啟資料夾）",
             "開啟資料夾", self._open_folder),
            ("④ 列表中出現「AI Usage Dashboard 連接器」且已啟用，就完成了", None, None),
        ]
        for text, btn, cmd in steps:
            row = ttk.Frame(f)
            row.pack(fill="x", pady=3)
            ttk.Label(row, text=text, wraplength=500, justify="left").pack(side="left")
            if btn:
                ttk.Button(row, text=btn, command=cmd).pack(side="right")
        prow = ttk.Frame(f)
        prow.pack(fill="x", pady=(8, 0))
        ttk.Button(prow, text="📋 複製路徑", command=lambda: self._copy(
            str(self.ext_dir), "貼到「選取資料夾」視窗上方的位置列後按 Enter，再按「選取資料夾」。")).pack(side="right")
        path = ttk.Entry(prow, width=70)
        path.insert(0, str(self.ext_dir))
        path.configure(state="readonly")
        path.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Label(f, wraplength=620, justify="left", foreground="#5F6368", text=(
            "瀏覽器啟動時若提示「停用開發人員模式擴充功能」，選擇保留即可。"
            "程式更新後，請到擴充功能頁按一次 ⟳「重新載入」。" + err)).pack(anchor="w", pady=(10, 0))
        ttk.Label(f, text="擴充功能會做什麼（權限說明）", font=(font, 10, "bold")).pack(anchor="w", pady=(10, 2))
        box = ttk.Frame(f)
        box.pack(fill="x")
        info = tk.Text(box, height=9, width=80, wrap="word", relief="solid", borderwidth=1,
                       font=(font, 9), foreground="#3C4043", background="#F8F9FA")
        bar = ttk.Scrollbar(box, orient="vertical", command=info.yview)
        info.configure(yscrollcommand=bar.set)
        info.insert("1.0", self.permission_text())
        info.configure(state="disabled")
        bar.pack(side="right", fill="y")
        info.pack(side="left", fill="x", expand=True)
        bottom = ttk.Frame(f)
        bottom.pack(fill="x", pady=(14, 0))
        ttk.Button(bottom, text="關閉", command=self.destroy).pack(side="right")
        # 裝好之後這裡會直接變成「已連線」：不用回主畫面按讀取才知道有沒有裝對
        self.conn = ttk.Label(bottom, text="", font=(font, 10, "bold"), wraplength=520, justify="left")
        self.conn.pack(side="left")
        self.bridge = getattr(master, "bridge", None)
        self._watch()

    def _watch(self) -> None:
        if not self.winfo_exists() or self.bridge is None:
            return
        have, want = self.bridge.connected_version(), ext_bridge.extension_version()
        if self.bridge.connected() and have and have != want:
            self.conn.configure(text=f"🟠 已連線，但擴充功能是舊版（v{have}）：請在擴充功能頁按 ⟳ 重新載入（新版 v{want}）",
                                foreground="#B06000")
        elif self.bridge.connected():
            self.conn.configure(text=f"✅ 已成功連線（v{have or want}）！可以關閉這個視窗開始讀取。", foreground="#1E8E3E")
        elif self.bridge.pair_problem:
            self.conn.configure(text="🔴 " + self.bridge.pair_problem, foreground="#D93025")
        else:
            self.conn.configure(text="⏳ 等待擴充功能連線…（裝好、啟用後幾秒內會變成「已連線」；瀏覽器要開著）",
                                foreground="#5F6368")
        self.after(1000, self._watch)

    @staticmethod
    def permission_text() -> str:
        try:
            hosts = ext_bridge.allowed_hosts()
        except (OSError, ValueError):
            hosts = []
        return (
            f"• 可以讀取的網站（共 {len(hosts)} 個網址，加上本機 127.0.0.1）：" + "、".join(hosts) + "。\n"
            "• 只在你按「讀取」（或執行 aiud read）時，於背景分頁打開你勾選的用量頁面，讀畫面上的文字，"
            "或在那個分頁裡呼叫網站自己的用量 API；讀完就關掉分頁。資料只送到本機的本程式，不送到其他地方。\n"
            "• Antigravity、即夢、Dreamina、可靈的網頁一載入（包括你自己開的分頁），會放一小段程式（capture.js），"
            "只把網頁自己收到的用量／積分 API 回應複製一份留在那個分頁的記憶體裡；不改請求、不讀 cookie、不存檔、不外傳。\n"
            "• 「偵錯」權限只在選單按鈕不理會程式點擊時，用來送一次真正的滑鼠點擊，Chrome 上方會短暫出現提示列。\n"
            "• 購買、升級、訂閱、付款、領取、兌換、登出、刪除、取消這類按鈕一律不點（寫死在程式裡）。\n"
            "• 不讀 cookie、密碼、付款資料、瀏覽紀錄。程式和擴充功能用本機配對碼互相確認身分，"
            "其他程式或擴充功能不能冒充。"
        )

    def _copy(self, text: str, how: str = "請貼到瀏覽器的網址列後按 Enter。") -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        messagebox.showinfo("已複製", f"已複製 {text}\n{how}", parent=self)

    def _open_folder(self) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(self.ext_dir))  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(self.ext_dir)])
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("無法開啟資料夾", describe_error(exc), parent=self)


# ---------------------------------------------------------------- 建議排行

TIER_COLORS = {"推薦": "#1E8E3E", "快重設": "#0B8043", "可以用": "#1A73E8", "省著用": "#E37400", "暫停": "#D93025",
               "免費方案": "#5F6368", "點數制": "#7B61FF", "待更新": "#E37400", "併入他家": "#9AA0A6", "未讀取": "#9AA0A6"}


class RankingDialog(tk.Toplevel):
    """「現在建議用哪家」：依剩餘額度與重設時間排序。"""

    def __init__(self, master, ranks: list, font: str):
        super().__init__(master)
        self.title("建議用哪家")
        self.transient(master)
        close_on_escape(self)
        self.geometry("1060x520")
        ttk.Label(self, text="🏆 現在建議用哪家", font=(font, 14, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        ttk.Label(self, wraplength=1020, justify="left", text=(
            "依最近一次「讀取」的結果排序：以每家最緊的上限為準，剩餘越多越前面；"
            "24 小時內會重設、而且還剩 10% 以上的優先用掉（不用就浪費了）；免費方案排在同樣額度的付費方案後面。"
            "免費方案適合簡單工作，點數制依剩餘點數決定。")).pack(anchor="w", padx=14, pady=(0, 8))
        cols = ("rank", "name", "tier", "left", "basis", "reset", "advice")
        heads = ("#", "服務", "建議", "剩餘", "依據（最緊的上限）", "重設", "說明")
        widths = (36, 130, 80, 60, 230, 110, 390)
        tree = ttk.Treeview(self, columns=cols, show="headings", height=14)
        for c, h, w in zip(cols, heads, widths):
            tree.heading(c, text=h)
            tree.column(c, width=w, anchor="center" if c in ("rank", "tier", "left") else "w", stretch=c == "advice")
        for tier, color in TIER_COLORS.items():
            tree.tag_configure(tier, foreground=color)
        n = 0
        for r in ranks:
            shown = "—" if r.tier in ("未讀取", "併入他家") else str(n := n + 1)
            tree.insert("", "end", tags=(r.tier,), values=(
                shown, r.name, r.tier, r.remaining_text, r.basis or "—", ranking.fmt_hours(r.reset_hours), r.advice))
        tree.pack(fill="both", expand=True, padx=14)
        ttk.Button(self, text="關閉", command=self.destroy).pack(anchor="e", padx=14, pady=10)


# ---------------------------------------------------------------- 設定視窗

class SettingsDialog(tk.Toplevel):
    FIELDS = {
        "deepseek": [
            ("api_key", "API 金鑰（sk-…，一般金鑰即可）", True),
        ],
        "typesafe": [
            ("api_key", "API 金鑰（TypeSafe 主控台建立）", True),
        ],
        "poe": [
            ("api_key", "API 金鑰（poe.com/api/keys 建立）", True),
        ],
    }

    def __init__(self, master, settings: dict, on_save):
        super().__init__(master)
        self.title("設定")
        self.transient(master)
        self.resizable(False, False)
        close_on_escape(self)
        self.settings = settings
        self.on_save = on_save
        self.vars: dict[str, dict[str, tk.Variable]] = {}
        self.secret_entries: list[ttk.Entry] = []

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)
        nb.add(self._web_tab(nb), text="網頁讀取")
        for key in PROVIDERS:
            nb.add(self._provider_tab(nb, key), text=BRAND[key][0] + " API")
        nb.add(self._general_tab(nb), text="一般")

        bottom = ttk.Frame(self, padding=(10, 0, 10, 10))
        bottom.pack(fill="x")
        self.show_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bottom, text="顯示金鑰", variable=self.show_var,
                        command=self._toggle_show).pack(side="left")
        ttk.Button(bottom, text="取消", command=self.destroy).pack(side="right")
        ttk.Button(bottom, text="儲存", command=self._save).pack(side="right", padx=6)
        self.grab_set()

    def _provider_tab(self, nb, key: str) -> ttk.Frame:
        f = ttk.Frame(nb, padding=12)
        ps = self.settings["providers"][key]
        secrets = config.get_secrets(key, include_env=False)
        v: dict[str, tk.Variable] = {}
        v["enabled"] = tk.BooleanVar(value=ps.get("enabled", True))
        ttk.Checkbutton(f, text="啟用", variable=v["enabled"]).grid(row=0, column=0, sticky="w")
        ttk.Button(f, text="❓ 如何取得金鑰？",
                   command=lambda k=key: HelpDialog(self, pick_font(), select=k)).grid(
            row=0, column=1, sticky="e")
        row = 1
        for field, label, secret in self.FIELDS[key]:
            ttk.Label(f, text=label).grid(row=row, column=0, sticky="w", pady=(8, 0), columnspan=2)
            initial = secrets.get(field, "") if secret else ps.get(field, "")
            v[field] = tk.StringVar(value=initial)
            e = ttk.Entry(f, textvariable=v[field], width=58, show="•" if secret else "")
            e.grid(row=row + 1, column=0, columnspan=2, sticky="ew")
            if secret:
                self.secret_entries.append(e)
            row += 2
        test = ttk.Frame(f)
        test.grid(row=row, column=0, columnspan=2, sticky="w", pady=(10, 0))
        result = ttk.Label(test, text="", wraplength=420, justify="left")
        btn = ttk.Button(test, text="🔌 測試連線", command=lambda: self._test_key(key, v, btn, result))
        btn.pack(side="left")
        result.pack(side="left", padx=(8, 0))
        Tooltip(btn, "用上面的金鑰查一次（不用先儲存）；只連到這家的官方 API。")
        self.vars[key] = v
        return f

    def _test_key(self, key: str, v: dict, btn, result) -> None:
        """不用儲存、關掉設定視窗，就知道金鑰能不能用。"""
        value = v["api_key"].get().strip()
        if not value:
            result.configure(text="請先貼上金鑰。", foreground="#D93025")
            return
        if bad_key(value):
            result.configure(text="金鑰裡有空白或換行，請重新貼上。", foreground="#D93025")
            return
        btn.configure(state="disabled")
        result.configure(text="測試中…", foreground="#5F6368")
        settings = dict(self.settings["providers"][key])

        def work():
            try:
                res = PROVIDERS[key].fetch(settings, {"api_key": value})
            except Exception as exc:  # noqa: BLE001
                res = ProviderResult(BRAND[key][0], errors=[describe_error(exc)])

            def show():
                if not result.winfo_exists():
                    return
                btn.configure(state="normal")
                if res.errors:
                    result.configure(text="✖ " + res.errors[0], foreground="#D93025")
                elif res.metrics:
                    m = res.metrics[0]
                    result.configure(text=f"✔ 金鑰有效：{m.label} {m.value}", foreground="#1E8E3E")
                else:
                    result.configure(text="✔ 金鑰有效（沒有讀到餘額）", foreground="#1E8E3E")
            self.after(0, show)
        threading.Thread(target=work, daemon=True).start()

    BROWSERS = {"Google Chrome": "chrome", "Microsoft Edge": "msedge"}
    MODES = {"平常的瀏覽器＋擴充功能（沿用登入，建議）": "extension",
             "專用瀏覽器設定檔（需在程式開的視窗另外登入）": "profile"}

    def _web_tab(self, nb) -> ttk.Frame:
        f = ttk.Frame(nb, padding=12)
        web = self.settings["web"]
        ttk.Label(f, text="「網頁額度」分頁使用的瀏覽器與網址。網站改版後網址失效時，可在這裡修改。",
                  wraplength=560, justify="left").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(f, text="讀取方式").grid(row=1, column=0, sticky="w", pady=(10, 0))
        mode = next((k for k, v in self.MODES.items() if v == web.get("mode")), next(iter(self.MODES)))
        self.web_mode = tk.StringVar(value=mode)
        ttk.Combobox(f, textvariable=self.web_mode, values=list(self.MODES), state="readonly",
                     width=44).grid(row=1, column=1, columnspan=2, sticky="w", pady=(10, 0))
        ttk.Label(f, text="瀏覽器").grid(row=2, column=0, sticky="w", pady=(6, 0))
        label = next((k for k, v in self.BROWSERS.items() if v == web.get("browser")), "Google Chrome")
        self.web_browser = tk.StringVar(value=label)
        ttk.Combobox(f, textvariable=self.web_browser, values=list(self.BROWSERS), state="readonly",
                     width=18).grid(row=2, column=1, sticky="w", pady=(6, 0))
        self.web_headless = tk.BooleanVar(value=web.get("headless", False))
        ttk.Checkbutton(f, text="專用瀏覽器模式：讀取時隱藏視窗（較容易被網站的機器人驗證擋下）",
                        variable=self.web_headless).grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 6))
        # 網站清單：和「☑ 選擇項目」一樣依分類分組，每個分類一個子分頁（不用捲動區塊：
        # Windows 上放在 Canvas 捲動區塊裡的勾選框會顯示成全空，容易誤按「儲存」把網站全關掉）
        ttk.Label(f, text="勾選要顯示、要讀取的網站（和主畫面「☑ 選擇項目」是同一個設定）；網址和方案可以修改。",
                  wraplength=600, justify="left").grid(row=4, column=0, columnspan=4, sticky="w", pady=(4, 2))
        cats = ttk.Notebook(f)
        cats.grid(row=5, column=0, columnspan=4, sticky="ew", pady=(0, 0))
        self.web_vars: dict[str, tuple[tk.BooleanVar, tk.StringVar, tk.StringVar]] = {}
        for cat, keys in SITE_CATEGORIES:
            keys = [k for k in keys if k in web_reader.DEFAULT_SITES]
            if not keys:
                continue
            tab = ttk.Frame(cats, padding=(8, 6))
            cats.add(tab, text=cat)
            group_var = tk.BooleanVar()
            members: list[tk.BooleanVar] = []

            def sync_group(members=members, group_var=group_var) -> None:
                group_var.set(all(m.get() for m in members))

            def toggle_group(members=members, group_var=group_var) -> None:
                for m in members:
                    m.set(group_var.get())

            ttk.Checkbutton(tab, text=f"整組選取（{len(keys)}）", variable=group_var,
                            command=toggle_group).grid(row=0, column=0, sticky="w", pady=(0, 4))
            ttk.Label(tab, text="網址").grid(row=0, column=1, sticky="w", pady=(0, 4))
            ttk.Label(tab, text="方案（空白＝自動偵測）").grid(row=0, column=3, sticky="w", padx=(6, 0), pady=(0, 4))
            for r, key in enumerate(keys, start=1):
                site = web_reader.DEFAULT_SITES[key]
                ss = web["sites"].get(key, {})
                en = tk.BooleanVar(value=ss.get("enabled", True))
                ttk.Checkbutton(tab, text=site["name"], variable=en, command=sync_group).grid(
                    row=r, column=0, sticky="w", padx=(0, 8), pady=2)
                url = tk.StringVar(value=ss.get("url") or site["url"])
                ttk.Entry(tab, textvariable=url, width=46).grid(row=r, column=1, sticky="w", pady=2)
                reset = ttk.Button(tab, text="↺", width=2, style="Icon.TButton",
                                   command=lambda u=url, d=site["url"]: u.set(d))
                reset.grid(row=r, column=2, sticky="w", padx=(2, 0), pady=2)
                Tooltip(reset, "還原預設網址：" + site["url"])
                plan = tk.StringVar(value=ss.get("plan", ""))
                ttk.Entry(tab, textvariable=plan, width=20).grid(row=r, column=3, sticky="w", padx=(6, 0), pady=2)
                self.web_vars[key] = (en, url, plan)
                members.append(en)
            sync_group()
        row = 6
        # Grok 用量頁只寫重設日期，時間由使用者設定（每個帳號依訂閱時間不同）
        gr = web.get("weekly_reset", {}).get("grok", {})
        ttk.Label(f, text="Grok 每週重設").grid(row=row, column=0, sticky="w", pady=(10, 0))
        wbox = ttk.Frame(f)
        wbox.grid(row=row, column=1, columnspan=3, sticky="w", pady=(10, 0))
        self.grok_weekday = tk.StringVar(value="週" + web_reader.WEEKDAYS[int(gr.get("weekday", 4)) % 7])
        ttk.Combobox(wbox, textvariable=self.grok_weekday, state="readonly", width=5,
                     values=["週" + d for d in web_reader.WEEKDAYS]).pack(side="left")
        self.grok_time = tk.StringVar(value=gr.get("time", ""))
        ttk.Entry(wbox, textvariable=self.grok_time, width=7).pack(side="left", padx=6)
        ttk.Label(wbox, text="（24 小時制，例如 09:00；留空則照網頁顯示）").pack(side="left")
        row += 1
        ttk.Label(f, text="Higgsfield 點數").grid(row=row, column=0, sticky="w", pady=(6, 0))
        hbox = ttk.Frame(f)
        hbox.grid(row=row, column=1, columnspan=3, sticky="w", pady=(6, 0))
        self.higgs_total = tk.StringVar(value=str(web.get("credit_totals", {}).get("higgsfield", "") or ""))
        ttk.Entry(hbox, textvariable=self.higgs_total, width=8).pack(side="left")
        ttk.Label(hbox, text="每月").pack(side="left", padx=(10, 0))
        hr = web.get("monthly_reset", {}).get("higgsfield", {})
        self.higgs_day = tk.StringVar(value=str(hr.get("day", "") or ""))
        ttk.Entry(hbox, textvariable=self.higgs_day, width=4).pack(side="left", padx=2)
        ttk.Label(hbox, text="號").pack(side="left")
        self.higgs_time = tk.StringVar(value=hr.get("time", ""))
        ttk.Entry(hbox, textvariable=self.higgs_time, width=7).pack(side="left", padx=4)
        ttk.Label(hbox, text="重設（留空則不顯示）").pack(side="left")
        row += 1
        ttk.Label(f, text="Google Flow 點數").grid(row=row, column=0, sticky="w", pady=(6, 0))
        fbox = ttk.Frame(f)
        fbox.grid(row=row, column=1, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Label(fbox, text="每天").pack(side="left")
        self.flow_daily = tk.StringVar(value=str(web.get("credit_daily", {}).get("flow", "") or ""))
        ttk.Entry(fbox, textvariable=self.flow_daily, width=6).pack(side="left", padx=2)
        ttk.Label(fbox, text="點 ＋ 每月").pack(side="left")
        self.flow_total = tk.StringVar(value=str(web.get("credit_totals", {}).get("flow", "") or ""))
        ttk.Entry(fbox, textvariable=self.flow_total, width=8).pack(side="left", padx=2)
        ttk.Label(fbox, text="點（Google AI Pro：50＋1000；留空則只顯示剩餘）").pack(side="left")
        row += 1
        ttk.Button(f, text="清除專用瀏覽器的登入資料", command=self._clear_web_profile).grid(
            row=row, column=0, columnspan=2, sticky="w", pady=(12, 0))
        ttk.Label(f, text="專用瀏覽器資料位置：" + str(web_reader.profile_dir()), style="TLabel",
                  wraplength=560).grid(row=row + 1, column=0, columnspan=3, sticky="w", pady=(4, 0))
        return f

    def _clear_web_profile(self) -> None:
        if messagebox.askyesno("清除網頁登入資料",
                               "會刪除本程式專用瀏覽器的所有登入狀態（不影響你平常用的瀏覽器）。\n確定要清除嗎？",
                               parent=self):
            web_reader.clear_profile()
            messagebox.showinfo("完成", "已清除。下次讀取前請重新登入。", parent=self)

    def _general_tab(self, nb) -> ttk.Frame:
        f = ttk.Frame(nb, padding=12)
        up = ttk.Frame(f)
        up.pack(anchor="w", fill="x", pady=(0, 10))
        self.check_updates_var = tk.BooleanVar(value=bool(self.settings.get("check_updates", True)))
        ttk.Checkbutton(up, text="啟動時檢查有沒有新版本（最多一天一次，只提示、不自動安裝）",
                        variable=self.check_updates_var).pack(side="left")
        if hasattr(self.master, "check_updates"):
            ttk.Button(up, text="立即檢查", command=lambda: self.master.check_updates(manual=True)).pack(
                side="left", padx=(8, 0))
        ttk.Label(f, text="金鑰儲存在 Windows 認證管理員（服務名稱 AIQuotaMonitor），\n"
                          "其餘設定存在：\n" + str(config.config_path()),
                  justify="left").pack(anchor="w")
        ttk.Label(f, text="\n也可以用環境變數提供金鑰（優先使用）：\n" +
                          "\n".join(sorted(set(config.ENV_VARS.values()))),
                  justify="left").pack(anchor="w")
        return f

    def _toggle_show(self) -> None:
        for e in self.secret_entries:
            e.configure(show="" if self.show_var.get() else "•")

    def _save(self) -> None:
        # 先在副本上檢查、套用所有欄位；全部沒問題才寫入金鑰和設定檔。
        # （以前是先寫金鑰再檢查其他欄位：顯示「無法儲存」時，金鑰其實已經被改掉或刪掉了。）
        new = copy.deepcopy(self.settings)
        secrets_to_write: list[tuple[str, str, str]] = []
        try:
            for key, v in self.vars.items():
                ps = new["providers"][key]
                ps["enabled"] = bool(v["enabled"].get())
                for field, _label, secret in self.FIELDS[key]:
                    value = v[field].get().strip()
                    if secret:
                        if bad_key(value):
                            raise ValueError(f"{BRAND[key][0]} 的金鑰裡有空白或換行（可能複製時多貼了），請重新貼上。")
                        if value != config.get_secret(key, field, include_env=False):
                            secrets_to_write.append((key, field, value))
                    else:
                        ps[field] = value
            web = new["web"]
            t = self.grok_time.get().strip()
            if t:
                parts = t.replace("：", ":").split(":")
                if len(parts) != 2 or not all(p.isdigit() for p in parts) or int(parts[0]) > 23 or int(parts[1]) > 59:
                    raise ValueError("Grok 每週重設時間請用 24 小時制的「時:分」，例如 09:00")
                t = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
            web.setdefault("weekly_reset", {})["grok"] = {
                "weekday": web_reader.WEEKDAYS.index(self.grok_weekday.get()[-1]), "time": t}
            ht = self.higgs_total.get().strip().replace(",", "")
            if ht and not ht.isdigit():
                raise ValueError("Higgsfield 每月點數請填整數，例如 1000")
            web.setdefault("credit_totals", {})["higgsfield"] = int(ht) if ht else 0
            hd, htm = self.higgs_day.get().strip(), self.higgs_time.get().strip().replace("：", ":")
            if hd or htm:
                parts = htm.split(":")
                if (not hd.isdigit() or not 1 <= int(hd) <= 31 or len(parts) != 2
                        or not all(p.isdigit() for p in parts) or int(parts[0]) > 23 or int(parts[1]) > 59):
                    raise ValueError("Higgsfield 每月重設請填日期（1~31）和 24 小時制時間，例如 15 號 09:00")
                web.setdefault("monthly_reset", {})["higgsfield"] = {
                    "day": int(hd), "time": f"{int(parts[0]):02d}:{int(parts[1]):02d}"}
            else:
                web.setdefault("monthly_reset", {}).pop("higgsfield", None)
            fd = self.flow_daily.get().strip().replace(",", "")
            ft = self.flow_total.get().strip().replace(",", "")
            if (fd and not fd.isdigit()) or (ft and not ft.isdigit()):
                raise ValueError("Google Flow 點數請填整數，例如每天 50、每月 1000")
            web.setdefault("credit_daily", {})["flow"] = int(fd) if fd else 0
            web.setdefault("credit_totals", {})["flow"] = int(ft) if ft else 0
            new["check_updates"] = bool(self.check_updates_var.get())
            web["mode"] = self.MODES[self.web_mode.get()]
            web["browser"] = self.BROWSERS[self.web_browser.get()]
            web["headless"] = bool(self.web_headless.get())
            for key, (en, url, plan) in self.web_vars.items():
                u = url.get().strip()
                if u and web["mode"] == "extension" and not ext_bridge.url_allowed(u):
                    raise ValueError(f"{web_reader.DEFAULT_SITES[key]['name']} 的網址不在擴充功能可以讀取的網站裡：{u}\n"
                                     "請改回該網站的網址（https://…），或清空改用預設網址。")
                # 和預設網址一樣就存空白：之後預設網址更新時會自動跟著換
                web["sites"][key] = {"enabled": bool(en.get()),
                                     "url": "" if u == web_reader.DEFAULT_SITES[key]["url"] else u,
                                     "plan": plan.get().strip()}
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("無法儲存", describe_error(exc), parent=self)
            return
        done = []
        try:
            for key, field, value in secrets_to_write:
                config.set_secret(key, field, value)
                done.append(f"{key}.{field}")
            config.save_settings(new, force=True)  # 使用者按了儲存：設定檔先前讀不到時也寫回
        except Exception as exc:  # noqa: BLE001
            # 金鑰是一筆一筆寫的：說清楚哪些已經寫入，不要把部分成功講成全部失敗（或全部成功）
            msg = describe_error(exc)
            if done:
                msg += "\n\n這些金鑰已經更新：" + "、".join(done) + "\n其他設定還沒有儲存，設定視窗保持開著。"
            messagebox.showerror("無法儲存", msg, parent=self)
            return
        # 主視窗和設定視窗共用同一個設定物件：儲存成功後才換成新內容
        self.settings.clear()
        self.settings.update(new)
        self.destroy()
        self.on_save()


# ---------------------------------------------------------------- 主視窗

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"AI Usage Dashboard v{__version__}")
        self.web_cols = 4
        self.minsize(760, 520)
        self.configure(bg="#F1F3F4")
        self.font = pick_font()
        self._setup_style()

        self.settings = config.load_settings()
        self.geometry(self._safe_geometry(self.settings.get("window_geometry")))  # 記住上次的視窗大小與位置
        if self.settings.get("window_zoomed"):
            try:
                self.state("zoomed")
            except tk.TclError:
                pass
        self.results: queue.Queue = queue.Queue()
        self.executor = ThreadPoolExecutor(max_workers=3)
        self.pending: set[str] = set()
        # API 查詢的世代：停用或換了設定／金鑰後，還在路上的舊查詢結果就丟掉（不更新卡片）
        self.api_gen: dict[str, int] = {}
        self.api_inflight: dict[str, tuple] = {}  # 正在查詢的那次用的（設定, 金鑰）
        self.api_rerun: set[str] = set()  # 舊查詢做完後要用新設定再查一次
        self.lock = threading.Lock()
        self.auto_job: str | None = None

        top = ttk.Frame(self, padding=(14, 12), style="Top.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="AI Usage Dashboard", style="AppTitle.TLabel").pack(side="left")
        # 有新版時才顯示；按下去用瀏覽器打開下載頁（不自動下載、不自動安裝）
        self.update_url = updater.RELEASES_URL
        self.update_btn = ttk.Button(top, text="", style="Update.TButton",
                                     command=lambda: webbrowser.open(self.update_url))
        ttk.Button(top, text="⚙ 設定", command=self.open_settings).pack(side="right")
        ttk.Button(top, text="❓ 使用說明", command=self.open_help).pack(side="right", padx=(0, 6))
        self.links_btn = ttk.Button(top, text="🌐 用量頁面", command=self._show_links_menu)
        self.links_btn.pack(side="right", padx=(0, 6))
        self.links_menu = self._build_links_menu()

        self.statusbar = ttk.Label(self, text="", style="Status.TLabel", padding=(14, 4))
        self.statusbar.pack(fill="x", side="bottom")

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=(6, 4))
        self.web_executor = ThreadPoolExecutor(max_workers=1)
        self.web_busy = False
        self.web_progress = pipeline.ReadProgress()
        self.web_cards: dict[str, ProviderCard] = {}
        self.agy_retry = False
        self.agy_reading = False
        self.browser_running = False  # 擴充功能／專用瀏覽器的讀取還沒結束（web_done 還沒來）
        self.read_gen = 0  # 第幾次「讀取」：停止或重讀之後，舊的 agy 結果晚到就丟掉
        self.agy_fail_reason = ""
        self.bridge = ext_bridge.Bridge()
        try:  # 先開好本機伺服器，擴充功能會自己連上，按「讀取」時就不用開分頁、不會把瀏覽器拉到前景
            self.bridge.listen()
        except OSError:
            pass
        if ext_bridge.installed_extension_dir().exists():
            try:  # 已安裝過：把新版擴充功能檔案更新過去，使用者只要在 chrome://extensions 按重新載入
                ext_bridge.prepare_extension()
            except OSError:
                pass
        self.notebook.add(self._build_web_tab(), text="  📊 網頁額度  ")
        # API 分頁自己的工具列：「更新」「自動更新」只管 API，放在網頁分頁上方容易被以為也會更新網頁卡片
        api_tab = ttk.Frame(self.notebook, style="Bg.TFrame")
        self.notebook.add(api_tab, text="  API 額度（自動查詢）  ")
        abar = ttk.Frame(api_tab, padding=(10, 8), style="Bg.TFrame")
        abar.pack(fill="x")
        self.api_btn = ttk.Button(abar, text="⟳ 更新 API 額度", style="Primary.TButton", command=self.refresh_all)
        self.api_btn.pack(side="left")
        ttk.Label(abar, text="自動更新：", style="Links.TLabel", background="#F1F3F4").pack(side="left", padx=(14, 2))
        self.refresh_var = tk.StringVar(value=self._refresh_label())
        cb = ttk.Combobox(abar, textvariable=self.refresh_var, values=list(REFRESH_CHOICES),
                          state="readonly", width=8)
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", self._on_refresh_choice)
        ttk.Label(abar, text="只查 DeepSeek、TypeSafe、Poe 的官方 API；不會讀網頁額度。", style="Links.TLabel",
                  background="#F1F3F4").pack(side="left", padx=(12, 0))
        grid = ttk.Frame(api_tab, padding=(4, 0, 4, 0), style="Bg.TFrame")
        grid.pack(fill="both", expand=True)
        self.cards: dict[str, ProviderCard] = {}
        for i, key in enumerate(PROVIDERS):
            card = ProviderCard(grid, key, self.refresh_one, self.font)
            card.grid(row=0, column=i, sticky="nsew", padx=6, pady=8)
            self.cards[key] = card
        for i in range(max(3, len(PROVIDERS))):
            grid.columnconfigure(i, weight=1, uniform="cards")
        grid.rowconfigure(0, weight=1)
        self._update_statusbar()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._load_web_cache()
        self.after(60_000, self._tick_ages)
        self.after(150, self._poll)
        self.after(300, self.refresh_all)
        if config.LOAD_PROBLEM:
            self.after(900, lambda: messagebox.showwarning("設定檔", config.LOAD_PROBLEM, parent=self))
        if not self.settings.get("help_shown"):
            self.settings["help_shown"] = True  # 第一次使用：自動打開說明
            config.save_settings(self.settings)
            self.after(600, self.open_help)
        self._schedule_auto()
        self.after(5000, self._auto_update_check)
        self._bind_keys()
        self.after(800, self._tick_ext_status)

    def _bind_keys(self) -> None:
        """快捷鍵：F5／Ctrl+R 更新目前分頁、Esc 停止讀取、Ctrl+, 設定（子視窗按 Esc 關閉）。"""
        def refresh(_e=None):
            if self.notebook.index("current") == 0:
                if not self.web_busy:
                    self.read_web(None)
            else:
                self.refresh_all()
            return "break"

        for seq in ("<F5>", "<Control-r>", "<Control-R>"):
            self.bind(seq, refresh)
        self.bind("<Escape>", lambda _e: self.stop_web())
        self.bind("<Control-comma>", lambda _e: self.open_settings())

    # ---- 樣式
    def _setup_style(self) -> None:
        s = ttk.Style(self)
        if "vista" in s.theme_names():
            s.theme_use("vista")
        elif "clam" in s.theme_names():
            s.theme_use("clam")
        f = self.font
        s.configure(".", font=(f, 10))
        s.configure("Bg.TFrame", background="#F1F3F4")
        s.configure("Top.TFrame", background="#FFFFFF")
        s.configure("Top.TLabel", background="#FFFFFF")
        s.configure("Links.TFrame", background="#F8F9FA")
        s.configure("Links.TLabel", background="#F8F9FA", foreground="#3C4043")
        s.configure("AppTitle.TLabel", background="#FFFFFF", font=(f, 15, "bold"))
        s.configure("Card.TFrame", background="#FFFFFF", relief="solid", borderwidth=1)
        s.configure("Primary.TButton", font=(f, 10, "bold"))
        s.configure("ExtStatus.TLabel", background="#F1F3F4", font=(f, 9))
        s.configure("Inner.TFrame", background="#FFFFFF", relief="flat", borderwidth=0)
        s.configure("Card.TLabel", background="#FFFFFF")
        s.configure("CardTitle.TLabel", background="#FFFFFF", font=(f, 12, "bold"))
        s.configure("CardStatus.TLabel", background="#FFFFFF", font=(f, 9))
        s.configure("Icon.TButton", padding=(0, 1))
        s.configure("Value.TLabel", background="#FFFFFF", font=(f, 10, "bold"))
        s.configure("Note.TLabel", background="#FFFFFF", foreground="#5F6368", font=(f, 9))
        s.configure("Error.TLabel", background="#FFFFFF", foreground="#D93025", font=(f, 9))
        # 期限提醒：3 天內紅色、7 天內橘色
        s.configure("UrgentValue.TLabel", background="#FFFFFF", foreground="#D93025", font=(f, 10, "bold"))
        s.configure("SoonValue.TLabel", background="#FFFFFF", foreground="#E37400", font=(f, 10, "bold"))
        # 很長的數值（金額「US$10.25 / US$500」、到期時間「⏰ 12/25 15:59 到期」）：字小一號，卡片才放得下
        s.configure("SmallValue.TLabel", background="#FFFFFF", font=(f, 9, "bold"))
        s.configure("SmallUrgentValue.TLabel", background="#FFFFFF", foreground="#D93025", font=(f, 9, "bold"))
        s.configure("SmallSoonValue.TLabel", background="#FFFFFF", foreground="#E37400", font=(f, 9, "bold"))
        s.configure("UrgentNote.TLabel", background="#FFFFFF", foreground="#D93025", font=(f, 9, "bold"))
        s.configure("SoonNote.TLabel", background="#FFFFFF", foreground="#E37400", font=(f, 9))
        s.configure("UrgentBanner.TLabel", background="#FCE8E6", foreground="#C5221F", font=(f, 9, "bold"))
        s.configure("SoonBanner.TLabel", background="#FEF7E0", foreground="#B06000", font=(f, 9, "bold"))
        s.configure("Fix.TLabel", background="#FFF8F7", foreground="#3C4043", font=(f, 9))
        s.configure("Overview.TFrame", background="#F1F3F4")
        s.configure("OverviewCell.TFrame", background="#FFFFFF", relief="solid", borderwidth=1)
        s.configure("OverviewName.TLabel", background="#FFFFFF", font=(f, 9, "bold"))
        s.configure("OverviewValue.TLabel", background="#FFFFFF", font=(f, 9, "bold"))
        s.configure("OverviewSub.TLabel", background="#FFFFFF", foreground="#5F6368", font=(f, 8))
        s.configure("Update.TButton", foreground="#1E8E3E", font=(f, 10, "bold"))
        s.configure("Section.TLabel", foreground="#1A73E8", font=(f, 9, "bold"))  # 設定裡的分類標題
        s.configure("Deadline.TLabel", background="#FCE8E6", foreground="#C5221F", font=(f, 10, "bold"))
        s.configure("Status.TLabel", background="#E8EAED", foreground="#3C4043", font=(f, 9))
        for name, color in (("Green", "#34A853"), ("Amber", "#FBBC04"), ("Red", "#EA4335")):
            s.configure(f"{name}.Horizontal.TProgressbar", background=color, troughcolor="#E8EAED",
                        thickness=8)

    # ---- 查詢
    def refresh_all(self) -> None:
        for key in PROVIDERS:
            self.refresh_one(key)

    def refresh_one(self, key: str) -> None:
        ps = self.settings["providers"][key]
        card = self.cards[key]
        if not ps.get("enabled", True):
            with self.lock:
                self.api_gen[key] = self.api_gen.get(key, 0) + 1  # 還在路上的查詢作廢
                self.api_rerun.discard(key)
            card.set_disabled()
            return
        secrets = config.get_secrets(key)
        settings = dict(ps)
        with self.lock:
            if key in self.pending:
                if self.api_inflight.get(key) != (settings, secrets):
                    # 查詢途中換了設定或金鑰：舊結果作廢，做完後用新設定再查一次
                    self.api_gen[key] = self.api_gen.get(key, 0) + 1
                    self.api_rerun.add(key)
                return
            self.pending.add(key)
            self.api_gen[key] = gen = self.api_gen.get(key, 0) + 1
            self.api_inflight[key] = (settings, secrets)
        card.set_loading()
        self._update_statusbar()
        self.executor.submit(self._worker, key, settings, secrets, gen)

    def _worker(self, key: str, settings: dict, secrets: dict, gen: int = 0) -> None:
        try:
            res = PROVIDERS[key].fetch(settings, secrets)
        except Exception as exc:  # noqa: BLE001
            res = ProviderResult(BRAND[key][0], errors=[describe_error(exc)])
        res.raw["api_gen"] = gen
        self.results.put(("api", key, res))

    def _api_done(self, key: str, res) -> bool:
        """API 查詢回來：清掉等待標記；回傳這個結果還算不算數（停用、換設定之後的舊結果不算）。"""
        with self.lock:
            self.pending.discard(key)
            self.api_inflight.pop(key, None)
            raw = getattr(res, "raw", None)
            gen = raw.pop("api_gen", 0) if isinstance(raw, dict) else 0
            current = gen in (0, self.api_gen.get(key, 0))
            rerun = key in self.api_rerun
            self.api_rerun.discard(key)
        if rerun:
            self.after(0, lambda: self.refresh_one(key))
        return current and not rerun

    def _poll(self) -> None:
        # 一則結果處理出錯，不能讓整個輪詢停掉（不然之後的卡片都會一直停在「讀取中」）
        try:
            for _ in range(200):
                try:
                    item = self.results.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle_result(*item)
                except Exception as exc:  # noqa: BLE001
                    self._result_failed(item, exc)
        finally:
            self.after(150, self._poll)

    def _result_failed(self, item, exc: Exception) -> None:
        kind, key, _res = item
        msg = f"處理讀取結果時發生錯誤：{describe_error(exc)}（請按「讀取」再試一次；一直發生請回報）"
        try:
            if kind == "api":
                if self._api_done(key, _res) and key in self.cards:
                    self.cards[key].show_result(ProviderResult(BRAND[key][0], errors=[msg]))
            elif kind in ("agy", "agy_fail") and key != self.read_gen:
                pass  # 停止或重讀之前的 agy 結果：不管它
            elif (kind == "web" and key in self.web_cards) or kind == "agy":
                key = "antigravity" if kind == "agy" else key
                name = web_reader.DEFAULT_SITES.get(key, {}).get("name", key)
                failed = ProviderResult(name, errors=[msg])
                self.web_progress.record(key, failed)
                self.web_cards[key].show_result(failed)
                if kind == "agy":
                    self.agy_reading = False
                    self._web_idle()
            elif kind == "agy_fail":
                self.agy_reading = False
                self._web_idle()
            elif kind == "web_done":
                self.browser_running = False
                self._web_idle()
            self._update_statusbar()
        except Exception:  # noqa: BLE001 - 連顯示錯誤都失敗：至少不要讓輪詢停掉
            pass

    def _handle_result(self, kind: str, key, res) -> None:
        if kind == "api":
            if not self._api_done(key, res):
                return  # 停用或換了設定之後才回來的舊結果
            if not self.settings["providers"].get(key, {}).get("enabled", True):
                self.cards[key].set_disabled()
                return
            self.cards[key].show_result(res)
        elif kind == "web":
            self._show_web(key, res)
        elif kind == "agy":
            # agy 指令讀到的 Antigravity；key 是當時的讀取編號（停止或重讀之後晚到的就丟掉）
            if key == self.read_gen and self.agy_reading:
                self.agy_reading = False
                self._show_web("antigravity", res)
                self._web_idle()
        elif kind == "web_done":
            self.browser_running = False
            if res and not self.web_progress.stopped:
                messagebox.showerror("網頁讀取", res, parent=self)
            self._finish_pending(res)
            self._web_idle()
        elif kind == "update":
            self._checking_update = False
            self._update_checked(bool(key), res)
        elif kind == "agy_fail":
            # agy 指令讀不到：改用原本的瀏覽器讀取（正在讀其他網站就等讀完再補；按了停止就不補）
            if key == self.read_gen and self.agy_reading:
                self.agy_reading = False
                self.agy_fail_reason = res
                if not self.web_progress.stopped:
                    self.agy_retry = True
                self._web_idle()
        self._update_statusbar()

    def _show_web(self, key: str, res: ProviderResult) -> None:
        # 和 aiud 共用同一份後處理（pipeline.py）：解析 → 套用設定 → 方案 → 診斷 → 快取
        lead = ""
        if key == "antigravity" and self.agy_fail_reason and not res.raw.get("source"):
            lead = f"agy 指令讀取失敗（{self.agy_fail_reason}），改用瀏覽器讀取。"
            self.agy_fail_reason = ""
        res = pipeline.finish_web_result(res, key, self.settings, lead_note=lead)
        self.web_progress.record(key, res)
        self.web_cards[key].show_result(res)
        self._schedule_overview()


    def _schedule_overview(self) -> None:
        """總覽列和到期提醒列：全部讀取時每讀完一站就重畫會閃爍、卡住畫面，合併成 0.15 秒內畫一次。"""
        if getattr(self, "_overview_job", None):
            self.after_cancel(self._overview_job)

        def run():
            self._overview_job = None
            self._update_ranking_hint()
            self._update_deadline_bar()
        self._overview_job = self.after(150, run)
    def _finish_pending(self, msg: str = "", only: list[str] | None = None) -> None:
        """讀取結束（或停止）時還沒有結果的卡片：不要一直停在「查詢中」，改顯示上次的資料或原因。"""
        stopped = self.web_progress.stopped
        for k in self.web_progress.pending():
            if only is not None and k not in only:
                continue
            if k == "antigravity" and (self.agy_reading or self.agy_retry):
                continue  # agy 指令還在讀，或等一下要改用瀏覽器補讀
            if k not in self.web_cards:
                continue
            res = ProviderResult(web_reader.DEFAULT_SITES[k]["name"],
                                 errors=["已停止讀取。" if stopped else (msg or "沒有讀到這個網站的結果。")])
            if stopped:
                res.raw["system_event"] = "cancelled"
            self._show_web(k, res)

    def _web_idle(self) -> None:
        """瀏覽器和 agy 指令都讀完了：解除「讀取中」；agy 失敗的話接著用瀏覽器補讀 Antigravity。"""
        if self.browser_running or self.agy_reading:
            return
        self.web_busy = False
        if self.agy_retry:
            self.agy_retry = False
            if not self.web_progress.stopped:
                self.read_web(["antigravity"], use_cli=False, more=True)

    # ---- 網頁額度
    def _build_web_tab(self) -> ttk.Frame:
        tab = ttk.Frame(self.notebook, style="Bg.TFrame")
        bar = ttk.Frame(tab, padding=(10, 8), style="Bg.TFrame")
        bar.pack(fill="x")
        # 主操作：「▶ 全部讀取」讀取中直接變成「⏹ 停止讀取」（不佔兩格）；有沒讀到的才能按「↻ 重讀失敗」
        self.read_all_btn = ttk.Button(bar, text="▶ 全部讀取", style="Primary.TButton", width=16,
                                       command=self._read_or_stop)
        self.read_all_btn.pack(side="left")
        Tooltip(self.read_all_btn, "讀取勾選的網站（F5）；讀取中再按一次停止（Esc）")
        self.retry_btn = ttk.Button(bar, text="↻ 重讀失敗", command=self.retry_failed, state="disabled")
        self.retry_btn.pack(side="left", padx=(6, 0))
        Tooltip(self.retry_btn, lambda: ("只重讀這些沒讀到的網站：" + "、".join(self._site_name(k) for k in self._retry_keys()))
                if self._retry_keys() else "全部都讀到了，沒有要重讀的網站。")
        ttk.Button(bar, text="🏆 建議用哪家", command=self.open_ranking).pack(side="left", padx=(14, 0))
        ttk.Button(bar, text="☑ 選擇項目", command=self.open_site_picker).pack(side="left", padx=(6, 0))
        # 不常用的收進「⋯ 工具」
        tools = ttk.Menubutton(bar, text="⋯ 工具")
        menu = tk.Menu(tools, tearoff=False)
        menu.add_command(label="🧩 安裝擴充功能", command=self.open_extension_setup)
        menu.add_command(label="🛠 網站規則", command=self.open_site_rules)
        menu.add_separator()
        menu.add_command(label="❓ 網頁額度怎麼用", command=lambda: self.open_help("web"))
        tools.configure(menu=menu)
        tools.pack(side="left", padx=(6, 0))
        # 擴充功能連線狀態：不用按讀取、等 30 秒才知道有沒有連上；按一下打開安裝／疑難排解
        self.ext_status = ttk.Label(bar, text="", style="ExtStatus.TLabel", cursor="hand2")
        self.ext_status.pack(side="right")
        self.ext_status.bind("<Button-1>", lambda _e: self.open_extension_setup())
        self._ext_tip = ""
        Tooltip(self.ext_status, lambda: self._ext_tip)
        # 所有卡片中快到期的免費重設／限時優惠（有才顯示）
        self.deadline_bar = ttk.Label(tab, style="Deadline.TLabel", padding=(12, 5), text="")
        self._deadline_anchor = bar
        # 總覽列：每個服務一格（名稱、剩餘額度小進度條、重設時間），依建議優先順序排；點一下跳到那張卡片
        self.overview = ttk.Frame(tab, style="Overview.TFrame", padding=(8, 6))
        # 卡片內容多寡不一：放在可捲動的區域，每張卡片保持完整高度
        outer = ttk.Frame(tab, style="Bg.TFrame")
        outer.pack(fill="both", expand=True)
        canvas = tk.Canvas(outer, bg="#F1F3F4", highlightthickness=0)
        sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        grid = ttk.Frame(canvas, padding=(4, 0, 4, 0), style="Bg.TFrame")
        win = canvas.create_window((0, 0), window=grid, anchor="nw")
        grid.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        def on_resize(e):
            canvas.itemconfigure(win, width=e.width)
            # 欄數跟著視窗寬度變：每張卡片至少約 300 點寬（依螢幕縮放比例換算）
            scale = max(1.0, self.winfo_fpixels("1i") / 96)
            cols = max(1, min(6, int(e.width // (300 * scale))))
            if cols != self.web_cols:
                self.web_cols = cols
                self._layout_web_cards()
                if self.overview.winfo_ismapped():
                    self._update_overview()

        canvas.bind("<Configure>", on_resize)

        def wheel(event):
            try:
                if event.widget.winfo_toplevel() is not self:
                    return  # 在說明、設定等子視窗裡捲動：不要帶動後面的主畫面
            except (AttributeError, tk.TclError):
                return
            if canvas.yview() == (0.0, 1.0):
                return  # 不需要捲動
            step = -1 if getattr(event, "num", 0) == 4 or getattr(event, "delta", 0) > 0 else 1
            canvas.yview_scroll(step * 2, "units")

        def bind_wheel(_e):
            canvas.bind_all("<MouseWheel>", wheel)
            canvas.bind_all("<Button-4>", wheel)
            canvas.bind_all("<Button-5>", wheel)

        def unbind_wheel(_e):
            for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                canvas.unbind_all(seq)

        outer.bind("<Enter>", bind_wheel)
        outer.bind("<Leave>", unbind_wheel)
        self.web_canvas = canvas
        self.web_grid = grid
        self._web_outer = outer
        for key, site in web_reader.DEFAULT_SITES.items():
            card = ProviderCard(grid, key, lambda k: self.read_web([k]), self.font,
                                name=site["name"], color=site["color"], refresh_text="讀取",
                                # 按鈕由右往左排（畫面：↗ 開啟、🔑 登入、⟳ 讀取、⋯ 詳細）
                                extra_buttons=[("🔑", "登入：用你平常的瀏覽器打開網站登入",
                                                lambda k=key: self.open_web_login(k)),
                                               ("↗", "開啟：在瀏覽器打開這個服務",
                                                lambda k=key: self.open_web_home(k))],
                                is_web=True,
                                actions={"login": lambda k=key: self.open_web_login(k),
                                         "open": lambda k=key: self.open_web_home(k),
                                         "rules": self.open_site_rules,
                                         "ext": self.open_extension_setup})
            card.footer.configure(text="ℹ 尚未讀取。")
            self.web_cards[key] = card
        self._layout_web_cards()
        return tab

    def _site_enabled(self, key: str) -> bool:
        return self.settings["web"]["sites"].get(key, {}).get("enabled", True)

    def _layout_web_cards(self) -> None:
        """只把要讀取的項目排在主畫面（取消勾選的項目隱藏，不讀取）。"""
        grid, cols = self.web_grid, self.web_cols
        for c in range(6):
            grid.columnconfigure(c, weight=1 if c < cols else 0, uniform="web" if c < cols else "")
        shown = [k for k in web_reader.DEFAULT_SITES if self._site_enabled(k)]
        for key, card in self.web_cards.items():
            card.grid_remove()
        for i, key in enumerate(shown):
            self.web_cards[key].grid(row=i // cols, column=i % cols, sticky="nsew", padx=6, pady=6)
        for r in range(len(web_reader.DEFAULT_SITES)):
            # 卡片最少的高度，內容多時會自動加高；沒用到的列不佔空間
            grid.rowconfigure(r, minsize=250 if r < (len(shown) + cols - 1) // cols else 0)
        if not shown:
            self.web_empty = getattr(self, "web_empty", None) or ttk.Label(
                grid, text="目前沒有要讀取的項目：請按上方「☑ 選擇項目」勾選。", style="Note.TLabel")
            self.web_empty.grid(row=0, column=0, columnspan=cols, sticky="w", padx=10, pady=20)
        elif getattr(self, "web_empty", None):
            self.web_empty.grid_remove()

    def open_site_rules(self) -> None:
        """「🛠 網站規則」：看目前用哪一版規則、從 GitHub 檢查更新（熱修補）、還原內建規則。"""
        win = tk.Toplevel(self)
        win.title("網站規則")
        win.transient(self)
        close_on_escape(win)
        win.resizable(False, False)
        frm = ttk.Frame(win, padding=16)
        frm.pack(fill="both", expand=True)
        info = ttk.Label(frm, text="", justify="left", wraplength=460)
        info.pack(anchor="w")
        ttk.Label(frm, justify="left", wraplength=460, style="Note.TLabel", text=(
            "網站規則決定讀取時要等哪些字、要點哪些選單、怎麼判斷「未登入／被人機驗證擋住／找不到用量」。"
            "網站改版、卡片出現「🧩 找不到用量」時，先按「檢查更新」：會從本專案的 GitHub 下載最新規則，"
            "不用更新程式、也不用重新載入擴充功能。\n"
            "規則只有文字比對，不含程式碼；擴充功能不點購買、升級、領取、登出按鈕的限制寫在程式裡，規則改不掉。"
            "只有按「檢查更新」時才會連線到 GitHub。")).pack(anchor="w", pady=(8, 12))
        msg = ttk.Label(frm, text="", justify="left", wraplength=460)
        msg.pack(anchor="w", pady=(0, 10))

        def refresh():
            r = site_rules.load()
            info.configure(text=site_rules.summary(r) + "\n修補檔位置：" + str(site_rules.override_path()))

        def check():
            check_btn.configure(state="disabled")  # 檢查中：不能連按（不會同時下載、寫檔好幾次）
            msg.configure(text="檢查中…")
            win.update_idletasks()

            def work():
                ok, text = site_rules.check_update()

                def show():
                    if not win.winfo_exists():  # 檢查完之前視窗已經關了
                        return
                    check_btn.configure(state="normal")
                    msg.configure(text=("✔ " if ok else "") + text)
                    refresh()
                self.after(0, show)
            threading.Thread(target=work, daemon=True).start()

        def restore():
            site_rules.reset()
            msg.configure(text="已還原成程式內建的規則。")
            refresh()

        def open_folder():
            path = site_rules.override_path().parent
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606
            else:
                webbrowser.open(path.as_uri())

        btns = ttk.Frame(frm)
        btns.pack(fill="x")
        check_btn = ttk.Button(btns, text="檢查更新", command=check)
        check_btn.pack(side="left")
        ttk.Button(btns, text="還原內建規則", command=restore).pack(side="left", padx=6)
        ttk.Button(btns, text="開啟資料夾", command=open_folder).pack(side="left")
        ttk.Button(btns, text="關閉", command=win.destroy).pack(side="right")
        refresh()

    def open_site_picker(self) -> None:
        """「☑ 選擇項目」：勾選主畫面要顯示、要讀取的 AI 項目。"""
        win = tk.Toplevel(self)
        win.title("選擇要讀取的項目")
        win.transient(self)
        close_on_escape(win)
        win.resizable(False, False)
        f = ttk.Frame(win, padding=14)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="勾選要顯示在主畫面、按「全部讀取」時要讀的項目。\n沒勾的項目會隱藏，也不會讀取。"
                          "勾分類名稱可以整組選取或取消。",
                  justify="left").grid(row=0, column=0, sticky="w", pady=(0, 8))
        vars_: dict[str, tk.BooleanVar] = {}
        group_syncs: list = []
        for r, (cat, keys) in enumerate(SITE_CATEGORIES, start=1):
            keys = [k for k in keys if k in web_reader.DEFAULT_SITES]
            group_var = tk.BooleanVar()
            box = ttk.LabelFrame(f, padding=(10, 4, 10, 6))
            box.grid(row=r, column=0, sticky="ew", pady=(0, 8))
            members: list[tk.BooleanVar] = []

            def sync_group(members=members, group_var=group_var) -> None:
                group_var.set(all(m.get() for m in members))

            def toggle_group(members=members, group_var=group_var) -> None:
                for m in members:
                    m.set(group_var.get())

            box.configure(labelwidget=ttk.Checkbutton(box, text=f"{cat}（{len(keys)}）", variable=group_var,
                                                      command=toggle_group))
            for i, key in enumerate(keys):
                v = tk.BooleanVar(value=self._site_enabled(key))
                ttk.Checkbutton(box, text=web_reader.DEFAULT_SITES[key]["name"], variable=v,
                                command=sync_group).grid(row=i // 4, column=i % 4, sticky="w", padx=(0, 18), pady=2)
                vars_[key] = v
                members.append(v)
            for c in range(4):
                box.columnconfigure(c, minsize=130)
            sync_group()
            group_syncs.append(sync_group)
        row = len(SITE_CATEGORIES) + 1
        btns = ttk.Frame(f)
        btns.grid(row=row, column=0, sticky="ew", pady=(4, 0))

        def set_all(value: bool) -> None:
            for v in vars_.values():
                v.set(value)
            for sync in group_syncs:  # 分類的勾選框一起更新
                sync()

        def save() -> None:
            sites = self.settings["web"]["sites"]
            for key, v in vars_.items():
                sites.setdefault(key, {})["enabled"] = bool(v.get())
            config.save_settings(self.settings)
            self._revive_enabled_cards()
            self._layout_web_cards()
            self._update_ranking_hint()
            self._update_deadline_bar()
            win.destroy()

        ttk.Button(btns, text="全選", command=lambda: set_all(True)).pack(side="left")
        ttk.Button(btns, text="全不選", command=lambda: set_all(False)).pack(side="left", padx=6)
        ttk.Button(btns, text="取消", command=win.destroy).pack(side="right")
        ttk.Button(btns, text="確定", command=save).pack(side="right", padx=6)
        win.grab_set()

    def _load_web_cache(self) -> None:
        """程式剛開：先顯示上次成功讀取的數字（標成 Stale），按「讀取」後才換成即時資料。"""
        for key, card in self.web_cards.items():
            if self._site_enabled(key) and (res := web_cache.cached_result(key, why="程式剛啟動，還沒重新讀取。")):
                card.show_result(res)
        self._update_deadline_bar()
        self._update_ranking_hint()

    def _tick_ages(self) -> None:
        for card in list(self.web_cards.values()) + list(self.cards.values()):
            card.refresh_age()
        self.after(60_000, self._tick_ages)

    def _web_mode(self) -> str:
        return self.settings["web"].get("mode") or "extension"

    def _tick_ext_status(self) -> None:
        """工具列右邊的擴充功能狀態（每 1.5 秒更新）。"""
        try:
            self._show_ext_status()
        finally:
            self.after(1500, self._tick_ext_status)

    def _show_ext_status(self) -> None:
        if self._web_mode() != "extension":
            text, color = "專用瀏覽器模式", "#5F6368"
            self._ext_tip = "用專用瀏覽器讀取：第一次請按各卡片的「🔑 登入」。可以在設定裡改回「平常的瀏覽器＋擴充功能」。"
        else:
            have = self.bridge.connected_version()
            want = getattr(self, "_ext_want", "") or ext_bridge.extension_version()
            self._ext_want = want
            if self.bridge.connected() and have and have != want:
                text, color = f"🟠 擴充功能要重新載入（v{have} → v{want}）", "#B06000"
                self._ext_tip = "到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。按一下看步驟。"
            elif self.bridge.connected():
                text, color = "🟢 擴充功能已連線", "#1E8E3E"
                self._ext_tip = f"擴充功能 v{have or want}，本機埠 {self.bridge.base.rsplit(':', 1)[-1]}。"
            elif self.bridge.pair_problem:
                text, color = "🔴 擴充功能配對失敗", "#D93025"
                self._ext_tip = self.bridge.pair_problem
            else:
                text, color = "🟡 尚未偵測到擴充功能", "#B06000"
                self._ext_tip = ("沒安裝、被停用、或瀏覽器沒開時會這樣（讀取時程式會試著開分頁叫醒它）。"
                                 "按一下看安裝步驟。")
        if self.ext_status.cget("text") != text:
            self.ext_status.configure(text=text, foreground=color)

    def open_extension_setup(self) -> None:
        ExtensionDialog(self, self.font, self.settings["web"].get("browser") or "chrome")

    def _web_options(self) -> web_reader.BrowserOptions:
        web = self.settings["web"]
        return web_reader.BrowserOptions(channel=web.get("browser") or "chrome",
                                         headless=bool(web.get("headless")))

    def _web_site(self, key: str) -> tuple[str, str, str]:
        site = web_reader.DEFAULT_SITES[key]
        url = self.settings["web"]["sites"].get(key, {}).get("url") or site["url"]
        return key, site["name"], url

    def _ensure_web_consent(self) -> bool:
        web = self.settings["web"]
        if web.get("consent"):
            return True
        ok = messagebox.askyesno(
            "網頁額度讀取— 使用前請確認",
            "這個功能會打開你登入的 AI 網站用量頁面，並讀取頁面上的文字。\n\n"
            "• 多數 AI 服務的使用條款禁止自動化存取網站，可能導致帳號被限制，風險由你自行承擔。\n"
            "• 網站改版或機器人驗證可能讓讀取失敗；讀到的數字僅供參考。\n"
            "• 程式不會看到或儲存你的密碼；讀到的頁面文字只留在本機。\n"
            "• 只在你按下按鈕時讀取，不會自動定時執行。\n\n"
            "確定要啟用嗎？",
            parent=self)
        if ok:
            web["consent"] = True
            config.save_settings(self.settings)
        return ok

    def _web_start(self) -> bool:
        if self.web_busy:
            messagebox.showinfo("網頁讀取", "上一個網頁操作還在進行中（若開著登入視窗，請先關閉它）。",
                                parent=self)
            return False
        if not self._ensure_web_consent():
            return False
        self.web_busy = True
        return True

    def _read_agy(self, gen: int) -> bool:
        """有裝 Antigravity 的 agy 指令就用它讀（背景執行）；回傳 False＝沒裝，照舊用瀏覽器。"""
        if not self.settings["web"].get("antigravity_cli", True) or not agy_cli.find_agy():
            return False
        _key, name, url = self._web_site("antigravity")
        self.web_cards["antigravity"].set_loading()

        def job():
            try:
                self.results.put(("agy", gen, agy_cli.read_usage(name, url)))
            except Exception as exc:  # noqa: BLE001
                self.results.put(("agy_fail", gen, str(exc) or describe_error(exc)))

        threading.Thread(target=job, daemon=True).start()
        return True

    def read_web(self, keys: list[str] | None, use_cli: bool = True, more: bool = False) -> None:
        """more：接著上一次讀取補讀（例如 agy 指令失敗改用瀏覽器讀 Antigravity），進度不歸零。"""
        sites_cfg = self.settings["web"]["sites"]
        if keys is None:
            keys = [k for k in web_reader.DEFAULT_SITES if sites_cfg.get(k, {}).get("enabled", True)]
            for k in web_reader.DEFAULT_SITES:
                if k not in keys:
                    self.web_cards[k].set_disabled()
        # 先確認沒有其他讀取在跑、已同意條款，才開始任何讀取（包含 agy 指令）
        if not keys or not self._web_start():
            return
        if more:
            self.web_progress.add(keys)
        else:
            self.read_gen += 1
            self.web_progress.start(keys)
        if use_cli and "antigravity" in keys and self._read_agy(self.read_gen):
            keys = [k for k in keys if k != "antigravity"]
            self.agy_reading = True
        if not keys:  # 只讀 Antigravity，而且用 agy 指令：等它讀完才解除「讀取中」
            self._update_statusbar()
            return
        for k in keys:
            self.web_cards[k].set_loading()
        sites = [self._web_site(k) for k in keys]
        self.browser_running = True
        if self._web_mode() == "extension":
            try:
                self.bridge.start(sites, self.settings["web"].get("browser") or "chrome",
                                  lambda k, r: self.results.put(("web", k, r)),
                                  lambda msg: self.results.put(("web_done", None, msg)))
            except Exception as exc:  # noqa: BLE001
                self.results.put(("web_done", None, f"無法開始讀取：{describe_error(exc)}"))
            self._update_statusbar()
            return
        opts = self._web_options()

        def job():
            err = ""
            try:
                web_reader.read_sites(sites, opts, lambda k, r: self.results.put(("web", k, r)))
            except Exception as exc:  # noqa: BLE001
                err = describe_error(exc)
            self.results.put(("web_done", None, err))

        self.web_executor.submit(job)
        self._update_statusbar()

    def open_web_home(self, key: str) -> None:
        """「開啟」：用平常的 Chrome（設定裡選的瀏覽器）打開該服務的首頁。"""
        site = web_reader.DEFAULT_SITES[key]
        url = web_reader.HOME_URLS.get(key) or site["url"]
        try:
            ext_bridge.open_in_browser(url, self.settings["web"].get("browser") or "chrome")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("無法開啟瀏覽器", describe_error(exc), parent=self)
            return
        self.statusbar.configure(text=f"已在瀏覽器開啟 {site['name']}：{url}")

    def open_web_login(self, key: str) -> None:
        _k, name, url = self._web_site(key)
        if self._web_mode() == "extension":
            try:
                ext_bridge.open_in_browser(url, self.settings["web"].get("browser") or "chrome")
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("無法開啟瀏覽器", describe_error(exc), parent=self)
                return
            self.statusbar.configure(text=f"已在你平常的瀏覽器開啟 {name}：確認已登入後，回來按「讀取」。")
            return
        if not self._web_start():
            return
        self.browser_running = True
        opts = self._web_options()

        def job():
            err = ""
            try:
                web_reader.open_login_window(url, opts)
            except Exception as exc:  # noqa: BLE001
                err = f"無法開啟登入視窗：{describe_error(exc)}"
            self.results.put(("web_done", None, err))

        self.web_executor.submit(job)
        self._update_web_buttons()
        self.statusbar.configure(
            text=f"已開啟 {name} 的登入視窗：請在瀏覽器中登入，完成後關閉瀏覽器視窗，再按「讀取」。")

    def _site_name(self, key: str) -> str:
        return web_reader.DEFAULT_SITES.get(key, {}).get("name", key).replace(" 訂閱", "")

    def _can_stop(self) -> bool:
        return self.web_busy and bool(self.web_progress.pending()) and (
            self._web_mode() == "extension" or (self.agy_reading and not self.browser_running))

    def _read_or_stop(self) -> None:
        """主按鈕：沒在讀就「全部讀取」，讀取中就「停止讀取」。"""
        if self.web_busy:
            if self._can_stop():
                self.stop_web()
        else:
            self.read_web(None)

    def _update_web_buttons(self) -> None:
        if not hasattr(self, "read_all_btn"):
            return
        busy = getattr(self, "web_busy", False)
        retry = self._retry_keys()
        self.retry_btn.configure(state="normal" if not busy and retry else "disabled",
                                 text=f"↻ 重讀失敗 ({len(retry)})" if retry else "↻ 重讀失敗")
        if hasattr(self, "api_btn"):  # API 查詢中：「⟳ 更新 API 額度」也變灰色
            self.api_btn.configure(state="disabled" if self.pending else "normal")
        # 讀取中：主按鈕變成「⏹ 停止讀取 (3/14)」（還不能停的時候是灰色的「讀取中…」），卡片的 ⟳ 變灰色
        prog = self.web_progress
        count = f" ({len(prog.done)}/{len(prog.keys)})" if prog.keys else ""
        if not busy:
            self.read_all_btn.configure(state="normal", text="▶ 全部讀取")
        elif self._can_stop():
            self.read_all_btn.configure(state="normal", text="⏹ 停止讀取" + count)
        else:
            self.read_all_btn.configure(state="disabled", text="讀取中" + count + "…")
        for card in self.web_cards.values():
            card.set_refresh_enabled(not busy)

    def stop_web(self) -> None:
        """「⏹ 停止讀取」：讀完的卡片照常顯示，還沒讀完的改顯示上次的資料，可以馬上再按「讀取」。"""
        if not self.web_busy:
            return
        self.web_progress.stopped = True
        self.agy_retry = False
        if self.agy_reading:  # agy 指令停不下來：不等它，晚到的結果會被丟掉
            self.agy_reading = False
            self._finish_pending(only=["antigravity"])
        if self.browser_running and self._web_mode() == "extension":
            self.bridge.cancel("已停止讀取。")
        self._web_idle()
        self._update_statusbar()

    def retry_failed(self) -> None:
        keys = self._retry_keys()
        if keys:
            self.read_web(keys)

    def _retry_keys(self) -> list[str]:
        """沒讀到、而且還是啟用中的網站（設定裡剛停用的就不重讀）。"""
        return [k for k in self.web_progress.all_failed() if k in self.web_cards and self._site_enabled(k)]

    def _update_statusbar(self) -> None:
        self._update_web_buttons()
        api = ("API 查詢中：" + "、".join(BRAND[k][0] for k in self.pending) + "。") if self.pending else ""
        if getattr(self, "web_busy", False):
            # 網頁和 API 同時在讀：兩個都寫，網頁進度不會被 API 蓋掉
            if self.web_progress.pending() and (self._web_mode() == "extension" or self.agy_reading):
                text = self.web_progress.running_text(self._site_name) + "（瀏覽器在背景分頁讀取，完成後自動關閉）"
            elif self.web_progress.pending() and self.browser_running:
                text = self.web_progress.running_text(self._site_name) + "（專用瀏覽器讀取中）"
            elif self._web_mode() == "extension":
                text = "網頁讀取中…（瀏覽器會在背景分頁開啟各家用量頁面，完成後自動關閉）"
            else:
                text = "網頁操作進行中…（登入視窗開著時，請登入後關閉瀏覽器視窗）"
            self.statusbar.configure(text=text + api)
        elif self.pending:
            self.statusbar.configure(text=api)
        else:
            mins = self.settings.get("refresh_minutes", 0)
            auto = f"API 額度每 {mins} 分鐘自動更新" if mins else "API 自動更新已關閉"
            done = self.web_progress.summary_text(self._site_name) if hasattr(self, "web_progress") else ""
            self.statusbar.configure(text=f"完成。{done}{self._health_summary()}{auto}。金鑰只會傳送到各家官方 API（api.deepseek.com、api.typesafe.ai、api.poe.com）。")

    def _health_summary(self) -> str:
        """狀態列的健康總覽：「健康：正常 8、注意 1、異常 2。」"""
        cards = [c for k, c in getattr(self, "web_cards", {}).items() if self._site_enabled(k)]
        cards += list(getattr(self, "cards", {}).values())
        counts = {}
        for c in cards:
            if c.health != "idle":
                counts[c.health] = counts.get(c.health, 0) + 1
        if not counts:
            return ""
        parts = [f"{diagnose.HEALTH[h][1]} {counts[h]}" for h in ("ok", "warn", "bad") if counts.get(h)]
        return "健康：" + "、".join(parts) + "。"

    # ---- 自動更新
    def _refresh_label(self) -> str:
        mins = self.settings.get("refresh_minutes", 0)
        for label, m in REFRESH_CHOICES.items():
            if m == mins:
                return label
        return "關閉"

    def _on_refresh_choice(self, _event=None) -> None:
        self.settings["refresh_minutes"] = REFRESH_CHOICES[self.refresh_var.get()]
        config.save_settings(self.settings)
        self._schedule_auto()
        self._update_statusbar()

    def _schedule_auto(self) -> None:
        if self.auto_job:
            self.after_cancel(self.auto_job)
            self.auto_job = None
        mins = self.settings.get("refresh_minutes", 0)
        if mins:
            self.auto_job = self.after(mins * 60_000, self._auto_tick)

    def _auto_tick(self) -> None:
        self.refresh_all()
        self._schedule_auto()

    # ---- 其他
    def _build_links_menu(self) -> tk.Menu:
        """「🌐 用量頁面」按鈕的下拉選單：每個服務一個子選單，點了用預設瀏覽器打開。"""
        menu = tk.Menu(self, tearoff=False)
        for name, _color, items, note in links.QUICK_LINKS:
            sub = tk.Menu(menu, tearoff=False)
            for label, url in items:
                sub.add_command(label=label, command=lambda u=url: webbrowser.open(u))
            sub.add_separator()
            sub.add_command(label="ℹ " + note, state="disabled")
            menu.add_cascade(label=name, menu=sub)
        return menu

    def _show_links_menu(self) -> None:
        b = self.links_btn
        try:
            self.links_menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())
        finally:
            self.links_menu.grab_release()

    def _ranks(self) -> list:
        def name(k: str, site: dict) -> str:
            res = self.web_cards[k].result
            cached = isinstance(getattr(res, "raw", None), dict) and res.raw.get("provenance", {}).get("cached")
            return site["name"] + ("（舊資料）" if cached else "")

        entries = [(k, name(k, site), self.web_cards[k].result)
                   for k, site in web_reader.DEFAULT_SITES.items() if k in self.web_cards and self._site_enabled(k)]
        return ranking.rank_all(entries)

    def open_ranking(self) -> None:
        RankingDialog(self, self._ranks(), self.font)

    def _update_deadline_bar(self) -> None:
        due = []
        for key, card in self.web_cards.items():
            res = getattr(card, "result", None)
            if res is not None and self._site_enabled(key):
                due += [(card.name, n, h) for n, h in web_reader.deadlines(res)]
        due.sort(key=lambda x: x[2])
        if not due:
            self.deadline_bar.pack_forget()
            return
        parts = [f"{svc} {name}（{web_reader.fmt_left(h)}）" for svc, name, h in due[:5]]
        more = f" 等 {len(due)} 項" if len(due) > 5 else ""
        self.deadline_bar.configure(text="⏰ 快到期，記得用：" + "、".join(parts) + more)
        self.deadline_bar.pack(fill="x", padx=10, pady=(0, 6), after=self._deadline_anchor)
        if self.overview.winfo_ismapped():
            self.overview.pack_configure(after=self.deadline_bar)

    OVERVIEW_TIER_COLOR = TIER_COLORS  # 總覽列和「建議用哪家」同一套顏色

    def _update_overview(self) -> None:
        """網頁額度最上面的總覽列（有讀到資料才顯示）。"""
        # 還沒讀過的服務不列（讀了但失敗的照樣列，顯示「讀不到」）
        ranks = [r for r in self._ranks() if self.web_cards[r.key].result is not None]
        if not any(r.tier != "未讀取" for r in ranks):
            self.overview.pack_forget()
            return
        for w in self.overview.winfo_children():
            w.destroy()
        cols = max(2, min(7, self.web_cols * 2 - 1 if self.web_cols > 1 else 2))
        for c in range(7):
            self.overview.columnconfigure(c, weight=1 if c < cols else 0, uniform="ov" if c < cols else "")
        for i, r in enumerate(ranks):
            cell = ttk.Frame(self.overview, style="OverviewCell.TFrame", padding=(6, 3))
            cell.grid(row=i // cols, column=i % cols, sticky="ew", padx=3, pady=2)
            color = self.OVERVIEW_TIER_COLOR.get(r.tier, "#5F6368")
            top = ttk.Frame(cell, style="Inner.TFrame")
            top.pack(fill="x")
            card = self.web_cards.get(r.key)
            dot = tk.Canvas(top, width=10, height=10, bg="#FFFFFF", highlightthickness=0)
            dot.create_oval(1, 1, 9, 9, fill=diagnose.HEALTH[card.health if card else "idle"][0], outline="")
            dot.pack(side="left", padx=(0, 4))
            # 舊資料用黃色燈號表示就好，名稱不加「（舊資料）」，格子才放得下
            ttk.Label(top, text=r.name.replace("（舊資料）", ""), style="OverviewName.TLabel").pack(side="left")
            ttk.Label(top, text=f"剩 {r.remaining_text}" if r.remaining is not None else
                      ("讀不到" if r.tier == "未讀取" else r.tier),
                      style="OverviewValue.TLabel", foreground=color).pack(side="right")
            bar = tk.Canvas(cell, height=5, bg="#E8EAED" if r.remaining is not None else "#FFFFFF",
                            highlightthickness=0)  # 沒有百分比（點數制、免費方案…）：不畫空的灰條
            bar.pack(fill="x", pady=(2, 1))
            if r.remaining is not None:
                fill = "#34A853" if r.remaining >= 0.3 else "#FBBC04" if r.remaining >= 0.1 else "#EA4335"
                bar.bind("<Configure>", lambda e, b=bar, rem=r.remaining, f=fill: (
                    b.delete("all"), b.create_rectangle(0, 0, int(e.width * rem), 5, fill=f, width=0)))
            sub = (f"{r.tier}・{ranking.fmt_hours(r.reset_hours)}重設" if r.reset_hours is not None
                   else r.tier if r.remaining is not None else (r.basis if r.tier == "點數制" else ""))
            ttk.Label(cell, text=sub, style="OverviewSub.TLabel").pack(anchor="w")
            Tooltip(cell, f"{r.name}：{r.advice}" + (f"\n以「{r.basis}」為準" if r.basis and r.remaining is not None else "")
                    + "\n（點一下跳到卡片）")
            for w in (cell, top, bar) + tuple(cell.winfo_children()) + tuple(top.winfo_children()):
                w.bind("<Button-1>", lambda _e, k=r.key: self._scroll_to_card(k), add="+")
                w.configure(cursor="hand2")
        self.overview.pack(fill="x", padx=10, pady=(0, 6), before=self._web_outer)

    def _scroll_to_card(self, key: str) -> None:
        card = self.web_cards.get(key)
        if not card or not card.winfo_ismapped():
            return
        total = max(1, self.web_grid.winfo_height())
        self.web_canvas.yview_moveto(max(0.0, (card.winfo_y() - 6) / total))
        card.focus_set()
        card.flash()

    def _update_ranking_hint(self) -> None:
        """讀取後更新總覽列（原本工具列上的「建議先用」文字已移到總覽列）。"""
        self._update_overview()

    def open_help(self, select: str | None = None) -> None:
        HelpDialog(self, self.font, select=select, on_open_settings=self.open_settings)

    # ---- 檢查新版本
    def _auto_update_check(self) -> None:
        if rel := updater.remembered(self.settings):
            self._show_update(rel)  # 之前查到的新版：不用再連 GitHub 就顯示提示
        if updater.due(self.settings):
            self.check_updates(manual=False)

    def _show_update(self, rel) -> None:
        self.update_url = rel.url
        self.update_btn.configure(text=f"⬆ 有新版 v{rel.version}，按此下載")
        if not self.update_btn.winfo_ismapped():
            self.update_btn.pack(side="left", padx=(12, 0))

    def check_updates(self, manual: bool = True) -> None:
        """在背景向 GitHub 查最新的正式版；結果交給 _poll 在主執行緒處理。查詢中再按不會重複查。"""
        if getattr(self, "_checking_update", False):
            return
        self._checking_update = True

        def job():
            try:
                res = updater.latest_release()
            except Exception as exc:  # noqa: BLE001
                res = exc
            self.results.put(("update", "manual" if manual else "", res))
        threading.Thread(target=job, daemon=True).start()

    def _dialog_parent(self):
        """訊息視窗要蓋在哪個視窗上：設定視窗開著（獨佔操作）時蓋在它上面，不然 Windows 上會卡住。"""
        try:
            return self.grab_current() or self
        except tk.TclError:
            return self

    def _update_checked(self, manual: bool, res) -> None:
        import time
        if isinstance(res, updater.NoReleaseYet):
            self.settings["last_update_check"] = int(time.time())
            updater.remember(self.settings, None)
            config.save_settings(self.settings)
            if manual:
                messagebox.showinfo("檢查新版本", f"GitHub 上還沒有正式版（目前 v{__version__}）。", parent=self._dialog_parent())
            return
        if isinstance(res, Exception):
            if manual:
                messagebox.showerror("檢查新版本", "無法連到 GitHub 檢查新版本：\n" + describe_error(res), parent=self._dialog_parent())
            return  # 自動檢查失敗就安靜跳過，下次啟動再查
        self.settings["last_update_check"] = int(time.time())
        updater.remember(self.settings, res)
        config.save_settings(self.settings)
        if res and updater.is_newer(res.version):
            self._show_update(res)
            if manual and messagebox.askyesno(
                    "檢查新版本", f"有新版 v{res.version}（目前 v{__version__}）。\n要打開下載頁嗎？", parent=self._dialog_parent()):
                webbrowser.open(self.update_url)
        else:
            if self.update_btn.winfo_ismapped():
                self.update_btn.pack_forget()
            if manual:
                messagebox.showinfo("檢查新版本", f"目前 v{__version__} 已是最新版。", parent=self._dialog_parent())

    def open_settings(self) -> None:
        SettingsDialog(self, self.settings, on_save=self._after_settings_saved)

    def _revive_enabled_cards(self) -> None:
        """設定裡重新啟用的網站：不再顯示「已停用」，改顯示上次的資料（沒有就顯示「尚未讀取」）。"""
        reading = self.web_progress.pending() if self.web_busy else []
        for key, card in self.web_cards.items():
            # 剛重新啟用的（包括程式啟動前就停用、所以沒載入快取的）；正在讀的那張不動
            if self._site_enabled(key) and (card.disabled or card.result is None) and key not in reading:
                res = web_cache.cached_result(key, why="剛重新啟用，還沒重新讀取。")
                if res is not None:
                    card.show_result(res)
                else:
                    card.set_idle()

    def _after_settings_saved(self) -> None:
        self._show_ext_status()
        self._revive_enabled_cards()
        self._layout_web_cards()
        self._update_ranking_hint()
        self._update_deadline_bar()
        self._update_web_buttons()
        self.refresh_var.set(self._refresh_label())
        self._schedule_auto()
        self.refresh_all()

    def _safe_geometry(self, geo) -> str:
        """上次的視窗位置如果在螢幕外（例如拔掉了第二個螢幕），只沿用大小。"""
        import re as _re
        m = _re.fullmatch(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", str(geo or ""))
        if not m:
            return "1360x880"
        w, h, x, y = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(w, sw), min(h, sh)
        if not (-w + 100 < x < sw - 100 and 0 <= y < sh - 100):
            return f"{w}x{h}"
        return f"{w}x{h}{m.group(3)}{m.group(4)}"

    def _on_close(self) -> None:
        try:
            zoomed = self.state() == "zoomed"
            if not zoomed:
                self.settings["window_geometry"] = self.geometry()
            self.settings["window_zoomed"] = zoomed
            config.save_settings(self.settings)
        except (tk.TclError, OSError):
            pass
        self.executor.shutdown(wait=False, cancel_futures=True)
        self.web_executor.shutdown(wait=False, cancel_futures=True)
        self.bridge.shutdown()
        self.destroy()


def main() -> None:
    enable_hi_dpi()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
