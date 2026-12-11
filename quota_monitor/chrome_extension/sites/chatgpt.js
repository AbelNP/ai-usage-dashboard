// ChatGPT：用量頁的畫面文字＋免費重設 API（wham/rate-limit-reset-credits）。
// 這個檔案只放「程式碼」的部分（API 回應怎麼轉成文字）；等待條件、要點的按鈕等文字規則在 site_rules.json，
// 網站改版時可以只更新規則檔（不用改程式）。

// 在 chatgpt.com 網頁裡執行：用 /api/auth/session 取得登入 token，呼叫免費重設 API，只回傳重設清單
async function chatgptResetCredits() {
  const s = await fetch("/api/auth/session", { credentials: "include" });
  if (!s.ok) return { error: "session HTTP " + s.status };
  const token = (await s.json()).accessToken;
  if (!token) return { error: "沒有登入" };
  const r = await fetch("/backend-api/wham/rate-limit-reset-credits", {
    credentials: "include", headers: { Authorization: "Bearer " + token },
  });
  if (!r.ok) return { error: "HTTP " + r.status };
  const d = await r.json();
  return {
    data: {
      available_count: d.available_count,
      credits: (d.credits || []).map((c) => ({
        status: c.status, title: c.title, description: c.description, expires_at: c.expires_at,
        reset_type: c.reset_type, is_supported_by_plan: c.is_supported_by_plan,
      })),
    },
  };
}
// 轉成和用量頁相同格式的文字（本機時間「12/13 06:08」），前後加標記，讓程式只用這一段、不和畫面重複
function formatChatgptResets(d) {
  if (!d || !Array.isArray(d.credits)) return "";
  const ok = d.credits.filter((c) => c.status === "available" && c.is_supported_by_plan !== false);
  const out = ["【ChatGPT 免費重設 API】", "可用 " + (typeof d.available_count === "number" ? d.available_count : ok.length)];
  for (const c of ok) {
    const t = new Date(c.expires_at);
    if (isNaN(t)) continue;
    out.push(String(c.title || "完整重置").slice(0, 30));
    if (/免費|free/i.test(String(c.description || ""))) out.push("免費重設");
    out.push("到期時間：" + (t.getMonth() + 1) + "/" + t.getDate() + " " + pad2(t.getHours()) + ":" + pad2(t.getMinutes()));
  }
  out.push("【/ChatGPT 免費重設 API】");
  return out.join("\n");
}

defineSite("chatgpt", {
  api: { name: "rate-limit-reset-credits", func: chatgptResetCredits, format: formatChatgptResets },
});
