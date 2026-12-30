"""用「平常的瀏覽器＋擴充功能」讀取網頁額度（沿用你平常的登入狀態）。

流程：
  1. 本程式在 127.0.0.1 開一個只有本機能連的小伺服器（固定埠 47821～47823，都被占用時用隨機埠）。
  2. 擴充功能會主動連上這個埠並保持常駐連線（WebSocket）。按「讀取」時，工作直接從連線送過去，
     不用開分頁、不會把瀏覽器拉到前景。
  3. 還沒連上時（例如瀏覽器剛開），改用舊方法：用平常的 Chrome（或 Edge）打開
     http://127.0.0.1:<埠>/aiqm/read?token=…，擴充功能看到這個頁面就開始讀。
  4. 擴充功能同時開 3 個背景分頁讀各家用量頁面，把頁面文字 POST 回本機伺服器（讀取期間每 10 秒送一次心跳）；
     本程式再整理成卡片。

Chrome 136 起不允許程式控制平常使用的設定檔，所以改由擴充功能在瀏覽器「內部」讀取。
每次讀取都用新的隨機 token，伺服器只接受帶正確 token 的回報。

配對（互相確認身分）：第一次使用時產生一組隨機配對碼，存在 %APPDATA%\\AIQuotaMonitor\\ext_pair.json，
並寫進擴充功能資料夾的 pair.json（網頁和其他擴充功能都讀不到這個檔案）。
  • 常駐連線：本程式先送一個隨機挑戰，擴充功能用配對碼算出 HMAC 回覆；本程式也用配對碼回答擴充功能的挑戰。
    雙方都對了才開始收送工作。其他擴充功能、或占用這個埠的其他程式，都算不出正確的回覆。
  • 觸發分頁：工作內容附上用配對碼算的簽章，擴充功能驗證過才會開始讀。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import socket
import struct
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

from . import config, site_rules
from .providers.base import ProviderResult, has_real_usage
from .web_reader import LOGIN_HINT_EXTENSION, result_from_text

HELLO_TIMEOUT = 30.0     # 打開瀏覽器後，等擴充功能回應的時間（秒）
WS_HELLO_TIMEOUT = 5.0   # 透過常駐連線送出工作後，等擴充功能回應的時間（秒），逾時就改開觸發分頁
SITE_TIMEOUT = 90.0      # 多久沒有任何進度（結果或心跳）就算逾時（秒）
JOB_TIMEOUT = 600.0      # 一次讀取最長的時間（秒）
# 固定埠：擴充功能會依序試這幾個埠，連上後保持常駐連線（WebSocket），按「讀取」時不用再開觸發分頁
APP_PORTS = (47821, 47822, 47823)
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_BODY = 4 * 1024 * 1024

PAIR_FILE = "pair.json"
UNPAIRED = ("擴充功能沒有配對碼（可能是舊版，或不是從本程式指定的資料夾載入）：請到 chrome://extensions，"
            "在「AI Usage Dashboard 連接器」按 ⟳ 重新載入；還是不行，請在「網頁額度」分頁按「⋯ 工具」→「🧩 安裝擴充功能」，"
            "照步驟重新安裝。")
PAIR_MISMATCH = ("擴充功能的配對碼和本程式不符：請在「網頁額度」分頁按「⋯ 工具」→「🧩 安裝擴充功能」，"
                 "再到 chrome://extensions 在「AI Usage Dashboard 連接器」按 ⟳ 重新載入。")

EXT_BUSY = ("擴充功能正在處理另一次讀取（可能是 aiud、視窗版，或上一次還沒結束的讀取）。"
            "請等它讀完再按「讀取」；上一次的程式已經關掉的話，約 10 秒後擴充功能會自己停下來。")

NO_EXTENSION = ("沒有收到擴充功能的回應。請確認：① 已在平常的瀏覽器安裝並啟用「AI Usage Dashboard 連接器」"
                "（網頁額度分頁的「⋯ 工具」→「🧩 安裝擴充功能」）；② 設定中選的瀏覽器就是裝了擴充功能的那一個；"
                "③ 上一次的讀取已經結束。")


def system_event(error: str) -> str:
    """錯誤訊息屬於哪一種「程式和擴充功能之間」的狀況；不是的話回傳空字串。"""
    if error == EXT_BUSY:
        return "ext_busy"
    if error == NO_EXTENSION:
        return "no_extension"
    if error in (PAIR_MISMATCH, UNPAIRED):
        return "pair_error"
    return ""


# ---------------------------------------------------------------- 擴充功能檔案

def bundled_extension_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "quota_monitor" / "chrome_extension"


def installed_extension_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "AIQuotaMonitor" / "chrome-extension"


def prepare_extension() -> Path:
    """把擴充功能複製到固定位置（打包成 exe 時，暫存資料夾每次都不同，不能直接載入），並寫入配對碼。"""
    dst = installed_extension_dir()
    dst.mkdir(parents=True, exist_ok=True)
    # 連子資料夾（lib/、sites/）一起複製；配對碼另外寫，不從程式資料夾複製
    src = bundled_extension_dir()
    shutil.copytree(src, dst, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", PAIR_FILE))
    # 新版拿掉的檔案（例如移除的網站腳本）：從安裝位置刪掉，不要一直留著舊版的程式
    for f in sorted(dst.rglob("*"), reverse=True):
        rel = f.relative_to(dst)
        if rel.as_posix() == PAIR_FILE or (src / rel).exists():
            continue
        try:
            f.rmdir() if f.is_dir() else f.unlink()
        except OSError:
            pass
    write_pair(dst)
    return dst


# ---------------------------------------------------------------- 配對碼

def _pair_path() -> Path:
    return config.config_dir() / "ext_pair.json"


def pair_secret() -> str:
    """本機的配對碼（第一次用時產生；視窗版和 aiud 共用同一組）。"""
    p = _pair_path()
    for _ in range(2):
        try:
            value = json.loads(p.read_text(encoding="utf-8")).get("secret", "")
            if isinstance(value, str) and len(value) >= 32:
                return value
        except (OSError, ValueError, AttributeError):
            pass
        value = secrets.token_hex(32)
        try:
            with open(p, "x", encoding="utf-8") as f:  # 只在還沒有檔案時建立（視窗版和 aiud 同時啟動也不會各產生一組）
                json.dump({"secret": value}, f)
            return value
        except FileExistsError:
            continue  # 另一個程式剛建立：重新讀
        except OSError:
            break
    # 檔案壞掉：覆寫成新的一組
    p.write_text(json.dumps({"secret": value}), encoding="utf-8")
    return value


def write_pair(ext_dir: Path) -> None:
    """把配對碼寫進擴充功能資料夾（擴充功能讀 pair.json；網頁和其他擴充功能讀不到）。"""
    target = Path(ext_dir) / PAIR_FILE
    data = json.dumps({"secret": pair_secret()})
    try:
        if target.read_text(encoding="utf-8") == data:
            return
    except OSError:
        pass
    target.write_text(data, encoding="utf-8")


def sign(secret: str, message: str) -> str:
    return hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).hexdigest()


def _host_patterns() -> list[tuple[str, str]]:
    data = json.loads((bundled_extension_dir() / "manifest.json").read_text(encoding="utf-8"))
    out = []
    for pat in data.get("host_permissions", []):
        scheme, _, rest = pat.partition("://")
        out.append((scheme, rest.split("/", 1)[0]))
    return out


def url_allowed(url: str) -> bool:
    """擴充功能能不能讀這個網址（必須是 manifest.json 申請的 https 網站）。

    http://127.0.0.1 的權限只是擴充功能和程式通訊用：本機網址（開發伺服器、管理後台）不能設成要讀的網站。"""
    try:
        u = urlparse(url)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https":
        return False
    for scheme, pat in _host_patterns():
        if u.scheme != scheme or not host:
            continue
        if host == pat or (pat.startswith("*.") and host.endswith(pat[1:])):
            return True
    return False


