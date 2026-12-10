"""用「平常的瀏覽器＋擴充功能」讀取網頁額度（沿用你平常的登入狀態）。

流程：
  1. 本程式在 127.0.0.1 開一個只有本機能連的小伺服器（隨機埠）。
  2. 用你平常的 Chrome（或 Edge）打開 http://127.0.0.1:<埠>/aiqm/read?token=…
  3. 已安裝的「AI Usage Dashboard 連接器」擴充功能看到這個頁面，就在背景分頁打開各家用量頁面，
     取得頁面文字，POST 回本機伺服器；本程式再整理成卡片。

Chrome 136 起不允許程式控制平常使用的設定檔，所以改由擴充功能在瀏覽器「內部」讀取。
每次讀取都用新的隨機 token，伺服器只接受帶正確 token 的回報。
"""
from __future__ import annotations

import html
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlparse

from .providers.base import ProviderResult
from .web_reader import LOGIN_HINT_EXTENSION, result_from_text

HELLO_TIMEOUT = 30.0     # 打開瀏覽器後，等擴充功能回應的時間（秒）
SITE_TIMEOUT = 90.0      # 每個網站最多等多久（秒）
MAX_BODY = 4 * 1024 * 1024

NO_EXTENSION = ("沒有收到擴充功能的回應。請確認：① 已在平常的瀏覽器安裝並啟用「AI Usage Dashboard 連接器」"
                "（網頁額度分頁的「🧩 安裝擴充功能」）；② 設定中選的瀏覽器就是裝了擴充功能的那一個；"
                "③ 上一次的讀取已經結束。")


# ---------------------------------------------------------------- 擴充功能檔案

def bundled_extension_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "quota_monitor" / "chrome_extension"


def installed_extension_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "AIQuotaMonitor" / "chrome-extension"


def prepare_extension() -> Path:
    """把擴充功能複製到固定位置（打包成 exe 時，暫存資料夾每次都不同，不能直接載入）。"""
    dst = installed_extension_dir()
    dst.mkdir(parents=True, exist_ok=True)
    for f in bundled_extension_dir().iterdir():
        if f.is_file():
            shutil.copy2(f, dst / f.name)
    return dst


def extension_version() -> str:
    data = json.loads((bundled_extension_dir() / "manifest.json").read_text(encoding="utf-8"))
    return data["version"]


# ---------------------------------------------------------------- 開啟平常的瀏覽器

BROWSER_EXE = {
    "chrome": [r"Google\Chrome\Application\chrome.exe"],
    "msedge": [r"Microsoft\Edge\Application\msedge.exe"],
}


def find_browser(channel: str) -> Optional[str]:
    if sys.platform != "win32":
        return None
    for rel in BROWSER_EXE.get(channel, []):
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env)
            if base and (Path(base) / rel).exists():
                return str(Path(base) / rel)
    try:  # 安裝在其他位置時，查登錄檔 App Paths
        import winreg

        exe = Path(BROWSER_EXE[channel][0]).name
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                    path = winreg.QueryValue(k, None)
                    if path and Path(path).exists():
                        return path
            except OSError:
                continue
    except (ImportError, KeyError):
        pass
    return None


def open_in_browser(url: str, channel: str) -> None:
    """用平常的瀏覽器（一般設定檔、沿用登入）打開網址；找不到時用系統預設瀏覽器。"""
    exe = find_browser(channel)
    if exe:
        subprocess.Popen([exe, url], close_fds=True)
    else:
        webbrowser.open(url)


# ---------------------------------------------------------------- 本機伺服器

@dataclass
class Job:
    token: str
    sites: dict[str, tuple[str, str]]  # key -> (名稱, 網址)
    on_result: Callable[[str, ProviderResult], None]
    on_done: Callable[[str], None]
    pending: set[str] = field(default_factory=set)
    hello: threading.Event = field(default_factory=threading.Event)
    ext_version: str = ""
    finished: bool = False
    last_activity: float = field(default_factory=time.monotonic)


