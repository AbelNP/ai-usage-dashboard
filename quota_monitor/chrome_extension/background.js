// AI Usage Dashboard 連接器：在你平常的瀏覽器（沿用登入狀態）中，
// 於背景分頁打開各家用量頁面，取得頁面上看得到的文字，回傳給本機的 AI Usage Dashboard。
// 只和 http://127.0.0.1 通訊，不會把任何資料送到網路上的其他地方。

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// 點數只顯示在右上角頭像「帳戶選單」裡的網站：讀不到點數時，自動點開選單再讀一次
const MENU_SITES = ["flow", "higgsfield"];
// 用量藏在選單裡的網站：依序點按鈕打開用量視窗（只點選單項目，不會改設定）。
// label：比對按鈕的 aria-label／title（取畫面右上角那個）；text：比對選單項目的文字（整段相符）
// 頁面完整載入後才會出現的文字：還沒出現就繼續等（Claude 的「上限重設」「使用量額度」比用量條晚載入）
const EXPECT_TEXT = {
  claude: "上限重設|完整重設|使用量額度|limit resets?|full reset|extra usage|usage credits",
  chatgpt: "用量上限重設|完整重置|usage limit reset|full reset",
};
// 一定要看到這些字才算讀到（單頁式網頁很慢，常常先只畫出「Skip to main content」之類的外框）：
// 沒出現就一直等到 30 秒，還是沒有就重新載入分頁再等一次
const MUST_TEXT = {
  antigravity: "limit\\s+remaining|fully refresh|models?\\s*(&|and)\\s*usage|模型與用量|剩餘",
  // Claude、Grok：左邊欄位（對話清單）常常比用量區塊早出現很多，文字很長但沒有用量
  claude: "(工作階段|session|本週|week|已使用|used)[\\s\\S]{0,80}?\\d{1,3}\\s*%",
  grok: "\\d{1,3}\\s*%",
};
// 看到這些字就算讀完，不必等畫面完全不動（Manus 首頁有每秒跳動的倒數計時，畫面永遠不會「不動」）
const DONE_TEXT = {
  manus: "(每日刷新積分|daily (refresh )?credits?)[\\s\\S]{0,40}?\\d",
};
// 判斷「畫面不再變化」時忽略時鐘／倒數（34:05:32 這種每秒都在變的數字）
const stableKey = (t) => t.replace(/\d{1,2}\s*:\s*\d{2}(\s*:\s*\d{2})?/g, "#");
// 這些網站不能用「文字超過 400 字」當作讀完（側邊欄就很長）；只有跳到登入頁才不硬等
const MUST_STRICT = { claude: true, grok: true };
// 讀不到時先在背景重新載入（不打擾你），還是不行才切到前景
const BG_RELOAD_FIRST = { claude: true, grok: true };
const LOGIN_URL_RE = /\/(login|signin|sign-in|sign_in|auth)\b|accounts\.google\.com|i\/flow\/login/i;
// 已經打開用量視窗的判斷（看到這些字才算完成；不能只看「%」，首頁其他地方也可能有百分比）
const CLICK_DONE = {
  notebook: "用量與限制|用量和限制|usage (and|&) limits|目前\\s*AI\\s*用量|每週上限",
};
const CLICK_STEPS = {
  notebook: [
    { label: "設定|設置|settings", icon: "^(settings|⚙|⚙️)$" },
    { text: "^(用量|usage)$" },
  ],
};
// 直接呼叫網頁自己用的 RPC 讀用量（不用點選單；失敗才改用 CLICK_STEPS 點選）。
// 在網頁裡（同一個網域、沿用登入）執行，token 每次從網頁即時讀取，不會存下來或送到別處。
const RPC_READERS = {
  notebook: {
    rpcid: "EylDcb",
    freq: "[[2,null,[1],[1,null,null,null,null,null,null,null,null,null,[1,3]]]]",
    path: "/_/LabsTailwindUi/data/batchexecute",
    format: formatNotebookUsage,
  },
  flow: {
    rpcid: "nzlxg",
    freq: "[]",
    path: "/_/AiSandboxAngularFrontend/data/batchexecute",
    format: formatFlowCredits,
  },
};

