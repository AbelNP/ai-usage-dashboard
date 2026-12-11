// Google Flow：直接呼叫網頁自己的 RPC（nzlxg）讀點數；失敗才點開右上角帳戶選單。
// 這個檔案只放「程式碼」的部分（API 回應怎麼轉成文字）；等待條件、要點的按鈕等文字規則在 site_rules.json，
// 網站改版時可以只更新規則檔（不用改程式）。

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

defineSite("flow", {
  rpc: { rpcid: "nzlxg", freq: "[]", path: "/_/AiSandboxAngularFrontend/data/batchexecute", format: formatFlowCredits },
});
