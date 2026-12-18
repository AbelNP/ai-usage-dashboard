// 網站規則（site_rules.json）：要等哪些字、要點哪些選單。
// 程式每次讀取都會把目前用的規則一起送來（可能是比較新的「熱修補」版本）；
// 沒送、格式不對或版本比內建的舊，就用擴充功能內建的那一份。
// 規則只能是文字比對（正規表示式）和開關，不能放程式碼；點按鈕時的安全限制寫死在 lib/common.js（NEVER_CLICK），規則改不掉。
const RULE_FORMAT = 1;
let bundledRules = null;

async function loadBundledRules() {
  if (bundledRules) return bundledRules;
  try {
    const r = await fetch(chrome.runtime.getURL("site_rules.json"));
    bundledRules = await r.json();
  } catch (e) {
    bundledRules = { format: RULE_FORMAT, version: 0, sites: {} };
  }
  return bundledRules;
}

// 檢查規則（和程式的 site_rules.validate 同一套規則；tests/test_site_rules.py 會拿同一批例子比對兩邊）：
// 每個正規表示式都要編得過、長度合理；點選步驟 1～4 步、每步要有 label 或 text；開關要是 true／false。
// 欄位寫 null 和沒寫一樣。回傳空字串＝可以用；否則回傳哪裡不對。
const RULE_SITE_REGEX = ["must", "expect", "done", "click_done"];
const RULE_SITE_FLAGS = ["strict", "bg_reload_first", "menu"];
// 只有一邊認得、或兩邊意思不同的寫法（和程式的 _PY_ONLY_REGEX 同一份）：兩邊都不收
//（例如 \Z 在 JavaScript 是字母 Z、(?<名稱>…) Python 不認得）
const RULE_NOT_SHARED = /\(\?P[<=]|\(\?#|\(\?[aiLmsux-]+[):]|\(\?>|\\[AZz]|[*+?}][+]|\(\?<(?![=!])/;

function rulesProblem(r) {
  const has = (o, k) => o[k] !== undefined && o[k] !== null;
  const re = (where, x) => {
    if (typeof x !== "string" || x.length > 600) return where + " 必須是 600 字以內的文字";
    try { new RegExp(x, "i"); } catch (e) { return where + " 不是正確的正規表示式"; }
    return RULE_NOT_SHARED.test(x) ? where + " 用了程式和擴充功能不共通的寫法" : "";
  };
  if (!r || typeof r !== "object" || Array.isArray(r)) return "規則不是物件";
  if (r.format !== RULE_FORMAT) return "格式版本不對";
  if (!Number.isInteger(r.version) || r.version < 0) return "version 必須是整數";
  if (has(r, "login_url")) { const p = re("login_url", r.login_url); if (p) return p; }
  if (!r.sites || typeof r.sites !== "object" || Array.isArray(r.sites)) return "sites 必須是物件";
  for (const [key, s] of Object.entries(r.sites)) {
    if (!s || typeof s !== "object" || Array.isArray(s)) return "sites." + key + " 必須是物件";
    for (const k of RULE_SITE_REGEX) {
      if (has(s, k)) { const p = re("sites." + key + "." + k, s[k]); if (p) return p; }
    }
    for (const k of RULE_SITE_FLAGS) {
      if (has(s, k) && typeof s[k] !== "boolean") return "sites." + key + "." + k + " 必須是 true／false";
    }
    if (has(s, "click_steps")) {
      const steps = s.click_steps;
      if (!Array.isArray(steps) || steps.length < 1 || steps.length > 4) return "sites." + key + ".click_steps 必須是 1～4 個步驟";
      for (let i = 0; i < steps.length; i++) {
        const st = steps[i];
        if (!st || typeof st !== "object" || Array.isArray(st) || !(st.label || st.text)) {
          return "sites." + key + ".click_steps[" + i + "] 要有 label 或 text";
        }
        for (const k of ["label", "text", "icon"]) {
          if (has(st, k)) { const p = re("sites." + key + ".click_steps[" + i + "]." + k, st[k]); if (p) return p; }
        }
      }
    }
    if (has(s, "hover")) {
      const h = s.hover;
      if (typeof h !== "object" || Array.isArray(h)) return "sites." + key + ".hover 必須是物件";
      for (const k of ["label", "wait"]) { const p = re("sites." + key + ".hover." + k, h[k]); if (p) return p; }
    }
    if (has(s, "tab")) {
      // 讀完主畫面後再點一個分頁補讀（例如 Qwen 的「影片積分」）：text＝分頁上的字，wait＝點開後要等到的字
      const t = s.tab;
      if (typeof t !== "object" || Array.isArray(t)) return "sites." + key + ".tab 必須是物件";
      for (const k of ["text", "wait"]) { const p = re("sites." + key + ".tab." + k, t[k]); if (p) return p; }
    }
  }
  return "";
}

function validRules(r) {
  return !rulesProblem(r);
}

// 回傳這次要用的規則；程式送來的規則不能用時，用內建的那份，並在 rules._problem 記下原因（會回報給程式顯示）
async function rulesForJob(job) {
  const bundled = await loadBundledRules();
  const sent = job && job.rules;
  if (!sent) return bundled;
  const problem = rulesProblem(sent);
  if (!problem && sent.version >= (bundled.version || 0)) return sent;
  if (!problem) return bundled;  // 比內建的舊：正常情況（擴充功能比程式新），不用提示
  return Object.assign({}, bundled, { _problem: problem });
}
