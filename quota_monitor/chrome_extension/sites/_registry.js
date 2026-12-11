// 各網站的程式碼部分（sites/<網站>.js 用 defineSite 登記）：
// rpc：Google batchexecute RPC；api：網站自己的 JSON API；capture：旁聽網頁收到的 API 回應。
// 文字規則（等待條件、要點的按鈕）在 site_rules.json。
const SITES = {};
function defineSite(key, cfg) {
  SITES[key] = Object.assign({ key }, cfg);
}
