// GitHub Copilot：讀 github.com/settings/copilot（Copilot 設定頁）的畫面文字。
// GitHub Copilot 改用「AI Credits」計價後，個人帳號的用量顯示在這一頁的「Usage」區塊
// （例如「450 / 1,000 AI credits used」）；等待條件見 site_rules.json，解析在程式的 sites/github_copilot.py。
// 註：CodexBar 等工具用的 api.github.com/copilot_internal/user 需要另外的 OAuth token，本程式不使用。

defineSite("github_copilot", {});
