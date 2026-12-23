@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv (
  py -3 -m venv .venv || python -m venv .venv
)
rem 舊版還開著時 exe 會被鎖住、覆蓋失敗：先關掉（建好後會自動開新版）
rem 先請它正常關閉（會存好視窗位置等設定），2 秒後還在才強制關
tasklist /fi "imagename eq AIUsageDashboard.exe" | find /i "AIUsageDashboard.exe" >nul && (
  taskkill /im AIUsageDashboard.exe >nul 2>&1
  timeout /t 2 /nobreak >nul
  taskkill /im AIUsageDashboard.exe /f >nul 2>&1
)
.venv\Scripts\python -m pip install -r requirements.txt pyinstaller
.venv\Scripts\python tools\build_exe.py %*
if errorlevel 1 goto failed
if not exist dist\AIUsageDashboard.exe goto failed
echo %* | find "--cli-only" >nul && exit /b 0
echo.
echo 完成：dist\AIUsageDashboard.exe，正在啟動新版…
start "" "%~dp0dist\AIUsageDashboard.exe"
exit /b 0

:failed
echo.
echo 建置失敗，沒有啟動。請看上面的錯誤訊息。
pause
exit /b 1
