// Antigravity：旁聽網頁自己呼叫的 GetUserQuotaSummary（capture.js），不用等畫面畫出來。
// 這個檔案只放「程式碼」的部分（API 回應怎麼轉成文字）；等待條件、要點的按鈕等文字規則在 site_rules.json，
// 網站改版時可以只更新規則檔（不用改程式）。

// GetUserQuotaSummary 回應：群組 [[限制…], "Gemini Models", 說明]；
// 限制 ["gemini-weekly", "Weekly Limit Remaining", "weekly", 剩餘比例(0~1), null, ["重設秒數"], "…fully refresh in …"]
// 轉成和設定頁一樣的文字，交給原本的解析程式
function formatAntigravityQuota(raw) {
  let data;
  try { data = JSON.parse(String(raw).replace(/^\)\]\}'\s*/, "")); } catch (e) { return ""; }
  const isLimit = (x) => Array.isArray(x) && typeof x[1] === "string" && /limit/i.test(x[1]) && typeof x[3] === "number";
  const groups = [];
  const walk = (x) => {
    if (!Array.isArray(x)) return;
    if (Array.isArray(x[0]) && x[0].length && x[0].every(isLimit) && typeof x[1] === "string") {
      groups.push(x);
      return;
    }
    x.forEach(walk);
  };
  walk(data);
  const out = [];
  for (const g of groups) {
    out.push(g[1]);
    for (const l of g[0]) {
      out.push(l[1]);
      if (typeof l[6] === "string" && l[6]) out.push(l[6]);
      out.push(Math.round(Math.max(0, Math.min(1, l[3])) * 100) + "%");
    }
  }
  return out.length ? "Models & Usage\n" + out.join("\n") : "";
}

defineSite("antigravity", {
  capture: { name: "GetUserQuotaSummary", plan: "GetUserAccountSettings", format: formatAntigravityQuota },
});
