// 可靈 Kling（klingai.com）：用網頁自己的點數 API（/api/account/point）讀剩餘靈感值；讀不到才讀畫面文字。
// API 網址和欄位參考開源專案 klingCreator（社群整理，非官方文件）：data.total 的單位是 0.01 點。

// 在可靈網頁裡執行（沿用登入）：只回傳點數，不回傳帳號、使用者 ID 等個人資料
async function klingUsage() {
  try {
    const r = await fetch("/api/account/point", { credentials: "include", headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error("account/point HTTP " + r.status);
    let j;
    try { j = await r.json(); } catch (e) { throw new Error("account/point 不是 JSON"); }
    if (j && j.status !== undefined && Number(j.status) !== 200) throw new Error("account/point status " + j.status);
    const total = j && j.data && j.data.total;
    if (typeof total !== "number" || !isFinite(total)) throw new Error("回應裡沒有點數");
    return { data: { total } };
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

function formatKlingUsage(d) {
  if (!d || typeof d.total !== "number") return "";
  return apiBlock("", [["餘額", "剩餘靈感值", Math.round(d.total) / 100, "點"]]);
}

defineSite("kling", {
  usage: { name: "可靈點數 API", func: klingUsage, format: formatKlingUsage },
});
