// 在分頁裡的動作：等載入、讀文字、點選單、滑鼠移過去。
// 只點「打開選單」「打開用量視窗」的按鈕；購買、升級、領取、登出這類按鈕一律不點（clickInPage／hoverStep 裡的安全限制）。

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
    args: [NEVER_CLICK],
    func: (neverSrc) => {
      const NEVER = new RegExp(neverSrc, "i");
      const words = /(google\s*帳戶|google account|account|帳戶|账号|帳號|profile|個人資料|個人檔案|avatar|user menu|使用者選單)/i;
      let best = null;
      let bestScore = 0;
      for (const el of document.querySelectorAll("button, [role='button'], a, [aria-haspopup]")) {
        const r = el.getBoundingClientRect();
        if (r.width < 16 || r.height < 16 || r.width > 160 || r.height > 120 || r.top > 220) continue;
        const label = (el.getAttribute("aria-label") || "") + " " + (el.getAttribute("title") || "");
        const img = el.querySelector("img");
        // 安全限制：名稱或文字是購買、升級、登出…的按鈕一律不點
        if (NEVER.test(label + " " + (el.innerText || "").slice(0, 200))) continue;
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
      rs = await chrome.scripting.executeScript({ target: { tabId, allFrames }, args: [step.label || "", step.text || "", step.icon || "", dry, NEVER_CLICK], func: clickInPage });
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

async function trustedClick(tabId, x, y, step) {
  const release = await acquireExclusive();
  try {
    return await trustedClickNow(tabId, x, y, step);
  } finally {
    release();
  }
}

// 真實點擊前再確認一次：座標上現在是什麼按鈕。畫面可能已經重繪（選單關掉、彈出升級視窗），
// 同一個位置換成了購買、升級、登出之類的按鈕：這時不點。
async function pointProblem(tabId, x, y) {
  try {
    const [r] = await chrome.scripting.executeScript({
      target: { tabId },
      args: [x, y, NEVER_CLICK],
      func: (x, y, neverSrc) => {
        const NEVER = new RegExp(neverSrc, "i");
        let el = document.elementFromPoint(x, y);
        let ox = 0, oy = 0;
        // 往 Shadow DOM 和同網域的 iframe 裡找最內層的元素
        for (let d = 0; d < 12 && el; d++) {
          if (el.shadowRoot) {
            const inner = el.shadowRoot.elementFromPoint(x - ox, y - oy);
            if (inner && inner !== el) { el = inner; continue; }
          }
          if (el.tagName === "IFRAME") {
            let doc = null;
            try { doc = el.contentDocument; } catch (e) { doc = null; }
            if (!doc) break;
            const fr = el.getBoundingClientRect();
            ox += fr.left + el.clientLeft; oy += fr.top + el.clientTop;
            const inner = doc.elementFromPoint(x - ox, y - oy);
            if (!inner) break;
            el = inner;
            continue;
          }
          break;
        }
        if (!el) return "座標上已經沒有按鈕，不點";
        const parts = [];
        const textOf = (n) => (n.innerText || n.textContent || "").slice(0, 200);
        // 由內往外看 6 層：名稱（aria-label、title）都要檢查；碰到第一個按鈕就看它的文字
        for (let n = el, d = 0; n && d < 6; n = n.parentNode || n.host, d++) {
          if (n.nodeType !== 1) continue;
          parts.push(n.getAttribute("aria-label") || "", n.getAttribute("title") || "");
          if (n.matches("button, a, [role='button'], [role='menuitem'], [role='menuitemradio'], [role='option'], li")) {
            parts.push(textOf(n));
            break;
          }
        }
        parts.push(textOf(el));
        const what = parts.filter(Boolean).join(" ").replace(/\s+/g, " ").trim();
        return NEVER.test(what) ? "安全限制：座標上的按鈕變成「" + what.slice(0, 30) + "」，不點" : "";
      },
    });
    return (r && r.result) || "";
  } catch (e) {
    return "無法確認點擊位置，不點：" + ((e && e.message) || e);
  }
}

async function trustedClickNow(tabId, x, y, step) {
  const target = { tabId };
  try {
    await chrome.debugger.attach(target, "1.3");
  } catch (e) {
    return "無法使用真實點擊：" + ((e && e.message) || e);
  }
  try {
    // 偵錯提示列出現會讓整個畫面往下移：等一下，重新找一次同一個按鈕現在的位置（只找不點），
    // 再確認那個位置上的按鈕；不然可能點到原本按鈕下面的另一個按鈕
    await sleep(300);
    if (step) {
      const again = await clickStep(tabId, step, true);
      if (!again.ok) return "畫面變了，找不到原本的按鈕，不點";
      if (again.hasXY) { x = again.x; y = again.y; }
    }
    const problem = await pointProblem(tabId, x, y);
    if (problem) return problem;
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
function clickInPage(labelSrc, textSrc, iconSrc, dry, neverSrc) {
      // 安全限制（common.js 的 NEVER_CLICK，寫死在程式裡，網站規則檔改不掉）：不點任何購買、升級、領取、付款、登出、刪除的按鈕
      const NEVER = new RegExp(neverSrc, "i");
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
        if (best) best = best.closest("[role='menuitem'], [role='menuitemradio'], [role='option'], [role='tab'], button, a, li, [role='button']") || best;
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
        const pool = labelRe ? deepAll("button, [role='button'], a, [aria-label]") : deepAll("[role='menuitem'], [role='option'], [role='tab'], li, button");
        for (const el of pool) {
          const r = visible(el);
          if (!r || (labelRe && r.top > 250)) continue;
          const d = (el.getAttribute("aria-label") || el.getAttribute("title") || textOf(el).split("\n").join(" ")).slice(0, 16);
          if (d && !seen.includes(d)) seen.push(d);
          if (seen.length >= 10) break;
        }
        return "MISS:" + (location.hostname || "") + "［" + seen.join("｜") + "］";
      }
      const what = [best.getAttribute("aria-label"), best.getAttribute("title"), textOf(best)].filter(Boolean).join(" ").slice(0, 200);
      if (NEVER.test(what)) return "MISS:安全限制：不點「" + what.slice(0, 30) + "」";
      const target = innermost(best);
      const twhat = [target.getAttribute && target.getAttribute("aria-label"), target.getAttribute && target.getAttribute("title"),
                     textOf(target)].filter(Boolean).join(" ").slice(0, 200);
      if (target !== best && NEVER.test(twhat)) return "MISS:安全限制：不點「" + twhat.slice(0, 30) + "」";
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
    args: [step.label || "", NEVER_CLICK],
    func: (labelSrc, neverSrc) => {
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
      // 安全限制：不碰購買、升級、領取類的按鈕（只是滑鼠移過去也不要）
      const what = [best.getAttribute("aria-label"), best.getAttribute("title"), best.innerText].filter(Boolean).join(" ");
      if (new RegExp(neverSrc, "i").test(what)) return false;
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

// 展開清單（例如 Claude 設定頁「本週」旁的 ⌄）：找到整行文字符合 textSrc 的標籤，點它那一列的展開按鈕。
// 只點展開開關（aria-expanded），已經展開（aria-expanded="true"）就不點；一樣套用 NEVER_CLICK 安全限制。
// 那一列裡的「星期一上午9:00 重設」是重設時間、不是按鈕，比對安全限制時先拿掉有數字的重設時間行。
function expandInPage(textSrc, neverSrc) {
  const NEVER = new RegExp(neverSrc, "i");
  const textRe = new RegExp(textSrc, "i");
  const box = (el) => { const r = el.getBoundingClientRect(); return r.width >= 4 && r.height >= 4 ? r : null; };
  const lines = (el) => (el.innerText || el.textContent || "").split("\n").map((x) => x.trim()).filter(Boolean);
  let label = null, area = Infinity;
  for (const el of document.querySelectorAll("body *")) {
    if (el.children.length > 3) continue;
    const r = box(el);
    if (!r) continue;
    const ls = lines(el);
    if (ls.length !== 1 || !textRe.test(ls[0])) continue;
    if (r.width * r.height < area) { area = r.width * r.height; label = el; }
  }
  if (!label) return "MISS:找不到標籤";
  const lr = label.getBoundingClientRect();
  const cy = lr.top + lr.height / 2;
  const sameRow = (el) => { const r = box(el); return r && Math.abs(r.top + r.height / 2 - cy) < 40; };
  // 只點「確定是這一列、而且只有一個」的展開開關；看不出是哪一個就不點（只記錄，卡片照樣顯示主額度）
  let toggle = null;
  // 1) 包住標籤的展開開關（整列就是一個按鈕）
  for (let n = label, d = 0; n && n !== document.body && d < 5; n = n.parentElement, d++) {
    if (n.hasAttribute("aria-expanded")) { toggle = n; break; }
  }
  // 2) 同一列裡的展開開關：要剛好一個
  if (!toggle) {
    for (let n = label.parentElement, d = 0; n && n !== document.body && d < 4 && !toggle; n = n.parentElement, d++) {
      const hits = [...n.querySelectorAll("[aria-expanded]")].filter(sameRow);
      if (hits.length > 1) return "MISS:同一列有 " + hits.length + " 個展開開關，看不出是哪一個";
      if (hits.length === 1) toggle = hits[0];
    }
  }
  // 3) 包住標籤的按鈕
  if (!toggle) toggle = label.closest("button, [role='button']");
  // 4) 同一列只有圖示（⌄）的小按鈕：也要剛好一個
  if (!toggle) {
    for (let n = label.parentElement, d = 0; n && n !== document.body && d < 4 && !toggle; n = n.parentElement, d++) {
      const hits = [...n.querySelectorAll("button, [role='button']")].filter((b) => sameRow(b) && !lines(b).length);
      if (hits.length > 1) return "MISS:同一列有 " + hits.length + " 個圖示按鈕，看不出是哪一個";
      if (hits.length === 1) toggle = hits[0];
    }
  }
  if (!toggle) return "MISS:找不到展開按鈕";
  if (toggle.getAttribute("aria-expanded") === "true") return "OPEN";
  const what = [toggle.getAttribute("aria-label"), toggle.getAttribute("title"),
                ...lines(toggle).filter((x) => !/\d.*(重設|重置|重设|resets?)/i.test(x))].filter(Boolean).join(" ").slice(0, 200);
  if (NEVER.test(what)) return "MISS:安全限制：不點「" + what.slice(0, 30) + "」";
  const r = toggle.getBoundingClientRect();
  const o = { bubbles: true, cancelable: true, composed: true, view: window, clientX: r.left + r.width / 2, clientY: r.top + r.height / 2, button: 0 };
  try { toggle.dispatchEvent(new PointerEvent("pointerdown", { ...o, pointerType: "mouse", isPrimary: true })); } catch (e) { /* ignore */ }
  toggle.dispatchEvent(new MouseEvent("mousedown", o));
  try { toggle.dispatchEvent(new PointerEvent("pointerup", { ...o, pointerType: "mouse", isPrimary: true })); } catch (e) { /* ignore */ }
  toggle.dispatchEvent(new MouseEvent("mouseup", o));
  toggle.click();
  return "OK:<" + toggle.tagName.toLowerCase() + "> " + (toggle.getAttribute("aria-label") || lines(toggle)[0] || "").slice(0, 20);
}
