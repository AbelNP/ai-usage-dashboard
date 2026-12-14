// 共用的小工具（所有檔案都會用到）
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const pad2 = (n) => String(n).padStart(2, "0");

// 重設時間（Unix 秒）→「下午5:32」或「12月11日 下午5:32」（本機時間）
function fmtResetTime(sec) {
  const d = new Date(sec * 1000);
  const now = new Date();
  const h = d.getHours();
  const hm = (h < 12 ? "上午" : "下午") + (h % 12 || 12) + ":" + String(d.getMinutes()).padStart(2, "0");
  return d.toDateString() === now.toDateString() ? hm : (d.getMonth() + 1) + "月" + d.getDate() + "日 " + hm;
}

// 安全限制（寫死在程式裡，網站規則檔改不掉）：不點、也不把滑鼠移到任何購買、升級、訂閱、付款、領取、兌換、
// 登出、刪除、取消的按鈕上。所有點擊（一般點擊、真實點擊、帳戶選單、滑鼠移過去）都套用這一份。
const NEVER_CLICK = "購買|购买|升級|升级|訂閱|订阅|付款|支付|結帳|结账|领取|領取|兌換|兑换|登出|退出登录|刪除|删除|取消訂閱|" +
  "buy|purchase|upgrade|subscribe|checkout|pay\\b|claim|redeem|sign ?out|log ?out|delete|cancel";
