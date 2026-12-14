# AI Usage Dashboard

**English** | [繁體中文](README.zh-TW.md)

A Windows desktop app (Python + tkinter) that shows how much of your AI subscriptions and API credits you have left — all in one window — and tells you which service to use right now.

> The app's interface is in Traditional Chinese.

![Web quota tab (test data)](docs/screenshot-web.png)

## Features

- **📊 Web quotas** – reads the usage pages of your subscriptions (or free plans) through your everyday Chrome, so you stay signed in with your own accounts:
  Claude, ChatGPT, Grok, Gemini, Antigravity, Gemini Notebook, Google Flow, Higgsfield, Copilot, Perplexity, Qwen, Kimi, Manus, Cursor, GitHub Copilot, Muse (muse.ai), Muse Code (dev.meta.ai), Jimeng (jimeng.jianying.com), Dreamina (dreamina.capcut.com), Kling (klingai.com) and Hailuo (hailuoai.video).
  - Usage bars for 5-hour / daily / weekly limits, with reset times and countdowns.
  - Detects your plan name (e.g. Claude Pro, ChatGPT Plus, Google AI Pro); you can override it in Settings.
  - Credit-based services: converts "credits left" into "used / total" (e.g. Google Flow 50 per day + 1,000 per month, Higgsfield monthly credits and reset day).
  - **Free resets**: shows ChatGPT "usage limit resets" and Claude "full reset" cards with their expiry.
  - **Higgsfield special offers** from the gift menu, with days left.
  - **⏰ Deadline alerts**: anything expiring within 3 days turns red, within 7 days orange, and a banner lists the most urgent items.
- **🏆 Which one should I use?** – ranks every service by remaining quota and time to reset (use what resets soon first, save what is almost empty) and suggests a daily budget.
- **API credits** – DeepSeek account balance; TypeSafe (Jev) API key check and model list; Poe point balance and recent point usage.
- **🌐 Usage pages** – one button opens any service's official usage or billing page in your browser.
- **Card buttons** – Open (service home), Log in, Read, Details (raw text that was read).
- **Health lights and diagnosis** – each card has a light (green OK, yellow stale or low-confidence, red failed, grey not read yet), and the status bar counts them. When a read fails, the card says which kind of problem it is and how to fix it:
  🔐 not signed in, 🤖 blocked by a bot check (Cloudflare / CAPTCHA), 🧩 page loaded but no usage found (the site probably changed), ⏳ page did not load.
- **Hot-patchable site rules** – what to wait for, which menus to open and how to recognise login and bot-check pages live in a versioned file, `chrome_extension/site_rules.json`. When a site changes, **🛠 Site rules → Check for updates** downloads the latest rules from this repository, without updating the app or reloading the extension.

## How web reading works

None of these services offers an official API for subscription quotas, so the app reads the text on their usage pages.

### Default: your everyday Chrome + the bundled extension

