# 開發與貢獻

> English summary: run the tests with `python -m unittest discover tests`; to add a site, follow the checklist below
> (Python adapter, extension script, manifest host permission, site rules, tests). Never commit keys, cookies,
> tokens or `pair.json`.

## 開發環境

```bash
pip install -r requirements.txt
python run_app.py                      # 視窗版
python run_cli.py status               # 指令列版
python -m unittest discover tests      # 用本機假伺服器測試，不需要真的金鑰
```

設定環境變數 `TEST_CHROMIUM_PATH`（指向 Chromium 執行檔）時，測試會用真的瀏覽器載入擴充功能，
對假的網頁跑完整的讀取流程（約 7 分鐘；Linux 沒有螢幕時用 `xvfb-run`）。GitHub Actions 的 `ci.yml` 每次推送都會跑全部測試。

## 不能放進 repo 的東西

這是公開的 repo。commit 之前請確認沒有：

- API 金鑰、密碼、token、cookie（包括從 DevTools 複製的請求標頭、HAR 檔、「Copy as cURL」）。
- 個人資料：姓名、email、帳號 ID、對話標題、團隊 ID。測試資料請用假的。
- `quota_monitor/chrome_extension/pair.json`：每台電腦自己產生的配對碼（已在 `.gitignore`，打包時也會刪掉）。

## 程式結構

```
quota_monitor/
  app.py                 視窗版（tkinter）
  cli.py                 指令列版 aiud
  pipeline.py            讀取結果的共用處理（快取、診斷、備註），視窗版和 aiud 共用
  config.py              設定檔與金鑰（Windows 認證管理員）
  help_text.py           程式內「使用說明」
  links.py               「🌐 用量頁面」選單的網址
  ranking.py             「🏆 建議用哪家」排行
  web_reader.py          共用的網頁文字解析（數字、日期、倒數、點數）；專用瀏覽器模式（Playwright）
  sites/                 每個 AI 網站一個 adapter：名稱、網址、方案名稱、該網站專屬的解析
  agy_cli.py             用 `agy usage --json` 讀 Antigravity
  web_cache.py           卡片的資料來源／可靠度，以及上次成功讀取的快取
  ext_bridge.py          擴充功能模式：本機伺服器、配對、派工作
  diagnose.py            讀不到時的診斷與健康燈號
  site_rules.py          版本化網站規則：載入、檢查、從 GitHub 更新、還原
  updater.py             檢查新版本
  chrome_extension/      「AI Usage Dashboard 連接器」擴充功能（Manifest V3）
    background.js        和程式的連線、讀取流程
    site_rules.json      各網站的文字規則（有版本號，可熱修補）
    lib/                 共用程式：規則、分頁動作（含 NEVER_CLICK 安全限制）、RPC／API 讀取
    sites/<key>.js       各網站專屬的程式碼（API 回應怎麼轉成文字）
  providers/             API 服務（DeepSeek、TypeSafe、Poe）
tests/                   單元測試和瀏覽器端對端測試
tools/                   打包（build_exe.py）、版本檢查、Windows 煙霧測試
```

## 修改網站的讀法

- 網站改版、只是要等的字或要點的選單變了：改 `chrome_extension/site_rules.json` 那個網站的規則，
  把最上面的 `version` 加 1，推到 `main`。使用者按「🛠 網站規則 → 檢查更新」就拿得到，不用更新程式。
  規則只能是文字比對和開關（程式和擴充功能都會檢查），不能放程式碼。
- 畫面文字的解析：改 `quota_monitor/sites/<key>.py` 的 `parse`。
- API／RPC 的讀法：改 `chrome_extension/sites/<key>.js`，並把 `manifest.json` 的 `version` 加一版
  （使用者要在 `chrome://extensions` 重新載入）。

## 新增一個網站（網頁額度卡片）

以代號 `example` 為例，要改這些地方：

1. **`quota_monitor/sites/example.py`**：放 `ADAPTER = SiteAdapter(key="example", name=…, color=…, url=用量頁, home=首頁, plans=…)`；
   需要專屬解析時加 `parse`。
