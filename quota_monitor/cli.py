"""AI Usage Dashboard 的指令列版本（aiud）。

    aiud status    [網站…] [--json]     顯示上次讀到的網頁額度（快取，不開瀏覽器）
    aiud read      [網站…] [--json]     透過 Chrome 擴充功能重新讀取網頁額度
    aiud api       [服務…] [--json]     查 DeepSeek、TypeSafe、Poe 的 API 餘額
    aiud recommend [--live] [--json]    依剩餘額度和重設時間，建議現在先用哪家
    aiud sites                          列出可用的網站代號

輸出只有卡片上的數字（標籤、數值、重設時間、方案、資料來源），不輸出頁面文字、token、cookie 或金鑰。
和 GUI 共用設定（%APPDATA%\\AIQuotaMonitor\\config.json）、快取（web_cache.json）與 Windows 認證管理員裡的金鑰。
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import threading
import time
from datetime import datetime
from typing import Callable, Optional

from . import __version__, config, ext_bridge, ranking, web_cache, web_reader
from .pipeline import enabled_sites, finish_web_result, site_tuple, web_mode
from .providers import PROVIDERS
from .providers.base import ProviderResult, describe_error

# 結束碼：0＝全部讀到；1＝錯誤或全部讀不到；2＝指令用法錯誤；3＝部分網站讀不到（其他照常輸出）
EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_PARTIAL = 0, 1, 2, 3
API_NAMES = {"deepseek": "DeepSeek", "typesafe": "TypeSafe (Jev)", "poe": "Poe"}


# ---- 輸出 ----
def result_dict(key: str, res: Optional[ProviderResult], now: Optional[datetime] = None) -> dict:
    """轉成 JSON：只放卡片上的資料，不放頁面文字（可能有對話標題、名字、email）。"""
    if res is None:
        return {"key": key, "status": "none", "metrics": [], "notes": ["還沒有讀到過資料。"], "errors": []}
    raw = res.raw if isinstance(res.raw, dict) else {}
    prov = raw.get("provenance") or {}
    state, _color = web_cache.state(res, now) if prov else ("", "")
    out = {
        "key": key,
        "name": res.provider,
        "status": res.status,
        "fetched_at": res.fetched_at.isoformat(timespec="seconds"),
        "age": web_cache.age_text(res.fetched_at, now),
        "stale": bool(prov.get("cached")) or state.startswith("Stale"),
        "plan": next((m.value for m in res.metrics if m.label == "方案"), ""),
        "metrics": [{"label": m.label, "value": m.value,
                     "used_ratio": None if m.ratio is None else round(1 - m.ratio if m.higher_is_better else m.ratio, 4),
                     "reset": m.hint} for m in res.metrics if m.label != "方案"],
        "notes": list(res.notes),
        "errors": list(res.errors),
    }
    if prov:
        out["source"] = prov.get("source", "")
        out["reliability"] = web_cache.LEVELS.get(prov.get("level", ""), "")
    diag = raw.get("diagnosis")
    if isinstance(diag, dict) and diag.get("title"):
        out["diagnosis"] = diag.get("title")
        if diag.get("fix"):
            out["fix"] = diag.get("fix")
    return out


def rank_dict(r: ranking.Rank) -> dict:
    return {"key": r.key, "name": r.name, "tier": r.tier,
            "remaining": None if r.remaining is None else round(r.remaining, 4),
            "basis": r.basis, "reset_in": ranking.fmt_hours(r.reset_hours) if r.reset_hours is not None else "",
            "advice": r.advice}


def print_result(d: dict, out) -> None:
    head = d.get("name") or d["key"]
    if d.get("plan"):
        head += f"（{d['plan']}）"
    tail = []
    if d.get("age"):
        tail.append(d["age"])
    if d.get("stale"):
        tail.append("舊資料")
    if d.get("source"):
        tail.append(d["source"])
    print(f"■ {head}" + (f"　[{'，'.join(tail)}]" if tail else ""), file=out)
    for m in d["metrics"]:
        line = f"  {m['label']}：{m['value']}"
        if m.get("reset"):
            line += f"　（{m['reset']}）"
        print(line, file=out)
    for e in d.get("errors", []):
        print(f"  ⚠ {e}", file=out)
    if d.get("diagnosis"):
        print(f"  ⚠ {d['diagnosis']}" + (f"：{d['fix']}" if d.get("fix") else ""), file=out)
    if not d["metrics"] and not d.get("errors"):
        for n in d.get("notes", [])[:1]:
            print(f"  {n}", file=out)


# --json 輸出的格式版本：欄位改名、刪除或改變意思時才加 1（只新增欄位不用改）。格式說明在 CLI.md。
JSON_SCHEMA = 1


def emit(payload: dict, as_json: bool, printer: Callable[[], None], out) -> None:
    if as_json:
        json.dump({"schema": JSON_SCHEMA, **payload}, out, ensure_ascii=False, indent=2)
        out.write("\n")
    else:
        printer()


# ---- 網站代號 ----
def pick_sites(names: list[str], settings: dict) -> list[str]:
    if not names:
        return enabled_sites(settings)
    lookup = {k.lower(): k for k in web_reader.DEFAULT_SITES}
    lookup.update({v["name"].lower(): k for k, v in web_reader.DEFAULT_SITES.items()})
    keys = []
    for n in names:
        k = lookup.get(n.lower().strip())
        if not k:
            raise SystemExit(f"不認得的網站：{n}（用 aiud sites 查看代號）")
        if k not in keys:
            keys.append(k)
    return keys


# ---- 讀取 ----
def cached(keys: list[str]) -> dict[str, Optional[ProviderResult]]:
    return {k: web_cache.cached_result(k) for k in keys}


def gui_running(ports: tuple[int, ...] = ext_bridge.APP_PORTS) -> bool:
    """視窗版開著時會占用一個固定埠，擴充功能也已經連在它上面（不會再連到這裡）。"""
    for port in ports:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return True
        except OSError:
            continue
    return False


def read_live(keys: list[str], settings: dict, timeout: float = 240.0, connect_wait: float = 8.0,
              opener: Optional[Callable[[str], None]] = None,
              ports: tuple[int, ...] = ext_bridge.APP_PORTS,
              log: Callable[[str], None] = lambda s: None) -> tuple[dict[str, ProviderResult], str]:
    """透過擴充功能讀取；回傳（{key: 結果}, 錯誤訊息）。

    GUI 開著時，固定埠被 GUI 占用：這裡會改用隨機埠，並開一個觸發分頁通知擴充功能（Chrome 會短暫出現一個分頁）。
    """
    results: dict[str, ProviderResult] = {}
    done = threading.Event()
    msg = {"text": ""}
    lock = threading.Lock()

    def on_result(k: str, r: ProviderResult) -> None:
        res = finish_web_result(r, k, settings)
        with lock:
            results[k] = res
        # 解析之後才判斷（kling、manus 這類網站要經過專用解析才有數字）
        failed = bool(failed_keys({k: res}, [k]))
        name = web_reader.DEFAULT_SITES[k]["name"]
        log(f"  讀取失敗：{name}" if failed else f"  已讀到 {name}")

    def on_done(m: str) -> None:
        with lock:
            if not done.is_set():
                msg["text"] = m or ""
                done.set()

    if not keys:  # 沒有啟用任何網站：不用開擴充功能連線
        return {}, ""

    if ports and gui_running(ports):
        # 視窗版占用了固定埠、擴充功能也連在視窗版上：不用等擴充功能連過來，直接用隨機埠＋觸發分頁
        log("視窗版正在執行：改用觸發分頁通知擴充功能（Chrome 會短暫出現一個分頁）。")
        ports = ()
    if ext_bridge.installed_extension_dir().exists():
        try:  # 和視窗版一樣：把新版擴充功能檔案和配對碼更新過去
            ext_bridge.prepare_extension()
        except OSError:
            pass
    bridge = ext_bridge.Bridge(opener=opener, ports=ports)
    try:
        bridge.listen()
        port = int(bridge.base.rsplit(":", 1)[1])
        if port in ports:
            # 擴充功能每 30 秒會試著連線：等一下下（8 秒），連上就不用開觸發分頁；沒連上就直接開觸發分頁，不空等
            log("等待 Chrome 擴充功能連線…")
            bridge.wait_connected(connect_wait)
        channel = settings["web"].get("browser") or "chrome"
        bridge.start([site_tuple(settings, k) for k in keys], channel, on_result, on_done)
        if not done.wait(timeout):
            with lock:
                if not done.is_set():
                    msg["text"] = f"等了 {int(timeout)} 秒還沒讀完（Chrome 有開嗎？擴充功能有啟用嗎？）"
                    done.set()
    except Exception as exc:  # noqa: BLE001
        with lock:
            msg["text"] = f"無法開始讀取：{describe_error(exc)}"
            done.set()
    finally:
        bridge.shutdown()
    with lock:
        return dict(results), msg["text"]


def fetch_api(keys: list[str], settings: dict) -> dict[str, ProviderResult]:
    out = {}
    for k in keys:
        ps = settings["providers"].get(k, {})
        if not ps.get("enabled", True):
            out[k] = ProviderResult(API_NAMES.get(k, k), notes=["已在設定中停用。"])
            continue
        try:
            out[k] = PROVIDERS[k].fetch(dict(ps), config.get_secrets(k))
        except Exception as exc:  # noqa: BLE001
            out[k] = ProviderResult(API_NAMES.get(k, k), errors=[describe_error(exc)])
    return out


# ---- 指令 ----
def cmd_sites(args, settings, out) -> int:
    enabled = set(enabled_sites(settings))
    rows = [{"key": k, "name": v["name"], "enabled": k in enabled, "url": site_tuple(settings, k)[2]}
            for k, v in web_reader.DEFAULT_SITES.items()]

    def show():
        for r in rows:
            print(f"  {r['key']:<16}{r['name']}" + ("" if r["enabled"] else "（已停用）"), file=out)
    emit({"sites": rows}, args.json, show, out)
    return EXIT_OK


def cmd_status(args, settings, out) -> int:
    keys = pick_sites(args.sites, settings)
    now = datetime.now().astimezone()
    data = [result_dict(k, r, now) for k, r in cached(keys).items()]
    for d in data:
        d["name"] = web_reader.DEFAULT_SITES[d["key"]]["name"]

    def show():
        for d in data:
            print_result(d, out)
    emit({"sites": data}, args.json, show, out)
    return EXIT_OK


def live_problem(settings) -> str:
    """aiud read、recommend --live 開始讀之前的檢查：要先在視窗版同意使用說明，而且要用「平常的 Chrome＋擴充功能」。
    可以讀就回傳空字串。"""
    if not settings["web"].get("consent"):
        return "還沒同意網頁額度的使用說明：請先打開 AI Usage Dashboard 按一次「讀取」並同意，之後才能用 aiud read。"
    if web_mode(settings) != "extension":
        # 專用瀏覽器設定檔模式：使用者想把帳號和平常的 Chrome 分開，CLI 不能改用平常的 Chrome 去讀
        return "CLI 只支援「平常的 Chrome＋擴充功能」模式（設定 → 網頁讀取）。"
    return ""


def _can_read_live(settings, args, out, err, payload: dict) -> bool:
    """不能讀就把原因印到 stderr；--json 時 stdout 照樣輸出一份合法的 JSON（problem 寫原因），AI 才讀得懂。"""
    problem = live_problem(settings)
    if not problem:
        return True
    print(problem, file=err)
    if args.json:
        emit({**payload, "problem": problem}, True, lambda: None, out)
    return False


def failed_keys(results: dict[str, Optional[ProviderResult]], keys: list[str]) -> list[str]:
    """這次沒有讀到新資料的網站：沒有結果，或照視窗版的同一套規則算「沒讀到」
    （讀取失敗、診斷出問題、只能顯示上次的快取、只有方案名稱沒有用量）。"""
    from .pipeline import needs_reread  # 避免循環匯入

    return [k for k in keys if results.get(k) is None or needs_reread(results[k])]


def live_exit(keys: list[str], failed: list[str], problem: str, got_any: bool) -> int:
    if (problem and not got_any) or (keys and len(failed) == len(keys)):
        return EXIT_ERROR
    return EXIT_PARTIAL if failed else EXIT_OK


def cmd_read(args, settings, out, err) -> int:
    keys = pick_sites(args.sites, settings)
    if not _can_read_live(settings, args, out, err, {"sites": [], "failed": keys}):
        return EXIT_ERROR
    log = (lambda s: print(s, file=err)) if not args.quiet else (lambda s: None)
    results, problem = read_live(keys, settings, timeout=args.timeout, log=log)
    failed = failed_keys(results, keys)
    now = datetime.now().astimezone()
    data = []
    for k in keys:
        r = results.get(k)
        if r is None:  # 沒讀到：用上次的資料
            r = web_cache.cached_result(k, why="這次沒有讀到。")
        d = result_dict(k, r, now)
        d["name"] = web_reader.DEFAULT_SITES[k]["name"]
        data.append(d)

    def show():
        for d in data:
            print_result(d, out)
        if problem:
            print(f"⚠ {problem}", file=out)
        if failed:
            names = "、".join(web_reader.DEFAULT_SITES[k]["name"] for k in failed)
            print(f"⚠ 這次沒有讀到：{names}", file=out)
    emit({"sites": data, "problem": problem, "failed": failed}, args.json, show, out)
    return live_exit(keys, failed, problem, bool(results))


def cmd_api(args, settings, out) -> int:
    names = [n.lower() for n in args.providers] or list(PROVIDERS)
    bad = [n for n in names if n not in PROVIDERS]
    if bad:
        raise SystemExit(f"不認得的服務：{', '.join(bad)}（可用：{', '.join(PROVIDERS)}）")
    data = [result_dict(k, r) for k, r in fetch_api(names, settings).items()]
    enabled = {k for k in names if settings["providers"].get(k, {}).get("enabled", True)}
    for d in data:
        d.pop("stale", None)
        d["enabled"] = d["key"] in enabled

    def show():
        for d in data:
            print_result(d, out)
        if not enabled:
            print("⚠ 要查的服務都已在設定中停用，這次沒有查詢。", file=out)
    emit({"providers": data}, args.json, show, out)
    # 結束碼只看有啟用的服務：停用的不算成功、也不算失敗；全部停用＝沒有查詢，回 1
    checked = [d for d in data if d["enabled"]]
    return EXIT_ERROR if not checked or all(d["status"] == "error" for d in checked) else EXIT_OK


def cmd_recommend(args, settings, out, err) -> int:
    keys = enabled_sites(settings)
    results = cached(keys)
    problem = ""
    failed: list[str] = []
    code = EXIT_OK
    if args.live:
        if not _can_read_live(settings, args, out, err, {"ranking": [], "failed": keys}):
            return EXIT_ERROR
        live, problem = read_live(keys, settings, timeout=args.timeout,
                                  log=(lambda s: print(s, file=err)) if not args.quiet else (lambda s: None))
        failed = failed_keys(live, keys)
        code = live_exit(keys, failed, problem, bool(live))
        results.update({k: v for k, v in live.items() if v is not None})
    ranks = ranking.rank_all([(k, web_reader.DEFAULT_SITES[k]["name"], results.get(k)) for k in keys])
    data = [rank_dict(r) for r in ranks]
    ages = {k: web_cache.age_text(r.fetched_at) for k, r in results.items() if r is not None}
    for d in data:
        d["age"] = ages.get(d["key"], "")

    def show():
        for i, d in enumerate(x for x in data if x["tier"] not in ("未讀取", "併入他家")):
            extra = []
            if d["remaining"] is not None:
                extra.append(f"剩 {d['remaining'] * 100:.0f}%")
            if d["reset_in"]:
                extra.append(f"{d['reset_in']}重設")
            if d["age"]:
                extra.append(f"資料：{d['age']}")
            print(f"{i + 1}. {d['name']}【{d['tier']}】{'，'.join(extra)}", file=out)
            print(f"   {d['advice']}", file=out)
        for d in data:
            if d["tier"] == "併入他家":
                print(f"（{d['name']}：{d['advice']}）", file=out)
        missing = [d["name"] for d in data if d["tier"] == "未讀取"]
        if missing:
            print(f"（沒有資料：{'、'.join(missing)}）", file=out)
        if problem:
            print(f"⚠ {problem}", file=out)
        if failed:
            names = "、".join(web_reader.DEFAULT_SITES[k]["name"] for k in failed)
            print(f"⚠ 這次沒有讀到新資料（建議用的是上次的數字）：{names}", file=out)
    payload = {"ranking": data, "problem": problem}
    if args.live:
        payload["failed"] = failed
    emit(payload, args.json, show, out)
    return code


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aiud", description="AI Usage Dashboard 指令列版：查各家 AI 的剩餘額度。")
    p.add_argument("--version", action="version", version=f"AI Usage Dashboard CLI {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, live=False):
        sp.add_argument("--json", action="store_true", help="輸出 JSON（給程式或 Claude 讀）")
        if live:
            sp.add_argument("--timeout", type=float, default=240, help="最多等幾秒（預設 240）")
            sp.add_argument("-q", "--quiet", action="store_true", help="不顯示進度")
        return sp

    common(sub.add_parser("status", help="顯示上次讀到的網頁額度（快取）")).add_argument("sites", nargs="*")
    common(sub.add_parser("read", help="透過 Chrome 擴充功能重新讀取網頁額度"), live=True).add_argument("sites", nargs="*")
    common(sub.add_parser("api", help="查 API 餘額（DeepSeek、TypeSafe、Poe）")).add_argument("providers", nargs="*")
    rec = common(sub.add_parser("recommend", help="建議現在先用哪家"), live=True)
    rec.add_argument("--live", action="store_true", help="先重新讀取再建議（預設用快取）")
    common(sub.add_parser("sites", help="列出網站代號"))
    return p


def main(argv: Optional[list[str]] = None, out=None, err=None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    for s in (out, err):  # Windows 主控台預設不是 UTF-8：中文和符號才不會變亂碼或出錯
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    args = build_parser().parse_args(argv)
    settings = config.load_settings()
    try:
        if args.cmd == "sites":
            return cmd_sites(args, settings, out)
        if args.cmd == "status":
            return cmd_status(args, settings, out)
        if args.cmd == "read":
            return cmd_read(args, settings, out, err)
        if args.cmd == "api":
            return cmd_api(args, settings, out)
        if args.cmd == "recommend":
            return cmd_recommend(args, settings, out, err)
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=err)
            return EXIT_USAGE
        raise
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
