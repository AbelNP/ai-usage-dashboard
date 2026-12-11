// ChatGPT：先用 chatgpt.com 網頁自己的用量 API（backend-api/wham/usage）＋免費重設 API（wham/rate-limit-reset-credits）；
// 用量 API 讀不到才讀用量頁的畫面文字（免費重設照舊另外用 API 讀）。
// wham/usage 的欄位參考 CodexBar（github.com/steipete/CodexBar，MIT 授權）的 CodexOAuthUsageFetcher。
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

// 在 chatgpt.com 網頁裡執行：用量（5 小時／每週上限、點數餘額、方案）＋免費重設清單；
// 只回傳數字和時間，不回傳帳號 ID、email 等個人資料，token 不會傳出網頁
async function chatgptUsage() {
  try {
    const s = await fetch("/api/auth/session", { credentials: "include" });
    if (!s.ok) return { error: "session HTTP " + s.status };
    const token = (await s.json()).accessToken;
    if (!token) return { error: "沒有登入" };
    const get = async (path) => {
      const r = await fetch(path, { credentials: "include", headers: { Authorization: "Bearer " + token, Accept: "application/json" } });
      if (!r.ok) throw new Error(path.split("/").pop() + " HTTP " + r.status);
      return r.json();
    };
    const u = await get("/backend-api/wham/usage");
    const win = (w) => (w && typeof w === "object" && typeof w.used_percent === "number"
      ? { used_percent: w.used_percent, seconds: w.limit_window_seconds, reset_at: w.reset_at,
          reset_after: w.reset_after_seconds } : null);
    const rl = (x) => (x && typeof x === "object" ? { primary: win(x.primary_window), secondary: win(x.secondary_window) } : null);
    const extra = Array.isArray(u.additional_rate_limits) ? u.additional_rate_limits.map((a) => ({
      name: (a && (a.limit_name || a.metered_feature)) || "", limits: rl(a && a.rate_limit),
    })) : [];
    const c = u.credits;
    let resets = null;
    try {
      const d = await get("/backend-api/wham/rate-limit-reset-credits");
      resets = {
        available_count: d.available_count,
        credits: (d.credits || []).map((x) => ({
          status: x.status, title: x.title, description: x.description, expires_at: x.expires_at,
          reset_type: x.reset_type, is_supported_by_plan: x.is_supported_by_plan,
        })),
      };
    } catch (e) { /* 免費重設讀不到不影響用量 */ }
    return {
      data: {
        plan: String(u.plan_type || ""), limits: rl(u.rate_limit), review: rl(u.code_review_rate_limit), extra,
        credits: c && typeof c === "object" ? { has_credits: !!c.has_credits, unlimited: !!c.unlimited, balance: c.balance } : null,
        resets,
      },
    };
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

// 用量窗口的長度 → 名稱（5 小時、每週…）
function chatgptWindowName(seconds) {
  const s = Number(seconds) || 0;
  if (Math.abs(s - 18000) < 60) return "5 小時";
  if (Math.abs(s - 604800) < 600) return "每週";
  if (Math.abs(s - 86400) < 600) return "每日";
  if (s >= 86400) return Math.round(s / 86400) + " 天";
  if (s >= 3600) return Math.round(s / 3600) + " 小時";
  return "";
}

const CHATGPT_PLANS = { plus: "ChatGPT Plus", pro: "ChatGPT Pro", team: "ChatGPT Team", business: "ChatGPT Business",
  enterprise: "ChatGPT Enterprise", edu: "ChatGPT Edu", education: "ChatGPT Edu", go: "ChatGPT Go" };

function formatChatgptUsage(d) {
  if (!d || !d.limits) return "";
  const rows = [];
  const add = (prefix, limits) => {
    if (!limits) return;
    for (const w of [limits.primary, limits.secondary]) {
      if (!w) continue;
      const span = chatgptWindowName(w.seconds);
      const reset = isoTime(w.reset_at) ||
        (typeof w.reset_after === "number" ? new Date(Date.now() + w.reset_after * 1000).toISOString() : "");
      rows.push(["百分比", (prefix ? prefix + " " : "") + (span ? span + "上限" : "用量上限"), w.used_percent, reset]);
    }
  };
  add("", d.limits);
  for (const x of d.extra || []) add(String(x.name || "其他").slice(0, 30), x.limits);
  add("程式碼審查", d.review);
  const c = d.credits;
  if (c && c.has_credits && !c.unlimited && c.balance !== undefined && c.balance !== null && !isNaN(Number(c.balance))) {
    rows.push(["餘額", "點數餘額", Number(c.balance), "點"]);
  }
  const block = apiBlock(CHATGPT_PLANS[String(d.plan).toLowerCase()] || "", rows);
  if (!block) return "";
  const resets = d.resets ? formatChatgptResets(d.resets) : "";
  return block + (resets ? "\n" + resets : "");
}

defineSite("chatgpt", {
  usage: { name: "ChatGPT 用量 API", func: chatgptUsage, format: formatChatgptUsage },
  api: { name: "rate-limit-reset-credits", func: chatgptResetCredits, format: formatChatgptResets },
});
