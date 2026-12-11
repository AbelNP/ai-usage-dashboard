// Grok：讀 grok.com/dashboard 的畫面文字。等待條件見 site_rules.json。
// 這個檔案只放「程式碼」的部分（API 回應怎麼轉成文字）；等待條件、要點的按鈕等文字規則在 site_rules.json，
// 網站改版時可以只更新規則檔（不用改程式）。

defineSite("grok", {});
