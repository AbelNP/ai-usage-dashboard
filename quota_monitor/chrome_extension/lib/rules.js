// 網站規則（site_rules.json）：要等哪些字、要點哪些選單。
// 程式每次讀取都會把目前用的規則一起送來（可能是比較新的「熱修補」版本）；
// 沒送、格式不對或版本比內建的舊，就用擴充功能內建的那一份。
// 規則只能是文字比對（正規表示式）和開關，不能放程式碼；點按鈕時的安全限制寫死在 lib/page.js，規則改不掉。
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

// 檢查規則：每個正規表示式都要編得過、長度合理；點選步驟最多 4 步
function validRules(r) {
  if (!r || r.format !== RULE_FORMAT || typeof r.version !== "number" || typeof r.sites !== "object") return false;
  const re = (x) => {
    if (x === undefined) return true;
    if (typeof x !== "string" || x.length > 600) return false;
    try { new RegExp(x, "i"); return true; } catch (e) { return false; }
  };
  if (!re(r.login_url)) return false;
  for (const s of Object.values(r.sites)) {
    if (!s || typeof s !== "object") return false;
    if (![s.must, s.expect, s.done, s.click_done].every(re)) return false;
    if (s.click_steps !== undefined) {
      if (!Array.isArray(s.click_steps) || s.click_steps.length > 4) return false;
      if (!s.click_steps.every((st) => st && [st.label, st.text, st.icon].every(re))) return false;
    }
    if (s.hover !== undefined && !(s.hover && re(s.hover.label) && re(s.hover.wait))) return false;
  }
  return true;
}

async function rulesForJob(job) {
  const bundled = await loadBundledRules();
  const sent = job && job.rules;
  if (sent && validRules(sent) && sent.version >= (bundled.version || 0)) return sent;
  return bundled;
}
