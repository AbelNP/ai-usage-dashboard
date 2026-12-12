// Dreamina（即夢國際版，dreamina.capcut.com）：讀剩餘積分。
// 1) 先看網頁自己查積分時收到的回應（capture.js 旁聽 user_credit）
// 2) 沒有的話，自己呼叫積分 API：亞洲 commerce-api-sg.capcut.com、美國 commerce.us.capcut.com（要帶簽章）
// 3) 都不行才讀畫面文字
// API 網址、簽章做法和欄位參考開源專案 dreamina-api（github.com/LiJunYi2/dreamina-api，MIT 授權）。
// 只讀取，不會領取每日積分（credit_receive）。

// 在 dreamina.capcut.com 網頁裡執行（沿用登入）：只回傳積分數字和到期時間，不回傳帳號、暱稱等個人資料
async function dreaminaUsage() {
  function md5hex(str) {
    const b = new TextEncoder().encode(str);
    const n = ((b.length + 8) >> 6) + 1, w = new Uint32Array(n * 16);
    for (let i = 0; i < b.length; i++) w[i >> 2] |= b[i] << ((i % 4) * 8);
    w[b.length >> 2] |= 0x80 << ((b.length % 4) * 8);
    w[n * 16 - 2] = b.length * 8;
    const S = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21];
    const K = Array.from({ length: 64 }, (_, i) => Math.floor(Math.abs(Math.sin(i + 1)) * 2 ** 32) >>> 0);
    let a0 = 0x67452301, b0 = 0xefcdab89, c0 = 0x98badcfe, d0 = 0x10325476;
    for (let o = 0; o < w.length; o += 16) {
      let A = a0, B = b0, C = c0, D = d0;
      for (let i = 0; i < 64; i++) {
        let F, g;
        if (i < 16) { F = (B & C) | (~B & D); g = i; }
        else if (i < 32) { F = (D & B) | (~D & C); g = (5 * i + 1) % 16; }
        else if (i < 48) { F = B ^ C ^ D; g = (3 * i + 5) % 16; }
        else { F = C ^ (B | ~D); g = (7 * i) % 16; }
        const t = D; D = C; C = B;
        const x = (A + F + K[i] + w[o + g]) >>> 0, s = S[(i >> 4) * 4 + (i % 4)];
        B = (B + ((x << s) | (x >>> (32 - s)))) >>> 0; A = t;
      }
      a0 = (a0 + A) >>> 0; b0 = (b0 + B) >>> 0; c0 = (c0 + C) >>> 0; d0 = (d0 + D) >>> 0;
    }
    return [a0, b0, c0, d0].map((v) => [0, 8, 16, 24].map((s) => ((v >>> s) & 255).toString(16).padStart(2, "0")).join("")).join("");
  }
  const pick = (j) => {
    if (!j || String(j.ret) !== "0" || !j.data || !j.data.credit) return null;
    const c = j.data.credit;
    const n = (v) => (typeof v === "number" && isFinite(v) && v >= 0 ? v : null);
    const gift = n(c.gift_credit), vip = n(c.vip_credit), purchase = n(c.purchase_credit);
    if (gift === null && vip === null && purchase === null) return null;
    const expiring = (Array.isArray(j.data.expiring_credits) ? j.data.expiring_credits : [])
      .map((x) => x && (x.expire_time || x.expireTime)).filter(Boolean);
    return { gift, vip, purchase, expiring };
  };
  try {
    // 1) 旁聽到的回應：網頁載入時通常會自己查一次積分，最多等 6 秒
    for (let i = 0; i < 12; i++) {
      const cap = (window.__aiudCaps || {}).user_credit;
      if (cap) {
        try {
          const d = pick(JSON.parse(cap.text));
          if (d) return { data: Object.assign(d, { via: "capture" }) };
        } catch (e) { /* 不是 JSON */ }
      }
      await new Promise((r) => setTimeout(r, 500));
    }
    // 2) 自己呼叫積分 API（兩個地區都試）
    const uri = "/commerce/v1/benefits/user_credit";
    const errors = [];
    for (const host of ["https://commerce-api-sg.capcut.com", "https://commerce.us.capcut.com"]) {
      try {
        const t = String(Math.floor(Date.now() / 1000));
        const r = await fetch(host + uri, {
          method: "POST", credentials: "include",
          headers: { Accept: "application/json, text/plain, */*", "Content-Type": "application/json",
                     Appid: "513641", Pf: "7", Appvr: "5.8.0", "Device-Time": t, "Sign-Ver": "1",
                     Sign: md5hex("9e2c|" + uri.slice(-7) + "|7|5.8.0|" + t + "||11ac") },
          body: "{}",
        });
        if (!r.ok) { errors.push(host.split("//")[1].split(".")[0] + " HTTP " + r.status); continue; }
        const j = await r.json();
        const d = pick(j);
        if (d) return { data: Object.assign(d, { via: "api" }) };
        errors.push(host.split("//")[1].split(".")[0] + " ret " + (j && j.ret));
      } catch (e) {
        errors.push(String((e && e.message) || e).slice(0, 40));
      }
    }
    throw new Error(errors.join("；") || "讀不到積分");
  } catch (e) {
    return { error: String((e && e.message) || e) };
  }
}

defineSite("dreamina", {
  usage: { name: "Dreamina 積分 API", func: dreaminaUsage, format: (d) => formatCreditUsage(d, "Dreamina 會員") },
});