def allowed_hosts() -> list[str]:
    """擴充功能可以讀的網站（給安裝說明顯示用；不含測試用的本機位址）。"""
    return [pat for scheme, pat in _host_patterns() if scheme == "https"]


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
    busy: threading.Event = field(default_factory=threading.Event)  # 擴充功能回覆「正在忙」
    ext_version: str = ""
    finished: bool = False
    cancelled: bool = False  # 使用者按了「停止」
    last_activity: float = field(default_factory=time.monotonic)
    inflight: int = 0  # 已經從待讀清單拿掉、還在處理（解析、on_result）的結果數


WS_AUTH_TIMEOUT = 10  # 秒：連進來後要在這段時間內完成配對確認
WS_IDLE_TIMEOUT = 90  # 秒：確認後多久沒收到任何訊息（擴充功能每 20 秒 ping 一次）就當成斷線


class _WsConn:
    """擴充功能連進來的 WebSocket（只做這裡需要的：收發文字訊息）。"""

    def __init__(self, sock: socket.socket, rfile):
        self.sock = sock
        self.rfile = rfile
        self.lock = threading.Lock()
        self.version = ""
        self.closed = False

    def send_text(self, text: str) -> bool:
        data = text.encode("utf-8")
        n = len(data)
        if n < 126:
            head = struct.pack("!BB", 0x81, n)
        elif n < 65536:
            head = struct.pack("!BBH", 0x81, 126, n)
        else:
            head = struct.pack("!BBQ", 0x81, 127, n)
        return self._send_raw(head + data)

    def _send_raw(self, data: bytes) -> bool:
        try:
            with self.lock:
                self.sock.sendall(data)
            return True
        except OSError:
            self.closed = True
            return False

    def _read_exact(self, n: int) -> Optional[bytes]:
        """剛好讀 n 個位元組；連線中途斷掉（讀不滿）回傳 None，不會把半截資料當成訊息。"""
        buf = b""
        while len(buf) < n:
            chunk = self.rfile.read(n - len(buf))
            if not chunk:
                return None
            buf += chunk
        return buf

    def read_message(self) -> Optional[str]:
        """讀一則文字訊息（分成好幾段送來的也接起來）；連線關閉或資料不合規定時回傳 None。"""
        parts: Optional[bytearray] = None  # 分段訊息累積到一半
        while True:
            head = self._read_exact(2)
            if head is None:
                return None
            fin, op, n = head[0] & 0x80, head[0] & 0x0F, head[1] & 0x7F
            if n == 126:
                ext = self._read_exact(2)
                n = struct.unpack("!H", ext)[0] if ext else -1
            elif n == 127:
                ext = self._read_exact(8)
                n = struct.unpack("!Q", ext)[0] if ext else -1
            if n < 0 or n > MAX_BODY or (op >= 0x8 and (n > 125 or not fin)):
                return None  # 控制訊息（關閉、ping）最多 125 位元組、不能分段
            mask = self._read_exact(4) if head[1] & 0x80 else b""
            data = self._read_exact(n) if n else b""
            if mask is None or data is None:
                return None
            payload = bytearray(data)
            if mask:
                for i in range(len(payload)):
                    payload[i] ^= mask[i % 4]
            if op == 0x8:  # 關閉
                return None
            if op == 0x9:  # ping → pong
                self._send_raw(struct.pack("!BB", 0x8A, len(payload)) + bytes(payload))
                continue
            if op == 0xA:  # pong
                continue
            if op == 0x1 and parts is None:
                if fin:
                    return payload.decode("utf-8", "replace")
                parts = payload
                continue
            if op == 0x0 and parts is not None:  # 分段訊息的後續
                parts += payload
                if len(parts) > MAX_BODY:
                    return None
                if fin:
                    return parts.decode("utf-8", "replace")
                continue
            if op in (0x0, 0x1):
                return None  # 順序不對（沒有開頭的後續段、或上一則還沒收完又開新的）
            # 其他（二進位訊息）：不需要，略過

    def close(self) -> None:
        self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


