# 打包後的檢查：exe 能不能開、模組有沒有打包齊全（CI 和 Release 共用）
$ErrorActionPreference = "Stop"
$out = Join-Path $env:RUNNER_TEMP "selftest.txt"
# 視窗版沒有主控台：用 --selftest 把結果寫到檔案（開視窗 2 秒後自己關掉）
$p = Start-Process -FilePath "dist\AIUsageDashboard.exe" -ArgumentList "--selftest", $out -PassThru
if (-not $p.WaitForExit(180000)) { $p.Kill(); throw "AIUsageDashboard.exe --selftest 超過 3 分鐘沒有結束" }
Get-Content $out
if (-not (Select-String -Path $out -Pattern "SELFTEST OK" -Quiet)) { throw "AIUsageDashboard.exe 自我檢查失敗" }
if (Test-Path "dist\aiud.exe") {
  & dist\aiud.exe --version
  if ($LASTEXITCODE -ne 0) { throw "aiud.exe --version 失敗" }
  $data = & dist\aiud.exe sites --json | ConvertFrom-Json
  if ($LASTEXITCODE -ne 0 -or $data.schema -ne 1) { throw "aiud.exe sites --json 失敗或格式版本不對" }
  $sites = @($data.sites)
  if ($sites.Count -lt 10) { throw "aiud.exe sites 只列出 $($sites.Count) 個網站" }
  "aiud.exe: $($sites.Count) 個網站"
}
"SMOKE TEST OK"
