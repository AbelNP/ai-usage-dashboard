// 可靈 Kling（kling.ai／klingai.com）：讀網頁自己的點數 API（/api/account/point）的剩餘靈感值；讀不到才讀畫面文字。
// API 網址和欄位參考開源專案 klingCreator（社群整理，非官方文件），舊版 data.total 的單位是 0.01 點。
// 1) 先看網頁自己查點數時收到的回應（capture.js 旁聽）：網址、參數都是網頁自己帶的，最可靠
// 2) 沒有才自己呼叫同網站的 /api/account/point

// 在可靈網頁裡執行（沿用登入）：只回傳點數，不回傳帳號、使用者 ID 等個人資料
async function klingUsage() {
  const pick = (j, where) => {
    if (j && j.status !== undefined && Number(j.status) !== 200) throw new Error(where + " status " + j.status);
    const total = j && j.data && j.data.total;
    if (typeof total !== "number" || !isFinite(total) || total < 0) throw new Error(where + " 回應裡沒有點數");
    return total;
  };
  // 單位：舊版 API 是 0.01 點。畫面上（左下角、點數視窗）有顯示點數時，用它判斷要不要除以 100
  const scale = (total) => {
    const shown = new Set(String((document.body && document.body.innerText) || "")
      .split("\n").map((s) => s.trim().replace(/,/g, "")).filter((s) => /^\d+(\.\d+)?$/.test(s)).map(Number));
    if (shown.has(total) && !shown.has(total / 100)) return 1;
    return 100;
  };
  const errors = [];
  try {
    for (let i = 0; i < 6; i++) {
      const cap = (window.__aiudCaps || {})["account/point"];
      if (cap) {
        try {
          const total = pick(JSON.parse(cap.text), "網頁的 account/point");
          return { data: { total, unit: scale(total), via: "capture" } };
        } catch (e) { errors.push(String((e && e.message) || e)); break; }
      }
      await new Promise((r) => setTimeout(r, 500));
    }
    const r = await fetch("/api/account/point", { credentials: "include", headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error("account/point HTTP " + r.status);
    let j;
    try { j = await r.json(); } catch (e) { throw new Error("account/point 不是 JSON"); }
    const total = pick(j, "account/point");
    return { data: { total, unit: scale(total) } };
  } catch (e) {
    errors.push(String((e && e.message) || e));
    return { error: errors.join("；") };
  }
}

function formatKlingUsage(d) {
  if (!d || typeof d.total !== "number") return "";
  const unit = d.unit === 1 ? 1 : 100;
  return apiBlock("", [["餘額", "剩餘靈感值", Math.round(d.total) / unit, "點"]]);
}

defineSite("kling", {
  usage: { name: "可靈點數 API", func: klingUsage, format: formatKlingUsage },
});