Since Chrome 136, [external programs can no longer control your normal Chrome profile](https://developer.chrome.com/blog/remote-debugging-port), so the app ships a small Manifest V3 extension (`quota_monitor/chrome_extension/`) that does the reading inside the browser.

1. On the web quota tab, click **🧩 Install extension**. The app copies the extension to `%LOCALAPPDATA%\AIQuotaMonitor\chrome-extension`.
2. Open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and select that folder.
3. Click **Read**. The app runs a tiny server on `127.0.0.1` (ports 47821–47823). The extension keeps a WebSocket connection to it, so a read starts silently without opening a tab or bringing Chrome to the front; if the extension is not connected yet, the app opens a trigger page instead. The extension reads three usage pages at a time in background tabs, sends the visible text back to the app with a heartbeat every 10 seconds, and closes the tabs.

Notes:

- The extension only talks to the local app, and every read uses a new random token.
- Claude, ChatGPT and Cursor usage is read from each site's own usage API, called inside the signed-in tab (`/api/organizations/{org}/usage`, `backend-api/wham/usage`, `/api/usage-summary`), so the app does not wait for the page to draw or click any menu. Only numbers, reset times and the plan name are returned (no account name, email or token). If the API fails (not signed in, site changed), the page text is read as before.
- Muse (muse.ai) has no usage API. Inside the signed-in settings tab, the extension finds the settings dialog's Next.js server action (`fetchSubscriptionAction`) in the page's own scripts and calls it: weekly usage %, reset time, tokens left and top-up tokens. The action ID changes with each muse.ai deploy; if it cannot be found, the page text is read.
- Muse Code is read from `dev.meta.ai`'s own API (`/api/portal/teams/{id}/subscription-quota`): 5-hour and weekly usage. Team names and IDs are not returned.
- Jimeng and Kling (video generation, credit based) are read from the sites' own credit endpoints (`/commerce/v1/benefits/user_credit`, `/api/account/point`). These endpoints come from community open-source projects, not official documentation; if they fail, the page text is read.
- Dreamina (Jimeng's international site) first uses the credit response the page itself receives, then calls the same `user_credit` endpoint on `commerce-api-sg.capcut.com` / `commerce.us.capcut.com` (signing approach learned from dreamina-api, MIT License), then falls back to the page text.
- Hailuo has no known credit endpoint; the credits shown on the page are read.
- GitHub Copilot is read from the Usage section of `github.com/settings/copilot` (AI credits used this cycle).
- ChatGPT's free usage-limit resets are read from ChatGPT's own `wham/rate-limit-reset-credits` API inside the signed-in tab (the session token is used in the page only and never returned or stored); if that fails, the page text is used.
- Gemini Notebook usage and Google Flow credits are read by calling the page's own RPC from inside the signed-in tab, so no menu needs to be opened. The page token is read fresh each time and never stored.
- If the Antigravity CLI `agy` is installed, Antigravity usage is read with `agy usage --json` (no browser needed); otherwise, or if that fails, it falls back to the browser.
- In the browser, Antigravity usage is read by keeping a copy of the response the page itself receives from its quota API (`GetUserQuotaSummary`), so it works in a background tab. Cookies are never read.
- Some menus (Google Flow, Higgsfield, and Gemini Notebook as a fallback) are opened automatically. The extension only opens menus; it never changes settings or claims offers.
- When a Google button ignores script-generated clicks, the extension sends a real mouse click through the Chrome debugger API. Chrome shows a "started debugging this browser" bar for a few seconds while this happens.
- After updating the app, click **⟳ Reload** on the extension in `chrome://extensions`. The app tells you when the extension is out of date.
- Microsoft Edge works too: choose Edge in Settings and load the extension from `edge://extensions`.

### Extension security: what it can and cannot do

The extension asks for powerful-sounding permissions, so here is exactly what it does with them.

**Data flow**

```mermaid
flowchart LR
    A["AI sites<br/>(your signed-in Chrome tabs)"] -->|"usage page text,<br/>the site's own usage API"| B["Chrome extension<br/>AI Usage Dashboard connector"]
    B -->|"127.0.0.1 only<br/>(WebSocket / HTTP)"| C["Local Python app<br/>on this PC"]
    C --> D["Cards on screen<br/>+ last-good numbers cache"]
```

```text
AI sites (signed-in tabs) ──► Chrome extension ──► local Python app (127.0.0.1) ──► cards on your screen
                                                     nothing is sent to any other server
```

**What it reads**

- The visible text of each usage page you enabled (for example `claude.ai/new#settings/usage`).
- For some sites, the usage data the site's own page asks for: Claude, ChatGPT, Cursor, Muse Code, Jimeng and Kling (their usage or credit APIs), Muse (the settings server action), Gemini Notebook and Google Flow (the page's RPC), ChatGPT free resets (`wham/rate-limit-reset-credits`), Antigravity (a copy of the `GetUserQuotaSummary` response the page receives).

**What it does not read**

- Cookies: the extension has no `cookies` permission and never reads `document.cookie`.
- Passwords, payment details, browsing history or bookmarks.
- Tabs you opened yourself, with one exception: on **Antigravity, Jimeng, Dreamina and Kling** pages, a small script (`capture.js`) is added when the page loads, including tabs you open yourself. It wraps the page's `fetch`/`XMLHttpRequest` and keeps a copy of only the responses whose URL names the usage or credit API (`GetUserQuotaSummary`, `GetUserAccountSettings`, `user_credit`, `account/point`), in that tab's memory. It does not change requests, read cookies or tokens, save anything to disk, or send anything anywhere; the extension reads that copy only when it opens the page itself for a read.
- To call ChatGPT's, Notebook's and Flow's own usage API, the extension runs a small function inside that site's tab, and the site's sign-in token is used **inside that tab only**, the same way the page itself uses it. The token is never returned to the extension, sent to the app, or saved.

**Where the data goes**

- Only to the app on your own PC at `127.0.0.1` (ports 47821–47823). Each read uses a new random token.
- The app and the extension check each other with a pairing key. The app creates a random key the first time (`%APPDATA%\AIQuotaMonitor\ext_pair.json`) and writes it into the extension folder as `pair.json`; web pages and other extensions cannot read that file. The extension runs a job only if it carries a signature made with that key, and the WebSocket connection starts only after both sides answer each other's challenge. Another extension, or another program that takes over the port, cannot send the extension work or pretend to be the extension.
- The extension opens only URLs on the sites listed in `manifest.json`, even if it is asked to open something else.
- Usage pages can show your name, email or recent conversation titles in the sidebar. That text goes only to the local app, where you can see it under **Details**. It is not written to disk: the cache (`%APPDATA%\AIQuotaMonitor\web_cache.json`) keeps only the numbers shown on the cards.

**What it never does**

- Buy, upgrade, subscribe, claim offers, or use a free reset. It never clicks such buttons: a hard-coded block (`NEVER_CLICK` in `lib/common.js`) refuses any button whose text or label says buy, upgrade, subscribe, pay, claim, redeem, sign out, delete or cancel, and the site rules file cannot change that. The block applies to every click and hover, including the account menu. Before a real mouse click (below), the extension checks again what is under that point right now, and does not click if the page has redrawn and a blocked button is there.
- Change settings. The only clicks are opening menus that show usage: the Gemini Notebook settings gear and its "Usage" item (fallback only), and the account menu on Google Flow and Higgsfield.
- Run code from the rules file. Site rules (`site_rules.json`) contain only text patterns and on/off switches; both the app and the extension check every pattern before using it. The app downloads rules (`raw.githubusercontent.com`, this repository only) only when you click **Check for updates**.
- Read anything on its own. Pages are read only when you click **Read** or **Read all**, or run `aiud read` / `aiud recommend --live`. While the app is open, the extension keeps a local connection to it (and re-checks every 30 seconds), but that only waits for your click.

**Why each permission is needed**

| Permission | Used for |
|---|---|
| `scripting` | Read the text of the usage tabs it opened, and call the site's own usage API inside that tab. |
| `debugger` | Only when a menu button ignores script clicks (for example the Gemini Notebook settings gear): send one real mouse click to that tab, after re-checking what is under the pointer. Chrome shows a "started debugging this browser" bar for a few seconds. |
| `alarms` | Re-check the local connection to the app every 30 seconds. |
| Host permissions | 33 AI-site addresses (below), so it can open and read their usage pages, plus `http://127.0.0.1` to talk to the app. |

**The sites it can read (34 host permissions in `manifest.json`)**

- Claude `claude.ai` · ChatGPT `chatgpt.com` · Grok `grok.com` · Perplexity `www.perplexity.ai`
- Gemini `gemini.google.com` · Gemini Notebook `notebook.google.com` · Google Flow `flow.google.com`, `labs.google` · Antigravity `antigravity.google.com`
- Copilot `account.microsoft.com` · GitHub Copilot `github.com` · Cursor `cursor.com`, `www.cursor.com`
- Qwen `chat.qwen.ai` · Kimi `kimi.ai`, `www.kimi.ai`, `kimi.com`, `www.kimi.com` · Manus `manus.im`
- Muse `muse.ai` · Muse Code `dev.meta.ai` · Higgsfield `higgsfield.ai`
- Jimeng `jimeng.jianying.com` · Dreamina `dreamina.capcut.com`, `commerce-api-sg.capcut.com`, `commerce.us.capcut.com`
- Kling `kling.ai`, `*.kling.ai`, `klingai.com`, `*.klingai.com`, `klingai.kuaishou.com` · Hailuo `hailuoai.video`, `www.hailuoai.video`
- The app on this PC: `http://127.0.0.1`

You can review all of this in [`quota_monitor/chrome_extension/`](quota_monitor/chrome_extension/), and remove the extension at any time in `chrome://extensions`.

### Alternative: dedicated browser profile

Under **Settings → Web reading → Reading method**, choose the dedicated profile. The app then uses Playwright to launch a separate Chrome profile (`%LOCALAPPDATA%\AIQuotaMonitor\browser-profile`), and you log in to each site once in that window. No extension is needed.

> ⚠ Many AI services' terms of use prohibit automated access to their websites, and doing it may get an account restricted. **Use at your own risk.** Site redesigns or bot checks can break reading, and the numbers are for reference only. Web quotas are read only when you click a button.

## API credits

| Service | Key | Shows |
|---|---|---|
| DeepSeek | API key `sk-...` (platform.deepseek.com) | Availability, total balance, topped-up / granted balance |
| Poe | API key (poe.com/api/keys, or env `POE_API_KEY`) | Point balance; points used today and in the last 30 days. Only `/usage/current_balance` and `/usage/points_history` are called, so no points are spent. |
| TypeSafe (Jev) | API key (typesafe.ai console, or env `TYPESAFE_API_KEY`) | Key validity and available models; rate-limit usage when the response includes rate-limit headers. TypeSafe has no balance API. Only `GET /v1/models` is called, so no credits are spent. |

API quotas can refresh automatically every 5 / 15 / 30 / 60 minutes.

![API tab (test data)](docs/screenshot.png)

## Install and run (Windows)

**Easiest: download the exe.** Get `AIUsageDashboard.exe` from this repository's
[Releases](https://github.com/AbelNP/ai-usage-dashboard/releases/latest); no Python needed. GitHub Actions builds it
from the public source code, and `SHA256SUMS.txt` on the same page lets you verify the file. Because the checksum file sits
in the same Release as the exe, each exe also has a GitHub build provenance attestation, which shows it was built by this
repository's Actions from that tag; with the GitHub CLI, run
`gh attestation verify AIUsageDashboard.exe -R AbelNP/ai-usage-dashboard`. The exe is not code-signed,
so Windows SmartScreen may warn on first run: choose *More info → Run anyway*. On start-up (at most once a day) the app
checks for a newer release and only shows a notice; it never downloads or installs anything. You can turn this off in Settings.

From source:

1. Install [Python 3.10+](https://www.python.org/downloads/windows/). Tick *Add python.exe to PATH* and keep the *tcl/tk* option.
2. Double-click `run.bat`. The first run creates a virtual environment and installs dependencies.
3. The built-in help (❓) opens on first launch. Follow it to install the extension, and enter API keys under ⚙ Settings.

### Build a single .exe

Double-click `build.bat`. The executable is written to `dist\AIUsageDashboard.exe` and runs on PCs without Python. If you are upgrading from an older version, delete `.venv` first. The PyInstaller options live in `tools/build_exe.py`, shared by `build.bat` and GitHub Actions.

### Command-line version (aiud)

`aiud.exe` reads the same data from a terminal: `aiud status`, `aiud read claude`, `aiud recommend`, each with `--json`, plus a Claude Code skill in `skill/ai-usage`. It shares settings, cache and keys with the window app. Releases include a built `aiud.exe`; to build it yourself run `build_cli.bat`. See [CLI.md](CLI.md) (Traditional Chinese).

### Releasing (maintainers)

1. Bump `__version__` in `quota_monitor/__init__.py` (for example `1.41.0`), commit and push to `main`.
2. Create and push the matching tag: `git tag v1.41.0`, then `git push origin v1.41.0`.
3. GitHub Actions (`.github/workflows/release.yml`) checks that the tag matches `__version__`, runs all tests (including the browser integration tests), builds on Windows, starts the built exe once (`tools/smoke_test.ps1`), records a build provenance attestation and publishes a Release with the exe and `SHA256SUMS.txt`. No secrets are needed.

Every push and pull request also runs `.github/workflows/ci.yml`: all tests, including the extension tests in a real Chromium, plus a Windows build that is started once to check that it opens.

To try a build without publishing, open Actions → *Release* → *Run workflow*; the exe is attached to that run as an artifact for 7 days.

## Keys and privacy

- API keys are stored in **Windows Credential Manager** (service name `AIQuotaMonitor`), never in files. Environment variables such as `DEEPSEEK_API_KEY` also work and take precedence.
- Other settings are saved in `%APPDATA%\AIQuotaMonitor\config.json`. (Storage locations keep the app's former name, AI Quota Monitor, so existing keys and settings carry over.)
- API keys are sent only to each service's official API (`api.deepseek.com`, `api.typesafe.ai`, `api.poe.com`).
- The update check only reads this repository's public latest version from `api.github.com` and sends no data. Turn it off under ⚙ Settings → General.
- Page text that is read stays on your computer and is not saved to disk; only the card numbers are cached. See [Extension security](#extension-security-what-it-can-and-cannot-do).

## Development

```bash
pip install -r requirements.txt
python -m unittest discover tests     # local fake servers, no real keys needed
python run_app.py
```

Set `TEST_CHROMIUM_PATH` to a Chromium binary to also run the end-to-end tests, which load the real extension against mock pages.

```
quota_monitor/
  app.py                 GUI (tkinter)
  config.py              settings and key storage
  help_text.py           in-app help
  links.py               "Usage pages" menu
  ranking.py             "Which one should I use?" ranking
  web_reader.py          shared page-text parsing (numbers, dates, countdowns, credits);
                         dedicated-profile mode (Playwright)
  sites/                 one adapter per AI site (claude.py, chatgpt.py, grok.py, gemini.py,
                         antigravity.py, flow.py, manus.py, ...): name, URLs, plan names,
                         and that site's own parser
  agy_cli.py             Antigravity via `agy usage --json`
  web_cache.py           card source/reliability and the last-good cache
  ext_bridge.py          extension mode: local server, opening the normal browser
  diagnose.py            failure diagnosis (login / bot check / selector / load) and health lights
  site_rules.py          versioned site rules: load, validate, update from GitHub, reset
  updater.py             new-version check (GitHub latest release, notice only)
  chrome_extension/      the connector extension (Manifest V3)
    background.js        connection to the app and the read flow
    site_rules.json      versioned text rules per site (hot-patchable)
    lib/                 shared code: rules, page actions (with the no-buy safety block), RPC/API readers
    sites/<key>.js       per-site code: how each site's API response becomes text
  providers/             API providers (DeepSeek, TypeSafe, Poe)
tests/                   unit tests and browser end-to-end tests
```

When a site changes its usage page, fix its file under `sites/`; other sites are not affected. To add a site, add `sites/<key>.py` with an `ADAPTER = SiteAdapter(...)` and add the key to `ORDER` in `sites/__init__.py`. Inside the browser, a site's code (RPC/API response formats) is in `chrome_extension/sites/<key>.js`; its text rules (what to wait for, which menu items to click) are in `chrome_extension/site_rules.json`. For a rules-only fix, raise `version` in `site_rules.json` and push it to `main`: users get it with **Check for updates**.

To add an API provider, add a module with `fetch(settings, secrets) -> ProviderResult` under `providers/`, and register it in `PROVIDERS` (`providers/__init__.py`) and in `BRAND` and `SettingsDialog.FIELDS` (`app.py`).

## License

[MIT](LICENSE)

The usage API endpoints and response fields for Claude, ChatGPT (`wham/usage`), Cursor, Poe, Muse and Muse Code were learned from [CodexBar](https://github.com/steipete/CodexBar) (MIT License, © Peter Steinberger). The Jimeng, Dreamina and Kling credit endpoints were learned from the open-source projects jimeng2api, jimeng-free-api-all, klingCreator and dreamina-api (MIT License). The code here is written separately; CodexBar's cookie and token import is not used.

This project is not affiliated with Anthropic, OpenAI, xAI, Google, Microsoft, Perplexity, Alibaba, Moonshot AI, Higgsfield, DeepSeek, TypeSafe, Anysphere (Cursor), GitHub, Poe, Meta, ByteDance, Kuaishou or MiniMax. All trademarks belong to their owners.