class Bridge:
    def __init__(self, opener: Callable[[str], None] | None = None,
                 ports: tuple[int, ...] = APP_PORTS):
        self._server: ThreadingHTTPServer | None = None
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()
        self._server_lock = threading.Lock()  # 同時有兩個執行緒要用伺服器時，只開一個
        self._idle = threading.Condition(self._lock)  # 等還在處理的結果做完，才送出「讀完」
        self._ws: Optional[_WsConn] = None
        self.ports = ports
        self.opener = opener  # 測試用：取代「打開瀏覽器」
        self.last_route = ""  # 最近一次讀取怎麼通知擴充功能：「常駐連線」或「觸發分頁」
        self.pair_problem = ""  # 擴充功能連線時配對失敗的原因（沒收到擴充功能回應時顯示）
        self._secret = ""

    @property
    def secret(self) -> str:
        if not self._secret:
            self._secret = pair_secret()
        return self._secret

    def job_payload(self, job: "Job") -> dict:
        return {"token": job.token, "base": self.base,
                "sig": sign(self.secret, f"job|{job.token}|{self.base}"),
                "sites": [{"key": k, "url": u} for k, (_n, u) in job.sites.items()],
                "rules": site_rules.for_extension()}

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self._ensure_server().server_port}"

    def _ensure_server(self) -> ThreadingHTTPServer:
        with self._server_lock:
            return self._ensure_server_locked()

    def _ensure_server_locked(self) -> ThreadingHTTPServer:
        if self._server is None:
            bridge = self

            class Handler(_Handler):
                pass

            Handler.bridge = bridge
            # 先試固定埠（擴充功能才找得到程式、能保持常駐連線）；都被占用就用隨機埠，只能靠觸發分頁
            for port in (*self.ports, 0):
                try:
                    self._server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
                    break
                except OSError:
                    continue
            self._server.daemon_threads = True
            threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self._server

    def connected(self) -> bool:
        """擴充功能目前是否有常駐連線。"""
        ws = self._ws
        return bool(ws and not ws.closed)

    def connected_version(self) -> str:
        """常駐連線的擴充功能版本（沒有連線時是空字串）。"""
        ws = self._ws
        return ws.version if ws and not ws.closed else ""

    def wait_connected(self, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.connected():
                return True
            time.sleep(0.2)
        return self.connected()

    def shutdown(self) -> None:
        # 還沒讀完就要關掉（aiud 等太久、視窗版關閉）：先請擴充功能停下來
        with self._lock:
            unfinished = [j for j in self._jobs.values() if not j.finished]
            for j in unfinished:
                j.finished = True
        ws = self._ws
        for j in unfinished:
            if ws is not None and not ws.closed:
                ws.send_text(json.dumps({"type": "cancel", "token": j.token}))
        if self._ws is not None:
            self._ws.close()
            self._ws = None
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def cancel(self, why: str = "已停止讀取。") -> int:
        """停止目前的讀取（伺服器照常開著，可以馬上再讀）：還沒讀完的網站回報 why，擴充功能會關掉分頁。
        回傳停掉了幾次讀取。"""
        with self._lock:
            unfinished = [j for j in self._jobs.values() if not j.finished]
        for j in unfinished:
            j.cancelled = True
            self._finish(j, "", error=why)
        return len(unfinished)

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
        use_ws = self.connected()
        if not use_ws:
            self.last_route = "觸發分頁"
            if not self._open_trigger(job, url, channel):
                return url
        threading.Thread(target=self._watchdog, args=(job, url, channel, use_ws), daemon=True).start()
        return url

    def listen(self) -> None:
        """程式一啟動就開好本機伺服器，讓擴充功能先連上（按「讀取」時就不用開觸發分頁）。"""
        self._ensure_server()

    def _send_job_ws(self, job: Job) -> bool:
        ws = self._ws
        if not ws or ws.closed:
            return False
        msg = {"type": "job", "job": self.job_payload(job)}
        return ws.send_text(json.dumps(msg))

    def _open_trigger(self, job: Job, url: str, channel: str) -> bool:
        try:
            if self.opener:
                self.opener(url)
            else:
                open_in_browser(url, channel)
            return True
        except Exception as exc:  # noqa: BLE001
            self._finish(job, f"無法開啟瀏覽器：{exc}")
            return False

    def _watchdog(self, job: Job, url: str, channel: str, use_ws: bool) -> None:
        # 優先用常駐連線靜默送出工作；擴充功能沒回應才開觸發分頁（會把瀏覽器帶到前景）
        sent = use_ws and self._send_job_ws(job)
        if sent:
            self.last_route = "常駐連線"
        if sent and self._wait_hello_or_busy(job, WS_HELLO_TIMEOUT):
            if job.finished:
                return
            if job.busy.is_set() and not job.hello.is_set():
                self._finish(job, "", error=EXT_BUSY)
                return
        elif not job.hello.is_set():
            if job.finished:  # 等待期間按了「停止」：不要再開觸發分頁
                return
            if use_ws:
                self.last_route = "觸發分頁"
                if not self._open_trigger(job, url, channel):
                    return
            if not job.hello.wait(HELLO_TIMEOUT):
                self._finish(job, "", error=self.pair_problem or NO_EXTENSION)
                return
        start = time.monotonic()
        while not job.finished:
            time.sleep(1.0)
            now = time.monotonic()
            if now - job.last_activity > SITE_TIMEOUT:
                self._finish(job, "", error="擴充功能讀取逾時（網頁一直沒有載入完成）。")
                return
            if now - start > JOB_TIMEOUT:
                self._finish(job, "", error="這次讀取超過 10 分鐘，已停止。")
                return

    @staticmethod
    def _wait_hello_or_busy(job: Job, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if job.hello.is_set() or job.busy.is_set() or job.finished:
                return True
            time.sleep(0.05)
        return job.hello.is_set() or job.busy.is_set()

    def _mark_busy(self, token: str) -> None:
        with self._lock:
            job = self._jobs.get(token or "")
        if job is not None:
            job.busy.set()

    def _finish(self, job: Job, done_msg: str, error: str = "") -> None:
        with self._lock:
            if job.finished:
                return
            job.finished = True
            left = [k for k in job.sites if k in job.pending]
            job.pending.clear()
            # 最後一個網站的結果可能還在另一個執行緒裡處理：等它交出結果，「讀完」才不會比它先到
            end = time.monotonic() + 30
            while job.inflight > 0 and time.monotonic() < end:
                self._idle.wait(end - time.monotonic())
        if left or error:
            # 這次讀取提早結束（逾時、出錯）：通知擴充功能停下來、關掉分頁，下一次讀取才不會被當成「正在忙」
            ws = self._ws
            if ws is not None and not ws.closed:
                ws.send_text(json.dumps({"type": "cancel", "token": job.token}))
        # 停止／擴充功能沒裝／忙碌／配對錯誤是程式和擴充功能之間的狀況，不是網站的問題：
        # 標記起來，診斷就不會誤報「頁面沒有載入完成」
        event = "cancelled" if job.cancelled else system_event(error)
        for k in left:
            res = ProviderResult(job.sites[k][0], errors=[error or "擴充功能沒有回傳這個網站的結果。"])
            if event:
                res.raw["system_event"] = event
            job.on_result(k, res)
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
            job.inflight += 1
        try:
            self._make_result(job, key, data)
        finally:
            with self._lock:
                job.inflight -= 1
                self._idle.notify_all()

    def _make_result(self, job: Job, key: str, data: dict) -> None:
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
            res.raw["title"] = str(data.get("title") or "")[:200]
            if isinstance(data.get("rules_version"), int):
                res.raw["rules_version"] = data["rules_version"]
            if data.get("rules_problem"):
                # 兩邊的規則檢查不一致時，不要默默改用舊規則：寫出來，方便回報
                res.raw["rules_problem"] = str(data["rules_problem"])[:200]
                res.notes.append("擴充功能沒有使用程式送去的網站規則（" + res.raw["rules_problem"] +
                                 "），改用擴充功能內建的規則。")
            log = str(data.get("click_log") or "")[:800]
            if log:
                res.raw["click_log"] = log
                if not has_real_usage(res):
                    res.notes.append("自動處理紀錄（讀不到用量時請截圖給開發者）：" + log)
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

    def _websocket(self) -> None:
        # 只接受瀏覽器擴充功能（網頁不能冒充這個來源）
        origin = self.headers.get("Origin", "")
        key = self.headers.get("Sec-WebSocket-Key", "")
        if (self.headers.get("Upgrade", "").lower() != "websocket" or not key
                or not origin.startswith(("chrome-extension://", "extension://"))):
            return self._send(403, "forbidden")
        accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        self.wfile.flush()
        conn = _WsConn(self.connection, self.rfile)
        bridge = self.bridge
        # 還沒確認身分的連線 10 秒內要回答；確認後擴充功能每 20 秒會送一次 ping，90 秒沒消息就當成斷線
        # （不然任何本機程式連進來不說話，這條執行緒會永遠卡住）
        self.connection.settimeout(WS_AUTH_TIMEOUT)
        # 互相確認身分：先送挑戰，擴充功能用配對碼回答對了，才把這條連線當成「自己的擴充功能」
        nonce = secrets.token_hex(16)
        authed = False
        try:
            conn.send_text(json.dumps({"type": "challenge", "nonce": nonce}))
            while True:
                text = conn.read_message()
                if text is None:
                    break
                try:
                    msg = json.loads(text)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if authed:
                    if msg.get("type") == "busy":
                        bridge._mark_busy(str(msg.get("token") or ""))
                    continue
                if msg.get("type") != "hello":
                    continue
                conn.version = str(msg.get("version") or "")
                proof = msg.get("proof")
                if not isinstance(proof, str) or not proof:
                    bridge.pair_problem = UNPAIRED  # 舊版擴充功能，或找不到 pair.json
                    break
                if not hmac.compare_digest(proof, sign(bridge.secret, f"ext|{nonce}")):
                    bridge.pair_problem = PAIR_MISMATCH
                    break
                their = str(msg.get("nonce") or "")[:128]
                if not their or not conn.send_text(json.dumps(
                        {"type": "welcome", "proof": sign(bridge.secret, f"app|{their}")})):
                    break
                authed = True
                self.connection.settimeout(WS_IDLE_TIMEOUT)
                bridge.pair_problem = ""
                old = bridge._ws
                bridge._ws = conn
                if old is not None and old is not conn:
                    old.close()
        except (OSError, struct.error):
            pass
        finally:
            conn.close()
            if bridge._ws is conn:
                bridge._ws = None
            self.close_connection = True

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/aiqm/ws":
            return self._websocket()
        if u.path != "/aiqm/read":
            return self._send(404, "not found")
        token = parse_qs(u.query).get("token", [""])[0]
        job = self.bridge._job(token)
        if not job:
            return self._send(410, "這個讀取工作已經結束，可以關閉此分頁。")
        payload = self.bridge.job_payload(job)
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
      "沒有偵測到擴充功能。請在 AI Usage Dashboard的「網頁額度」分頁按「⋯ 工具」→「🧩 安裝擴充功能」，照步驟安裝到這個瀏覽器。";
  }}
}}, 4000);
</script></body></html>"""
        return self._send(200, page, "text/html; charset=utf-8")

    def do_POST(self):
        u = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._send(400, "bad length")
        if length < 0:  # 負數會讓 read() 一直等到連線關掉
            return self._send(400, "bad length")
        if length > MAX_BODY:
            return self._send(413, "too large")
        # 只收擴充功能送來的 JSON：網頁（有自己的 Origin）或表單送來的一律拒收（token 之外多一道防線）
        origin = self.headers.get("Origin", "")
        if origin and not origin.startswith(("chrome-extension://", "extension://")):
            return self._send(403, "forbidden")
        ctype = self.headers.get("Content-Type", "")
        if ctype and not ctype.lower().startswith("application/json"):
            return self._send(415, "json only")
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._send(400, "bad json")
        if not isinstance(data, dict):
            return self._send(400, "bad json")
        job = self.bridge._job(str(data.get("token", "")))
        if not job:
            return self._send(403, "unknown token")
        if u.path == "/aiqm/hello":
            job.last_activity = time.monotonic()
            job.ext_version = str(data.get("version") or "")
            job.hello.set()
        elif u.path == "/aiqm/ping":
            job.last_activity = time.monotonic()  # 心跳：擴充功能還在讀
        elif u.path == "/aiqm/result":
            self.bridge._handle_result(job, data)
        elif u.path == "/aiqm/done":
            self.bridge._finish(job, "")
        else:
            return self._send(404, "not found")
        return self._send(200, "ok")
