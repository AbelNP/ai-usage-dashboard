@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 指令列版 aiud.exe（和 build.bat 的視窗版分開打包，不影響原本的 AIUsageDashboard.exe）
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
rem 打包參數和 build.bat、GitHub Actions 共用 tools\build_exe.py（也會先刪掉本機的配對碼 pair.json）
.venv\Scripts\python tools\build_exe.py --cli-only
echo.
echo 完成：dist\aiud.exe
echo 試試看：dist\aiud.exe status
pause
