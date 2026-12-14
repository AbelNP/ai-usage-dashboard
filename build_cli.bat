@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 指令列版 aiud.exe（和 build.bat 的視窗版分開打包，不影響原本的 AIUsageDashboard.exe）
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
rem 本機的配對碼不能打包進 exe（每台電腦自己產生）
if exist quota_monitor\chrome_extension\pair.json del quota_monitor\chrome_extension\pair.json
.venv\Scripts\pyinstaller --noconfirm --onefile --console --name aiud --collect-submodules keyring.backends --collect-submodules quota_monitor --copy-metadata keyring --hidden-import win32ctypes.core --add-data "quota_monitor\chrome_extension;quota_monitor\chrome_extension" run_cli.py
echo.
echo 完成：dist\aiud.exe
echo 試試看：dist\aiud.exe status
pause