// nzlxg 回應：[剩餘點數, …, …, …, null, 點數, [重設秒數, 奈秒]]
// 轉成和帳戶選單一樣的文字（「1,050 點 Google Flow 點數」「重設時間：12月27日 12:47」）
function formatFlowCredits(data) {
  if (!Array.isArray(data) || typeof data[0] !== "number") return "";
  const out = [data[0].toLocaleString("en-US") + " 點 Google Flow 點數"];
  const r = data.find((x) => Array.isArray(x) && typeof x[0] === "number" && x[0] > 1e9);
  if (r) {
    const d = new Date(r[0] * 1000);
    out.push("重設時間：" + (d.getMonth() + 1) + "月" + d.getDate() + "日 " +
      String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"));
  }
  return out.join("\n");
}

function fmtResetTime(sec) {
  const d = new Date(sec * 1000);
  const now = new Date();
  const h = d.getHours();
  const hm = (h < 12 ? "上午" : "下午") + (h % 12 || 12) + ":" + String(d.getMinutes()).padStart(2, "0");
  return d.toDateString() === now.toDateString() ? hm : (d.getMonth() + 1) + "月" + d.getDate() + "日 " + hm;
}

// EylDcb 回應：[1, [[…, 種類(1=目前／2=每週), [重設秒數, 奈秒], 已使用%, 剩餘%], …], …]
// 轉成和用量視窗一樣的文字，交給原本的解析程式
function formatNotebookUsage(data) {
  const rows = Array.isArray(data) && Array.isArray(data[1]) ? data[1] : [];
  const out = [];
  for (const kind of [1, 2]) {
    const r = rows.find((x) => Array.isArray(x) && x[4] === kind && typeof x[6] === "number");
    if (!r) continue;
    out.push(kind === 1 ? "Gemini Notebook 目前 AI 用量" : "每週上限");
    out.push("已使用 " + Math.round(r[6]) + "%");
    if (Array.isArray(r[5]) && typeof r[5][0] === "number") out.push("重設時間為 " + fmtResetTime(r[5][0]));
  }
  return out.length ? "Gemini Notebook AI 用量與限制\n" + out.join("\n") : "";
}

async function rpcRead(tabId, rpc) {
  let rs;
  try {
    rs = await chrome.scripting.executeScript({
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
    });
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
  const results = rs.map((r) => r.result || {});
  const hit = results.find((r) => r.data !== undefined);
  if (!hit) return { error: (results.find((r) => r.error && !/WIZ_global_data/.test(r.error)) || results[0] || {}).error || "沒有結果" };
  const text = rpc.format(hit.data);
  return text ? { text } : { error: "回應裡沒有用量" };
}

// 直接呼叫網站自己的 JSON API（在網頁裡、沿用登入）。token 只在網頁裡即時取用，不回傳、不儲存。
const API_READERS = {
  chatgpt: { name: "rate-limit-reset-credits", func: chatgptResetCredits, format: formatChatgptResets },
};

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

const pad2 = (n) => String(n).padStart(2, "0");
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

async function apiRead(tabId, api) {
  let rs;
  try {
    rs = await chrome.scripting.executeScript({ target: { tabId }, world: "MAIN", func: api.func });
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
  const r = (rs[0] && rs[0].result) || { error: "沒有結果" };
  if (r.data === undefined) return { error: r.error || "沒有結果" };
  const text = api.format(r.data);
  return text ? { text } : { error: "回應格式看不懂" };
}

// 旁聽到的用量 API 回應（capture.js 記在網頁裡）：key → { name: API 名稱, format: 轉成頁面文字 }
const CAPTURES = {
  antigravity: { name: "GetUserQuotaSummary", plan: "GetUserAccountSettings", format: formatAntigravityQuota },
};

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

// 滑鼠停在圖示上才會出現的資訊（例如 Higgsfield 右上角小禮物的 Special offers）：
// 只模擬「滑鼠移到上面」，不會點擊，所以不會領取或開啟任何優惠。
// label：比對按鈕的 aria-label／title；找不到時用頂端列最右邊、沒有文字的小圖示按鈕。wait：出現這段文字才算打開
const HOVER_STEPS = {
  higgsfield: { label: "gift|offer|reward|bonus|present|禮物|禮品|优惠|優惠|福利", wait: "special offers|特別優惠|特别优惠|限時優惠" },
};
const CREDIT_TEXT = /\d[\d,]*\s*(點|points?|credits?|left)|(點數|credits?)\s*[:：]?\s*\d/i;
let running = false;

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "aiqm-read") return;
  const job = msg.job || {};
  let origin = "";
  try { origin = new URL(sender.url).origin; } catch (e) { /* ignore */ }
  // 只接受「程式自己開的本機頁面」發出的工作，且回傳位址必須是同一個本機埠
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(job.base || "") || origin !== job.base ||
      !Array.isArray(job.sites) || typeof job.token !== "string") {
    sendResponse({ ok: false, error: "工作內容不正確" });
    return;
  }
  if (!startJob(job, sender.tab && sender.tab.id)) {
    sendResponse({ ok: false, busy: true });
    return;
  }
  sendResponse({ ok: true });
  connectApp();  // 順便連上程式，下次按「讀取」就不用再開這個分頁
});

async function post(job, path, body) {
  const r = await fetch(job.base + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(Object.assign({ token: job.token }, body)),
  });
  return r.ok;
}

// 同時讀幾個網站（每個網站各自一個背景分頁）
const POOL = 3;

async function runJob(job, triggerTabId) {
  try {
    await post(job, "/aiqm/hello", { version: chrome.runtime.getManifest().version });
  } catch (e) {
    return;
  }
  // 心跳：讀取期間每 10 秒告訴程式「還在讀」，程式就不會誤判逾時
  const beat = setInterval(() => { post(job, "/aiqm/ping", {}).catch(() => {}); }, 10000);
  const queue = [...job.sites];
  const worker = async () => {
    while (queue.length) {
      const site = queue.shift();
      let res;
      try {
        res = await readSite(site);
      } catch (e) {
        res = { key: site.key, url: site.url, error: String((e && e.message) || e) };
      }
      try { await post(job, "/aiqm/result", res); } catch (e) { /* 程式可能已關閉 */ }
    }
  };
  try {
    await Promise.all(Array.from({ length: Math.min(POOL, queue.length) }, worker));
  } finally {
    clearInterval(beat);
  }
  try { await post(job, "/aiqm/done", {}); } catch (e) { /* ignore */ }
  if (triggerTabId !== undefined) chrome.tabs.remove(triggerTabId).catch(() => {});
}

