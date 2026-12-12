// 即夢（jimeng.jianying.com）：用網頁自己的積分 API（/commerce/v1/benefits/user_credit）讀剩餘積分；
// 讀不到才讀畫面文字。API 網址和欄位參考開源專案 jimeng2api、jimeng-free-api-all（社群整理，非官方文件）。
// 只讀取，不會領取每日積分（credit_receive）。

// 在 jimeng.jianying.com 網頁裡執行（沿用登入）：只回傳積分數字和到期時間，不回傳帳號、暱稱等個人資料
async function jimengUsage() {
  try {
    const q = new URLSearchParams({ aid: "513695", device_platform: "web", region: "cn", web_version: "7.5.0" });
    const r = await fetch("/commerce/v1/benefits/user_credit?" + q, {
      method: "POST", credentials: "include",
      headers: { Accept: "application/json, text/plain, */*", "Content-Type": "application/json", appid: "513695", pf: "7" },
      body: "{}",
    });
    if (!r.ok) throw new Error("user_credit HTTP " + r.status);
    const j = await r.json();
    if (String(j && j.ret) !== "0") throw new Error("user_credit ret " + (j && j.ret));
    const c = (j.data && j.data.credit) || {};
    const n = (v) => (typeof v === "number" && isFinite(v) && v >= 0 ? v : null);
    const gift = n(c.gift_credit), vip = n(c.vip_credit), purchase = n(c.purchase_credit);
    if (gift === null && vip === null && purchase === null) throw new Error("回應裡沒有積分");
    const expiring = (Array.isArray(j.data.expiring_credits) ? j.data.expiring_credits : [])
      .map((x) => x && (x.expire_time || x.expireTime)).filter(Boolean);
    return { data: { gift, vip, purchase, expiring } };
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

function formatJimengUsage(d) {
  if (!d) return "";
  const total = (d.gift || 0) + (d.vip || 0) + (d.purchase || 0);
  const rows = [["餘額", "剩餘積分", total, "點"]];
  if (d.vip) rows.push(["餘額", "　└ 會員積分", d.vip, "點"]);
  if (d.gift) rows.push(["餘額", "　└ 贈送積分", d.gift, "點"]);
  if (d.purchase) rows.push(["餘額", "　└ 購買積分", d.purchase, "點"]);
  const soon = (d.expiring || []).map((v) => isoTime(v)).filter(Boolean).sort()[0];
  if (soon) {
    const t = new Date(soon);
    rows.push(["餘額", "最近到期", (t.getMonth() + 1) + "/" + t.getDate() + " " +
      String(t.getHours()).padStart(2, "0") + ":" + String(t.getMinutes()).padStart(2, "0"), ""]);
  }
  return apiBlock(d.vip ? "即夢會員" : "", rows);
}

defineSite("jimeng", {
  usage: { name: "即夢積分 API", func: jimengUsage, format: formatJimengUsage },
});
