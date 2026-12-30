// Claude：先用 claude.ai 網頁自己的用量 API（/api/organizations/{組織}/usage）；讀不到才讀設定視窗（設定 → 使用量）的畫面文字。
// API 的網址和欄位參考 CodexBar（github.com/steipete/CodexBar，MIT 授權）的 ClaudeWebAPIFetcher。
// 這個檔案只放「程式碼」的部分（API 回應怎麼轉成文字）；等待條件、要點的按鈕等文字規則在 site_rules.json，
// 網站改版時可以只更新規則檔（不用改程式）。

// 在 claude.ai 網頁裡執行（沿用登入）：只回傳用量數字、重設時間和方案，不回傳組織名稱、帳號等個人資料
async function claudeUsage() {
  const get = async (path) => {
    const r = await fetch(path, { credentials: "include", headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  };
  try {
    const orgs = await get("/api/organizations");
    if (!Array.isArray(orgs) || !orgs.length) return { error: "沒有組織資料（可能沒登入）" };
    const caps = (o) => (Array.isArray(o.capabilities) ? o.capabilities.map(String) : []);
    // 有聊天功能的組織（訂閱帳號）優先；只有 API 的組織（Console）放最後
    const org = orgs.find((o) => caps(o).includes("chat")) ||
      orgs.find((o) => !(caps(o).length === 1 && caps(o)[0] === "api")) || orgs[0];
    if (!org || !org.uuid) return { error: "找不到組織" };
    const u = await get("/api/organizations/" + encodeURIComponent(org.uuid) + "/usage");
    const windows = {};
    for (const [k, v] of Object.entries(u || {})) {
      if (v && typeof v === "object" && !Array.isArray(v) && typeof v.utilization === "number") {
        windows[k] = { utilization: v.utilization, resets_at: v.resets_at || "" };
      }
    }
    const limits = Array.isArray(u && u.limits) ? u.limits.map((x) => ({
      percent: x && x.percent, resets_at: (x && x.resets_at) || "",
      model: x && x.scope && x.scope.model && x.scope.model.display_name,
    })) : [];
    const ex = u && u.extra_usage;
    const extra = ex && typeof ex === "object" ? {
      is_enabled: ex.is_enabled, used_credits: ex.used_credits,
      monthly_limit: ex.monthly_limit !== undefined ? ex.monthly_limit : ex.monthly_credit_limit, currency: ex.currency,
    } : null;
    return { data: { caps: caps(org), tier: String(org.rate_limit_tier || ""), windows, limits, extra } };
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

const CLAUDE_WINDOW_NAMES = {
  five_hour: "5 小時工作階段",
  seven_day: "每週（所有模型）",
  seven_day_sonnet: "每週（Sonnet）",
  seven_day_opus: "每週（Opus）",
  seven_day_oauth_apps: "每週（外部應用程式）",
  seven_day_cowork: "每週（Cowork）",
  seven_day_routines: "每週（Routines）",
  seven_day_claude_routines: "每週（Routines）",
  // 內部代號：設定頁「由我們為您負擔的使用量」的 Claude Duet 額度（API 只給百分比；金額和重設時間從設定頁的文字補上）
  maple_sundial: "Claude Duet 額度",
};

function claudePlan(d) {
  const tier = String(d.tier || "").toLowerCase();
  const caps = d.caps || [];
  const m = /max_(\d+)x/.exec(tier);
  if (m) return "Claude Max " + m[1] + "x";
  if (tier.includes("max") || caps.includes("claude_max")) return "Claude Max";
  if (tier.includes("pro") || caps.includes("claude_pro")) return "Claude Pro";
  if (tier.includes("team")) return "Claude Team";
  if (tier.includes("enterprise")) return "Claude Enterprise";
  return "";
}

function formatClaudeUsage(d) {
  if (!d || !d.windows) return "";
  const rows = [];
  const seen = new Set();
  const order = Object.keys(CLAUDE_WINDOW_NAMES);
  const rank = (k) => (order.indexOf(k) < 0 ? 99 : order.indexOf(k));
  const unknown = [];
  for (const k of Object.keys(d.windows).sort((a, b) => rank(a) - rank(b))) {
    const w = d.windows[k];
    // 不認得的代號（Claude 新增的限制）：卡片上寫「其他限制」，代號列在區塊後面，按「⋯ 詳細」看得到
    let name = CLAUDE_WINDOW_NAMES[k];
    if (!name) {
      unknown.push(k);
      name = "其他限制" + (unknown.length > 1 ? " " + unknown.length : "");
    }
    if (seen.has(name)) continue;
    seen.add(name);
    rows.push(["百分比", name, w.utilization, isoTime(w.resets_at)]);
  }
  for (const x of d.limits || []) {
    if (typeof x.percent !== "number" || !x.model) continue;
    const name = "每週（" + x.model + "）";
    if (seen.has(name)) continue;
    seen.add(name);
    rows.push(["百分比", name, x.percent, isoTime(x.resets_at)]);
  }
  const ex = d.extra;
  if (ex && ex.is_enabled !== false && typeof ex.monthly_limit === "number" && ex.monthly_limit > 0 &&
      typeof ex.used_credits === "number") {
    // 額外用量的金額單位是「分」（CodexBar 也是除以 100）
    rows.push(["金額", "額外用量", ex.used_credits / 100, ex.monthly_limit / 100, ex.currency || "USD", ""]);
  }
  const block = apiBlock(claudePlan(d), rows);
  return block && unknown.length ? block + "\n不認得的用量代號（顯示為「其他限制」）：" + unknown.join("、") : block;
}

defineSite("claude", {
  usage: {
    name: "Claude 用量 API", func: claudeUsage, format: formatClaudeUsage,
    // API 讀到之後，再等設定視窗畫出「使用量」：讀 Claude Duet 的金額與重設時間、「照目前的速度…」提醒、完整重設
    // want：設定視窗開始畫了；done：下半部（由我們為您負擔的使用量、上限重設次數）也畫出來了
    page: { want: "目前工作階段|本週|由我們為您負擔|Current session|This week|covered by",
            done: "由我們為您負擔|上限重設|完整重設|covered by|full reset|limit resets?", ms: 10000,
            // 設定視窗沒有自己打開（網址的 #settings/usage 失效）：改開設定頁的網址
            alt_url: "/settings/usage",  // 同一個網站底下的路徑
            // 「本週」旁的 ⌄：展開後才看得到依產品分開的用量；skip：頁面上已經有細項（已展開）就不點
            expand: { text: "^(本週|本周|This week)$",
                      skip: "(^|\\n)(本週|本周|This week)\\n(?:[^\\n]*\\n){0,5}?\\d+(?:\\.\\d+)?\\s*%\\n[^\\n%]{1,24}\\n\\d+(?:\\.\\d+)?\\s*%" } },
  },
});