// ---- 和程式的常駐連線（WebSocket）：按「讀取」時不用再開觸發分頁、不會把 Chrome 拉到前景 ----
// 程式在 127.0.0.1 的固定埠（下面其中一個）等擴充功能連進來；連不上（程式沒開）就安靜地等下次再試。
const APP_PORTS = [47821, 47822, 47823];
let appWs = null;
let connecting = false;

function startJob(job, triggerTabId) {
  if (running) return false;
  running = true;
  runJob(job, triggerTabId).finally(() => { running = false; });
  return true;
}

function tryAppPort(port) {
  return new Promise((resolve) => {
    let ws;
    try { ws = new WebSocket("ws://127.0.0.1:" + port + "/aiqm/ws"); } catch (e) { resolve(false); return; }
    let beat = null;
    const timer = setTimeout(() => { try { ws.close(); } catch (e) { /* ignore */ } resolve(false); }, 2000);
    ws.onopen = () => {
      clearTimeout(timer);
      appWs = ws;
      ws.send(JSON.stringify({ type: "hello", version: chrome.runtime.getManifest().version }));
      // 每 20 秒送一次訊息：有往來的 WebSocket 會讓擴充功能保持清醒
      beat = setInterval(() => { try { ws.send('{"type":"ping"}'); } catch (e) { /* ignore */ } }, 20000);
      resolve(true);
    };
    ws.onerror = () => { clearTimeout(timer); resolve(false); };
    ws.onclose = () => {
      if (beat) clearInterval(beat);
      if (appWs === ws) appWs = null;
    };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (!msg || msg.type !== "job") return;
      const job = msg.job || {};
      // 回傳位址必須是同一個本機埠
      if (job.base !== "http://127.0.0.1:" + port || !Array.isArray(job.sites) || typeof job.token !== "string") return;
      const ok = startJob(job, undefined);
      try { ws.send(JSON.stringify({ type: ok ? "accepted" : "busy", token: job.token })); } catch (e) { /* ignore */ }
    };
  });
}

async function connectApp() {
  if (connecting || (appWs && appWs.readyState <= 1)) return;
  connecting = true;
  try {
    for (const port of APP_PORTS) {
      if (await tryAppPort(port)) return;
    }
  } finally {
    connecting = false;
  }
}

