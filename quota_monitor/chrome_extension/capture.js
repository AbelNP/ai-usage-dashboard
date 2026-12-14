// AI Usage Dashboard 連接器：在網頁裡「旁聽」網頁自己呼叫的用量 API，把回應內容記在網頁的記憶體裡，
// 讓擴充功能讀取時不用等畫面畫出來（例如 Antigravity 在背景分頁不畫畫面），也不用自己呼叫 API（即夢、Dreamina）。
// 只記下網址含有下列名稱的回應；不會改動請求、不會讀取 cookie 或 token，也不會存到硬碟或送到別處。
(() => {
  // user_credit：即夢／Dreamina 的積分（不含 user_credit_history）；account/point：可靈的靈感值
  const WANT = /GetUserQuotaSummary|GetUserAccountSettings|user_credit(?![_a-z])|account\/point(?![_a-z])/;
  const caps = (window.__aiudCaps = window.__aiudCaps || {});
  const keep = (url, text) => {
    const m = WANT.exec(String(url || ""));
    if (m && typeof text === "string" && text) caps[m[0]] = { text: text.slice(0, 200000), at: Date.now() };
  };
  const origFetch = window.fetch;
  if (typeof origFetch === "function") {
    window.fetch = function (input, init) {
      const url = typeof input === "string" ? input : (input && input.url) || "";
      const p = origFetch.apply(this, arguments);
      if (WANT.test(url)) {
        p.then((r) => r.clone().text().then((t) => keep(url, t))).catch(() => {});
      }
      return p;
    };
  }
  const X = window.XMLHttpRequest && window.XMLHttpRequest.prototype;
  if (X) {
    const open = X.open;
    X.open = function (method, url) {
      this.__aiudUrl = url;
      return open.apply(this, arguments);
    };
    const send = X.send;
    X.send = function () {
      if (WANT.test(String(this.__aiudUrl || ""))) {
        this.addEventListener("load", () => {
          try {
            if (this.responseType === "" || this.responseType === "text") keep(this.__aiudUrl, this.responseText);
          } catch (e) { /* ignore */ }
        });
      }
      return send.apply(this, arguments);
    };
  }
})();
