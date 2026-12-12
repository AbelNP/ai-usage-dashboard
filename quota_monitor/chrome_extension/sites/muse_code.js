// Muse Code（dev.meta.ai）：用 dev.meta.ai 網頁自己的 API 讀 5 小時和每週額度：
//   /api/portal/teams → /api/portal/teams/{id}/subscription-quota
// 網址和欄位參考 CodexBar（github.com/steipete/CodexBar，MIT 授權）的 muse 外掛（Browser team quota）。
// 讀不到才讀 dev.meta.ai/usage 的畫面文字。

// 在 dev.meta.ai 網頁裡執行（沿用登入）：只回傳用量數字、重設時間和方案，不回傳團隊名稱、ID、email
async function museCodeUsage() {
  const get = async (path) => {
    const r = await fetch(path, { credentials: "include", headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error(path.replace(/\/\d+\//, "/{id}/") + " HTTP " + r.status);
    return r.json();
  };
  try {
    const t = await get("/api/portal/teams");
    const ids = (Array.isArray(t && t.teams) ? t.teams : [])
      .map((x) => x && (typeof x.team_id === "number" ? String(x.team_id) : String(x.team_id || "").trim()))
      .filter((id) => /^\d+$/.test(id)).slice(0, 5);
    if (!ids.length) throw new Error("沒有可讀取的團隊");
    const quotas = [];
    for (const id of ids) {
      try {
        const q = (await get("/api/portal/teams/" + id + "/subscription-quota")).subscription_quota;
        if (!q || typeof q !== "object") continue;
        quotas.push({
          tier: String(q.tier || ""),
          window_used: q.window_weighted_used, window_limit: q.window_weighted_limit,
          window_resets_at: q.window_resets_at, window_secs: q.window_duration_secs,
          weekly_used: q.weekly_weighted_used, weekly_limit: q.weekly_weighted_limit,
          weekly_resets_at: q.weekly_resets_at,
        });
      } catch (e) { /* 這個團隊沒有訂閱 */ }
    }
    if (!quotas.length) throw new Error("沒有 Muse Code 訂閱額度");
    return { data: { quotas, now: Date.now() } };
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

function formatMuseCodeUsage(d) {
  if (!d || !Array.isArray(d.quotas)) return "";
  const num = (v) => {
    const n = typeof v === "string" && /^\d+(\.\d+)?$/.test(v) ? Number(v) : v;
    return typeof n === "number" && isFinite(n) && n >= 0 ? n : null;
  };
  const pct = (u, l) => {
    u = num(u); l = num(l);
    return u === null || l === null || l <= 0 ? null : Math.min(100, Math.round((u / l) * 1000) / 10);
  };
  const now = d.now || Date.now();
  const rows = [];
  let plan = "";
  d.quotas.forEach((q, i) => {
    const prefix = d.quotas.length > 1 ? "團隊 " + (i + 1) + " " : "";
    if (!plan && q.tier) plan = q.tier;
    const secs = num(q.window_secs);
    const hours = secs && secs >= 60 ? Math.round(secs / 360) / 10 : 5;
    let wp = pct(q.window_used, q.window_limit);
    const wr = num(q.window_resets_at);
    // 5 小時視窗閒置（沒有重設時間）或已過重設時間：用量歸零
    const active = wr && wr * 1000 > now;
    if (wp !== null) rows.push(["百分比", prefix + hours + " 小時", active ? wp : 0, active ? isoTime(wr) : ""]);
    const kp = pct(q.weekly_used, q.weekly_limit);
    const kr = num(q.weekly_resets_at);
    if (kp !== null) rows.push(["百分比", prefix + "每週", kr && kr * 1000 > now ? kp : 0, kr && kr * 1000 > now ? isoTime(kr) : ""]);
  });
  if (plan && !/muse\s*code/i.test(plan)) plan = "Muse Code " + plan;
  return apiBlock(plan, rows);
}

defineSite("muse_code", {
  usage: { name: "Muse Code 用量 API", func: museCodeUsage, format: formatMuseCodeUsage },
});