2. **`quota_monitor/sites/__init__.py`**：
   - 在 `from . import (…)` 加上 `example`（要用一般 import，PyInstaller 才找得到）；
   - 加進 `_MODULES` 的 tuple；
   - 加進 `ORDER`（卡片的預設順序）；
   - 加進 `CATEGORIES` 其中一個分類（每個網站剛好出現一次，否則啟動時 assert 失敗）。
3. **`chrome_extension/sites/example.js`**：`defineSite("example", {…})`；只讀畫面文字時寫 `defineSite("example", {})` 即可。
4. **`chrome_extension/background.js`**：在最上面的 `importScripts(…)` 加 `"sites/example.js"`。
5. **`chrome_extension/manifest.json`**：
   - `host_permissions` 加上網站網址（擴充功能和程式都只開這裡列出的網站）；
   - 需要旁聽網頁的 API 回應時，把網址加進 `capture.js` 那組 `content_scripts.matches`；
   - `version` 加一版。
6. **`chrome_extension/site_rules.json`**：在 `sites` 加 `example` 的規則（例如 `must`：看到哪些字才算讀到用量），`version` 加 1。
7. **`quota_monitor/links.py`**：「🌐 用量頁面」選單加一筆官方用量頁。
8. **`quota_monitor/help_text.py`**：`GENERAL` 的網站清單和 `WEB` 的「各網站能讀到什麼」。
9. **README.md、README.zh-TW.md**：功能清單、「可以讀取的網站」清單和網站權限數量。
10. **測試**：`tests/test_sites.py` 的 `RegistrationTests` 會檢查第 5～7 步有沒有漏（網站權限、規則、用量頁面選單），
    漏了會直接說是哪個網站、哪個檔案；也要更新 `tests/test_sites.py`（有 `parse` 時更新 `test_web_reader_tables_built_from_adapters` 的集合），
    解析的例子放 `tests/test_usage_api.py` 或 `tests/test_web_reader.py`。測試資料請用假的帳號和數字。
11. **`CHANGELOG.md`**：寫一行這版新增了什麼。

## 新增一個 API 服務（API 額度卡片）

1. **`quota_monitor/providers/example_provider.py`**：`fetch(settings, secrets) -> ProviderResult`。
   - 金鑰先 `.strip()`，有空白或換行就回錯誤（參考 `base.bad_key`）；
   - 錯誤訊息用 `base.describe_error`，會自動遮掉金鑰；
   - 只呼叫查餘額的端點，不能花費額度。
2. **`quota_monitor/providers/__init__.py`**：加進 `PROVIDERS`（順序即卡片順序）。
3. **`quota_monitor/app.py`**：`BRAND`（顯示名稱、顏色）和 `SettingsDialog.FIELDS`（設定頁的欄位）。
4. **`quota_monitor/config.py`**：`DEFAULT_SETTINGS["providers"]` 加 `{"enabled": True}`；
   要支援環境變數時加進 `ENV_VARS`。
5. **`quota_monitor/cli.py`**：`API_NAMES`。
6. **`quota_monitor/help_text.py`**：`PROVIDERS` 加一個分頁（怎麼取得金鑰）。
7. **`quota_monitor/links.py`**、README 兩份的「API 額度」表格、`tests/test_providers.py`（用本機假伺服器）。

## 安全規則（改擴充功能時）

- 不讀 cookie（manifest 沒有 `cookies` 權限，也不讀 `document.cookie`）。網站的 token 只能在那個網站的分頁裡（MAIN world）使用，
  不能回傳給擴充功能或程式，也不能存下來。
- 所有點擊、滑鼠移過去都要經過 `lib/common.js` 的 `NEVER_CLICK`：不點購買、升級、訂閱、付款、領取、兌換、登出、刪除、取消。
- 只開 `manifest.json` 的 `host_permissions` 列出的網址。
- 回傳給程式的只有用量需要的文字或數字，不回傳帳號名稱、email、團隊名稱或 ID。

## 發佈新版

見 README 的「發佈新版（維護者）」：改 `quota_monitor/__init__.py` 的 `__version__`、更新 `CHANGELOG.md`、推上 `main`，
再建立同名標籤 `vX.Y.Z`，GitHub Actions 會測試、打包並建立 Release。