chrome.alarms.create("aiqm-connect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "aiqm-connect") connectApp(); });
chrome.runtime.onStartup.addListener(connectApp);
chrome.runtime.onInstalled.addListener(connectApp);
connectApp();

async function waitLoaded(tabId, timeoutMs) {
  const end = Date.now() + timeoutMs;
  await sleep(800);
  while (Date.now() < end) {
    let tab;
    try { tab = await chrome.tabs.get(tabId); } catch (e) { return false; }
    if (tab.status === "complete") return true;
    await sleep(500);
  }
  return false;
}

function grab(tabId, allFrames = false) {
  return chrome.scripting.executeScript({
    target: { tabId, allFrames },
    func: () => {
      let text = document.body ? document.body.innerText : "";
      // 用 Web Component（shadow DOM）畫的介面：innerText 讀不到裡面的字，文字很少時另外把 shadow root 裡的字接上
      if (text.length < 400 && document.body) {
        const parts = [];
        const walk = (root) => {
          for (const el of root.querySelectorAll("*")) {
            if (!el.shadowRoot) continue;
            for (const ch of el.shadowRoot.children) {
              const t = ch.innerText || "";
              if (t.trim()) parts.push(t);
            }
            walk(el.shadowRoot);
          }
        };
        try { walk(document); } catch (e) { /* ignore */ }
        if (parts.length) text = text + "\n" + parts.join("\n");
      }
      return { text, url: location.href, title: document.title };
    },
  }).then((rs) => {
    const top = rs.find((r) => r.frameId === 0) || rs[0];
    if (!allFrames || rs.length < 2) return top.result;
    // 介面放在 iframe 裡的網站：把每一層框架的文字接起來（主頁面在前）
    const texts = [top, ...rs.filter((r) => r !== top)].map((r) => (r.result && r.result.text) || "").filter(Boolean);
    return { ...top.result, text: texts.join("\n") };
  });
}

// 在頁面中找右上角的頭像／帳戶按鈕並點一下（只點按鈕，不會送出任何表單）
function openAccountMenu(tabId) {
  return chrome.scripting.executeScript({
    target: { tabId },
    func: () => {
      const words = /(google\s*帳戶|google account|account|帳戶|账号|帳號|profile|個人資料|個人檔案|avatar|user menu|使用者選單)/i;
      let best = null;
      let bestScore = 0;
      for (const el of document.querySelectorAll("button, [role='button'], a, [aria-haspopup]")) {
        const r = el.getBoundingClientRect();
        if (r.width < 16 || r.height < 16 || r.width > 160 || r.height > 120 || r.top > 220) continue;
        const label = (el.getAttribute("aria-label") || "") + " " + (el.getAttribute("title") || "");
        const img = el.querySelector("img");
        let score = 0;
        if (words.test(label)) score += 2;
        if (img && /googleusercontent|avatar|profile|gravatar/i.test((img.src || "") + " " + (img.alt || ""))) score += 2;
        if (score === 0) continue;
        score += r.left / 100000; // 同分時選最右邊的
        if (score > bestScore) { bestScore = score; best = el; }
      }
      if (!best) return false;
      best.click();
      return true;
    },
  }).then((rs) => rs[0].result).catch(() => false);
}

async function clickStep(tabId, step, dry = false) {
  // 先找主頁面；找不到再到每一層 iframe 裡找（有些網站把介面放在內嵌框架裡）
  // 回傳 { ok, desc, x, y, frameId }；x、y 是按鈕中心點（框架內的畫面座標）
  let miss = "";
  for (const allFrames of [false, true]) {
    let rs = [];
    try {
      rs = await chrome.scripting.executeScript({ target: { tabId, allFrames }, args: [step.label || "", step.text || "", step.icon || "", dry], func: clickInPage });
    } catch (e) { miss = "無法執行：" + ((e && e.message) || e); continue; }
    const hit = rs.find((r) => r.result && !String(r.result).startsWith("MISS:"));
    if (hit) {
      const m = String(hit.result).match(/^(.*)@@(-?[\d.]+),(-?[\d.]+)$/s);
      return { ok: true, desc: m ? m[1] : String(hit.result), x: m ? +m[2] : 0, y: m ? +m[3] : 0, hasXY: !!m };
    }
    miss = rs.map((r) => r.result || "").filter(Boolean).join(" / ") || miss;
  }
  return { ok: false, desc: (miss || "MISS:").replace(/^MISS:/, "") };
}

// 真正的滑鼠點擊：有些網站（例如 Google 的元件）不理會程式產生的點擊，
// 改用 Chrome 偵錯介面送出和真人一樣的點擊。偵錯期間 Chrome 上方會短暫出現提示列，點完立刻結束。
// 同時讀好幾個網站時，「真實點擊（偵錯介面）」和「把分頁切到前景」一次只讓一個分頁做
let exclusiveTail = Promise.resolve();
function acquireExclusive() {
  let release;
  const mine = new Promise((r) => { release = r; });
  const prev = exclusiveTail;
  exclusiveTail = prev.then(() => mine);
  return prev.then(() => release);
}

async function trustedClick(tabId, x, y) {
  const release = await acquireExclusive();
  try {
    return await trustedClickNow(tabId, x, y);
  } finally {
    release();
  }
}

async function trustedClickNow(tabId, x, y) {
  const target = { tabId };
  try {
    await chrome.debugger.attach(target, "1.3");
  } catch (e) {
    return "無法使用真實點擊：" + ((e && e.message) || e);
  }
  try {
    const send = (type, extra = {}) => chrome.debugger.sendCommand(target, "Input.dispatchMouseEvent",
      { type, x, y, button: "left", clickCount: 1, pointerType: "mouse", ...extra });
    await send("mouseMoved", { button: "none", clickCount: 0 });
    await sleep(120);
    await send("mousePressed");
    await sleep(60);
    await send("mouseReleased");
    return "";
  } catch (e) {
    return "真實點擊失敗：" + ((e && e.message) || e);
  } finally {
    try { await chrome.debugger.detach(target); } catch (e) { /* ignore */ }
  }
}

// 在頁面（或 iframe）裡找按鈕並點一下；找到回傳「<標籤> 名稱」，找不到回傳「MISS:…」
function clickInPage(labelSrc, textSrc, iconSrc, dry) {
      const labelRe = labelSrc ? new RegExp(labelSrc, "i") : null;
      const textRe = textSrc ? new RegExp(textSrc, "i") : null;
      const iconRe = iconSrc ? new RegExp(iconSrc, "i") : null;
      const account = /(google\s*帳戶|google account|account|帳戶|账号|帳號|profile|個人資料|avatar)/i;
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        return r.width >= 4 && r.height >= 4 ? r : null;
      };
      // 模擬真的滑鼠點一下（有些選單只聽 pointerdown／mousedown）
      const press = (el) => {
        const r = el.getBoundingClientRect();
        const o = { bubbles: true, cancelable: true, composed: true, view: window, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, button: 0 };
        try { el.dispatchEvent(new PointerEvent("pointerdown", { ...o, pointerType: "mouse", isPrimary: true })); } catch (e) { /* ignore */ }
        el.dispatchEvent(new MouseEvent("mousedown", o));
        try { el.dispatchEvent(new PointerEvent("pointerup", { ...o, pointerType: "mouse", isPrimary: true })); } catch (e) { /* ignore */ }
        el.dispatchEvent(new MouseEvent("mouseup", o));
        el.click();
      };
      // 也搜尋 Shadow DOM 裡面的元素（Google 新版網頁常把按鈕放在 web component 裡）
      const deepAll = (sel) => {
        const out = [];
        const walk = (root) => {
          out.push(...root.querySelectorAll(sel));
          for (const el of root.querySelectorAll("*")) if (el.shadowRoot) walk(el.shadowRoot);
        };
        walk(document);
        return out;
      };
      const textOf = (el) => (el.innerText || el.textContent || "").trim();
      const clickable = "button, [role='button'], [role='menuitem'], [role='menuitemradio'], [role='option'], a, li, [aria-label], [tabindex]";
      let best = null;
      let bestScore = -Infinity;
      if (labelRe) {
        // 1) aria-label／title 含「設定」的按鈕，取右上角那個
        for (const el of deepAll(clickable)) {
          const r = visible(el);
          if (!r || r.top > 250) continue;
          const parts = [el.getAttribute("aria-label") || "", el.getAttribute("title") || "",
                         el.getAttribute("data-tooltip") || "", el.getAttribute("mattooltip") || ""];
          if (!parts.some((x) => x && labelRe.test(x.trim()))) continue;
          const score = r.left - r.top;
          if (score > bestScore) { bestScore = score; best = el; }
        }
        // 2) 找不到時：圖示文字是 settings（Material 圖示）或齒輪符號的小按鈕
        if (!best && iconRe) {
          for (const el of deepAll(clickable)) {
            const r = visible(el);
            if (!r || r.top > 250 || r.width > 80 || r.height > 80) continue;
            const t = textOf(el);
            if (!iconRe.test(t)) continue;
            const score = r.left - r.top;
            if (score > bestScore) { bestScore = score; best = el; }
          }
        }
        // 3) 再找不到：頂端列最右邊、不是頭像的小圖示按鈕
        if (!best && iconRe) {
          for (const el of deepAll("button, [role='button']")) {
            const r = visible(el);
            if (!r || r.top > 160 || r.width > 64 || r.height > 64 || r.left < window.innerWidth * 0.6) continue;
            const label = (el.getAttribute("aria-label") || "") + " " + (el.getAttribute("title") || "");
            if (account.test(label) || el.querySelector("img")) continue;
            const score = r.left;
            if (score > bestScore) { bestScore = score; best = el; }
          }
        }
      } else if (textRe) {
        // 選單項目常常是「圖示文字＋用量」，所以逐行比對，取最小（最內層）的元素
        for (const el of deepAll("*")) {
          if (el.children.length > 6) continue;
          const r = visible(el);
          if (!r) continue;
          const lines = textOf(el).split("\n").map((x) => x.trim()).filter(Boolean);
          if (!lines.length || lines.length > 3 || !lines.some((x) => textRe.test(x))) continue;
          const score = -(r.width * r.height);
          if (score > bestScore) { bestScore = score; best = el; }
        }
        // 點它所在的選單項目（沒有的話就點它本身）
        if (best) best = best.closest("[role='menuitem'], [role='menuitemradio'], [role='option'], button, a, li, [role='button']") || best;
      }
      // 外殼元件（例如 Google 的 <extendable-button>）真正會回應點擊的按鈕藏在它的 Shadow DOM 裡：
      // 往裡面找最內層的按鈕來點，只點一次（點兩次選單會開了又關）
      const innermost = (el) => {
        const r = el.getBoundingClientRect();
        const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
        // 屬於 el 底下（含 Shadow DOM 與一般子元素）的元素才算
        const inside = (t) => {
          for (let n = t; n; n = n.parentNode || n.host) if (n === el) return true;
          return false;
        };
        // 1) 齒輪中心點上最內層的元素（例如圖示 <span>settings</span>）：點它，事件會往上傳到真正的按鈕
        let t = null;
        try {
          const root = el.getRootNode && el.getRootNode().elementFromPoint ? el.getRootNode() : document;
          t = root.elementFromPoint(cx, cy);
          for (let depth = 0; depth < 8 && t && t.shadowRoot; depth++) {
            const inner = t.shadowRoot.elementFromPoint(cx, cy);
            if (!inner || inner === t) break;
            t = inner;
          }
        } catch (e) { t = null; }
        if (t && t !== el && inside(t)) return t;
        // 2) 一般子元素裡的按鈕（<extendable-button><button>…</button></extendable-button>）
        const sel = "button, [role='button'], a[href], [tabindex]";
        const light = el.querySelector(sel);
        if (light) return light;
        // 3) Shadow DOM 裡的按鈕
        let cur = el;
        for (let depth = 0; depth < 6 && cur && cur.shadowRoot; depth++) {
          const inner = cur.shadowRoot.querySelector(sel) || cur.shadowRoot.querySelector("slot") && cur.querySelector(sel);
          if (!inner) break;
          cur = inner;
        }
        return cur;
      };
      if (!best) {
        // 找不到：列出畫面上方實際有哪些按鈕（或選單項目），方便對照真實網頁修正
        const seen = [];
        const pool = labelRe ? deepAll("button, [role='button'], a, [aria-label]") : deepAll("[role='menuitem'], [role='option'], li, button");
        for (const el of pool) {
          const r = visible(el);
          if (!r || (labelRe && r.top > 250)) continue;
          const d = (el.getAttribute("aria-label") || el.getAttribute("title") || textOf(el).split("\n").join(" ")).slice(0, 16);
          if (d && !seen.includes(d)) seen.push(d);
          if (seen.length >= 10) break;
        }
        return "MISS:" + (location.hostname || "") + "［" + seen.join("｜") + "］";
      }
      const target = innermost(best);
      const tr = target.getBoundingClientRect();
      if (!dry) press(target);
      // 換算成整個分頁的座標：在 iframe 裡時加上每一層 iframe 的位置（同網域才算得出來）
      let ox = 0, oy = 0, topOk = true;
      try {
        for (let w = window; w !== w.top; w = w.parent) {
          const fe = w.frameElement;
          if (!fe) { topOk = false; break; }
          const fr = fe.getBoundingClientRect();
          ox += fr.left + fe.clientLeft; oy += fr.top + fe.clientTop;
        }
      } catch (e) { topOk = false; }
      const at = topOk ? "@@" + Math.round(ox + tr.left + tr.width / 2) + "," + Math.round(oy + tr.top + tr.height / 2) : "";
      const desc = best.getAttribute("aria-label") || best.getAttribute("title") || textOf(best).split("\n").join(" ").slice(0, 20);
      const tdesc = target !== best ? " → " + target.tagName.toLowerCase() + (target.textContent ? "「" + target.textContent.trim().slice(0, 12) + "」" : "") : "";
      return "<" + best.tagName.toLowerCase() + tdesc + "> " + desc + at;
}

