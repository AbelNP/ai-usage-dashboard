"""打包成 Windows exe（build.bat 和 GitHub Actions 共用同一份參數）。

用法：python tools/build_exe.py          → dist/AIUsageDashboard.exe
     python tools/build_exe.py --cli    → 另外打包 dist/aiud.exe（有 run_cli.py 時）
     python tools/build_exe.py --cli-only → 只打包 dist/aiud.exe（build_cli.bat 用）
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXT = os.path.join("quota_monitor", "chrome_extension")

COMMON = [
    "--noconfirm", "--onefile",
    "--collect-submodules", "keyring.backends",
    "--collect-submodules", "quota_monitor",
    "--copy-metadata", "keyring",
    "--hidden-import", "win32ctypes.core",
    "--collect-data", "playwright",
    "--add-data", f"{EXT}{os.pathsep}{EXT}",
]


def run(args: list[str]) -> None:
    import PyInstaller.__main__
    print("pyinstaller", " ".join(args), flush=True)
    PyInstaller.__main__.run(args)


def main(argv: list[str]) -> int:
    os.chdir(ROOT)
    # 本機的配對碼（跑測試時會寫進擴充功能資料夾）不能打包進 exe：每台電腦要自己產生
    pair = ROOT / EXT / "pair.json"
    if pair.exists():
        pair.unlink()
    if "--cli-only" not in argv:
        run(COMMON + ["--windowed", "--name", "AIUsageDashboard", "run_app.py"])
    if ("--cli" in argv or "--cli-only" in argv) and (ROOT / "run_cli.py").exists():
        run(COMMON + ["--console", "--name", "aiud", "run_cli.py"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
