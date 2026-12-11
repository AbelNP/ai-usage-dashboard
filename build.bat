@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
)
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.venv\Scripts\pyinstaller --noconfirm --onefile --windowed --name AIUsageDashboard --collect-submodules keyring.backends --collect-submodules quota_monitor --copy-metadata keyring --hidden-import win32ctypes.core --collect-data playwright --add-data "quota_monitor\chrome_extension;quota_monitor\chrome_extension" run_app.py
echo.
echo 完成：dist\AIUsageDashboard.exe
pause