function hoverStep(tabId, step) {
  return chrome.scripting.executeScript({
    target: { tabId },
    args: [step.label || ""],
    func: (labelSrc) => {
      const labelRe = new RegExp(labelSrc, "i");
      const account = /(account|帳戶|账号|帳號|profile|個人資料|avatar|upgrade|升級|search|搜尋)/i;
      let best = null;
      let bestScore = -Infinity;
      const all = document.querySelectorAll("button, [role='button'], a, [aria-haspopup], [data-state]");
      for (const el of all) {
        const r = el.getBoundingClientRect();
        if (r.width < 12 || r.height < 12 || r.width > 80 || r.height > 80 || r.top > 140) continue;
        const label = [el.getAttribute("aria-label"), el.getAttribute("title"), el.getAttribute("data-tooltip"),
                       el.getAttribute("data-testid"), el.className && String(el.className)].filter(Boolean).join(" ");
        if (labelRe.test(label)) {
          const score = 100000 + r.left;
          if (score > bestScore) { bestScore = score; best = el; }
        }
      }
      if (!best) {
        // 頂端列最右邊、沒有文字、不是頭像的小圖示按鈕
        for (const el of all) {
          const r = el.getBoundingClientRect();
          if (r.width < 12 || r.height < 12 || r.width > 64 || r.height > 64 || r.top > 120) continue;
          if (r.left < window.innerWidth * 0.6) continue;
          if ((el.innerText || "").trim() || el.querySelector("img")) continue;
          const label = (el.getAttribute("aria-label") || "") + " " + (el.getAttribute("title") || "");
          if (account.test(label)) continue;
          if (r.left > bestScore) { bestScore = r.left; best = el; }
        }
      }
      if (!best) return false;
      const r = best.getBoundingClientRect();
      const o = { bubbles: true, cancelable: true, composed: true, view: window, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2 };
      const targets = [best, best.firstElementChild].filter(Boolean);
      for (const t of targets) {
        for (const type of ["pointerover", "pointerenter", "pointermove"]) {
          try { t.dispatchEvent(new PointerEvent(type, { ...o, bubbles: type !== "pointerenter", pointerType: "mouse", isPrimary: true })); } catch (e) { /* ignore */ }
        }
        for (const type of ["mouseover", "mouseenter", "mousemove"]) {
          t.dispatchEvent(new MouseEvent(type, { ...o, bubbles: type !== "mouseenter" }));
        }
      }
      try { best.focus({ preventScroll: true }); } catch (e) { /* 有些選單是用焦點打開 */ }
      return true;
    },
  }).then((rs) => rs[0].result).catch(() => false);
}

