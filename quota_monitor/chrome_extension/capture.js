// AI Usage Dashboard 連接器：在網頁裡「旁聽」網頁自己呼叫的用量 API，把回應內容記在網頁的記憶體裡，
// 讓擴充功能讀取時不用等畫面畫出來（例如 Antigravity 在背景分頁不畫畫面），也不用自己呼叫 API（即夢、Dreamina）。
// 只記下網址含有下列名稱的回應；不會改動請求、不會讀取 cookie 或 token，也不會存到硬碟或送到別處。
(() => {
  // user_credit：即夢／Dreamina 的積分（不含 user_credit_history）；account/point：可靈的靈感值
  const WANT = /GetUserQuotaSummary|GetUserAccountSettings|user_credit(?![_a-z])|account\/point(?![_a-z])/;
  // 不可列舉：網頁自己的程式用 Object.keys(window) 之類的方式看不到它
  if (!Object.prototype.hasOwnProperty.call(window, "__aiudCaps")) {
    Object.defineProperty(window, "__aiudCaps", { value: {}, enumerable: false, configurable: false, writable: false });
  }
  const caps = window.__aiudCaps;
  const keep = (url, text) => {
    const m = WANT.exec(String(url || ""));
    if (m && typeof text === "string" && text) caps[m[0]] = { text: text.slice(0, 200000), at: Date.now() };
  };
  const origFetch = window.fetch;
  if (typeof origFetch === "function") {
    window.fetch = function (input, init) {
      // 網址可以是文字、Request（.url）或 URL 物件（.href）
      const url = typeof input === "string" ? input : (input && (input.url || input.href)) || "";
      const p = origFetch.apply(this, arguments);
      if (WANT.test(url)) {
        p.then((r) => r.clone().text().then((t) => keep(url, t))).catch(() => {});
      }
      return p;
    };
  }
  const X = window.XMLHttpRequest && window.XMLHttpRequest.prototype;
  if (X) {
    const urls = new WeakMap();  // 每個 XHR 開的網址（不在 XHR 物件上加屬性）
    const open = X.open;
    X.open = function (method, url) {
      urls.set(this, String(url || ""));
      return open.apply(this, arguments);
    };
    const send = X.send;
    X.send = function () {
      const url = urls.get(this) || "";
      if (WANT.test(url)) {
        // once：同一個 XHR 重複使用時不會越掛越多個
        this.addEventListener("load", () => {
          try {
            if (this.responseType === "" || this.responseType === "text") keep(url, this.responseText);
          } catch (e) { /* ignore */ }
        }, { once: true });
      }
      return send.apply(this, arguments);
    };
  }
})();
