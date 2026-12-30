// AI Usage Dashboard 連接器：在你平常的瀏覽器（沿用登入狀態）中，
// 於背景分頁打開各家用量頁面，取得頁面上看得到的文字，回傳給本機的 AI Usage Dashboard。
// 只和 http://127.0.0.1 通訊，不會把任何資料送到網路上的其他地方。
//
// 檔案分工：
//   background.js      和程式的連線、排程、讀取流程（readSite）
//   lib/common.js      共用小工具
//   lib/rules.js       網站規則（site_rules.json：等待條件、要點的選單；可熱修補）
//   lib/page.js        分頁裡的動作（讀文字、點選單、滑鼠移過去；含不點購買／升級的安全限制）
//   lib/readers.js     直接讀資料：RPC、API、旁聽到的回應；用量 API 的文字區塊格式
//   sites/<網站>.js    各網站專屬的程式碼（API 回應怎麼轉成文字）
importScripts(
  "lib/common.js", "lib/rules.js", "lib/page.js", "lib/readers.js", "sites/_registry.js",
  "sites/claude.js", "sites/chatgpt.js", "sites/grok.js", "sites/gemini.js", "sites/antigravity.js",
  "sites/notebook.js", "sites/flow.js", "sites/higgsfield.js", "sites/copilot.js", "sites/perplexity.js",
  "sites/qwen.js", "sites/kimi.js", "sites/manus.js", "sites/github_copilot.js",
  "sites/muse.js", "sites/muse_code.js", "sites/jimeng.js", "sites/kling.js",
  "sites/dreamina.js", "sites/hailuo.js",
);

// 判斷「畫面不再變化」時忽略時鐘／倒數（34:05:32 這種每秒都在變的數字）
const stableKey = (t) => t.replace(/\d{1,2}\s*:\s*\d{2}(\s*:\s*\d{2})?/g, "#");
const CREDIT_TEXT = /\d[\d,]*\s*(點|points?|credits?|left)|(點數|credits?)\s*[:：]?\s*\d/i;

let running = false;

// ---- 配對（和程式互相確認身分）----
// 程式安裝擴充功能時會在這個資料夾寫一個 pair.json（隨機配對碼）。網頁和其他擴充功能都讀不到它。
// 工作內容要帶用配對碼算出的簽章才接受；常駐連線也要先互相用配對碼回答挑戰。
async function loadPair() {
  try {
    const r = await fetch(chrome.runtime.getURL("pair.json"), { cache: "no-store" });
    if (!r.ok) return "";
    const j = await r.json();
    return j && typeof j.secret === "string" ? j.secret : "";
  } catch (e) {
    return "";
  }
}

async function hmacHex(secret, message) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(message)));
  return Array.from(sig, (b) => b.toString(16).padStart(2, "0")).join("");
}

function sameText(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

function randomHex(n) {
  return Array.from(crypto.getRandomValues(new Uint8Array(n)), (b) => b.toString(16).padStart(2, "0")).join("");
}

// 工作內容的基本檢查：回傳位址必須是本機、網站清單格式正確、帶有正確的配對簽章
async function jobProblem(job) {
  if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(job.base || "") || !Array.isArray(job.sites) ||
      typeof job.token !== "string" || !job.sites.every((s) => s && typeof s.key === "string" && typeof s.url === "string")) {
    return "工作內容不正確";
  }
  const secret = await loadPair();
  if (!secret) return "擴充功能沒有配對碼：請在 AI Usage Dashboard 的「網頁額度」分頁按「⋯ 工具」→「🧩 安裝擴充功能」，再到擴充功能頁按 ⟳ 重新載入";
  if (!sameText(job.sig, await hmacHex(secret, "job|" + job.token + "|" + job.base))) {
    return "配對碼不符，已拒絕這次讀取（請在 AI Usage Dashboard 按「⋯ 工具」→「🧩 安裝擴充功能」，再到擴充功能頁按 ⟳ 重新載入）";
  }
  return "";
}

