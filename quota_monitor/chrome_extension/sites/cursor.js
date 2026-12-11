// Cursor：用 cursor.com 網頁自己的用量 API（/api/usage-summary）；讀不到才讀用量頁（Dashboard → Usage）的畫面文字。
// API 的網址和欄位參考 CodexBar（github.com/steipete/CodexBar，MIT 授權）的 CursorStatusProbe。
// 舊的「按次數計算」方案（例如每月 500 次進階模型）另外用 /api/usage 讀次數。

// 在 cursor.com 網頁裡執行（沿用登入）：只回傳用量數字、計費週期和方案，不回傳 email、使用者 ID 等個人資料
async function cursorUsage() {
  const get = async (path) => {
    const r = await fetch(path, { credentials: "include", headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error(path.split("?")[0] + " HTTP " + r.status);
    return r.json();
  };
  try {
    const s = await get("/api/usage-summary");
    const iu = (s && s.individualUsage) || {};
    const pick = (x) => (x && typeof x === "object" ? {
      enabled: x.enabled, used: x.used, limit: x.limit, remaining: x.remaining,
      total_pct: x.totalPercentUsed, auto_pct: x.autoPercentUsed, api_pct: x.apiPercentUsed,
    } : null);
    let requests = null;
    // 舊方案（按次數）：usage-summary 沒有百分比和金額時，改讀「本月用了幾次」
    const plan = pick(iu.plan);
    const hasPlanNumbers = plan && (typeof plan.total_pct === "number" || typeof plan.auto_pct === "number" ||
      typeof plan.api_pct === "number" || (typeof plan.limit === "number" && plan.limit > 0));
    if (!hasPlanNumbers) {
      try {
        const me = await get("/api/auth/me");
        if (me && me.sub) {
          const u = await get("/api/usage?user=" + encodeURIComponent(me.sub));
          const g = u && u["gpt-4"];
          if (g) requests = { used: g.numRequestsTotal ?? g.numRequests, max: g.maxRequestUsage, start: u.startOfMonth || "" };
        }
      } catch (e) { /* 新方案沒有這個 API */ }
    }
    return {
      data: {
        membership: String((s && s.membershipType) || ""), unlimited: !!(s && s.isUnlimited),
        cycle_start: (s && s.billingCycleStart) || "", cycle_end: (s && s.billingCycleEnd) || "",
        plan, on_demand: pick(iu.onDemand), overall: pick(iu.overall),
        team_pool: pick(s && s.teamUsage && s.teamUsage.pooled), requests,
      },
    };
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

const CURSOR_PLANS = { free: "Cursor Hobby", hobby: "Cursor Hobby", free_trial: "Cursor Pro 試用", pro: "Cursor Pro",
  pro_plus: "Cursor Pro+", "pro+": "Cursor Pro+", ultra: "Cursor Ultra", team: "Cursor Teams", business: "Cursor Teams",
  enterprise: "Cursor Enterprise" };

function formatCursorUsage(d) {
  if (!d) return "";
  const rows = [];
  const end = isoTime(d.cycle_end);
  const p = d.plan;
  if (p && typeof p.total_pct === "number") rows.push(["百分比", "方案額度", p.total_pct, end]);
  if (p && typeof p.auto_pct === "number") rows.push(["百分比", "　└ Auto 模型", p.auto_pct, end]);
  if (p && typeof p.api_pct === "number") rows.push(["百分比", "　└ 指定模型", p.api_pct, end]);
  if (p && !rows.length && typeof p.limit === "number" && p.limit > 0 && typeof p.used === "number") {
    rows.push(["金額", "方案額度", p.used / 100, p.limit / 100, "USD", end]);  // 單位是「分」
  }
  for (const [x, name] of [[d.overall, "個人上限"], [d.team_pool, "團隊共用額度"]]) {
    if (!rows.length && x && typeof x.limit === "number" && x.limit > 0 && typeof x.used === "number") {
      rows.push(["金額", name, x.used / 100, x.limit / 100, "USD", end]);
    }
  }
  const od = d.on_demand;
  if (od && od.enabled && typeof od.used === "number") {
    rows.push(["金額", "超額用量", od.used / 100, typeof od.limit === "number" ? od.limit / 100 : "", "USD", end]);
  }
  const r = d.requests;
  if (r && typeof r.used === "number") {
    let reset = "";
    const start = new Date(r.start);
    if (!isNaN(start)) { start.setMonth(start.getMonth() + 1); reset = start.toISOString(); }
    rows.push(["數量", "進階模型要求", r.used, typeof r.max === "number" ? r.max : "", "次", reset]);
  }
  if (!rows.length && d.unlimited) rows.push(["餘額", "方案額度", "不限量", ""]);
  return apiBlock(CURSOR_PLANS[String(d.membership).toLowerCase()] || "", rows);
}

defineSite("cursor", {
  usage: { name: "Cursor 用量 API", func: cursorUsage, format: formatCursorUsage },
});
