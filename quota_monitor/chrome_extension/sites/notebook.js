// Gemini Notebook：直接呼叫網頁自己的 RPC（EylDcb）讀用量；失敗才點「⚙ 設定 → 用量」。
// 這個檔案只放「程式碼」的部分（API 回應怎麼轉成文字）；等待條件、要點的按鈕等文字規則在 site_rules.json，
// 網站改版時可以只更新規則檔（不用改程式）。

// EylDcb 回應：[1, [[…, 種類(1=目前／2=每週), [重設秒數, 奈秒], 已使用%, 剩餘%], …], …]
// 轉成和用量視窗一樣的文字，交給原本的解析程式
function formatNotebookUsage(data) {
  const rows = Array.isArray(data) && Array.isArray(data[1]) ? data[1] : [];
  const out = [];
  for (const kind of [1, 2]) {
    const r = rows.find((x) => Array.isArray(x) && x[4] === kind && typeof x[6] === "number");
    if (!r) continue;
    out.push(kind === 1 ? "Gemini Notebook 目前 AI 用量" : "每週上限");
    out.push("已使用 " + Math.round(r[6]) + "%");
    if (Array.isArray(r[5]) && typeof r[5][0] === "number") out.push("重設時間為 " + fmtResetTime(r[5][0]));
  }
  return out.length ? "Gemini Notebook AI 用量與限制\n" + out.join("\n") : "";
}

defineSite("notebook", {
  rpc: {
    rpcid: "EylDcb",
    freq: "[[2,null,[1],[1,null,null,null,null,null,null,null,null,null,[1,3]]]]",
    path: "/_/LabsTailwindUi/data/batchexecute",
    format: formatNotebookUsage,
  },
});