// 只讀 manifest.json 申請過的網站（程式送來的網址不在裡面就不開）。
// http://127.0.0.1 的權限只是給擴充功能和程式通訊用，不是可以讀的網站：本機網址一律不開
// （測試用的擴充功能複本會把下面這行換成 true，才能讀測試網頁）
const ALLOW_LOCAL_SITES = false;
const HOSTS = (chrome.runtime.getManifest().host_permissions || []).filter((p) =>
  ALLOW_LOCAL_SITES || p.startsWith("https://")).map((p) => {
  const m = /^(https?):\/\/([^/]+)\//.exec(p);
  return m ? { scheme: m[1], host: m[2].toLowerCase() } : null;
}).filter(Boolean);

function urlAllowed(url) {
  let u;
  try { u = new URL(url); } catch (e) { return false; }
  const scheme = u.protocol.replace(":", "");
  const host = u.hostname.toLowerCase();
  return HOSTS.some((h) => h.scheme === scheme &&
    (h.host === host || (h.host.startsWith("*.") && host.endsWith(h.host.slice(1)))));
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || msg.type !== "aiqm-read") return;
  const job = msg.job || {};
  let origin = "";
  try { origin = new URL(sender.url).origin; } catch (e) { /* ignore */ }
  // 只接受「程式自己開的本機頁面」發出、帶正確配對簽章的工作，且回傳位址必須是同一個本機埠
  jobProblem(job).then((problem) => {
    if (!problem && origin !== job.base) problem = "工作內容不正確";
    if (problem) {
      sendResponse({ ok: false, error: problem });
      return;
    }
    if (!startJob(job, sender.tab && sender.tab.id)) {
      sendResponse({ ok: false, busy: true });
      return;
    }
    sendResponse({ ok: true });
    connectApp();  // 順便連上程式，下次按「讀取」就不用再開這個分頁
  });
  return true;  // 非同步回覆
});

// 送回程式：最多等 15 秒（程式卡住或已關閉時不要一直等）。回傳 HTTP 狀態碼（連不上時丟出錯誤）
async function post(job, path, body) {
  const r = await fetch(job.base + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(Object.assign({ token: job.token }, body)),
    signal: AbortSignal.timeout(15000),
  });
  // 403／410：程式已經結束這個工作（逾時、使用者關掉程式後重開）：不用再讀了
  if (r.status === 403 || r.status === 410) cancelJob(job, "程式已經結束這次讀取");
  return r.status;
}

// 同時讀幾個網站（每個網站各自一個背景分頁）
const POOL = 3;
// 一個網站最多讀多久（一般 10–60 秒；含排隊等切到前景的時間。網頁或 API 卡住時不要拖住整次讀取）
const SITE_LIMIT = 300000;

let currentJob = null;

// 取消目前的工作：不再開新的網站，並關掉已經開的分頁（正在讀的步驟會因為分頁關掉而很快結束）
function cancelJob(job, why) {
  if (!job || job.cancelled) return;
  job.cancelled = why || "已取消";
  if (job.onCancel) job.onCancel();
  for (const id of job.tabs) chrome.tabs.remove(id).catch(() => {});
  job.tabs.clear();
}

// 取消後最多等多久讓還在跑的網站收尾（關分頁、放開前景、卸下 debugger），才接下一次讀取
const CANCEL_DRAIN = 10000;

