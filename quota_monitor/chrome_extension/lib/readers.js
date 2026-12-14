// 不靠畫面、直接讀資料的三種方式（各網站要用哪一種、怎麼轉成文字，寫在 sites/<網站>.js）：
// - rpcRead：呼叫網頁自己用的 Google batchexecute RPC
// - apiRead：呼叫網站自己的 JSON API
// - readCaptured：讀 capture.js 旁聽到的 API 回應
// 都在網頁裡（同一個網域、沿用登入）執行，token 每次從網頁即時讀取，不會存下來或送到別處。

async function rpcRead(tabId, rpc) {
  let rs;
  try {
    rs = await withTimeout(chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      world: "MAIN",
      args: [rpc.rpcid, rpc.freq, rpc.path],
      func: async (rpcid, freq, fallbackPath) => {
        const w = window.WIZ_global_data;
        if (!w || !w.SNlM0e) return { error: "這一層沒有 WIZ_global_data" };
        // 沿用網頁自己呼叫 batchexecute 的路徑和參數（bl、hl…），找不到才用預設路徑
        let path = fallbackPath;
        const q = new URLSearchParams();
        for (const e of performance.getEntriesByType("resource")) {
          const m = /^https?:\/\/[^/]+(\/[^?]*\/data\/batchexecute)\?(.*)$/.exec(e.name);
          if (!m) continue;
          path = m[1];
          for (const [k, v] of new URLSearchParams(m[2])) {
            if (["bl", "hl", "source-path"].includes(k)) q.set(k, v);
          }
          break;
        }
        q.set("rpcids", rpcid);
        if (!q.has("source-path")) q.set("source-path", location.pathname || "/");
        if (!q.has("bl") && w.cfb2h) q.set("bl", w.cfb2h);
        if (!q.has("hl")) q.set("hl", document.documentElement.lang || "zh-TW");
        if (w.FdrFJe) q.set("f.sid", w.FdrFJe);
        q.set("_reqid", String(100000 + Math.floor(Math.random() * 900000)));
        q.set("rt", "c");
        const body = new URLSearchParams();
        body.set("f.req", JSON.stringify([[[rpcid, freq, null, "generic"]]]));
        body.set("at", w.SNlM0e);
        const resp = await fetch(path + "?" + q.toString(), {
          method: "POST", credentials: "include",
          headers: { "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8", "X-Same-Domain": "1" },
          body: body.toString(),
        });
        if (!resp.ok) return { error: "HTTP " + resp.status };
        const text = await resp.text();
        for (const line of text.split("\n")) {
          if (!line.startsWith("[")) continue;
          let arr;
          try { arr = JSON.parse(line); } catch (e) { continue; }
          for (const it of arr) {
            if (Array.isArray(it) && it[0] === "wrb.fr" && it[1] === rpcid) {
              if (typeof it[2] !== "string") return { error: "回應沒有資料" };
              return { data: JSON.parse(it[2]) };
            }
          }
        }
        return { error: "回應格式看不懂" };
      },
    }), 25000, "RPC ");
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
  const results = rs.map((r) => r.result || {});
  const hit = results.find((r) => r.data !== undefined);
  if (!hit) return { error: (results.find((r) => r.error && !/WIZ_global_data/.test(r.error)) || results[0] || {}).error || "沒有結果" };
  const text = rpc.format(hit.data);
  return text ? { text } : { error: "回應裡沒有用量" };
}

async function apiRead(tabId, api) {
  let rs;
  try {
    rs = await withTimeout(chrome.scripting.executeScript({ target: { tabId }, world: "MAIN", func: api.func }),
      25000, (api.name || "用量") + " API ");
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
  const r = (rs[0] && rs[0].result) || { error: "沒有結果" };
  if (r.data === undefined) return { error: r.error || "沒有結果" };
  const text = api.format(r.data);
  return text ? { text } : { error: "回應格式看不懂" };
}

// 旁聽到的用量 API 回應（capture.js 記在網頁裡）：cap = { name: API 名稱, plan: 方案 API 名稱, format: 轉成頁面文字 }
async function readCaptured(tabId, cap) {
  try {
    const rs = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      world: "MAIN",
      args: [cap.name, cap.plan || ""],
      func: (name, planName) => {
        const caps = window.__aiudCaps || {};
        return { text: caps[name] ? caps[name].text : "", plan: planName && caps[planName] ? caps[planName].text : "" };
      },
    });
    for (const r of rs) {
      const t = r.result && r.result.text ? cap.format(r.result.text) : "";
      if (!t) continue;
      // 方案名稱（例如 Google AI Pro）在帳戶設定的回應裡
      const plan = rs.map((x) => (x.result && x.result.plan) || "").join(" ")
        .match(/Google AI (?:Ultra|Pro|Plus)(?: for Business)?|AI (?:Ultra|Pro|Plus)/);
      return (plan ? "Your plan: " + (plan[0].startsWith("Google") ? plan[0] : "Google " + plan[0]) + "\n" : "") + t;
    }
  } catch (e) { /* 分頁還沒準備好 */ }
  return "";
}

// 用量 API（sites/<網站>.js 的 usage）讀到的資料，整理成固定格式的文字區塊，交給程式的 web_reader.parse_api_block 解析。
// 一行一筆，欄位用「｜」分開；時間用 ISO 格式（含時區），程式會轉成本機時間：
//   百分比｜名稱｜已使用 %｜重設時間
//   金額｜名稱｜已使用｜上限｜幣別｜重設時間
//   數量｜名稱｜已使用｜上限（可空白）｜單位｜重設時間
//   餘額｜名稱｜數值｜單位
// plan：方案名稱（例如「Claude Max 5x」），單獨一行，讓程式照一般規則偵測方案。
const API_BLOCK_BEGIN = "【用量 API】";
const API_BLOCK_END = "【/用量 API】";
function apiBlock(plan, rows) {
  // 只去掉半形空白：名稱開頭的全形空白（「　└ Auto 模型」的縮排）要留著
  const clean = (v) => (v === undefined || v === null ? "" : String(v).replace(/[｜\n\r]/g, " ").replace(/^[ \t]+|[ \t]+$/g, ""));
  const lines = rows.filter((r) => Array.isArray(r) && r.length >= 3).map((r) => r.map(clean).join("｜"));
  if (!lines.length) return "";
  return [API_BLOCK_BEGIN, ...(plan ? [clean(plan)] : []), ...lines, API_BLOCK_END].join("\n");
}
// 各種時間格式（ISO 字串、秒、毫秒）→ ISO 字串；看不懂就回傳空字串
function isoTime(v) {
  if (v === undefined || v === null || v === "") return "";
  let t;
  if (typeof v === "number") t = new Date(v > 1e12 ? v : v * 1000);
  else t = new Date(v);
  return isNaN(t) ? "" : t.toISOString();
}
