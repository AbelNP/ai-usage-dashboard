// Meta Muse（muse.ai）：muse.ai 沒有用量 API，設定視窗用 Next.js 的 server action（fetchSubscriptionAction）取得
// 每週額度。做法參考 CodexBar（github.com/steipete/CodexBar，MIT 授權）的 museai 外掛：
// action ID 每次網站更新都會變，所以每次先從網頁已載入的 JS 檔找出目前的 ID，再用它取得額度。
// 找不到或失敗時改讀設定頁（?settings_tab=general）的畫面文字。

// 在 muse.ai 網頁裡執行（沿用登入）：只回傳百分比、重設時間、方案和額外點數，不回傳 email、姓名等個人資料
async function museUsage() {
  const ID_RE = /"([0-9a-f]{40,})",[^"]{0,200}"fetchSubscriptionAction"/;
  const chunkPaths = (text) => [...new Set((String(text).match(/\/_next\/static\/(?:immutable\/)?chunks\/[\w~.\-\/]+?\.js/g) || []))];
  const fetchText = (path) => fetch(path, { credentials: "omit" }).then((r) => (r.ok ? r.text() : "")).catch(() => "");
  const scan = async (paths, limit) => {
    paths = paths.slice(0, limit);
    for (let i = 0; i < paths.length; i += 8) {
      for (const body of await Promise.all(paths.slice(i, i + 8).map(fetchText))) {
        const m = ID_RE.exec(body);
        if (m) return m[1];
      }
    }
    return "";
  };
  try {
    // 1) 目前頁面已載入的 JS（打開設定視窗時，設定相關的 JS 也已載入），瀏覽器多半有快取
    const loaded = [
      ...performance.getEntriesByType("resource").map((e) => e.name),
      ...[...document.scripts].map((s) => s.src),
    ].filter((u) => /\/_next\/static\/.*\.js(\?|$)/.test(u))
      .map((u) => { const x = new URL(u); return x.origin === location.origin ? x.pathname : u; });
    let id = await scan([...new Set(loaded)].reverse(), 120);
    // 2) 照 CodexBar 的方式：從首頁的 JS 找出「預先載入設定」的模組，再到那個模組的 JS 找 ID
    if (!id) {
      const page = await fetch("/", { credentials: "include", headers: { Accept: "text/html" } });
      if (!page.ok) throw new Error("首頁 HTTP " + page.status);
      const paths = chunkPaths(await page.text()).slice(0, 96);
      let text = "";
      for (let i = 0; i < paths.length && !id; i += 8) {
        text += "\n" + (await Promise.all(paths.slice(i, i + 8).map(fetchText))).join("\n");
        const mod = /\.A\((\d+)\)\.then\(\(\{[^}]*Settings/.exec(text);
        const loader = mod && new RegExp("[,{\\[]" + mod[1] + ",\\w+=>\\{\\w+\\.v\\(\\w+=>Promise\\.all\\(\\[([^\\]]*)").exec(text);
        if (!loader) continue;
        id = await scan(chunkPaths(loader[1].replace(/"static\//g, '"/_next/static/')), 32);
        break;
      }
    }
    if (!id) throw new Error("找不到 fetchSubscriptionAction（muse.ai 可能改版了）");
    const r = await fetch("/", {
      method: "POST", credentials: "include",
      headers: { Accept: "text/x-component", "Next-Action": id, "Content-Type": "text/plain;charset=UTF-8" },
      body: JSON.stringify([{ includeAgreement: true }]),
    });
    if (!r.ok) throw new Error("subscription HTTP " + r.status);
    let sub = null;
    for (const line of (await r.text()).split("\n")) {
      const m = /^[0-9a-f]+:(\{.*\})\s*$/.exec(line);
      if (!m) continue;
      try {
        const row = JSON.parse(m[1]);
        if (row && row.success === true) sub = row.subscription;
      } catch (e) { /* 不是 JSON 的列 */ }
    }
    if (!sub || !sub.usage || typeof sub.usage.percentUsed !== "number") throw new Error("回應格式和預期不同");
    return {
      data: {
        pct: sub.usage.percentUsed, resets_at: sub.usage.resetsAt,
        usage_label: String(sub.usageRowValueLabel || ""), tier: String((sub.tier && sub.tier.name) || sub.usageRowLabel || ""),
        topup_balance: sub.topupBalance, topup_total: sub.topupTotal,
        topup_label: String(sub.topupRowLabel || ""), topup_value: String(sub.topupRowValueLabel || ""),
        renews_at: sub.agreement && sub.agreement.currentPeriodEndTime,
      },
    };
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

// 「3% used (2.8B tokens left)」→「2.8B」
function museTokensLeft(label) {
  const m = /\(?([\d.,]+\s*[KMBT]?)\s+tokens? left/i.exec(label || "");
  return m ? m[1].replace(/\s+/g, "") : "";
}

function formatMuseUsage(d) {
  if (!d) return "";
  const rows = [["百分比", "每週額度", Math.min(100, Math.max(0, d.pct)), isoTime(d.resets_at)]];
  const left = museTokensLeft(d.usage_label);
  if (left) rows.push(["餘額", "本週剩餘", left, "tokens"]);
  if (typeof d.topup_balance === "number" && typeof d.topup_total === "number" && d.topup_total > 0) {
    const tokens = museTokensLeft(d.topup_value);
    if (tokens) rows.push(["餘額", "額外 tokens", tokens, "tokens"]);
    else rows.push(["餘額", "額外點數", (d.topup_balance / 1e6).toFixed(2), "美元"]);  // 單位是百萬分之一美元
  }
  const renew = isoTime(d.renews_at);
  if (renew) { const t = new Date(renew); rows.push(["餘額", "方案續訂", (t.getMonth() + 1) + "/" + t.getDate(), ""]); }
  const tier = String(d.tier || "").trim();
  return apiBlock(tier ? (/^muse\b/i.test(tier) ? tier : "Muse " + tier) : "", rows);
}

defineSite("muse", {
  usage: { name: "Muse 訂閱額度", func: museUsage, format: formatMuseUsage },
});