async function runJob(job, triggerTabId) {
  job.tabs = new Set();
  job.inflight = new Set();  // 還在跑的 readSite（取消後它們仍在背景收尾）
  job.cancelled = "";
  // 取消時：正在等的網站不用等它讀完（分頁已經關了），工作馬上結束
  const whenCancelled = new Promise((resolve) => { job.onCancel = resolve; });
  currentJob = job;
  try {
    await post(job, "/aiqm/hello", { version: chrome.runtime.getManifest().version });
  } catch (e) {
    return;
  }
  if (job.cancelled) return;
  // 心跳：讀取期間每 10 秒告訴程式「還在讀」，程式就不會誤判逾時
  // 連續 2 次（約 20 秒）連不到程式：程式已經關掉了，停下來、關掉分頁
  let missed = 0;
  const beat = setInterval(() => {
    post(job, "/aiqm/ping", {}).then(() => { missed = 0; }).catch(() => {
      missed += 1;
      if (missed >= 2) cancelJob(job, "連不到程式（可能已經關掉）");
    });
  }, 10000);
  const rules = await rulesForJob(job);
  const queue = [...job.sites];
  const worker = async () => {
    while (queue.length && !job.cancelled) {
      const site = queue.shift();
      let res;
      try {
        const reading = readSite(site, rules, job);
        job.inflight.add(reading);
        reading.catch(() => {}).finally(() => job.inflight.delete(reading));
        res = await Promise.race([withTimeout(reading, SITE_LIMIT, "讀取這個網站"),
                                  whenCancelled.then(() => ({ key: site.key, url: site.url, error: job.cancelled }))]);
      } catch (e) {
        res = { key: site.key, url: site.url, error: String((e && e.message) || e) };
      }
      if (job.cancelled) break;
      try { await post(job, "/aiqm/result", res); } catch (e) { /* 程式可能已關閉 */ }
    }
  };
  try {
    await Promise.all(Array.from({ length: Math.min(POOL, queue.length) }, worker));
  } finally {
    clearInterval(beat);
    if (currentJob === job) currentJob = null;
  }
  if (!job.cancelled) {
    try { await post(job, "/aiqm/done", {}); } catch (e) { /* ignore */ }
  }
  cancelJob(job, "完成");  // 關掉逾時後還沒關的分頁
  if (triggerTabId !== undefined) chrome.tabs.remove(triggerTabId).catch(() => {});
  // 被取消的網站還在背景收尾：等它們放開前景、卸下 debugger，下一次讀取才不會被干擾
  if (job.inflight.size) await Promise.race([Promise.allSettled([...job.inflight]), sleep(CANCEL_DRAIN)]);
}

// ---- 和程式的常駐連線（WebSocket）：按「讀取」時不用再開觸發分頁、不會把 Chrome 拉到前景 ----
// 程式在 127.0.0.1 的固定埠（下面其中一個）等擴充功能連進來；連不上（程式沒開）就安靜地等下次再試。
const APP_PORTS = [47821, 47822, 47823];
let appWs = null;
let connecting = false;

function startJob(job, triggerTabId) {
  if (running) return false;
  running = true;
  runJob(job, triggerTabId).finally(() => {
    running = false;
    if (currentJob === job) currentJob = null;
  });
  return true;
}

