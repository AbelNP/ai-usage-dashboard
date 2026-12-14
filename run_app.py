"""PyInstaller 與直接執行用的進入點。

AIUsageDashboard.exe --selftest <結果檔>
    打包後的自我檢查：載入所有模組、確認金鑰儲存後端、開啟視窗 2 秒後關閉，
    結果寫入指定檔案（--windowed 的 exe 沒有主控台可輸出）。
"""
import sys


def selftest(out_path: str) -> None:
    import os
    import tempfile

    # 用暫存資料夾當設定目錄，不影響使用者自己的設定
    os.environ["APPDATA"] = tempfile.mkdtemp(prefix="aiqm-selftest-")
    lines = []
    try:
        import keyring
        import requests  # noqa: F401

        from quota_monitor import config
        from quota_monitor.app import App
        from quota_monitor.providers import PROVIDERS

        backend = keyring.get_keyring()
        lines.append(f"keyring backend: {backend.__class__.__module__}.{backend.__class__.__name__}")
        lines.append(f"providers: {', '.join(PROVIDERS)}")
        lines.append(f"config: {config.config_path()}")
        # 網頁讀取：確認 Playwright 的 driver 有被打包進來（不啟動瀏覽器）
        from playwright._impl._driver import compute_driver_executable

        driver = compute_driver_executable()
        parts = driver if isinstance(driver, (tuple, list)) else (driver,)
        missing = [str(x) for x in parts if not os.path.exists(str(x))]
        if missing:
            raise RuntimeError(f"Playwright driver 不完整：{missing}")
        lines.append("playwright driver: ok")
        from quota_monitor import ext_bridge

        lines.append(f"chrome extension: v{ext_bridge.extension_version()}")
        # 不呼叫任何 API：把每家都設為停用再開視窗
        settings = config.load_settings()
        for ps in settings["providers"].values():
            ps["enabled"] = False
        settings["check_updates"] = False  # 不連網檢查新版本
        config.save_settings(settings)
        app = App()
        app.after(2000, app.destroy)
        app.mainloop()
        lines.append("gui: ok")
        if "fail" in backend.__class__.__module__ or "null" in backend.__class__.__module__:
            raise RuntimeError("找不到可用的金鑰儲存後端")
        lines.append("SELFTEST OK")
    except Exception as exc:  # noqa: BLE001
        lines.append(f"SELFTEST FAILED: {exc!r}")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--selftest":
        selftest(sys.argv[2])
    else:
        from quota_monitor.app import main

        main()