async function readSite(site) {
  if (!/^https:\/\//.test(site.url || "") && !/^http:\/\/127\.0\.0\.1[:/]/.test(site.url || "")) {
    return { key: site.key, url: site.url, error: "網址必須以 https:// 開頭" };
  }
  const tab = await chrome.tabs.create({ url: site.url, active: false });
  let fgRelease = null;
  try {
    await waitLoaded(tab.id, 45000);
    await sleep(3000); // 讓網頁前端把數字畫出來
    // 網頁常常一段一段載入（例如 Claude 先出現目前工作階段，每週上限和用量分配稍後才出現），
    // 所以要等到「有數字」而且文字連續幾次都沒有再變，才算顯示完成；最多再等 30 秒。
    let page = null;
    let lastErr = "";
    const mustRe = MUST_TEXT[site.key] ? new RegExp(MUST_TEXT[site.key], "im") : null;
    const loadLog = [];
    let backTo = null;
    let captured = false;
    // 背景分頁的畫面會被瀏覽器暫停繪製，有些網站（Antigravity）要切到前景看過才會畫出來：
    // 第 1 次在背景等 10 秒；還是只有外框就把分頁切到前景再等；最後才在前景重新載入一次。讀完切回原本的分頁
    // Claude、Grok：第 2 次先在背景重新載入（第二次通常很快），第 3 次才切到前景
    let curUrl = site.url;
    const satisfied = (p) => !!p && (mustRe.test(p.text) || (!MUST_STRICT[site.key] && p.text.length > 400) ||
      LOGIN_URL_RE.test(curUrl));
    const plan = !mustRe ? ["bg"] : BG_RELOAD_FIRST[site.key] ? ["bg", "bg-reload", "fg"] : ["bg", "fg", "fg-reload"];
    const WAIT = { bg: 12000, "bg-reload": 20000, fg: 15000, "fg-reload": 30000 };
    for (let attempt = 0; attempt < plan.length; attempt++) {
    const step = plan[attempt];
    if (step === "bg-reload") {
      loadLog.push("背景分頁還沒出現用量（" + (page ? page.text.replace(/\s+/g, " ").slice(0, 40) : "沒有文字") + "…），在背景重新載入");
      try {
        await chrome.tabs.reload(tab.id);
        await waitLoaded(tab.id, 45000);
        await sleep(2000);
      } catch (e) { loadLog.push("重新載入失敗：" + String((e && e.message) || e)); break; }
    } else if (step === "fg") {
      fgRelease = await acquireExclusive();
      loadLog.push("背景分頁只讀到外框（" + (page ? page.text.replace(/\s+/g, " ").slice(0, 60) : "沒有文字") + "）");
      try {
        const [prev] = await chrome.tabs.query({ active: true, windowId: tab.windowId });
        if (prev && prev.id !== tab.id) backTo = prev.id;
        await chrome.tabs.update(tab.id, { active: true });
        await sleep(1500);
      } catch (e) { loadLog.push("切到前景失敗：" + String((e && e.message) || e)); break; }
    } else if (step === "fg-reload") {
      loadLog.push("切到前景仍只有外框，重新載入");
      try {
        await chrome.tabs.update(tab.id, { active: true });
        await chrome.tabs.reload(tab.id);
        await waitLoaded(tab.id, 45000);
        await sleep(3000);
      } catch (e) { loadLog.push("重新載入失敗：" + String((e && e.message) || e)); break; }
    }
    let prevText = null;
    let stable = 0;
    const end = Date.now() + (mustRe ? (step === "bg" && !MUST_STRICT[site.key] ? 10000 : WAIT[step]) : 30000);
    const expectUntil = Date.now() + 12000;
    while (Date.now() < end) {
      try {
        page = await grab(tab.id, !!mustRe);
        lastErr = "";
        try { curUrl = (await chrome.tabs.get(tab.id)).url || curUrl; } catch (e) { /* 分頁已關閉 */ }
        if (CAPTURES[site.key]) {
          // 網頁自己呼叫的用量 API 已經回來了：直接用它，不用等畫面
          const capText = await readCaptured(tab.id, CAPTURES[site.key]);
          if (capText) {
            if (!captured) loadLog.push("旁聽到 " + CAPTURES[site.key].name + " 的回應");
            captured = true;
            page = { ...page, text: capText + "\n" + page.text };
          }
        }
      } catch (e) {
        page = null;
        lastErr = String((e && e.message) || e);
      }
      let ready = page && (/\d\s*%/.test(page.text) || MENU_SITES.includes(site.key) || site.key in CLICK_STEPS);
      // 有些區塊比用量條晚出現（例如 Claude 的「上限重設」）：還沒看到就多等一下（最多約 12 秒）
      if (ready && EXPECT_TEXT[site.key] && !new RegExp(EXPECT_TEXT[site.key], "i").test(page.text) &&
          Date.now() < expectUntil) ready = false;
      // 必要的文字還沒出現：不算讀完，繼續等（不管文字有沒有變）
      // （頁面已經有很多文字只是沒有關鍵字，例如登入頁：照一般規則處理，不硬等）
      const missing = mustRe && !satisfied(page);
      if (page && DONE_TEXT[site.key] && new RegExp(DONE_TEXT[site.key], "i").test(page.text)) break;
      if (page && prevText !== null && stableKey(page.text) === prevText && !missing) {
        stable += 1;
        // 有數字：連續 3 次（約 3 秒）都一樣就讀；沒有數字（免費方案、登入頁）：多等一下，連續 5 次都一樣才放棄
        if (stable >= (ready ? 2 : 4)) break;
      } else {
        stable = 0;
      }
      prevText = page ? stableKey(page.text) : null;
      await sleep(1500);
    }
    if (!mustRe || satisfied(page)) break;
    }
    if (backTo !== null || loadLog.some((x) => x.startsWith("背景分頁"))) {
      const got = mustRe && page && mustRe.test(page.text);
      const how = backTo !== null ? "切到前景後" : "重新載入後";
      loadLog.push(got ? how + "讀到了" : how + "仍沒有用量");
    }
    if (backTo !== null) {
      try { await chrome.tabs.update(backTo, { active: true }); } catch (e) { /* 原本的分頁已關閉 */ }
    }
    if (fgRelease) { fgRelease(); fgRelease = null; }
    const clickLog = loadLog;
    const rpc = RPC_READERS[site.key];
    if (page && rpc) {
      const r = await rpcRead(tab.id, rpc);
      if (r.text) {
        page = { ...page, text: r.text + "\n" + page.text };
        clickLog.push("用 RPC 直接讀到用量");
      } else {
        clickLog.push("RPC 讀取失敗（" + String(r.error).slice(0, 80) + "），改用" + (MENU_SITES.includes(site.key) ? "點開選單" : "點選"));
      }
    }
    const api = API_READERS[site.key];
    if (page && api) {
      const r = await apiRead(tab.id, api);
      if (r.text) {
        page = { ...page, text: r.text + "\n" + page.text };
        clickLog.push("用 API 讀到 " + api.name);
      } else {
        clickLog.push(api.name + " API 讀取失敗（" + String(r.error).slice(0, 80) + "），改讀畫面");
      }
    }
    const doneRe = new RegExp(CLICK_DONE[site.key] || "\\d\\s*%", "i");
    if (page && CLICK_STEPS[site.key] && !doneRe.test(page.text)) {
      let ok = true;
      const steps = CLICK_STEPS[site.key];
      const opened = async (i) => {
        // 這一步點完有沒有效：下一步的按鈕出現了，或（最後一步）用量視窗出現了
        if (i + 1 < steps.length) return (await clickStep(tab.id, steps[i + 1], true)).ok;
        for (let k = 0; k < 3; k++) {
          try {
            const p = await grab(tab.id, true);
            if (p && doneRe.test(p.text)) return true;
          } catch (e) { /* ignore */ }
          await sleep(1000);
        }
        return false;
      };
      for (let i = 0; i < steps.length; i++) {
        const step = steps[i];
        const name = step.label ? "齒輪" : "「" + step.text.replace(/[\^$()]/g, "").split("|")[0] + "」";
        ok = false;
        // 選單可能有開啟動畫，找不到就等一下再試（最多 4 次）
        let r = { ok: false, desc: "" };
        for (let k = 0; k < 4 && !r.ok; k++) {
          r = await clickStep(tab.id, step);
          await sleep(1500);
        }
        if (!r.ok) {
          clickLog.push(name + "：找不到（畫面上有：" + r.desc + "）");
          break;
        }
        let how = "已點 " + r.desc;
        if (!(await opened(i))) {
          if (r.hasXY) {
            const err = await trustedClick(tab.id, r.x, r.y);
            how += err ? "；" + err : "；沒反應，改用真實點擊";
            await sleep(1500);
          } else {
            how += "；沒反應（在其他網域的 iframe 裡，無法改用真實點擊）";
          }
        }
        clickLog.push(name + "：" + how);
        ok = true;
      }
      if (ok) {
        // 等用量視窗出現百分比，最多 12 秒
        const until = Date.now() + 12000;
        while (Date.now() < until) {
          try {
            const again = await grab(tab.id, true);
            if (again) page = again;
          } catch (e) { /* 保留原本讀到的 */ }
          if (page && doneRe.test(page.text) && /\d\s*%/.test(page.text)) break;
          await sleep(1500);
        }
      }
    }
    if (page && MENU_SITES.includes(site.key) && !CREDIT_TEXT.test(page.text)) {
      if (await openAccountMenu(tab.id)) {
        await sleep(2500);
        try {
          const again = await grab(tab.id);
          if (again) page = { ...again, text: again.text + "\n" + page.text };
        } catch (e) { /* 保留原本讀到的 */ }
      }
    }
    let extra = "";
    const hover = HOVER_STEPS[site.key];
    if (page && hover) {
      const waitRe = new RegExp(hover.wait, "i");
      for (let i = 0; i < 3 && !extra; i++) {
        if (!(await hoverStep(tab.id, hover))) break;
        // 有些選單停留一下才出現，最多等 6 秒
        const until = Date.now() + 6000;
        while (Date.now() < until) {
          await sleep(1000);
          try {
            const again = await grab(tab.id);
            if (again && waitRe.test(again.text)) { extra = again.text; break; }
          } catch (e) { break; }
        }
      }
    }
    if (!page) {
      // 通常是被導向到擴充功能不能讀的網域（例如登入頁）
      return { key: site.key, url: site.url, offsite: true, error: lastErr };
    }
    return {
      key: site.key, url: site.url, final_url: page.url, title: page.title,
      text: (page.text || "").slice(0, 200000),
      extra_text: extra.slice(0, 50000),
      click_log: clickLog.length ? "v" + chrome.runtime.getManifest().version + " " + clickLog.join("；") : "",
    };
  } finally {
    if (fgRelease) fgRelease();
    chrome.tabs.remove(tab.id).catch(() => {});
  }
}