function tryAppPort(port) {
  return new Promise((resolve) => {
    let ws;
    try { ws = new WebSocket("ws://127.0.0.1:" + port + "/aiqm/ws"); } catch (e) { resolve(false); return; }
    let beat = null;
    let authed = false;
    const myNonce = randomHex(16);
    // 連上後要在 3 秒內完成互相確認身分，否則放棄這個埠
    const timer = setTimeout(() => { try { ws.close(); } catch (e) { /* ignore */ } resolve(false); }, 3000);
    const version = chrome.runtime.getManifest().version;
    ws.onerror = () => { clearTimeout(timer); resolve(false); };
    ws.onclose = () => {
      clearTimeout(timer);
      if (beat) clearInterval(beat);
      if (appWs === ws) appWs = null;
      resolve(false);
    };
    ws.onmessage = async (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (!msg) return;
      if (msg.type === "challenge" && !authed && typeof msg.nonce === "string") {
        // 程式的挑戰：用配對碼回答，同時出一個挑戰給程式
        const secret = await loadPair();
        const hello = secret
          ? { type: "hello", version, nonce: myNonce, proof: await hmacHex(secret, "ext|" + msg.nonce) }
          : { type: "hello", version, unpaired: true };
        try { ws.send(JSON.stringify(hello)); } catch (e) { /* ignore */ }
        return;
      }
      if (msg.type === "welcome" && !authed) {
        // 程式回答了我們的挑戰：對了才是真的 AI Usage Dashboard（不是占用這個埠的其他程式）
        const secret = await loadPair();
        if (!secret || !sameText(msg.proof, await hmacHex(secret, "app|" + myNonce))) {
          try { ws.close(); } catch (e) { /* ignore */ }
          return;
        }
        authed = true;
        clearTimeout(timer);
        appWs = ws;
        // 每 20 秒送一次訊息：有往來的 WebSocket 會讓擴充功能保持清醒
        beat = setInterval(() => { try { ws.send('{"type":"ping"}'); } catch (e) { /* ignore */ } }, 20000);
        resolve(true);
        return;
      }
      if (authed && msg.type === "cancel") {
        // 程式那邊已經結束這次讀取（逾時或關掉）：停止讀、關掉分頁
        if (currentJob && currentJob.token === msg.token) cancelJob(currentJob, "程式取消了這次讀取");
        return;
      }
      if (!authed || msg.type !== "job") return;
      const job = msg.job || {};
      // 回傳位址必須是同一個本機埠，並帶正確的配對簽章
      if (job.base !== "http://127.0.0.1:" + port || (await jobProblem(job))) return;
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

async function readSite(site, rules, job) {
  const R = (rules.sites && rules.sites[site.key]) || {};  // 這個網站的文字規則（site_rules.json）
  const S = SITES[site.key] || {};                         // 這個網站的程式碼（sites/<網站>.js）
  let loginRe = null;
  try { loginRe = rules.login_url ? new RegExp(rules.login_url, "i") : null; } catch (e) { loginRe = null; }
  if (!urlAllowed(site.url || "")) {
    return { key: site.key, url: site.url, error: "這個網址不在擴充功能可以讀取的網站裡（只能讀 manifest.json 列出的網站）" };
  }
  if (job && job.cancelled) return { key: site.key, url: site.url, error: job.cancelled };
  const tab = await chrome.tabs.create({ url: site.url, active: false });
  if (job && job.cancelled) {  // 分頁開好之前就取消了：cancelJob 關不到它，這裡自己關
    chrome.tabs.remove(tab.id).catch(() => {});
    return { key: site.key, url: site.url, error: job.cancelled };
  }
  if (job) job.tabs.add(tab.id);
  let fgRelease = null;
  try {
    await waitLoaded(tab.id, 45000);
    if (job && job.cancelled) return { key: site.key, url: site.url, error: job.cancelled };
    const preLog = [];
    if (S.usage) {
      // 網站自己的用量 API（sites/<網站>.js 的 usage）：在網頁裡呼叫、沿用登入，
      // 讀到就不用等畫面、不用點選單；讀不到（沒登入、網站改版）才照原本的方式讀畫面
      await sleep(1500);
      const r = await apiRead(tab.id, S.usage);
      if (r.text) {
        // 有些資料 API 沒有（例如 Claude Duet 的金額、「照目前的速度…」提醒）：再等一下畫面，讀到就一起送回
        let pageText = "";
        let pageLog = "";
        if (S.usage.page) {
          const wantRe = new RegExp(S.usage.page.want, "i");
          const doneRe = S.usage.page.done ? new RegExp(S.usage.page.done, "i") : null;
          let complete = false;
          // 設定視窗常常一段一段畫出來（節日活動時上面多一個橫幅，下半部更晚出現）：
          // 看到開頭之後繼續等到下半部也出現、而且文字不再變，才算讀完
          const waitPage = async (ms) => {
            const end = Date.now() + ms;
            let prev = "", stable = 0;
            while (Date.now() < end && !(job && job.cancelled)) {
              let p = null;
              try { p = await grab(tab.id); } catch (e) { p = null; }
              const t = (p && p.text) || "";
              if (wantRe.test(t)) {
                stable = t === prev ? stable + 1 : 0;
                prev = pageText = t;
                complete = !doneRe || doneRe.test(t);
                // 下半部也有了、連續兩次一樣；或是沒有下半部的帳號（沒有 Duet、沒有重設券），連續 4 次都沒再變
                if ((complete && stable >= 1) || stable >= 3) { complete = true; return true; }
              }
              await sleep(1000);
            }
            return !!pageText;
          };
          let how = "";
          let seen = await waitPage(S.usage.page.ms || 8000);
          let alt = "";
          try {
            if (S.usage.page.alt_url) alt = new URL(S.usage.page.alt_url, (await chrome.tabs.get(tab.id)).url || site.url).href;
          } catch (e) { alt = ""; }
          if (!seen && alt && urlAllowed(alt) && !(job && job.cancelled)) {
            // 2) 在背景改開設定頁的網址（同一個網站、沿用登入，不切換分頁）
            try {
              await chrome.tabs.update(tab.id, { url: alt });
              await waitLoaded(tab.id, 30000);
              await sleep(1500);
              how = "改開設定頁網址後";
              seen = await waitPage(10000);
            } catch (e) {
              how = "改開設定頁網址失敗（" + String((e && e.message) || e).slice(0, 40) + "）";
            }
          }
          // 3) 還是完全沒看到才切到前景（讀到一部分就用讀到的，不打擾使用者）
          if (!seen && !(job && job.cancelled)) {
            // 背景分頁的畫面會被瀏覽器暫停繪製：把分頁短暫切到前景再等，讀完切回原本的分頁
            const release = await acquireExclusive();
            let back = null;
            try {
              if (!(job && job.cancelled)) {
                const [prev] = await chrome.tabs.query({ active: true, windowId: tab.windowId });
                if (prev && prev.id !== tab.id) back = prev.id;
                await chrome.tabs.update(tab.id, { active: true });
                how = (how ? how + "、" : "") + "切到前景後";
                await waitPage(7000);
              }
            } catch (e) {
              how = "切到前景失敗（" + String((e && e.message) || e).slice(0, 40) + "）";
            } finally {
              if (back !== null) { try { await chrome.tabs.update(back, { active: true }); } catch (e) { /* 已關閉 */ } }
              release();
            }
          }
          // 展開「本週」看依產品分開的用量（Claude Code／對話／Cowork）：只點展開，已經展開就不點（點了會收起來）
          let expandLog = "";
          const ex = S.usage.page.expand;
          if (ex && pageText && !(job && job.cancelled) && !new RegExp(ex.skip, "i").test(pageText)) {
            let r = "";
            try {
              const rs = await chrome.scripting.executeScript({ target: { tabId: tab.id }, args: [ex.text, NEVER_CLICK], func: expandInPage });
              r = String((rs[0] && rs[0].result) || "MISS:");
            } catch (e) { r = "MISS:" + String((e && e.message) || e).slice(0, 40); }
            if (r.startsWith("OK")) {
              let got = false;
              for (let k = 0; k < 4 && !got; k++) {
                await sleep(800);
                let p = null;
                try { p = await grab(tab.id); } catch (e) { p = null; }
                if (p && new RegExp(ex.skip, "i").test(p.text || "")) { pageText = p.text; got = true; }
              }
              expandLog = got ? "；展開了本週明細" : "；本週點了但沒看到明細［" + r.slice(3, 40) + "］";
            } else if (r !== "OPEN") {
              expandLog = "；本週明細沒有展開（" + r.replace(/^MISS:/, "").slice(0, 40) + "）";
            }
          }
          pageLog = !pageText ? "；" + how + "設定頁文字沒有出現（只顯示 API 的資料）"
            : complete ? "；" + how + "另外讀到設定頁文字"
            : "；" + how + "設定頁只讀到上半部（下面的 Duet 金額、免費重設可能沒有）";
          pageLog += expandLog;
        }
        let info = {};
        try { info = await chrome.tabs.get(tab.id); } catch (e) { /* 分頁已關閉 */ }
        return {
          key: site.key, url: site.url, final_url: info.url || site.url, title: info.title || "",
          text: r.text, extra_text: pageText.slice(0, 50000),
          click_log: "v" + chrome.runtime.getManifest().version + " 用用量 API 直接讀到 " + S.usage.name + pageLog,
          rules_version: rules.version, rules_problem: rules._problem || "",
        };
      }
      preLog.push(S.usage.name + " API 讀取失敗（" + String(r.error).slice(0, 80) + "），改讀畫面");
    }
    await sleep(3000); // 讓網頁前端把數字畫出來
    // 網頁常常一段一段載入（例如 Claude 先出現目前工作階段，每週上限和用量分配稍後才出現），
    // 所以要等到「有數字」而且文字連續幾次都沒有再變，才算顯示完成；最多再等 30 秒。
    let page = null;
    let lastErr = "";
    const mustRe = R.must ? new RegExp(R.must, "im") : null;
    const loadLog = preLog;
    let backTo = null;
    let captured = false;
    // 背景分頁的畫面會被瀏覽器暫停繪製，有些網站（Antigravity）要切到前景看過才會畫出來：
    // 第 1 次在背景等 10 秒；還是只有外框就把分頁切到前景再等；最後才在前景重新載入一次。讀完切回原本的分頁
    // Claude、Grok：第 2 次先在背景重新載入（第二次通常很快），第 3 次才切到前景
    let curUrl = site.url;
    const satisfied = (p) => !!p && (mustRe.test(p.text) || (!R.strict && p.text.length > 400) ||
      (!!loginRe && loginRe.test(curUrl)));
    const plan = !mustRe ? ["bg"] : R.bg_reload_first ? ["bg", "bg-reload", "fg"] : ["bg", "fg", "fg-reload"];
    const WAIT = { bg: 12000, "bg-reload": 20000, fg: 15000, "fg-reload": 30000 };
    for (let attempt = 0; attempt < plan.length; attempt++) {
    if (job && job.cancelled) break;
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
      if (job && job.cancelled) break;  // 排隊等前景的時候被取消：不要再把分頁拉到前景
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
    const end = Date.now() + (mustRe ? (step === "bg" && !R.strict ? 10000 : WAIT[step]) : 30000);
    const expectUntil = Date.now() + 12000;
    while (Date.now() < end && !(job && job.cancelled)) {
      try {
        page = await grab(tab.id, !!mustRe);
        lastErr = "";
        try { curUrl = (await chrome.tabs.get(tab.id)).url || curUrl; } catch (e) { /* 分頁已關閉 */ }
        if (S.capture) {
          // 網頁自己呼叫的用量 API 已經回來了：直接用它，不用等畫面
          const capText = await readCaptured(tab.id, S.capture);
          if (capText) {
            if (!captured) loadLog.push("旁聽到 " + S.capture.name + " 的回應");
            captured = true;
            page = { ...page, text: capText + "\n" + page.text };
          }
        }
      } catch (e) {
        page = null;
        lastErr = String((e && e.message) || e);
      }
      let ready = page && (/\d\s*%/.test(page.text) || R.menu || !!R.click_steps);
      // 有些區塊比用量條晚出現（例如 Claude 的「上限重設」）：還沒看到就多等一下（最多約 12 秒）
      if (ready && R.expect && !new RegExp(R.expect, "i").test(page.text) &&
          Date.now() < expectUntil) ready = false;
      // 必要的文字還沒出現：不算讀完，繼續等（不管文字有沒有變）
      // （頁面已經有很多文字只是沒有關鍵字，例如登入頁：照一般規則處理，不硬等）
      const missing = mustRe && !satisfied(page);
      if (page && R.done && new RegExp(R.done, "i").test(page.text)) break;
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
    const rpc = S.rpc;
    if (page && rpc) {
      const r = await rpcRead(tab.id, rpc);
      if (r.text) {
        page = { ...page, text: r.text + "\n" + page.text };
        clickLog.push("用 RPC 直接讀到用量");
      } else {
        clickLog.push("RPC 讀取失敗（" + String(r.error).slice(0, 80) + "），改用" + (R.menu ? "點開選單" : "點選"));
      }
    }
    const api = S.api;
    if (page && api) {
      const r = await apiRead(tab.id, api);
      if (r.text) {
        page = { ...page, text: r.text + "\n" + page.text };
        clickLog.push("用 API 讀到 " + api.name);
      } else {
        clickLog.push(api.name + " API 讀取失敗（" + String(r.error).slice(0, 80) + "），改讀畫面");
      }
    }
    const doneRe = new RegExp(R.click_done || "\\d\\s*%", "i");
    if (job && job.cancelled) return { key: site.key, url: site.url, error: job.cancelled };
    if (page && R.click_steps && !doneRe.test(page.text)) {
      let ok = true;
      const steps = R.click_steps;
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
            const err = await trustedClick(tab.id, r.x, r.y, step);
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
    if (page && R.menu && !CREDIT_TEXT.test(page.text)) {
      if (await openAccountMenu(tab.id)) {
        await sleep(2500);
        try {
          const again = await grab(tab.id);
          if (again) page = { ...again, text: again.text + "\n" + page.text };
        } catch (e) { /* 保留原本讀到的 */ }
      }
    }
    let extra = "";
    const hover = R.hover;
    if (page && hover) {
      const waitRe = new RegExp(hover.wait, "i");
      for (let i = 0; i < 3 && !extra; i++) {
        if (job && job.cancelled) break;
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
    // 主畫面讀完後，再點一個分頁補讀（例如 Qwen「用量」頁的「影片積分」分頁）：只點分頁，不點其他按鈕
    const extraTab = R.tab;
    if (page && extraTab && !(job && job.cancelled)) {
      try {
        const hit = await clickStep(tab.id, { text: extraTab.text });
        if (hit.ok) {
          clickLog.push("點「" + hit.desc.slice(0, 20) + "」分頁補讀");
          const waitRe = new RegExp(extraTab.wait, "i");
          let last = null;
          const waitFor = async (ms) => {
            const until = Date.now() + ms;
            while (Date.now() < until && !(job && job.cancelled)) {
              await sleep(800);
              let again = null;
              try { again = await grab(tab.id); } catch (e) { again = null; }
              if (again) last = again;
              if (again && waitRe.test(again.text)) return true;
            }
            return false;
          };
          // 1) 背景分頁等 4 秒；2) 沒換內容：改用真實點擊再等 5 秒；
          // 3) 還是沒有：背景分頁的畫面被瀏覽器暫停了，把分頁短暫切到前景再等 6 秒，讀完切回原本的分頁
          let got = await waitFor(4000);
          if (!got && hit.hasXY && !(job && job.cancelled)) {
            const err = await trustedClick(tab.id, hit.x, hit.y, { text: extraTab.text });
            clickLog.push(err ? "真實點擊分頁：" + err : "分頁沒換內容，改用真實點擊");
            got = await waitFor(5000);
          }
          if (!got && !(job && job.cancelled)) {
            const release = await acquireExclusive();
            let back = null;
            try {
              if (!(job && job.cancelled)) {
                const [prev] = await chrome.tabs.query({ active: true, windowId: tab.windowId });
                if (prev && prev.id !== tab.id) back = prev.id;
                await chrome.tabs.update(tab.id, { active: true });
                clickLog.push("把分頁切到前景再等");
                got = await waitFor(6000);
                if (!got) {
                  const again = await clickStep(tab.id, { text: extraTab.text });
                  if (again.ok) got = await waitFor(5000);
                }
              }
            } catch (e) {
              clickLog.push("切到前景失敗：" + String((e && e.message) || e).slice(0, 60));
            } finally {
              if (back !== null) { try { await chrome.tabs.update(back, { active: true }); } catch (e) { /* 已關閉 */ } }
              release();
            }
          }
          // 沒等到預期的字也把最後看到的畫面帶回去：讓程式自己試著解析，也方便對照真實網頁
          if (last) extra += (extra ? "\n" : "") + last.text;
          // 沒讀到時只記下含「積分／credit」的幾行（不記整頁，避免把帳號名稱之類寫進紀錄）
          const hint = String((last && last.text) || "").split("\n").filter((x) => /積分|积分|credit/i.test(x))
            .map((x) => x.trim()).join("｜").slice(0, 80);
          clickLog.push(got ? "分頁內容讀到了" : "分頁點了但沒看到預期內容［" + hint + "］");
        } else {
          clickLog.push("找不到要補讀的分頁：" + String(hit.desc || "").slice(0, 60));
        }
      } catch (e) { clickLog.push("補讀分頁失敗：" + String((e && e.message) || e).slice(0, 60)); }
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
      rules_version: rules.version, rules_problem: rules._problem || "",
    };
  } finally {
    if (fgRelease) fgRelease();
    if (job) job.tabs.delete(tab.id);
    chrome.tabs.remove(tab.id).catch(() => {});
  }
}