class Bridge:
    def __init__(self, opener: Callable[[str], None] | None = None):
        self._server: ThreadingHTTPServer | None = None
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self.opener = opener  # 測試用：取代「打開瀏覽器」

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._ensure_server().server_port}"

    def _ensure_server(self) -> ThreadingHTTPServer:
        if self._server is None:
            bridge = self

            class Handler(_Handler):
                pass

            Handler.bridge = bridge
            self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            self._server.daemon_threads = True
            threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self._server

    def shutdown(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def busy(self) -> bool:
        with self._lock:
            return any(not j.finished for j in self._jobs.values())

    def start(self, sites: list[tuple[str, str, str]], channel: str,
              on_result: Callable[[str, ProviderResult], None], on_done: Callable[[str], None]) -> str:
        """開始一次讀取；結果會從其他執行緒呼叫 on_result / on_done。回傳觸發用的網址。"""
        token = secrets.token_urlsafe(24)
        job = Job(token, {k: (n, u) for k, n, u in sites}, on_result, on_done)
        job.pending = set(job.sites)
        with self._lock:
            self._jobs = {t: j for t, j in self._jobs.items() if not j.finished}
            self._jobs[token] = job
        url = f"{self.base}/aiqm/read?token={token}"
        try:
            if self.opener:
                self.opener(url)
            else:
                open_in_browser(url, channel)
        except Exception as exc:  # noqa: BLE001
            self._finish(job, f"無法開啟瀏覽器：{exc}")
            return url
        threading.Thread(target=self._watchdog, args=(job,), daemon=True).start()
        return url

    def _watchdog(self, job: Job) -> None:
        if not job.hello.wait(HELLO_TIMEOUT):
            self._finish(job, "", error=NO_EXTENSION)
            return
        while not job.finished:
            time.sleep(1.0)
            if time.monotonic() - job.last_activity > SITE_TIMEOUT:
                self._finish(job, "", error="擴充功能讀取逾時（網頁一直沒有載入完成）。")
                return

    def _finish(self, job: Job, done_msg: str, error: str = "") -> None:
        with self._lock:
            if job.finished:
                return
            job.finished = True
            left = [k for k in job.sites if k in job.pending]
            job.pending.clear()
        for k in left:
            job.on_result(k, ProviderResult(job.sites[k][0], errors=[error or "擴充功能沒有回傳這個網站的結果。"]))
        job.on_done(done_msg)

    # 由 Handler 呼叫
    def _job(self, token: str) -> Optional[Job]:
        with self._lock:
            job = self._jobs.get(token or "")
        return job if job and not job.finished else None

    def _handle_result(self, job: Job, data: dict) -> None:
        key = data.get("key")
        with self._lock:
            if key not in job.pending:
                return
            job.pending.discard(key)
            job.last_activity = time.monotonic()
        name, url = job.sites[key]
        if data.get("offsite") and job.ext_version and job.ext_version != extension_version():
            res = ProviderResult(name, errors=[
                f"擴充功能是舊版（{job.ext_version}），還不能讀這個網站：請到 chrome://extensions，"
                f"在「AI Usage Dashboard 連接器」按 ⟳ 重新載入（新版 {extension_version()}），再按「讀取」。"])
            res.raw = {"url": url, "extension_error": str(data.get("error", ""))[:500]}
        elif data.get("offsite"):
            res = ProviderResult(name, errors=[LOGIN_HINT_EXTENSION + "（頁面被導向到其他網域，通常是登入頁）"])
            res.raw = {"url": url, "extension_error": str(data.get("error", ""))[:500]}
        elif data.get("error"):
            res = ProviderResult(name, errors=[f"擴充功能讀取失敗：{str(data['error'])[:300]}"])
        else:
            res = result_from_text(name, url, str(data.get("final_url") or url),
                                   str(data.get("text") or ""), LOGIN_HINT_EXTENSION)
            res.raw["via"] = "extension"
            log = str(data.get("click_log") or "")[:300]
            if log:
                res.raw["click_log"] = log
                if not any(m.ratio is not None for m in res.metrics):
                    res.notes.append("自動點擊紀錄（讀不到用量時請截圖給開發者）：" + log)
            if data.get("extra_text"):
                res.raw["extra_text"] = str(data["extra_text"])[:50_000]
        if job.ext_version and job.ext_version != extension_version() and not data.get("offsite"):
            # 程式更新了，但瀏覽器裡的擴充功能還沒重新載入：新功能（自動點選單、等待載入）都不會生效
            res.errors.insert(0, f"擴充功能是舊版（{job.ext_version}），請到 chrome://extensions 在「AI Usage Dashboard 連接器」"
                                 f"按 ⟳ 重新載入（新版 {extension_version()}），再按「讀取」。")
        job.on_result(key, res)


class _Handler(BaseHTTPRequestHandler):
    bridge: Bridge

    def log_message(self, *a):
        pass

    def _send(self, status: int, body: str, ctype: str = "text/plain; charset=utf-8") -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path != "/aiqm/read":
            return self._send(404, "not found")
        token = parse_qs(u.query).get("token", [""])[0]
        job = self.bridge._job(token)
        if not job:
            return self._send(410, "這個讀取工作已經結束，可以關閉此分頁。")
        payload = {"token": token, "base": self.bridge.base,
                   "sites": [{"key": k, "url": u2} for k, (_n, u2) in job.sites.items()]}
        names = "、".join(n for n, _u in job.sites.values())
        job_json = (json.dumps(payload).replace("<", "\\u003c").replace(">", "\\u003e")
                    .replace("&", "\\u0026"))
        page = f"""<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8">
<title>AI Usage Dashboard – 讀取中</title>
<style>body{{font-family:"Microsoft JhengHei UI",sans-serif;margin:3em;color:#222}}
#status{{font-size:1.2em;margin:1em 0}}</style></head><body>
<h2>AI Usage Dashboard</h2>
<p>要讀取：{html.escape(names)}</p>
<p id="status">正在等待「AI Usage Dashboard 連接器」擴充功能…</p>
<script type="application/json" id="aiqm-job">{job_json}</script>
<script>
setTimeout(function () {{
  if (!document.documentElement.dataset.aiqmExtension) {{
    document.getElementById("status").textContent =
      "沒有偵測到擴充功能。請在 AI Usage Dashboard的「網頁額度」分頁按「🧩 安裝擴充功能」，照步驟安裝到這個瀏覽器。";
  }}
}}, 4000);
</script></body></html>"""
        return self._send(200, page, "text/html; charset=utf-8")

    def do_POST(self):
        u = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self._send(413, "too large")
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._send(400, "bad json")
        job = self.bridge._job(str(data.get("token", "")))
        if not job:
            return self._send(403, "unknown token")
        if u.path == "/aiqm/hello":
            job.last_activity = time.monotonic()
            job.ext_version = str(data.get("version") or "")
            job.hello.set()
        elif u.path == "/aiqm/result":
            self.bridge._handle_result(job, data)
        elif u.path == "/aiqm/done":
            self.bridge._finish(job, "")
        else:
            return self._send(404, "not found")
        return self._send(200, "ok")
