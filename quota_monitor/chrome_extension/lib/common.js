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
