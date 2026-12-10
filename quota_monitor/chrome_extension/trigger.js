// 只在「AI Usage Dashboard」自己開的本機頁面（http://127.0.0.1:<port>/aiqm/read）上執行：
// 把頁面上的工作內容轉交給背景程式。
(() => {
  const el = document.getElementById("aiqm-job");
  if (!el) return;
  document.documentElement.dataset.aiqmExtension = chrome.runtime.getManifest().version;
  let job;
  try { job = JSON.parse(el.textContent); } catch (e) { return; }
  const status = document.getElementById("status");
  chrome.runtime.sendMessage({ type: "aiqm-read", job }, (resp) => {
    if (!status) return;
    if (chrome.runtime.lastError) {
      status.textContent = "擴充功能沒有回應：" + chrome.runtime.lastError.message;
    } else if (resp && resp.ok) {
      status.textContent = "讀取中…（會在背景分頁開啟各家用量頁面），完成後這個分頁會自動關閉。";
    } else if (resp && resp.busy) {
      status.textContent = "上一次的讀取還在進行中，請稍後再試。";
    } else {
      status.textContent = "擴充功能拒絕了這次讀取：" + ((resp && resp.error) || "未知原因");
    }
  });
})();
