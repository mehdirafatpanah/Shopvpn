/*‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍*/
const tg = window.Telegram.WebApp;
tg.ready();
tg.expand();
try { tg.setHeaderColor("#0a0e17"); tg.setBackgroundColor("#0a0e17"); } catch (e) {}

const initData = tg.initData; // برای هدر X-Init-Data به بک‌اند فرستاده می‌شود
const content = document.getElementById("content");

// شناسه‌ی نماینده (اگر مینی‌اپ از یک بات نمایندگی باز شده باشد) - از URL خوانده می‌شود
// و به تمام درخواست‌های API اضافه می‌شود تا سرور دیتابیس/توکن درست را انتخاب کند.
const TENANT_ID = new URLSearchParams(window.location.search).get("b") || "";

function withTenant(path) {
  if (!TENANT_ID) return path;
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}b=${encodeURIComponent(TENANT_ID)}`;
}

const ASSET_VERSION = (document.querySelector('meta[name="asset-version"]') || {}).content || "";

(function watchAppVersion() {
  if (!ASSET_VERSION || ASSET_VERSION.startsWith("{{")) return;
  const isTyping = () => {
    const el = document.activeElement;
    return !!el && (["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable);
  };
  const check = async () => {
    try {
      const res = await fetch("/api/app-version", { cache: "no-store" });
      const data = await res.json();
      if (data.v && data.v !== ASSET_VERSION && !isTyping()) window.location.reload();
    } catch (e) {}
  };
  document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
  setInterval(() => { if (!document.hidden) check(); }, 120000);
})();

// ---------------------------------------------------------------------------
// تبدیل میلادی به شمسی (فقط برای نمایش؛ منطق داخلی همچنان میلادی/ISO است)
// ---------------------------------------------------------------------------
function gregorianToJalali(gy, gm, gd) {
  const g_d_m = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  const j_d_m = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29];
  const div = (a, b) => Math.floor(a / b);

  const gy2 = gy - 1600, gm2 = gm - 1, gd2 = gd - 1;
  let g_day_no = 365 * gy2 + div(gy2 + 3, 4) - div(gy2 + 99, 100) + div(gy2 + 399, 400);
  for (let i = 0; i < gm2; i++) g_day_no += g_d_m[i];
  if (gm2 > 1 && ((gy % 4 === 0 && gy % 100 !== 0) || gy % 400 === 0)) g_day_no += 1;
  g_day_no += gd2;

  let j_day_no = g_day_no - 79;
  const j_np = div(j_day_no, 12053);
  j_day_no %= 12053;

  let jy = 979 + 33 * j_np + 4 * div(j_day_no, 1461);
  j_day_no %= 1461;

  if (j_day_no >= 366) {
    jy += div(j_day_no - 1, 365);
    j_day_no = (j_day_no - 1) % 365;
  }

  let jm = 12, jd = j_day_no + 1;
  for (let i = 0; i < 11; i++) {
    if (j_day_no < j_d_m[i]) { jm = i + 1; jd = j_day_no + 1; break; }
    j_day_no -= j_d_m[i];
  }
  return [jy, jm, jd];
}

function toJalaliStr(value, withTime = false) {
  if (!value) return "-";
  const d = value instanceof Date ? value : new Date(value);
  if (isNaN(d.getTime())) return String(value);
  const [jy, jm, jd] = gregorianToJalali(d.getFullYear(), d.getMonth() + 1, d.getDate());
  const pad = (n) => String(n).padStart(2, "0");
  let out = `${jy}/${pad(jm)}/${pad(jd)}`;
  if (withTime) out += ` - ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return out;
}

function toJalaliMonthDay(value) {
  if (!value) return "-";
  const d = value instanceof Date ? value : new Date(value);
  if (isNaN(d.getTime())) return String(value);
  const [, jm, jd] = gregorianToJalali(d.getFullYear(), d.getMonth() + 1, d.getDate());
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(jm)}/${pad(jd)}`;
}

function jalaliToGregorian(jy, jm, jd) {
  const j_d_m = [31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29];
  const g_d_m = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
  const div = (a, b) => Math.floor(a / b);

  const jy2 = jy - 979, jm2 = jm - 1, jd2 = jd - 1;
  let j_day_no = 365 * jy2 + div(jy2, 33) * 8 + div((jy2 % 33) + 3, 4);
  for (let i = 0; i < jm2; i++) j_day_no += j_d_m[i];
  j_day_no += jd2;

  let g_day_no = j_day_no + 79;

  let gy = 1600 + 400 * div(g_day_no, 146097);
  g_day_no %= 146097;

  if (g_day_no >= 36525) {
    g_day_no -= 1;
    gy += 100 * div(g_day_no, 36524);
    g_day_no %= 36524;
    if (g_day_no >= 365) g_day_no += 1;
  }

  gy += 4 * div(g_day_no, 1461);
  g_day_no %= 1461;

  if (g_day_no >= 366) {
    g_day_no -= 1;
    gy += div(g_day_no, 365);
    g_day_no %= 365;
  }

  let gm = 1, gd = g_day_no + 1;
  let days = g_day_no;
  for (let i = 0; i < 12; i++) {
    const dim = g_d_m[i] + (i === 1 && ((gy % 4 === 0 && gy % 100 !== 0) || gy % 400 === 0) ? 1 : 0);
    if (days < dim) { gm = i + 1; gd = days + 1; break; }
    days -= dim;
  }
  return [gy, gm, gd];
}

function jalaliToISO(jy, jm, jd) {
  const [gy, gm, gd] = jalaliToGregorian(jy, jm, jd);
  const pad = (n) => String(n).padStart(2, "0");
  return `${gy}-${pad(gm)}-${pad(gd)}`;
}

function isoToJalaliYMD(iso) {
  const d = new Date(iso);
  return gregorianToJalali(d.getFullYear(), d.getMonth() + 1, d.getDate());
}

function jalaliDateSelectHtml(idPrefix, jy, jm, jd) {
  const dayOptions = Array.from({ length: 31 }, (_, i) => i + 1)
    .map((d) => `<option value="${d}" ${d === jd ? "selected" : ""}>${d}</option>`).join("");
  const monthOptions = JALALI_MONTH_NAMES
    .map((name, i) => `<option value="${i + 1}" ${i + 1 === jm ? "selected" : ""}>${name}</option>`).join("");
  const yearOptions = Array.from({ length: 6 }, (_, i) => jy - 4 + i)
    .map((y) => `<option value="${y}" ${y === jy ? "selected" : ""}>${y}</option>`).join("");
  return `
    <select class="input" id="${idPrefix}-d" style="flex:0 0 25%;padding:8px 4px">${dayOptions}</select>
    <select class="input" id="${idPrefix}-m" style="flex:0 0 38%;padding:8px 4px">${monthOptions}</select>
    <select class="input" id="${idPrefix}-y" style="flex:0 0 30%;padding:8px 4px">${yearOptions}</select>
  `;
}

const JALALI_MONTH_NAMES = [
  "فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
  "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند",
];

function notify(message) {
  const localized = window.ShopVPNTranslate ? window.ShopVPNTranslate(message) : message;
  if (tg.showAlert) tg.showAlert(localized);
  else alert(localized);
}

async function api(path, options = {}) {
  const res = await fetch(withTenant(path), {
    ...options,
    headers: { "Content-Type": "application/json", "X-Init-Data": initData, ...(options.headers || {}) },
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "خطا" }));
    if (res.status === 403 && err.detail && err.detail.code === "force_join") {
      showForceJoinGate(err.detail);
      throw new Error(err.detail.message || "برای ادامه باید در کانال عضو شوید.");
    }
    if (res.status === 403 && err.detail && err.detail.code === "terms_required") {
      showTermsGate(err.detail.text || "ابتدا قوانین و مقررات را تأیید کنید.");
      throw new Error(err.detail.message || "ابتدا قوانین و مقررات را تأیید کنید.");
    }
    if (res.status === 403 && err.detail && err.detail.code === "phone_required") {
      showPhoneGate(err.detail);
      throw new Error(err.detail.message || "برای خرید باید شماره موبایل خود را تایید کنید.");
    }
    const msg = typeof err.detail === "string" ? err.detail : (err.detail && err.detail.message) || "خطای ناشناخته";
    const apiErr = new Error(msg); apiErr.status = res.status;
    throw apiErr;
  }
  return res.json();
}

function showPhoneGate(info) {
  document.querySelectorAll(".force-join-overlay").forEach((x) => x.remove());
  const overlay = document.createElement("div");
  overlay.className = "force-join-overlay";
  overlay.innerHTML = `
    <div class="card" style="max-width:320px;text-align:center">
      <h3><span class="ic">📱</span>تایید شماره موبایل</h3>
      <p style="margin:10px 0">برای خرید، شماره موبایل خود را فقط با دکمه‌ی اشتراک‌گذاری تلگرام تایید کنید.</p>
      <p style="margin:6px 0 12px;opacity:.8">شماره‌های مجاز: ${escHtml(info.allowed || "")}</p>
      <button class="btn" id="phone-share-btn">📱 اشتراک‌گذاری شماره</button>
      <button class="btn outline" id="phone-chat-btn" style="margin-top:8px">ارسال دکمه در چت بات</button>
      <button class="btn outline" id="phone-recheck-btn" style="margin-top:8px">✅ بررسی مجدد</button>
      <button class="btn outline small" id="phone-close-btn" style="margin-top:8px">بستن</button>
    </div>
  `;
  document.body.appendChild(overlay);
  const recheck = async (silent) => {
    try {
      const st = await api("/api/phone/status");
      if (st.ok) { overlay.remove(); notify("✅ شماره‌ی شما تایید شد."); return true; }
      if (!silent) notify("هنوز شماره‌ی مجازی تایید نشده است.");
    } catch (e) { if (!silent) notify(e.message); }
    return false;
  };
  const sendToChat = async () => {
    try {
      await api("/api/phone/request", { method: "POST" });
      notify("دکمه‌ی اشتراک‌گذاری شماره در چت بات ارسال شد؛ به بات برگردید و آن را بزنید.");
    } catch (e) { notify(e.message); }
  };
  document.getElementById("phone-close-btn").onclick = () => overlay.remove();
  document.getElementById("phone-recheck-btn").onclick = () => recheck(false);
  document.getElementById("phone-chat-btn").onclick = sendToChat;
  document.getElementById("phone-share-btn").onclick = () => {
    const native = typeof tg.requestContact === "function" && tg.isVersionAtLeast && tg.isVersionAtLeast("8.0");
    if (!native) { sendToChat(); return; }
    tg.requestContact(async (shared) => {
      if (!shared) return;
      for (let i = 0; i < 6; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        if (await recheck(true)) return;
      }
      notify("شماره دریافت شد ولی پیش‌شماره‌ی آن مجاز نیست یا هنوز پردازش نشده است.");
    });
  };
}

// بنر/صفحه‌ی عضویت اجباری در کانال - هم‌تراز با force_join.py در ربات اصلی
// که قبل از هر اکشنی (خرید/تاپ‌آپ/تست/گردونه) عضویت را چک می‌کند.
function showForceJoinGate(info, onSuccess = null) {
  document.querySelectorAll(".force-join-overlay").forEach((x) => x.remove());
  const overlay = document.createElement("div");
  overlay.className = "force-join-overlay";
  overlay.innerHTML = `
    <div class="card" style="max-width:320px;text-align:center">
      <h3><span class="ic">📢</span>عضویت در کانال الزامی است</h3>
      <p style="margin:10px 0">برای استفاده از این بخش، ابتدا باید در ${(info.channels || []).length > 1 ? "کانال‌های" : "کانال"} زیر عضو شوید:</p>
      ${(info.channels && info.channels.length ? info.channels : [{ channel: info.channel, join_link: info.join_link }])
        .filter((c) => c.join_link)
        .map((c, i, all) => `<a class="btn" href="${escHtml(c.join_link)}" target="_blank" style="text-decoration:none;display:block;margin-bottom:8px">📢 عضویت در کانال${all.length > 1 ? " " + escHtml(String(c.channel || i + 1)) : ""}</a>`).join("")}
      <button class="btn outline" id="force-join-recheck-btn">✅ بررسی مجدد عضویت</button>
      ${onSuccess ? "" : '<button class="btn outline small" id="force-join-close-btn" style="margin-top:8px">بستن</button>'}
    </div>
  `;
  document.body.appendChild(overlay);
  document.getElementById("force-join-close-btn")?.addEventListener("click", () => overlay.remove());
  document.getElementById("force-join-recheck-btn").onclick = async () => {
    try {
      const status = await api("/api/force-join-status");
      if (!status.required || status.member) {
        notify("✅ عضویت شما تایید شد.");
        overlay.remove();
        if (onSuccess) onSuccess();
      } else {
        notify("هنوز عضو کانال نشده‌اید.");
      }
    } catch (e) {}
  };
}

function showTermsGate(text) {
  document.querySelectorAll(".terms-overlay").forEach((x) => x.remove());
  const overlay = document.createElement("div");
  overlay.className = "force-join-overlay terms-overlay";
  overlay.innerHTML = `
    <div class="card" style="max-width:420px;max-height:82vh;display:flex;flex-direction:column">
      <h3><span class="ic">📜</span>قوانین و مقررات</h3>
      <div style="white-space:pre-wrap;overflow:auto;line-height:1.9;text-align:start;margin:10px 0 14px;padding:12px;border-radius:14px;background:rgba(128,128,128,.08)">${escHtml(text)}</div>
      <button class="btn" id="terms-accept-btn">✅ می‌پذیرم و ادامه می‌دهم</button>
    </div>
  `;
  document.body.appendChild(overlay);
  document.getElementById("terms-accept-btn").onclick = async () => {
    const btn = document.getElementById("terms-accept-btn");
    btn.disabled = true;
    try {
      await api("/api/terms/accept", { method: "POST" });
      overlay.remove();
      bootstrapEntryGates();
    } catch (e) {
      notify("خطا: " + e.message);
      btn.disabled = false;
    }
  };
}

// حمایت از پروژه؛ پرداخت مبلغ دلخواه در Worker مرکزی NOWPayments
function renderDonate(body, d) {
  const e = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const L = d.labels;
  const progress = d.goal ? `
    <div style="display:flex;justify-content:space-between;gap:8px;margin:14px 0 6px">
      <span>${e(L.raised)}: <b dir="ltr">${e(d.raised_text)}</b></span>
      <span>${e(L.goal)}: <b dir="ltr">${e(d.goal_text)}</b></span>
    </div>
    <div role="progressbar" aria-valuenow="${Number(d.percent)}" aria-valuemin="0" aria-valuemax="100" style="height:14px;border-radius:99px;overflow:hidden;background:rgba(127,127,127,.25)">
      <div style="width:${Number(d.percent)}%;height:100%;background:linear-gradient(90deg,#22c55e,#14b8a6)"></div>
    </div>
    <div style="text-align:center;margin-top:6px">${Number(d.percent)}% ${d.percent >= 100 ? e(L.done) : ""}</div>`
    : `<p>${e(L.no_goal)}</p>`;
  body.innerHTML = `
    <div class="banner" style="width:min(460px,100%);max-height:80vh;overflow:auto;margin:0;background:var(--tg-theme-bg-color,#111827)">
      <button class="btn small outline" id="donate-close" style="width:auto;float:inline-end" aria-label="close">✕</button>
      <div class="banner-title">${e(d.title)}</div>
      <p>${e(d.description)}</p>
      ${progress}
      ${d.updated ? `<p style="opacity:.7;font-size:12px">${e(L.updated)}: <span dir="ltr">${e(d.updated)}</span></p>` : ""}
      ${d.donate_url
        ? `<a class="btn" href="${e(d.donate_url)}" target="_blank" rel="noopener noreferrer" style="display:block;text-align:center;text-decoration:none;margin:14px 0">${e(L.pay)}</a>`
        : `<p>${e(L.no_link)}</p>`}
      <button class="btn small outline" id="donate-refresh">${e(L.refresh)}</button>
    </div>`;
  body.querySelector("#donate-refresh").onclick = async () => {
    try { renderDonate(body, await api("/api/admin/donate?refresh=1")); } catch (_) { /* همان داده‌ی قبلی */ }
  };
  body.querySelector("#donate-close").onclick = () => body.remove();
}

async function initDonateFab() {
  if (TENANT_ID || document.getElementById("donate-fab")) return;
  let d;
  try {
    const check = await api("/api/admin/check");
    if (!check.is_admin || !["owner", "admin"].includes(check.admin_role)) return;
    d = await api("/api/admin/donate");
  } catch (_) {
    return;
  }
  if (document.getElementById("donate-fab")) return;
  const fab = document.createElement("button");
  fab.id = "donate-fab";
  fab.type = "button";
  fab.setAttribute("data-no-auto-translate", "");
  fab.textContent = d.labels.menu + (d.goal ? ` · ${d.percent}%` : "");
  fab.style.cssText = "position:fixed;left:14px;bottom:calc(92px + env(safe-area-inset-bottom));z-index:60;width:auto;border:0;border-radius:99px;padding:10px 14px;font:inherit;font-size:13px;font-weight:700;color:#fff;background:linear-gradient(135deg,#e11d48,#f97316);box-shadow:0 8px 24px rgba(225,29,72,.4)";
  fab.onclick = async () => {
    document.getElementById("donate-overlay")?.remove();
    const box = document.createElement("div");
    box.id = "donate-overlay";
    box.setAttribute("data-no-auto-translate", "");
    box.style.cssText = "position:fixed;inset:0;z-index:1000;display:flex;align-items:center;justify-content:center;padding:14px;background:rgba(0,0,0,.6)";
    box.onclick = (ev) => { if (ev.target === box) box.remove(); };
    document.body.appendChild(box);
    renderDonate(box, d);
    try { d = await api("/api/admin/donate"); if (box.isConnected) renderDonate(box, d); } catch (_) { /* همان داده‌ی قبلی */ }
  };
  document.body.appendChild(fab);
}

async function bootstrapEntryGates() {
  try {
    const join = await api("/api/force-join-status");
    if (join.required && !join.member) {
      showForceJoinGate(join, () => bootstrapEntryGates());
      return;
    }
    const terms = await api("/api/terms");
    if (terms.required && !terms.accepted) {
      showTermsGate(terms.text);
      return;
    }
  } catch (e) {
    // در صورت خطای موقت، خود اپ باز می‌شود و اکشن‌های حساس همچنان سمت سرور محافظت می‌شوند.
  }
  switchTab("home");
  initDonateFab();
}

// آپلود فایل (مولتی‌پارت) - بدون Content-Type دستی تا مرورگر boundary را ست کند
async function apiUpload(path, formData) {
  const res = await fetch(withTenant(path), {
    method: "POST",
    headers: { "X-Init-Data": initData },
    body: formData,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: "خطا" }));
    throw new Error(err.detail || "خطای ناشناخته");
  }
  return res.json();
}

function fmt(n) {
  return Number(n).toLocaleString("fa-IR");
}

function formatCardNumber(raw) {
  const digits = String(raw || "").replace(/\D/g, "");
  if (digits.length < 8) return raw || "----";
  return digits.replace(/(.{4})/g, "$1 ").trim();
}

function skeleton(rows = 3) {
  return `<div class="skeleton-block">${'<div class="skel"></div>'.repeat(rows)}</div>`;
}

function errorState(message) {
  return `<div class="state-msg error"><span class="ic">⚠</span>${message}</div>`;
}

// ---------------------------------------------------------------------------
// تب کانفیگ تست
// ---------------------------------------------------------------------------

async function renderTestConfig() {
  content.innerHTML = skeleton(1);
  try {
    const status = await api("/api/test-config");
    content.innerHTML = `
      <div class="eyebrow">کانفیگ تست</div>
      <div class="card" id="test-config-card">
        <h3><span class="ic">🧪</span>کانفیگ تست رایگان</h3>
        <p class="hint-text">یک کانفیگ محدود و رایگان برای امتحان کیفیت سرویس، فقط یک‌بار برای هر کاربر.</p>
        ${testConfigBody(status)}
      </div>
    `;
    const btn = document.getElementById("test-config-btn");
    if (btn) btn.onclick = () => claimTestConfig(btn);
    document.querySelectorAll(".test-config-plan-btn").forEach((b) => {
      b.onclick = () => claimTestConfig(b);
    });
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

function testConfigBody(status) {
  if (!status.enabled) return `<div class="state-msg"><span class="ic">◌</span>در حال حاضر کانفیگ تست غیرفعال است.</div>`;
  if (status.used) {
    if (!status.link) return `<div class="state-msg"><span class="ic">✅</span>شما کانفیگ تست خود را قبلاً دریافت کرده‌اید.</div>`;
    return `
      <div class="state-msg" style="padding:0 0 10px"><span class="ic">✅</span>کانفیگ تست شما</div>
      <div class="link-box">${status.link}</div>
      <div class="qr-row">
        <img src="https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=${encodeURIComponent(status.link)}" width="96" height="96" alt="QR" />
        <button class="btn small outline" onclick="navigator.clipboard.writeText('${status.link}');tg.HapticFeedback.notificationOccurred('success')">📋 کپی لینک</button>
      </div>
    `;
  }
  if (status.plans && status.plans.length) {
    if (status.plans.length === 1) {
      const p = status.plans[0];
      return `<button class="btn" id="test-config-btn" data-plan-id="${p.id}">دریافت کانفیگ تست رایگان (${p.amount_label})</button>`;
    }
    return `
      <div class="hint-text" style="margin-bottom:8px">یکی از مدل‌های زیر را انتخاب کنید:</div>
      <div style="display:flex;flex-direction:column;gap:8px">
        ${status.plans.map((p) => `<button class="btn outline test-config-plan-btn" data-plan-id="${p.id}">${p.name} (${p.amount_label})</button>`).join("")}
      </div>
    `;
  }
  if (status.available <= 0) return `<div class="state-msg"><span class="ic">◌</span>موجودی کانفیگ تست تمام شده است.</div>`;
  return `<button class="btn" id="test-config-btn">دریافت کانفیگ تست رایگان</button>`;
}

async function claimTestConfig(btn) {
  btn.disabled = true;
  btn.textContent = "در حال دریافت...";
  try {
    const body = btn.dataset.planId ? { plan_id: Number(btn.dataset.planId) } : {};
    const r = await api("/api/test-config/claim", { method: "POST", body: JSON.stringify(body) });
    const card = document.getElementById("test-config-card");
    card.innerHTML = `
      <h3><span class="ic">🧪</span>کانفیگ تست رایگان</h3>
      <div class="link-box">${r.link}</div>
      <div class="qr-row">
        <img src="https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=${encodeURIComponent(r.link)}" width="96" height="96" alt="QR" />
        <button class="btn small outline" onclick="navigator.clipboard.writeText('${r.link}');tg.HapticFeedback.notificationOccurred('success')">📋 کپی لینک</button>
      </div>
    `;
    tg.HapticFeedback.notificationOccurred("success");
  } catch (e) {
    notify("خطا: " + e.message);
    btn.disabled = false;
    btn.textContent = "دریافت کانفیگ تست رایگان";
  }
}

// ---------------------------------------------------------------------------
// تب زیرمجموعه‌گیری
// ---------------------------------------------------------------------------

async function renderReferral() {
  content.innerHTML = skeleton(1);
  try {
    const r = await api("/api/referral");
    if (!r.enabled) {
      content.innerHTML = `<div class="state-msg"><span class="ic">◌</span>زیرمجموعه‌گیری در حال حاضر غیرفعال است.</div>`;
      return;
    }
    const season = await api("/api/season").catch(() => null);
    content.innerHTML = `
      ${referralCard(r)}
      ${seasonCard(season)}
    `;
    const copyBtn = document.getElementById("copy-referral-btn");
    if (copyBtn) copyBtn.onclick = () => {
      navigator.clipboard.writeText(r.link);
      tg.HapticFeedback.notificationOccurred("success");
      notify("لینک دعوت کپی شد.");
    };
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب پشتیبانی (چت)
// ---------------------------------------------------------------------------

let supportPollTimer = null;
let supportLastId = 0;
let aiSupportSectionLastId = 0;
let supportSection = "ai"; // ai | chat | tickets
let ticketView = { level: "list" }; // list | thread

function renderSupport() {
  content.innerHTML = `
    <div class="segmented" id="support-section-tabs">
      <button class="seg-btn ${supportSection === "ai" ? "active" : ""}" data-section="ai">🤖 پشتیبانی هوشمند</button>
      <button class="seg-btn ${supportSection === "chat" ? "active" : ""}" data-section="chat">💬 گفتگوی زنده</button>
      <button class="seg-btn ${supportSection === "tickets" ? "active" : ""}" data-section="tickets">🎫 تیکت‌ها</button>
    </div>
    <div id="support-section-body"></div>
  `;
  document.querySelectorAll("#support-section-tabs .seg-btn").forEach((b) => {
    b.onclick = () => {
      clearInterval(supportPollTimer);
      supportSection = b.dataset.section;
      if (supportSection === "tickets") ticketView = { level: "list" };
      renderSupport();
    };
  });
  if (supportSection === "ai") renderAISupportChat();
  else if (supportSection === "chat") renderSupportChat();
  else renderTicketsSection();
}

function renderAISupportChat() {
  const body = document.getElementById("support-section-body");
  body.innerHTML = `
    <div class="chat-wrap">
      <div class="chat-messages" id="ai-chat-messages">${skeleton(2)}</div>
      <form class="chat-input-row" id="ai-chat-form">
        <input type="text" id="ai-chat-input" placeholder="سؤالت را برای پشتیبانی هوشمند بنویس..." autocomplete="off" />
        <button type="submit" class="chat-send-btn" aria-label="ارسال">
          <svg viewBox="0 0 24 24" fill="none"><path d="M4 12 20 4l-6 16-3-7-7-1Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>
        </button>
      </form>
    </div>
  `;

  const form = document.getElementById("ai-chat-form");
  const input = document.getElementById("ai-chat-input");
  form.onsubmit = async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    input.disabled = true;
    appendAIChatMessage({ sender: "user", message: text, created_at: new Date().toISOString() });
    try {
      const result = await api("/api/ai-support/messages", {
        method: "POST",
        body: JSON.stringify({ message: text }),
      });
      appendAIChatMessage({
        sender: "ai",
        message: result.message,
        created_at: new Date().toISOString(),
      });
      if (result.escalated) {
        notify("پیام شما برای پشتیبانی انسانی هم ارسال شد. 🙏");
      }
    } catch (e2) {
      notify("خطا: " + e2.message);
    } finally {
      input.disabled = false;
      input.focus();
    }
  };

  loadAISupportMessages();
}

async function loadAISupportMessages() {
  const box = document.getElementById("ai-chat-messages");
  if (!box) return;
  try {
    const msgs = await api("/api/ai-support/messages");
    box.innerHTML = "";
    if (!msgs.length) {
      box.innerHTML = `<div class="state-msg"><span class="ic">🤖</span>سلام! سوالت درباره خرید، سرویس، پرداخت یا اتصال را همینجا بپرس.</div>`;
      return;
    }
    msgs.forEach((m) => appendAIChatMessage(m));
  } catch (e) {
    box.innerHTML = `<div class="state-msg error">خطا در دریافت گفتگوی هوشمند.</div>`;
  }
}

function appendAIChatMessage(m) {
  const box = document.getElementById("ai-chat-messages");
  if (!box) return;
  if (box.querySelector(".state-msg")) box.innerHTML = "";
  const time = new Date(m.created_at).toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
  const bubble = document.createElement("div");
  bubble.className = `chat-bubble ${m.sender === "user" ? "mine" : "admin"}`;
  bubble.innerHTML = `<div class="chat-text"></div><div class="chat-time">${time}</div>`;
  bubble.querySelector(".chat-text").textContent = m.message;
  box.appendChild(bubble);
  box.scrollTop = box.scrollHeight;
}

let chatMetaState = { status: "open", ref_kind: null, ref_id: null, ref_label: "", priority: "medium" };
let chatMetaServices = [];

function renderChatMeta() {
  const meta = document.getElementById("chat-meta");
  if (!meta) return;
  const closed = chatMetaState.status === "closed";
  const current = chatMetaState.ref_kind && chatMetaState.ref_id ? `${chatMetaState.ref_kind}:${chatMetaState.ref_id}` : "";
  meta.innerHTML = `
    ${closed ? `<div class="card" style="margin-bottom:10px"><p class="hint-text" style="margin:0 0 8px">🔒 این گفتگو بسته شده است. با ارسال پیام جدید یا دکمه‌ی زیر دوباره باز می‌شود.</p><button class="btn small" id="chat-reopen-btn" style="width:auto">🔓 باز کردن مجدد گفتگو</button></div>` : ""}
    ${chatMetaServices.length ? `<select class="input" id="chat-service" style="margin-bottom:8px;direction:rtl;font-family:var(--font-body)">
      <option value="">📦 سرویس مرتبط با سؤال (اختیاری)</option>
      ${chatMetaServices.map((sv) => `<option value="${sv.kind}:${sv.id}" ${current === `${sv.kind}:${sv.id}` ? "selected" : ""}>${escHtml(sv.label)}</option>`).join("")}
    </select>` : ""}
    <select class="input" id="chat-priority" style="margin-bottom:8px;direction:rtl;font-family:var(--font-body)" aria-label="اولویت گفتگو">
      ${["high", "medium", "low"].map((k) => `<option value="${k}" ${(chatMetaState.priority || "medium") === k ? "selected" : ""}>🚦 اولویت: ${SUPPORT_PRIORITY_LABEL[k]}</option>`).join("")}
    </select>
    ${closed ? "" : `<button class="btn outline small" id="chat-close-btn" style="width:auto;margin-bottom:8px">🔒 بستن گفتگو</button>`}
  `;
  const prioSel = document.getElementById("chat-priority");
  if (prioSel) prioSel.onchange = () => { chatMetaState.priority = prioSel.value; };
  const reopen = document.getElementById("chat-reopen-btn");
  if (reopen) reopen.onclick = async () => {
    try { await api("/api/support/reopen", { method: "POST" }); chatMetaState.status = "open"; renderChatMeta(); } catch (e) { notify(e.message); }
  };
  const closeBtn = document.getElementById("chat-close-btn");
  if (closeBtn) closeBtn.onclick = async () => {
    if (!confirm("این گفتگو بسته شود؟ هر زمان پیام جدیدی بدهی دوباره باز می‌شود.")) return;
    try { await api("/api/support/close", { method: "POST" }); chatMetaState.status = "closed"; renderChatMeta(); } catch (e) { notify(e.message); }
  };
}

async function loadChatMeta() {
  try {
    const [st, services] = await Promise.all([api("/api/support/state"), api("/api/support/services")]);
    chatMetaState = st;
    chatMetaServices = services || [];
  } catch (e) { return; }
  renderChatMeta();
}

function renderSupportChat() {
  const body = document.getElementById("support-section-body");
  body.innerHTML = `
    <div id="chat-meta"></div>
    <div class="chat-wrap">
      <div class="chat-messages" id="chat-messages">${skeleton(2)}</div>
      <form class="chat-input-row" id="chat-form">
        <input type="text" id="chat-input" placeholder="پیام خود را بنویسید..." autocomplete="off" />
        <button type="submit" class="chat-send-btn" aria-label="ارسال">
          <svg viewBox="0 0 24 24" fill="none"><path d="M4 12 20 4l-6 16-7-1Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>
        </button>
      </form>
    </div>
  `;

  const form = document.getElementById("chat-form");
  const input = document.getElementById("chat-input");
  form.onsubmit = async (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    const optimisticBubble = appendChatMessage({ sender: "user", message: text, created_at: new Date().toISOString() }, true);
    const payload = { message: text };
    const prioSel = document.getElementById("chat-priority");
    if (prioSel && prioSel.value) payload.priority = prioSel.value;
    const svcSel = document.getElementById("chat-service");
    if (svcSel && svcSel.value) {
      const [kind, id] = svcSel.value.split(":");
      payload.service_kind = kind;
      payload.service_id = Number(id);
    }
    try {
      const sent = await api("/api/support/messages", { method: "POST", body: JSON.stringify(payload) });
      adoptChatMessageId(document.getElementById("chat-messages"), optimisticBubble, sent && sent.id, (id) => { supportLastId = Math.max(supportLastId, id); });
      if (chatMetaState.status === "closed") { chatMetaState.status = "open"; renderChatMeta(); }
    } catch (e2) {
      notify("خطا: " + e2.message);
    }
  };
  loadChatMeta();

  supportLastId = 0;
  document.getElementById("chat-messages").innerHTML = "";
  loadSupportMessages(true);
  clearInterval(supportPollTimer);
  supportPollTimer = setInterval(() => loadSupportMessages(false), 4000);
}

async function loadSupportMessages(initial) {
  try {
    const msgs = await api(`/api/support/messages?since_id=${supportLastId}`);
    if (initial && msgs.length === 0) {
      document.getElementById("chat-messages").innerHTML =
        `<div class="state-msg"><span class="ic">💬</span>سوالی دارید؟ همینجا بنویسید تا پشتیبانی پاسخ دهد.</div>`;
    }
    msgs.forEach((m) => appendChatMessage(m, false));
  } catch (e) {
    // در پس‌زمینه صامت
  }
}

function appendChatMessage(m, isOptimistic) {
  const box = document.getElementById("chat-messages");
  if (!box) return null;
  if (m.id && box.querySelector(`[data-mid="${m.id}"]`)) return null;
  if (box.querySelector(".state-msg")) box.innerHTML = "";
  if (m.id) supportLastId = Math.max(supportLastId, m.id);
  const time = new Date(m.created_at).toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
  const bubble = document.createElement("div");
  bubble.className = `chat-bubble ${m.sender === "user" ? "mine" : "admin"}`;
  bubble.innerHTML = `<div class="chat-text"></div><div class="chat-time">${time}</div>`;
  bubble.querySelector(".chat-text").textContent = m.message;
  if (m.id) bubble.dataset.mid = String(m.id);
  box.appendChild(bubble);
  box.scrollTop = box.scrollHeight;
  return bubble;
}

// ---------------------------------------------------------------------------
// تیکت‌ها (بخش دوم تب پشتیبانی)
// ---------------------------------------------------------------------------

const TICKET_STATUS_LABEL = { open: "🟡 در انتظار پاسخ", answered: "🟢 پاسخ داده‌شده", closed: "⚪️ بسته‌شده" };
const SUPPORT_PRIORITY_LABEL = { high: "🔴 زیاد", medium: "🟡 متوسط", low: "🟢 کم" };
function supportPriorityOptions(sel) {
  return ["high", "medium", "low"].map((k) => `<option value="${k}" ${k === sel ? "selected" : ""}>${SUPPORT_PRIORITY_LABEL[k]}</option>`).join("");
}

async function renderTicketsSection() {
  const body = document.getElementById("support-section-body");
  body.innerHTML = skeleton(2);
  try {
    if (ticketView.level === "list") await renderTicketsList(body);
    else await renderTicketThread(body);
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

async function renderTicketsList(body) {
  const tickets = await api("/api/tickets");
  body.innerHTML = `
    <div class="card">
      ${tickets.length === 0 ? `<div class="hint-text" style="margin:0">هنوز تیکتی ثبت نکرده‌ای.</div>` : tickets.map((t) => `
        <div class="admin-list-row" data-open-ticket="${t.id}" style="cursor:pointer">
          <div class="admin-list-row-main">
            <span>${t.subject}</span>
            <span class="hint-text" style="margin:0">${TICKET_STATUS_LABEL[t.status] || t.status} · ${SUPPORT_PRIORITY_LABEL[t.priority] || SUPPORT_PRIORITY_LABEL.medium}</span>
          </div>
        </div>
      `).join("")}
    </div>
    <button class="btn" id="new-ticket-btn">🎫 ثبت تیکت جدید</button>
    <div class="card" id="new-ticket-form" style="display:none;margin-top:12px">
      <select class="input" id="new-ticket-dept" style="display:none"></select>
      <div id="new-ticket-dept-btns" style="display:none;flex-wrap:wrap;gap:8px;margin-bottom:8px"></div>
      <select class="input" id="new-ticket-service" style="display:none;margin-bottom:8px;direction:rtl;font-family:var(--font-body)"></select>
      <select class="input" id="new-ticket-priority" style="margin-bottom:8px;direction:rtl;font-family:var(--font-body)" aria-label="اولویت تیکت">
        ${["high", "medium", "low"].map((k) => `<option value="${k}" ${k === "medium" ? "selected" : ""}>🚦 اولویت: ${SUPPORT_PRIORITY_LABEL[k]}</option>`).join("")}
      </select>
      <input class="input" id="new-ticket-subject" type="text" placeholder="موضوع تیکت" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:8px" />
      <textarea class="input" id="new-ticket-message" rows="4" placeholder="توضیح مشکل یا سوال خود را بنویس..." style="direction:rtl;text-align:right;font-family:var(--font-body)"></textarea>
      <button class="btn" id="new-ticket-submit" style="margin-top:8px">ارسال تیکت</button>
    </div>
  `;
  body.querySelectorAll("[data-open-ticket]").forEach((el) => {
    el.onclick = () => {
      ticketView = { level: "thread", ticketId: Number(el.dataset.openTicket) };
      renderTicketsSection();
    };
  });
  document.getElementById("new-ticket-btn").onclick = async () => {
    document.getElementById("new-ticket-form").style.display = "";
    // دسته‌بندی‌ها (قابل ویرایش از پنل وب) و سرویس‌های خریداری‌شده برای اشاره‌ی اختیاری
    try {
      const [deps, services] = await Promise.all([api("/api/tickets/departments"), api("/api/support/services")]);
      const deptSel = document.getElementById("new-ticket-dept");
      if (deptSel && deps.length) {
        deptSel.innerHTML = deps.map((d) => `<option value="${d.id}">${escHtml(d.emoji || "🧩")} ${escHtml(d.name)}</option>`).join("");
        const deptBtns = document.getElementById("new-ticket-dept-btns");
        const paintDept = () => deptBtns.querySelectorAll("button[data-dept]").forEach((b) => {
          const on = b.dataset.dept === deptSel.value;
          b.style.opacity = on ? "1" : "0.6";
          b.style.boxShadow = on ? "0 0 0 2px var(--cyan, #22d3ee)" : "none";
        });
        deptBtns.innerHTML = deps.map((d) => {
          return `<button type="button" class="btn" data-dept="${d.id}" style="width:auto;flex:1 1 40%;${tintStyle(d.button_color)}">${escHtml(d.emoji || "🧩")} ${escHtml(d.name)}</button>`;
        }).join("");
        deptBtns.querySelectorAll("button[data-dept]").forEach((b) => b.addEventListener("click", () => {
          deptSel.value = b.dataset.dept;
          paintDept();
        }));
        deptBtns.style.display = "flex";
        paintDept();
      }
      const svcSel = document.getElementById("new-ticket-service");
      if (svcSel && services.length) {
        svcSel.innerHTML = `<option value="">📦 سرویس مرتبط (اختیاری)</option>` +
          services.map((sv) => `<option value="${sv.kind}:${sv.id}">${escHtml(sv.label)}</option>`).join("");
        svcSel.style.display = "";
      }
    } catch (e) { /* فرم بدون این گزینه‌ها هم کار می‌کند */ }
  };
  document.getElementById("new-ticket-submit").onclick = async () => {
    const subject = document.getElementById("new-ticket-subject").value.trim();
    const message = document.getElementById("new-ticket-message").value.trim();
    if (!subject || !message) { notify("موضوع و متن پیام الزامی است."); return; }
    const payload = { subject, message, priority: document.getElementById("new-ticket-priority").value || "medium" };
    const deptSel = document.getElementById("new-ticket-dept");
    if (deptSel && deptSel.value) payload.department_id = Number(deptSel.value);
    const svcSel = document.getElementById("new-ticket-service");
    if (svcSel && svcSel.value) {
      const [kind, id] = svcSel.value.split(":");
      payload.service_kind = kind;
      payload.service_id = Number(id);
    }
    try {
      const t = await api("/api/tickets", { method: "POST", body: JSON.stringify(payload) });
      tg.HapticFeedback.notificationOccurred("success");
      ticketView = { level: "thread", ticketId: t.id };
      renderTicketsSection();
    } catch (e) { notify(e.message); }
  };
}

let ticketThreadLastId = 0;

async function renderTicketThread(body) {
  const { ticketId } = ticketView;
  const data = await api(`/api/tickets/${ticketId}/messages`);
  const { ticket, messages } = data;
  ticketThreadLastId = messages.length ? messages[messages.length - 1].id : 0;
  const closed = ticket.status === "closed";
  body.innerHTML = `
    <button class="btn outline small" id="back-to-tickets" style="width:auto;margin-bottom:12px">→ بازگشت به لیست تیکت‌ها</button>
    <div class="eyebrow" style="margin-top:0">${ticket.subject} <span class="hint-text" style="margin-right:6px">${TICKET_STATUS_LABEL[ticket.status] || ""}</span></div>
    <div class="hint-text" style="margin-top:0">🚦 اولویت: ${SUPPORT_PRIORITY_LABEL[ticket.priority] || SUPPORT_PRIORITY_LABEL.medium}</div>
    ${ticket.ref_label ? `<div class="hint-text" style="margin-top:0">📦 سرویس: ${escHtml(ticket.ref_label)}</div>` : ""}
    <div class="chat-wrap">
      <div class="chat-messages" id="ticket-messages"></div>
      ${closed
        ? `<p class="hint-text" style="text-align:center">این تیکت بسته شده است.</p>
           <button class="btn small" id="reopen-ticket-btn" style="width:auto;margin:0 auto">🔓 باز کردن مجدد تیکت</button>`
        : `<form class="chat-input-row" id="ticket-form">
            <input type="text" id="ticket-input" placeholder="پاسخ خود را بنویسید..." autocomplete="off" />
            <button type="submit" class="chat-send-btn" aria-label="ارسال">
              <svg viewBox="0 0 24 24" fill="none"><path d="M4 12 20 4l-6 16-3-7-7-1Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>
            </button>
          </form>
          <button class="btn outline small" id="close-ticket-btn" style="width:auto;margin-top:8px">بستن این تیکت</button>`}
    </div>
  `;
  document.getElementById("back-to-tickets").onclick = () => {
    ticketView = { level: "list" };
    renderTicketsSection();
  };
  const box = document.getElementById("ticket-messages");
  if (messages.length === 0) {
    box.innerHTML = `<div class="state-msg"><span class="ic">🎫</span>پیامی هنوز ثبت نشده.</div>`;
  }
  messages.forEach((m) => {
    if (box.querySelector(".state-msg")) box.innerHTML = "";
    const time = new Date(m.created_at).toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
    const bubble = document.createElement("div");
    bubble.className = `chat-bubble ${m.sender === "user" ? "mine" : "admin"}`;
    bubble.innerHTML = `<div class="chat-text"></div><div class="chat-time">${time}</div>`;
    bubble.querySelector(".chat-text").textContent = m.message;
    box.appendChild(bubble);
  });
  box.scrollTop = box.scrollHeight;

  const reopenBtn = document.getElementById("reopen-ticket-btn");
  if (reopenBtn) reopenBtn.onclick = async () => {
    try {
      await api(`/api/tickets/${ticketId}/reopen`, { method: "POST" });
      renderTicketsSection();
    } catch (e) { notify(e.message); }
  };

  if (!closed) {
    const form = document.getElementById("ticket-form");
    const input = document.getElementById("ticket-input");
    form.onsubmit = async (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      const time = new Date().toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
      const bubble = document.createElement("div");
      bubble.className = "chat-bubble mine";
      bubble.innerHTML = `<div class="chat-text"></div><div class="chat-time">${time}</div>`;
      bubble.querySelector(".chat-text").textContent = text;
      box.appendChild(bubble);
      box.scrollTop = box.scrollHeight;
      try {
        await api(`/api/tickets/${ticketId}/messages`, { method: "POST", body: JSON.stringify({ message: text }) });
      } catch (e2) {
        notify("خطا: " + e2.message);
      }
    };
    document.getElementById("close-ticket-btn").onclick = async () => {
      if (!confirm("این تیکت بسته شود؟")) return;
      try {
        await api(`/api/tickets/${ticketId}/close`, { method: "POST" });
        renderTicketsSection();
      } catch (e) { notify(e.message); }
    };
  }
}

// ---------------------------------------------------------------------------
// تب خانه
// ---------------------------------------------------------------------------
// آیکون‌های خطی (outline) برای گرید دسترسی سریع — هم‌راستا با آیکون‌های نوار پایین
const ICON_STORE = `<svg viewBox="0 0 24 24" fill="none"><path d="M4 8h16l-1.2 10.2a2 2 0 0 1-2 1.8H7.2a2 2 0 0 1-2-1.8L4 8Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M8 8V6a4 4 0 0 1 8 0v2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`;
const ICON_SHIELD = `<svg viewBox="0 0 24 24" fill="none"><path d="M12 2 4 6v6c0 5 3.4 8.7 8 10 4.6-1.3 8-5 8-10V6l-8-4Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/><path d="M9.5 12.2 11.3 14l3.2-4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const ICON_WALLET = `<svg viewBox="0 0 24 24" fill="none"><rect x="3.5" y="6" width="17" height="12.5" rx="2.2" stroke="currentColor" stroke-width="1.8"/><path d="M3.5 10h17" stroke="currentColor" stroke-width="1.8"/><circle cx="16.5" cy="14.2" r="1.3" fill="currentColor"/></svg>`;
const ICON_PROFILE = `<svg viewBox="0 0 24 24" fill="none"><circle cx="12" cy="8" r="3.4" stroke="currentColor" stroke-width="1.8"/><path d="M5 19.5c0-3.6 3.1-6.2 7-6.2s7 2.6 7 6.2" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`;
const ICON_SUPPORT = `<svg viewBox="0 0 24 24" fill="none"><path d="M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7A2.5 2.5 0 0 1 17.5 16H10l-4 3.5V16H6.5A2.5 2.5 0 0 1 4 13.5v-7Z" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
const ICON_REFERRAL = `<svg viewBox="0 0 24 24" fill="none"><circle cx="9" cy="8.5" r="2.7" stroke="currentColor" stroke-width="1.8"/><path d="M4 19c0-3 2.3-5 5-5s5 2 5 5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><circle cx="17" cy="7.5" r="2.1" stroke="currentColor" stroke-width="1.8"/><path d="M15.5 13c2.2.3 3.8 2 3.8 4.5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`;
const ICON_TEST = `<svg viewBox="0 0 24 24" fill="none"><path d="M9 3h6M10 3v6.5L5.5 18a2 2 0 0 0 1.8 3h9.4a2 2 0 0 0 1.8-3L14 9.5V3" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/><path d="M8 15h8" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>`;

function setHeaderWallet(amount) {
  const el = document.getElementById("header-wallet-amount");
  if (el) el.textContent = `${fmt(amount)} تومان`;
}

function promoSlides({ me, expiring, referralLink, customBanners }) {
  // همه‌ی اسلایدها (از جمله «انقضای سرویس» و «دعوت دوستان») از پنل ادمین > ظاهر > بنرها
  // قابل ویرایش‌اند. دو اسلاید خودکار (kind = expiry / referral) فقط وقتی شرطشان برقرار
  // باشد نمایش داده می‌شوند؛ در متن توضیحِ انقضا، {n} با تعداد سرویس‌ها جایگزین می‌شود.
  const slides = [];
  (customBanners || []).forEach((b) => {
    if (b.kind === "expiry") {
      if (!(expiring && expiring.length > 0)) return;
      slides.push({ ...b, sub: String(b.sub || "").replace("{n}", expiring.length) });
    } else if (b.kind === "referral") {
      if (!referralLink) return;
      slides.push(b);
    } else {
      slides.push(b);
    }
  });
  if (slides.length === 0) {
    slides.push({
      bg: "linear-gradient(120deg, #0d1a12, #123a20 55%, #17532c)",
      icon: "🛒",
      title: "خرید سرویس جدید!",
      sub: "سرویس مورد نظرتو انتخاب کن و در چند ثانیه فعالش کن!",
      cta: "شروع خرید",
      nav: "store",
    });
  }
  return slides;
}

function renderPromoCarousel(slides) {
  return `
    <div class="promo-carousel">
      <div class="promo-track" id="promo-track">
        ${slides.map((s) => {
          const bgStyle = s.image ? `url('${s.image}') center/cover no-repeat` : s.bg;
          return `
          <div class="promo-slide ${s.image && s.image_only ? "promo-slide-image-only" : ""}" data-nav="${s.nav}" style="--promo-bg:${bgStyle}">
            ${s.image && s.image_only ? "" : `
            <div class="promo-slide-body">
              <div class="promo-slide-title">${s.title}</div>
              <div class="promo-slide-sub">${s.sub}</div>
              <div class="promo-slide-cta">‹ ${s.cta}</div>
            </div>
            <div class="promo-slide-icon">${s.icon}</div>
            `}
          </div>
        `;
        }).join("")}
      </div>
      ${slides.length > 1 ? `<div class="promo-dots">${slides.map((_, i) => `<span class="${i === 0 ? "active" : ""}"></span>`).join("")}</div>` : ""}
    </div>
  `;
}

function wirePromoCarousel(root) {
  const track = root.querySelector("#promo-track");
  if (!track) return;
  track.querySelectorAll(".promo-slide[data-nav]").forEach((el) => {
    el.onclick = () => switchTab(el.dataset.nav);
  });
  const dots = root.querySelectorAll(".promo-dots span");
  if (!dots.length) return;
  track.addEventListener("scroll", () => {
    const idx = Math.round(track.scrollLeft / track.clientWidth);
    dots.forEach((d, i) => d.classList.toggle("active", i === idx));
  }, { passive: true });
}

async function renderResellerHome() {
  content.innerHTML = skeleton(3);
  try {
    const data = await api('/api/reseller/overview');
    const t = data.tier || {};
    const vip = !!(t.panel_analytics !== undefined ? t.panel_analytics : t.premium);
    const discounts = !!(t.panel_discounts !== undefined ? t.panel_discounts : vip);
    const sales = data.sales || {};
    const supply = data.supply || {};
    setHeaderWallet((await api('/api/me')).wallet_credit);
    content.innerHTML = `
      <div class="reseller-mini-hero" data-discounts="${discounts ? '1' : '0'}">
        <div class="reseller-mini-kicker">SHOPVPN · ${vip ? 'VIP COMMAND' : 'OPERATIONS'}</div>
        <div class="reseller-mini-title"><span class="tier-icon">${t.icon || (vip ? '💎' : '🥇')}</span><h2>مرکز نمایندگی ${escHtml(t.title || (vip ? 'VIP' : 'طلایی'))}</h2></div>
        <p class="reseller-mini-sub">${vip ? 'فروش، مصرف اعتبار و سرویس‌های نمایندگی را از همین‌جا کنترل کن.' : 'مدیریت سریع فروش و موجودی نمایندگی.'}</p>
      </div>
      <div class="reseller-mini-kpis">
        <div class="reseller-mini-kpi"><span>فروش تاییدشده</span><strong>${fmt(sales.revenue_toman || 0)}</strong><small>تومان</small></div>
        <div class="reseller-mini-kpi"><span>سفارش موفق</span><strong>${fmt(sales.paid_orders || 0)}</strong><small>سفارش</small></div>
        <div class="reseller-mini-kpi"><span>سرویس ساخته‌شده</span><strong>${fmt(sales.configs_created || 0)}</strong><small>سرویس</small></div>
        <div class="reseller-mini-kpi"><span>${vip ? 'حجم مصرف‌شده' : 'اعتبار نمایندگی'}</span><strong>${fmt(vip ? (sales.volume_sold_gb || 0) : (supply.credit_gb || 0))}</strong><small>${vip ? 'GB' : 'GB اعتبار'}</small></div>
      </div>
      <div class="eyebrow">دسترسی سریع</div>
      <div class="reseller-mini-actions">
        <button class="reseller-mini-action" data-mini-go="services"><b>🛡 سرویس‌های من</b><span>سرویس‌های ساخته‌شده را ببین</span></button>
        <button class="reseller-mini-action" data-mini-go="store"><b>🛒 فروشگاه</b><span>خرید و مدیریت محصولات</span></button>
        <button class="reseller-mini-action" data-mini-go="profile"><b>👤 حساب</b><span>اطلاعات و موجودی حساب</span></button>
        <button class="reseller-mini-action" data-mini-go="support"><b>💬 پشتیبانی</b><span>ارتباط با پشتیبانی</span></button>
      </div>
      <div class="eyebrow" style="margin-top:18px">${vip ? 'موجودی و مصرف' : 'موجودی محصول'}</div>
      <div class="card">
        ${supply.model === 'hybrid' ? (data.inventory || []).map(x => `<div class="stat-row"><span>${escHtml(x.name || 'محصول')}</span><b>${fmt(x.qty)}</b></div>`).join('') : ''}
        ${supply.model === 'fixed_product'
          ? ((data.inventory || []).map(x => `<div class="list-row"><div class="list-row-main"><div class="list-row-ic line">📦</div><div class="list-row-text"><div class="list-row-title">${escHtml(x.name || 'محصول')}</div><div class="list-row-sub">موجودی باقی‌مانده</div></div></div><b>${fmt(x.qty)}</b></div>`).join('') || `<div class="state-msg"><span class="ic">◌</span>موجودی محصولی باقی نمانده است.</div>`)
          : `<div class="stat-row"><span>اعتبار حجمی</span><b>${fmt(supply.credit_gb || 0)} GB</b></div><div class="stat-row"><span>حجم مصرف‌شده</span><b>${fmt(sales.volume_sold_gb || 0)} GB</b></div>`}
      </div>`;
    content.querySelectorAll('[data-mini-go]').forEach(el => el.onclick = () => switchTab(el.dataset.miniGo));
  } catch (e) { content.innerHTML = errorState(e.message); }
}

function homeTileIcon(icons, key, fallbackHtml) {
  const v = icons && icons[key];
  if (!v) return fallbackHtml;
  if (v.startsWith("data:image/")) return `<img class="q-img" src="${escHtml(v)}" alt="" />`;
  return `<span class="q-emoji">${escHtml(v)}</span>`;
}

function openHomeLink(url) {
  if (/^https?:\/\/(t|telegram)\.me\//i.test(url) && typeof tg.openTelegramLink === "function") {
    tg.openTelegramLink(url);
  } else if (/^https?:\/\//i.test(url) && typeof tg.openLink === "function") {
    tg.openLink(url);
  } else {
    window.open(url, "_blank");
  }
}

async function openCustomHomeButton(el) {
  if (el.dataset.busy) return;
  el.dataset.busy = "1";
  try {
    const r = await api(`/api/custom-buttons/${el.dataset.cm}/click`, { method: "POST" });
    if (r.kind === "url") {
      openHomeLink(r.url);
    } else {
      tg.HapticFeedback.notificationOccurred("success");
      notify("پیام در چت ربات برایتان ارسال شد.");
    }
  } catch (e) {
    notify(e.message);
  } finally {
    delete el.dataset.busy;
  }
}

async function renderHome() {
  content.innerHTML = skeleton(3);
  try {
    const [me, orders, customConfigs, expiring, referral, customBanners, testStatus, homeCfg] = await Promise.all([
      api("/api/me"),
      api("/api/orders"),
      api("/api/custom-configs").catch(() => []),
      api("/api/expiring").catch(() => []),
      api("/api/referral").catch(() => null),
      api("/api/banners").catch(() => []),
      api("/api/test-config").catch(() => null),
      api("/api/home-config").catch(() => ({ icons: {}, buttons: [] })),
    ]);
    const homeIcons = (homeCfg && homeCfg.icons) || {};
    const homeCustomBtns = (homeCfg && homeCfg.buttons) || [];
    // دکمه‌ی دریافت اشتراک تست فقط وقتی نمایش داده می‌شود که قابل دریافت باشد
    // (فعال، هنوز دریافت نشده، و پلن یا موجودی تست وجود دارد).
    const canClaimTest = !!(testStatus && testStatus.enabled && !testStatus.used &&
      ((testStatus.plans && testStatus.plans.length) || testStatus.available > 0));
    const homeTileHtml = {
      store: `<div class="quick-item" data-nav="store"><span class="q-label">خرید سرویس جدید</span><span class="q-ic">${homeTileIcon(homeIcons, "store", ICON_STORE)}</span></div>`,
      services: `<div class="quick-item" data-nav="services"><span class="q-label">سرویس‌های من</span><span class="q-ic">${homeTileIcon(homeIcons, "services", ICON_SHIELD)}</span></div>`,
      wallet: `<div class="quick-item" data-nav="wallet"><span class="q-label">کیف پول</span><span class="q-ic">${homeTileIcon(homeIcons, "wallet", ICON_WALLET)}</span></div>`,
      profile: `<div class="quick-item" data-nav="profile"><span class="q-label">حساب کاربری</span><span class="q-ic">${homeTileIcon(homeIcons, "profile", ICON_PROFILE)}</span></div>`,
      test: canClaimTest ? `<div class="quick-item full" data-nav="test"><span class="q-label">🧪 دریافت اشتراک تست رایگان</span><span class="q-ic" style="font-size:20px">${homeTileIcon(homeIcons, "test", "🎁")}</span></div>` : "",
      support: `<div class="quick-item full" data-nav="support"><span class="q-label">پشتیبانی</span><span class="q-ic">${homeTileIcon(homeIcons, "support", ICON_SUPPORT)}</span></div>`,
      reseller: me.is_reseller_owner ? `<div class="quick-item full" data-nav="reseller"><span class="q-label">${me.reseller?.icon || '🥇'} مرکز نمایندگی ${escHtml(me.reseller?.title || 'نمایندگی')}</span><span class="q-ic">${homeTileIcon(homeIcons, "reseller", "🛡️")}</span></div>` : "",
    };
    homeCustomBtns.forEach((b, i) => {
      homeTileHtml["cm:" + b.id] = `<div class="quick-item${homeCustomBtns.length % 2 === 1 && i === homeCustomBtns.length - 1 ? " full" : ""}" data-cm="${b.id}"><span class="q-label">${escHtml(b.title)}</span><span class="q-ic">${homeTileIcon(homeIcons, "cm:" + b.id, b.kind === "url" ? "🔗" : "💬")}</span></div>`;
    });
    // ترتیب کاشی‌ها از چیدمان منوی اصلی ربات می‌آید (قابل تغییر در ربات، پنل وب و ادمین مینی‌اپ)
    const homeTileOrder = (homeCfg && Array.isArray(homeCfg.order) && homeCfg.order.length)
      ? homeCfg.order : ["store", "services", "wallet", "profile", "test", "support", "reseller", ...homeCustomBtns.map((b) => "cm:" + b.id)];
    let homeTilesHtml = homeTileOrder.map((k) => homeTileHtml[k] || "").join("");
    // چیدمان ردیفی سفارشی ربات: هر ردیف دوتا‌دوتا چیده می‌شود و کاشی تنها تمام‌عرض می‌شود
    if (homeCfg && Array.isArray(homeCfg.rows) && homeCfg.rows.length) {
      const setFull = (html, full) => html.replace(/class="quick-item(?: full)?"/, `class="quick-item${full ? " full" : ""}"`);
      homeTilesHtml = homeCfg.rows.map((row) => {
        const present = row.filter((k) => homeTileHtml[k]);
        const out = [];
        for (let i = 0; i < present.length; i += 2) {
          const pair = present.slice(i, i + 2);
          pair.forEach((k) => out.push(setFull(homeTileHtml[k], pair.length === 1)));
        }
        return out.join("");
      }).join("");
    }
    homeTilesHtml += `<div class="quick-item full" data-nav="game"><span class="q-label">🎮 بازی پین‌بال</span><span class="q-ic" style="font-size:20px">🕹</span></div>`;
    setHeaderWallet(me.wallet_credit);
    const active = orders.filter((o) => o.status === "approved" && !o.is_custom_config);
    const customCards = customConfigs.map((c) => ({
      id: `cc-${c.id}`,
      product_name: `🛠 کانفیگ شخصی «${c.username}» (${c.volume_gb} گیگ / ${c.duration_days} روز)`,
      quantity: 1,
      status: "approved",
      link: c.subscription_url,
      links: c.subscription_url ? [c.subscription_url] : [],
      expires_at: c.expires_at || null,
      start_on_first_use: !!c.start_on_first_use,
    }));
    const allActive = [...active, ...customCards];

    const adminTabBtn = document.getElementById("admin-tab-btn");
    if (adminTabBtn) adminTabBtn.style.display = me.is_admin ? "" : "none";
    const resellerTabBtn = document.getElementById("reseller-tab-btn");
    if (resellerTabBtn) resellerTabBtn.style.display = me.is_reseller_owner ? "" : "none";
    if (me.is_reseller_owner && me.reseller) {
      document.documentElement.classList.add('reseller-owner');
      const resTier = me.reseller;
      const isVipTier = !!(resTier.panel_analytics !== undefined ? resTier.panel_analytics : resTier.premium);
      document.documentElement.classList.toggle('tier-vip', isVipTier);
      document.documentElement.classList.toggle('tier-gold', !isVipTier);
      document.documentElement.classList.toggle('tier-discounts', !!(resTier.panel_discounts !== undefined ? resTier.panel_discounts : isVipTier));
    }

    const slides = promoSlides({ me, expiring, referralLink: referral && referral.link, customBanners });

    content.innerHTML = `
      <div class="home-greet">
        <h1>👋 سلام ${me.first_name}</h1>
        <p>خوش آمدی</p>
      </div>

      ${renderPromoCarousel(slides)}

      <div class="eyebrow">دسترسی سریع</div>
      <div class="quick-grid">
        ${homeTilesHtml}
      </div>

      <div class="eyebrow">سرویس‌های من</div>
      <div class="card">
        ${allActive.length === 0
          ? `<div class="state-msg"><span class="ic">◌</span>هنوز سرویسی ندارید.<br><span style="font-size:11.5px">از فروشگاه یک سرویس بخرید تا اینجا نمایش داده شود.</span></div>`
          : allActive.map(serviceCompactRow).join("")}
      </div>
    `;
    content.querySelectorAll(".quick-item[data-nav]").forEach((el) => {
      el.onclick = () => switchTab(el.dataset.nav);
    });
    content.querySelectorAll(".quick-item[data-cm]").forEach((el) => {
      el.onclick = () => openCustomHomeButton(el);
    });
    wirePromoCarousel(content);
    content.querySelectorAll("[data-svc-row]").forEach((el) => {
      el.onclick = () => openServiceDetail(el.dataset.svcRow);
    });
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب پروفایل
// ---------------------------------------------------------------------------
async function renderProfile() {
  content.innerHTML = skeleton(3);
  try {
    const [me, orders, customConfigs, referral] = await Promise.all([
      api("/api/me"),
      api("/api/orders"),
      api("/api/custom-configs").catch(() => []),
      api("/api/referral").catch(() => ({ enabled: true })),
    ]);
    setHeaderWallet(me.wallet_credit);
    const active = orders.filter((o) => o.status === "approved" && !o.is_custom_config);
    const activeCustom = customConfigs.filter((c) => !c.expires_at || new Date(c.expires_at) > new Date());
    const activeCount = active.length + activeCustom.length;

    const tgUser = (tg.initDataUnsafe && tg.initDataUnsafe.user) || {};
    const username = me.username || tgUser.username || "";
    const photoUrl = tgUser.photo_url || "";
    const initial = (me.first_name || "؟").trim().charAt(0).toUpperCase();

    content.innerHTML = `
      <div class="card profile-hero">
        <div class="profile-avatar-wrap">
          <div class="profile-avatar">${photoUrl ? `<img src="${photoUrl}" alt="" />` : initial}</div>
        </div>
        <div class="profile-name">${me.first_name || ""}</div>
        ${username ? `<div class="profile-meta-row" id="copy-username"><span>📋</span>@${username}</div>` : ""}
        <div class="profile-meta-row" id="copy-userid"><span>📋</span>شناسه: ${me.telegram_id}</div>

        <div class="profile-info-grid">
          <div class="stat-card"><div class="stat-num">${fmt(activeCount)}</div><div class="stat-label">سرویس فعال</div></div>
          <div class="stat-card"><div class="stat-num">${fmt(me.wallet_credit)}</div><div class="stat-label">موجودی کیف پول</div></div>
          <div class="profile-info-row"><span>تاریخ عضویت</span><b>${me.joined_at ? toJalaliStr(me.joined_at) : "-"}</b></div>
        </div>
      </div>

      <div class="card">
        <div class="list-row" data-nav="wallet">
          <div class="list-row-main">
            <div class="list-row-ic line">${ICON_WALLET}</div>
            <div class="list-row-text"><div class="list-row-title">کیف پول و افزایش موجودی</div></div>
          </div>
          <span class="list-row-chev">‹</span>
        </div>
        <div class="list-row" data-nav="services">
          <div class="list-row-main">
            <div class="list-row-ic line">${ICON_SHIELD}</div>
            <div class="list-row-text"><div class="list-row-title">سرویس‌های من</div></div>
          </div>
          <span class="list-row-chev">‹</span>
        </div>
        ${referral.enabled ? `
        <div class="list-row" data-nav="referral">
          <div class="list-row-main">
            <div class="list-row-ic line">${ICON_REFERRAL}</div>
            <div class="list-row-text"><div class="list-row-title">زیرمجموعه‌گیری</div></div>
          </div>
          <span class="list-row-chev">‹</span>
        </div>` : ""}
        <div class="list-row" data-nav="test">
          <div class="list-row-main">
            <div class="list-row-ic line">${ICON_TEST}</div>
            <div class="list-row-text"><div class="list-row-title">دریافت کانفیگ تست</div></div>
          </div>
          <span class="list-row-chev">‹</span>
        </div>
        <div class="list-row" data-nav="support">
          <div class="list-row-main">
            <div class="list-row-ic line">${ICON_SUPPORT}</div>
            <div class="list-row-text"><div class="list-row-title">پشتیبانی</div></div>
          </div>
          <span class="list-row-chev">‹</span>
        </div>
      </div>
    `;
    content.querySelectorAll(".list-row[data-nav]").forEach((el) => {
      el.onclick = () => switchTab(el.dataset.nav);
    });
    const cu = document.getElementById("copy-username");
    if (cu) cu.onclick = (e) => { e.stopPropagation(); navigator.clipboard.writeText("@" + username); tg.HapticFeedback.notificationOccurred("success"); notify("کپی شد."); };
    const ci = document.getElementById("copy-userid");
    if (ci) ci.onclick = (e) => { e.stopPropagation(); navigator.clipboard.writeText(String(me.telegram_id)); tg.HapticFeedback.notificationOccurred("success"); notify("کپی شد."); };
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

function expiringBanner(items) {
  const rows = items.map((it) => {
    const d = new Date(it.expires_at);
    const days = Math.max(0, Math.ceil((d - new Date()) / 86400000));
    return `<div class="expiring-row">
      <span>📦 ${it.product_name}</span>
      <b>${days === 0 ? "امروز منقضی می‌شود" : `${days} روز مانده`}</b>
    </div>`;
  }).join("");
  return `
    <div class="banner banner-warn">
      <div class="banner-title"><span class="ic">⏰</span>سرویس‌های نزدیک به انقضا</div>
      ${rows}
      <div class="banner-hint">برای تمدید به بخش «فروشگاه» بروید.</div>
    </div>
  `;
}

function testConfigCard(status) {
  if (!status.enabled) return "";
  let body;
  if (status.used) {
    body = `<div class="state-msg"><span class="ic">✅</span>شما کانفیگ تست خود را دریافت کرده‌اید.</div>`;
  } else if (status.plans && status.plans.length) {
    if (status.plans.length === 1) {
      body = `<button class="btn" id="test-config-btn" data-plan-id="${status.plans[0].id}">دریافت کانفیگ تست رایگان</button>`;
    } else {
      body = `
        <div style="display:flex;flex-direction:column;gap:8px">
          ${status.plans.map((p) => `<button class="btn outline test-config-plan-btn" data-plan-id="${p.id}">${p.name} (${p.amount_label})</button>`).join("")}
        </div>
      `;
    }
  } else if (status.available <= 0) {
    body = `<div class="state-msg"><span class="ic">◌</span>موجودی کانفیگ تست تمام شده است.</div>`;
  } else {
    body = `<button class="btn" id="test-config-btn">دریافت کانفیگ تست رایگان</button>`;
  }
  return `
    <div class="eyebrow">کانفیگ تست</div>
    <div class="card" id="test-config-card">
      <h3><span class="ic">🧪</span>کانفیگ تست رایگان</h3>
      ${body}
    </div>
  `;
}

async function claimTestConfig(btn) {
  btn.disabled = true;
  btn.textContent = "در حال دریافت...";
  try {
    const body = btn.dataset.planId ? { plan_id: Number(btn.dataset.planId) } : {};
    const r = await api("/api/test-config/claim", { method: "POST", body: JSON.stringify(body) });
    const card = document.getElementById("test-config-card");
    card.innerHTML = `
      <h3><span class="ic">🧪</span>کانفیگ تست رایگان</h3>
      <div class="link-box">${r.link}</div>
      <div class="qr-row">
        <img src="https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=${encodeURIComponent(r.link)}" width="96" height="96" alt="QR" />
        <button class="btn small outline" onclick="navigator.clipboard.writeText('${r.link}');tg.HapticFeedback.notificationOccurred('success')">📋 کپی لینک</button>
      </div>
    `;
    tg.HapticFeedback.notificationOccurred("success");
  } catch (e) {
    notify("خطا: " + e.message);
    btn.disabled = false;
    btn.textContent = "دریافت کانفیگ تست رایگان";
  }
}

function seasonCard(s) {
  if (!s || (!s.enabled && !(s.badges && s.badges.length))) return "";
  const badges = (s.badges || []).length
    ? `<div class="eyebrow" style="margin-top:12px">نشان‌های من</div>${s.badges.map((b) => `<div class="stat-row"><span>${b.emoji}</span><b>${b.title}</b></div>`).join("")}`
    : "";
  if (!s.enabled || !s.active) {
    return `
    <div class="eyebrow">فصل رقابتی</div>
    <div class="card">
      <h3><span class="ic">🏆</span>فصل رقابتی</h3>
      <div class="stat-row"><span>وضعیت</span><b>${s.enabled ? "فصل تازه به‌زودی شروع می‌شود" : "غیرفعال"}</b></div>
      ${badges}
    </div>`;
  }
  const medals = ["🥇", "🥈", "🥉"];
  const mine = s.mine && s.mine.rank
    ? `${fmt(s.mine.score)} امتیاز | رتبه ${fmt(s.mine.rank)}`
    : "هنوز امتیازی نداری";
  const top = s.top.length
    ? s.top.map((t) => `<div class="stat-row"><span>${medals[t.rank - 1] || t.rank + "."} ${t.name}${t.me ? " 👈" : ""}</span><b>${fmt(t.score)}</b></div>`).join("")
    : `<div class="stat-row"><span>هنوز کسی امتیاز نگرفته؛ اولین نفر باش!</span></div>`;
  return `
    <div class="eyebrow">فصل رقابتی</div>
    <div class="card">
      <h3><span class="ic">🏆</span>${s.title}</h3>
      <div class="stat-row"><span>پایان فصل</span><b>${s.ends_at}</b></div>
      <div class="stat-row"><span>هر دعوت جدید</span><b>${fmt(s.invite_points)} امتیاز</b></div>
      <div class="stat-row"><span>اگر دعوت‌شده خرید کند</span><b>+${fmt(s.purchase_points)} امتیاز</b></div>
      <div class="stat-row"><span>امتیاز و رتبه‌ی تو</span><b>${mine}</b></div>
      <div class="eyebrow" style="margin-top:12px">جوایز</div>
      ${s.prizes.map((p) => `<div class="stat-row"><span>${p}</span></div>`).join("")}
      <div class="eyebrow" style="margin-top:12px">جدول برترین‌ها</div>
      ${top}
      ${badges}
    </div>`;
}
function referralCard(r) {
  const rows = [];
  if (r.commission_enabled) {
    const cap = r.commission_max_count > 0 ? ` (تا ${fmt(r.commission_max_count)} نفر)` : "";
    rows.push(`<div class="stat-row"><span>پورسانت خرید</span><b>${r.percent}٪ از اولین خرید${cap}</b></div>`);
  }
  if (r.free_config_enabled) {
    rows.push(`<div class="stat-row"><span>کانفیگ رایگان</span><b>با دعوت ${fmt(r.free_config_threshold)} نفر</b></div>`);
  }
  if (r.invite_bonus_enabled) {
    const cap = r.invite_bonus_max_count > 0 ? ` (تا ${fmt(r.invite_bonus_max_count)} دعوت)` : "";
    rows.push(`<div class="stat-row"><span>شارژ به‌ازای دعوت</span><b>${fmt(r.invite_bonus_amount)} تومان${cap}</b></div>`);
  }
  return `
    <div class="eyebrow">زیرمجموعه‌گیری</div>
    <div class="card">
      <h3><span class="ic">🤝</span>دعوت از دوستان</h3>
      ${rows.join("")}
      <div class="stat-row"><span>تعداد زیرمجموعه‌ها</span><b>${fmt(r.count)}</b></div>
      <div class="stat-row"><span>اعتبار کسب‌شده</span><b>${fmt(r.credit)} تومان</b></div>
      ${r.link ? `
      <div class="link-box" style="margin-top:8px">${r.link}</div>
      <button class="btn small outline" id="copy-referral-btn" data-link="${r.link}" style="width:100%;margin-top:8px">📋 کپی لینک دعوت</button>
      ` : ""}
    </div>
  `;
}

// ---------------------------------------------------------------------------
// تب سرویس‌ها (لیست کامل با جست‌وجو و فیلتر وضعیت)
// ---------------------------------------------------------------------------

let servicesFilter = "all"; // all | active | expired | inactive
let servicesQuery = "";
// نمایش لیست سرویس‌ها همیشه به‌صورت ردیف‌های فشرده است؛ کلیک روی هر ردیف
// وارد صفحه‌ی جزئیات همان یک سرویس می‌شود (لینک/QR/دکمه‌های مدیریت آنجاست،
// نه زیر هر ردیف در لیست) - level: "list" | "detail"
let servicesView = { level: "list", key: null };
// وقتی از تب «خانه» روی یک سرویس زده می‌شود، همین کلید نگه داشته می‌شود تا
// enterServicesTab() به‌جای ریست‌کردن، مستقیم صفحه‌ی جزئیات همان سرویس را باز کند.
let pendingServiceDetailKey = null;

function enterServicesTab() {
  servicesFilter = "all";
  servicesQuery = "";
  if (pendingServiceDetailKey != null) {
    servicesView = { level: "detail", key: pendingServiceDetailKey };
    pendingServiceDetailKey = null;
  } else {
    servicesView = { level: "list", key: null };
  }
  renderServices();
}

// از هر جای دیگر برنامه (مثلاً تب خانه) برای باز کردن مستقیم جزئیات یک سرویس.
function openServiceDetail(key) {
  pendingServiceDetailKey = key;
  switchTab("services");
}

function serviceStatusKey(o) {
  if (o.is_ssh_account) {
    const status = String(o.ssh_account?.status || "unknown").toLowerCase();
    if (status === "expired" || (o.expires_at && new Date(o.expires_at) < new Date())) return "expired";
    return status === "active" ? "active" : "inactive";
  }
  if (o.status !== "approved") return "inactive";
  if (o.expires_at && new Date(o.expires_at) < new Date()) return "expired";
  return "active";
}

// ردیف فشرده‌ی یک سرویس برای لیست‌ها (تب سرویس‌ها و بخش «سرویس‌های من» در
// خانه) - فقط نام/وضعیت، بدون لینک/QR/دکمه؛ با کلیک وارد جزئیات می‌شود.
function serviceCompactRow(o) {
  const key = serviceStatusKey(o);
  const exp = o.expires_at ? toJalaliStr(o.expires_at) : "نامحدود";
  const badgeClass = key === "active" ? "approved" : key === "expired" ? "pending" : "rejected";
  const badgeLabel = key === "active" ? `فعال تا ${exp}`
    : key === "expired" ? "منقضی‌شده"
    : o.is_ssh_account ? (o.ssh_account.status === "disabled" ? "غیرفعال" : (o.ssh_account.status || "نامشخص"))
    : (o.status === "pending" ? "در انتظار تایید" : "رد‌شده");
  return `
    <div class="list-row" data-svc-row="${o.id}">
      <div class="list-row-main">
        <div class="list-row-ic line">${ICON_SHIELD}</div>
        <div class="list-row-text">
          <div class="list-row-title">${o.is_ssh_account ? escHtml(o.product_name) : o.product_name}${o.quantity > 1 ? ` × ${o.quantity}` : ""}</div>
          <div class="list-row-sub"><span class="badge ${badgeClass}">${badgeLabel}</span></div>
        </div>
      </div>
      <span class="list-row-chev">‹</span>
    </div>
  `;
}

function renderNodeAccountDetail(a) {
  const protocol = String(a.protocol || "ssh").toLowerCase();
  const status = String(a.status || "unknown").toLowerCase();
  const expired = status === "expired" || !!(a.expires_at && new Date(a.expires_at) < new Date());
  const statusActive = status === "active" && !expired;
  const credentialLabel = protocol === "ssh" ? "رمز عبور" : "پروفایل / کلید";
  const credential = a.credential || "";
  const used = (Number(a.used_bytes || 0) / (1024 ** 3)).toFixed(2);
  const limit = Number(a.quota_limit_bytes || 0) > 0 ? `${(Number(a.quota_limit_bytes) / (1024 ** 3)).toFixed(2)} GB` : "بدون سقف ثابت";
  const sshCommand = `ssh -p ${Number(a.port || 22)} ${a.username}@${a.host}`;
  return `<div class="card">
    <div class="stat-row"><span><b>${escHtml(a.node_name || "نود")}</b></span><span class="badge ${statusActive ? "approved" : "rejected"}">${statusActive ? "فعال" : escHtml(expired ? "منقضی" : status)}</span></div>
    <div class="stat-row"><span>پروتکل</span><b>${escHtml(protocol.toUpperCase())}</b></div>
    <div class="stat-row"><span>نام کاربری</span><b>${escHtml(a.username || "—")}</b></div>
    <div class="stat-row"><span>سرور</span><b>${escHtml(`${a.host || "—"}:${a.port || (protocol === "ssh" ? 22 : "—")}`)}</b></div>
    ${a.expires_at ? `<div class="stat-row"><span>انقضا</span><b>${escHtml(toJalaliStr(a.expires_at))}</b></div>` : ""}
    <div class="stat-row"><span>مصرف</span><b>${used} GB / ${escHtml(limit)}</b></div>
    ${a.usage_stale ? `<div class="hint-text">⚠️ گزارش مصرف به‌روز نیست.</div>` : ""}
    ${credential ? `<div style="margin-top:10px"><div class="hint-text">${credentialLabel}</div><textarea class="input" id="node-credential" readonly rows="${protocol === "ssh" ? 1 : 5}" style="direction:ltr;text-align:left;white-space:pre-wrap">${escHtml(credential)}</textarea><button class="btn small outline" id="copy-node-credential" style="width:100%;margin-top:6px">📋 کپی ${credentialLabel}</button></div>` : `<div class="hint-text">اطلاعات محرمانه در دسترس نیست.</div>`}
    ${protocol === "ssh" ? `<div class="link-box" style="direction:ltr;text-align:left;margin-top:8px">${escHtml(sshCommand)}</div><button class="btn small outline" id="copy-node-command" style="width:100%;margin-top:6px">📋 کپی دستور SSH</button>` : ""}
    <div class="qr-row" style="margin-top:10px;flex-wrap:wrap"><button class="btn small outline" data-node-action="${statusActive ? "disable" : "enable"}" data-node-id="${a.id}" ${expired ? "disabled" : ""}>${expired ? "⛔ منقضی" : (statusActive ? "🔴 غیرفعال کردن" : "🟢 فعال کردن")}</button><button class="btn small outline danger" data-node-action="delete" data-node-id="${a.id}">🗑 حذف حساب</button></div>
  </div>`;
}

async function copyNodeText(text) {
  try { await navigator.clipboard.writeText(text); }
  catch (_) {
    const area = document.createElement("textarea"); area.value = text; area.style.position = "fixed"; area.style.opacity = "0";
    document.body.appendChild(area); area.select();
    try { document.execCommand("copy"); } finally { area.remove(); }
  }
}

async function wireNodeAccountActions(root, onChanged) {
  root.querySelectorAll("[data-node-action]").forEach((el) => {
    el.onclick = async () => {
      const action = el.dataset.nodeAction;
      if (action === "delete") {
        let quoteText = "";
        try { quoteText = (await api(`/api/ssh-accounts/${el.dataset.nodeId}/delete-quote`)).text || ""; } catch (e0) {}
        const warning = quoteText ? `کل این سرویس حذف می‌شود.\n\n${quoteText}\n\nادامه می‌دهید؟` : "حذف حساب نود برگشت‌ناپذیر است. ادامه می‌دهید؟";
        if (!confirm(warning)) return;
      }
      el.disabled = true;
      try {
        const res = await api(`/api/ssh-accounts/${el.dataset.nodeId}/action`, { method: "POST", body: JSON.stringify({ action }) });
        notify((res && res.refund_text) || "عملیات انجام شد.");
        if (onChanged) onChanged();
      } catch (e) { notify(e.message); el.disabled = false; }
    };
  });
  const credentialCopy = root.querySelector("#copy-node-credential");
  if (credentialCopy) credentialCopy.onclick = async () => { await copyNodeText(root.querySelector("#node-credential")?.value || ""); notify("کپی شد."); };
  const commandCopy = root.querySelector("#copy-node-command");
  if (commandCopy) commandCopy.onclick = async () => { await copyNodeText(commandCopy.previousElementSibling?.textContent || ""); notify("کپی شد."); };
}

async function renderServices() {
  content.innerHTML = skeleton(3);
  try {
    const [orders, customConfigs, sshAccounts] = await Promise.all([
      api("/api/orders"),
      api("/api/custom-configs").catch(() => []),
      api("/api/ssh-accounts").catch(() => []),
    ]);
    const customCards = customConfigs.map((c) => ({
      id: `cc-${c.id}`,
      custom_config_id: c.id,
      product_name: `🛠 کانفیگ شخصی «${c.display_name || c.username}» (${c.volume_gb} گیگ / ${c.duration_days} روز)`,
      quantity: 1,
      status: "approved",
      is_custom_config: true,
      is_test: c.is_test,
      enabled: c.enabled,
      auto_renew: c.auto_renew,
      duration_days: c.duration_days,
      link: c.subscription_url,
      links: c.subscription_url ? [c.subscription_url] : [],
      expires_at: c.expires_at || null,
      start_on_first_use: !!c.start_on_first_use,
    }));
    const sshCards = sshAccounts.map((a) => ({
      id: `ssh-${a.id}`, ssh_account: a, is_ssh_account: true,
      product_name: `🖥️ ${a.node_name || "نود"} · ${(a.protocol || "SSH").toUpperCase()} · ${a.username || ""}`,
      quantity: 1, status: a.status === "active" ? "approved" : "inactive", expires_at: a.expires_at,
    }));
    const all = [...orders, ...customCards, ...sshCards];

    // --- سطح جزئیات: فقط همان یک سرویس با لینک/QR/دکمه‌های مدیریت ---‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
    if (servicesView.level === "detail") {
      const item = all.find((o) => String(o.id) === String(servicesView.key));
      if (item) {
        if (item.is_ssh_account) {
          content.innerHTML = `<button class="btn outline small" id="back-to-services-list" style="width:auto;margin-bottom:12px">→ بازگشت به سرویس‌ها</button>${renderNodeAccountDetail(item.ssh_account)}`;
          document.getElementById("back-to-services-list").onclick = () => { servicesView = { level: "list", key: null }; renderServices(); };
          await wireNodeAccountActions(content, renderServices);
          return;
        }
        const body = serviceStatusKey(item) === "active" ? orderCard(item, { deletable: true }) : serviceInactiveRow(item);
        content.innerHTML = `
          <button class="btn outline small" id="back-to-services-list" style="width:auto;margin-bottom:12px">→ بازگشت به سرویس‌ها</button>
          <div class="card">${body}</div>
        `;
        document.getElementById("back-to-services-list").onclick = () => {
          servicesView = { level: "list", key: null };
          renderServices();
        };
        if (serviceStatusKey(item) === "active" && item.link) {
          const links = (item.links && item.links.length) ? item.links : [item.link];
          links.forEach((link, idx) => loadSubInfo(`${item.id}-${idx}`, link));
        }
        wireAddToAppButtons(content);
        wireDeleteConfigButtons(content, () => { servicesView = { level: "list", key: null }; renderServices(); });
        wireServiceActionButtons(content, renderServices);
        return;
      }
      // سرویس دیگر پیدا نشد (مثلاً حذف شده) → برگرد به لیست
      servicesView = { level: "list", key: null };
    }

    // --- سطح لیست: فقط ردیف‌های فشرده، کلیک روی هرکدام وارد جزئیات می‌شود ---
    const FILTERS = [
      { key: "all", label: "همه" },
      { key: "active", label: "فعال" },
      { key: "expired", label: "منقضی" },
      { key: "inactive", label: "غیرفعال" },
    ];
    const filtered = all.filter((o) => {
      if (servicesFilter !== "all" && serviceStatusKey(o) !== servicesFilter) return false;
      if (servicesQuery && !o.product_name.toLowerCase().includes(servicesQuery.toLowerCase())) return false;
      return true;
    });

    content.innerHTML = `
      <input class="input" id="services-search" type="text" placeholder="جست‌وجوی سرویس..."
        style="direction:rtl;text-align:right;margin-bottom:10px" value="${escHtml(servicesQuery)}" />
      <div class="chip-row">
        ${FILTERS.map((f) => `<button class="chip ${servicesFilter === f.key ? "active" : ""}" data-filter="${f.key}">${f.label}</button>`).join("")}
      </div>
      <div id="services-list">
        ${filtered.length === 0
          ? `<div class="state-msg"><span class="ic">◌</span>سرویسی یافت نشد.</div>`
          : `<div class="card">${filtered.map(serviceCompactRow).join("")}</div>`}
      </div>
    `;

    document.getElementById("services-search").oninput = (e) => {
      servicesQuery = e.target.value;
      renderServices();
    };
    content.querySelectorAll(".chip[data-filter]").forEach((el) => {
      el.onclick = () => { servicesFilter = el.dataset.filter; renderServices(); };
    });
    content.querySelectorAll("[data-svc-row]").forEach((el) => {
      el.onclick = () => { servicesView = { level: "detail", key: el.dataset.svcRow }; renderServices(); };
    });
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

// حذف کامل و برگشت‌ناپذیر یک کانفیگ (محصول یا شخصی) توسط خود کاربر؛ همان
// عملیاتی که در بات اصلی هم از طریق منوی «سفارش‌های من» در دسترس است - هر دو
// از یک دیتابیس حذف می‌کنند، پس نتیجه همه‌جا یکسان و همزمان اعمال می‌شود.
function wireDeleteConfigButtons(root, onDeleted) {
  root.querySelectorAll("[data-del-kind]").forEach((el) => {
    el.onclick = async () => {
      const kind = el.dataset.delKind;
      const id = el.dataset.delId;
      const path = kind === "custom" ? `/api/custom-configs/${id}` : `/api/orders/configs/${id}`;
      let quoteText = "";
      if (kind === "custom") {
        try {
          quoteText = (await api(`${path}/delete-quote`)).text || "";
        } catch (e0) {
          quoteText = "";
        }
      }
      if (!confirm("⚠️ این عملیات غیرقابل بازگشت است.\nاطلاعات و لینک این کانفیگ برای همیشه از سیستم پاک می‌شود." + (quoteText ? "\n\n" + quoteText : "") + "\n\nادامه می‌دهید؟")) return;
      el.disabled = true;
      try {
        const res = await api(path, { method: "DELETE" });
        if (tg.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
        if (res && res.refund_text) notify(res.refund_text);
        if (onDeleted) onDeleted();
      } catch (e2) {
        el.disabled = false;
        notify(e2.message);
      }
    };
  });
}

function serviceInactiveRow(o) {
  const key = serviceStatusKey(o);
  const badgeClass = key === "expired" ? "pending" : "rejected";
  const label = key === "expired" ? "منقضی‌شده" : (o.status === "pending" ? "در انتظار تایید" : "رد‌شده");
  const exp = o.expires_at ? toJalaliStr(o.expires_at) : "";
  return `
    <div class="order-block">
      <div class="stat-row">
        <span>${o.product_name}${o.quantity > 1 ? ` × ${o.quantity}` : ""}</span>
        <span class="badge ${badgeClass}">${label}${exp ? ` · ${exp}` : ""}</span>
      </div>
    </div>
  `;
}

function orderCard(o, opts = {}) {
  const deletable = !!opts.deletable;
  const exp = o.expires_at ? toJalaliStr(o.expires_at) : (o.start_on_first_use ? "شروع از اولین اتصال" : "نامحدود");
  const links = (o.links && o.links.length) ? o.links : (o.link ? [o.link] : []);
  const showSvcActions = o.is_custom_config && !o.is_test && o.custom_config_id;
  return `
    <div class="order-block">
      <div class="stat-row"><span>${o.product_name}${o.quantity > 1 ? ` × ${o.quantity}` : ""}</span><span class="badge approved">${o.start_on_first_use && !o.expires_at ? "فعال · شروع از اولین اتصال" : `فعال تا ${exp}`}</span></div>
      ${links.map((link, idx) => {
        const delKind = o.is_custom_config ? "custom" : "order";
        const delId = o.is_custom_config ? o.custom_config_id : (o.config_ids && o.config_ids[idx]);
        return `
      ${links.length > 1 ? `<div class="hint-text" style="margin:8px 0 4px">🔢 کانفیگ ${idx + 1} از ${links.length}</div>` : ""}
      <div class="sub-info" id="sub-info-${o.id}-${idx}"><div class="sub-info-loading">در حال دریافت اطلاعات مصرف...</div></div>
      <div class="link-box">${link}</div>
      <div class="qr-row">
        <img src="https://api.qrserver.com/v1/create-qr-code/?size=180x180&data=${encodeURIComponent(link)}" width="96" height="96" alt="QR" />
        <button class="btn small outline" onclick="navigator.clipboard.writeText('${link}');tg.HapticFeedback.notificationOccurred('success')">📋 کپی لینک</button>
        ${deletable && delId ? `<button class="btn small outline danger" data-del-kind="${delKind}" data-del-id="${delId}">🗑 حذف کامل</button>` : ""}
      </div>
      ${renderAddToAppBlock(`${o.id}-${idx}`, link, o.product_name)}
      `;
      }).join("")}
      ${showSvcActions ? `
      <div class="qr-row" style="flex-wrap:wrap;margin-top:6px">
        <button class="btn small outline" data-svc-action="toggle" data-svc-id="${o.custom_config_id}">${o.enabled ? "🔴 غیرفعال کردن" : "🟢 فعال کردن"}</button>
        <button class="btn small outline" data-svc-action="rename" data-svc-id="${o.custom_config_id}">✏️ تغییر نام</button>
        ${o.duration_days > 0 ? `<button class="btn small outline" data-svc-action="autorenew" data-svc-id="${o.custom_config_id}" data-svc-state="${o.auto_renew ? 1 : 0}">${o.auto_renew ? "🔄 تمدید خودکار: فعال" : "🔄 تمدید خودکار: غیرفعال"}</button>` : ""}
        <button class="btn small outline" data-svc-action="transfer" data-svc-id="${o.custom_config_id}">👤 انتقال</button>
        <button class="btn small outline" data-svc-action="renew_full" data-svc-id="${o.custom_config_id}">🔄 تمدید کامل سرویس</button>
        <button class="btn small outline" data-svc-action="cut" data-svc-id="${o.custom_config_id}">🚫 قطع دسترسی و لینک جدید</button>
        <button class="btn small outline" data-svc-action="history" data-svc-id="${o.custom_config_id}">📜 تاریخچه</button>
      </div>
      ` : ""}
    </div>
  `;
}

// اکشن‌های مدیریت سرویس (فعال/غیرفعال، تغییر نام، تمدید خودکار، انتقال،
// قطع دسترسی، تاریخچه) - معادل دکمه‌های صفحه‌ی جزئیات سرویس در ربات اصلی.
const SVC_EVENT_LABEL = {
  purchase: "🛒 خرید", renewal: "🔄 تمدید", toggle: "🟢 فعال/غیرفعال",
  auto_renew_toggle: "🔁 تمدید خودکار", rename: "✏️ تغییر نام", transfer: "👤 انتقال",
  cut_access: "🚫 قطع دسترسی", auto_renew: "🔄 تمدید خودکار (خودکار انجام‌شده)",
};

function showServiceHistoryOverlay(rows) {
  const overlay = document.createElement("div");
  overlay.className = "simple-overlay";
  overlay.innerHTML = `
    <div class="card">
      <h3 style="margin-bottom:10px"><span class="ic">📜</span>تاریخچه‌ی سرویس</h3>
      ${rows.length ? rows.map((r) => `
        <div class="svc-hist-row">
          <div class="svc-hist-label">${SVC_EVENT_LABEL[r.event_type] || r.event_type}</div>
          ${r.detail ? `<div class="svc-hist-detail">${escHtml(r.detail)}</div>` : ""}
          <div class="svc-hist-date">${toJalaliStr(r.created_at)}</div>
        </div>
      `).join("") : `<div class="state-msg"><span class="ic">◌</span>تاریخچه‌ای برای این سرویس ثبت نشده است.</div>`}
      <button class="btn outline small" id="svc-hist-close-btn" style="width:100%;margin-top:12px">بستن</button>
    </div>
  `;
  document.body.appendChild(overlay);
  overlay.addEventListener("click", (e) => { if (e.target === overlay) overlay.remove(); });
  document.getElementById("svc-hist-close-btn").onclick = () => overlay.remove();
}

// «تمدید کامل سرویس» - انتخاب پلن (فقط پلن‌های همان پنل VPN) و سپس مسیر
// پرداخت مشترک (کیف‌پول/کارت/کریپتو/درگاه‌ها)، معادل svc_renew:full در بات.
async function openRenewFullOverlay(customConfigId, onChanged) {
  const overlay = document.createElement("div");
  overlay.className = "simple-overlay";
  overlay.innerHTML = `<div class="card"><div class="state-msg"><span class="ic">◌</span>در حال دریافت پلن‌ها...</div></div>`;
  document.body.appendChild(overlay);
  overlay.addEventListener("click", (e) => { if (e.target === overlay) overlay.remove(); });
  const card = overlay.querySelector(".card");

  try {
    const plans = await api(`/api/custom-configs/${customConfigId}/renewal-full-plans`);
    if (!plans.length) {
      card.innerHTML = `
        <div class="state-msg"><span class="ic">◌</span>در حال حاضر پلن تمدیدی روی همین پنل VPN تعریف نشده.</div>
        <button class="btn outline small" id="renew-full-close-btn" style="width:100%;margin-top:12px">بستن</button>
      `;
      document.getElementById("renew-full-close-btn").onclick = () => overlay.remove();
      return;
    }
    const hasDiscount = plans.some((p) => p.discount_percent);
    card.innerHTML = `
      <h3 style="margin-bottom:10px"><span class="ic">🔄</span>تمدید کامل سرویس</h3>
      ${hasDiscount ? `<div class="hint-text" style="margin-bottom:10px">🎁 چون سرویس شما به انقضا نزدیک است، تخفیف تمدید زودهنگام روی این پلن‌ها اعمال شده!</div>` : ""}
      <div class="hint-text" style="margin-bottom:10px">یکی از پلن‌های زیر را برای اعمال روی همین سرویس انتخاب کنید:</div>
      <div style="display:flex;flex-direction:column;gap:8px">
        ${plans.map((p) => `
          <button class="btn outline renew-full-plan-btn" data-plan-id="${p.id}">
            ${escHtml(p.name)} — ${fmt(p.volume_gb)} گیگ / ${fmt(p.duration_days)} روز —
            ${p.discount_percent ? `<s class="hint-text">${fmt(p.original_price)}</s> ${fmt(p.price)} تومان (🎁 ${p.discount_percent}٪ تخفیف)` : `${fmt(p.price)} تومان`}
            ${p.carry_volume && p.carry_time ? "" : `<div class="hint-text" style="font-size:11px;margin-top:4px">${p.renew_reset ? "ریست کامل: حجم و زمان باقی‌مانده حذف می‌شود" : (p.carry_volume ? "زمان باقی‌مانده منتقل نمی‌شود" : "حجم باقی‌مانده منتقل نمی‌شود")}</div>`}
          </button>
        `).join("")}
      </div>
      <button class="btn outline small" id="renew-full-close-btn" style="width:100%;margin-top:12px">انصراف</button>
    `;
    document.getElementById("renew-full-close-btn").onclick = () => overlay.remove();
    card.querySelectorAll(".renew-full-plan-btn").forEach((btn) => {
      btn.onclick = async () => {
        card.querySelectorAll(".renew-full-plan-btn").forEach((b) => { b.disabled = true; });
        try {
          const result = await api(`/api/custom-configs/${customConfigId}/renew-full`, {
            method: "POST", body: JSON.stringify({ product_id: parseInt(btn.dataset.planId, 10) }),
          });
          if (result.status === "approved") {
            if (tg.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
            card.innerHTML = `
              <div class="state-msg"><span class="ic">✅</span>تمدید با موفقیت انجام شد.</div>
              <button class="btn small" id="renew-full-done-btn" style="width:100%;margin-top:12px">باشه</button>
            `;
            document.getElementById("renew-full-done-btn").onclick = () => { overlay.remove(); if (onChanged) onChanged(); };
          } else {
            card.innerHTML = `
              <h3 style="margin-bottom:10px"><span class="ic">💳</span>پرداخت تمدید سرویس</h3>
              <div id="renew-full-payment-box"></div>
            `;
            const customGateways = await fetchCustomGateways(result.final_price, null);
            renderReceiptCard(document.getElementById("renew-full-payment-box"), {
              amount: result.final_price,
              cardNumber: result.card_number,
              cardHolder: result.card_holder,
              cardToCardEnabled: result.card_to_card_enabled,
              successText: "رسید ارسال شد. پس از تایید ادمین، تمدید روی همین سرویس اعمال می‌شود.",
              sendReceipt: async (file) => {
                const fd = new FormData();
                fd.append("photo", file);
                await apiUpload(`/api/orders/${result.order_id}/receipt`, fd);
              },
              cryptoEnabled: result.crypto_enabled,
              createCryptoInvoice: async () => api(`/api/orders/${result.order_id}/crypto-invoice`, { method: "POST" }),
              cardAutoEnabled: result.card_to_card_auto_enabled,
              createCardAutoInvoice: async () => api(`/api/orders/${result.order_id}/card-auto-invoice`, { method: "POST" }),
              checkCardAutoStatus: async (invoiceId) => api(`/api/card-auto-invoice/${invoiceId}/status`),
              noapayEnabled: result.noapay_enabled,
              createNoapayInvoice: async () => api(`/api/orders/${result.order_id}/noapay-invoice`, { method: "POST" }),
              abangatewayEnabled: result.abangateway_enabled,
              createAbangatewayInvoice: async () => api(`/api/orders/${result.order_id}/abangateway-invoice`, { method: "POST" }),
              blupalEnabled: result.blupal_enabled,
              createBlupalInvoice: async () => api(`/api/orders/${result.order_id}/blupal-invoice`, { method: "POST" }),
              extraGateways: result.extra_gateways,
              createExtraGatewayInvoice: async (key) => api(`/api/orders/${result.order_id}/extra-invoice/${key}`, { method: "POST" }),
              customGateways,
              createCustomGatewayInvoice: async (key) => api(`/api/orders/${result.order_id}/custom-invoice/${key}`, { method: "POST" }),
            });
          }
        } catch (e3) {
          notify(e3.message);
          card.querySelectorAll(".renew-full-plan-btn").forEach((b) => { b.disabled = false; });
        }
      };
    });
  } catch (e2) {
    card.innerHTML = `<div class="state-msg error"><span class="ic">⚠️</span>${escHtml(e2.message)}</div>`;
  }
}

function wireServiceActionButtons(root, onChanged) {
  root.querySelectorAll("[data-svc-action]").forEach((el) => {
    el.onclick = async () => {
      const action = el.dataset.svcAction;
      const id = el.dataset.svcId;
      try {
        if (action === "toggle") {
          await api(`/api/custom-configs/${id}/toggle`, { method: "POST" });
        } else if (action === "rename") {
          const newName = prompt("نام جدید کانفیگ را وارد کنید (فقط حروف انگلیسی، عدد و آندرلاین، ۳ تا ۲۰ کاراکتر):");
          if (!newName) return;
          await api(`/api/custom-configs/${id}/rename`, { method: "POST", body: JSON.stringify({ new_name: newName }) });
        } else if (action === "autorenew") {
          const enabled = el.dataset.svcState !== "1";
          await api(`/api/custom-configs/${id}/auto-renew`, { method: "POST", body: JSON.stringify({ enabled }) });
        } else if (action === "transfer") {
          const targetId = prompt("آی‌دی عددی تلگرام کاربری که می‌خواهید این کانفیگ به او منتقل شود را وارد کنید:");
          if (!targetId || !/^\d+$/.test(targetId.trim())) { notify("آی‌دی عددی نامعتبر است."); return; }
          if (!confirm("⚠️ این عملیات غیرقابل بازگشت است. ادامه می‌دهید؟")) return;
          await api(`/api/custom-configs/${id}/transfer`, { method: "POST", body: JSON.stringify({ target_telegram_id: parseInt(targetId.trim(), 10) }) });
        } else if (action === "cut") {
          if (!confirm("⚠️ لینک فعلی از کار می‌افتد و لینک جدیدی با همان حجم/زمان باقی‌مانده صادر می‌شود. این عملیات غیرقابل بازگشت است. ادامه می‌دهید؟")) return;
          await api(`/api/custom-configs/${id}/cut-access`, { method: "POST" });
        } else if (action === "history") {
          const rows = await api(`/api/custom-configs/${id}/history`);
          showServiceHistoryOverlay(rows);
          return;
        } else if (action === "renew_full") {
          openRenewFullOverlay(id, onChanged);
          return;
        }
        if (tg.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
        if (onChanged) onChanged();
      } catch (e2) {
        notify(e2.message);
      }
    };
  });
}

// ---------------------------------------------------------------------------
// افزودن خودکار اشتراک به اپلیکیشن‌های وی‌پی‌ان (iOS / اندروید)
// ---------------------------------------------------------------------------

const VPN_APPS = {
  ios: [
    {
      key: "shadowrocket", name: "Shadowrocket", icon: "🚀",
      store: "https://apps.apple.com/app/id932747118",
      deepLink: (sub, remark) => `shadowrocket://add/sub/${btoa(unescape(encodeURIComponent(sub)))}?remark=${encodeURIComponent(remark)}`,
    },
    {
      key: "streisand", name: "Streisand", icon: "🎗",
      store: "https://apps.apple.com/app/id6450534064",
      deepLink: (sub) => `streisand://import/${encodeURIComponent(sub)}`,
    },
    {
      key: "v2box", name: "V2Box", icon: "📦",
      store: "https://apps.apple.com/app/id6446814690",
      deepLink: (sub, remark) => `v2box://install-sub?url=${encodeURIComponent(sub)}&name=${encodeURIComponent(remark)}`,
    },
  ],
  android: [
    {
      key: "hiddify", name: "Hiddify Next", icon: "🛡",
      store: "https://play.google.com/store/apps/details?id=app.hiddify.com",
      androidPackage: "app.hiddify.com",
      deepLink: (sub, remark) => `hiddify://import/${encodeURIComponent(sub)}#${encodeURIComponent(remark)}`,
    },
    {
      key: "v2raytun", name: "v2RayTun", icon: "⚡",
      store: "https://play.google.com/store/apps/details?id=com.v2raytun.android",
      androidPackage: "com.v2raytun.android",
      deepLink: (sub) => `v2raytun://import/${encodeURIComponent(sub)}`,
    },
    {
      key: "v2box", name: "V2Box", icon: "📦",
      store: "https://play.google.com/store/apps/details?id=dev.hexasoftware.v2box",
      androidPackage: "dev.hexasoftware.v2box",
      deepLink: (sub, remark) => `v2box://install-sub?url=${encodeURIComponent(sub)}&name=${encodeURIComponent(remark)}`,
    },
    {
      key: "v2rayng", name: "v2rayNG", icon: "🔷",
      store: "https://github.com/2dust/v2rayNG/releases/latest",
      androidPackage: "com.v2ray.ang",
      deepLink: (sub, remark) => `v2rayng://install-sub?url=${encodeURIComponent(sub)}&name=${encodeURIComponent(remark)}`,
    },
  ],
};

function renderAddToAppBlock(orderId, link, productName) {
  return `
    <div class="add-to-app-wrap" style="margin-top:10px">
      <button class="btn small outline add-to-app-toggle" data-order-id="${orderId}" style="width:100%">📲 افزودن به برنامه</button>
      <div class="add-to-app-panel" id="add-to-app-panel-${orderId}" data-link="${escHtml(link)}" data-name="${escHtml(productName || "ShopVPN")}" style="display:none;margin-top:8px"></div>
    </div>
  `;
}

function addToAppPlatformPickerHtml(orderId) {
  return `
    <div style="display:flex;gap:8px">
      <button class="btn small add-to-app-platform" data-order-id="${orderId}" data-platform="ios" style="width:50%">📱 آیفون (iOS)</button>
      <button class="btn small add-to-app-platform" data-order-id="${orderId}" data-platform="android" style="width:50%">🤖 اندروید</button>
    </div>
  `;
}

function addToAppListHtml(orderId, platform) {
  const apps = VPN_APPS[platform] || [];
  return `
    <p class="hint-text" style="margin:0 0 8px">برنامه‌ات رو انتخاب کن: «دانلود» صفحه‌ی برنامه رو تو مارکت باز می‌کنه، «افزودن» اگه نصب باشه اشتراک رو مستقیم بهش می‌فرسته.</p>
    <div style="display:flex;flex-direction:column;gap:6px">
      ${apps.map((a) => `
        <div class="add-to-app-row" style="display:flex;align-items:center;gap:6px">
          <span style="flex:1;text-align:right;font-size:12.5px;color:var(--text-dim,#c9c4e0);padding:0 4px">${a.icon} ${a.name}</span>
          <button class="btn small outline add-to-app-download" data-platform="${platform}" data-app="${a.key}" style="flex:0 0 auto">⬇️ دانلود</button>
          <button class="btn small add-to-app-pick" data-order-id="${orderId}" data-platform="${platform}" data-app="${a.key}" style="flex:0 0 auto">📲 افزودن</button>
        </div>
      `).join("")}
    </div>
    <button class="btn small outline add-to-app-back" data-order-id="${orderId}" style="width:100%;margin-top:8px">⬅️ بازگشت</button>
  `;
}

function tryOpenAppOrStore(deepLink, storeUrl, androidPackage = "") {
  // Telegram Mini Apps cannot use tg.openLink() for arbitrary custom schemes:
  // Telegram documents that openLink is restricted to allowed URL schemes.
  // Also, assigning window.location to hiddify:// / v2rayng:// navigates the
  // Telegram WebView and produces ERR_UNKNOWN_URL_SCHEME.
  //
  // So we first ask the OS URL handler through a real anchor click. On
  // Android, if that is intercepted by the WebView, we make a second attempt
  // with an Android intent:// URL bound to the app package.
  let backgrounded = false;
  let settled = false;
  let intentTried = false;

  const markBackgrounded = () => { backgrounded = true; };
  const cleanup = () => {
    document.removeEventListener("visibilitychange", markBackgrounded);
    window.removeEventListener("blur", markBackgrounded);
  };
  const isAndroid = /Android/i.test(navigator.userAgent || "");

  document.addEventListener("visibilitychange", markBackgrounded);
  window.addEventListener("blur", markBackgrounded);

  const launch = (url) => {
    const a = document.createElement("a");
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.style.display = "none";
    document.body.appendChild(a);
    try { a.click(); } catch (e) {}
    setTimeout(() => { try { a.remove(); } catch (e) {} }, 1000);
  };

  // First attempt: direct custom-scheme URL.
  launch(deepLink);

  // Android fallback: intent:// lets Android resolve the package without
  // navigating the Telegram WebView to the custom scheme itself.
  const tryIntent = () => {
    if (settled || backgrounded || !isAndroid || !androidPackage || intentTried) return;
    intentTried = true;
    try {
      const u = new URL(deepLink);
      let body = `${u.host}${u.pathname}${u.search}`;
      // The fragment is optional for these import links and conflicts with
      // Android's #Intent separator, so omit it in the package fallback.
      const intentUrl = `intent://${body}#Intent;scheme=${u.protocol.slice(0, -1)};package=${androidPackage};end`;
      launch(intentUrl);
    } catch (e) {}
  };

  setTimeout(tryIntent, 350);

  const fallback = () => {
    if (settled) return;
    settled = true;
    cleanup();
    if (!backgrounded) {
      if (tg && typeof tg.openLink === "function") {
        tg.openLink(storeUrl);
      } else {
        window.open(storeUrl, "_blank", "noopener,noreferrer");
      }
    }
  };

  // Allow enough time for the OS to switch to the installed app.
  setTimeout(fallback, 2200);
}

function wireAddToAppButtons(root) {
  root.querySelectorAll(".add-to-app-toggle").forEach((btn) => {
    btn.onclick = () => {
      const orderId = btn.dataset.orderId;
      const panel = document.getElementById(`add-to-app-panel-${orderId}`);
      if (!panel) return;
      const isOpen = panel.style.display !== "none";
      if (isOpen) {
        panel.style.display = "none";
        return;
      }
      panel.innerHTML = addToAppPlatformPickerHtml(orderId);
      panel.style.display = "";
      wireAddToAppButtons(panel);
    };
  });
  root.querySelectorAll(".add-to-app-platform").forEach((btn) => {
    btn.onclick = () => {
      const orderId = btn.dataset.orderId;
      const platform = btn.dataset.platform;
      const panel = document.getElementById(`add-to-app-panel-${orderId}`);
      if (!panel) return;
      panel.innerHTML = addToAppListHtml(orderId, platform);
      wireAddToAppButtons(panel);
    };
  });
  root.querySelectorAll(".add-to-app-back").forEach((btn) => {
    btn.onclick = () => {
      const orderId = btn.dataset.orderId;
      const panel = document.getElementById(`add-to-app-panel-${orderId}`);
      if (!panel) return;
      panel.innerHTML = addToAppPlatformPickerHtml(orderId);
      wireAddToAppButtons(panel);
    };
  });
  root.querySelectorAll(".add-to-app-download").forEach((btn) => {
    btn.onclick = () => {
      const platform = btn.dataset.platform;
      const appKey = btn.dataset.app;
      const app = (VPN_APPS[platform] || []).find((a) => a.key === appKey);
      if (!app) return;
      tg.HapticFeedback.notificationOccurred("success");
      if (tg && typeof tg.openLink === "function") {
        tg.openLink(app.store);
      } else {
        window.open(app.store, "_blank", "noopener,noreferrer");
      }
    };
  });
  root.querySelectorAll(".add-to-app-pick").forEach((btn) => {
    btn.onclick = () => {
      const orderId = btn.dataset.orderId;
      const platform = btn.dataset.platform;
      const appKey = btn.dataset.app;
      const panel = document.getElementById(`add-to-app-panel-${orderId}`);
      if (!panel) return;
      const link = panel.dataset.link;
      const name = panel.dataset.name;
      const app = (VPN_APPS[platform] || []).find((a) => a.key === appKey);
      if (!app) return;
      tg.HapticFeedback.notificationOccurred("success");
      tryOpenAppOrStore(app.deepLink(link, name), app.store, app.androidPackage);
    };
  });
}

function fmtGB(bytes) {
  return (bytes / (1024 ** 3)).toFixed(2);
}

// بجی وضعیت اتصال/عدم‌اتصال روی کارت سرویس - از روی connect_status که
// سمت سرور (میناپ) طبق تنظیمات ادمین محاسبه شده؛ اگر ادمین این هشدار را
// فعال نکرده باشد یا اطلاعات مصرف در دسترس نباشد، سرور اصلاً این کلید را
// برنمی‌گرداند و اینجا چیزی نمایش داده نمی‌شود.
function connectStatusBadgeHtml(connectStatus) {
  if (!connectStatus) return "";
  const map = {
    connected: { cls: "approved", icon: "✅", label: "متصل شده" },
    not_connected: { cls: "rejected", icon: "⚠️", label: "هنوز متصل نشده" },
    pending: { cls: "pending", icon: "◌", label: "در انتظار اتصال" },
  };
  const m = map[connectStatus.state];
  if (!m) return "";
  return `<div class="sub-info-row"><span>وضعیت اتصال</span><span class="badge ${m.cls}">${m.icon} ${m.label}</span></div>`;
}

async function loadSubInfo(orderId, link) {
  const box = document.getElementById(`sub-info-${orderId}`);
  if (!box) return;
  try {
    const info = await api(`/api/sub-info?link=${encodeURIComponent(link)}`);
    if (!box.isConnected) return;
    if (!info.ok) {
      box.innerHTML = `<div class="sub-info-error">⚠️ اطلاعات مصرف در دسترس نیست</div>`;
      return;
    }
    const used = info.upload + info.download;
    const total = info.total;
    let usageHtml;
    if (total > 0) {
      const percent = Math.min(100, Math.round((used / total) * 100));
      const remaining = Math.max(0, total - used);
      usageHtml = `
        <div class="sub-info-row"><span>مصرف</span><b>${fmtGB(used)} از ${fmtGB(total)} گیگابایت</b></div>
        <div class="progress-track"><div class="progress-fill" style="width:${percent}%"></div></div>
        <div class="sub-info-row"><span>باقی‌مانده</span><b>${fmtGB(remaining)} گیگابایت</b></div>
      `;
    } else {
      usageHtml = `<div class="sub-info-row"><span>مصرف</span><b>${fmtGB(used)} گیگابایت (نامحدود)</b></div>`;
    }
    let expiryHtml = `<div class="sub-info-row"><span>انقضا</span><b>نامحدود</b></div>`;
    if (info.expire) {
      const expDate = new Date(info.expire * 1000);
      const daysLeft = Math.max(0, Math.ceil((expDate - new Date()) / 86400000));
      expiryHtml = `<div class="sub-info-row"><span>انقضا</span><b>${toJalaliStr(expDate)} (${daysLeft} روز مانده)</b></div>`;
    }
    box.innerHTML = connectStatusBadgeHtml(info.connect_status) + usageHtml + expiryHtml;
  } catch (e) {
    if (box.isConnected) box.innerHTML = `<div class="sub-info-error">⚠️ اطلاعات مصرف در دسترس نیست</div>`;
  }
}

// ---------------------------------------------------------------------------
// کارت بانکی + آپلود رسید (مشترک بین «شارژ کیف پول» و «پرداخت سفارش»)
// ---------------------------------------------------------------------------
// کش ساده برای لیست درگاه‌های سفارشی فعال، به‌ازای هر ترکیب amount/product_id
// (چون این‌ها لیست را فیلتر می‌کنند، نباید بین سفارش‌های مختلف به اشتراک بگذارد)
const _customGatewaysCache = {};
async function fetchCustomGateways(amount, productId, customConfig = false, walletTopup = false) {
  const cacheKey = `${amount ?? ""}:${productId ?? ""}:${customConfig ? "cc" : ""}:${walletTopup ? "wt" : ""}`;
  if (_customGatewaysCache[cacheKey]) return _customGatewaysCache[cacheKey];
  const params = new URLSearchParams();
  if (amount != null) params.set("amount", amount);
  if (productId != null) params.set("product_id", productId);
  if (customConfig) params.set("custom_config", "true");
  if (walletTopup) params.set("wallet_topup", "true");
  const qs = params.toString() ? `?${params.toString()}` : "";
  try {
    _customGatewaysCache[cacheKey] = await api(`/api/gateways${qs}`);
  } catch (e) {
    _customGatewaysCache[cacheKey] = [];
  }
  return _customGatewaysCache[cacheKey];
}

function renderReceiptCard(box, { amount, cardNumber, cardHolder, sendReceipt, successText, cryptoEnabled, createCryptoInvoice, customGateways, createCustomGatewayInvoice, cardToCardEnabled, cardAutoEnabled, createCardAutoInvoice, checkCardAutoStatus, noapayEnabled, createNoapayInvoice, abangatewayEnabled, createAbangatewayInvoice, blupalEnabled, createBlupalInvoice, extraGateways, createExtraGatewayInvoice }) {
  customGateways = customGateways || [];
  extraGateways = extraGateways || [];
  // اگر ادمین کارت‌به‌کارت دستی را غیرفعال کرده باشد (card_to_card_enabled=0)، این بخش
  // باید مثل بات اصلی مخفی شود؛ پیش‌فرض (undefined، برای سازگاری با پاسخ‌های قدیمی) فعال است.
  const cardEnabled = cardToCardEnabled !== false && !!cardNumber;
  const noPaymentMethod = !cardEnabled && !cryptoEnabled && !cardAutoEnabled && !noapayEnabled
    && !abangatewayEnabled && !blupalEnabled && !customGateways.length && !extraGateways.length;
  const customGatewaysHtml = customGateways.length ? `
    <div style="display:flex;align-items:center;gap:8px;margin:16px 0">
      <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
      <span class="hint-text" style="margin:0">یا</span>
      <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
    </div>
    ${customGateways.map(gw => `
      <button class="btn outline custom-gw-btn" data-key="${gw.key}" style="width:100%;margin-bottom:8px">🔌 پرداخت با ${escHtml(gw.name)}</button>
    `).join("")}
    <div id="custom-gw-error" class="field-error"></div>
  ` : "";

  const extraGatewaysHtml = extraGateways.length ? `
    <div style="display:flex;align-items:center;gap:8px;margin:16px 0">
      <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
      <span class="hint-text" style="margin:0">یا</span>
      <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
    </div>
    ${extraGateways.map(gw => `
      <button class="btn outline extra-gw-btn" data-key="${escHtml(gw.key)}" style="width:100%;margin-bottom:8px">${escHtml(gw.text)}</button>
    `).join("")}
    <div id="extra-gw-error" class="field-error"></div>
  ` : "";

  if (noPaymentMethod) {
    box.innerHTML = `<div class="state-msg"><span class="ic">⚠️</span>در حال حاضر روش پرداخت فعالی موجود نیست. لطفاً با پشتیبانی تماس بگیرید.</div>`;
    return;
  }

  box.innerHTML = `
    ${cardEnabled ? `
    <h3><span class="ic">💳</span>واریز و ارسال رسید</h3>
    <div class="bank-card">
      <div class="bank-card-top">
        <div class="bank-card-chip"></div>
        <div class="bank-card-brand">SHOP PAY</div>
      </div>
      <div class="bank-card-number">${formatCardNumber(cardNumber)}</div>
      <div class="bank-card-bottom">
        <div>
          <div class="bank-card-holder-label">به نام</div>
          <div class="bank-card-holder">${cardHolder || "---"}</div>
        </div>
        <div class="bank-card-amount">${fmt(amount)} تومان</div>
      </div>
    </div>
    <div class="amount-copy-row" style="display:flex;gap:8px;margin-bottom:8px">
      <button class="copy-chip" id="copy-toman-btn" style="flex:1">📋 ${fmt(amount)} تومان</button>
      <button class="copy-chip" id="copy-rial-btn" style="flex:1">📋 ${fmt(amount * 10)} ریال</button>
    </div>
    <button class="copy-chip" id="copy-card-btn" style="width:100%;margin-bottom:12px">📋 کپی شماره کارت</button>

    <label class="receipt-upload" id="receipt-drop">
      <span class="ic">🧾</span>
      <span id="receipt-label">مبلغ را واریز کن و عکس رسید را همینجا انتخاب کن</span>
      <input type="file" id="receipt-file" accept="image/*" />
    </label>
    <img id="receipt-preview" class="receipt-preview" style="display:none" />
    <button class="btn" id="send-receipt-btn" disabled>ارسال رسید برای تایید</button>
    ` : ""}

    ${cryptoEnabled ? `
      <div style="display:flex;align-items:center;gap:8px;margin:16px 0">
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
        <span class="hint-text" style="margin:0">یا</span>
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
      </div>
      <button class="btn outline" id="pay-crypto-btn" style="width:100%">🪙 پرداخت با ارز دیجیتال (تایید آنی)</button>
      <div id="crypto-pay-error" class="field-error"></div>
    ` : ""}

    ${cardAutoEnabled ? `
      <div style="display:flex;align-items:center;gap:8px;margin:16px 0">
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
        <span class="hint-text" style="margin:0">یا</span>
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
      </div>
      <button class="btn outline" id="pay-card-auto-btn" style="width:100%">💳 کارت‌به‌کارت (تایید خودکار پیامکی)</button>
      <div id="card-auto-error" class="field-error"></div>
    ` : ""}


    ${noapayEnabled ? `
      <div style="display:flex;align-items:center;gap:8px;margin:16px 0">
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
        <span class="hint-text" style="margin:0">یا</span>
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
      </div>
      <button class="btn outline" id="pay-noapay-btn" style="width:100%">⭐ NoapayBot - استارز تلگرام (تایید آنی)</button>
      <div id="noapay-pay-error" class="field-error"></div>
    ` : ""}

    ${abangatewayEnabled ? `
      <div style="display:flex;align-items:center;gap:8px;margin:16px 0">
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
        <span class="hint-text" style="margin:0">یا</span>
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
      </div>
      <button class="btn outline" id="pay-abangateway-btn" style="width:100%">💠 پرداخت با آبان گیت‌وی</button>
      <div id="abangateway-pay-error" class="field-error"></div>
    ` : ""}

    ${blupalEnabled ? `
      <div style="display:flex;align-items:center;gap:8px;margin:16px 0">
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
        <span class="hint-text" style="margin:0">یا</span>
        <div style="flex:1;height:1px;background:var(--border,rgba(255,255,255,.1))"></div>
      </div>
      <button class="btn outline" id="pay-blupal-btn" style="width:100%">💠 پرداخت با بلوپال</button>
      <div id="blupal-pay-error" class="field-error"></div>
    ` : ""}
    ${extraGatewaysHtml}
    ${customGatewaysHtml}
  `;

  if (cardEnabled) {
    box.querySelector("#copy-card-btn").onclick = () => {
      navigator.clipboard.writeText(String(cardNumber).replace(/\s/g, ""));
      tg.HapticFeedback.notificationOccurred("success");
    };
    box.querySelector("#copy-toman-btn").onclick = (ev) => {
      navigator.clipboard.writeText(String(amount));
      tg.HapticFeedback.notificationOccurred("success");
      const b = ev.currentTarget, t = b.textContent;
      b.textContent = "✅ کپی شد"; setTimeout(() => { b.textContent = t; }, 1500);
    };
    box.querySelector("#copy-rial-btn").onclick = (ev) => {
      navigator.clipboard.writeText(String(amount * 10));
      tg.HapticFeedback.notificationOccurred("success");
      const b = ev.currentTarget, t = b.textContent;
      b.textContent = "✅ کپی شد"; setTimeout(() => { b.textContent = t; }, 1500);
    };

    const fileInput = box.querySelector("#receipt-file");
    const preview = box.querySelector("#receipt-preview");
    const drop = box.querySelector("#receipt-drop");
    const sendBtn = box.querySelector("#send-receipt-btn");

    fileInput.onchange = () => {
      const file = fileInput.files[0];
      if (!file) return;
      drop.classList.add("has-file");
      box.querySelector("#receipt-label").textContent = "✅ عکس رسید انتخاب شد";
      preview.src = URL.createObjectURL(file);
      preview.style.display = "block";
      sendBtn.disabled = false;
    };

    sendBtn.onclick = async () => {
      const file = fileInput.files[0];
      if (!file) return;
      sendBtn.disabled = true;
      sendBtn.textContent = "در حال ارسال...";
      try {
        await sendReceipt(file);
        tg.HapticFeedback.notificationOccurred("success");
        box.innerHTML = `<div class="state-msg"><span class="ic">✅</span>${successText}</div>`;
      } catch (e) {
        notify("خطا: " + e.message);
        sendBtn.disabled = false;
        sendBtn.textContent = "ارسال رسید برای تایید";
      }
    };
  }

  if (cryptoEnabled) {
    const cryptoBtn = box.querySelector("#pay-crypto-btn");
    const cryptoErr = box.querySelector("#crypto-pay-error");
    cryptoBtn.onclick = async () => {
      cryptoErr.textContent = "";
      cryptoBtn.disabled = true;
      cryptoBtn.textContent = "در حال ساخت فاکتور...";
      try {
        const res = await createCryptoInvoice();
        tg.HapticFeedback.notificationOccurred("success");
        box.innerHTML = `
          <div class="state-msg">
            <span class="ic">🪙</span>
            فاکتور پرداخت ساخته شد. روی دکمه‌ی زیر بزن، ارز و مبلغ رو انتخاب کن و پرداخت رو تکمیل کن.
            <br/>به‌محض تایید تراکنش روی بلاک‌چین، به‌صورت خودکار سفارش/کیف‌پول شما تسویه می‌شود.
          </div>
          <button class="btn" id="open-invoice-btn" style="width:100%;margin-top:12px">🔗 رفتن به صفحه‌ی پرداخت</button>
        `;
        box.querySelector("#open-invoice-btn").onclick = () => tg.openLink(res.invoice_url);
        tg.openLink(res.invoice_url);
      } catch (e) {
        cryptoErr.textContent = e.message;
        cryptoBtn.disabled = false;
        cryptoBtn.textContent = "🪙 پرداخت با ارز دیجیتال (تایید آنی)";
      }
    };
  }

  if (cardAutoEnabled) {
    const c2cBtn = box.querySelector("#pay-card-auto-btn");
    const c2cErr = box.querySelector("#card-auto-error");
    c2cBtn.onclick = async () => {
      c2cErr.textContent = "";
      c2cBtn.disabled = true;
      c2cBtn.textContent = "در حال رزرو مبلغ...";
      try {
        const res = await createCardAutoInvoice();
        tg.HapticFeedback.notificationOccurred("success");
        renderCardAutoPendingState(box, res, successText, checkCardAutoStatus);
      } catch (e) {
        c2cErr.textContent = e.message;
        c2cBtn.disabled = false;
        c2cBtn.textContent = "💳 کارت‌به‌کارت (تایید خودکار پیامکی)";
      }
    };
  }


  if (noapayEnabled) {
    const noapayBtn = box.querySelector("#pay-noapay-btn");
    const noapayErr = box.querySelector("#noapay-pay-error");
    noapayBtn.onclick = async () => {
      noapayErr.textContent = "";
      noapayBtn.disabled = true;
      noapayBtn.textContent = "در حال ساخت فاکتور...";
      try {
        const res = await createNoapayInvoice();
        box.innerHTML = `
          <div class="receipt-card">
            <div class="receipt-title">⭐ پرداخت با NoapayBot</div>
            <p class="hint-text">فاکتور ساخته شد. پرداخت را در صفحه‌ی NoapayBot تکمیل کن.</p>
            <button class="btn" id="open-noapay-invoice-btn" style="width:100%;margin-top:12px">🔗 رفتن به صفحه‌ی پرداخت</button>
          </div>`;
        box.querySelector("#open-noapay-invoice-btn").onclick = () => tg.openLink(res.payment_url);
      } catch (e) {
        noapayErr.textContent = e.message;
        noapayBtn.disabled = false;
        noapayBtn.textContent = "⭐ NoapayBot - استارز تلگرام (تایید آنی)";
      }
    };
  }
  if (abangatewayEnabled) {
    const abanBtn = box.querySelector("#pay-abangateway-btn");
    const abanErr = box.querySelector("#abangateway-pay-error");
    abanBtn.onclick = async () => {
      abanErr.textContent = "";
      abanBtn.disabled = true;
      abanBtn.textContent = "در حال ساخت فاکتور...";
      try {
        const res = await createAbangatewayInvoice();
        tg.HapticFeedback.notificationOccurred("success");
        box.innerHTML = `
          <div class="state-msg">
            <span class="ic">💠</span>
            فاکتور پرداخت «آبان گیت‌وی» ساخته شد. روی دکمه‌ی زیر بزن و پرداخت رو تکمیل کن.
            <br/>به‌محض تایید پرداخت، به‌صورت خودکار سفارش/کیف‌پول شما تسویه می‌شود.
          </div>
          <button class="btn" id="open-invoice-btn" style="width:100%;margin-top:12px">🔗 رفتن به صفحه‌ی پرداخت</button>
        `;
        box.querySelector("#open-invoice-btn").onclick = () => tg.openLink(res.payment_url);
        tg.openLink(res.payment_url);
      } catch (e) {
        abanErr.textContent = e.message;
        abanBtn.disabled = false;
        abanBtn.textContent = "💠 پرداخت با آبان گیت‌وی";
      }
    };
  }

  if (blupalEnabled) {
    const blupalBtn = box.querySelector("#pay-blupal-btn");
    const blupalErr = box.querySelector("#blupal-pay-error");
    blupalBtn.onclick = async () => {
      blupalErr.textContent = "";
      blupalBtn.disabled = true;
      blupalBtn.textContent = "در حال ساخت فاکتور...";
      try {
        const res = await createBlupalInvoice();
        tg.HapticFeedback.notificationOccurred("success");
        box.innerHTML = `
          <div class="state-msg">
            <span class="ic">💠</span>
            فاکتور پرداخت «بلوپال» ساخته شد. روی دکمه‌ی زیر بزن و پرداخت رو تکمیل کن.
            <br/>به‌محض تایید پرداخت، به‌صورت خودکار سفارش/کیف‌پول شما تسویه می‌شود.
          </div>
          <button class="btn" id="open-invoice-btn" style="width:100%;margin-top:12px">🔗 رفتن به صفحه‌ی پرداخت</button>
        `;
        box.querySelector("#open-invoice-btn").onclick = () => tg.openLink(res.payment_url);
        tg.openLink(res.payment_url);
      } catch (e) {
        blupalErr.textContent = e.message;
        blupalBtn.disabled = false;
        blupalBtn.textContent = "💠 پرداخت با بلوپال";
      }
    };
  }

  if (extraGateways.length && createExtraGatewayInvoice) {
    const xgErr = box.querySelector("#extra-gw-error");
    box.querySelectorAll(".extra-gw-btn").forEach((btn) => {
      const btnText = btn.textContent;
      btn.onclick = async () => {
        xgErr.textContent = "";
        box.querySelectorAll(".extra-gw-btn").forEach((b) => (b.disabled = true));
        btn.textContent = "در حال ساخت فاکتور...";
        try {
          const res = await createExtraGatewayInvoice(btn.dataset.key);
          tg.HapticFeedback.notificationOccurred("success");
          renderExtraGatewayInvoiceState(box, extraGateways.find((g) => g.key === btn.dataset.key), res);
        } catch (e) {
          xgErr.textContent = e.message;
          box.querySelectorAll(".extra-gw-btn").forEach((b) => (b.disabled = false));
          btn.textContent = btnText;
        }
      };
    });
  }

  if (customGateways.length && createCustomGatewayInvoice) {
    const cgErr = box.querySelector("#custom-gw-error");
    box.querySelectorAll(".custom-gw-btn").forEach((btn) => {
      const gwName = btn.textContent;
      btn.onclick = async () => {
        cgErr.textContent = "";
        box.querySelectorAll(".custom-gw-btn").forEach((b) => (b.disabled = true));
        btn.textContent = "در حال ساخت فاکتور...";
        try {
          const res = await createCustomGatewayInvoice(btn.dataset.key);
          tg.HapticFeedback.notificationOccurred("success");
          box.innerHTML = `
            <div class="state-msg">
              <span class="ic">🔌</span>
              فاکتور پرداخت ساخته شد. روی دکمه‌ی زیر بزن و پرداخت رو تکمیل کن.
              <br/>پس از تایید پرداخت، به‌صورت خودکار سفارش/کیف‌پول شما تسویه می‌شود.
            </div>
            <button class="btn" id="open-invoice-btn" style="width:100%;margin-top:12px">🔗 رفتن به صفحه‌ی پرداخت</button>
          `;
          if (res.invoice_url) {
            box.querySelector("#open-invoice-btn").onclick = () => tg.openLink(res.invoice_url);
            tg.openLink(res.invoice_url);
          } else {
            box.querySelector("#open-invoice-btn").style.display = "none";
          }
        } catch (e) {
          cgErr.textContent = e.message;
          box.querySelectorAll(".custom-gw-btn").forEach((b) => (b.disabled = false));
          btn.textContent = gwName;
        }
      };
    });
  }
}

// نمایش فاکتور ساخته‌شده‌ی درگاه‌های افزوده‌شده (زرین‌پال، آقای پرداخت، تترا۹۸، کیوب‌پی، NowPayments، استارز)
function renderExtraGatewayInvoiceState(box, gw, res) {
  const exact = res.exact_amount_toman ? `<br/>💰 مبلغ دقیق قابل پرداخت: ${fmt(res.exact_amount_toman)} تومان` : "";
  const stars = res.is_stars ? `<br/>⭐ ${fmt(res.payable_amount)} استارز` : "";
  box.innerHTML = `
    <div class="state-msg">
      <span class="ic">${escHtml(gw.icon)}</span>
      فاکتور پرداخت «${escHtml(gw.title)}» ساخته شد. روی دکمه‌ی زیر بزن و پرداخت رو تکمیل کن.${exact}${stars}
      <br/>به‌محض تایید پرداخت، سفارش/کیف‌پول شما خودکار تسویه می‌شود و نتیجه داخل ربات ارسال می‌شود.
    </div>
    <button class="btn" id="open-invoice-btn" style="width:100%;margin-top:12px">${res.is_stars ? "⭐ پرداخت با استارز" : "🔗 رفتن به صفحه‌ی پرداخت"}</button>
    ${res.bot_url ? `<button class="btn outline" id="open-bot-invoice-btn" style="width:100%;margin-top:8px">🤖 پرداخت از داخل ربات تترا۹۸</button>` : ""}
  `;
  const open = () => {
    if (res.is_stars) {
      tg.openInvoice(res.payment_url, (status) => {
        if (status === "paid") {
          box.innerHTML = `<div class="state-msg"><span class="ic">✅</span>پرداخت انجام شد. نتیجه به‌زودی داخل ربات ارسال می‌شود.</div>`;
        }
      });
    } else {
      tg.openLink(res.payment_url);
    }
  };
  box.querySelector("#open-invoice-btn").onclick = open;
  if (res.bot_url) box.querySelector("#open-bot-invoice-btn").onclick = () => tg.openTelegramLink(res.bot_url);
  open();
}

// نمایش «مبلغ یکتا + شماره کارت» بعد از انتخاب کارت‌به‌کارت خودکار، و بررسی دوره‌ای
// وضعیت فاکتور تا وقتی که پیامک بانک تطبیق داده شود (بدون نیاز به رفرش دستی کاربر).
// مبلغ هم به تومان هم به ریال قابل کپی است، چون بعضی اپ‌های بانکی مبلغ واریز را به
// ریال می‌خواهند و کاربر ممکن است دستی تایپ کند و اشتباه رقم بزند.
function renderCardAutoPendingState(box, invoice, successText, checkCardAutoStatus) {
  let remainingSeconds = Math.max(0, Math.round((new Date(invoice.expires_at + "Z") - new Date()) / 1000));
  let pollTimer = null;
  let countdownTimer = null;
  const amountRial = invoice.amount_rial || invoice.amount_toman * 10;

  const stop = () => {
    if (pollTimer) clearInterval(pollTimer);
    if (countdownTimer) clearInterval(countdownTimer);
  };

  const copyValue = (value, btn, label) => {
    navigator.clipboard.writeText(String(value)).then(() => {
      tg.HapticFeedback.notificationOccurred("success");
      const original = btn.textContent;
      btn.textContent = "✅ کپی شد";
      setTimeout(() => { btn.textContent = original; }, 1500);
    });
  };

  box.innerHTML = `
    <h3><span class="ic">💳</span>واریز خودکار (تایید با پیامک بانک)</h3>
    <div class="bank-card">
      <div class="bank-card-top">
        <div class="bank-card-chip"></div>
        <div class="bank-card-brand">${escHtml(invoice.bank_name || "SHOP PAY")}</div>
      </div>
      <div class="bank-card-number" id="c2c-card-number">${formatCardNumber(invoice.card_number)}</div>
      <div class="bank-card-bottom">
        <div>
          <div class="bank-card-holder-label">به نام</div>
          <div class="bank-card-holder">${escHtml(invoice.card_holder || "---")}</div>
        </div>
        <div class="bank-card-amount">${fmt(invoice.amount_toman)} تومان</div>
      </div>
    </div>

    <div class="hint-text" style="margin-top:10px;margin-bottom:4px">دقیقاً یکی از این دو مبلغ رو (بسته به این‌که اپ بانکت با تومانه یا ریال) کپی و واریز کن:</div>
    <div class="amount-copy-row" style="display:flex;gap:8px;margin-bottom:6px">
      <button class="copy-chip" id="copy-c2c-toman-btn" style="flex:1">📋 ${fmt(invoice.amount_toman)} تومان</button>
      <button class="copy-chip" id="copy-c2c-rial-btn" style="flex:1">📋 ${fmt(amountRial)} ریال</button>
    </div>
    <button class="copy-chip" id="copy-c2c-card-btn" style="width:100%;margin-bottom:8px">📋 کپی شماره کارت</button>

    <div class="state-msg" style="margin-top:4px">
      <span class="ic">⚠️</span>
      دقیقاً همین مبلغ رو واریز کن (نه یک ریال بیشتر یا کمتر). به‌محض دریافت پیامک بانک، این
      صفحه خودکار به‌روز می‌شود — نیازی به ارسال رسید نیست.
    </div>
    <div class="hint-text" id="c2c-countdown" style="text-align:center;margin-top:10px"></div>
    <div class="hint-text" id="c2c-poll-status" style="text-align:center;margin-top:4px">⏳ در حال بررسی وضعیت پرداخت...</div>
  `;

  box.querySelector("#copy-c2c-toman-btn").onclick = (ev) => copyValue(invoice.amount_toman, ev.currentTarget);
  box.querySelector("#copy-c2c-rial-btn").onclick = (ev) => copyValue(amountRial, ev.currentTarget);
  box.querySelector("#copy-c2c-card-btn").onclick = (ev) => copyValue(String(invoice.card_number).replace(/\D/g, ""), ev.currentTarget);

  const countdownEl = box.querySelector("#c2c-countdown");
  const statusEl = box.querySelector("#c2c-poll-status");

  const renderCountdown = () => {
    if (remainingSeconds <= 0) {
      countdownEl.textContent = "⏳ مهلت این مبلغ تمام شد.";
      return;
    }
    const m = Math.floor(remainingSeconds / 60);
    const s = remainingSeconds % 60;
    countdownEl.textContent = `⏳ اعتبار این مبلغ: ${m}:${String(s).padStart(2, "0")}`;
  };
  renderCountdown();
  countdownTimer = setInterval(() => {
    remainingSeconds -= 1;
    renderCountdown();
    if (remainingSeconds <= 0) clearInterval(countdownTimer);
  }, 1000);

  const poll = async () => {
    try {
      const status = await checkCardAutoStatus(invoice.invoice_id);
      if (status.status === "completed") {
        stop();
        tg.HapticFeedback.notificationOccurred("success");
        box.innerHTML = `<div class="state-msg"><span class="ic">✅</span>${successText}</div>`;
      } else if (status.status === "manual_review") {
        stop();
        statusEl.textContent = "⏳ مهلت تمام شد و برای بررسی دستی به ادمین ارسال شد.";
      }
    } catch (e) {
      // خطای موقت شبکه؛ در بررسی بعدی دوباره تلاش می‌شود.
    }
  };
  pollTimer = setInterval(poll, 4000);
  poll();
}

// ---------------------------------------------------------------------------
// تب فروشگاه
// ---------------------------------------------------------------------------‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
// عکس دسته/زیردسته: چون مسیر عکس نیاز به احراز هویت دارد، با fetch (هدر X-Init-Data) به‌صورت blob
// گرفته و در حافظه کش می‌شود تا با رفت‌وآمد بین دسته‌ها دوباره دانلود نشود.
const _catImgCache = {};
async function loadCategoryImage(catId) {
  const key = String(catId);
  if (_catImgCache[key] === undefined) {
    _catImgCache[key] = (async () => {
      try {
        const path = key.startsWith("payg-") ? `/api/payg/image?v=${key.slice(5)}` : `/api/catalog/categories/${catId}/image`;
        const res = await fetch(withTenant(path), { headers: { "X-Init-Data": initData } });
        if (!res.ok) return null;
        return URL.createObjectURL(await res.blob());
      } catch (e) { return null; }
    })();
  }
  return _catImgCache[key];
}

function hydrateCategoryImages(root) {
  root.querySelectorAll("img[data-cat-img]").forEach(async (img) => {
    const url = await loadCategoryImage(img.dataset.catImg);
    const frame = img.closest(".cat-frame");
    if (url) { img.src = url; img.onload = () => frame && frame.classList.add("loaded"); }
    else if (frame) { frame.classList.add("failed"); }
  });
}

const BUTTON_TINTS = { primary: ["#2563eb", "#000"], success: ["#16a34a", "#000"], danger: ["#dc2626", "#000"] };
function tintStyle(color) {
  const tint = BUTTON_TINTS[color];
  return tint ? `background:${tint[0]};border-color:${tint[0]};color:${tint[1]};--row-fg:${tint[1]};` : "";
}

let storeCategoryView = null; // null = دسته‌های اصلی، عدد = دسته‌ی انتخاب‌شده

async function renderStore() {
  content.innerHTML = skeleton(4);
  try {
    const categories = await api("/api/catalog");
    window._storeProducts = {};
    categories.forEach((c) => c.products.forEach((p) => { window._storeProducts[p.id] = p; }));
    window._storeCategories = categories;

    let customConfigRow = "";
    let buyGuideRow = "";
    let paygRow = "";
    if (storeCategoryView == null) {
      try {
        const paygInfo = await api("/api/payg/info");
        if (paygInfo.enabled) {
          const paygTint = tintStyle(paygInfo.button_color);
          const paygStyle = paygTint ? ` style="${paygTint}"` : "";
          paygRow = `<div class="list-row${paygTint ? " tinted" : ""}" id="payg-entry-row"${paygStyle}><div class="list-row-main">${paygInfo.image_version
            ? `<div class="cat-frame cat-frame-thumb"><img data-cat-img="payg-${paygInfo.image_version}" alt="" /></div>`
            : `<div class="list-row-ic">${escHtml(paygInfo.emoji || "💳")}</div>`}<div class="list-row-text"><span class="list-row-title">${escHtml(paygInfo.title || "پرداخت به‌ازای مصرف")}</span><span class="list-row-sub">بدون حجم و زمان ثابت؛ فقط مصرف واقعی از کیف پول کسر می‌شود</span></div></div><span class="list-row-chev">‹</span></div>`;
        }
      } catch (e) {}
      try {
        const cfgInfo = await api("/api/custom-config/info");
        if (cfgInfo.enabled || cfgInfo.reseller_available) {
          customConfigRow = `<div class="list-row" id="custom-config-entry-row"><div class="list-row-main"><div class="list-row-ic">🛠</div><div class="list-row-text"><span class="list-row-title">ساخت کانفیگ شخصی</span><span class="list-row-sub">${cfgInfo.reseller_available ? "با اعتبار نمایندگی یا خرید مستقیم" : "حجم و مدت دلخواه خودت را انتخاب کن"}</span></div></div><span class="list-row-chev">‹</span></div>`;
        }
      } catch (e) {}
      try {
        const bgInfo = await api("/api/buy-guide/config");
        if (bgInfo.enabled) {
          window._buyGuideQuestions = bgInfo.questions;
          buyGuideRow = `<div class="list-row" id="buy-guide-entry-row"><div class="list-row-main"><div class="list-row-ic">🤖</div><div class="list-row-text"><span class="list-row-title">راهنمای خرید هوشمند</span><span class="list-row-sub">با چند سوال کوتاه، محصول مناسبت را پیدا کن</span></div></div><span class="list-row-chev">‹</span></div>`;
        }
      } catch (e) {}
    }

    const selected = storeCategoryView == null ? null : categories.find((c) => Number(c.id) === Number(storeCategoryView));
    if (storeCategoryView != null && !selected) {
      storeCategoryView = null;
      return renderStore();
    }
    const parentId = selected ? Number(selected.id) : null;
    const knownCategoryIds = new Set(categories.map((c) => Number(c.id)));
    const visibleCategories = categories.filter((c) => {
      const pid = c.parent_id == null ? null : Number(c.parent_id);
      return parentId == null ? (pid == null || !knownCategoryIds.has(pid)) : pid === parentId;
    });
    const products = selected ? selected.products : [];
    const title = selected ? selected.name : "یک دسته را انتخاب کنید";
    const selectedDescription = selected && selected.description ? `<div class="hint-text" style="margin:4px 0 12px;white-space:pre-line;word-break:break-word">${escHtml(selected.description)}</div>` : "";
    const parentOfSelected = selected && selected.parent_id != null
      ? categories.find((c) => Number(c.id) === Number(selected.parent_id)) : null;

    content.innerHTML = `
      ${selected ? `<div class="list-row" id="store-back-row"><div class="list-row-main"><span class="list-row-ic">‹</span><div class="list-row-text"><span class="list-row-title">بازگشت ${parentOfSelected ? "به " + parentOfSelected.name : "به دسته‌بندی‌ها"}</span></div></div></div>` : `<div class="eyebrow">${title}</div>${buyGuideRow}${customConfigRow}${paygRow}`}
      ${selected && selected.has_image ? `<div class="cat-frame cat-frame-hero"><img data-cat-img="${selected.id}" alt="${escHtml(title)}" /></div>` : ""}
      ${selected ? `<div class="eyebrow">${escHtml(title)}</div>${selectedDescription}` : ""}
      ${visibleCategories.map((c) => `
        <div class="list-row${BUTTON_TINTS[c.button_color] ? " tinted" : ""}" data-cat="${c.id}" style="${tintStyle(c.button_color)}">
          <div class="list-row-main">${c.has_image
            ? `<div class="cat-frame cat-frame-thumb"><img data-cat-img="${c.id}" alt="" loading="lazy" /></div>`
            : `<div class="list-row-ic">🏬</div>`}<div class="list-row-text">
            <span class="list-row-title">${escHtml(c.name)}</span>
            <span class="list-row-sub"><span class="cat-count">${c.products.length} محصول · ${categories.filter(x => Number(x.parent_id) === Number(c.id)).length} زیردسته</span></span>
          </div></div><span class="list-row-chev">‹</span>
        </div>`).join("")}
      ${products.length ? `<div class="card"><h3><span class="ic">▣</span>محصولات ${title}</h3>
        ${products.map((p) => `<div class="product"><div><div class="product-name">${p.name}</div><div class="price">${priceHtml(p.price, p.original_price)}</div></div>
          <button class="btn small" ${(!p.is_auto_provision && p.stock <= 0) ? "disabled" : ""} onclick="openProductPurchase(${p.id})">${(!p.is_auto_provision && p.stock <= 0) ? "ناموجود" : "خرید"}</button></div>`).join("")}
      </div>` : ""}
      ${selected && !visibleCategories.length && !products.length ? `<div class="state-msg">در این دسته محصولی ثبت نشده است.</div>` : ""}
      ${!selected && !visibleCategories.length && !products.length && !buyGuideRow && !customConfigRow && !paygRow ? `<div class="state-msg"><span class="ic">◌</span>در حال حاضر محصولی موجود نیست.</div>` : ""}
    `;

    hydrateCategoryImages(content);
    const ccRow = document.getElementById("custom-config-entry-row");
    if (ccRow) ccRow.onclick = renderCustomConfigBuilder;
    const paygEntry = document.getElementById("payg-entry-row");
    if (paygEntry) paygEntry.onclick = renderPaygScreen;
    const bgRow = document.getElementById("buy-guide-entry-row");
    if (bgRow) bgRow.onclick = () => renderBuyGuide(0, {});
    content.querySelectorAll(".list-row[data-cat]").forEach((el) => {
      el.onclick = () => { storeCategoryView = Number(el.dataset.cat); renderStore(); };
    });
    const back = document.getElementById("store-back-row");
    if (back) back.onclick = () => {
      storeCategoryView = selected && selected.parent_id != null ? Number(selected.parent_id) : null;
      renderStore();
    };
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

function renderBuyGuide(step, answers) {
  const questions = window._buyGuideQuestions || [];
  if (step >= questions.length) return renderBuyGuideChat(answers);
  const q = questions[step];
  content.innerHTML = `
    <div class="list-row" id="bg-exit-row">
      <div class="list-row-main">
        <span class="list-row-ic">‹</span>
        <div class="list-row-text"><span class="list-row-title">بازگشت به فروشگاه</span></div>
      </div>
    </div>
    <div class="eyebrow">🤖 راهنمای خرید (${step + 1} از ${questions.length})</div>
    <div class="card">
      <h3>${escHtml(q.q)}</h3>
      ${q.options.map((o, i) => `<button class="btn outline" style="display:block;width:100%;margin-bottom:8px" data-bg-opt="${i}">${escHtml(o.label)}</button>`).join("")}
      <div style="display:flex;gap:8px;margin-top:6px">
        ${step > 0 ? `<button class="btn outline small" id="bg-prev">⬅️ قبلی</button>` : ""}
        <button class="btn outline small" id="bg-skip">⏭ رد کردن</button>
      </div>
    </div>`;
  document.getElementById("bg-exit-row").onclick = () => { storeCategoryView = null; renderStore(); };
  content.querySelectorAll("[data-bg-opt]").forEach((el) => {
    el.onclick = () => {
      const next = Object.assign({}, answers);
      next[q.key] = q.options[parseInt(el.dataset.bgOpt, 10)].value;
      renderBuyGuide(step + 1, next);
    };
  });
  document.getElementById("bg-skip").onclick = () => renderBuyGuide(step + 1, answers);
  const prev = document.getElementById("bg-prev");
  if (prev) prev.onclick = () => renderBuyGuide(step - 1, answers);
}

function renderBuyGuideChat(answers) {
  content.innerHTML = `
    <div class="list-row" id="bg-exit-row">
      <div class="list-row-main">
        <span class="list-row-ic">‹</span>
        <div class="list-row-text"><span class="list-row-title">بازگشت به فروشگاه</span></div>
      </div>
    </div>
    <div class="chat-wrap">
      <div class="chat-messages" id="bg-chat-messages">${skeleton(2)}</div>
      <form class="chat-input-row" id="bg-chat-form">
        <input type="text" id="bg-chat-input" placeholder="سوال بیشتری داری؟ همینجا بپرس..." autocomplete="off" />
        <button type="submit" class="chat-send-btn" aria-label="ارسال">
          <svg viewBox="0 0 24 24" fill="none"><path d="M4 12 20 4l-6 16-3-7-7-1Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>
        </button>
      </form>
    </div>`;
  document.getElementById("bg-exit-row").onclick = () => { storeCategoryView = null; renderStore(); };
  const box = document.getElementById("bg-chat-messages");
  const input = document.getElementById("bg-chat-input");
  const addBubble = (sender, text, productId) => {
    if (box.querySelector(".skeleton-block, .state-msg")) box.innerHTML = "";
    const bubble = document.createElement("div");
    bubble.className = `chat-bubble ${sender === "user" ? "mine" : "admin"}`;
    bubble.innerHTML = `<div class="chat-text"></div>`;
    bubble.querySelector(".chat-text").textContent = text;
    const p = productId ? (window._storeProducts || {})[productId] : null;
    if (p) {
      const btn = document.createElement("button");
      btn.className = "btn small";
      btn.style.marginTop = "8px";
      btn.textContent = `🛒 خرید ${p.name}`;
      btn.onclick = () => openProductPurchase(productId);
      bubble.appendChild(btn);
    }
    box.appendChild(bubble);
    box.scrollTop = box.scrollHeight;
  };
  const send = async (payload, userText) => {
    if (userText) addBubble("user", userText);
    input.disabled = true;
    try {
      const res = await api("/api/buy-guide/chat", { method: "POST", body: JSON.stringify(Object.assign({ answers }, payload)) });
      addBubble("ai", res.message, res.product_id);
      if (res.escalated) notify("گفتگو برای پشتیبانی انسانی هم ارسال شد. 🙏");
    } catch (e) {
      addBubble("ai", "خطا: " + e.message);
    } finally {
      input.disabled = false;
      input.focus();
    }
  };
  document.getElementById("bg-chat-form").onsubmit = (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    input.value = "";
    send({ message: text }, text);
  };
  send({ start: true }, "");
}

function enterStoreTab() {
  storeCategoryView = null;
  renderStore();
}

function openProductPurchase(productId) {
  const p = (window._storeProducts || {})[productId];
  if (!p) return;
  renderPurchasePanel(productId, p, 1, null);
}

async function renderPurchasePanel(productId, p, quantity, discountCode) {
  const maxQuantity = p.is_auto_provision ? 999 : Math.max(1, Number(p.stock || 0));
  quantity = Math.max(1, Math.min(quantity, maxQuantity));
  let tier = { percent: 0, amount: 0, total: p.price * quantity, total_after: p.price * quantity, title: "", icon: "" };
  try {
    tier = await api(`/api/tier-quote?product_id=${productId}&quantity=${quantity}`);
  } catch (e) {}
  const step = tier.title ? 10 : 0;
  content.innerHTML = `
    <button class="btn outline small" id="back-to-store-btn" style="width:auto;margin-bottom:12px">→ بازگشت به فروشگاه</button>
    <div class="eyebrow">خرید محصول</div>
    <div class="card">
      <h3><span class="ic">📦</span>${p.name}</h3>
      <div class="stat-row"><span>قیمت واحد</span><b>${priceHtml(p.price, p.original_price)}</b></div>
      ${p.is_auto_provision
        ? `<div class="stat-row"><span>تأمین</span><b>⚡️ خودکار و لحظه‌ای</b></div>`
        : `<div class="stat-row"><span>موجودی</span><b>${p.stock} عدد</b></div>`}
      <div class="qty-stepper">
        <button class="btn small outline" id="qty-dec-btn" ${quantity <= 1 ? "disabled" : ""}>➖</button>
        <span class="qty-value">${quantity}</span>
        <button class="btn small outline" id="qty-inc-btn" ${quantity >= maxQuantity ? "disabled" : ""}>➕</button>
      </div>
      ${step ? `
      <div class="qty-stepper">
        <button class="btn small outline" id="qty-dec-bulk-btn" ${quantity <= 1 ? "disabled" : ""}>➖${step}</button>
        <button class="btn small outline" id="qty-inc-bulk-btn" ${quantity >= maxQuantity ? "disabled" : ""}>➕${step}</button>
      </div>` : ""}
      <input class="input" id="purchase-discount-code" type="text" placeholder="کد تخفیف (اختیاری)"
        value="${discountCode ? escHtml(discountCode) : ""}" style="direction:ltr;text-align:left;margin-top:10px" />
      ${tier.amount > 0 ? `
      <div class="stat-row" style="margin-top:10px"><span>جمع کل</span><b>${fmt(tier.total)} تومان</b></div>
      <div class="stat-row"><span>${tier.icon} تخفیف سطح ${escHtml(tier.title)} (${tier.percent}٪)</span><b>-${fmt(tier.amount)} تومان</b></div>
      <div class="stat-row"><span>مبلغ پس از تخفیف سطح</span><b>${fmt(tier.total_after)} تومان</b></div>`
      : `<div class="stat-row" style="margin-top:10px"><span>جمع کل</span><b>${fmt(tier.total)} تومان</b></div>`}
      <button class="btn" id="confirm-purchase-btn" style="margin-top:10px">✅ تایید و ادامه</button>
      <button class="btn outline" id="add-to-cart-btn" style="margin-top:8px">🛒 افزودن به سبد خرید</button>
      <button class="btn outline" id="open-cart-btn" style="margin-top:8px">مشاهده‌ی سبد خرید</button>
    </div>
  `;
  const currentCode = () => document.getElementById("purchase-discount-code").value.trim();
  const bindQty = (id, delta) => {
    const el = document.getElementById(id);
    if (el) el.onclick = () => renderPurchasePanel(productId, p, Math.max(1, Math.min(quantity + delta, maxQuantity)), currentCode());
  };
  document.getElementById("back-to-store-btn").onclick = renderStore;
  bindQty("qty-dec-btn", -1);
  bindQty("qty-inc-btn", 1);
  bindQty("qty-dec-bulk-btn", -step);
  bindQty("qty-inc-bulk-btn", step);
  document.getElementById("confirm-purchase-btn").onclick = () => {
    buyProduct(productId, quantity, currentCode() || null);
  };
  document.getElementById("open-cart-btn").onclick = () => renderCart();
  document.getElementById("add-to-cart-btn").onclick = async () => {
    try {
      await api("/api/cart", { method: "POST", body: JSON.stringify({ product_id: Number(productId), quantity, add: true }) });
      tg.HapticFeedback.notificationOccurred("success");
      notify("✅ به سبد خرید اضافه شد.");
    } catch (e) {
      notify("خطا: " + e.message);
    }
  };
}

async function renderCart(discountCode) {
  let cart;
  try {
    cart = await api(`/api/cart?discount_code=${encodeURIComponent(discountCode || "")}`);
  } catch (e) {
    notify("خطا: " + e.message);
    return;
  }
  const rows = cart.lines.map((l) => `
    <div class="card">
      <h3><span class="ic">📦</span>${escHtml(l.name)}</h3>
      <div class="stat-row"><span>${l.error ? `⛔️ ${escHtml(l.error)}` : "جمع"}</span><b>${l.error ? "" : `${fmt(l.total)} تومان`}</b></div>
      <div class="qty-stepper">
        <button class="btn small outline" data-cart-id="${l.product_id}" data-cart-qty="${l.quantity - 1}">➖</button>
        <span class="qty-value">${l.quantity}</span>
        <button class="btn small outline" data-cart-id="${l.product_id}" data-cart-qty="${l.quantity + 1}">➕</button>
        <button class="btn small outline" data-cart-id="${l.product_id}" data-cart-qty="0">🗑</button>
      </div>
      ${l.max_users ? `<label class="hint-text">👥 تعداد کاربر</label>
      <select class="input" data-cart-users="${l.product_id}">
        ${Array.from({ length: l.max_users }, (_, i) => `<option value="${i + 1}" ${i + 1 === l.users ? "selected" : ""}>${i + 1}</option>`).join("")}
      </select>` : ""}
      ${l.can_name ? `<input class="input" data-cart-name="${l.product_id}" placeholder="نام کانفیگ (خالی = خودکار)"
        value="${escHtml(l.name_suffix || "")}" style="direction:ltr;text-align:left;margin-top:8px" />` : ""}
    </div>`).join("");
  content.innerHTML = `
    <button class="btn outline small" id="back-to-store-btn" style="width:auto;margin-bottom:12px">→ بازگشت به فروشگاه</button>
    <div class="eyebrow">سبد خرید</div>
    ${cart.lines.length ? `${rows}
    <div class="card">
      <input class="input" id="cart-discount-code" type="text" placeholder="کد تخفیف (اختیاری)"
        value="${escHtml(discountCode || "")}" style="direction:ltr;text-align:left" />
      <button class="btn outline small" id="cart-apply-code" style="margin-top:8px">اعمال کد</button>
      ${cart.discount_error ? `<div class="hint-text">⚠️ ${escHtml(cart.discount_error)}</div>` : ""}
      ${cart.tier_discount ? `<div class="stat-row"><span>تخفیف سطح</span><b>-${fmt(cart.tier_discount)} تومان</b></div>` : ""}
      ${cart.discount ? `<div class="stat-row"><span>تخفیف کد</span><b>-${fmt(cart.discount)} تومان</b></div>` : ""}
      <div class="stat-row"><span>قابل پرداخت</span><b>${fmt(cart.payable)} تومان</b></div>
      <label class="hint-text"><input type="checkbox" id="cart-use-wallet" checked /> استفاده از موجودی کیف پول</label>
      <button class="btn" id="cart-checkout-btn" style="margin-top:10px" ${cart.has_error ? "disabled" : ""}>✅ ادامه و پرداخت</button>
    </div>` : `<div class="card"><div class="hint-text">سبد خرید شما خالی است.</div></div>`}
  `;
  document.getElementById("back-to-store-btn").onclick = renderStore;
  if (!cart.lines.length) return;
  const code = () => document.getElementById("cart-discount-code").value.trim();
  document.getElementById("cart-apply-code").onclick = () => renderCart(code());
  content.querySelectorAll("[data-cart-id]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api("/api/cart", { method: "POST", body: JSON.stringify({ product_id: Number(btn.dataset.cartId), quantity: Number(btn.dataset.cartQty) }) });
      } catch (e) {
        notify("خطا: " + e.message);
      }
      renderCart(code());
    };
  });
  const saveOption = async (body) => {
    try {
      await api("/api/cart/option", { method: "POST", body: JSON.stringify(body) });
    } catch (e) {
      notify("خطا: " + e.message);
    }
    renderCart(code());
  };
  content.querySelectorAll("[data-cart-users]").forEach((el) => {
    el.onchange = () => saveOption({ product_id: Number(el.dataset.cartUsers), users: Number(el.value) });
  });
  content.querySelectorAll("[data-cart-name]").forEach((el) => {
    el.onchange = () => saveOption({ product_id: Number(el.dataset.cartName), name: el.value.trim() });
  });
  const payBtn = document.getElementById("cart-checkout-btn");
  payBtn.onclick = async () => {
    payBtn.disabled = true;
    try {
      const result = await api("/api/cart/checkout", {
        method: "POST",
        body: JSON.stringify({ discount_code: code() || null, use_wallet: document.getElementById("cart-use-wallet").checked }),
      });
      await showOrderPayment(result, cart.lines[0].product_id);
    } catch (e) {
      payBtn.disabled = false;
      notify("خطا: " + e.message);
    }
  };
}

async function showOrderPayment(result, productId) {
  if (result.status === "approved") {
    tg.HapticFeedback.notificationOccurred("success");
    notify("✅ خرید تایید شد! از تب خانه لینک را ببینید.");
    bootstrapEntryGates();
  } else {
    content.innerHTML = `
      <button class="btn outline small" id="back-to-store-btn" style="width:auto;margin-bottom:12px">→ بازگشت به فروشگاه</button>
      <div class="eyebrow">پرداخت سفارش</div>
      <div class="card" id="order-payment-card"></div>
    `;
    document.getElementById("back-to-store-btn").onclick = renderStore;
    if (result.can_free) {
      content.insertAdjacentHTML("beforeend", `<button class="btn outline" id="cart-free-btn">🎁 دریافت رایگان (مدیر)</button>`);
      document.getElementById("cart-free-btn").onclick = async () => {
        try {
          await showOrderPayment(await api(`/api/cart/free/${result.order_id}`, { method: "POST" }), productId);
        } catch (e) {
          notify("خطا: " + e.message);
        }
      };
    }
    const customGateways = result.custom_gateways || await fetchCustomGateways(result.final_price, productId);
    renderReceiptCard(document.getElementById("order-payment-card"), {
      amount: result.final_price,
      cardNumber: result.card_number,
      cardHolder: result.card_holder,
      cardToCardEnabled: result.card_to_card_enabled,
      successText: "رسید ارسال شد. پس از تایید ادمین، کانفیگ از تب خانه در دسترس شما خواهد بود.",
      sendReceipt: async (file) => {
        const fd = new FormData();
        fd.append("photo", file);
        await apiUpload(`/api/orders/${result.order_id}/receipt`, fd);
      },
      cryptoEnabled: result.crypto_enabled,
      createCryptoInvoice: async () => api(`/api/orders/${result.order_id}/crypto-invoice`, { method: "POST" }),
      cardAutoEnabled: result.card_to_card_auto_enabled,
      createCardAutoInvoice: async () => api(`/api/orders/${result.order_id}/card-auto-invoice`, { method: "POST" }),
      checkCardAutoStatus: async (invoiceId) => api(`/api/card-auto-invoice/${invoiceId}/status`),
      noapayEnabled: result.noapay_enabled,
      createNoapayInvoice: async () => api(`/api/orders/${result.order_id}/noapay-invoice`, { method: "POST" }),
      abangatewayEnabled: result.abangateway_enabled,
      createAbangatewayInvoice: async () => api(`/api/orders/${result.order_id}/abangateway-invoice`, { method: "POST" }),
      blupalEnabled: result.blupal_enabled,
      createBlupalInvoice: async () => api(`/api/orders/${result.order_id}/blupal-invoice`, { method: "POST" }),
      extraGateways: result.extra_gateways,
      createExtraGatewayInvoice: async (key) => api(`/api/orders/${result.order_id}/extra-invoice/${key}`, { method: "POST" }),
      customGateways,
      createCustomGatewayInvoice: async (key) => api(`/api/orders/${result.order_id}/custom-invoice/${key}`, { method: "POST" }),
    });
  }
}

async function buyProduct(productId, quantity, code) {
  try {
    const result = await api("/api/orders", {
      method: "POST",
      body: JSON.stringify({ product_id: productId, quantity: quantity || 1, discount_code: code || null }),
    });
    await showOrderPayment(result, productId);
  } catch (e) {
    notify("خطا: " + e.message);
  }
}

// ---------------------------------------------------------------------------
// ساخت کانفیگ شخصی (اتصال مستقیم به پنل VPN) - معادل CustomConfigFlow ربات؛
// از داخل تب فروشگاه در دسترس است.
// ---------------------------------------------------------------------------

function _randomCustomUsername() {
  const chars = "abcdefghijklmnopqrstuvwxyz0123456789";
  let s = "u";
  for (let i = 0; i < 8; i++) s += chars[Math.floor(Math.random() * chars.length)];
  return s;
}

// قیمت محصول؛ اگر قیمت قبل از تخفیف بزرگ‌تر باشد، قیمت قبلی خط‌خورده کنارش نشان داده می‌شود.
function priceHtml(price, originalPrice) {
  const strike = originalPrice && Number(originalPrice) > Number(price)
    ? `<s class="hint-text">${fmt(originalPrice)}</s> `
    : "";
  return `${strike}${fmt(price)} تومان`;
}

function _priceForVolume(tiers, gb) {
  for (const t of tiers) {
    if (gb >= t.from_gb && (t.to_gb == null || gb <= t.to_gb)) return gb * t.price_per_gb;
  }
  return 0;
}

async function renderPaygScreen() {
  content.innerHTML = skeleton(3);
  try {
    const info = await api("/api/payg/info");
    if (!info.enabled) {
      content.innerHTML = `<div class="state-msg"><span class="ic">◌</span>این بخش در حال حاضر غیرفعال است.</div>`;
      return;
    }
    const stats = info.active ? `
      <div class="stat-row"><span>هزینه این ماه</span><b>${fmt(info.spent)} تومان</b></div>
      <div class="stat-row"><span>مصرف ثبت‌شده</span><b>${fmt(info.used_gb)} گیگ</b></div>
      <div class="stat-row"><span>سرویس‌های متصل</span><b>${fmt(info.services_count)} از ${fmt(info.max_services)}</b></div>` : "";
    const services = info.services.length ? `
      <div class="card">
        <h3><span class="ic">🔗</span>سرویس‌های مصرفی من</h3>
        ${info.services.map((sv) => `
          <div class="stat-row"><span>${escHtml(sv.username)}${sv.panel ? " · " + escHtml(sv.panel) : ""}</span></div>
          <div class="code" style="word-break:break-all;direction:ltr;text-align:left;margin:6px 0">${escHtml(sv.link)}</div>
          <button class="btn outline small payg-copy" data-link="${escHtml(sv.link)}" style="margin-bottom:10px">📋 کپی لینک</button>`).join("")}
      </div>` : "";
    const history = info.history.length ? `
      <div class="card">
        <h3><span class="ic">🧾</span>آخرین برداشت‌ها</h3>
        ${info.history.map((h) => `<div class="stat-row"><span>${h.kind} · ${escHtml(h.detail)}<br><small class="hint-text">${escHtml(h.at)}</small></span><b>${fmt(h.amount)} تومان</b></div>`).join("")}
      </div>` : "";
    content.innerHTML = `
      <button class="btn outline small" id="payg-back-btn" style="width:auto;margin-bottom:12px">→ بازگشت به فروشگاه</button>
      <div class="eyebrow">${escHtml(info.emoji || "💳")} ${escHtml(info.title || "پرداخت به‌ازای مصرف")}</div>
      <div class="card">
        ${info.free ? `<div class="hint-text" style="margin-bottom:8px">🎁 حساب شما مدیریتی است؛ بدون کسر از کیف پول و بدون سقف حجم.</div>` : ""}
        <div class="stat-row"><span>موجودی کیف پول</span><b>${fmt(info.balance)} تومان</b></div>
        ${info.min_balance && !info.free ? `<div class="stat-row"><span>حداقل موجودی برای ساخت سرویس</span><b>${fmt(info.min_balance)} تومان</b></div>` : ""}
        ${stats}
        <div class="hint-text" style="margin-top:8px">حجم و زمان ثابت ندارید؛ هزینه ترافیک مصرفی، روزهای فعال و ظرفیت کاربران از کیف پول شما کسر و مصرف هر ${escHtml(info.cycle)} تسویه می‌شود.</div>
        ${info.blocker ? `<div class="hint-text" style="margin-top:10px;color:#dc2626;white-space:pre-line">${escHtml(info.blocker)}</div>` : ""}
        <button class="btn" id="payg-create-btn" style="margin-top:12px" ${info.can_provision ? "" : "disabled"}>🚀 ساخت سرویس مصرفی جدید</button>
        <button class="btn outline" id="payg-topup-btn" style="margin-top:8px">💰 شارژ کیف پول</button>
      </div>
      ${services}${history}`;
    document.getElementById("payg-back-btn").onclick = renderStore;
    document.getElementById("payg-topup-btn").onclick = () => switchTab("wallet");
    const createBtn = document.getElementById("payg-create-btn");
    createBtn.onclick = () => submitPaygProvision(createBtn);
    content.querySelectorAll(".payg-copy").forEach((el) => {
      el.onclick = () => navigator.clipboard.writeText(el.dataset.link).then(() => notify("لینک کپی شد."));
    });
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

async function submitPaygProvision(btn) {
  if (btn) { btn.disabled = true; btn.textContent = "در حال ساخت سرویس..."; }
  try {
    const result = await api("/api/payg/provision", { method: "POST" });
    tg.HapticFeedback.notificationOccurred("success");
    content.innerHTML = `
      <div class="eyebrow">💳 سرویس مصرفی شما آماده شد</div>
      <div class="card">
        <div class="stat-row"><span>نام کاربری</span><b style="direction:ltr">${escHtml(result.username)}</b></div>
        ${result.multi ? `<div class="stat-row"><span>مقصدها</span><b>${fmt(result.panels)} پنل + ${fmt(result.nodes)} نود</b></div>` : ""}
        <div class="stat-row"><span>حجم / مدت</span><b>به‌ازای مصرف · بدون انقضای ثابت</b></div>
        <div class="hint-text" style="margin:8px 0">${result.free ? "🎁 رایگان برای مدیریت؛ هزینه‌ای کسر نمی‌شود." : "💳 هزینه از کیف پول تومانی شما کسر می‌شود."} مصرف هر ${escHtml(result.cycle)} تسویه می‌شود.</div>
        <div class="stat-row"><span>لینک اشتراک</span></div>
        <div class="code" style="word-break:break-all;direction:ltr;text-align:left;margin-top:6px">${escHtml(result.link)}</div>
        <button class="btn outline small" id="payg-copy-btn" style="margin-top:10px">📋 کپی لینک</button>
        <button class="btn outline small" id="payg-done-btn" style="margin-top:10px">مشاهده وضعیت مصرف</button>
      </div>`;
    document.getElementById("payg-copy-btn").onclick = () => navigator.clipboard.writeText(result.link).then(() => notify("لینک کپی شد."));
    document.getElementById("payg-done-btn").onclick = renderPaygScreen;
  } catch (e) {
    notify("خطا: " + e.message);
    renderPaygScreen();
  }
}

async function renderCustomConfigBuilder() {
  content.innerHTML = skeleton(3);
  try {
    const info = await api("/api/custom-config/info");
    if (!info.enabled && !info.reseller_available) {
      content.innerHTML = `<div class="state-msg"><span class="ic">◌</span>این بخش در حال حاضر غیرفعال است.</div>`;
      return;
    }
    let useCredit = info.reseller_available; // اگه اعتبار نمایندگی داره، پیش‌فرض روی رایگان باشه
    let username = _randomCustomUsername();
    let volume = info.reseller_available ? Math.min(info.reseller_credit_gb, 10) || 1 : info.min_gb;

    const draw = () => {
      const price = useCredit ? 0 : _priceForVolume(info.tiers, volume);
      content.innerHTML = `
        <button class="btn outline small" id="back-to-store-btn" style="width:auto;margin-bottom:12px">→ بازگشت به فروشگاه</button>
        <div class="eyebrow">🛠 ساخت کانفیگ شخصی</div>
        <div class="card">
          ${info.reseller_available ? `
            <div class="stat-row">
              <span>روش ساخت</span>
              <div>
                <button class="btn small ${useCredit ? "" : "outline"}" id="cc-mode-credit">اعتبار نمایندگی (${fmt(info.reseller_credit_gb)} گیگ)</button>
                <button class="btn small ${useCredit ? "outline" : ""}" id="cc-mode-pay">خرید</button>
              </div>
            </div>` : ""}
          <label class="field-label">نام کاربری</label>
          <div style="display:flex;gap:8px">
            <input class="input" id="cc-username" type="text" value="${escHtml(username)}" style="direction:ltr;text-align:left" />
            <button class="btn outline small" id="cc-random-btn">🎲 تصادفی</button>
          </div>
          <label class="field-label" style="margin-top:10px">حجم (گیگابایت)</label>
          <input class="input" id="cc-volume" type="number" value="${volume}"
            min="${useCredit ? 1 : info.min_gb}" max="${useCredit ? info.reseller_credit_gb : info.max_gb}" style="direction:ltr;text-align:left" />
          <div class="stat-row" style="margin-top:8px"><span>مدت اعتبار</span><b>${info.duration_days} روز</b></div>
          ${!useCredit ? `
            <div class="pricing-table" style="margin-top:10px;font-size:13px">
              ${info.tiers.map((t) => `<div class="stat-row"><span>${t.from_gb} تا ${t.to_gb == null ? "به‌بالا" : t.to_gb} گیگ</span><b>${fmt(t.price_per_gb)} تومان/گیگ</b></div>`).join("")}
            </div>
            <div class="stat-row" style="margin-top:10px"><span>موجودی کیف پول</span><b>${fmt(info.wallet_credit)} تومان</b></div>
          ` : ""}
          <div class="stat-row" style="margin-top:10px"><span>${useCredit ? "هزینه" : "جمع کل"}</span><b>${useCredit ? "رایگان (از اعتبار)" : fmt(price) + " تومان"}</b></div>
          <button class="btn" id="cc-submit-btn" style="margin-top:10px">✅ ساخت کانفیگ</button>
        </div>
      `;
      document.getElementById("back-to-store-btn").onclick = renderStore;
      if (info.reseller_available) {
        document.getElementById("cc-mode-credit").onclick = () => { useCredit = true; volume = Math.min(volume, info.reseller_credit_gb) || 1; draw(); };
        document.getElementById("cc-mode-pay").onclick = () => { useCredit = false; volume = Math.max(volume, info.min_gb); draw(); };
      }
      document.getElementById("cc-random-btn").onclick = () => { username = _randomCustomUsername(); draw(); };
      document.getElementById("cc-username").oninput = (e) => { username = e.target.value; };
      document.getElementById("cc-volume").oninput = (e) => { volume = parseInt(e.target.value, 10) || 0; };
      document.getElementById("cc-submit-btn").onclick = () => submitCustomConfig(username, volume, useCredit, info);
    };
    draw();
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

async function submitCustomConfig(username, volumeGb, useCredit, info) {
  username = (username || "").trim();
  if (!/^[A-Za-z0-9_]{3,20}$/.test(username)) {
    notify("نام کاربری نامعتبر است. فقط حروف انگلیسی، عدد و آندرلاین، بین ۳ تا ۲۰ کاراکتر.");
    return;
  }
  if (!volumeGb || volumeGb <= 0) { notify("حجم را درست وارد کنید."); return; }
  try {
    const result = await api("/api/custom-configs", {
      method: "POST",
      body: JSON.stringify({ username, volume_gb: volumeGb, use_credit: !!useCredit }),
    });
    if (result.status === "approved") {
      tg.HapticFeedback.notificationOccurred("success");
      content.innerHTML = `
        <div class="eyebrow">🛠 کانفیگ شخصی شما آماده شد</div>
        <div class="card">
          <div class="stat-row"><span>لینک اشتراک</span></div>
          <div class="code" style="word-break:break-all;direction:ltr;text-align:left;margin-top:6px">${escHtml(result.link)}</div>
          <button class="btn outline small" id="cc-copy-btn" style="margin-top:10px">📋 کپی لینک</button>
        </div>
      `;
      document.getElementById("cc-copy-btn").onclick = () => {
        navigator.clipboard.writeText(result.link).then(() => notify("لینک کپی شد."));
      };
    } else {
      content.innerHTML = `
        <button class="btn outline small" id="back-to-store-btn" style="width:auto;margin-bottom:12px">→ بازگشت به فروشگاه</button>
        <div class="eyebrow">پرداخت کانفیگ شخصی</div>
        <div class="card" id="cc-payment-card"></div>
      `;
      document.getElementById("back-to-store-btn").onclick = renderStore;
      const customGateways2 = await fetchCustomGateways(result.final_price, null, true);
      renderReceiptCard(document.getElementById("cc-payment-card"), {
        amount: result.final_price,
        cardNumber: result.card_number,
        cardHolder: result.card_holder,
        cardToCardEnabled: result.card_to_card_enabled,
        successText: "رسید ارسال شد. پس از تایید ادمین، کانفیگ از تب خانه در دسترس شما خواهد بود.",
        sendReceipt: async (file) => {
          const fd = new FormData();
          fd.append("photo", file);
          await apiUpload(`/api/orders/${result.order_id}/receipt`, fd);
        },
        cryptoEnabled: result.crypto_enabled,
        createCryptoInvoice: async () => api(`/api/orders/${result.order_id}/crypto-invoice`, { method: "POST" }),
        cardAutoEnabled: result.card_to_card_auto_enabled,
        createCardAutoInvoice: async () => api(`/api/orders/${result.order_id}/card-auto-invoice`, { method: "POST" }),
        checkCardAutoStatus: async (invoiceId) => api(`/api/card-auto-invoice/${invoiceId}/status`),
        noapayEnabled: result.noapay_enabled,
        createNoapayInvoice: async () => api(`/api/orders/${result.order_id}/noapay-invoice`, { method: "POST" }),
        abangatewayEnabled: result.abangateway_enabled,
        createAbangatewayInvoice: async () => api(`/api/orders/${result.order_id}/abangateway-invoice`, { method: "POST" }),
        blupalEnabled: result.blupal_enabled,
        createBlupalInvoice: async () => api(`/api/orders/${result.order_id}/blupal-invoice`, { method: "POST" }),
        extraGateways: result.extra_gateways,
        createExtraGatewayInvoice: async (key) => api(`/api/orders/${result.order_id}/extra-invoice/${key}`, { method: "POST" }),
        customGateways: customGateways2,
        createCustomGatewayInvoice: async (key) => api(`/api/orders/${result.order_id}/custom-invoice/${key}`, { method: "POST" }),
      });
    }
  } catch (e) {
    notify("خطا: " + e.message);
  }
}

// ---------------------------------------------------------------------------
// تب گردونه شانس -> دستگاه جکپات با ۳ رول
// ---------------------------------------------------------------------------
const SLOT_SYMBOLS = ["🍒", "🍋", "🔔", "⭐", "💎", "7️⃣"];
const JACKPOT_SYMBOL = "💎";

let pinballCtl = null;

function stopPinball() {
  if (pinballCtl) {
    try { pinballCtl.destroy(); } catch (_) {}
    pinballCtl = null;
  }
}

function loadPinballScript() {
  if (window.ShopVPNPinball) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const el = document.createElement("script");
    const meta = document.querySelector('meta[name="asset-version"]');
    const v = meta && meta.content ? "?v=" + encodeURIComponent(meta.content) : "";
    el.src = "pinball.js" + v;
    el.onload = resolve;
    el.onerror = () => reject(new Error("بارگذاری بازی ناموفق بود."));
    document.head.appendChild(el);
  });
}

async function renderPinball() {
  stopPinball();
  content.innerHTML = skeleton(1);
  try {
    await loadPinballScript();
    content.innerHTML = "";
    pinballCtl = window.ShopVPNPinball.mount(content);
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

async function renderWheel() {
  content.innerHTML = skeleton(1);
  try {
    const status = await api("/api/wheel");
    if (!status.enabled) {
      content.innerHTML = `<div class="state-msg"><span class="ic">◌</span>گردونه شانس غیرفعال است.</div>`;
      return;
    }
    content.innerHTML = `
      <div class="jackpot">
        <div class="jackpot-title"><span class="bulb"></span>جکپات شانس<span class="bulb"></span></div>
        <div class="marquee">${'<span class="lamp"></span>'.repeat(10)}</div>
        <div class="reels">
          <div class="reel" id="reel-0"><span class="reel-symbol">🍒</span></div>
          <div class="reel" id="reel-1"><span class="reel-symbol">⭐</span></div>
          <div class="reel" id="reel-2"><span class="reel-symbol">🔔</span></div>
        </div>
        <button class="spin-cta" id="spin-btn" ${status.can_spin ? "" : "disabled"}>
          ${status.can_spin ? "بکش! 🎰" : `⏳ ${status.remaining_hours} ساعت`}
        </button>
        <div id="jackpot-result"></div>
      </div>
    `;
    if (status.can_spin) {
      document.getElementById("spin-btn").onclick = spinWheel;
    }
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

function randomSymbol() {
  return SLOT_SYMBOLS[Math.floor(Math.random() * SLOT_SYMBOLS.length)];
}

async function spinWheel() {
  const btn = document.getElementById("spin-btn");
  const reels = [0, 1, 2].map((i) => document.getElementById(`reel-${i}`));
  const resultBox = document.getElementById("jackpot-result");
  btn.disabled = true;
  resultBox.innerHTML = "";
  reels.forEach((r) => {
    r.classList.add("spinning");
    r.classList.remove("win");
  });

  const spinIntervals = reels.map((r) =>
    setInterval(() => { r.querySelector(".reel-symbol").textContent = randomSymbol(); }, 70)
  );

  let apiResult, apiError;
  try {
    apiResult = await api("/api/wheel/spin", { method: "POST" });
  } catch (e) {
    apiError = e;
  }

  // رول‌ها یکی‌یکی با فاصله می‌ایستند، شبیه دستگاه واقعی
  const stopDelays = [1400, 1900, 2400];
  reels.forEach((r, i) => {
    setTimeout(() => {
      clearInterval(spinIntervals[i]);
      r.classList.remove("spinning");
      const finalSymbol = apiResult && apiResult.won ? JACKPOT_SYMBOL : randomSymbol();
      r.querySelector(".reel-symbol").textContent = finalSymbol;
      if (i === 2) {
        if (apiError) {
          resultBox.innerHTML = `<div class="jackpot-result lose">خطا: ${apiError.message}</div>`;
          btn.disabled = false;
          return;
        }
        tg.HapticFeedback.notificationOccurred(apiResult.won ? "success" : "error");
        if (apiResult.won) {
          reels.forEach((rr) => rr.classList.add("win"));
          resultBox.innerHTML = apiResult.kind === "config"
            ? `
            <div class="jackpot-result win">
              🎉 جکپات بردی! ${escHtml(apiResult.title)} (${escHtml(apiResult.amount_label)})
              <div class="code">${escHtml(apiResult.link)}</div>
            </div>`
            : `
            <div class="jackpot-result win">
              🎉 جکپات بردی! کد تخفیف ${apiResult.percent}٪
              <div class="code">${apiResult.code}</div>
            </div>`;
        } else {
          resultBox.innerHTML = `<div class="jackpot-result lose">😔 امروز شانس نبود، فردا دوباره امتحان کن!</div>`;
        }
        renderWheel_refreshButtonOnly();
      }
    }, stopDelays[i]);
  });
}

// بعد از نتیجه، فقط وضعیت دکمه را بدون پاک‌کردن نتیجه به‌روزرسانی می‌کند
async function renderWheel_refreshButtonOnly() {
  try {
    const status = await api("/api/wheel");
    const btn = document.getElementById("spin-btn");
    if (!btn) return;
    btn.disabled = !status.can_spin;
    btn.textContent = status.can_spin ? "بکش! 🎰" : `⏳ ${status.remaining_hours} ساعت`;
    if (status.can_spin) btn.onclick = spinWheel;
  } catch (e) {}
}

// ---------------------------------------------------------------------------
// تب کیف پول
// ---------------------------------------------------------------------------
function walletTxListHtml(list) {
  if (!list || !list.length) return `<div class="hint-text">هنوز تراکنشی ثبت نشده است.</div>`;
  return list.map(t => `
    <div style="padding:8px 0;border-bottom:1px solid rgba(128,128,128,.2)">
      <div class="stat-row"><span>${t.delta > 0 ? "🟢" : "🔴"} ${escHtml(t.label)}</span><b dir="ltr">${t.delta > 0 ? "+" : ""}${fmt(t.delta)} تومان</b></div>
      <div class="hint-text" style="margin:0">موجودی: ${fmt(t.balance_before)} ← ${fmt(t.balance_after)}${t.note ? " · " + escHtml(t.note) : ""}</div>
      <div class="hint-text" style="margin:0">${toJalaliStr(String(t.created_at).replace(" ", "T") + "Z", true)}</div>
    </div>`).join("");
}

async function renderWallet() {
  content.innerHTML = skeleton(2);
  try {
    const me = await api("/api/me");
    setHeaderWallet(me.wallet_credit);
    content.innerHTML = `
      <div class="eyebrow">کیف پول</div>
      <div class="card">
        <h3><span class="ic">👛</span>موجودی فعلی</h3>
        <div class="stat-row"><span>قابل استفاده برای خرید</span><b>${fmt(me.wallet_credit)} تومان</b></div>
      </div>
      <div class="eyebrow">تراکنش‌های اخیر</div>
      <div class="card" id="wallet-tx-card"><div class="hint-text">در حال بارگذاری...</div></div>
      <div class="eyebrow">شارژ کیف پول</div>
      <div class="card" id="topup-card">
        <input id="topup-amount" class="input" type="number" placeholder="مبلغ به تومان" />
        <button class="btn" id="topup-btn">ثبت درخواست شارژ</button>
      </div>
    `;
    api("/api/wallet/transactions").then(list => {
      const box = document.getElementById("wallet-tx-card");
      if (box) box.innerHTML = walletTxListHtml(list);
    }).catch(() => {
      const box = document.getElementById("wallet-tx-card");
      if (box) box.innerHTML = `<div class="hint-text">دریافت تراکنش‌ها ناموفق بود.</div>`;
    });
    document.getElementById("topup-btn").onclick = async () => {
      const amount = parseInt(document.getElementById("topup-amount").value, 10);
      if (!amount || amount < 1000) return notify("حداقل مبلغ ۱۰۰۰ تومان است.");
      const btn = document.getElementById("topup-btn");
      btn.disabled = true;
      try {
        const r = await api("/api/wallet/topup-request", { method: "POST", body: JSON.stringify({ amount }) });
        renderTopupPaymentStep(r.topup_id, amount, r.card_number, r.card_holder, r.crypto_enabled, r.card_to_card_enabled, r.card_to_card_auto_enabled, r.noapay_enabled, r.abangateway_enabled, r.blupal_enabled, r.extra_gateways);
      } catch (e) {
        notify("خطا: " + e.message);
        btn.disabled = false;
      }
    };
  } catch (e) {
    content.innerHTML = errorState(e.message);
  }
}

async function renderTopupPaymentStep(topupId, amount, cardNumber, cardHolder, cryptoEnabled, cardToCardEnabled, cardAutoEnabled, noapayEnabled, abangatewayEnabled, blupalEnabled, extraGateways) {
  const box = document.getElementById("topup-card");
  const customGateways = await fetchCustomGateways(amount, null, false, true);
  renderReceiptCard(box, {
    amount, cardNumber, cardHolder, cardToCardEnabled,
    successText: "رسید ارسال شد. پس از تایید ادمین، کیف پول شما شارژ می‌شود.",
    sendReceipt: async (file) => {
      const fd = new FormData();
      fd.append("topup_id", topupId);
      fd.append("photo", file);
      await apiUpload("/api/wallet/topup-receipt", fd);
    },
    cryptoEnabled,
    createCryptoInvoice: async () => api("/api/wallet/crypto-invoice", { method: "POST", body: JSON.stringify({ topup_id: topupId }) }),
    cardAutoEnabled,
    createCardAutoInvoice: async () => api("/api/wallet/card-auto-invoice", { method: "POST", body: JSON.stringify({ topup_id: topupId }) }),
    checkCardAutoStatus: async (invoiceId) => api(`/api/card-auto-invoice/${invoiceId}/status`),
    noapayEnabled,
    createNoapayInvoice: async () => api("/api/wallet/noapay-invoice", { method: "POST", body: JSON.stringify({ topup_id: topupId }) }),
    abangatewayEnabled,
    createAbangatewayInvoice: async () => api("/api/wallet/abangateway-invoice", { method: "POST", body: JSON.stringify({ topup_id: topupId }) }),
    blupalEnabled,
    createBlupalInvoice: async () => api("/api/wallet/blupal-invoice", { method: "POST", body: JSON.stringify({ topup_id: topupId }) }),
    extraGateways,
    createExtraGatewayInvoice: async (key) => api(`/api/wallet/extra-invoice/${key}`, { method: "POST", body: JSON.stringify({ topup_id: topupId }) }),
    customGateways,
    createCustomGatewayInvoice: async (key) => api(`/api/wallet/custom-invoice/${key}`, { method: "POST", body: JSON.stringify({ topup_id: topupId }) }),
  });
}

// ---------------------------------------------------------------------------
// تب مدیریت (فقط ادمین) - چیدمان دکمه‌های منوی اصلی
// ---------------------------------------------------------------------------

let adminMenuItems = [];
let adminMenuCustomLayout = false; // یعنی همین الان چیدمان ردیف‌ها (نه فقط ترتیب) دستی تغییر کرده

const STYLE_OPTIONS = [
  { value: "", label: "⚪️ پیش‌فرض" },
  { value: "primary", label: "🔵 آبی" },
  { value: "success", label: "🟢 سبز" },
  { value: "danger", label: "🔴 قرمز" },
];

let adminSection = "stats"; // stats | menu | branding | catalog | tickets | livechat | sales | users | resellers
let adminGroup = null; // گروه فعلاً باز در پنل مدیریت (سطح اول ناوبری)
let adminCatalogView = { level: "categories" }; // categories | products | configs
let adminPanelsView = { level: "servers" }; // servers | pricing
const PANEL_INBOUND_TYPES = ["3xui", "alireza"];
const PANEL_SUBURL_ONLY_TYPES = ["hiddify"];
// اینباند/گروه دیگر در مرحله‌ی اتصال انتخاب نمی‌شود (موقع ساخت محصول انتخاب می‌شود).
// فقط Rebecca و IBSng (بدون لیست زنده‌ی گروه/سرویس) هنوز «کاربر نمونه» لازم دارند.
const PANEL_TEMPLATE_REQUIRED_TYPES = ["rebecca", "ibsng"];
const PANEL_NO_TEMPLATE_TYPES = ["pasarguard", "3xui", "marzban", "marzneshin", "hiddify", "alireza", "sui", "wgdashboard", "mikrotik", "wui", "doctordns"];
const PANEL_TOKEN_ONLY_TYPES = { "3xui": "3xui", rebecca: "rebecca", sui: "sui", wgdashboard: "wgdashboard", wui: "wui", doctordns: "doctordns" };
const PANEL_SECRET_LABELS = {
  rebecca: "توکن ادمین (Bearer token)",
  sui: "API Token (Admin ← API Token در پنل)",
  wgdashboard: "API Key (Settings ← API Keys در پنل)",
  wui: "API Token (Settings ← Authentication ← API Token در پنل)",
  doctordns: "کلید API پنل Doctor DNS (شروع با dd_ ؛ با تیک «دسترسی ادمین» ساخته شود)",
};
const PANEL_TEMPLATE_LABELS = {
  sui: "نام یک کاربر (client) که از قبل روی پنل موجود است",
  rebecca: "نام یک کاربر که از قبل روی پنل موجود است",
  wgdashboard: "نام configuration (مثلاً wg0)",
  wui: "نام یک مشتری (customer) که از قبل روی پنل موجود است",
  mikrotik: "نام profile در User Manager",
  ibsng: "نام گروه (Group) در IBSng",
};
const PANEL_TEMPLATE_HINTS = {
  sui: "inbound های همین کاربر برای کاربرهای جدید استفاده می‌شود.",
  rebecca: "سرویس (service) همین کاربر برای کاربرهای جدید استفاده می‌شود.",
  wgdashboard: "کاربرها به‌صورت peer داخل این configuration ساخته می‌شوند و حجم/انقضا با Schedule Job اعمال می‌شود.",
  wui: "interface های همین مشتری برای کاربرهای جدید استفاده می‌شود. آدرس API باید شامل Web Base Path پنل باشد.",
  mikrotik: "حجم و مدت را profile تعیین می‌کند و مقدار حجم/مدت محصول اعمال نمی‌شود.",
  ibsng: "حجم و مدت را گروه تعیین می‌کند و مقدار حجم/مدت محصول اعمال نمی‌شود.",
};
const PANEL_LATER_HINT_OVERRIDES = {
  doctordns: "فقط کلید API ادمین (dd_...) لازم است. پلن هر محصول موقع ساخت محصول از لیست زنده‌ی پنل انتخاب می‌شود و حجم/مدت را همان پلن تعیین می‌کند. برای نمایش آدرس‌های DNS به کاربر، «ساب اختصاصی» باید فعال باشد.",
};
const PANEL_TEMPLATE_VALUE_LABELS = { wgdashboard: "configuration", mikrotik: "profile", ibsng: "گروه" };
let adminTicketView = { level: "list" }; // list | thread
let adminLiveChatView = { level: "list" }; // list | thread
let adminPresenceTimer = null;
let adminLiveChatPollTimer = null;

const ADMIN_TABS = [
  { key: "stats", label: "📊 آمار", fullOnly: true, seniorOnly: true },
  { key: "sales", label: "💰 فروش", fullOnly: true, seniorOnly: true },
  { key: "finance", label: "💳 مالی و پرداخت", fullOnly: true, seniorOnly: true },
  { key: "catalog", label: "📦 محصولات", fullOnly: true, seniorOnly: true },
  { key: "panels", label: "🖥 پنل‌های VPN", fullOnly: true, seniorOnly: true },
  { key: "ssh", label: "🔐 SSH", fullOnly: true, seniorOnly: true },
  { key: "users", label: "👤 کاربران", fullOnly: true },
  { key: "resellers", label: "🏪 نمایندگی‌ها", fullOnly: true, seniorOnly: true, mainBotOnly: true },
  { key: "livechat", label: "💬 پشتیبانی زنده", fullOnly: false },
  { key: "tickets", label: "🎫 تیکت‌ها", fullOnly: false },
  { key: "settings", label: "⚙️ تنظیمات", fullOnly: true, seniorOnly: true, mainBotOnly: true },
  { key: "menu", label: "🧩 چیدمان منو", fullOnly: true, seniorOnly: true },
  { key: "buttons", label: "🔘 دکمه‌های بات", fullOnly: true, seniorOnly: true },
  { key: "branding", label: "🎨 برندینگ", fullOnly: true, seniorOnly: true },
  { key: "banners", label: "🖼 بنرها", fullOnly: true, seniorOnly: true },
  { key: "homeicons", label: "🏠 آیکون‌های خانه", fullOnly: true, seniorOnly: true },
  { key: "adminlog", label: "📜 لاگ ادمین", fullOnly: true, seniorOnly: true },
  { key: "backup", label: "🗄 بکاپ", fullOnly: true, ownerOnly: true },
];

// دسته‌بندی سطح اول پنل مدیریت مینی‌اپ: به‌جای یک ردیف طولانیِ ۱۲ تایی از
// تب‌های قابل اسکرول، ادمین اول یک گروه را انتخاب می‌کند و سپس زیرتب‌های
// همان گروه (در صورت وجود بیش از یک مورد) نمایش داده می‌شود.
const ADMIN_TAB_GROUPS = [
  { key: "overview", label: "📊 آمار و فروش", tabs: ["stats", "sales"] },
  { key: "finance_group", label: "💳 مالی و پرداخت", tabs: ["finance"] },
  { key: "catalog_panels", label: "📦 محصولات و پنل‌ها", tabs: ["catalog", "panels", "ssh"] },
  { key: "people", label: "👥 کاربران و نمایندگی", tabs: ["users", "resellers"] },
  { key: "support", label: "💬 پشتیبانی", tabs: ["livechat", "tickets"] },
  { key: "appearance", label: "🎨 منو و برندینگ", tabs: ["menu", "buttons", "branding", "banners", "homeicons"] },
  { key: "settings_group", label: "⚙️ تنظیمات", tabs: ["settings"] },
  { key: "system", label: "🗂 سیستم", tabs: ["adminlog", "backup"] },
];

async function renderAdmin() {
  const isMainBot = !TENANT_ID;

  let adminRole = "admin";
  try {
    const check = await api("/api/admin/check");
    adminRole = check.admin_role || "admin";
  } catch (e) {
    // در صورت خطا محتاطانه فرض می‌کنیم دسترسی کامل نیست
  }
  const isSupport = adminRole === "support";
  const isMid = adminRole === "mid";
  const isOwner = adminRole === "owner";
  const isSenior = adminRole === "owner" || adminRole === "admin";
  const visibleTabs = ADMIN_TABS.filter(
    (t) =>
      (!isSupport || !t.fullOnly) &&
      (!t.seniorOnly || isSenior) &&
      (!t.ownerOnly || isOwner) &&
      (!t.mainBotOnly || isMainBot)
  );
  const visibleKeys = new Set(visibleTabs.map((t) => t.key));

  // گروه‌هایی که حداقل یک تب قابل‌مشاهده دارند
  const visibleGroups = ADMIN_TAB_GROUPS
    .map((g) => ({ ...g, tabs: g.tabs.filter((k) => visibleKeys.has(k)) }))
    .filter((g) => g.tabs.length > 0);

  // اگر تب فعلی در هیچ گروه قابل‌مشاهده‌ای نیست (مثلاً به‌خاطر تغییر نقش)، ریست کن
  if (!visibleKeys.has(adminSection)) {
    adminSection = visibleGroups.length ? visibleGroups[0].tabs[0] : "";
  }
  // گروه فعلی را از روی تب فعال پیدا کن (اگر قبلاً تعیین نشده یا دیگر معتبر نیست)
  let currentGroup = visibleGroups.find((g) => g.key === adminGroup);
  if (!currentGroup || !currentGroup.tabs.includes(adminSection)) {
    currentGroup = visibleGroups.find((g) => g.tabs.includes(adminSection)) || visibleGroups[0];
  }
  adminGroup = currentGroup ? currentGroup.key : null;

  const tabLabel = (key) => (ADMIN_TABS.find((t) => t.key === key) || {}).label || key;

  const prevTabsEl = document.getElementById("admin-section-tabs");
  const prevScrollLeft = prevTabsEl ? prevTabsEl.scrollLeft : 0;
  content.innerHTML = `
    ${isSupport ? `<div class="banner" style="margin-bottom:10px"><div class="banner-title"><span class="ic">🎧</span>نقش شما: پشتیبان (دسترسی محدود)</div></div>` : ""}
    ${isMid ? `<div class="banner" style="margin-bottom:10px"><div class="banner-title"><span class="ic">🥈</span>نقش شما: ادمین میانی (بدون آمار/فروش/نمایندگی/برندینگ/محصولات)</div></div>` : ""}
    <div class="segmented-group" id="admin-group-tabs">
      ${visibleGroups.map((g) => `<button class="seg-btn-group ${adminGroup === g.key ? "active" : ""}" data-group="${g.key}">${g.label}</button>`).join("")}
    </div>
    ${currentGroup && currentGroup.tabs.length > 1 ? `
    <div class="segmented" id="admin-section-tabs">
      ${currentGroup.tabs.map((k) => `<button class="seg-btn ${adminSection === k ? "active" : ""}" data-section="${k}">${tabLabel(k)}</button>`).join("")}
    </div>` : ""}
    <div id="admin-section-body">${skeleton(4)}</div>
  `;
  const newTabsEl = document.getElementById("admin-section-tabs");
  if (newTabsEl) {
    newTabsEl.scrollLeft = prevScrollLeft;
    const activeBtn = newTabsEl.querySelector(".seg-btn.active");
    if (activeBtn) activeBtn.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  document.querySelectorAll("#admin-group-tabs .seg-btn-group").forEach((b) => {
    b.onclick = () => {
      const g = visibleGroups.find((x) => x.key === b.dataset.group);
      if (!g) return;
      if (adminSection !== "livechat") clearInterval(adminLiveChatPollTimer);
      adminGroup = g.key;
      adminSection = g.tabs[0];
      if (adminSection === "catalog") adminCatalogView = { level: "categories" };
      if (adminSection === "panels") adminPanelsView = { level: "servers" };
    if (adminSection === "ssh") adminSshView = { tab: "nodes", mode: "list" };
      if (adminSection === "tickets") adminTicketView = { level: "list" };
      if (adminSection === "livechat") adminLiveChatView = { level: "list" };
      if (adminSection === "users") adminUserView = { level: "list", filter: "all", query: "" };
      renderAdmin();
    };
  });
  document.querySelectorAll("#admin-section-tabs .seg-btn").forEach((b) => {
    b.onclick = () => {
      if (adminSection !== "livechat") clearInterval(adminLiveChatPollTimer);
      adminSection = b.dataset.section;
      if (adminSection === "catalog") adminCatalogView = { level: "categories" };
      if (adminSection === "panels") adminPanelsView = { level: "servers" };
    if (adminSection === "ssh") adminSshView = { tab: "nodes", mode: "list" };
      if (adminSection === "tickets") adminTicketView = { level: "list" };
      if (adminSection === "livechat") adminLiveChatView = { level: "list" };
      if (adminSection === "users") adminUserView = { level: "list", filter: "all", query: "" };
      renderAdmin();
    };
  });
  if (adminSection !== "livechat") clearInterval(adminLiveChatPollTimer);
  // با هر بار باز بودن پنل ادمین، حضور آنلاین ادمین به‌صورت دوره‌ای ثبت می‌شود
  // تا پیام‌های پشتیبانی زنده‌ی جدید به او مسیریابی شوند.
  clearInterval(adminPresenceTimer);
  adminPresenceTimer = setInterval(() => { api("/api/admin/check").catch(() => {}); }, 20000);
  if (adminSection === "stats") await renderAdminStatsSection();
  else if (adminSection === "menu") await renderAdminMenuSection();
  else if (adminSection === "buttons") await renderAdminButtonsSection();
  else if (adminSection === "branding") await renderAdminBrandingSection();
  else if (adminSection === "banners") await renderAdminBannersSection();
  else if (adminSection === "homeicons") await renderAdminHomeIconsSection();
  else if (adminSection === "catalog") await renderAdminCatalogSection();
  else if (adminSection === "panels") await renderAdminPanelsSection();
  else if (adminSection === "ssh") await renderAdminSshSection();
  else if (adminSection === "users") await renderAdminUsersSection();
  else if (adminSection === "sales") await renderAdminSalesSection();
  else if (adminSection === "finance") await renderAdminFinanceSection();
  else if (adminSection === "livechat") await renderAdminLiveChatSection();
  else if (adminSection === "tickets") await renderAdminTicketsSection();
  else if (adminSection === "adminlog") await renderAdminLogSection();
  else if (adminSection === "resellers" && isMainBot && isSenior) await renderAdminResellersSection();
  else if (adminSection === "backup") await renderAdminBackupSection();
  else if (adminSection === "settings" && isMainBot && isSenior) await renderAdminExtraSettingsSection();
}

// ---------------------------------------------------------------------------
// تب مدیریت > تنظیمات (تنظیمات تکمیلی؛ اسکیما از extra_settings_schema.py)
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// تب مدیریت > دکمه‌های بات (همان رجیستری تب «دکمه‌های ربات» پنل وب؛ button_registry.py)
// ---------------------------------------------------------------------------
let adminBtnOpenGroup = null;

async function renderAdminButtonsSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(4);
  let data;
  try {
    data = await api("/api/admin/buttons");
  } catch (e) {
    body.innerHTML = `<div class="card"><p class="field-error">${escHtml(e.message)}</p></div>`;
    return;
  }
  const groups = data.groups || [];
  const styles = data.style_options || [];
  const cats = data.admin_categories || [];
  if (adminBtnOpenGroup === null && groups.length) adminBtnOpenGroup = groups[0].key;

  const itemHtml = (g, it, idx, breakBefore) => {
    const k = escHtml(it.key);
    const parts = [];
    if (it.has_text) {
      parts.push(`<input class="input bi-text" type="text" maxlength="64" value="${escHtml(it.text || "")}" data-orig="${escHtml(it.text || "")}" />`);
    } else {
      parts.push(`<div class="hint-text" style="margin:0">${escHtml(it.label || it.key)}</div>`);
    }
    const ctl = [];
    if (it.has_style) {
      ctl.push(`<select class="input bi-style" style="flex:1;min-width:110px" data-orig="${escHtml(it.style || "")}">${styles.map((s) => `<option value="${escHtml(s.value)}" ${s.value === (it.style || "") ? "selected" : ""}>${escHtml(s.label)}</option>`).join("")}</select>`);
    }
    if (it.togglable) {
      ctl.push(`<label class="switch" title="فعال"><input type="checkbox" class="bi-enabled" ${it.enabled ? "checked" : ""} data-orig="${it.enabled ? "1" : "0"}" /><span class="switch-slider"></span></label>`);
    }
    if (g.reorderable) {
      ctl.push(`<button class="btn bi-up" type="button" style="padding:6px 10px">▲</button><button class="btn bi-down" type="button" style="padding:6px 10px">▼</button>`);
    }
    if (g.rows) {
      ctl.push(`<label class="hint-text" style="margin:0;display:flex;align-items:center;gap:4px"><input type="checkbox" class="bi-break" ${breakBefore ? "checked" : ""} data-orig="${breakBefore ? "1" : "0"}" /> ردیف تازه</label>`);
    }
    if (it.default_category !== undefined && it.default_category !== null) {
      ctl.push(`<select class="input bi-cat" style="flex:1;min-width:130px" data-default="${escHtml(it.default_category)}" data-orig="${escHtml(g.category || "")}">${cats.map((c) => `<option value="${escHtml(c.key)}" ${c.key === g.category ? "selected" : ""}>${escHtml(c.label)}</option>`).join("")}</select>`);
    }
    return `<div class="bi-item" data-key="${k}" data-has-text="${it.has_text ? 1 : 0}" data-has-style="${it.has_style ? 1 : 0}" data-togglable="${it.togglable ? 1 : 0}" style="padding:8px 0;border-bottom:1px solid var(--glass-brd)">
      ${parts.join("")}
      <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:6px">${ctl.join("")}</div>
    </div>`;
  };

  const groupHtml = (g) => {
    const firstOfRow = new Set();
    (g.rows || []).forEach((row, ri) => { if (ri > 0 && row.length) firstOfRow.add(row[0]); });
    const open = adminBtnOpenGroup === g.key;
    return `<div class="card bi-group" data-gkey="${escHtml(g.key)}">
      <div class="bi-head" data-gkey="${escHtml(g.key)}" style="display:flex;justify-content:space-between;align-items:center;gap:8px;cursor:pointer">
        <div class="eyebrow" style="margin:0">${escHtml(g.label)}</div>
        <span class="bi-arrow">${open ? "▾" : "◂"}</span>
      </div>
      <div class="bi-body" style="${open ? "" : "display:none"};margin-top:8px">
        ${g.note ? `<p class="hint-text" style="margin:0 0 6px">${escHtml(g.note)}</p>` : ""}
        <div class="bi-list">${(g.items || []).map((it, i) => itemHtml(g, it, i, firstOfRow.has(it.key))).join("") || '<p class="hint-text">موردی نیست.</p>'}</div>
        <div class="field-error bi-error"></div>
        <button class="btn bi-save" data-gkey="${escHtml(g.key)}" style="margin-top:8px">💾 ذخیره</button>
      </div>
    </div>`;
  };

  body.innerHTML = `<div class="card" style="padding:10px"><p class="hint-text" style="margin:0">متن، رنگ، ترتیب و ردیف دکمه‌های پنل مدیریت، مسیر خرید، حساب کاربری و روش‌های پرداخت. منوی اصلی از تب «چیدمان منو» تنظیم می‌شود.</p></div>${groups.map(groupHtml).join("")}`;

  body.querySelectorAll(".bi-head").forEach((h) => {
    h.onclick = () => {
      adminBtnOpenGroup = adminBtnOpenGroup === h.dataset.gkey ? null : h.dataset.gkey;
      body.querySelectorAll(".bi-group").forEach((card) => {
        const open = adminBtnOpenGroup === card.dataset.gkey;
        card.querySelector(".bi-body").style.display = open ? "" : "none";
        card.querySelector(".bi-arrow").textContent = open ? "▾" : "◂";
      });
    };
  });

  body.querySelectorAll(".bi-group").forEach((card) => {
    card.dataset.dirty = "0";
    card.querySelectorAll(".bi-up, .bi-down").forEach((btn) => {
      btn.onclick = () => {
        const row = btn.closest(".bi-item");
        const sib = btn.classList.contains("bi-up") ? row.previousElementSibling : row.nextElementSibling;
        if (!sib || !sib.classList.contains("bi-item")) return;
        if (btn.classList.contains("bi-up")) row.parentNode.insertBefore(row, sib);
        else row.parentNode.insertBefore(sib, row);
        card.dataset.dirty = "1";
      };
    });
    card.querySelectorAll(".bi-break").forEach((cb) => { cb.onchange = () => { card.dataset.dirty = "1"; }; });
  });

  body.querySelectorAll(".bi-save").forEach((btn) => {
    btn.onclick = async () => {
      const card = btn.closest(".bi-group");
      const gk = card.dataset.gkey;
      const g = groups.find((x) => x.key === gk);
      const errBox = card.querySelector(".bi-error");
      errBox.textContent = "";
      const rows = Array.from(card.querySelectorAll(".bi-item"));
      btn.disabled = true;
      try {
        const catSel = Array.from(body.querySelectorAll(".bi-cat"));
        if (catSel.some((s) => s.value !== s.dataset.orig)) {
          const overrides = {};
          catSel.forEach((s) => { if (s.value !== s.dataset.default) overrides[s.closest(".bi-item").dataset.key] = s.value; });
          await api("/api/admin/buttons/admin-item-categories", { method: "POST", body: JSON.stringify({ overrides }) });
          tg.HapticFeedback.notificationOccurred("success");
          notify("جابجایی دسته ذخیره شد.");
          await renderAdminButtonsSection();
          return;
        }
        if (g.reorderable && (card.dataset.dirty === "1" || rows.some((r) => { const b = r.querySelector(".bi-break"); return b && b.checked !== (b.dataset.orig === "1"); }))) {
          const order = rows.map((r) => r.dataset.key);
          const breaks = g.rows ? rows.filter((r, i) => i > 0 && r.querySelector(".bi-break") && r.querySelector(".bi-break").checked).map((r) => r.dataset.key) : [];
          await api("/api/admin/buttons/layout", { method: "POST", body: JSON.stringify({ group: gk, order, breaks }) });
        }
        for (const r of rows) {
          const payload = { group: gk, key: r.dataset.key };
          let changed = false;
          const tx = r.querySelector(".bi-text");
          if (tx && tx.value !== tx.dataset.orig) { payload.text = tx.value; changed = true; }
          const st = r.querySelector(".bi-style");
          if (st && st.value !== st.dataset.orig) { payload.style = st.value; changed = true; }
          const en = r.querySelector(".bi-enabled");
          if (en && (en.checked ? "1" : "0") !== en.dataset.orig) { payload.enabled = en.checked; changed = true; }
          if (changed) await api("/api/admin/buttons/item", { method: "POST", body: JSON.stringify(payload) });
        }
        tg.HapticFeedback.notificationOccurred("success");
        notify("دکمه‌ها ذخیره شد.");
        await renderAdminButtonsSection();
      } catch (e) {
        errBox.textContent = e.message;
        try { tg.HapticFeedback.notificationOccurred("error"); } catch (_) {}
        btn.disabled = false;
      }
    };
  });
}

let adminExtraOpenGroup = null;
let adminExtraQuery = "";

async function renderAdminExtraSettingsSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(4);
  let data;
  try {
    data = await api("/api/admin/settings/extra");
  } catch (e) {
    body.innerHTML = `<div class="card"><p class="field-error">${escHtml(e.message)}</p></div>`;
    return;
  }
  const groups = data.groups || [];
  const values = data.values || {};
  if (adminExtraOpenGroup === null && groups.length) adminExtraOpenGroup = groups[0].id;

  const fieldHtml = (f) => {
    const v = values[f.key] ?? "";
    const k = escHtml(f.key);
    const hint = f.hint ? `<p class="hint-text" style="margin:4px 0 10px">${escHtml(f.hint)}</p>` : "";
    if (f.type === "bool") {
      return `<div class="admin-list-row xs-field" data-label="${escHtml(f.label)}">
        <div class="field-switch-row" style="width:100%;margin-bottom:0;border-bottom:none;gap:10px">
          <span>${escHtml(f.label)}</span>
          <label class="switch"><input type="checkbox" data-xs-key="${k}" ${v === "1" ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>${hint}</div>`;
    }
    let ctl;
    if (f.type === "number") {
      const dec = String(f.default).includes(".") || (f.min !== undefined && f.min % 1 !== 0) || (f.max !== undefined && f.max % 1 !== 0);
      ctl = `<input class="input" data-xs-key="${k}" type="text" inputmode="${dec ? "decimal" : "numeric"}" ${f.min !== undefined ? `data-min="${f.min}"` : ""} ${f.max !== undefined ? `data-max="${f.max}"` : ""} value="${escHtml(v)}" style="direction:ltr;text-align:left" />`;
    } else if (f.type === "textarea") {
      ctl = `<textarea class="input" data-xs-key="${k}" rows="5" ${f.maxlen ? `maxlength="${Number(f.maxlen)}"` : ""} style="min-height:90px">${escHtml(v)}</textarea>`;
    } else if (f.type === "password") {
      ctl = `<input class="input" data-xs-key="${k}" type="password" autocomplete="new-password" placeholder="${v ? "•••••••• (تنظیم شده) — خالی = بدون تغییر" : "خالی = بدون تغییر"}" style="direction:ltr;text-align:left" />`;
    } else if (f.type === "select") {
      ctl = `<select class="input" data-xs-key="${k}">${(f.options || []).map((o) => `<option value="${escHtml(o[0])}" ${String(o[0]) === String(v) ? "selected" : ""}>${escHtml(o[1])}</option>`).join("")}</select>`;
    } else {
      ctl = `<input class="input" data-xs-key="${k}" type="text" value="${escHtml(v)}" style="direction:ltr;text-align:left" />`;
    }
    return `<div class="xs-field" data-label="${escHtml(f.label)}" style="padding:8px 0;border-bottom:1px solid var(--glass-brd)">
      <label class="field-label" style="line-height:1.6">${escHtml(f.label)}</label>${ctl}${hint}</div>`;
  };

  // تصویر پس‌زمینه‌ی QR (فایل مشترک بات اصلی؛ فقط برای ادمین بات اصلی)
  const qrBgBlockHtml = `<div class="xs-qrbg" style="padding:8px 0;border-bottom:1px solid var(--glass-brd)">
    <label class="field-label" style="line-height:1.6">🖼 تصویر پس‌زمینه‌ی QR</label>
    <p class="hint-text" id="xs-qrbg-status" style="margin:4px 0 8px">در حال بررسی...</p>
    <img id="xs-qrbg-preview" alt="" style="display:none;max-width:160px;border-radius:12px;margin:0 0 8px" />
    <input class="input" id="xs-qrbg-file" type="file" accept="image/*" />
    <p class="hint-text" style="margin:4px 0 0">حداقل ۳۰۰×۳۰۰ و حداکثر ۸ مگابایت؛ ۵۰۰×۵۰۰ یا بزرگ‌تر پیشنهاد می‌شود.</p>
    <div class="field-error" id="xs-qrbg-error"></div>
    <div style="display:flex;gap:8px;margin-top:8px">
      <button class="btn" id="xs-qrbg-upload" type="button">⬆️ آپلود</button>
      <button class="btn" id="xs-qrbg-remove" type="button" style="display:none">🗑 حذف</button>
    </div>
  </div>`;
  let refreshQrBg = null;

  body.innerHTML = `
    <div class="card" style="padding:10px">
      <input class="input" id="xs-search" type="search" placeholder="🔍 جستجو در تنظیمات..." value="${escHtml(adminExtraQuery)}" />
    </div>
    <div id="xs-groups">
    ${groups.map((g) => `
      <div class="card xs-group" data-gid="${escHtml(g.id)}">
        <div class="xs-head" data-gid="${escHtml(g.id)}" style="display:flex;justify-content:space-between;align-items:center;gap:8px;cursor:pointer">
          <div class="eyebrow" style="margin:0">${escHtml(g.title)}</div>
          <span class="xs-arrow">${adminExtraOpenGroup === g.id ? "▾" : "◂"}</span>
        </div>
        <div class="xs-body" style="${adminExtraOpenGroup === g.id ? "" : "display:none"};margin-top:8px">
          ${g.fields.map(fieldHtml).join("")}
          ${g.id === "post_tools" ? qrBgBlockHtml : ""}
          <div class="field-error xs-error"></div>
          <button class="btn xs-save" data-gid="${escHtml(g.id)}" style="margin-top:8px">💾 ذخیره</button>
        </div>
      </div>`).join("")}
    </div>
    <div class="card" id="xs-empty" style="display:none"><p class="hint-text" style="margin:0">موردی پیدا نشد.</p></div>
  `;

  const applyFilter = () => {
    const q = adminExtraQuery.trim().toLowerCase();
    let any = false;
    body.querySelectorAll(".xs-group").forEach((card) => {
      const fields = card.querySelectorAll(".xs-field");
      let matches = 0;
      fields.forEach((el) => {
        const hit = !q || (el.dataset.label || "").toLowerCase().includes(q);
        el.style.display = hit ? "" : "none";
        if (hit) matches++;
      });
      const titleHit = q && card.querySelector(".eyebrow").textContent.toLowerCase().includes(q);
      if (titleHit) fields.forEach((el) => { el.style.display = ""; });
      const show = !q || matches > 0 || titleHit;
      card.style.display = show ? "" : "none";
      if (show) any = true;
      if (q && show) card.querySelector(".xs-body").style.display = "";
      else card.querySelector(".xs-body").style.display = adminExtraOpenGroup === card.dataset.gid ? "" : "none";
    });
    document.getElementById("xs-empty").style.display = any ? "none" : "";
  };
  document.getElementById("xs-search").oninput = (e) => { adminExtraQuery = e.target.value; applyFilter(); };
  applyFilter();

  body.querySelectorAll(".xs-head").forEach((h) => {
    h.onclick = () => {
      adminExtraOpenGroup = adminExtraOpenGroup === h.dataset.gid ? null : h.dataset.gid;
      body.querySelectorAll(".xs-group").forEach((card) => {
        const open = adminExtraOpenGroup === card.dataset.gid;
        card.querySelector(".xs-body").style.display = open ? "" : "none";
        card.querySelector(".xs-arrow").textContent = open ? "▾" : "◂";
      });
    };
  });

  const qrStatusEl = document.getElementById("xs-qrbg-status");
  if (qrStatusEl) {
    const qrErr = document.getElementById("xs-qrbg-error");
    const qrImg = document.getElementById("xs-qrbg-preview");
    const qrRemove = document.getElementById("xs-qrbg-remove");
    const qrUpload = document.getElementById("xs-qrbg-upload");
    refreshQrBg = async () => {
      try {
        const st = await api("/api/admin/settings/qr-background");
        qrStatusEl.textContent = st.has
          ? (st.enabled ? "✅ تصویر آپلود شده و فعال است." : "⏸ تصویر آپلود شده ولی غیرفعال است.")
          : "تصویری آپلود نشده؛ QR ساده‌ی سیاه/سفید ارسال می‌شود.";
        qrRemove.style.display = st.has ? "" : "none";
        if (st.has) {
          const pv = await api("/api/admin/settings/qr-background/preview");
          qrImg.src = pv.image;
          qrImg.style.display = "";
        } else {
          qrImg.style.display = "none";
        }
      } catch (e) {
        qrStatusEl.textContent = "این بخش فقط برای ادمین بات اصلی در دسترس است.";
        qrUpload.disabled = true;
        qrRemove.style.display = "none";
      }
    };
    qrUpload.onclick = async () => {
      qrErr.textContent = "";
      const file = document.getElementById("xs-qrbg-file").files[0];
      if (!file) { qrErr.textContent = "ابتدا یک عکس انتخاب کن."; return; }
      const fd = new FormData();
      fd.append("photo", file);
      qrUpload.disabled = true;
      try {
        await apiUpload("/api/admin/settings/qr-background", fd);
        tg.HapticFeedback.notificationOccurred("success");
        document.getElementById("xs-qrbg-file").value = "";
        notify("تصویر پس‌زمینه ذخیره و فعال شد.");
        await refreshQrBg();
      } catch (e) {
        qrErr.textContent = e.message;
      } finally {
        qrUpload.disabled = false;
      }
    };
    qrRemove.onclick = async () => {
      qrErr.textContent = "";
      try {
        await api("/api/admin/settings/qr-background", { method: "DELETE" });
        notify("تصویر پس‌زمینه حذف شد.");
        await refreshQrBg();
      } catch (e) {
        qrErr.textContent = e.message;
      }
    };
    refreshQrBg();
  }

  body.querySelectorAll(".xs-save").forEach((btn) => {
    btn.onclick = async () => {
      const card = btn.closest(".xs-group");
      const errBox = card.querySelector(".xs-error");
      errBox.textContent = "";
      const payload = {};
      card.querySelectorAll("[data-xs-key]").forEach((el) => {
        const key = el.dataset.xsKey;
        if (el.type === "checkbox") payload[key] = el.checked ? "1" : "0";
        else payload[key] = el.value;
      });
      btn.disabled = true;
      try {
        const res = await api("/api/admin/settings/extra", { method: "POST", body: JSON.stringify({ values: payload }) });
        tg.HapticFeedback.notificationOccurred("success");
        card.querySelectorAll('input[type="password"]').forEach((el) => { el.value = ""; });
        notify(res.changed && res.changed.length ? "تنظیمات ذخیره شد." : "تغییری برای ذخیره وجود نداشت.");
        if (res.profile) {
          notify(res.profile.ok ? "روی تلگرام اعمال شد."
            : "ذخیره شد ولی اعمال روی تلگرام ناموفق بود: " + Object.values(res.profile.errors || {}).join("؛ "));
        }
        if (refreshQrBg && card.dataset.gid === "post_tools") refreshQrBg();
      } catch (e) {
        errBox.textContent = e.message;
        try { tg.HapticFeedback.notificationOccurred("error"); } catch (_) {}
      } finally {
        btn.disabled = false;
      }
    };
  });
}

// ---------------------------------------------------------------------------
// تب مدیریت > آمار (داشبورد)
// ---------------------------------------------------------------------------

let adminStatsRange = { preset: 14, startDate: "", endDate: "" };

function _statsRangeDates() {
  if (adminStatsRange.startDate && adminStatsRange.endDate) {
    return { start: adminStatsRange.startDate, end: adminStatsRange.endDate };
  }
  const end = new Date();
  const start = new Date();
  start.setDate(end.getDate() - (adminStatsRange.preset - 1));
  const toISO = (d) => d.toISOString().slice(0, 10);
  return { start: toISO(start), end: toISO(end) };
}

function _changeBadge(pct) {
  if (pct === null || pct === undefined) return `<span class="hint-text" style="margin:0">—</span>`;
  const up = pct >= 0;
  const color = up ? "var(--cyan)" : "var(--danger)";
  const arrow = up ? "▲" : "▼";
  return `<span style="color:${color};font-weight:700;font-size:12px">${arrow} ${Math.abs(pct)}٪</span>`;
}

async function renderAdminStatsSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(4);
  try {
    const { start, end } = _statsRangeDates();
    const s = await api(`/api/admin/dashboard?start_date=${start}&end_date=${end}`);
    const maxRevenue = Math.max(...s.daily_series.map((d) => d.revenue), 1);
    const presets = [7, 14, 30, 90];
    const [sJy, sJm, sJd] = isoToJalaliYMD(start);
    const [eJy, eJm, eJd] = isoToJalaliYMD(end);

    body.innerHTML = `
      <div class="card">
        <div class="segmented" style="margin-bottom:10px">
          ${presets.map((p) => `<button class="seg-btn ${!adminStatsRange.startDate && adminStatsRange.preset === p ? "active" : ""}" data-stats-preset="${p}">${p} روز اخیر</button>`).join("")}
        </div>
        <p class="hint-text" style="margin:0 0 4px">از تاریخ</p>
        <div style="display:flex;gap:4px;margin-bottom:10px">
          ${jalaliDateSelectHtml("stats-start", sJy, sJm, sJd)}
        </div>
        <p class="hint-text" style="margin:0 0 4px">تا تاریخ</p>
        <div style="display:flex;gap:4px">
          ${jalaliDateSelectHtml("stats-end", eJy, eJm, eJd)}
        </div>
        <button class="btn small outline" id="stats-apply-range" style="width:auto;margin-top:10px">اعمال بازه‌ی دلخواه</button>
        <p class="hint-text">بازه‌ی نمایش‌داده‌شده: ${toJalaliStr(s.start_date)} تا ${toJalaliStr(s.end_date)}</p>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">💰 درآمد این بازه</div>
        <div class="stat-row"><span>مبلغ</span><b>${fmt(s.revenue)} تومان</b></div>
        <div class="stat-row"><span>نسبت به بازه‌ی قبل</span>${_changeBadge(s.revenue_change_pct)}</div>
      </div>

      <div class="stat-grid">
        <div class="stat-card"><span class="stat-num">${fmt(s.total_users)}</span><span class="stat-label">کل کاربران</span></div>
        <div class="stat-card"><span class="stat-num">+${fmt(s.new_users)}</span><span class="stat-label">کاربر جدید این بازه</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(s.approved)}</span><span class="stat-label">سفارش تاییدشده</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(s.pending)}</span><span class="stat-label">سفارش در انتظار</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(s.rejected)}</span><span class="stat-label">سفارش ردشده</span></div>
        <div class="stat-card"><span class="stat-num">${s.conversion_rate}٪</span><span class="stat-label">نرخ تبدیل</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(s.aov)}</span><span class="stat-label">میانگین سبد خرید (تومان)</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(s.active_configs)}</span><span class="stat-label">کانفیگ فعال</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(s.open_tickets)}</span><span class="stat-label">تیکت باز</span></div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">📈 روند درآمد در بازه</div>
        <div class="bar-chart">
          ${s.daily_series.map((d) => `
            <div class="bar-chart-col">
              <div class="bar-chart-bar" style="height:${Math.max((d.revenue / maxRevenue) * 100, 3)}%" title="${fmt(d.revenue)} تومان"></div>
              <span class="bar-chart-label">${toJalaliMonthDay(d.date)}</span>
            </div>
          `).join("")}
        </div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🗂 تفکیک درآمد بر اساس دسته‌بندی</div>
        ${s.category_breakdown.length === 0 ? `<div class="hint-text" style="margin:0">فروشی در این بازه ثبت نشده.</div>` : s.category_breakdown.map((c) => `
          <div class="admin-list-row">
            <div class="admin-list-row-main">
              <span>${escHtml(c.name)}</span>
              <span class="hint-text" style="margin:0">${c.orders} سفارش</span>
            </div>
            <div class="admin-list-row-actions"><b>${fmt(c.revenue)} تومان</b></div>
          </div>
        `).join("")}
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🤝 رفرال در مقابل خرید مستقیم</div>
        <div class="stat-row"><span>از طریق رفرال</span><b>${fmt(s.referral_revenue)} تومان</b></div>
        <div class="stat-row"><span>خرید مستقیم</span><b>${fmt(s.direct_revenue)} تومان</b></div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🏆 پرفروش‌ترین محصولات این بازه</div>
        ${s.top_products.length === 0 ? `<div class="hint-text" style="margin:0">هنوز فروشی ثبت نشده.</div>` : s.top_products.map((p, i) => `
          <div class="admin-list-row">
            <div class="admin-list-row-main">
              <span>${i + 1}. ${escHtml(p.name)}</span>
              <span class="hint-text" style="margin:0">${p.orders} فروش · ${fmt(p.revenue)} تومان</span>
            </div>
          </div>
        `).join("")}
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🎫 پشتیبانی و مشتریان تکراری</div>
        <div class="stat-row"><span>تیکت ثبت‌شده در بازه</span><b>${fmt(s.tickets_created)}</b></div>
        <div class="stat-row"><span>تیکت باز</span><b>${fmt(s.tickets_open)}</b></div>
        <div class="stat-row"><span>میانگین زمان پاسخ اول</span><b>${s.avg_ticket_response_minutes != null ? s.avg_ticket_response_minutes + " دقیقه" : "—"}</b></div>
        <div class="stat-row"><span>نرخ مشتری تکراری</span><b>${s.repeat_customer_rate}٪ (${fmt(s.repeat_customers)}/${fmt(s.total_customers)})</b></div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">📦 موجودی انبار محصولات فعال</div>
        ${(!s.inventory || s.inventory.length === 0) ? `<div class="hint-text" style="margin:0">محصول فعالی ثبت نشده.</div>` : s.inventory.map((p) => `
          <div class="admin-list-row">
            <div class="admin-list-row-main">
              <span>${p.low_stock ? "⚠️ " : ""}${escHtml(p.name)}</span>
              <span class="hint-text" style="margin:0">${p.used} مصرف‌شده</span>
            </div>
            <div class="admin-list-row-actions"><b>${p.unused} آزاد</b></div>
          </div>
        `).join("")}
      </div>

      <a class="btn outline small" style="width:auto;display:inline-block;text-decoration:none;text-align:center" href="${withTenant(`/api/admin/orders/export?start_date=${s.start_date}&end_date=${s.end_date}`)}" target="_blank">📤 خروجی اکسل سفارش‌های این بازه (CSV)</a>
    `;

    body.querySelectorAll("[data-stats-preset]").forEach((el) => {
      el.onclick = () => {
        adminStatsRange = { preset: Number(el.dataset.statsPreset), startDate: "", endDate: "" };
        renderAdminStatsSection();
      };
    });
    document.getElementById("stats-apply-range").onclick = () => {
      const sJyv = Number(document.getElementById("stats-start-y").value);
      const sJmv = Number(document.getElementById("stats-start-m").value);
      const sJdv = Number(document.getElementById("stats-start-d").value);
      const eJyv = Number(document.getElementById("stats-end-y").value);
      const eJmv = Number(document.getElementById("stats-end-m").value);
      const eJdv = Number(document.getElementById("stats-end-d").value);
      const sd = jalaliToISO(sJyv, sJmv, sJdv);
      const ed = jalaliToISO(eJyv, eJmv, eJdv);
      if (sd > ed) { notify("تاریخ شروع باید قبل از تاریخ پایان باشد."); return; }
      adminStatsRange = { preset: 0, startDate: sd, endDate: ed };
      renderAdminStatsSection();
    };

    renderAdminAdvancedStatsCards(start, end);
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

// آمار پیشرفته (روند/درگاه‌ها/کمپین‌ها/نماینده‌ها/قیف تبدیل) - جدا و بعد از
// بخش اصلی بارگذاری می‌شود تا صفحه‌ی اول دیرتر ظاهر نشود؛ کارت‌های خودش را
// زیر همان بخش آمار اضافه می‌کند (بدون تب جدا، برای سادگی روی موبایل).
async function renderAdminAdvancedStatsCards(start, end) {
  const anchor = document.getElementById("admin-section-body");
  if (!anchor) return;
  const holder = document.createElement("div");
  holder.id = "admin-advanced-stats";
  holder.innerHTML = `<div class="card"><div class="eyebrow" style="margin-top:0">📈 آمار پیشرفته</div>${skeleton(2)}</div>`;
  anchor.appendChild(holder);
  try {
    const a = await api(`/api/admin/dashboard/advanced?start_date=${start}&end_date=${end}`);
    const gwMax = Math.max(...a.gateway_breakdown.map((g) => g.revenue), 1);
    const heat = a.hourly_heatmap;
    const dayNamesFa = ["یک‌شنبه", "دوشنبه", "سه‌شنبه", "چهارشنبه", "پنج‌شنبه", "جمعه", "شنبه"]; // sqlite %w: 0=یکشنبه
    const totalsByDay = heat.map((row, i) => [dayNamesFa[i], row.reduce((x, y) => x + y, 0)]);
    const totalsByHour = Array.from({ length: 24 }, (_, h) => heat.reduce((s2, row) => s2 + row[h], 0));
    const hasOrders = totalsByDay.some(([, c]) => c > 0);
    const bestDay = hasOrders ? totalsByDay.reduce((m, x) => (x[1] > m[1] ? x : m)) : null;
    const bestHour = hasOrders ? totalsByHour.indexOf(Math.max(...totalsByHour)) : null;

    holder.innerHTML = `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">💳 تفکیک درگاه‌های پرداخت</div>
        ${a.gateway_breakdown.length === 0 ? `<div class="hint-text" style="margin:0">تراکنشی ثبت نشده.</div>` : a.gateway_breakdown.map((g) => `
          <div class="admin-list-row" style="flex-direction:column;align-items:stretch;gap:4px">
            <div class="admin-list-row-main">
              <span>${escHtml(g.gateway)}</span>
              <span class="hint-text" style="margin:0">${g.success}/${g.attempts} موفق (${g.success_rate}٪)</span>
            </div>
            <div class="bar-track" style="height:6px;border-radius:3px;background:rgba(255,255,255,.08);overflow:hidden">
              <div style="height:100%;width:${Math.max(2, (g.revenue / gwMax) * 100)}%;border-radius:3px;background:var(--cyan)"></div>
            </div>
            <div class="admin-list-row-actions" style="justify-content:flex-start"><b>${fmt(g.revenue)} تومان</b></div>
          </div>
        `).join("")}
      </div>

      <div class="stat-grid">
        <div class="stat-card"><span class="stat-num">${fmt(a.funnel.new_users)}</span><span class="stat-label">عضو جدید</span></div>
        <div class="stat-card"><span class="stat-num">${a.funnel.start_to_attempt_rate}٪</span><span class="stat-label">سفارش ثبت کردند</span></div>
        <div class="stat-card"><span class="stat-num">${a.funnel.overall_conversion_rate}٪</span><span class="stat-label">نرخ تبدیل کلی</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(a.retention.returning_customers)}</span><span class="stat-label">مشتری بازگشتی</span></div>
        <div class="stat-card"><span class="stat-num">${fmt(a.retention.churned_customers)}</span><span class="stat-label">ریزش‌کرده (${a.retention.churn_window_days} روز)</span></div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🎯 منابع ورودی کاربر (کمپین‌ها)</div>
        ${a.campaign_performance.length === 0 ? `<div class="hint-text" style="margin:0">داده‌ای نیست.</div>` : a.campaign_performance.slice(0, 8).map((c) => `
          <div class="admin-list-row">
            <div class="admin-list-row-main">
              <span>${escHtml(c.source)}</span>
              <span class="hint-text" style="margin:0">${fmt(c.new_users)} کاربر → ${fmt(c.buyers)} خریدار (${c.conversion_rate}٪)</span>
            </div>
            <div class="admin-list-row-actions"><b>${fmt(c.revenue)} تومان</b></div>
          </div>
        `).join("")}
      </div>

      ${a.reseller_performance.length ? `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">🤝 عملکرد نمایندگان داخلی</div>
        ${a.reseller_performance.slice(0, 8).map((r) => `
          <div class="admin-list-row">
            <div class="admin-list-row-main">
              <span>${escHtml(r.name)}</span>
              <span class="hint-text" style="margin:0">${fmt(r.customers)} مشتری · ${fmt(r.orders)} فروش · کمیسیون ${fmt(r.commission_paid)}</span>
            </div>
            <div class="admin-list-row-actions"><b>${fmt(r.revenue)} تومان</b></div>
          </div>
        `).join("")}
      </div>` : ""}

      ${hasOrders ? `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">⏰ شلوغ‌ترین زمان‌ها (وقت تهران)</div>
        <div class="stat-row"><span>پرفروش‌ترین روز هفته</span><b>${bestDay[0]} (${fmt(bestDay[1])} سفارش)</b></div>
        <div class="stat-row"><span>پرفروش‌ترین ساعت</span><b>${String(bestHour).padStart(2, "0")}:00 تا ${String(bestHour + 1).padStart(2, "0")}:00 (${fmt(totalsByHour[bestHour])} سفارش)</b></div>
      </div>` : ""}
    `;
  } catch (e) {
    holder.innerHTML = `<div class="card">${errorState(e.message)}</div>`;
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > چیدمان منو
// ---------------------------------------------------------------------------

async function renderAdminMenuSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    const menu = await api("/api/admin/menu");
    adminMenuItems = menu;
    adminMenuCustomLayout = false;
    body.innerHTML = `
      <p class="hint-text">ترتیب، متن، رنگ و فعال/غیرفعال بودن دکمه‌های منوی اصلی بات را از اینجا مدیریت کن. با فلش‌ها جای دکمه‌ها را جابه‌جا کن؛ با دکمه‌ی «کنار قبلی / ردیف جدید» مشخص کن کدام دکمه‌ها کنار هم و کدام‌ها در ردیف جدا نمایش داده شوند.</p>
      <div class="card" id="admin-menu-list"></div>
      <button class="btn" id="admin-menu-save">💾 ذخیره تغییرات</button>
    `;
    renderAdminMenuList();
    document.getElementById("admin-menu-save").onclick = saveAdminMenu;
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > برندینگ (نام فروشگاه / بنر / عکس هدر / تم مینی‌اپ)
// ---------------------------------------------------------------------------

async function renderAdminBrandingSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    const branding = await api("/api/admin/settings/branding");
    body.innerHTML = `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">🎨 برندینگ مینی‌اپ</div>
        <p class="hint-text">نام و متن بالای صفحه‌ی مینی‌اپ (بنر) همینجا قابل تغییره.</p>
        <label class="field-label">نام فروشگاه (بالای صفحه، کنار آیکون ⚡)</label>
        <input class="input" id="brand-store-name" type="text" placeholder="مثال: SHOP VPN" value="${branding.store_name.replace(/"/g, "&quot;")}" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:10px" />
        <label class="field-label">متن بنر (زیر نام کاربر، مثلاً یک شعار کوتاه)</label>
        <input class="input" id="brand-banner-text" type="text" placeholder="مثال: اتصال امن و پایدار برقرار است" value="${branding.banner_text.replace(/"/g, "&quot;")}" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:4px" />
        <div class="field-error" id="brand-error"></div>
        <button class="btn" id="brand-save" style="margin-top:8px">💾 ذخیره برندینگ</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🖼 عکس بالای صفحه (به‌جای خورشید)</div>
        <p class="hint-text">می‌تونی به‌جای انیمیشن خورشید بالای مینی‌اپ، یک عکس/لوگوی دلخواه بذاری.</p>
        <div id="header-logo-preview" style="margin-bottom:10px">
          ${branding.header_image ? `<img src="${branding.header_image}" style="width:88px;height:88px;border-radius:50%;object-fit:cover;border:2px solid var(--glass-brd)" />` : `<span class="hint-text" style="margin:0">فعلاً عکسی تنظیم نشده؛ همون خورشید انیمیشنی نمایش داده می‌شه.</span>`}
        </div>
        <input type="file" accept="image/*" id="header-logo-file" style="margin-bottom:10px" />
        <div class="field-error" id="header-logo-error"></div>
        <div style="display:flex;gap:8px;margin-top:4px">
          <button class="btn" id="header-logo-save">💾 آپلود عکس</button>
          ${branding.header_image ? `<button class="btn outline danger" id="header-logo-reset">🗑 بازگشت به خورشید</button>` : ""}
        </div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🎨 تم مینی‌اپ</div>
        <p class="hint-text">یکی از تم‌های آماده رو برای رنگ‌بندی کل مینی‌اپ انتخاب کن.</p>
        <select class="input" id="theme-select" style="margin-bottom:10px">
          ${branding.themes.map((t) => `<option value="${t.id}" ${t.id === branding.theme ? "selected" : ""}>${t.label}</option>`).join("")}
        </select>
        <div class="field-error" id="theme-error"></div>
        <button class="btn" id="theme-save">💾 اعمال تم</button>
      </div>
    `;

    document.getElementById("brand-save").onclick = async () => {
      const errBox = document.getElementById("brand-error");
      errBox.textContent = "";
      const storeName = document.getElementById("brand-store-name").value.trim();
      const bannerText = document.getElementById("brand-banner-text").value.trim();
      if (!storeName || !bannerText) { errBox.textContent = "هر دو کادر باید پر باشند."; return; }
      try {
        await api("/api/admin/settings/branding", {
          method: "POST",
          body: JSON.stringify({ store_name: storeName, banner_text: bannerText }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("برندینگ ذخیره شد. برای دیدن تغییر، صفحه را دوباره باز کن.");
      } catch (e) { errBox.textContent = e.message; }
    };

    document.getElementById("header-logo-save").onclick = async () => {
      const errBox = document.getElementById("header-logo-error");
      errBox.textContent = "";
      const fileInput = document.getElementById("header-logo-file");
      const file = fileInput.files && fileInput.files[0];
      if (!file) { errBox.textContent = "ابتدا یک عکس انتخاب کن."; return; }
      const fd = new FormData();
      fd.append("photo", file);
      try {
        await apiUpload("/api/admin/settings/header-image", fd);
        tg.HapticFeedback.notificationOccurred("success");
        notify("عکس بالای صفحه ذخیره شد. برای دیدن تغییر، صفحه را دوباره باز کن.");
        renderAdminBrandingSection();
      } catch (e) { errBox.textContent = e.message; }
    };

    const resetBtn = document.getElementById("header-logo-reset");
    if (resetBtn) {
      resetBtn.onclick = async () => {
        if (!confirm("عکس سفارشی حذف و به خورشید انیمیشنی پیش‌فرض برگردد؟")) return;
        try {
          await api("/api/admin/settings/header-image", { method: "DELETE" });
          tg.HapticFeedback.notificationOccurred("success");
          renderAdminBrandingSection();
        } catch (e) { notify(e.message); }
      };
    }

    document.getElementById("theme-save").onclick = async () => {
      const errBox = document.getElementById("theme-error");
      errBox.textContent = "";
      const theme = document.getElementById("theme-select").value;
      try {
        await api("/api/admin/settings/theme", { method: "POST", body: JSON.stringify({ theme }) });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تم ذخیره شد. برای دیدن تغییر، صفحه را دوباره باز کن.");
      } catch (e) { errBox.textContent = e.message; }
    };
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > آیکون‌های خانه (دکمه‌های دسترسی سریع + کلیدهای سفارشی بات)
// ---------------------------------------------------------------------------
let adminHomeIconItems = [];

function adminHomeIconPreview(icon) {
  if (!icon) return `<span class="hint-text" style="margin:0">پیش‌فرض</span>`;
  if (icon.startsWith("data:image/")) return `<img src="${escHtml(icon)}" style="width:32px;height:32px;object-fit:contain;border-radius:6px" />`;
  return `<span style="font-size:24px;line-height:1">${escHtml(icon)}</span>`;
}

function collectHomeIconEdits() {
  document.querySelectorAll("[data-hicon-text]").forEach((el) => {
    const it = adminHomeIconItems.find((x) => x.key === el.dataset.hiconText);
    if (it && !String(it.icon || "").startsWith("data:image/")) it.icon = el.value.trim();
  });
}

function renderAdminHomeIconList() {
  const list = document.getElementById("home-icon-list");
  list.innerHTML = adminHomeIconItems.map((it) => {
    const isImg = String(it.icon || "").startsWith("data:image/");
    return `
      <div class="card" style="margin-bottom:8px">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px">
          <b>${escHtml(it.label)}${it.custom ? " 🔗" : ""}</b>
          <span>${adminHomeIconPreview(it.icon)}</span>
        </div>
        ${isImg ? "" : `<input class="input" type="text" maxlength="16" placeholder="ایموجی دلخواه، مثلاً 🔥" data-hicon-text="${escHtml(it.key)}" value="${escHtml(it.icon || "")}" style="margin-bottom:8px" />`}
        <div style="display:flex;gap:8px;flex-wrap:wrap">
          <label class="btn small outline" style="cursor:pointer;margin:0">
            🖼 آپلود تصویر
            <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" data-hicon-file="${escHtml(it.key)}" style="display:none" />
          </label>
          <button type="button" class="btn small outline danger" data-hicon-reset="${escHtml(it.key)}">↩️ پیش‌فرض</button>
        </div>
      </div>`;
  }).join("");
  list.querySelectorAll("[data-hicon-file]").forEach((input) => {
    input.onchange = async () => {
      const file = input.files && input.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("photo", file);
      try {
        collectHomeIconEdits();
        const res = await apiUpload("/api/admin/home-icons/upload", fd);
        const it = adminHomeIconItems.find((x) => x.key === input.dataset.hiconFile);
        if (it) it.icon = res.image;
        renderAdminHomeIconList();
      } catch (e) { notify(e.message); }
    };
  });
  list.querySelectorAll("[data-hicon-reset]").forEach((btn) => {
    btn.onclick = () => {
      collectHomeIconEdits();
      const it = adminHomeIconItems.find((x) => x.key === btn.dataset.hiconReset);
      if (it) it.icon = "";
      renderAdminHomeIconList();
    };
  });
}

async function renderAdminHomeIconsSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    const res = await api("/api/admin/home-icons");
    adminHomeIconItems = res.items;
    body.innerHTML = `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">🏠 آیکون دکمه‌های صفحه اصلی</div>
        <p class="hint-text">برای هر دکمه یک ایموجی بنویس یا یک تصویر (حداکثر ۲۵۶ کیلوبایت) آپلود کن. کلیدهای سفارشی ساخته‌شده در بات (🔗) هم اینجا آیکون می‌گیرند.</p>
        <div class="field-error" id="home-icon-error"></div>
        <button class="btn" id="home-icon-save">💾 ذخیره آیکون‌ها</button>
      </div>
      <div id="home-icon-list"></div>
    `;
    renderAdminHomeIconList();
    document.getElementById("home-icon-save").onclick = async () => {
      const errBox = document.getElementById("home-icon-error");
      errBox.textContent = "";
      collectHomeIconEdits();
      const icons = {};
      adminHomeIconItems.forEach((it) => { if (it.icon) icons[it.key] = it.icon; });
      try {
        await api("/api/admin/home-icons", { method: "POST", body: JSON.stringify({ icons }) });
        tg.HapticFeedback.notificationOccurred("success");
        notify("آیکون‌ها ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > بنرها (کاروسل بالای صفحه‌ی خانه)
// ---------------------------------------------------------------------------

let adminBannerItems = [];

// مقصدهایی که با ضربه‌زدن روی یک بنر ممکن است باز شوند؛ value باید دقیقاً با
// کلیدهای شیء `tabs` در پایین همین فایل یکی باشد.
const BANNER_NAV_OPTIONS = [
  { value: "store", label: "🛒 فروشگاه (خرید سرویس)" },
  { value: "services", label: "🛡 سرویس‌های من" },
  { value: "wallet", label: "💳 کیف پول" },
  { value: "profile", label: "👤 حساب کاربری" },
  { value: "support", label: "💬 پشتیبانی" },
  { value: "referral", label: "🤝 دعوت دوستان" },
  { value: "test", label: "🧪 کانفیگ تست رایگان" },
  { value: "wheel", label: "🎡 چرخ شانس" },
  { value: "home", label: "🏠 صفحه‌ی خانه" },
];

// چند گرادیانِ آماده برای انتخاب سریعِ رنگ پس‌زمینه‌ی بنر؛ روی هرکدام بزنی‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍
// در کادر متنی زیرش پر می‌شود و می‌شود آن را هم دستی ویرایش کرد.
const BANNER_BG_PRESETS = [
  "linear-gradient(120deg, #0d1a12, #123a20 55%, #17532c)",
  "linear-gradient(120deg, #2b1608, #4d2510 55%, #7a3a14)",
  "linear-gradient(120deg, #0d1420, #142845 55%, #1c3f6e)",
  "linear-gradient(120deg, #150c22, #2a1440 55%, #431f66)",
  "linear-gradient(120deg, #2a0d16, #4d1027 55%, #7a1b45)",
  "linear-gradient(120deg, #1a1405, #3d2f0a 55%, #5e480f)",
];

const BANNER_ANGLE_OPTIONS = [
  { value: "90", label: "↓ عمودی" },
  { value: "120", label: "↘ مورب (پیش‌فرض)" },
  { value: "180", label: "← افقی (راست به چپ)" },
  { value: "0", label: "→ افقی (چپ به راست)" },
  { value: "45", label: "↗ مورب معکوس" },
];

// از یک رشته‌ی گرادیان CSS، اولین یا دومین کد رنگ هگز را استخراج می‌کند (برای
// مقداردهی اولیه‌ی انتخاب‌گرهای رنگی)؛ اگر چیزی پیدا نشود یک پیش‌فرض برمی‌گرداند.
function bannerGradientColorAt(bgStr, index) {
  const matches = String(bgStr || "").match(/#[0-9a-fA-F]{3,8}/g) || [];
  if (matches[index]) {
    let hex = matches[index];
    if (hex.length === 4) hex = "#" + [...hex.slice(1)].map((c) => c + c).join(""); // #abc -> #aabbcc
    return hex.slice(0, 7);
  }
  return index === 0 ? "#150c22" : "#431f66";
}

function bannerGradientAngle(bgStr) {
  const m = String(bgStr || "").match(/linear-gradient\(\s*(\d+)deg/);
  return m ? m[1] : "120";
}

function updateBannerGradientFromControls(idx) {
  const c1 = document.querySelector(`.banner-color-swatch-btn[data-idx="${idx}"][data-which="1"]`).dataset.color;
  const c2 = document.querySelector(`.banner-color-swatch-btn[data-idx="${idx}"][data-which="2"]`).dataset.color;
  const angle = document.querySelector(`.banner-angle-input[data-idx="${idx}"]`).value;
  const gradient = `linear-gradient(${angle}deg, ${c1}, ${c2})`;
  const bgInput = document.querySelector(`.banner-bg-input[data-idx="${idx}"]`);
  if (bgInput) bgInput.value = gradient;
  if (!adminBannerItems[Number(idx)].image) {
    const preview = document.querySelector(`.banner-preview[data-idx="${idx}"]`);
    if (preview) preview.style.background = gradient;
  }
}

// ---------------------------------------------------------------------------
// انتخاب‌گر کامل رنگ (طیف کامل + تیرگی/روشنی + هیو) — چون input[type=color]
// داخل مرورگر درون‌برنامه‌ای تلگرام روی همه‌ی گوشی‌ها درست کار نمی‌کند، یک
// پیکر رنگ اختصاصی با HTML/CSS/Pointer Events ساخته شده که در همه‌جا یکسان کار می‌کند.
// ---------------------------------------------------------------------------

function hsvToRgb(h, s, v) {
  s /= 100; v /= 100;
  const c = v * s;
  const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
  const m = v - c;
  let r, g, b;
  if (h < 60) [r, g, b] = [c, x, 0];
  else if (h < 120) [r, g, b] = [x, c, 0];
  else if (h < 180) [r, g, b] = [0, c, x];
  else if (h < 240) [r, g, b] = [0, x, c];
  else if (h < 300) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  return [Math.round((r + m) * 255), Math.round((g + m) * 255), Math.round((b + m) * 255)];
}

function rgbToHex(r, g, b) {
  return "#" + [r, g, b].map((n) => n.toString(16).padStart(2, "0")).join("");
}

function hsvToHex(h, s, v) {
  return rgbToHex(...hsvToRgb(h, s, v));
}

function hexToRgb(hex) {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(String(hex || "").trim());
  if (!m) return [21, 12, 34];
  return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
}

function rgbToHsv(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b);
  const d = max - min;
  let h = 0;
  if (d !== 0) {
    if (max === r) h = (((g - b) / d) % 6) * 60;
    else if (max === g) h = ((b - r) / d + 2) * 60;
    else h = ((r - g) / d + 4) * 60;
    if (h < 0) h += 360;
  }
  return [h, max === 0 ? 0 : (d / max) * 100, max * 100];
}

function hexToHsv(hex) {
  return rgbToHsv(...hexToRgb(hex));
}

function openColorPickerModal(initialHex, onConfirm) {
  const [h0, s0, v0] = hexToHsv(initialHex);
  const state = { h: h0, s: s0, v: v0 };

  const overlay = document.createElement("div");
  overlay.className = "color-picker-overlay";
  overlay.innerHTML = `
    <div class="color-picker-modal">
      <div class="color-picker-picker-row">
        <div class="color-picker-sv" id="cp-sv"><div class="color-picker-sv-thumb" id="cp-sv-thumb"></div></div>
        <div class="color-picker-hue" id="cp-hue"><div class="color-picker-hue-thumb" id="cp-hue-thumb"></div></div>
      </div>
      <div class="color-picker-bottom">
        <div class="color-picker-preview" id="cp-preview"></div>
        <input class="input color-picker-hex" id="cp-hex" type="text" maxlength="7" />
      </div>
      <div class="color-picker-actions">
        <button type="button" class="btn outline" id="cp-cancel">انصراف</button>
        <button type="button" class="btn" id="cp-ok">✓ تایید انتخاب</button>
      </div>
    </div>
  `;
  document.body.appendChild(overlay);

  const svEl = overlay.querySelector("#cp-sv");
  const svThumb = overlay.querySelector("#cp-sv-thumb");
  const hueEl = overlay.querySelector("#cp-hue");
  const hueThumb = overlay.querySelector("#cp-hue-thumb");
  const preview = overlay.querySelector("#cp-preview");
  const hexInput = overlay.querySelector("#cp-hex");

  function render() {
    svEl.style.background = `linear-gradient(to top, #000, transparent), linear-gradient(to right, #fff, transparent), hsl(${state.h}, 100%, 50%)`;
    svThumb.style.left = `${state.s}%`;
    svThumb.style.top = `${100 - state.v}%`;
    hueThumb.style.top = `${(state.h / 360) * 100}%`;
    const hex = hsvToHex(state.h, state.s, state.v);
    preview.style.background = hex;
    hexInput.value = hex;
  }
  render();

  function setSvFromPoint(clientX, clientY) {
    const rect = svEl.getBoundingClientRect();
    const x = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
    const y = Math.max(0, Math.min(1, (clientY - rect.top) / rect.height));
    state.s = x * 100;
    state.v = (1 - y) * 100;
    render();
  }
  function setHueFromPoint(clientY) {
    const rect = hueEl.getBoundingClientRect();
    const y = Math.max(0, Math.min(1, (clientY - rect.top) / rect.height));
    state.h = y * 360;
    render();
  }

  let draggingSv = false, draggingHue = false;
  svEl.addEventListener("pointerdown", (e) => {
    draggingSv = true;
    svEl.setPointerCapture(e.pointerId);
    setSvFromPoint(e.clientX, e.clientY);
  });
  svEl.addEventListener("pointermove", (e) => { if (draggingSv) setSvFromPoint(e.clientX, e.clientY); });
  svEl.addEventListener("pointerup", () => { draggingSv = false; });
  svEl.addEventListener("pointercancel", () => { draggingSv = false; });

  hueEl.addEventListener("pointerdown", (e) => {
    draggingHue = true;
    hueEl.setPointerCapture(e.pointerId);
    setHueFromPoint(e.clientY);
  });
  hueEl.addEventListener("pointermove", (e) => { if (draggingHue) setHueFromPoint(e.clientY); });
  hueEl.addEventListener("pointerup", () => { draggingHue = false; });
  hueEl.addEventListener("pointercancel", () => { draggingHue = false; });

  hexInput.addEventListener("change", () => {
    let v = hexInput.value.trim();
    if (!v.startsWith("#")) v = "#" + v;
    if (/^#[0-9a-fA-F]{6}$/.test(v)) {
      const [h, s, val] = hexToHsv(v);
      state.h = h; state.s = s; state.v = val;
      render();
    }
  });

  function close() { overlay.remove(); }
  overlay.querySelector("#cp-cancel").onclick = close;
  overlay.addEventListener("click", (e) => { if (e.target === overlay) close(); });
  overlay.querySelector("#cp-ok").onclick = () => {
    const hex = hexInput.value;
    close();
    onConfirm(hex);
  };
}

async function renderAdminBannersSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    const banners = await api("/api/admin/banners");
    adminBannerItems = banners;
    body.innerHTML = `
      <p class="hint-text">بنرهای کاروسل بالای صفحه‌ی خانه را همین‌جا اضافه، ویرایش، حذف یا مرتب کن. مشخص کن با ضربه‌زدن روی هر بنر، کاربر به کدام بخش مینی‌اپ منتقل شود.</p>
      <div class="card" id="admin-banner-list"></div>
      <button class="btn outline" id="admin-banner-add" style="margin-bottom:10px">➕ افزودن بنر جدید</button>
      <button class="btn" id="admin-banner-save">💾 ذخیره بنرها</button>
    `;
    renderAdminBannerList();
    document.getElementById("admin-banner-add").onclick = () => {
      collectBannerEdits();
      adminBannerItems.push({
        id: "",
        icon: "✨",
        title: "بنر جدید",
        sub: "",
        cta: "مشاهده",
        nav: "store",
        bg: BANNER_BG_PRESETS[0],
        image: "",
        image_only: false,
        enabled: true,
      });
      renderAdminBannerList();
    };
    document.getElementById("admin-banner-save").onclick = saveAdminBanners;
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

function renderAdminBannerList() {
  const list = document.getElementById("admin-banner-list");
  if (adminBannerItems.length === 0) {
    list.innerHTML = `<div class="state-msg"><span class="ic">🖼</span>هنوز بنری اضافه نشده.</div>`;
    return;
  }
  list.innerHTML = adminBannerItems.map((item, idx) => adminBannerRow(item, idx)).join("");
  adminBannerItems.forEach((item, idx) => {
    const upBtn = document.getElementById(`banner-up-${idx}`);
    const downBtn = document.getElementById(`banner-down-${idx}`);
    const delBtn = document.getElementById(`banner-del-${idx}`);
    if (upBtn) upBtn.onclick = () => moveBannerItem(idx, -1);
    if (downBtn) downBtn.onclick = () => moveBannerItem(idx, 1);
    if (delBtn) delBtn.onclick = () => removeBannerItem(idx);
  });
  list.querySelectorAll(".banner-bg-swatch").forEach((sw) => {
    sw.onclick = () => {
      const idx = Number(sw.dataset.idx);
      const bg = sw.dataset.bg;
      const input = document.querySelector(`.banner-bg-input[data-idx="${idx}"]`);
      if (input) input.value = bg;
      if (!adminBannerItems[idx].image) {
        const preview = document.querySelector(`.banner-preview[data-idx="${idx}"]`);
        if (preview) preview.style.background = bg;
      }
    };
  });
  list.querySelectorAll(".banner-bg-input").forEach((input) => {
    input.oninput = () => {
      if (adminBannerItems[Number(input.dataset.idx)].image) return;
      const preview = document.querySelector(`.banner-preview[data-idx="${input.dataset.idx}"]`);
      if (preview) preview.style.background = input.value;
    };
  });
  list.querySelectorAll(".banner-color-swatch-btn, .banner-angle-input").forEach((el) => {
    if (el.classList.contains("banner-angle-input")) {
      el.onchange = () => updateBannerGradientFromControls(el.dataset.idx);
      return;
    }
    el.onclick = () => {
      openColorPickerModal(el.dataset.color, (hex) => {
        el.dataset.color = hex;
        el.style.background = hex;
        updateBannerGradientFromControls(el.dataset.idx);
      });
    };
  });
  list.querySelectorAll(".banner-image-upload").forEach((btn) => {
    btn.onclick = async () => {
      const idx = Number(btn.dataset.idx);
      const errBox = document.getElementById(`banner-image-error-${idx}`);
      errBox.textContent = "";
      const fileInput = document.querySelector(`.banner-image-file[data-idx="${idx}"]`);
      const file = fileInput.files && fileInput.files[0];
      if (!file) { errBox.textContent = "ابتدا یک عکس انتخاب کن."; return; }
      const fd = new FormData();
      fd.append("photo", file);
      btn.disabled = true;
      btn.textContent = "در حال آپلود...";
      try {
        collectBannerEdits();
        const res = await apiUpload("/api/admin/banners/upload-image", fd);
        adminBannerItems[idx].image = res.image;
        adminBannerItems[idx].image_only = true;
        tg.HapticFeedback.notificationOccurred("success");
        renderAdminBannerList();
      } catch (e) {
        errBox.textContent = e.message;
        btn.disabled = false;
        btn.textContent = "📤 آپلود این عکس";
      }
    };
  });
  list.querySelectorAll(".banner-image-clear").forEach((btn) => {
    btn.onclick = () => {
      collectBannerEdits();
      const idx = Number(btn.dataset.idx);
      adminBannerItems[idx].image = "";
      adminBannerItems[idx].image_only = false;
      renderAdminBannerList();
    };
  });
}

function adminBannerRow(item, idx) {
  const previewBg = item.image ? `url('${item.image}') center/cover no-repeat` : (item.bg || BANNER_BG_PRESETS[0]);
  return `
    <div class="menu-row" data-idx="${idx}">
      <div class="menu-row-top">
        <span class="menu-row-label">بنر ${idx + 1}${item.kind === "expiry" ? " ⏰ (خودکار: انقضای سرویس)" : item.kind === "referral" ? " 🤝 (خودکار: دعوت دوستان)" : ""}${item.enabled === false ? " (غیرفعال)" : ""}</span>
        <div class="menu-row-arrows">
          <button type="button" class="btn small outline" id="banner-up-${idx}" ${idx === 0 ? "disabled" : ""}>▲</button>
          <button type="button" class="btn small outline" id="banner-down-${idx}" ${idx === adminBannerItems.length - 1 ? "disabled" : ""}>▼</button>
          <button type="button" class="btn small outline danger" id="banner-del-${idx}" ${item.kind ? "disabled title=\"این بنر خودکار است؛ برای مخفی‌کردن، آن را غیرفعال کن\"" : ""}>🗑</button>
        </div>
      </div>
      <div class="menu-row-body">
        ${item.kind ? `<p class="hint-text" style="margin-top:0">این بنر فقط وقتی شرطش برقرار باشد نمایش داده می‌شود (${item.kind === "expiry" ? "کاربر سرویس نزدیک به انقضا دارد؛ در توضیح، {n} = تعداد سرویس‌ها" : "لینک دعوت دوستان فعال است"}). متن، رنگ، عکس، ترتیب و فعال/غیرفعال‌بودنش قابل تغییر است.</p>` : ""}
        <div class="banner-preview" data-idx="${idx}" style="background:${previewBg}">
          ${item.image && item.image_only ? "" : `
          <span class="banner-preview-icon banner-icon-input-wrap"><input class="banner-icon-input" data-idx="${idx}" type="text" value="${escHtml(item.icon || "")}" maxlength="4" /></span>
          <span class="banner-preview-title">${escHtml(item.title || "بنر جدید")}</span>
          `}
        </div>

        <p class="hint-text" style="margin-top:0">🖼 می‌تونی به‌جای رنگ گرادیانی، یک عکسِ از قبل طراحی‌شده برای این بنر آپلود کنی. اندازه‌ی پیشنهادی: عرض ۱۲۰۰ پیکسل، ارتفاع ۴۰۰ پیکسل (نسبت تقریبی ۳:۱ — همون شکل کشیده‌ی بنرهای بالای صفحه)، فرمت JPG / PNG / WebP، حجم زیر ۲ مگابایت. عکسی با نسبت دیگه هم کار می‌کنه ولی ممکنه بالا/پایینش برش بخوره چون کل کادر رو پر می‌کنه (cover).</p>
        <div id="banner-image-preview-${idx}">
          ${item.image ? `<img src="${item.image}" style="width:100%;max-width:260px;border-radius:10px;border:1px solid var(--glass-brd);margin-bottom:8px;display:block" />` : ""}
        </div>
        <input type="file" accept="image/*" class="banner-image-file" data-idx="${idx}" style="margin-bottom:8px" />
        <div class="field-error" id="banner-image-error-${idx}"></div>
        <div style="display:flex;gap:8px;margin-bottom:8px">
          <button type="button" class="btn small outline banner-image-upload" data-idx="${idx}">📤 آپلود این عکس</button>
          ${item.image ? `<button type="button" class="btn small outline danger banner-image-clear" data-idx="${idx}">🗑 حذف عکس</button>` : ""}
        </div>
        ${item.image ? `
        <label class="menu-toggle" style="margin-bottom:10px">
          <input type="checkbox" class="banner-imageonly-input" data-idx="${idx}" ${item.image_only ? "checked" : ""} />
          <span>فقط عکس نمایش داده شود (بدون آیکون/عنوان روی آن — برای بنرهای آماده مناسب‌تره)</span>
        </label>
        ` : ""}

        <label class="field-label">عنوان بنر</label>
        <input class="input banner-title-input" data-idx="${idx}" type="text" value="${escHtml(item.title || "")}" placeholder="مثال: خرید سرویس جدید!" style="direction:rtl;text-align:right;font-family:var(--font-body)" />
        <label class="field-label">توضیح کوتاه</label>
        <input class="input banner-sub-input" data-idx="${idx}" type="text" value="${escHtml(item.sub || "")}" placeholder="یک جمله‌ی کوتاه توضیحی" style="direction:rtl;text-align:right;font-family:var(--font-body)" />
        <label class="field-label">متن دکمه</label>
        <input class="input banner-cta-input" data-idx="${idx}" type="text" value="${escHtml(item.cta || "")}" placeholder="مثال: شروع خرید" style="direction:rtl;text-align:right;font-family:var(--font-body)" />
        <label class="field-label">با ضربه‌زدن، کاربر منتقل شود به:</label>
        <select class="input banner-nav-input" data-idx="${idx}">
          ${BANNER_NAV_OPTIONS.map((o) => `<option value="${o.value}" ${o.value === item.nav ? "selected" : ""}>${o.label}</option>`).join("")}
        </select>
        <label class="field-label">رنگ پس‌زمینه (وقتی عکس آپلود نشده باشد)</label>
        <p class="hint-text" style="margin-top:0">با دو دکمه‌ی رنگی زیر، صفحه‌ی کامل انتخاب رنگ باز می‌شه (طیف کامل + تیرگی/روشنی، دقیقاً مثل فتوشاپ) و ازشون یک گرادیان دورنگ می‌سازه. اگه دلت یک رنگ ساده (بدون گرادیان) بخواد، هر دو رنگ رو یکی انتخاب کن.</p>
        <div class="banner-color-picker-row">
          <div class="banner-color-picker">
            <button type="button" class="banner-color-swatch-btn" data-idx="${idx}" data-which="1" data-color="${bannerGradientColorAt(item.bg, 0)}" style="background:${bannerGradientColorAt(item.bg, 0)}"></button>
            <span>رنگ شروع</span>
          </div>
          <div class="banner-color-picker">
            <button type="button" class="banner-color-swatch-btn" data-idx="${idx}" data-which="2" data-color="${bannerGradientColorAt(item.bg, 1)}" style="background:${bannerGradientColorAt(item.bg, 1)}"></button>
            <span>رنگ پایان</span>
          </div>
          <select class="input banner-angle-input" data-idx="${idx}" style="width:auto;flex:1">
            ${BANNER_ANGLE_OPTIONS.map((a) => `<option value="${a.value}" ${a.value === bannerGradientAngle(item.bg) ? "selected" : ""}>${a.label}</option>`).join("")}
          </select>
        </div>
        <p class="hint-text" style="margin:6px 0 4px">یا از پیش‌فرض‌های آماده انتخاب کن:</p>
        <div class="banner-bg-swatches">
          ${BANNER_BG_PRESETS.map((bg) => `<button type="button" class="banner-bg-swatch" data-idx="${idx}" data-bg="${bg}" style="background:${bg}"></button>`).join("")}
        </div>
        <label class="field-label">کد CSS نهایی (می‌تونی دستی هم ویرایش کنی)</label>
        <input class="input banner-bg-input" data-idx="${idx}" type="text" value="${escHtml(item.bg || "")}" placeholder="کد گرادیان/رنگ CSS دلخواه" style="direction:ltr;text-align:left;font-family:var(--font-mono);font-size:11px" />
        <label class="menu-toggle">
          <input type="checkbox" class="banner-enabled-input" data-idx="${idx}" ${item.enabled !== false ? "checked" : ""} />
          <span>فعال (در کاروسل خانه نمایش داده شود)</span>
        </label>
      </div>
    </div>
  `;
}

function collectBannerEdits() {
  document.querySelectorAll(".banner-icon-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].icon = el.value;
  });
  document.querySelectorAll(".banner-title-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].title = el.value;
  });
  document.querySelectorAll(".banner-sub-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].sub = el.value;
  });
  document.querySelectorAll(".banner-cta-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].cta = el.value;
  });
  document.querySelectorAll(".banner-nav-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].nav = el.value;
  });
  document.querySelectorAll(".banner-bg-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].bg = el.value;
  });
  document.querySelectorAll(".banner-imageonly-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].image_only = el.checked;
  });
  document.querySelectorAll(".banner-enabled-input").forEach((el) => {
    adminBannerItems[Number(el.dataset.idx)].enabled = el.checked;
  });
}

function moveBannerItem(idx, dir) {
  collectBannerEdits();
  const newIdx = idx + dir;
  if (newIdx < 0 || newIdx >= adminBannerItems.length) return;
  const tmp = adminBannerItems[idx];
  adminBannerItems[idx] = adminBannerItems[newIdx];
  adminBannerItems[newIdx] = tmp;
  renderAdminBannerList();
}

function removeBannerItem(idx) {
  collectBannerEdits();
  if (adminBannerItems[idx] && adminBannerItems[idx].kind) return;
  adminBannerItems.splice(idx, 1);
  renderAdminBannerList();
}

async function saveAdminBanners() {
  collectBannerEdits();
  const saveBtn = document.getElementById("admin-banner-save");
  saveBtn.disabled = true;
  saveBtn.textContent = "در حال ذخیره...";
  try {
    const res = await api("/api/admin/banners", {
      method: "POST",
      body: JSON.stringify({ banners: adminBannerItems }),
    });
    adminBannerItems = res.banners;
    tg.HapticFeedback.notificationOccurred("success");
    notify("بنرها ذخیره شد. برای دیدن تغییرات، صفحه‌ی خانه را دوباره باز کن.");
    renderAdminBannerList();
  } catch (e) {
    notify(e.message);
  } finally {
    saveBtn.disabled = false;
    saveBtn.textContent = "💾 ذخیره بنرها";
  }
}

function computeAdminMenuRowNumbers() {
  let row = 0;
  return adminMenuItems.map((it, idx) => {
    if (idx === 0 || it.break_before !== false) row++;
    return row;
  });
}

function renderAdminMenuList() {
  const list = document.getElementById("admin-menu-list");
  const rowNumbers = computeAdminMenuRowNumbers();
  list.innerHTML = adminMenuItems.map((item, idx) => adminMenuRow(item, idx, rowNumbers)).join("");
  adminMenuItems.forEach((item, idx) => {
    const upBtn = document.getElementById(`menu-up-${idx}`);
    const downBtn = document.getElementById(`menu-down-${idx}`);
    const breakBtn = document.getElementById(`menu-break-${idx}`);
    if (upBtn) upBtn.onclick = () => moveMenuItem(idx, -1);
    if (downBtn) downBtn.onclick = () => moveMenuItem(idx, 1);
    if (breakBtn) breakBtn.onclick = () => toggleMenuBreak(idx);
  });
}

function toggleMenuBreak(idx) {
  collectMenuEdits();
  const item = adminMenuItems[idx];
  if (!item || idx === 0) return;
  item.break_before = item.break_before === false ? true : false;
  adminMenuCustomLayout = true;
  renderAdminMenuList();
}

function adminMenuRow(item, idx, rowNumbers) {
  const styleSelect = item.has_style
    ? `<select class="input menu-style-input" data-idx="${idx}">
        ${STYLE_OPTIONS.map((o) => `<option value="${o.value}" ${o.value === (item.style || "") ? "selected" : ""}>${o.label}</option>`).join("")}
      </select>`
    : "";
  const textInput = item.has_text
    ? `<input class="input menu-text-input" data-idx="${idx}" type="text" value="${(item.text || "").replace(/"/g, "&quot;")}" placeholder="متن دکمه" />`
    : `<div class="hint-text" style="margin:0">${item.label} (بدون متن قابل‌ویرایش)</div>`;
  const toggle = item.togglable
    ? `<label class="menu-toggle">
        <input type="checkbox" class="menu-enabled-input" data-idx="${idx}" ${item.enabled ? "checked" : ""} />
        <span>فعال</span>
      </label>`
    : "";
  const joined = idx > 0 && item.break_before === false;
  const breakBtn = idx > 0
    ? `<button type="button" class="btn small ${joined ? "" : "outline"}" id="menu-break-${idx}" title="کنار دکمه‌ی قبلی یا در ردیف جدید">${joined ? "↔ کنار قبلی" : "⤵ ردیف جدید"}</button>`
    : "";
  return `
    <div class="menu-row" data-idx="${idx}">
      <div class="menu-row-top">
        <span class="menu-row-label">ردیف ${rowNumbers[idx]} · ${item.label}${item.admin_only ? " (فقط ادمین)" : ""}</span>
        <div class="menu-row-arrows">
          ${breakBtn}
          <button type="button" class="btn small outline" id="menu-up-${idx}" ${idx === 0 ? "disabled" : ""}>▲</button>
          <button type="button" class="btn small outline" id="menu-down-${idx}" ${idx === adminMenuItems.length - 1 ? "disabled" : ""}>▼</button>
        </div>
      </div>
      <div class="menu-row-body">
        ${textInput}
        ${styleSelect}
        ${toggle}
      </div>
    </div>
  `;
}

function collectMenuEdits() {
  document.querySelectorAll(".menu-text-input").forEach((el) => {
    adminMenuItems[Number(el.dataset.idx)].text = el.value;
  });
  document.querySelectorAll(".menu-style-input").forEach((el) => {
    adminMenuItems[Number(el.dataset.idx)].style = el.value;
  });
  document.querySelectorAll(".menu-enabled-input").forEach((el) => {
    adminMenuItems[Number(el.dataset.idx)].enabled = el.checked;
  });
}

function moveMenuItem(idx, dir) {
  collectMenuEdits();
  const newIdx = idx + dir;
  if (newIdx < 0 || newIdx >= adminMenuItems.length) return;
  const tmp = adminMenuItems[idx];
  adminMenuItems[idx] = adminMenuItems[newIdx];
  adminMenuItems[newIdx] = tmp;
  renderAdminMenuList();
}

async function saveAdminMenu() {
  collectMenuEdits();
  const saveBtn = document.getElementById("admin-menu-save");
  saveBtn.disabled = true;
  saveBtn.textContent = "در حال ذخیره...";
  try {
    const payload = {
      order: adminMenuItems.map((i) => i.key),
      buttons: adminMenuItems.map((i) => ({ key: i.key, text: i.text, style: i.style, enabled: i.enabled })),
    };
    if (adminMenuCustomLayout) {
      // اگه کاربر همین الان حداقل یک‌بار چیدمان ردیف‌ها رو دستی عوض کرده، بقیه‌ی
      // آیتم‌هایی که هنوز break_before نامشخص (null) دارن، به‌صورت پیش‌فرض
      // «ردیف جدا» در نظر گرفته می‌شن تا رفتار قابل‌پیش‌بینی بمونه.
      payload.row_breaks = adminMenuItems.filter((i, idx) => idx > 0 && i.break_before !== false).map((i) => i.key);
    }
    await api("/api/admin/menu", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    tg.HapticFeedback.notificationOccurred("success");
    notify("چیدمان منو با موفقیت ذخیره شد. برای دیدن تغییرات، بات را دوباره در تلگرام باز کن.");
  } catch (e) {
    notify(e.message);
  } finally {
    saveBtn.disabled = false;
    saveBtn.textContent = "💾 ذخیره تغییرات";
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > پنل‌های VPN (ساخت کانفیگ شخصی)
// ---------------------------------------------------------------------------

// ------------------------------------------------------------------------
// مدیریت SSH: نودها / حساب‌ها / استخرها (مشابه بخش پنل‌های VPN)
// ------------------------------------------------------------------------
let adminSshView = { tab: "nodes", mode: "list" }; // tab: nodes | accounts | pools ; mode: list | add-node | add-account | add-pool | attach | created | hosts
const SSH_STATUS_FA = { active: "فعال", pending: "در انتظار", error: "خطا", degraded: "ناپایدار", disabled: "غیرفعال", stale: "داده قدیمی", exceeded: "سهمیه تمام‌شده", quota_exceeded: "سهمیه تمام‌شده", expired: "منقضی", deleted: "حذف‌شده" };
const sshStatus = (s) => SSH_STATUS_FA[s] || s || "نامشخص";
const sshIcon = (s) => ({ active: "🟢", pending: "🟡", degraded: "🟠", disabled: "⚪" }[s] || "🔴");
const sshBytes = (n) => { n = Number(n || 0); return n < 1024 ** 3 ? `${(n / 1024 ** 2).toFixed(1)} MB` : `${(n / 1024 ** 3).toFixed(2)} GB`; };
const SSH_LTR = "direction:ltr;text-align:left;margin-bottom:10px";

async function renderAdminSshSection() {
  const body = document.getElementById("admin-section-body");
  const v = adminSshView;
  const rerender = () => renderAdminSshSection();
  const goList = (tab) => { adminSshView = { tab: tab || adminSshView.tab, mode: "list" }; rerender(); };
  body.innerHTML = skeleton(3);
  try {
    const d = await api("/api/admin/ssh/overview");
    const nodes = d.nodes || [], pools = d.pools || [];
    const accounts = (d.accounts || []).filter((a) => a.status !== "deleted");
    const activePools = pools.filter((p) => p.status === "active");

    // ---------- فرم‌ها ----------
    if (v.mode === "add-node") {
      body.innerHTML = `<div class="card">
        <div class="eyebrow" style="margin-top:0">➕ افزودن نود SSH (نصب خودکار)</div>
        <label class="field-label">نام نود</label>
        <input class="input" id="sn-name" type="text" placeholder="Germany-SSH-1" style="margin-bottom:10px" />
        <label class="field-label">آی‌پی یا دامنه سرور</label>
        <input class="input" id="sn-host" type="text" placeholder="203.0.113.10" style="${SSH_LTR}" />
        <label class="field-label">پورت SSH</label>
        <input class="input" id="sn-port" type="number" value="22" style="${SSH_LTR}" />
        <label class="field-label">رمز root</label>
        <input class="input" id="sn-pass" type="password" autocomplete="off" style="${SSH_LTR}" />
        <p class="hint-text" style="margin-top:0">سرور باید Ubuntu/Debian تازه باشد. نصب Agent، گواهی TLS، توکن و فایروال خودکار انجام می‌شود. کاربر غیر Root باید sudo داشته باشد؛ رمز SSH ذخیره نمی‌شود.</p>
        <pre id="sn-log" class="hint-text" style="display:none;white-space:pre-wrap;direction:ltr;text-align:left"></pre>
        <div class="field-error" id="sn-error"></div>
        <div style="display:flex;gap:8px;margin-top:8px">
          <button class="btn" id="sn-save">⚡ نصب و راه‌اندازی</button>
          <button class="btn outline" id="sn-cancel">انصراف</button>
        </div></div>`;
      document.getElementById("sn-cancel").onclick = () => goList("nodes");
      document.getElementById("sn-save").onclick = async (e) => {
        const btn = e.currentTarget, err = document.getElementById("sn-error"), logEl = document.getElementById("sn-log");
        err.textContent = "";
        const name = document.getElementById("sn-name").value.trim(), host = document.getElementById("sn-host").value.trim();
        const password = document.getElementById("sn-pass").value;
        const username = document.getElementById("sn-user").value.trim();
        if (!name || !host || !username || !password) { err.textContent = "نام، آی‌پی، نام کاربری و رمز SSH را وارد کن."; return; }
        btn.disabled = true; logEl.style.display = ""; logEl.textContent = "شروع نصب...";
        try {
          const r = await api("/api/admin/ssh/nodes/auto-install", { method: "POST", body: JSON.stringify({ name, host, ssh_port: Number(document.getElementById("sn-port").value) || 22, username, password }) });
          document.getElementById("sn-pass").value = "";
          for (let i = 0; i < 400; i++) {
            await new Promise((res) => setTimeout(res, 3000));
            if (!document.getElementById("sn-log")) return; // کاربر صفحه را عوض کرد
            const j = await api(`/api/admin/ssh/nodes/install-jobs/${r.job_id}`);
            logEl.textContent = (j.log || []).join("\n");
            if (j.status === "done") { notify(j.warning ? "نود نصب شد؛ " + j.warning : "نود با موفقیت نصب و فعال شد."); goList("nodes"); return; }
            if (j.status === "error") { err.textContent = j.error || "نصب ناموفق بود."; btn.disabled = false; return; }
          }
          err.textContent = "نصب طولانی شد؛ بعداً وضعیت نودها را بررسی کن."; btn.disabled = false;
        } catch (e2) { err.textContent = e2.message; btn.disabled = false; }
      };
      return;
    }

    if (v.mode === "add-account") {
      const okNodes = nodes.filter((n) => n.status === "active");
      body.innerHTML = `<div class="card">
        <div class="eyebrow" style="margin-top:0">➕ ساخت حساب SSH</div>
        <label class="field-label">نود</label>
        <select class="input" id="sa-node" style="margin-bottom:10px">${okNodes.map((n) => `<option value="${Number(n.id)}">${escHtml(n.name)}</option>`).join("") || '<option value="">نود فعالی وجود ندارد</option>'}</select>
        <label class="field-label">شناسه تلگرام کاربر</label>
        <input class="input" id="sa-user" type="number" style="${SSH_LTR}" />
        <label class="field-label">نام کاربری SSH</label>
        <input class="input" id="sa-username" type="text" maxlength="32" placeholder="user123" style="${SSH_LTR}" />
        <label class="field-label">استخر مشترک (اختیاری)</label>
        <select class="input" id="sa-pool" style="margin-bottom:10px"><option value="">بدون استخر (حجم مستقل)</option>${activePools.map((p) => `<option value="${Number(p.id)}" data-user="${Number(p.user_id)}">#${Number(p.id)} · کاربر ${Number(p.user_id)} · ${escHtml(p.label || "")}</option>`).join("")}</select>
        <label class="field-label">سقف حجم مستقل (GB) — 0 یعنی نامحدود (بدون استخر)</label>
        <input class="input" id="sa-limit" type="number" min="0" step="0.1" value="0" style="${SSH_LTR}" />
        <label class="field-label">مدت (روز)</label>
        <input class="input" id="sa-days" type="number" min="0" value="30" style="${SSH_LTR}" />
        <div class="field-error" id="sa-error"></div>
        <div style="display:flex;gap:8px;margin-top:8px">
          <button class="btn" id="sa-save">✅ ساخت حساب</button>
          <button class="btn outline" id="sa-cancel">انصراف</button>
        </div></div>`;
      document.getElementById("sa-cancel").onclick = () => goList("accounts");
      document.getElementById("sa-save").onclick = async (e) => {
        const btn = e.currentTarget, err = document.getElementById("sa-error");
        err.textContent = ""; btn.disabled = true;
        const poolVal = document.getElementById("sa-pool").value;
        try {
          const r = await api("/api/admin/ssh/accounts", { method: "POST", body: JSON.stringify({
            node_id: Number(document.getElementById("sa-node").value), user_id: Number(document.getElementById("sa-user").value),
            username: document.getElementById("sa-username").value.trim(), limit_gb: Number(document.getElementById("sa-limit").value) || 0,
            days: Number(document.getElementById("sa-days").value) || 0, quota_pool_id: poolVal ? Number(poolVal) : null }) });
          adminSshView = { tab: "accounts", mode: "created", created: r };
          rerender();
        } catch (e2) { err.textContent = e2.message; btn.disabled = false; }
      };
      return;
    }

    if (v.mode === "created") {
      const r = v.created || {};
      body.innerHTML = `<div class="card">
        <div class="eyebrow" style="margin-top:0">✅ حساب SSH ساخته شد</div>
        <p>نام کاربری: <b>${escHtml(r.username)}</b></p>
        <p>سرور: <code>${escHtml(r.host)}:${Number(r.port)}</code></p>
        <p class="hint-text">در اپ کلاینت، مقدار <b>UDPGW port = 7300</b> را تنظیم کنید.</p>
        <p>رمز (فقط همین بار نمایش داده می‌شود):</p>
        <input class="input" id="sc-pass" readonly value="${escHtml(r.password || "")}" style="${SSH_LTR}" />
        ${r.ssh_uri ? `<p>لینک اتصال:</p><input class="input" id="sc-uri" readonly value="${escHtml(r.ssh_uri)}" style="${SSH_LTR}" />` : ""}
        ${r.warning ? `<p class="hint-text">⚠️ ${escHtml(r.warning)}</p>` : ""}
        <div style="display:flex;gap:8px;margin-top:8px">
          <button class="btn" id="sc-copy-pass">کپی رمز</button>
          ${r.ssh_uri ? '<button class="btn" id="sc-copy-uri">کپی لینک</button>' : ""}
          <button class="btn outline" id="sc-done">بستن</button>
        </div></div>`;
      const copy = async (text) => { try { await navigator.clipboard.writeText(text); notify("کپی شد."); } catch (_) { notify("دستی کپی کن."); } };
      document.getElementById("sc-copy-pass").onclick = () => copy(r.password || "");
      if (r.ssh_uri) document.getElementById("sc-copy-uri").onclick = () => copy(r.ssh_uri);
      document.getElementById("sc-done").onclick = () => goList("accounts");
      return;
    }

    if (v.mode === "add-pool") {
      body.innerHTML = `<div class="card">
        <div class="eyebrow" style="margin-top:0">➕ ساخت استخر سهمیه مشترک</div>
        <label class="field-label">شناسه تلگرام صاحب استخر</label>
        <input class="input" id="sp-user" type="number" style="${SSH_LTR}" />
        <label class="field-label">سقف کل (GB) — 0 یعنی نامحدود</label>
        <input class="input" id="sp-limit" type="number" min="0" step="0.1" value="50" style="${SSH_LTR}" />
        <label class="field-label">مدت اعتبار (روز) — 0 یعنی بدون انقضا</label>
        <input class="input" id="sp-days" type="number" min="0" value="30" style="${SSH_LTR}" />
        <label class="field-label">عنوان</label>
        <input class="input" id="sp-label" type="text" value="سهمیه مشترک VPN + SSH" maxlength="100" style="margin-bottom:10px" />
        <div class="field-error" id="sp-error"></div>
        <div style="display:flex;gap:8px;margin-top:8px">
          <button class="btn" id="sp-save">✅ ساخت استخر</button>
          <button class="btn outline" id="sp-cancel">انصراف</button>
        </div></div>`;
      document.getElementById("sp-cancel").onclick = () => goList("pools");
      document.getElementById("sp-save").onclick = async (e) => {
        const btn = e.currentTarget, err = document.getElementById("sp-error");
        err.textContent = ""; btn.disabled = true;
        const days = Number(document.getElementById("sp-days").value) || 0;
        const expires_at = days ? new Date(Date.now() + days * 86400000).toISOString() : null;
        try {
          const r = await api("/api/admin/ssh/pools", { method: "POST", body: JSON.stringify({
            user_id: Number(document.getElementById("sp-user").value), limit_gb: Number(document.getElementById("sp-limit").value) || 0,
            expires_at, label: document.getElementById("sp-label").value.trim() }) });
          notify(`استخر #${r.pool_id} ساخته شد.`); goList("pools");
        } catch (e2) { err.textContent = e2.message; btn.disabled = false; }
      };
      return;
    }

    if (v.mode === "attach") {
      body.innerHTML = `<div class="card">
        <div class="eyebrow" style="margin-top:0">🔗 اتصال کانفیگ VPN به استخر</div>
        <label class="field-label">استخر</label>
        <select class="input" id="at-pool" style="margin-bottom:10px">${activePools.map((p) => `<option value="${Number(p.id)}">#${Number(p.id)} · کاربر ${Number(p.user_id)} · ${escHtml(p.label || "")}</option>`).join("") || '<option value="">استخر فعالی وجود ندارد</option>'}</select>
        <label class="field-label">شناسه کانفیگ VPN</label>
        <input class="input" id="at-config" type="number" min="1" style="${SSH_LTR}" />
        <div class="field-error" id="at-error"></div>
        <div style="display:flex;gap:8px;margin-top:8px">
          <button class="btn" id="at-save">🔗 اتصال</button>
          <button class="btn outline" id="at-cancel">انصراف</button>
        </div></div>`;
      document.getElementById("at-cancel").onclick = () => goList("pools");
      document.getElementById("at-save").onclick = async (e) => {
        const btn = e.currentTarget, err = document.getElementById("at-error");
        err.textContent = ""; btn.disabled = true;
        try {
          await api(`/api/admin/ssh/pools/${Number(document.getElementById("at-pool").value)}/attach-vpn`, { method: "POST", body: JSON.stringify({ custom_config_id: Number(document.getElementById("at-config").value) }) });
          notify("کانفیگ VPN به استخر متصل شد."); goList("pools");
        } catch (e2) { err.textContent = e2.message; btn.disabled = false; }
      };
      return;
    }

    if (v.mode === "hosts") {
      const node = nodes.find((n) => Number(n.id) === Number(v.nodeId));
      if (!node) { goList("nodes"); return; }
      const protos = node.protocols || ["ssh"];
      const PL = { ssh: "SSH", openvpn: "OpenVPN", wireguard: "WireGuard" };
      let hosts = (node.hosts || []).map((h) => ({ ...h }));
      const readRows = () => Array.from(body.querySelectorAll("[data-hrow]")).map((row, i) => {
        const g = (k) => row.querySelector(`[data-h="${k}"]`);
        const protocol = g("protocol").value, portRaw = g("port").value.trim();
        return { id: (hosts[i] && hosts[i].id) || null, protocol, remark: g("remark").value.trim(), address: g("address").value.trim(),
          port: protocol === "ssh" || !portRaw ? null : Number(portRaw), enabled: g("enabled").checked };
      });
      const sync = () => { readRows().forEach((r, i) => { hosts[i] = r; }); };
      const draw = () => {
        body.innerHTML = `<div class="card">
          <div class="eyebrow" style="margin-top:0">🌐 هاست‌های نود «${escHtml(node.name)}»</div>
          <p class="hint-text">آدرس واقعی نود تغییر نمی‌کند؛ هاست فقط آدرس نمایش‌داده‌شده در لینک/فایل کاربر را عوض می‌کند (مثلاً سرور تانل) و روی حساب‌های قدیمی هم اعمال می‌شود. بدون هاست فعال، آدرس خود نود استفاده می‌شود.</p>
          ${hosts.map((h, i) => `<div class="card" style="margin-bottom:8px" data-hrow="${i}">
            <label class="field-label">پروتکل</label>
            <select class="input" data-h="protocol" style="margin-bottom:10px">${protos.map((p) => `<option value="${p}"${p === h.protocol ? " selected" : ""}>${PL[p] || p}</option>`).join("")}</select>
            <label class="field-label">عنوان (اختیاری)</label>
            <input class="input" data-h="remark" maxlength="60" value="${escHtml(h.remark || "")}" style="margin-bottom:10px" />
            <label class="field-label">آدرس (دامنه یا IP)</label>
            <input class="input" data-h="address" value="${escHtml(h.address || "")}" placeholder="tunnel.example.com" style="${SSH_LTR}" />
            <label class="field-label">پورت (خالی = پورت خود نود)</label>
            <input class="input" data-h="port" type="number" value="${h.port ? Number(h.port) : ""}" ${h.protocol === "ssh" ? 'disabled placeholder="هر حساب پورت اختصاصی دارد"' : ""} style="${SSH_LTR}" />
            <label style="display:flex;gap:8px;align-items:center;margin-bottom:8px"><input type="checkbox" data-h="enabled" ${h.enabled !== false ? "checked" : ""} /> فعال</label>
            <button class="btn outline" data-hdel="${i}">🗑 حذف هاست</button></div>`).join("") || '<div class="hint-text">هاستی تعریف نشده؛ آدرس خود نود استفاده می‌شود.</div>'}
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px">
            <button class="btn outline" id="h-add">➕ هاست جدید</button>
            <button class="btn" id="h-save">💾 ذخیره هاست‌ها</button>
            <button class="btn outline" id="h-back">بازگشت</button>
          </div></div>
          ${protos.includes("ssh") ? `<div class="card" style="margin-top:8px">
            <div class="eyebrow" style="margin-top:0">بازه‌ی پورت حساب‌های SSH</div>
            <p class="hint-text">هر حساب SSH یک پورت اختصاصی روی نود می‌گیرد. حساب‌های جدید از این بازه پورت می‌گیرند؛ برای پورت ثابت شروع و پایان را یکی بگذارید (فقط یک حساب جا می‌شود). Agent نود باید نسخه‌ی جدید باشد.</p>
            <label class="field-label">از پورت</label>
            <input class="input" id="r-min" type="number" value="${Number(node.ssh_port_min)}" style="${SSH_LTR}" />
            <label class="field-label">تا پورت</label>
            <input class="input" id="r-max" type="number" value="${Number(node.ssh_port_max)}" style="${SSH_LTR}" />
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <button class="btn" id="r-save">💾 ذخیره بازه</button>
              <button class="btn outline" id="r-reset">پیش‌فرض (20000-39999)</button>
            </div></div>` : ""}`;
        body.querySelectorAll("[data-hdel]").forEach((b) => (b.onclick = () => { sync(); hosts.splice(Number(b.dataset.hdel), 1); draw(); }));
        body.querySelectorAll('[data-h="protocol"]').forEach((s) => (s.onchange = () => { sync(); draw(); }));
        document.getElementById("h-add").onclick = () => { sync(); hosts.push({ id: null, protocol: protos[0], remark: "", address: "", port: null, enabled: true }); draw(); };
        document.getElementById("h-back").onclick = () => goList("nodes");
        document.getElementById("h-save").onclick = async (e) => {
          const btn = e.currentTarget; btn.disabled = true;
          try { await api(`/api/admin/ssh/nodes/${Number(node.id)}/hosts`, { method: "PUT", body: JSON.stringify({ hosts: readRows() }) }); notify("هاست‌ها ذخیره شد."); goList("nodes"); }
          catch (e2) { notify(e2.message); btn.disabled = false; }
        };
        const saveRange = async (btn, min, max) => {
          btn.disabled = true;
          try { const r = await api(`/api/admin/ssh/nodes/${Number(node.id)}/ssh-port-range`, { method: "PUT", body: JSON.stringify({ port_min: min, port_max: max }) });
            notify(`بازه‌ی پورت ذخیره شد (${r.ssh_port_min}-${r.ssh_port_max}، ظرفیت ${r.capacity} حساب).`); goList("nodes"); }
          catch (e2) { notify(e2.message); btn.disabled = false; }
        };
        const rs = document.getElementById("r-save");
        if (rs) {
          rs.onclick = (e) => saveRange(e.currentTarget, Number(document.getElementById("r-min").value), Number(document.getElementById("r-max").value));
          document.getElementById("r-reset").onclick = (e) => saveRange(e.currentTarget, null, null);
        }
      };
      draw();
      return;
    }

    // ---------- لیست‌ها ----------
    const tabs = [["nodes", "نودها", nodes.length], ["accounts", "حساب‌ها", accounts.length], ["pools", "استخرها", pools.length]];
    let listHtml = "";
    if (v.tab === "nodes") {
      listHtml = `<div style="margin-bottom:10px"><button class="btn" id="ssh-add-node">➕ افزودن نود (نصب خودکار)</button></div>` +
        (nodes.map((n) => `<div class="card" style="margin-bottom:8px">
          <div><b>${sshIcon(n.status)} ${escHtml(n.name)}</b></div>
          <div class="hint-text" style="direction:ltr;text-align:left">${escHtml(n.host)}:${Number(n.port)}</div>
          ${(n.hosts || []).filter((h) => h.enabled !== false).map((h) => `<div class="hint-text" style="direction:ltr;text-align:left">↪ ${escHtml(h.protocol)}: ${escHtml(h.address)}${h.port ? ":" + Number(h.port) : ""}</div>`).join("")}
          ${n.ssh_port_custom ? `<div class="hint-text" style="direction:ltr;text-align:left">SSH ports: ${Number(n.ssh_port_min)}-${Number(n.ssh_port_max)}</div>` : ""}
          <div class="hint-text">وضعیت: ${escHtml(sshStatus(n.status))}${n.last_error ? " · " + escHtml(n.last_error) : ""}</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">
            <button class="btn outline" data-ssh-test="${Number(n.id)}">🔌 تست</button>
            <button class="btn outline" data-ssh-hosts="${Number(n.id)}">🌐 هاست‌ها</button>
            <button class="btn outline" data-ssh-rename="${Number(n.id)}" data-name="${escHtml(n.name)}">✏️ نام</button>
            <button class="btn outline" data-ssh-del-node="${Number(n.id)}">🗑 حذف</button>
          </div></div>`).join("") || '<div class="hint-text">هنوز نودی ثبت نشده است.</div>');
    } else if (v.tab === "accounts") {
      listHtml = `<div style="margin-bottom:10px"><button class="btn" id="ssh-add-account">➕ ساخت حساب</button></div>` +
        (accounts.map((a) => `<div class="card" style="margin-bottom:8px">
          <div><b>${sshIcon(a.status)} ${escHtml(a.username)}</b> · ${escHtml(sshStatus(a.status))}</div>
          <div class="hint-text" style="direction:ltr;text-align:left">${escHtml(a.host)}:${Number(a.port)}</div>
          <div class="hint-text">کاربر ${Number(a.user_id)} · نود #${Number(a.node_id)} · استخر ${a.quota_pool_id ? "#" + Number(a.quota_pool_id) : "ندارد"}</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">
            <button class="btn outline" data-ssh-acc="enable" data-id="${escHtml(a.account_id)}">✅ فعال</button>
            <button class="btn outline" data-ssh-acc="disable" data-id="${escHtml(a.account_id)}">⏸ غیرفعال</button>
            <button class="btn outline" data-ssh-acc="delete" data-id="${escHtml(a.account_id)}">🗑 حذف</button>
          </div></div>`).join("") || '<div class="hint-text">هنوز حساب SSH ثبت نشده است.</div>');
    } else {
      listHtml = `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px">
          <button class="btn" id="ssh-add-pool">➕ ساخت استخر</button>
          <button class="btn outline" id="ssh-attach">🔗 اتصال VPN</button>
          <button class="btn outline" id="ssh-reconcile">🔄 پایش سهمیه</button></div>` +
        (pools.map((p) => { const u = p.usage || {}; return `<div class="card" style="margin-bottom:8px">
          <div><b>#${Number(p.id)} · ${escHtml(p.label || "")}</b></div>
          <div class="hint-text">کاربر ${Number(p.user_id)} · ${sshBytes(u.used_bytes)} از ${Number(p.limit_bytes || 0) ? sshBytes(p.limit_bytes) : "نامحدود"}</div>
          <div class="hint-text">وضعیت: ${escHtml(sshStatus(p.status))} · اعضا: ${(p.members || []).length}</div></div>`; }).join("") || '<div class="hint-text">استخر سهمیه‌ای وجود ندارد.</div>');
    }
    body.innerHTML = `<div class="segmented" style="margin-bottom:12px">${tabs.map(([k, l, c]) => `<button class="seg-btn ${v.tab === k ? "active" : ""}" data-ssh-tab="${k}">${l} (${c})</button>`).join("")}</div>${listHtml}`;

    body.querySelectorAll("[data-ssh-tab]").forEach((b) => (b.onclick = () => goList(b.dataset.sshTab)));
    const on = (id, fn) => { const el = document.getElementById(id); if (el) el.onclick = fn; };
    on("ssh-add-node", () => { adminSshView = { tab: "nodes", mode: "add-node" }; rerender(); });
    on("ssh-add-account", () => { adminSshView = { tab: "accounts", mode: "add-account" }; rerender(); });
    on("ssh-add-pool", () => { adminSshView = { tab: "pools", mode: "add-pool" }; rerender(); });
    on("ssh-attach", () => { adminSshView = { tab: "pools", mode: "attach" }; rerender(); });
    on("ssh-reconcile", async (e) => {
      e.currentTarget.disabled = true;
      try {
        const r = await api("/api/admin/ssh/reconcile", { method: "POST" });
        const res = r.results || [];
        const failed = res.filter((x) => !x.enforcement_complete).length, stale = res.filter((x) => x.state === "stale").length;
        notify(failed ? `پایش انجام شد؛ ${failed} استخر نیازمند بررسی است.` : (stale ? `${stale} استخر به‌علت گزارش مصرف قدیمی در حالت امن ماند.` : "پایش سهمیه انجام شد."));
        rerender();
      } catch (e2) { notify(e2.message); e.currentTarget.disabled = false; }
    });
    body.querySelectorAll("[data-ssh-test]").forEach((b) => (b.onclick = async () => {
      b.disabled = true;
      try { const r = await api(`/api/admin/ssh/nodes/${b.dataset.sshTest}/test`, { method: "POST" }); notify(r.ok ? "اتصال Agent موفق بود." : "پاسخ Agent معتبر نیست."); rerender(); }
      catch (e) { notify(e.message); rerender(); }
    }));
    body.querySelectorAll("[data-ssh-hosts]").forEach((b) => (b.onclick = () => { adminSshView = { tab: "nodes", mode: "hosts", nodeId: Number(b.dataset.sshHosts) }; rerender(); }));
    body.querySelectorAll("[data-ssh-rename]").forEach((b) => (b.onclick = async () => {
      const name = (prompt("نام جدید نود (روی کانفیگ SSH کاربر دیده می‌شود):", b.dataset.name || "") || "").trim();
      if (!name || name === b.dataset.name) return;
      try { await api(`/api/admin/ssh/nodes/${b.dataset.sshRename}/rename`, { method: "POST", body: JSON.stringify({ name }) }); rerender(); }
      catch (e) { notify(e.message); }
    }));
    body.querySelectorAll("[data-ssh-del-node]").forEach((b) => (b.onclick = async () => {
      if (!confirm("این نود حذف شود؟")) return;
      try { await api(`/api/admin/ssh/nodes/${b.dataset.sshDelNode}`, { method: "DELETE" }); rerender(); }
      catch (e) {
        if (!/حساب SSH فعال/.test(e.message || "")) { notify(e.message); return; }
        if (!confirm(e.message + "\n\nاگر سرور این نود حذف شده یا از دسترس خارج است، می‌توانید نود و همه‌ی حساب‌هایش را فقط از پنل پاک کنید (روی سرور هیچ تغییری داده نمی‌شود). ادامه می‌دهید؟")) return;
        try { await api(`/api/admin/ssh/nodes/${b.dataset.sshDelNode}?force=true`, { method: "DELETE" }); rerender(); }
        catch (e2) { notify(e2.message); }
      }
    }));
    body.querySelectorAll("[data-ssh-acc]").forEach((b) => (b.onclick = async () => {
      const action = b.dataset.sshAcc;
      if (action === "delete" && !confirm("حساب SSH حذف شود؟")) return;
      b.disabled = true;
      try { await api(`/api/admin/ssh/accounts/${encodeURIComponent(b.dataset.id)}/action`, { method: "POST", body: JSON.stringify({ action }) }); rerender(); }
      catch (e) {
        if (action === "delete" && e.status === 502 && confirm(e.message + "\n\nحذف اجباری فقط از پنل انجام شود؟")) {
          try { await api(`/api/admin/ssh/accounts/${encodeURIComponent(b.dataset.id)}/action`, { method: "POST", body: JSON.stringify({ action, force: true }) }); rerender(); return; }
          catch (e2) { notify(e2.message); }
        } else { notify(e.message); }
        b.disabled = false;
      }
    }));
  } catch (e) {
    body.innerHTML = errorState(escHtml(e.message || "خطا در بارگذاری SSH"));
  }
}

async function renderAdminPanelsSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    if (adminPanelsView.level === "add-server") {
      body.innerHTML = `
        <div class="card">
          <div class="eyebrow" style="margin-top:0">➕ افزودن سرور پنل</div>
          <label class="field-label">نام دلخواه سرور</label>
          <input class="input" id="ps-name" type="text" placeholder="مثلاً: سرور آلمان" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:10px" />
          <label class="field-label">نوع پنل</label>
          <select class="input" id="ps-type" style="margin-bottom:10px">
            <option value="pasarguard">PasarGuard</option>
            <option value="3xui">3X-UI</option>
            <option value="marzban">Marzban</option>
            <option value="marzneshin">Marzneshin</option>
            <option value="hiddify">Hiddify</option>
            <option value="alireza">Alireza X-UI</option>
            <option value="rebecca">Rebecca</option>
            <option value="sui">S-UI</option>
            <option value="wgdashboard">WGDashboard</option>
            <option value="mikrotik">MikroTik</option>
            <option value="ibsng">IBSng</option>
            <option value="wui">W-UI</option>
            <option value="doctordns">Doctor DNS</option>
          </select>
          <label class="field-label">آدرس API (مثلاً https://panel.example.com)</label>
          <input class="input" id="ps-url" type="text" placeholder="https://..." style="direction:ltr;text-align:left;margin-bottom:10px" />
          <div id="ps-username-wrap">
            <label class="field-label">نام کاربری ادمین پنل</label>
            <input class="input" id="ps-username" type="text" style="direction:ltr;text-align:left;margin-bottom:10px" />
          </div>
          <label class="field-label" id="ps-password-label">رمز عبور ادمین پنل</label>
          <input class="input" id="ps-password" type="password" style="direction:ltr;text-align:left;margin-bottom:10px" />
          <p class="hint-text" id="ps-later-hint" style="margin-top:0">ℹ️ در اتصال فقط آدرس و اطلاعات ورود پنل را می‌گیریم. انتخاب گروه/اینباند اینجا نیست؛ موقع ساخت هر محصول مشخص می‌کنی آن محصول روی کدام گروه/اینباندِ این پنل ساخته شود (لیست از خود پنل خوانده می‌شود).</p>
          <div id="ps-template-wrap">
            <label class="field-label" id="ps-template-label">نام کاربری نمونه (که از قبل روی پنل موجود است)</label>
            <p class="hint-text" id="ps-template-hint" style="margin-top:0">این پنل لیست زنده‌ی گروه/سرویس ندارد؛ برای همین فقط در همین یک مورد یک نمونه لازم است. گروه/سرویس نهایی هر محصول بعداً موقع ساخت محصول انتخاب می‌شود.</p>
            <input class="input" id="ps-template" type="text" style="direction:ltr;text-align:left;margin-bottom:4px" />
          </div>
          <p class="hint-text" id="ps-xui-hint" style="display:none;margin-top:0">بعد از اتصال فقط آدرس عمومی Subscription را می‌پرسیم. inbound اینجا انتخاب نمی‌شود؛ موقع ساخت محصول انتخاب می‌کنی.</p>
          <p class="hint-text" id="ps-hiddify-hint" style="display:none;margin-top:0">هیدیفای یوزر/پس ندارد: در «نام کاربری» هر چیزی بنویس، و در «رمز عبور» همان Hiddify-API-Key (UUID ادمین) را بگذار. بعد از اتصال، آدرس عمومی Subscription را می‌پرسیم.</p>
          <div class="field-error" id="ps-error"></div>
          <div style="display:flex;gap:8px;margin-top:8px">
            <button class="btn" id="ps-save">💾 افزودن سرور</button>
            <button class="btn outline" id="ps-cancel">انصراف</button>
          </div>
        </div>
      `;
      const psType = document.getElementById("ps-type");
      const DEFAULT_TEMPLATE_LABEL = document.getElementById("ps-template-label").textContent;
      const DEFAULT_TEMPLATE_HINT = document.getElementById("ps-template-hint").textContent;
      const DEFAULT_LATER_HINT = document.getElementById("ps-later-hint").textContent;
      const syncPsType = () => {
        const needsTemplate = !PANEL_NO_TEMPLATE_TYPES.includes(psType.value);
        document.getElementById("ps-template-wrap").style.display = needsTemplate ? "block" : "none";
        document.getElementById("ps-template-label").textContent = PANEL_TEMPLATE_LABELS[psType.value] || DEFAULT_TEMPLATE_LABEL;
        document.getElementById("ps-template-hint").textContent = PANEL_TEMPLATE_HINTS[psType.value] || DEFAULT_TEMPLATE_HINT;
        document.getElementById("ps-username-wrap").style.display = PANEL_TOKEN_ONLY_TYPES[psType.value] ? "none" : "block";
        document.getElementById("ps-password-label").textContent = PANEL_SECRET_LABELS[psType.value] || "رمز عبور ادمین پنل";
        document.getElementById("ps-xui-hint").style.display = PANEL_INBOUND_TYPES.includes(psType.value) ? "block" : "none";
        document.getElementById("ps-later-hint").textContent = PANEL_LATER_HINT_OVERRIDES[psType.value] || DEFAULT_LATER_HINT;
        document.getElementById("ps-later-hint").style.display = needsTemplate ? "none" : "block";
        document.getElementById("ps-hiddify-hint").style.display = psType.value === "hiddify" ? "block" : "none";
      };
      psType.onchange = syncPsType;
      syncPsType();
      document.getElementById("ps-cancel").onclick = () => { adminPanelsView = { level: "servers" }; renderAdminPanelsSection(); };
      document.getElementById("ps-save").onclick = async () => {
        const errBox = document.getElementById("ps-error");
        errBox.textContent = "";
        const panelType = psType.value;
        const payload = {
          name: document.getElementById("ps-name").value.trim(),
          panel_type: panelType,
          api_url: document.getElementById("ps-url").value.trim(),
          api_username: PANEL_TOKEN_ONLY_TYPES[panelType] || document.getElementById("ps-username").value.trim(),
          api_password: document.getElementById("ps-password").value,
          template_username: document.getElementById("ps-template").value.trim(),
        };
        if (panelType === "pasarguard" && !payload.api_username && payload.api_password.trim().startsWith("pg_key_")) payload.api_username = "apikey";
        if (!payload.name || !payload.api_url || !payload.api_username || !payload.api_password) {
          errBox.textContent = "نام، آدرس، یوزرنیم و پسورد الزامی هستند."; return;
        }
        if (!PANEL_NO_TEMPLATE_TYPES.includes(panelType) && !payload.template_username) {
          errBox.textContent = PANEL_TEMPLATE_LABELS[panelType] ? "مقدار قالب الزامی است." : "نام کاربری نمونه الزامی است."; return;
        }
        try {
          document.getElementById("ps-save").textContent = "⏳ در حال اتصال...";
          document.getElementById("ps-save").disabled = true;
          const res = await api("/api/admin/panel-servers", { method: "POST", body: JSON.stringify(payload) });
          tg.HapticFeedback.notificationOccurred("success");
          if (PANEL_INBOUND_TYPES.includes(panelType) || panelType === "hiddify") {
            // فقط آدرس Subscription؛ بدون انتخاب inbound
            adminPanelsView = { level: "suburl-config", serverId: res.id, name: payload.name };
          } else {
            notify("سرور با موفقیت متصل شد. گروه/اینباند را موقع ساخت محصول انتخاب کن." + (res.warning ? "\n" + res.warning : ""));
            adminPanelsView = { level: "servers" };
          }
          renderAdminPanelsSection();
        } catch (e) {
          errBox.textContent = e.message;
          document.getElementById("ps-save").textContent = "💾 افزودن سرور";
          document.getElementById("ps-save").disabled = false;
        }
      };
      return;
    }

    if (adminPanelsView.level === "xui-config") {
      const inbounds = adminPanelsView.inbounds || [];
      const preselected = new Set(adminPanelsView.selectedIds || []);
      body.innerHTML = `
        <div class="card">
          <div class="eyebrow" style="margin-top:0">⚙️ Inbound پیش‌فرض (اختیاری) برای «${adminPanelsView.name || ""}»</div>
          <p class="hint-text" style="margin-top:0">این تنظیم اختیاری است و فقط برای مهاجرت کاربران/محصولات قدیمی بدون مقصد استفاده می‌شود. مقصد هر محصول جدید موقع ساخت محصول انتخاب می‌شود.</p>
          <label class="field-label">inbound(های) پیش‌فرض سرور</label>
          <div id="ps-xui-inbound-list" style="display:flex;flex-direction:column;gap:6px;margin-bottom:10px">
            ${inbounds.map((ib) => `
              <label style="display:flex;align-items:center;gap:8px;background:var(--glass-bg);border:1px solid var(--glass-brd);border-radius:8px;padding:8px 10px;cursor:pointer">
                <input type="checkbox" class="ps-xui-inbound-cb" value="${ib.id}" ${preselected.has(ib.id) ? "checked" : ""} />
                <span>#${ib.id} - ${ib.remark || "بدون‌نام"} (${ib.protocol}:${ib.port})</span>
              </label>
            `).join("")}
          </div>
          <label class="field-label">آدرس پایه‌ی Subscription پنل</label>
          <p class="hint-text" style="margin-top:0">همان چیزی که پنل موقع ساخت کاربر دستی نشانت می‌دهد، مثلاً https://domain:2096/sub یا https://domain/sub - بدون / انتهایی.</p>
          <input class="input" id="ps-xui-suburl" type="text" placeholder="https://..." style="direction:ltr;text-align:left;margin-bottom:4px" value="${adminPanelsView.subBaseUrl || ""}" />
          <div class="field-error" id="ps-xui-error"></div>
          <div style="display:flex;gap:8px;margin-top:8px">
            <button class="btn" id="ps-xui-save">💾 ذخیره</button>
            <button class="btn outline" id="ps-xui-cancel">بعداً</button>
          </div>
        </div>
      `;
      if (inbounds.length === 0) {
        document.getElementById("ps-xui-error").textContent = "این پنل هیچ inbound ای ندارد.";
      }
      document.getElementById("ps-xui-cancel").onclick = () => { adminPanelsView = { level: "servers" }; renderAdminPanelsSection(); };
      document.getElementById("ps-xui-save").onclick = async () => {
        const errBox = document.getElementById("ps-xui-error");
        errBox.textContent = "";
        const inbound_ids = Array.from(document.querySelectorAll(".ps-xui-inbound-cb:checked")).map((cb) => parseInt(cb.value, 10));
        const sub_base_url = document.getElementById("ps-xui-suburl").value.trim();
        if (!sub_base_url) {
          errBox.textContent = "آدرس Subscription الزامی است."; return;
        }
        try {
          document.getElementById("ps-xui-save").disabled = true;
          await api(`/api/admin/panel-servers/${adminPanelsView.serverId}/xui-config`, {
            method: "POST", body: JSON.stringify({ inbound_ids, sub_base_url }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          notify("سرور 3X-UI با موفقیت تنظیم شد.");
          adminPanelsView = { level: "servers" };
          renderAdminPanelsSection();
        } catch (e) {
          errBox.textContent = e.message;
          document.getElementById("ps-xui-save").disabled = false;
        }
      };
      return;
    }

    if (adminPanelsView.level === "suburl-config") {
      body.innerHTML = `
        <div class="card">
          <div class="eyebrow" style="margin-top:0">⚙️ تنظیم آدرس Subscription برای «${adminPanelsView.name || ""}»</div>
          <label class="field-label">آدرس عمومی Subscription پنل</label>
          <p class="hint-text" style="margin-top:0">چون معمولاً با آدرس API ادمین فرق دارد؛ همان دامنه/مسیری که پنل برای لینک اشتراک کاربر نشان می‌دهد - بدون / انتهایی.</p>
          <input class="input" id="ps-suburl" type="text" placeholder="https://..." style="direction:ltr;text-align:left;margin-bottom:4px" value="${adminPanelsView.subBaseUrl || ""}" />
          <div class="field-error" id="ps-suburl-error"></div>
          <div style="display:flex;gap:8px;margin-top:8px">
            <button class="btn" id="ps-suburl-save">💾 ذخیره</button>
            <button class="btn outline" id="ps-suburl-cancel">بعداً</button>
          </div>
        </div>
      `;
      document.getElementById("ps-suburl-cancel").onclick = () => { adminPanelsView = { level: "servers" }; renderAdminPanelsSection(); };
      document.getElementById("ps-suburl-save").onclick = async () => {
        const errBox = document.getElementById("ps-suburl-error");
        errBox.textContent = "";
        const sub_base_url = document.getElementById("ps-suburl").value.trim();
        if (!sub_base_url) {
          errBox.textContent = "این فیلد الزامی است."; return;
        }
        try {
          document.getElementById("ps-suburl-save").disabled = true;
          await api(`/api/admin/panel-servers/${adminPanelsView.serverId}/xui-config`, {
            method: "POST", body: JSON.stringify({ sub_base_url }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          notify("سرور با موفقیت تنظیم شد.");
          adminPanelsView = { level: "servers" };
          renderAdminPanelsSection();
        } catch (e) {
          errBox.textContent = e.message;
          document.getElementById("ps-suburl-save").disabled = false;
        }
      };
      return;
    }


    if (adminPanelsView.level === "pricing") {
      const tiers = await api("/api/admin/custom-config/pricing-tiers");
      body.innerHTML = `
        <div class="card">
          <div class="eyebrow" style="margin-top:0">💰 قیمت‌گذاری بر اساس بازه‌ی حجم</div>
          <p class="hint-text">قیمت نهایی = کل حجم انتخابی کاربر × نرخ همان بازه‌ای که حجم داخلش قرار می‌گیرد (یک نرخ ثابت برای کل حجم، نه پلکانی). اگر حجم کاربر از آخرین بازه هم بیشتر شود، با نرخ آخرین بازه حساب می‌شود.</p>
          ${tiers.length === 0 ? `<p class="hint-text">هنوز بازه‌ای تعریف نشده.</p>` : ""}
          <div style="display:flex;flex-direction:column;gap:6px;margin-bottom:12px">
            ${tiers.map((t) => `
              <div style="display:flex;justify-content:space-between;align-items:center;background:var(--glass-bg);border:1px solid var(--glass-brd);border-radius:10px;padding:8px 12px">
                <span>${t.from_gb} تا ${t.to_gb ?? "∞"} گیگ ← ${Number(t.price_per_gb).toLocaleString()} تومان/گیگ</span>
                <button class="btn outline danger" data-tier="${t.id}" style="padding:4px 10px;font-size:12px">🗑</button>
              </div>
            `).join("")}
          </div>
          <button class="btn outline" id="pt-add-toggle">➕ افزودن بازه‌ی جدید</button>
          <div id="pt-add-form" style="display:none;margin-top:12px">
            <label class="field-label">از (گیگ)</label>
            <input class="input" id="pt-from" type="number" min="1" style="margin-bottom:10px" />
            <label class="field-label">تا (گیگ) - برای بی‌نهایت خالی بگذار</label>
            <input class="input" id="pt-to" type="number" min="1" style="margin-bottom:10px" />
            <label class="field-label">قیمت هر گیگ (تومان)</label>
            <input class="input" id="pt-price" type="number" min="1" style="margin-bottom:4px" />
            <div class="field-error" id="pt-error"></div>
            <button class="btn" id="pt-save" style="margin-top:8px">💾 افزودن</button>
          </div>
          <div style="margin-top:14px">
            <button class="btn outline" id="pt-back">⬅️ بازگشت</button>
          </div>
        </div>
      `;
      document.getElementById("pt-back").onclick = () => { adminPanelsView = { level: "servers" }; renderAdminPanelsSection(); };
      document.getElementById("pt-add-toggle").onclick = () => {
        document.getElementById("pt-add-form").style.display = "block";
      };
      document.querySelectorAll("[data-tier]").forEach((btn) => {
        btn.onclick = async () => {
          if (!confirm("این بازه حذف شود؟")) return;
          await api(`/api/admin/custom-config/pricing-tiers/${btn.dataset.tier}`, { method: "DELETE" });
          renderAdminPanelsSection();
        };
      });
      document.getElementById("pt-save").onclick = async () => {
        const errBox = document.getElementById("pt-error");
        errBox.textContent = "";
        const from_gb = parseInt(document.getElementById("pt-from").value, 10);
        const toRaw = document.getElementById("pt-to").value.trim();
        const to_gb = toRaw === "" ? null : parseInt(toRaw, 10);
        const price_per_gb = parseInt(document.getElementById("pt-price").value, 10);
        if (!from_gb || !price_per_gb || from_gb <= 0 || price_per_gb <= 0) {
          errBox.textContent = "مقادیر باید عدد صحیح مثبت باشند."; return;
        }
        try {
          await api("/api/admin/custom-config/pricing-tiers", {
            method: "POST", body: JSON.stringify({ from_gb, to_gb, price_per_gb }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          renderAdminPanelsSection();
        } catch (e) { errBox.textContent = e.message; }
      };
      return;
    }

    // level === "servers" (پیش‌فرض)
    const [servers, settings] = await Promise.all([
      api("/api/admin/panel-servers"),
      api("/api/admin/custom-config/settings"),
    ]);

    body.innerHTML = `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">🛠 ساخت کانفیگ شخصی</div>
        <p class="hint-text">کاربران می‌توانند با تعیین نام، حجم و پرداخت متناسب، کاربر خودشان را مستقیماً روی یکی از سرورهای زیر بسازند.</p>
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px">
          <span>وضعیت این بخش: <b>${settings.enabled ? "🟢 فعال" : "🔴 غیرفعال"}</b></span>
          <button class="btn ${settings.enabled ? "outline danger" : ""}" id="cc-toggle" style="padding:6px 14px;font-size:13px">${settings.enabled ? "غیرفعال کن" : "فعال کن"}</button>
        </div>
        <div style="display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap">
          <div>
            <label class="field-label">حداقل حجم (گیگ)</label>
            <input class="input" id="cc-min" type="number" min="1" value="${settings.min_gb}" style="width:110px" />
          </div>
          <div>
            <label class="field-label">حداکثر حجم (گیگ)</label>
            <input class="input" id="cc-max" type="number" min="1" value="${settings.max_gb}" style="width:110px" />
          </div>
          <button class="btn outline" id="cc-save-range" style="padding:8px 14px">💾 ذخیره بازه</button>
        </div>
        <div class="field-error" id="cc-error"></div>
        <p class="hint-text" style="margin-top:8px">⏳ مدت اعتبار خرید شخصی فعلاً ثابت روی ${settings.duration_days} روز است.</p>
        <hr style="border-color:var(--glass-brd);margin:14px 0" />
        <div class="eyebrow" style="margin-top:0">🧪 پلن‌های کانفیگ تست</div>
        <p class="hint-text" style="margin-top:0">هر پلن پنل/حجم/مدت/پیشوند نام کاربری خودش را دارد. هر کاربر مستقل از تعداد پلن‌ها، در کل فقط یک بار مجاز به دریافت کانفیگ تست است.</p>
        <div id="tp-list"></div>
        <button class="btn outline" id="tp-add-btn" style="margin-top:8px">➕ افزودن پلن کانفیگ تست</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🖥 سرورهای پنل متصل</div>
        ${servers.length === 0 ? `<p class="hint-text">هنوز سروری اضافه نشده.</p>` : ""}
        <div style="display:flex;flex-direction:column;gap:8px;margin-bottom:12px">
          ${servers.map((s) => `
            <div style="background:var(--glass-bg);border:1px solid var(--glass-brd);border-radius:10px;padding:10px 12px">
              <div style="display:flex;justify-content:space-between;align-items:center">
                <span>${s.is_active ? "🟢" : "🔴"} <b>${s.name}</b> <span class="hint-text" style="margin:0">(${s.panel_type})</span></span>
              </div>
              <div class="hint-text" style="margin:4px 0 4px;direction:ltr;text-align:left">${s.api_url}</div>
              <div class="hint-text" style="margin:0 0 4px">${PANEL_INBOUND_TYPES.includes(s.panel_type)
                ? (s.is_configured ? "✅ آدرس Subscription تنظیم شده — گروه/اینباند در محصول انتخاب می‌شود" : "⚠️ آدرس Subscription تنظیم نشده")
                : s.panel_type === "hiddify"
                ? (s.is_configured ? "✅ آدرس Subscription تنظیم شده" : "⚠️ آدرس Subscription تنظیم نشده")
                : PANEL_TEMPLATE_REQUIRED_TYPES.includes(s.panel_type)
                ? (s.has_template ? (PANEL_TEMPLATE_VALUE_LABELS[s.panel_type] ? `🧩 ${PANEL_TEMPLATE_VALUE_LABELS[s.panel_type]}: «${s.template_username}»` : `🧩 قالب از کاربر «${s.template_username}»`) : "⚠️ قالب تنظیم نشده")
                : "✅ متصل — گروه/اینباند در محصول انتخاب می‌شود"}</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">
                <span class="tag" style="opacity:${s.used_for_custom_config ? 1 : 0.4}">${s.used_for_custom_config ? "✅" : "◻️"} خرید شخصی</span>
                <span class="tag" style="opacity:${s.used_for_test_config ? 1 : 0.4}">${s.used_for_test_config ? "✅" : "◻️"} کانفیگ تست</span>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                <button class="btn outline" data-test="${s.id}" style="padding:4px 10px;font-size:12px">🔌 تست اتصال</button>
                ${PANEL_INBOUND_TYPES.includes(s.panel_type)
                  ? `<button class="btn outline" data-xui-inbound="${s.id}" data-xui-name="${s.name}" style="padding:4px 10px;font-size:12px">⚙️ Inbound پیش‌فرض (اختیاری)</button>`
                  : s.panel_type === "hiddify"
                  ? `<button class="btn outline" data-suburl="${s.id}" data-suburl-name="${s.name}" style="padding:4px 10px;font-size:12px">⚙️ تنظیم آدرس Sub</button>`
                  : `<button class="btn outline" data-template="${s.id}" data-ptype="${s.panel_type}" style="padding:4px 10px;font-size:12px">${PANEL_TEMPLATE_REQUIRED_TYPES.includes(s.panel_type) ? "🧩 تغییر قالب" : "🧩 قالب پیش‌فرض (اختیاری)"}</button>`}
                <button class="btn outline" data-usage-custom="${s.id}" style="padding:4px 10px;font-size:12px">${s.used_for_custom_config ? "غیرفعال (خرید)" : "فعال (خرید)"}</button>
                <button class="btn outline" data-usage-test="${s.id}" style="padding:4px 10px;font-size:12px">${s.used_for_test_config ? "غیرفعال (تست)" : "فعال (تست)"}</button>
                <button class="btn outline" data-toggle="${s.id}" style="padding:4px 10px;font-size:12px">${s.is_active ? "غیرفعال کن" : "فعال کن"}</button>
                <button class="btn outline danger" data-delete="${s.id}" style="padding:4px 10px;font-size:12px">🗑 حذف</button>
              </div>
            </div>
          `).join("")}
        </div>
        <div style="display:flex;gap:8px">
          <button class="btn" id="ps-add-btn">➕ افزودن سرور جدید</button>
          <button class="btn outline" id="pt-goto-btn">💰 قیمت‌گذاری بر اساس بازه</button>
        </div>
      </div>
    `;

    document.getElementById("cc-toggle").onclick = async () => {
      await api("/api/admin/custom-config/settings", {
        method: "POST", body: JSON.stringify({ enabled: !settings.enabled }),
      });
      renderAdminPanelsSection();
    };
    document.getElementById("cc-save-range").onclick = async () => {
      const errBox = document.getElementById("cc-error");
      errBox.textContent = "";
      const min_gb = parseInt(document.getElementById("cc-min").value, 10);
      const max_gb = parseInt(document.getElementById("cc-max").value, 10);
      if (!min_gb || !max_gb || min_gb <= 0 || max_gb <= min_gb) {
        errBox.textContent = "حداکثر باید بزرگ‌تر از حداقل باشد."; return;
      }
      try {
        await api("/api/admin/custom-config/settings", {
          method: "POST", body: JSON.stringify({ min_gb, max_gb }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("بازه‌ی حجم ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };
    document.getElementById("ps-add-btn").onclick = () => { adminPanelsView = { level: "add-server" }; renderAdminPanelsSection(); };
    document.getElementById("pt-goto-btn").onclick = () => { adminPanelsView = { level: "pricing" }; renderAdminPanelsSection(); };

    function tpVol(mb) { return mb >= 1024 ? `${(mb / 1024).toFixed(2).replace(/\.?0+$/, "")} گیگ` : `${mb} مگابایت`; }
    function tpDur(h) { return (h >= 24 && h % 24 === 0) ? `${h / 24} روز` : `${h} ساعت`; }

    async function loadTestPlans() {
      const plans = await api("/api/admin/test-config/plans");
      const box = document.getElementById("tp-list");
      if (!plans.length) {
        box.innerHTML = `<p class="hint-text">هنوز هیچ پلنی تعریف نشده.</p>`;
      } else {
        box.innerHTML = plans.map((p) => `
          <div style="background:var(--glass-bg);border:1px solid var(--glass-brd);border-radius:10px;padding:10px 12px;margin-bottom:8px">
            <div style="display:flex;justify-content:space-between;align-items:center">
              <span>${p.is_active ? "🟢" : "🔴"} <b>${p.name}</b></span>
            </div>
            <div class="hint-text" style="margin:4px 0">پیشوند: ${p.name_prefix} · پنل: ${p.panel_server_name || "—"} · ${tpVol(p.volume_mb)} / ${tpDur(p.duration_hours)}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button class="btn outline" data-tp-edit="${p.id}" style="padding:4px 10px;font-size:12px">ویرایش</button>
              <button class="btn outline" data-tp-toggle="${p.id}" style="padding:4px 10px;font-size:12px">${p.is_active ? "غیرفعال کن" : "فعال کن"}</button>
              <button class="btn outline danger" data-tp-del="${p.id}" style="padding:4px 10px;font-size:12px">🗑 حذف</button>
            </div>
          </div>
        `).join("");
        box.querySelectorAll("[data-tp-toggle]").forEach((btn) => {
          btn.onclick = async () => {
            await api(`/api/admin/test-config/plans/${btn.dataset.tpToggle}/toggle`, { method: "POST" });
            loadTestPlans();
          };
        });
        box.querySelectorAll("[data-tp-del]").forEach((btn) => {
          btn.onclick = async () => {
            if (!confirm("این پلن حذف شود؟ کانفیگ‌های تست ساخته‌شده قبلی دست‌نخورده می‌مانند.")) return;
            await api(`/api/admin/test-config/plans/${btn.dataset.tpDel}`, { method: "DELETE" });
            loadTestPlans();
          };
        });
        box.querySelectorAll("[data-tp-edit]").forEach((btn) => {
          btn.onclick = () => openTestPlanForm(plans.find((p) => p.id === Number(btn.dataset.tpEdit)));
        });
      }
    }

    function openTestPlanForm(plan) {
      if (!servers.length) { notify("اول باید حداقل یک سرور پنل اضافه کنی."); return; }
      const isEdit = !!plan;
      const serverOptions = servers.map((s) => `<option value="${s.id}" ${plan && plan.panel_server_id === s.id ? "selected" : ""}>${s.name}</option>`).join("");
      const box = document.getElementById("tp-list");
      const form = document.createElement("div");
      form.style.cssText = "background:var(--glass-bg);border:1px solid var(--glass-brd);border-radius:10px;padding:10px 12px;margin-bottom:8px";
      form.innerHTML = `
        <div class="eyebrow" style="margin-top:0">${isEdit ? "ویرایش پلن" : "افزودن پلن جدید"}</div>
        <div style="display:flex;flex-direction:column;gap:8px">
          <input class="input" id="tpf-name" placeholder="نام پلن" value="${isEdit ? plan.name : ""}" />
          <input class="input" id="tpf-prefix" placeholder="پیشوند نام کاربری" style="direction:ltr;text-align:left" value="${isEdit ? plan.name_prefix : "test"}" />
          <select class="input" id="tpf-server">${serverOptions}</select>
          <div style="display:flex;gap:8px">
            <input class="input" id="tpf-volume" type="number" placeholder="حجم (مگابایت)" value="${isEdit ? plan.volume_mb : 1024}" style="width:50%" />
            <input class="input" id="tpf-duration" type="number" placeholder="مدت (ساعت)" value="${isEdit ? plan.duration_hours : 24}" style="width:50%" />
          </div>
          <div style="display:flex;gap:8px">
            <button class="btn" id="tpf-save" style="flex:1">💾 ذخیره</button>
            <button class="btn outline" id="tpf-cancel" style="flex:1">انصراف</button>
          </div>
          <div class="field-error" id="tpf-error"></div>
        </div>
      `;
      box.prepend(form);
      form.querySelector("#tpf-cancel").onclick = () => form.remove();
      form.querySelector("#tpf-save").onclick = async () => {
        const errBox = form.querySelector("#tpf-error");
        errBox.textContent = "";
        const body = {
          name: form.querySelector("#tpf-name").value.trim(),
          name_prefix: form.querySelector("#tpf-prefix").value.trim(),
          panel_server_id: Number(form.querySelector("#tpf-server").value),
          volume_mb: parseInt(form.querySelector("#tpf-volume").value, 10) || 0,
          duration_hours: parseInt(form.querySelector("#tpf-duration").value, 10) || 0,
        };
        try {
          if (isEdit) await api(`/api/admin/test-config/plans/${plan.id}`, { method: "PUT", body: JSON.stringify(body) });
          else await api("/api/admin/test-config/plans", { method: "POST", body: JSON.stringify(body) });
          tg.HapticFeedback.notificationOccurred("success");
          loadTestPlans();
        } catch (e) { errBox.textContent = e.message; }
      };
    }

    document.getElementById("tp-add-btn").onclick = () => openTestPlanForm(null);
    loadTestPlans();

    document.querySelectorAll("[data-test]").forEach((btn) => {
      btn.onclick = async () => {
        btn.textContent = "در حال تست...";
        try {
          const res = await api(`/api/admin/panel-servers/${btn.dataset.test}/test`, { method: "POST" });
          notify(res.ok ? "✅ اتصال موفق بود." : `❌ اتصال ناموفق بود.${res.error ? " " + res.error : ""}`);
        } catch (e) { notify(e.message); }
        btn.textContent = "🔌 تست اتصال";
      };
    });
    document.querySelectorAll("[data-template]").forEach((btn) => {
      btn.onclick = async () => {
        const username = prompt((PANEL_TEMPLATE_LABELS[btn.dataset.ptype] || "نام کاربری نمونه‌ی جدید (که روی پنل موجود است)") + " را وارد کن:");
        if (!username || !username.trim()) return;
        btn.textContent = "⏳...";
        try {
          await api(`/api/admin/panel-servers/${btn.dataset.template}/template`, {
            method: "POST", body: JSON.stringify({ template_username: username.trim() }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          renderAdminPanelsSection();
        } catch (e) { notify(e.message); btn.textContent = "🧩 قالب پیش‌فرض"; }
      };
    });
    document.querySelectorAll("[data-xui-inbound]").forEach((btn) => {
      btn.onclick = async () => {
        const serverId = btn.dataset.xuiInbound;
        const server = servers.find((s) => String(s.id) === String(serverId));
        btn.textContent = "⏳...";
        try {
          const inbounds = await api(`/api/admin/panel-servers/${serverId}/xui-inbounds`);
          adminPanelsView = {
            level: "xui-config", serverId, inbounds, name: btn.dataset.xuiName,
            selectedIds: (server && server.xui_inbound_ids) || [],
            subBaseUrl: (server && server.xui_sub_base_url) || "",
          };
          renderAdminPanelsSection();
        } catch (e) { notify(e.message); btn.textContent = "⚙️ Inbound پیش‌فرض (اختیاری)"; }
      };
    });
    document.querySelectorAll("[data-suburl]").forEach((btn) => {
      btn.onclick = () => {
        adminPanelsView = { level: "suburl-config", serverId: btn.dataset.suburl, name: btn.dataset.suburlName };
        renderAdminPanelsSection();
      };
    });
    document.querySelectorAll("[data-usage-custom]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/admin/panel-servers/${btn.dataset.usageCustom}/usage/custom`, { method: "POST" });
        renderAdminPanelsSection();
      };
    });
    document.querySelectorAll("[data-usage-test]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/admin/panel-servers/${btn.dataset.usageTest}/usage/test`, { method: "POST" });
        renderAdminPanelsSection();
      };
    });
    document.querySelectorAll("[data-toggle]").forEach((btn) => {
      btn.onclick = async () => {
        await api(`/api/admin/panel-servers/${btn.dataset.toggle}/toggle`, { method: "POST" });
        renderAdminPanelsSection();
      };
    });
    document.querySelectorAll("[data-delete]").forEach((btn) => {
      btn.onclick = async () => {
        if (!confirm("این سرور حذف شود؟")) return;
        await api(`/api/admin/panel-servers/${btn.dataset.delete}`, { method: "DELETE" });
        renderAdminPanelsSection();
      };
    });
  } catch (e) {
    body.innerHTML = `<div class="card"><p class="hint-text">خطا در بارگذاری: ${e.message}</p></div>`;
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > محصولات (دسته‌بندی‌ها / محصولات / بانک کانفیگ)
// ---------------------------------------------------------------------------

async function renderAdminCatalogSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    if (adminCatalogView.level === "categories") {
      await renderAdminCategories(body);
    } else if (adminCatalogView.level === "products") {
      await renderAdminProducts(body);
    } else if (adminCatalogView.level === "edit-product") {
      await renderAdminEditProduct(body);
    } else if (adminCatalogView.level === "configs") {
      await renderAdminConfigs(body);
    }
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

let adminCatEditId = null;

function adminCatParentOptions(cats, selfId, selectedParent) {
  const blocked = new Set();
  if (selfId != null) {
    blocked.add(Number(selfId));
    let grew = true;
    while (grew) {
      grew = false;
      cats.forEach((c) => {
        if (c.parent_id != null && blocked.has(Number(c.parent_id)) && !blocked.has(Number(c.id))) {
          blocked.add(Number(c.id));
          grew = true;
        }
      });
    }
  }
  return `<option value="">— بدون والد (دسته اصلی) —</option>` + cats
    .filter((c) => !blocked.has(Number(c.id)))
    .map((c) => `<option value="${c.id}" ${selectedParent != null && Number(selectedParent) === Number(c.id) ? "selected" : ""}>${escHtml(c.name)}</option>`)
    .join("");
}

async function renderAdminCategories(body) {
  const cats = await api("/api/admin/categories");
  const editing = adminCatEditId == null ? null : cats.find((c) => Number(c.id) === Number(adminCatEditId));
  if (adminCatEditId != null && !editing) adminCatEditId = null;
  body.innerHTML = `
    ${editing ? `<div class="card" id="cat-edit-card">
      <div class="eyebrow" style="margin-top:0">✏️ ویرایش «${escHtml(editing.name)}»</div>
      <label class="field-label">نام</label>
      <input class="input" id="cat-edit-name" type="text" maxlength="60" value="${escHtml(editing.raw_name || "")}" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:8px" />
      <label class="field-label">دسته والد (برای ساخت یا انتقال زیردسته)</label>
      <select class="input" id="cat-edit-parent" style="margin-bottom:8px">${adminCatParentOptions(cats, editing.id, editing.parent_id)}</select>
      <label class="field-label">توضیحات (خالی = بدون توضیح)</label>
      <textarea class="input" id="cat-edit-desc" maxlength="2000" rows="4" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:8px">${escHtml(editing.description || "")}</textarea>
      <label class="field-label">عکس دسته (در قاب فروشگاه نمایش داده می‌شود)</label>
      <div class="cat-frame cat-frame-hero" id="cat-edit-img-frame" style="${editing.has_image ? "" : "display:none;"}max-width:320px"><img id="cat-edit-img" alt="" /></div>
      <input type="file" id="cat-edit-img-file" accept="image/jpeg,image/png,image/webp" style="display:none" />
      <div style="display:flex;gap:8px;margin-bottom:8px">
        <button class="btn small outline" id="cat-edit-img-pick" type="button">🖼 ${editing.has_image ? "تغییر عکس" : "انتخاب عکس"}</button>
        ${editing.has_image ? `<button class="btn small outline danger" id="cat-edit-img-del" type="button">🗑 حذف عکس</button>` : ""}
      </div>
      <div class="field-error" id="cat-edit-img-error"></div>
      <div class="field-error" id="cat-edit-error"></div>
      <div style="display:flex;gap:8px">
        <button class="btn" id="cat-edit-save">💾 ذخیره</button>
        <button class="btn outline" id="cat-edit-cancel">انصراف</button>
      </div>
    </div>` : ""}
    <div class="card">
      ${cats.length === 0 ? `<div class="hint-text" style="margin:0">هنوز دسته‌بندی‌ای ثبت نشده.</div>` : cats.map((c) => `
        <div class="admin-list-row">
          <div class="admin-list-row-main" data-open-cat="${c.id}" data-cat-name="${(c.name || "").replace(/"/g, "&quot;")}">
            <span>${escHtml(c.name)}</span>
            <span class="hint-text" style="margin:0;white-space:normal;word-break:break-word"><span class="cat-count">${c.product_count} محصول</span> ${c.is_active ? "" : "· غیرفعال"}${c.has_image ? " · 🖼" : ""}${c.description ? " · " + escHtml(c.description.length > 80 ? c.description.slice(0, 80) + "…" : c.description) : ""}</span>
          </div>
          <div class="admin-list-row-actions">
            <select aria-label="رنگ دسته‌بندی" title="رنگ اختصاصی دسته‌بندی" data-color-cat="${c.id}" class="input" style="width:94px;padding:4px;font-size:12px">
              <option value="default" ${!c.button_color ? "selected" : ""}>⚪ پیش‌فرض</option>
              <option value="primary" ${c.button_color === "primary" ? "selected" : ""}>🔵 آبی</option>
              <option value="success" ${c.button_color === "success" ? "selected" : ""}>🟢 سبز</option>
              <option value="danger" ${c.button_color === "danger" ? "selected" : ""}>🔴 قرمز</option>
            </select>
            <button class="btn small outline" data-edit-cat="${c.id}">✏️</button>
            <button class="btn small outline" data-toggle-cat="${c.id}">${c.is_active ? "⛔️" : "✅"}</button>
            <button class="btn small outline danger" data-del-cat="${c.id}">🗑️</button>
          </div>
        </div>
      `).join("")}
    </div>
    <div class="card">
      <div class="eyebrow" style="margin-top:0">افزودن دسته‌بندی جدید</div>
      <input class="input" id="new-cat-name" type="text" placeholder="نام دسته‌بندی" style="direction:rtl;text-align:right;font-family:var(--font-body)" />
      <select class="input" id="new-cat-parent" style="margin-top:8px">${adminCatParentOptions(cats, null, null)}</select>
      <textarea class="input" id="new-cat-description" maxlength="2000" placeholder="توضیحات دسته‌بندی (اختیاری)" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-top:8px"></textarea>
      <button class="btn" id="new-cat-save" style="margin-top:8px">➕ افزودن</button>
    </div>
  `;
  body.querySelectorAll("[data-open-cat]").forEach((el) => {
    el.onclick = () => {
      adminCatalogView = { level: "products", categoryId: Number(el.dataset.openCat), categoryName: el.dataset.catName };
      renderAdmin();
    };
  });
  body.querySelectorAll("[data-color-cat]").forEach((el) => {
    el.onchange = async () => {
      try {
        const value = el.value === "default" ? null : el.value;
        await api(`/api/admin/categories/${el.dataset.colorCat}`, { method: "PATCH", body: JSON.stringify({ button_color: value }) });
        notify("رنگ دسته‌بندی ذخیره شد.");
        renderAdmin();
      } catch (e) { notify(e.message); }
    };
  });
  body.querySelectorAll("[data-edit-cat]").forEach((el) => {
    el.onclick = () => {
      adminCatEditId = Number(el.dataset.editCat);
      renderAdmin();
    };
  });
  const editCancel = document.getElementById("cat-edit-cancel");
  if (editCancel) editCancel.onclick = () => { adminCatEditId = null; renderAdmin(); };
  if (editing) {
    const imgErr = document.getElementById("cat-edit-img-error");
    const imgEl = document.getElementById("cat-edit-img");
    const imgFrame = document.getElementById("cat-edit-img-frame");
    if (editing.has_image && imgEl) {
      fetch(withTenant(`/api/admin/categories/${editing.id}/image`), { headers: { "X-Init-Data": initData } })
        .then((r) => (r.ok ? r.blob() : null))
        .then((b) => { if (b) { imgEl.src = URL.createObjectURL(b); imgFrame.classList.add("loaded"); } else { imgFrame.style.display = "none"; } })
        .catch(() => { imgFrame.style.display = "none"; });
    }
    const pick = document.getElementById("cat-edit-img-pick");
    const fileInput = document.getElementById("cat-edit-img-file");
    if (pick) pick.onclick = () => fileInput.click();
    if (fileInput) fileInput.onchange = async () => {
      const file = fileInput.files && fileInput.files[0];
      if (!file) return;
      imgErr.textContent = "";
      if (file.size > 10 * 1024 * 1024) { imgErr.textContent = "حجم عکس نباید بیشتر از ۱۰ مگابایت باشد."; return; }
      pick.disabled = true; pick.textContent = "در حال آپلود…";
      try {
        const fd = new FormData();
        fd.append("photo", file);
        await apiUpload(`/api/admin/categories/${editing.id}/image`, fd);
        delete _catImgCache[String(editing.id)];
        renderAdmin();
      } catch (e) {
        imgErr.textContent = e.message || "آپلود ناموفق بود.";
        pick.disabled = false; pick.textContent = "🖼 انتخاب عکس";
      }
    };
    const delBtn = document.getElementById("cat-edit-img-del");
    if (delBtn) delBtn.onclick = async () => {
      try {
        await api(`/api/admin/categories/${editing.id}/image`, { method: "DELETE" });
        delete _catImgCache[String(editing.id)];
        renderAdmin();
      } catch (e) { imgErr.textContent = e.message || "حذف ناموفق بود."; }
    };
  }
  const editSave = document.getElementById("cat-edit-save");
  if (editSave) editSave.onclick = async () => {
    const errBox = document.getElementById("cat-edit-error");
    errBox.textContent = "";
    const name = document.getElementById("cat-edit-name").value.trim();
    if (!name) { errBox.textContent = "نام دسته‌بندی نمی‌تواند خالی باشد."; return; }
    const parentVal = document.getElementById("cat-edit-parent").value;
    try {
      await api(`/api/admin/categories/${editing.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          name,
          parent_id: parentVal ? Number(parentVal) : null,
          description: document.getElementById("cat-edit-desc").value.trim(),
        }),
      });
      adminCatEditId = null;
      tg.HapticFeedback.notificationOccurred("success");
      renderAdmin();
    } catch (e) { errBox.textContent = e.message; }
  };
  body.querySelectorAll("[data-toggle-cat]").forEach((el) => {
    el.onclick = async () => {
      try {
        await api(`/api/admin/categories/${el.dataset.toggleCat}/toggle`, { method: "POST" });
        renderAdmin();
      } catch (e) { notify(e.message); }
    };
  });
  body.querySelectorAll("[data-del-cat]").forEach((el) => {
    el.onclick = async () => {
      if (!confirm("حذف این دسته‌بندی و همه‌ی محصولاتش؟ این کار برگشت‌ناپذیر است.")) return;
      try {
        await api(`/api/admin/categories/${el.dataset.delCat}`, { method: "DELETE" });
        renderAdmin();
      } catch (e) { notify(e.message); }
    };
  });
  document.getElementById("new-cat-save").onclick = async () => {
    const input = document.getElementById("new-cat-name");
    if (!input.value.trim()) return;
    try {
      await api("/api/admin/categories", { method: "POST", body: JSON.stringify({ name: input.value.trim(), parent_id: Number(document.getElementById("new-cat-parent")?.value) || null, description: (document.getElementById("new-cat-description")?.value || "").trim() }) });
      renderAdmin();
    } catch (e) { notify(e.message); }
  };
}

async function loadMiniExtraPanelTargets() {
  const host = document.getElementById("new-prod-extra-target-pickers");
  if (!host) return;
  host.innerHTML = "";
  const primary = Number(document.getElementById("new-prod-server")?.value || 0);
  const selected = Array.from(document.querySelectorAll("[data-new-extra-panel]:checked"))
    .map(el => Number(el.getAttribute("data-new-extra-panel"))).filter(id => id && id !== primary);
  for (const sid of selected) {
    const panel = (window.__adminPanelServers || []).find(x => Number(x.id) === sid);
    const section = document.createElement("div");
    section.dataset.extraPanelId = String(sid);
    section.dataset.hasChoices = "loading";
    section.style.cssText = "border:1px solid var(--border-color,#ddd);border-radius:10px;padding:10px";
    section.innerHTML = `<p class="hint-text">⏳ دریافت مقصدهای ${escHtml(panel?.name || `پنل #${sid}`)}...</p>`;
    host.appendChild(section);
    try {
      const info = await api(`/api/admin/panel-servers/${sid}/product-targets`);
      const choices = Array.isArray(info.choices) ? info.choices : [];
      if (!choices.length) {
        section.dataset.hasChoices = "0";
        section.innerHTML = `<p class="hint-text">${escHtml(panel?.name || sid)}: مقصد زنده ندارد؛ قالب پنل استفاده می‌شود.</p>`;
      } else {
        section.dataset.hasChoices = "1";
        section.innerHTML = `<div class="field-label">🎯 مقصد اختصاصی ${escHtml(panel?.name || sid)}</div><div style="display:flex;flex-direction:column;gap:7px;max-height:180px;overflow:auto">${choices.map(c => `<label style="display:flex;align-items:center;gap:8px"><input type="checkbox" data-extra-target-value="${escHtml(String(c.value))}"><span>${escHtml(String(c.label || c.value))}</span></label>`).join("")}</div>`;
      }
    } catch (e) {
      section.dataset.hasChoices = "error";
      section.innerHTML = `<p class="field-error">دریافت مقصدهای پنل ${sid} ناموفق بود: ${escHtml(e.message || "خطا")}</p>`;
    }
  }
}
// «قوانین تمدید کامل» هر محصول (renewal_rules.py در بک‌اند)؛ پیش‌فرض‌ها رفتار قبلی را حفظ می‌کنند.
function miniRefundPolicyHtml(prefix, p) {
  let r = {};
  try { r = JSON.parse(p?.refund_policy || "{}") || {}; } catch (e) {}
  const num = (id, label, value) => `<label class="field-label">${label}</label><input class="input" type="number" id="${prefix}-refund-${id}" value="${Number(value || 0)}" style="margin-bottom:8px" />`;
  const basis = [["max", "بیشترینِ حجم یا زمان"], ["sum", "جمع حجم و زمان"], ["volume", "فقط حجم"], ["time", "فقط زمان"]];
  return `<label class="field-label">🛡 مرجوعی هوشمند (۰ = خاموش؛ برای محصول تک‌پنلی، چندپنلی، نودی و ترکیبی؛ فقط خریدهای بعدی)</label>
    ${num("full", "بازگشت کامل وجه تا چند ساعت", r.full_hours)}
    ${num("maxgb", "سقف مصرف برای بازگشت کامل (گیگ، ۰ = بدون سقف)", r.full_max_gb)}
    ${num("usage", "بازگشت با کسر مصرف تا چند ساعت (۱- = تا پایان سرویس)", r.usage_hours)}
    <label class="field-label">مبنای کسر</label>
    <select class="input" id="${prefix}-refund-basis">${basis.map(([k, t]) => `<option value="${k}" ${r.basis === k ? "selected" : ""}>${t}</option>`).join("")}</select>`;
}
function miniRenewRulesHtml(prefix, p) {
  const v = (k, d) => (p && p[k] != null ? Number(p[k]) : d);
  const reset = v("renew_reset", 0) === 1;
  const row = (id, label, hint, on, disabled, extra = "") => `
    <label style="display:flex;align-items:flex-start;gap:8px;margin-bottom:8px">
      <input type="checkbox" id="${prefix}-${id}" ${on ? "checked" : ""} ${disabled ? "disabled" : ""} ${extra} style="margin-top:3px" />
      <span>${label}<br><small class="hint-text">${hint}</small></span>
    </label>`;
  return `<div id="${prefix}-renew-rules" style="margin-bottom:10px;border-top:1px dashed var(--border, #8884);padding-top:10px">
    <label class="field-label">🔄 قوانین تمدید کامل</label>
    ${row("renew-enabled", "قابل تمدید کامل باشد", "اگر خاموش باشد در لیست تمدید کامل نمایش داده نمی‌شود.", v("renew_full_enabled", 1) === 1, false)}
    ${row("renew-same-type", "فقط برای سرویس‌های هم‌نوع", "نامحدود فقط به سرویس نامحدود و حجمی فقط به سرویس حجمی نمایش داده می‌شود.", v("renew_same_type_only", 1) === 1, false)}
    ${row("renew-reset", "ریست کامل بعد از تمدید", "حجم و زمان باقیمانده حذف و فقط بسته‌ی جدید اعمال می‌شود.", reset, false, `data-renew-reset="${prefix}"`)}
    ${row("renew-carry-volume", "انتقال حجم باقیمانده", "حجم باقیمانده به محصول جدید اضافه می‌شود.", !reset && v("renew_carry_volume", 1) === 1, reset)}
    ${row("renew-carry-time", "انتقال زمان باقیمانده", "روزهای باقیمانده به محصول جدید اضافه می‌شود.", !reset && v("renew_carry_time", 1) === 1, reset)}
    ${miniRefundPolicyHtml(prefix, p)}
  </div>`;
}
function collectMiniRenewRules(prefix) {
  const en = document.getElementById(`${prefix}-renew-enabled`);
  if (!en) return undefined;
  const g = (id) => document.getElementById(`${prefix}-${id}`)?.checked;
  const reset = !!g("renew-reset");
  return {
    renew_full_enabled: en.checked ? 1 : 0,
    renew_same_type_only: g("renew-same-type") ? 1 : 0,
    renew_reset: reset ? 1 : 0,
    renew_carry_volume: !reset && g("renew-carry-volume") ? 1 : 0,
    renew_carry_time: !reset && g("renew-carry-time") ? 1 : 0,
    refund_policy: Object.fromEntries([["full_hours", "full"], ["full_max_gb", "maxgb"], ["usage_hours", "usage"]]
      .map(([key, id]) => [key, Number(document.getElementById(`${prefix}-refund-${id}`)?.value) || 0])
      .concat([["basis", document.getElementById(`${prefix}-refund-basis`)?.value || "max"]])),
  };
}
// ریست کامل → دو گزینه‌ی انتقال خاموش و غیرفعال می‌شوند (delegation تا ترتیب رندر مهم نباشد).
document.addEventListener("change", (e) => {
  const prefix = e.target && e.target.dataset ? e.target.dataset.renewReset : null;
  if (!prefix) return;
  const cv = document.getElementById(`${prefix}-renew-carry-volume`);
  const ct = document.getElementById(`${prefix}-renew-carry-time`);
  if (!cv || !ct) return;
  if (e.target.checked) { cv.checked = false; ct.checked = false; }
  cv.disabled = ct.disabled = e.target.checked;
});

function productProvisionFieldsHtml(panelServers, bankAllowed = true) {
  window.__adminPanelServers = panelServers || [];
  if (!bankAllowed) {
    return `
    <label class="field-label">محصول از اعتبار حجمی شما ساخته می‌شود</label>
    <input class="input" id="new-prod-credit-volume" type="number" placeholder="حجم (گیگابایت)" style="margin-bottom:8px" />
  `;
  }
  if (!panelServers || !panelServers.length) return "";
  return `
    <label class="field-label">منبع کانفیگ</label>
    <div style="display:flex;gap:14px;align-items:center;margin-bottom:10px">
      <label style="display:flex;align-items:center;gap:4px"><input type="radio" name="new-prod-source" value="bank" checked /> 📦 بانک کانفیگ</label>
      <label style="display:flex;align-items:center;gap:4px"><input type="radio" name="new-prod-source" value="direct" /> 🔌 اتصال مستقیم به پنل</label>
      <label style="display:flex;align-items:center;gap:4px"><input type="radio" name="new-prod-source" value="panel" /> 🔑 فروش پنل (یوزر/پسورد)</label>
    </div>
    <div id="new-prod-direct-fields" style="display:none;margin-bottom:8px">
      <select class="input" id="new-prod-server" style="margin-bottom:8px">${panelServers.map((s) => `<option value="${s.id}">${s.name}</option>`).join("")}</select>
      <div id="new-prod-target-picker"></div>
      <label style="display:flex;align-items:center;gap:6px;margin-bottom:8px">
        <input type="checkbox" id="new-prod-duration-unlimited" /> ♾ مدت اعتبار نامحدود (هیچ‌وقت روی پنل منقضی نمی‌شود)
      </label>
      ${miniStartModeHtml("new-prod", !!(panelServers[0] && panelServers[0].start_on_first_use && panelServers[0].onhold_supported !== false), false)}
      <input class="input" id="new-prod-volume" type="number" placeholder="حجم (گیگابایت)" style="margin-bottom:8px" />
      <label style="display:flex;align-items:center;gap:6px">
        <input type="checkbox" id="new-prod-volume-unlimited" /> ♾ حجم نامحدود
      </label>
    </div>
  `;
}

function miniStartModeHtml(prefix, firstUse, touched) {
  return `<div id="${prefix}-start-box" style="margin-bottom:10px">
    <label class="field-label">⏱ شروع زمان سرویس</label>
    <div style="display:flex;gap:8px;margin-bottom:4px">
      <button type="button" class="btn small ${firstUse ? "outline" : ""}" data-start-mode="purchase" data-start-prefix="${prefix}" style="flex:1">🛒 از لحظه خرید</button>
      <button type="button" class="btn small ${firstUse ? "" : "outline"}" data-start-mode="first_use" data-start-prefix="${prefix}" style="flex:1">📡 از اولین اتصال</button>
    </div>
    <input type="hidden" id="${prefix}-start-mode" value="${firstUse ? "first_use" : "purchase"}" data-touched="${touched ? "1" : ""}" />
    <p class="hint-text" id="${prefix}-start-hint" style="margin:0"></p>
  </div>`;
}

function wireMiniStartMode(prefix, panelServers, serverSelId, isMulti) {
  const hid = document.getElementById(`${prefix}-start-mode`);
  const box = document.getElementById(`${prefix}-start-box`);
  if (!hid || !box) return () => {};
  const sync = (fromPanel) => {
    const srv = panelServers.find((x) => Number(x.id) === Number(document.getElementById(serverSelId)?.value || 0));
    const supported = !srv || srv.onhold_supported !== false;
    if (fromPanel && !hid.dataset.touched && srv) hid.value = srv.start_on_first_use && supported ? "first_use" : "purchase";
    if (!supported) hid.value = "purchase";
    box.style.display = isMulti && isMulti() ? "none" : "";
    const on = hid.value === "first_use";
    box.querySelectorAll("[data-start-mode]").forEach((btn) => {
      const active = btn.dataset.startMode === hid.value;
      btn.classList.toggle("outline", !active);
      if (btn.dataset.startMode === "first_use") btn.disabled = !supported;
    });
    const hint = document.getElementById(`${prefix}-start-hint`);
    if (hint) hint.textContent = !supported ? "این نوع پنل از شروع زمان با اولین اتصال پشتیبانی نمی‌کند."
      : (on ? "زمان سرویس بعد از اولین اتصال کاربر شروع می‌شود." : "زمان سرویس از لحظه خرید شروع می‌شود.");
  };
  box.querySelectorAll("[data-start-mode]").forEach((btn) => btn.addEventListener("click", () => {
    hid.value = btn.dataset.startMode; hid.dataset.touched = "1"; sync(false);
  }));
  document.getElementById(serverSelId)?.addEventListener("change", () => sync(true));
  sync(false);
  return sync;
}

function productPaymentMethodsFieldsHtml(paymentMethods) {
  if (!paymentMethods || !paymentMethods.length) return "";
  return `
    <label class="field-label">💳 روش‌های پرداخت مجاز (اگر همه یا هیچ‌کدام تیک نخورَد، یعنی بدون محدودیت)</label>
    <div style="display:flex;flex-direction:column;gap:6px;margin-bottom:10px">
      ${paymentMethods.map((m) => `
        <label style="display:flex;align-items:center;gap:6px">
          <input type="checkbox" data-new-prod-pm="${m.key}" checked />
          <span>${m.label}${m.enabled ? "" : " (غیرفعال)"}</span>
        </label>`).join("")}
    </div>
  `;
}

function readProductPaymentMethodsFields(body) {
  const boxes = Array.from(body.querySelectorAll("[data-new-prod-pm]"));
  if (!boxes.length) return null;
  const checked = boxes.filter((i) => i.checked).map((i) => i.dataset.newProdPm);
  return (checked.length === 0 || checked.length === boxes.length) ? null : checked;
}

async function loadAdminProductTargets(serverId, hostId, selectedValues = []) {
  const host = document.getElementById(hostId);
  if (!host) return { choices: [] };
  if (!serverId) { host.innerHTML = ""; return { choices: [] }; }
  host.innerHTML = `<p class="hint-text">⏳ در حال دریافت گروه‌ها / Inboundهای پنل...</p>`;
  try {
    const info = await api(`/api/admin/panel-servers/${Number(serverId)}/product-targets`);
    const choices = Array.isArray(info.choices) ? info.choices : [];
    if (!choices.length) {
      host.innerHTML = `<p class="hint-text">ℹ️ این پنل مقصد قابل انتخاب زنده ندارد؛ از قالب فعلی پنل استفاده می‌شود.</p>`;
      host.dataset.hasChoices = "0";
      return info;
    }
    const selected = new Set((selectedValues || []).map(String));
    host.innerHTML = `
      <div class="field-label" style="margin:8px 0 6px">🎯 مقصد ساخت سرویس این محصول</div>
      <div style="display:flex;flex-direction:column;gap:7px;max-height:220px;overflow:auto;padding:8px;border:1px solid var(--border-color, #ddd);border-radius:10px">
        ${choices.map((c) => `<label style="display:flex;align-items:center;gap:8px"><input type="checkbox" data-product-target-value="${escHtml(String(c.value))}" ${selected.has(String(c.value)) ? "checked" : ""}><span>${escHtml(String(c.label || c.value))}</span></label>`).join("")}
      </div>
      <p class="hint-text">انتخاب فقط برای همین محصول ذخیره می‌شود؛ تنظیمات اتصال پنل و محصولات دیگر تغییر نمی‌کند.</p>`;
    host.dataset.hasChoices = "1";
    host.dataset.kind = String(info.kind || "list");
    return info;
  } catch (e) {
    host.innerHTML = `<p class="field-error">❌ دریافت فهرست مقصدها ناموفق بود: ${escHtml(e.message || "خطای اتصال")}</p>`;
    host.dataset.hasChoices = "error";
    throw e;
  }
}

function readAdminProductTargetValues(hostId) {
  const host = document.getElementById(hostId);
  if (!host || host.dataset.hasChoices !== "1") return null;
  return Array.from(host.querySelectorAll("[data-product-target-value]:checked"))
    .map((el) => el.getAttribute("data-product-target-value"));
}

function productTargetValuesFromConfig(raw, serverId = null) {
  let cfg = raw;
  if (typeof cfg === "string") { try { cfg = JSON.parse(cfg); } catch (_) { cfg = null; } }
  if (!cfg || !cfg.value || !cfg.field) return [];
  if (serverId && cfg.panel_server_id != null && Number(cfg.panel_server_id) !== Number(serverId)) return [];
  if (cfg.field === "xui_inbound_ids") return (Array.isArray(cfg.value) ? cfg.value : [cfg.value]).map(String);
  if (cfg.field === "group_ids" && cfg.value && typeof cfg.value === "object" && !Array.isArray(cfg.value)) {
    return Object.entries(cfg.value).flatMap(([proto, items]) => (items || []).map((item) => `${proto}::${item}`));
  }
  return (Array.isArray(cfg.value) ? cfg.value : [cfg.value]).map(String);
}

async function renderAdminProducts(body) {
  const { categoryId, categoryName } = adminCatalogView;
  const products = await api(`/api/admin/categories/${categoryId}/products`);
  const panelServers = await api("/api/admin/panel-servers-lite").catch(() => []);
  const bankAllowed = (await api("/api/admin/catalog-capabilities").catch(() => ({ bank_allowed: true }))).bank_allowed !== false;
  const paymentMethods = await api("/api/admin/payment-methods").catch(() => []);
  body.innerHTML = `
    <button class="btn outline small" id="back-to-cats" style="width:auto;margin-bottom:12px">→ بازگشت به دسته‌بندی‌ها</button>
    <div class="eyebrow" style="margin-top:0">محصولات «${categoryName}»</div>
    <div class="card">
      ${products.length === 0 ? `<div class="hint-text" style="margin:0">هنوز محصولی در این دسته ثبت نشده.</div>` : products.map((p) => `
        <div class="admin-list-row">
          <div class="admin-list-row-main" ${p.is_auto_provision ? "" : `data-open-prod="${p.id}" data-prod-name="${(p.name || "").replace(/"/g, "&quot;")}"`}>
            <span>${p.name}</span>
            <span class="hint-text" style="margin:0">${fmt(p.price)} تومان · موجودی: ${p.is_auto_provision ? "🔌 خودکار" : p.stock} ${p.is_active ? "" : "· غیرفعال"}</span>
          </div>
          <div class="admin-list-row-actions">
            <button class="btn small outline" data-edit-prod="${p.id}">✏️</button>
            <button class="btn small outline" data-toggle-prod="${p.id}">${p.is_active ? "⛔️" : "✅"}</button>
            <button class="btn small outline danger" data-del-prod="${p.id}">🗑️</button>
          </div>
        </div>
      `).join("")}
    </div>
    <div class="card">
      <div class="eyebrow" style="margin-top:0">افزودن محصول جدید</div>
      <input class="input" id="new-prod-name" type="text" placeholder="نام محصول" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:8px" />
      <input class="input" id="new-prod-price" type="number" placeholder="قیمت اصلی (تومان)" style="margin-bottom:8px" />
      ${productDiscountHtml("new-prod", null)}
      <input class="input" id="new-prod-duration" type="number" placeholder="مدت اعتبار (روز)" value="30" style="margin-bottom:8px" />
      <input class="input" id="new-prod-desc" type="text" placeholder="توضیحات (اختیاری)" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:8px" />
      <textarea class="input" id="new-prod-ai-desc" rows="2" placeholder="🤖 توضیح برای هوش مصنوعی (راهنمای خرید؛ به کاربر نمایش داده نمی‌شود)" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:8px"></textarea>
      ${productProvisionFieldsHtml(panelServers, bankAllowed)}
      <div id="new-prod-user-limit" style="display:none;margin-bottom:10px">
        <label class="field-label">👥 محدودیت کاربر همزمان</label>
        <input class="input" id="new-prod-base-users" type="number" min="0" max="20" value="0" placeholder="تعداد پایه (۰ = بدون محدودیت)" style="margin-bottom:6px" />
        <input class="input" id="new-prod-extra-user-price" type="number" min="0" value="0" placeholder="قیمت هر کاربر اضافه" style="margin-bottom:6px" />
        <input class="input" id="new-prod-max-users" type="number" min="0" max="20" value="0" placeholder="سقف کاربران" />
        <p class="hint-text">این بخش فقط وقتی نمایش داده می‌شود که پنل VPN انتخاب‌شده این قابلیت را پشتیبانی کند.</p>
      </div>
      ${miniRenewRulesHtml("new-prod", null)}
      ${productPaymentMethodsFieldsHtml(paymentMethods)}
      <div class="field-error" id="new-prod-error"></div>
      <button class="btn" id="new-prod-save">➕ افزودن محصول</button>
    </div>
  `;
  document.getElementById("back-to-cats").onclick = () => {
    adminCatalogView = { level: "categories" };
    renderAdmin();
  };
  body.querySelectorAll("[data-open-prod]").forEach((el) => {
    el.onclick = () => {
      adminCatalogView = {
        level: "configs", productId: Number(el.dataset.openProd), productName: el.dataset.prodName,
        categoryId, categoryName,
      };
      renderAdmin();
    };
  });
  body.querySelectorAll("[data-edit-prod]").forEach((el) => {
    el.onclick = () => {
      const p = products.find((x) => x.id === Number(el.dataset.editProd));
      adminCatalogView = { level: "edit-product", product: p, categoryId, categoryName };
      renderAdmin();
    };
  });
  body.querySelectorAll("[data-toggle-prod]").forEach((el) => {
    el.onclick = async () => {
      try {
        await api(`/api/admin/products/${el.dataset.toggleProd}/toggle`, { method: "POST" });
        renderAdmin();
      } catch (e) { notify(e.message); }
    };
  });
  body.querySelectorAll("[data-del-prod]").forEach((el) => {
    el.onclick = async () => {
      if (!confirm("حذف این محصول و بانک کانفیگ‌هایش؟ این کار برگشت‌ناپذیر است.")) return;
      try {
        await api(`/api/admin/products/${el.dataset.delProd}`, { method: "DELETE" });
        renderAdmin();
      } catch (e) { notify(e.message); }
    };
  });
  const sourceRadios = body.querySelectorAll('input[name="new-prod-source"]');
  sourceRadios.forEach((r) => r.addEventListener("change", () => {
    document.getElementById("new-prod-direct-fields").style.display =
      body.querySelector('input[name="new-prod-source"]:checked').value === "direct" ? "block" : "none";
  }));
  const newDurUnlimitedCb = document.getElementById("new-prod-duration-unlimited");
  if (newDurUnlimitedCb) {
    newDurUnlimitedCb.addEventListener("change", () => {
      document.getElementById("new-prod-duration").disabled = newDurUnlimitedCb.checked;
    });
  }
  const syncNewProdUserLimit = () => {
    const wrap = document.getElementById("new-prod-user-limit");
    const direct = body.querySelector('input[name="new-prod-source"]:checked')?.value === "direct";
    const sid = Number(document.getElementById("new-prod-server")?.value || 0);
    const panel = panelServers.find((x) => Number(x.id) === sid);
    const show = direct && !!panel?.supports_user_limit;
    if (wrap) wrap.style.display = show ? "" : "none";
    if (!show) ["new-prod-base-users","new-prod-extra-user-price","new-prod-max-users"].forEach((id) => { const el = document.getElementById(id); if (el) el.value = 0; });
  };
  document.getElementById("new-prod-server")?.addEventListener("change", async () => {
    syncNewProdUserLimit();
    try { await loadAdminProductTargets(document.getElementById("new-prod-server").value, "new-prod-target-picker"); await loadMiniExtraPanelTargets(); }
    catch (e) { document.getElementById("new-prod-error").textContent = e.message; }
  });
  document.querySelectorAll("[data-new-extra-panel]").forEach(el => el.addEventListener("change", () => {
    loadMiniExtraPanelTargets().catch(e => { document.getElementById("new-prod-error").textContent = e.message; });
  }));
  sourceRadios.forEach((r) => r.addEventListener("change", syncNewProdUserLimit));
  const syncNewProdPanelKind = () => {
    const isPanelKind = body.querySelector('input[name="new-prod-source"]:checked')?.value === "panel";
    ["new-prod-duration", "new-prod-duration-unlimited"].forEach((id) => {
      const el = document.getElementById(id);
      const box = el ? (el.closest("label") || el) : null;
      if (box) box.style.display = isPanelKind ? "none" : "";
    });
  };
  sourceRadios.forEach((r) => r.addEventListener("change", syncNewProdPanelKind));
  syncNewProdUserLimit();
  const syncNewStartMode = wireMiniStartMode("new-prod", panelServers, "new-prod-server", () => !!document.querySelector("[data-new-extra-panel]:checked"));
  document.querySelectorAll("[data-new-extra-panel]").forEach((el) => el.addEventListener("change", () => syncNewStartMode(false)));
  if (document.getElementById("new-prod-server")) {
    loadAdminProductTargets(document.getElementById("new-prod-server").value, "new-prod-target-picker").then(() => loadMiniExtraPanelTargets()).catch(() => {});
  }

  const newVolUnlimitedCb = document.getElementById("new-prod-volume-unlimited");
  if (newVolUnlimitedCb) {
    newVolUnlimitedCb.addEventListener("change", () => {
      document.getElementById("new-prod-volume").disabled = newVolUnlimitedCb.checked;
    });
  }
  document.getElementById("new-prod-save").onclick = async () => {
    const errBox = document.getElementById("new-prod-error");
    errBox.textContent = "";
    const name = document.getElementById("new-prod-name").value.trim();
    const price = Number(document.getElementById("new-prod-price").value);
    const desc = document.getElementById("new-prod-desc").value.trim();
    const aiDesc = (document.getElementById("new-prod-ai-desc")?.value || "").trim();
    if (!name || !price) { errBox.textContent = "نام و قیمت الزامی است."; return; }
    const sourceEl = body.querySelector('input[name="new-prod-source"]:checked');
    const isDirect = sourceEl && sourceEl.value === "direct";
    const durationUnlimited = isDirect && newDurUnlimitedCb && newDurUnlimitedCb.checked;
    const duration = durationUnlimited ? 0 : (Number(document.getElementById("new-prod-duration").value) || 30);
    const disc = readProductDiscount("new-prod", price, errBox);
    if (!disc) return;
    const payload = { category_id: categoryId, name, price: disc.price, duration_days: duration, description: desc, ai_description: aiDesc, compare_price: disc.compare_price, discount_days: disc.discount_days, discount_max_uses: disc.discount_max_uses,
      base_users: Number(document.getElementById("new-prod-base-users")?.value || 0),
      extra_user_price: Number(document.getElementById("new-prod-extra-user-price")?.value || 0),
      max_users: Number(document.getElementById("new-prod-max-users")?.value || 0) };
    if (sourceEl && sourceEl.value === "panel") { payload.product_kind = "panel_account"; payload.duration_days = 0; }
    if (isDirect) payload.renew_rules = collectMiniRenewRules("new-prod");
    if (isDirect) {
      const provision_server_id = Number(document.getElementById("new-prod-server").value);
      const volumeUnlimited = newVolUnlimitedCb && newVolUnlimitedCb.checked;
      const auto_provision_volume_gb = volumeUnlimited ? 0 : Number(document.getElementById("new-prod-volume").value);
      if (!provision_server_id || (!volumeUnlimited && !auto_provision_volume_gb)) {
        errBox.textContent = "برای اتصال مستقیم به پنل، پنل و حجم (گیگابایت) را مشخص کنید.";
        return;
      }
      payload.provision_server_id = provision_server_id;
      payload.auto_provision_volume_gb = auto_provision_volume_gb;
      payload.start_on_first_use = document.getElementById("new-prod-start-mode")?.value === "first_use";
      const targetValues = readAdminProductTargetValues("new-prod-target-picker");
      if (targetValues !== null) {
        if (!targetValues.length) { errBox.textContent = "حداقل یک گروه یا Inbound انتخاب کنید."; return; }
        payload.provision_target_values = targetValues;
      }
      const extraPanelIds = Array.from(document.querySelectorAll("[data-new-extra-panel]:checked"))
        .map(el => Number(el.getAttribute("data-new-extra-panel"))).filter(id => id && id !== provision_server_id);
      const extraTargetValues = {};
      for (const section of document.querySelectorAll("#new-prod-extra-target-pickers [data-extra-panel-id]")) {
        const sid = section.dataset.extraPanelId;
        if (section.dataset.hasChoices === "error" || section.dataset.hasChoices === "loading") {
          errBox.textContent = `دریافت مقصدهای پنل ${sid} کامل نشده است.`; return;
        }
        if (section.dataset.hasChoices === "1") {
          const values = Array.from(section.querySelectorAll("[data-extra-target-value]:checked")).map(el => el.getAttribute("data-extra-target-value"));
          if (!values.length) { errBox.textContent = `برای پنل ${sid} حداقل یک مقصد انتخاب کنید.`; return; }
          extraTargetValues[sid] = values;
        }
      }
      payload.extra_panel_ids = extraPanelIds;
      payload.extra_panel_target_values = extraTargetValues;
    }
    const creditVolEl = document.getElementById("new-prod-credit-volume");
    if (creditVolEl) {
      const creditVolume = Number(creditVolEl.value);
      if (!creditVolume || creditVolume < 0) { errBox.textContent = "حجم (گیگابایت) را مشخص کنید."; return; }
      payload.is_auto_provision = true;
      payload.auto_provision_volume_gb = creditVolume;
    }
    payload.payment_methods = readProductPaymentMethodsFields(body);
    try {
      await api("/api/admin/products", { method: "POST", body: JSON.stringify(payload) });
      renderAdmin();
    } catch (e) { errBox.textContent = e.message; }
  };
}

async function renderAdminEditProduct(body) {
  const { product: p, categoryId, categoryName } = adminCatalogView;
  const isCreditAuto = !!p.is_auto_provision && !p.provision_server_id;
  const panelServers = !isCreditAuto
    ? await api("/api/admin/panel-servers-lite").catch(() => [])
    : [];
  const isDirectEditable = !isCreditAuto && panelServers.length > 0;
  const startDirect = !!p.provision_server_id;
  const durationIsUnlimited = p.duration_days === 0;
  const volumeIsUnlimited = p.auto_provision_volume_gb === 0;
  body.innerHTML = `
    <button class="btn outline small" id="edit-prod-back" style="width:auto;margin-bottom:12px">→ بازگشت به محصولات «${categoryName}»</button>
    <div class="card">
      <div class="eyebrow" style="margin-top:0">✏️ ویرایش محصول</div>
      <label class="field-label">نام محصول</label>
      <input class="input" id="edit-prod-name" type="text" value="${(p.name || "").replace(/"/g, "&quot;")}" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:10px" />
      <label class="field-label">قیمت اصلی (تومان)</label>
      <input class="input" id="edit-prod-price" type="number" value="${Number(p.compare_price || 0) > Number(p.price) ? p.compare_price : p.price}" style="margin-bottom:10px" />
      ${productDiscountHtml("edit-prod", p)}
      <label class="field-label">مدت اعتبار (روز)</label>
      <input class="input" id="edit-prod-duration" type="number" value="${p.duration_days}" style="margin-bottom:${isDirectEditable ? "4" : "10"}px" ${durationIsUnlimited ? "disabled" : ""} />
      ${isDirectEditable ? `
      <label id="edit-prod-dur-unl-wrap" style="display:${startDirect ? "flex" : "none"};align-items:center;gap:6px;margin-bottom:10px">
        <input type="checkbox" id="edit-prod-duration-unlimited" ${durationIsUnlimited ? "checked" : ""} /> ♾ مدت اعتبار نامحدود
      </label>` : ""}
      <label class="field-label">توضیحات (اختیاری)</label>
      <input class="input" id="edit-prod-desc" type="text" value="${(p.description || "").replace(/"/g, "&quot;")}" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:10px" />
      <textarea class="input" id="edit-prod-ai-desc" rows="2" placeholder="🤖 توضیح برای هوش مصنوعی (راهنمای خرید؛ به کاربر نمایش داده نمی‌شود)" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:10px">${escHtml(p.ai_description || "")}</textarea>
      ${isDirectEditable ? `
      <label class="field-label">منبع تأمین محصول</label>
      <div style="display:flex;gap:14px;margin-bottom:8px;flex-wrap:wrap">
        <label style="display:flex;align-items:center;gap:4px"><input type="radio" name="edit-prod-source" value="bank" ${startDirect ? "" : "checked"} /> بانک کانفیگ</label>
        <label style="display:flex;align-items:center;gap:4px"><input type="radio" name="edit-prod-source" value="direct" ${startDirect ? "checked" : ""} /> اتصال مستقیم به پنل</label>
      </div>
      <div id="edit-prod-direct" style="display:${startDirect ? "" : "none"}">
      <label class="field-label">پنل / اینباند (اتصال مستقیم)</label>
      <select class="input" id="edit-prod-server" style="margin-bottom:8px">
        ${panelServers.map((s) => `<option value="${s.id}" ${s.id === p.provision_server_id ? "selected" : ""}>${s.name}</option>`).join("")}
      </select>
      <div id="edit-prod-target-picker"></div>
      ${miniStartModeHtml("edit-prod", p.start_on_first_use != null ? Number(p.start_on_first_use) === 1 : !!panelServers.find((x) => Number(x.id) === Number(p.provision_server_id))?.start_on_first_use, p.start_on_first_use != null)}
      <input class="input" id="edit-prod-volume" type="number" placeholder="حجم (گیگابایت)" value="${p.auto_provision_volume_gb || ""}" style="margin-bottom:4px" ${volumeIsUnlimited ? "disabled" : ""} />
      <label style="display:flex;align-items:center;gap:6px;margin-bottom:10px">
        <input type="checkbox" id="edit-prod-volume-unlimited" ${volumeIsUnlimited ? "checked" : ""} /> ♾ حجم نامحدود
      </label>
      <div id="edit-prod-user-limit" style="display:${startDirect && panelServers.find((x) => Number(x.id) === Number(p.provision_server_id))?.supports_user_limit ? "" : "none"};margin-bottom:10px">
        <label class="field-label">👥 محدودیت کاربر همزمان</label>
        <input class="input" id="edit-prod-base-users" type="number" min="0" max="20" value="${Number(p.base_users || 0)}" placeholder="تعداد پایه" style="margin-bottom:6px" />
        <input class="input" id="edit-prod-extra-user-price" type="number" min="0" value="${Number(p.extra_user_price || 0)}" placeholder="قیمت هر کاربر اضافه" style="margin-bottom:6px" />
        <input class="input" id="edit-prod-max-users" type="number" min="0" max="20" value="${Number(p.max_users || 0)}" placeholder="سقف کاربران" />
      </div>
      ${miniRenewRulesHtml("edit-prod", p)}
      <p class="hint-text">🔌 با تغییر پنل یا منبع، ساخت‌های بعدیِ همین محصول طبق تنظیم جدید انجام می‌شود؛ سرویس‌های قبلاً ساخته‌شده و کانفیگ‌های باقی‌مانده در بانک تغییر نمی‌کنند.</p>
      </div>
      ` : (isCreditAuto ? `<p class="hint-text">🔌 این محصول به‌صورت خودکار (${p.auto_provision_volume_gb ? p.auto_provision_volume_gb + " گیگ" : "نامحدود"}) ساخته می‌شود. برای تغییر پنل/اینباند باید نمایندگی باشی.</p>` : "")}
      <div class="field-error" id="edit-prod-error"></div>
      <div style="display:flex;gap:8px;margin-top:8px">
        <button class="btn" id="edit-prod-save">💾 ذخیره تغییرات</button>
        <button class="btn outline" id="edit-prod-cancel">انصراف</button>
      </div>
    </div>
  `;
  const back = () => {
    adminCatalogView = { level: "products", categoryId, categoryName };
    renderAdmin();
  };
  document.getElementById("edit-prod-back").onclick = back;
  document.getElementById("edit-prod-cancel").onclick = back;
  const editDurUnlimitedCb = document.getElementById("edit-prod-duration-unlimited");
  if (editDurUnlimitedCb) {
    editDurUnlimitedCb.addEventListener("change", () => {
      document.getElementById("edit-prod-duration").disabled = editDurUnlimitedCb.checked;
    });
  }
  body.querySelectorAll('input[name="edit-prod-source"]').forEach((r) => r.addEventListener("change", () => {
    const direct = body.querySelector('input[name="edit-prod-source"]:checked').value === "direct";
    document.getElementById("edit-prod-direct").style.display = direct ? "" : "none";
    document.getElementById("edit-prod-dur-unl-wrap").style.display = direct ? "flex" : "none";
    document.getElementById("edit-prod-duration").disabled = direct && editDurUnlimitedCb && editDurUnlimitedCb.checked;
  }));
  const syncEditProdUserLimit = () => {
    const wrap = document.getElementById("edit-prod-user-limit");
    const direct = body.querySelector('input[name="edit-prod-source"]:checked')?.value === "direct" || !!p.provision_server_id;
    const sid = Number(document.getElementById("edit-prod-server")?.value || 0);
    const panel = panelServers.find((x) => Number(x.id) === sid);
    const show = direct && !!panel?.supports_user_limit;
    if (wrap) wrap.style.display = show ? "" : "none";
    if (!show) ["edit-prod-base-users","edit-prod-extra-user-price","edit-prod-max-users"].forEach((id) => { const el = document.getElementById(id); if (el) el.value = 0; });
  };
  document.getElementById("edit-prod-server")?.addEventListener("change", async () => {
    syncEditProdUserLimit();
    try { await loadAdminProductTargets(document.getElementById("edit-prod-server").value, "edit-prod-target-picker", []); }
    catch (e) { document.getElementById("edit-prod-error").textContent = e.message; }
  });
  body.querySelectorAll('input[name="edit-prod-source"]').forEach((r) => r.addEventListener("change", syncEditProdUserLimit));
  syncEditProdUserLimit();
  wireMiniStartMode("edit-prod", panelServers, "edit-prod-server", null);
  if (document.getElementById("edit-prod-server")) {
    loadAdminProductTargets(document.getElementById("edit-prod-server").value, "edit-prod-target-picker", productTargetValuesFromConfig(p.provision_target_config, document.getElementById("edit-prod-server").value)).catch(() => {});
  }

  const editVolUnlimitedCb = document.getElementById("edit-prod-volume-unlimited");
  if (editVolUnlimitedCb) {
    editVolUnlimitedCb.addEventListener("change", () => {
      document.getElementById("edit-prod-volume").disabled = editVolUnlimitedCb.checked;
    });
  }
  document.getElementById("edit-prod-save").onclick = async () => {
    const errBox = document.getElementById("edit-prod-error");
    errBox.textContent = "";
    const name = document.getElementById("edit-prod-name").value.trim();
    const price = Number(document.getElementById("edit-prod-price").value);
    const description = document.getElementById("edit-prod-desc").value.trim();
    const aiDescription = (document.getElementById("edit-prod-ai-desc")?.value || "").trim();
    const editSourceEl = body.querySelector('input[name="edit-prod-source"]:checked');
    const editIsDirect = editSourceEl ? editSourceEl.value === "direct" : !!p.provision_server_id;
    const durationUnlimited = editIsDirect && editDurUnlimitedCb && editDurUnlimitedCb.checked;
    const duration = durationUnlimited ? 0 : Number(document.getElementById("edit-prod-duration").value);
    if (!name || !price || (!durationUnlimited && !duration)) { errBox.textContent = "نام، قیمت و مدت اعتبار الزامی هستند."; return; }
    const disc = readProductDiscount("edit-prod", price, errBox);
    if (!disc) return;
    const payload = { name, price: disc.price, duration_days: duration, description, ai_description: aiDescription, compare_price: disc.compare_price, discount_days: disc.discount_days, discount_max_uses: disc.discount_max_uses,
      base_users: Number(document.getElementById("edit-prod-base-users")?.value || 0),
      extra_user_price: Number(document.getElementById("edit-prod-extra-user-price")?.value || 0),
      max_users: Number(document.getElementById("edit-prod-max-users")?.value || 0) };
    const editRenewRules = collectMiniRenewRules("edit-prod");
    if (editRenewRules) payload.renew_rules = editRenewRules;
    const serverSel = document.getElementById("edit-prod-server");
    if (editSourceEl) payload.source = editIsDirect ? "direct" : "bank";
    if (serverSel && editIsDirect) {
      const provision_server_id = Number(serverSel.value);
      const volumeUnlimited = editVolUnlimitedCb && editVolUnlimitedCb.checked;
      const auto_provision_volume_gb = volumeUnlimited ? 0 : Number(document.getElementById("edit-prod-volume").value);
      if (!provision_server_id || (!volumeUnlimited && !auto_provision_volume_gb)) {
        errBox.textContent = "پنل و حجم (گیگابایت) الزامی هستند.";
        return;
      }
      payload.provision_server_id = provision_server_id;
      payload.auto_provision_volume_gb = auto_provision_volume_gb;
      payload.start_on_first_use = document.getElementById("edit-prod-start-mode")?.value === "first_use";
      const targetValues = readAdminProductTargetValues("edit-prod-target-picker");
      if (targetValues !== null) {
        if (!targetValues.length) { errBox.textContent = "حداقل یک گروه یا Inbound انتخاب کنید."; return; }
        payload.provision_target_values = targetValues;
      }
    }
    try {
      await api(`/api/admin/products/${p.id}`, { method: "PATCH", body: JSON.stringify(payload) });
      tg.HapticFeedback.notificationOccurred("success");
      back();
    } catch (e) { errBox.textContent = e.message; }
  };
}

async function renderAdminConfigs(body) {
  const { productId, productName, categoryId, categoryName } = adminCatalogView;
  const configs = await api(`/api/admin/products/${productId}/configs`);
  const PAGE_SIZE = 10;
  let page = 0;
  let query = "";
  const normalizeSearchText = (s) => s.normalize("NFKC").replace(/[\s\u200B-\u200F\u202A-\u202E\u2066-\u2069\uFEFF]/g, "").toLowerCase();
  const filteredConfigs = () => {
    const q = normalizeSearchText(query);
    return q ? configs.filter((c) => normalizeSearchText(c.link).includes(q)) : configs;
  };
  const totalPages = () => Math.max(1, Math.ceil(filteredConfigs().length / PAGE_SIZE));

  body.innerHTML = `
    <button class="btn outline small" id="back-to-prods" style="width:auto;margin-bottom:12px">→ بازگشت به محصولات «${categoryName}»</button>
    <div class="eyebrow" style="margin-top:0">بانک کانفیگ «${productName}»</div>
    <div class="card">
      <div class="eyebrow" style="margin-top:0">🎲 دریافت کانفیگ رندوم</div>
      <p class="hint-text">یکی از کانفیگ‌های آزاد این محصول به‌صورت تصادفی برداشته و به تو اختصاص داده می‌شود (از انبار کم می‌شود).</p>
      <button class="btn outline" id="take-random-cfg-btn">🎲 دریافت یک کانفیگ رندوم</button>
      <div id="random-cfg-result"></div>
    </div>
    <div class="card">
      <p class="hint-text" id="cfg-stock-count" style="margin:0 0 10px">موجودی فعلی: ${configs.length} کانفیگ استفاده‌نشده</p>
      <input class="input" id="cfg-search" type="text" dir="ltr" placeholder="🔍 جستجو در لینک کانفیگ‌ها..." style="direction:ltr;text-align:left;margin-bottom:10px" />
      <div id="cfg-list-box"></div>
      <div id="cfg-pagination" style="display:flex;align-items:center;justify-content:space-between;margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="eyebrow" style="margin-top:0">افزودن دسته‌ای کانفیگ</div>
      <p class="hint-text">هر خط یک لینک کانفیگ (vmess/vless/...) وارد کن. برای محصول «فروش پنل» هر خط: آدرس | یوزر | پسورد | توضیحات</p>
      <textarea class="input" id="new-configs-bulk" rows="5" style="direction:ltr;text-align:left;resize:vertical"></textarea>
      <button class="btn" id="new-configs-save" style="margin-top:8px">➕ افزودن به انبار</button>
    </div>
  `;

  function renderCfgList() {
    const listBox = document.getElementById("cfg-list-box");
    const pagBox = document.getElementById("cfg-pagination");
    const items = filteredConfigs();
    if (page >= totalPages()) page = totalPages() - 1;
    if (page < 0) page = 0;
    const start = page * PAGE_SIZE;
    const pageItems = items.slice(start, start + PAGE_SIZE);

    listBox.innerHTML = items.length === 0
      ? `<div class="hint-text" style="margin:0">${query ? "کانفیگی با این جستجو پیدا نشد." : "کانفیگی در انبار نیست."}</div>`
      : pageItems.map((c) => `
          <div class="admin-list-row">
            <div class="admin-list-row-main" style="direction:ltr;text-align:left;font-family:var(--font-mono);font-size:12px;word-break:break-all;white-space:normal;user-select:all">${c.link}</div>
            <div class="admin-list-row-actions">
              <button class="btn small outline danger" data-del-cfg="${c.id}">🗑️</button>
            </div>
          </div>
        `).join("");

    listBox.querySelectorAll("[data-del-cfg]").forEach((el) => {
      el.onclick = async () => {
        if (!confirm("این کانفیگ حذف شود؟")) return;
        try {
          await api(`/api/admin/configs/${el.dataset.delCfg}`, { method: "DELETE" });
          const idx = configs.findIndex((c) => String(c.id) === el.dataset.delCfg);
          if (idx !== -1) configs.splice(idx, 1);
          document.getElementById("cfg-stock-count").textContent = `موجودی فعلی: ${configs.length} کانفیگ استفاده‌نشده`;
          renderCfgList();
        } catch (e2) { notify(e2.message); }
      };
    });

    pagBox.innerHTML = items.length === 0 ? "" : `
      <button class="btn small outline" id="cfg-prev-page" ${page === 0 ? "disabled" : ""}>◀ قبلی</button>
      <span class="hint-text" style="margin:0">صفحه ${page + 1} از ${totalPages()}${query ? ` (${items.length} نتیجه)` : ""}</span>
      <button class="btn small outline" id="cfg-next-page" ${page >= totalPages() - 1 ? "disabled" : ""}>بعدی ▶</button>
    `;
    const prevBtn = document.getElementById("cfg-prev-page");
    const nextBtn = document.getElementById("cfg-next-page");
    if (prevBtn) prevBtn.onclick = () => { page--; renderCfgList(); };
    if (nextBtn) nextBtn.onclick = () => { page++; renderCfgList(); };
  }

  renderCfgList();

  const searchInput = document.getElementById("cfg-search");
  const applySearch = () => {
    query = searchInput.value;
    page = 0;
    renderCfgList();
  };
  searchInput.addEventListener("input", applySearch);
  searchInput.addEventListener("keyup", applySearch);
  searchInput.addEventListener("change", applySearch);

  document.getElementById("back-to-prods").onclick = () => {
    adminCatalogView = { level: "products", categoryId, categoryName };
    renderAdmin();
  };
  document.getElementById("take-random-cfg-btn").onclick = async () => {
    const resultBox = document.getElementById("random-cfg-result");
    try {
      const res = await api(`/api/admin/products/${productId}/take-random-config`, { method: "POST" });
      tg.HapticFeedback.notificationOccurred("success");
      resultBox.innerHTML = `
        <div class="hint-text" style="margin:10px 0 4px">کانفیگ دریافت‌شده (این مورد از انبار کم شد):</div>
        <div class="input" style="direction:ltr;text-align:left;word-break:break-all;user-select:all">${res.link}</div>
      `;
      // به‌جای رفرش کامل صفحه (که نتیجه‌ی بالا را پاک می‌کند)، فقط لیست و شمارنده را به‌روزرسانی می‌کنیم
      const idx = configs.findIndex((c) => c.id === res.id);
      if (idx !== -1) configs.splice(idx, 1);
      document.getElementById("cfg-stock-count").textContent = `موجودی فعلی: ${configs.length} کانفیگ استفاده‌نشده`;
      renderCfgList();
    } catch (e) {
      resultBox.innerHTML = `<div class="field-error" style="margin-top:10px">${e.message}</div>`;
    }
  };
  body.querySelectorAll("[data-del-cfg]").forEach((el) => {
    el.onclick = async () => {
      if (!confirm("این کانفیگ حذف شود؟")) return;
      try {
        await api(`/api/admin/configs/${el.dataset.delCfg}`, { method: "DELETE" });
        renderAdmin();
      } catch (e) { notify(e.message); }
    };
  });
  document.getElementById("new-configs-save").onclick = async () => {
    const raw = document.getElementById("new-configs-bulk").value;
    const links = raw.split("\n").map((l) => l.trim()).filter(Boolean);
    if (links.length === 0) { notify("هیچ لینکی وارد نشده."); return; }
    try {
      const res = await api(`/api/admin/products/${productId}/configs`, { method: "POST", body: JSON.stringify({ links }) });
      tg.HapticFeedback.notificationOccurred("success");
      notify(`${res.added} کانفیگ اضافه شد.`);
      renderAdmin();
    } catch (e) { notify(e.message); }
  };
}

// ---------------------------------------------------------------------------
// تب مدیریت > مدیریت کاربران (کیف‌پول و در آینده امکانات بیشتر)
// ---------------------------------------------------------------------------

let adminUserView = { level: "list", filter: "all", query: "" };
const USER_STATUS_LABEL = { active: "فعال", expired: "منقضی‌شده", blocked: "بلاک‌شده", none: "بدون سرویس" };
const USER_STATUS_BADGE_CLASS = { active: "approved", expired: "pending", blocked: "rejected", none: "" };

function escHtml(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function renderAdminUsersSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    if (adminUserView.level === "list") await renderAdminUsersList(body);
    else await renderAdminUserDetail(body);
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

async function renderAdminUsersList(body) {
  const filter = adminUserView.filter || "all";
  const query = adminUserView.query || "";
  const data = await api(`/api/admin/users?query=${encodeURIComponent(query)}&status=${filter}&limit=50&offset=0`);

  const filters = [
    { k: "all", label: "همه" },
    { k: "active", label: "فعال" },
    { k: "expired", label: "منقضی‌شده" },
    { k: "blocked", label: "بلاک‌شده" },
    { k: "none", label: "بدون سرویس" },
  ];

  body.innerHTML = `
    <div class="card">
      <div class="eyebrow" style="margin-top:0">📢 پیام همگانی</div>
      <textarea class="input" id="broadcast-all-text" rows="2" placeholder="متن پیام برای همه‌ی کاربران بات..." style="margin-bottom:8px;resize:vertical"></textarea>
      <button class="btn outline small" id="broadcast-all-btn" style="width:auto">ارسال به همه‌ی کاربران</button>
    </div>

    <div class="card">
      <div class="eyebrow" style="margin-top:0">📢 پیام گروهی به کاربران منقضی‌شده</div>
      <textarea class="input" id="broadcast-expired-text" rows="2" placeholder="متن پیام تشویق به تمدید..." style="margin-bottom:8px;resize:vertical"></textarea>
      <button class="btn outline small" id="broadcast-expired-btn" style="width:auto">ارسال به همه‌ی کاربران منقضی‌شده</button>
    </div>

    <div class="card">
      <input class="input" id="user-search-input" type="text" placeholder="جستجو با آیدی عددی، یوزرنیم یا نام..." value="${escHtml(query)}" style="margin-bottom:10px" />
      <div class="segmented" style="margin-bottom:0">
        ${filters.map((f) => `<button class="seg-btn ${filter === f.k ? "active" : ""}" data-user-filter="${f.k}">${f.label}</button>`).join("")}
      </div>
    </div>

    <div class="card">
      ${data.users.length === 0
        ? `<div class="state-msg"><span class="ic">👤</span>کاربری پیدا نشد.</div>`
        : data.users.map((u) => `
        <div class="admin-list-row" data-open-user="${u.telegram_id}" style="cursor:pointer">
          <div class="admin-list-row-main">
            <span>${escHtml(u.first_name || "بدون نام")}${u.username ? " (@" + escHtml(u.username) + ")" : ""}</span>
            <span class="hint-text" style="margin:0">🆔 ${u.telegram_id} · 👛 ${fmt(u.wallet_credit)} تومان</span>
          </div>
          <div class="admin-list-row-actions">
            <span class="badge ${USER_STATUS_BADGE_CLASS[u.status]}">${USER_STATUS_LABEL[u.status]}</span>
          </div>
        </div>
      `).join("")}
    </div>
    ${data.total > data.users.length ? `<p class="hint-text" style="text-align:center">${data.users.length} از ${data.total} کاربر نمایش داده شد؛ برای محدودکردن نتایج جستجو کنید.</p>` : ""}
  `;

  document.getElementById("user-search-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      adminUserView = { ...adminUserView, query: e.target.value.trim() };
      renderAdminUsersSection();
    }
  });
  body.querySelectorAll("[data-user-filter]").forEach((el) => {
    el.onclick = () => {
      adminUserView = { ...adminUserView, filter: el.dataset.userFilter };
      renderAdminUsersSection();
    };
  });
  body.querySelectorAll("[data-open-user]").forEach((el) => {
    el.onclick = () => {
      adminUserView = { level: "detail", telegramId: Number(el.dataset.openUser), returnTo: adminUserView };
      renderAdminUsersSection();
    };
  });
  document.getElementById("broadcast-expired-btn").onclick = async () => {
    const text = document.getElementById("broadcast-expired-text").value.trim();
    if (!text) { notify("متن پیام را وارد کن."); return; }
    if (!confirm(`نمونه‌ی دقیق پیام:\n\n${text}\n\nاین پیام برای همه‌ی کاربران منقضی‌شده ارسال می‌شود. ادامه؟`)) return;
    try {
      const res = await api("/api/admin/users/broadcast-expired", { method: "POST", body: JSON.stringify({ text }) });
      tg.HapticFeedback.notificationOccurred("success");
      notify(`در صف ارسال قرار گرفت (${res.total} کاربر). نتیجه در لاگ ادمین ثبت می‌شود.`);
      document.getElementById("broadcast-expired-text").value = "";
    } catch (e) { notify("⚠️ " + e.message); }
  };

  document.getElementById("broadcast-all-btn").onclick = async () => {
    const text = document.getElementById("broadcast-all-text").value.trim();
    if (!text) { notify("متن پیام را وارد کن."); return; }
    if (!confirm(`نمونه‌ی دقیق پیام:\n\n${text}\n\nاین پیام برای همه‌ی کاربران ربات (غیرمسدود و مسدود) ارسال می‌شود و قابل بازگشت نیست. مطمئنی؟`)) return;
    try {
      const res = await api("/api/admin/users/broadcast-all", { method: "POST", body: JSON.stringify({ text }) });
      tg.HapticFeedback.notificationOccurred("success");
      notify(`در صف ارسال قرار گرفت (${res.total} کاربر). نتیجه در لاگ ادمین ثبت می‌شود.`);
      document.getElementById("broadcast-all-text").value = "";
    } catch (e) { notify("⚠️ " + e.message); }
  };
}

function adminConfigLinkBox(link) {
  if (!link) return `<div class="hint-text" style="margin:4px 0 0">لینکی ثبت نشده.</div>`;
  return `
    <div class="admin-list-row-main" style="direction:ltr;text-align:left;font-family:var(--font-mono);font-size:12px;word-break:break-all;white-space:normal;user-select:all;margin-top:4px">${escHtml(link)}</div>
    <button class="btn outline small" data-copy-link="${escHtml(link)}" style="width:auto;margin-top:6px">📋 کپی لینک</button>
  `;
}

async function renderAdminUserDetail(body) {
  const { telegramId } = adminUserView;
  const [u, bankConfigs, customConfigs, refs] = await Promise.all([
    api(`/api/admin/users/${telegramId}`),
    api(`/api/admin/users/${telegramId}/configs`).catch(() => []),
    api(`/api/admin/users/${telegramId}/custom-configs`).catch(() => []),
    api(`/api/admin/users/${telegramId}/referrals`).catch(() => ({ items: [], total: 0, pending_bonus_count: 0, bonus_amount: 0 })),
  ]);

  const statusLine = `<span class="badge ${USER_STATUS_BADGE_CLASS[u.status]}">${USER_STATUS_LABEL[u.status]}</span>`;

  const ordersHtml = u.orders.length === 0
    ? `<div class="hint-text" style="margin:0">هیچ سفارشی ثبت نکرده.</div>`
    : u.orders.map((o) => `
      <div class="admin-list-row">
        <div class="admin-list-row-main">
          <span>${escHtml(o.product_name || "نامشخص")} — ${fmt(o.final_price ?? o.base_price ?? 0)} تومان</span>
          <span class="hint-text" style="margin:0">#${o.id} · ${o.created_at ? toJalaliStr(o.created_at, true) : ""}${o.config_link ? " · دارای کانفیگ" : ""}</span>
        </div>
        <div class="admin-list-row-actions">
          <span class="badge ${o.status === "approved" ? "approved" : o.status === "pending" ? "pending" : "rejected"}">${o.status === "approved" ? "تاییدشده" : o.status === "pending" ? "در انتظار" : "ردشده"}</span>
        </div>
      </div>
    `).join("");

  const topupsHtml = u.topups.length === 0
    ? `<div class="hint-text" style="margin:0">هیچ شارژ کیف‌پولی ثبت نکرده.</div>`
    : u.topups.map((t) => `
      <div class="admin-list-row">
        <div class="admin-list-row-main">
          <span>${fmt(t.amount)} تومان</span>
          <span class="hint-text" style="margin:0">${t.created_at ? toJalaliStr(t.created_at, true) : ""}</span>
        </div>
        <div class="admin-list-row-actions">
          <span class="badge ${t.status === "approved" ? "approved" : t.status === "pending" ? "pending" : "rejected"}">${t.status === "approved" ? "تاییدشده" : t.status === "pending" ? "در انتظار" : "ردشده"}</span>
        </div>
      </div>
    `).join("");

  const referralsHtml = (refs.suspended ? `<div class="hint-text" style="margin:0 0 8px">⛔️ پاداش رفرال این کاربر به‌خاطر تشخیص تقلب متوقف شده است.</div>` : "")
    + (refs.pending_bonus_count > 0 && refs.bonus_amount > 0
      ? `<div class="hint-text" style="margin:0 0 8px">${fmt(refs.pending_bonus_count)} زیرمجموعه پاداش دعوت دریافت نکرده‌اند (هرکدام ${fmt(refs.bonus_amount)} تومان)</div><button class="btn small" id="detail-pay-pending-refs" style="width:auto;margin-bottom:8px">💰 پرداخت پاداش‌های پرداخت‌نشده</button>`
      : "")
    + (refs.items.length === 0
      ? `<div class="hint-text" style="margin:0">زیرمجموعه‌ای ندارد.</div>`
      : refs.items.map((r) => `
      <div class="admin-list-row">
        <div class="admin-list-row-main">
          <span>${escHtml(r.username ? "@" + r.username : (r.first_name || "نامشخص"))} · <span class="mono">${r.telegram_id}</span></span>
          <span class="hint-text" style="margin:0">${r.joined_at ? toJalaliStr(r.joined_at, true) : ""} · ${fmt(r.approved_orders)} خرید</span>
        </div>
        <div class="admin-list-row-actions">
          <span class="badge ${r.bonus_given ? "approved" : "pending"}">${r.bonus_given ? "پاداش پرداخت شد" : "پاداش پرداخت نشده"}</span>
        </div>
      </div>
    `).join(""));

  const bankConfigsHtml = bankConfigs.length === 0
    ? `<div class="hint-text" style="margin:0">هیچ کانفیگ بانکی‌ای برای این کاربر ثبت نشده.</div>`
    : bankConfigs.map((c) => `
      <div class="admin-list-row" data-bank-config-row="${c.id}" style="flex-direction:column;align-items:stretch;gap:6px">
        <div class="admin-list-row-main">
          <span>${escHtml(c.product_name)}${c.order_id ? " · سفارش #" + c.order_id : ""}</span>
          <span class="hint-text" style="margin:0">${c.assigned_at ? toJalaliStr(c.assigned_at, true) : ""}</span>
        </div>
        <span class="badge ${c.is_disabled ? "rejected" : "approved"}" style="width:fit-content">${c.is_disabled ? "غیرفعال" : "فعال"}</span>
        ${adminConfigLinkBox(c.link)}
        ${c.last_activity ? `<div class="hint-text" style="margin:0">🕘 آخرین فعالیت: ${escHtml(c.last_activity.details || c.last_activity.action || "ثبت‌شده")} · ${c.last_activity.created_at ? toJalaliStr(c.last_activity.created_at, true) : ""}</div>` : `<div class="hint-text" style="margin:0">🕘 هنوز فعالیتی برای این کانفیگ ثبت نشده.</div>`}
        <div class="admin-list-row-actions" style="margin-top:4px">
          <button class="btn outline small" data-bank-activity="${c.id}" style="width:auto">📋 جزئیات فعالیت</button>
          <button class="btn ${c.is_disabled ? "" : "outline"} small" data-bank-toggle="${c.id}" data-bank-disabled="${c.is_disabled ? 1 : 0}" style="width:auto">${c.is_disabled ? "✅ فعال کردن" : "⛔️ غیرفعال کردن"}</button>
          <button class="btn outline small" data-bank-delete="${c.id}" style="width:auto">🗑 حذف</button>
        </div>
      </div>
    `).join("");

  const customConfigsHtml = customConfigs.length === 0
    ? `<div class="hint-text" style="margin:0">هیچ سرویس مستقیم-پنلی برای این کاربر ثبت نشده.</div>`
    : customConfigs.map((c) => `
      <div class="admin-list-row" data-custom-config-row="${c.id}" style="flex-direction:column;align-items:stretch;gap:6px">
        <div class="admin-list-row-main">
          <span>${escHtml(c.display_name)}${c.is_test ? " (تست)" : ""}</span>
          <span class="hint-text" style="margin:0">${c.volume_gb} گیگ / ${c.duration_days} روز</span>
        </div>
        <span class="badge ${c.enabled ? "approved" : "rejected"}" style="width:fit-content">${c.enabled ? "فعال" : "غیرفعال"}</span>
        ${adminConfigLinkBox(c.subscription_url)}
        ${c.is_test ? "" : `
        <div class="admin-list-row-actions" style="margin-top:4px">
          <button class="btn ${c.enabled ? "outline" : ""} small" data-custom-toggle="${c.id}" data-custom-enabled="${c.enabled ? 1 : 0}" style="width:auto">${c.enabled ? "⛔️ غیرفعال کردن" : "✅ فعال کردن"}</button>
          <button class="btn outline small" data-custom-delete="${c.id}" style="width:auto">🗑 حذف</button>
        </div>`}
      </div>
    `).join("");

  body.innerHTML = `
    <button class="btn outline small" id="back-to-user-list" style="width:auto;margin-bottom:12px">→ بازگشت به لیست کاربران</button>

    <div class="card">
      <div class="eyebrow" style="margin-top:0">${escHtml(u.first_name || "بدون نام")}${u.username ? " (@" + escHtml(u.username) + ")" : ""}</div>
      <div class="stat-row"><span>🆔 آیدی عددی</span><span>${u.telegram_id}</span></div>
      <div class="stat-row"><span>📅 تاریخ عضویت</span><span>${u.joined_at ? toJalaliStr(u.joined_at) : "---"}</span></div>
      <div class="stat-row"><span>👛 موجودی کیف‌پول</span><span>${fmt(u.wallet_credit)} تومان</span></div>
      <div class="stat-row"><span>وضعیت سرویس</span>${statusLine}</div>
      <button class="btn ${u.is_blocked ? "" : "outline"} small" id="toggle-block-btn" style="width:auto;margin-top:10px">
        ${u.is_blocked ? "✅ رفع بلاک کاربر" : "⛔️ بلاک‌کردن کاربر"}
      </button>
    </div>

    <div class="card">
      <div class="eyebrow" style="margin-top:0">✏️ تغییر موجودی کیف‌پول</div>
      <input class="input" id="detail-wallet-amount" type="number" placeholder="مثال: 50000 یا -20000" style="margin-bottom:8px" />
      <button class="btn small" id="detail-wallet-save" style="width:auto">💾 اعمال تغییر</button>
    </div>

    <div class="card">
      <div class="eyebrow" style="margin-top:0">🧾 لاگ تغییرات موجودی کیف‌پول</div>
      ${walletTxListHtml(u.wallet_transactions)}
    </div>

    <div class="card">
      <div class="eyebrow" style="margin-top:0">✉️ ارسال پیام مستقیم</div>
      <textarea class="input" id="detail-message-text" rows="2" placeholder="متن پیام..." style="margin-bottom:8px;resize:vertical"></textarea>
      <button class="btn small" id="detail-message-send" style="width:auto">ارسال پیام</button>
    </div>

    <div class="eyebrow">👥 زیرمجموعه‌ها (${fmt(refs.total)})</div>
    <div class="card">${referralsHtml}</div>

    <div class="eyebrow">🔗 لینک‌های اشتراک (بانک محصول)</div>
    <div class="card">${bankConfigsHtml}</div>

    <div class="eyebrow">🛠 سرویس‌های مستقیم-پنل</div>
    <div class="card">${customConfigsHtml}</div>

    <div class="eyebrow">🧾 تاریخچه سفارش‌ها</div>
    <div class="card">${ordersHtml}</div>

    <div class="eyebrow">💳 تاریخچه شارژ کیف‌پول</div>
    <div class="card">${topupsHtml}</div>
  `;

  const payRefsBtn = document.getElementById("detail-pay-pending-refs");
  if (payRefsBtn) {
    payRefsBtn.onclick = async () => {
      try {
        const r = await api(`/api/admin/users/${telegramId}/referrals/pay-pending`, { method: "POST" });
        tg.HapticFeedback.notificationOccurred("success");
        notify(`${fmt(r.total)} تومان پاداش دعوت پرداخت شد.`);
        renderAdminUserDetail(body);
      } catch (e) { notify("⚠️ " + e.message); }
    };
  }

  document.querySelectorAll("[data-copy-link]").forEach((btn) => {
    btn.onclick = () => {
      navigator.clipboard.writeText(btn.dataset.copyLink);
      tg.HapticFeedback.notificationOccurred("success");
      notify("لینک کپی شد.");
    };
  });

  document.querySelectorAll("[data-bank-activity]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const rows = await api(`/api/admin/user-configs/${btn.dataset.bankActivity}/activity`);
        const html = rows.length ? rows.map((a) => `<div style="padding:8px 0;border-bottom:1px solid var(--border)"><b>${escHtml(a.details || a.action || "فعالیت")}</b><div class="hint-text" style="margin:3px 0 0">${a.created_at ? toJalaliStr(a.created_at, true) : ""}</div></div>`).join("") : `<div class="hint-text">فعالیتی ثبت نشده.</div>`;
        openModal("📋 جزئیات فعالیت کانفیگ", `<div>${html}</div>`);
      } catch (e) { notify("⚠️ " + e.message); }
    };
  });

  document.querySelectorAll("[data-bank-toggle]").forEach((btn) => {
    btn.onclick = async () => {
      const id = btn.dataset.bankToggle;
      const disabled = btn.dataset.bankDisabled !== "1";
      try {
        await api(`/api/admin/user-configs/${id}/disable`, { method: "POST", body: JSON.stringify({ disabled }) });
        tg.HapticFeedback.notificationOccurred("success");
        notify(disabled ? "کانفیگ غیرفعال شد." : "کانفیگ فعال شد.");
        renderAdminUserDetail(body);
      } catch (e) { notify("⚠️ " + e.message); }
    };
  });

  document.querySelectorAll("[data-bank-delete]").forEach((btn) => {
    btn.onclick = async () => {
      if (!confirm("این کانفیگ برای همیشه حذف می‌شود. ادامه می‌دهید؟")) return;
      try {
        await api(`/api/admin/user-configs/${btn.dataset.bankDelete}`, { method: "DELETE" });
        tg.HapticFeedback.notificationOccurred("success");
        notify("کانفیگ حذف شد.");
        renderAdminUserDetail(body);
      } catch (e) { notify("⚠️ " + e.message); }
    };
  });

  document.querySelectorAll("[data-custom-toggle]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/admin/custom-configs/${btn.dataset.customToggle}/toggle`, { method: "POST" });
        tg.HapticFeedback.notificationOccurred("success");
        notify("انجام شد.");
        renderAdminUserDetail(body);
      } catch (e) { notify("⚠️ " + e.message); }
    };
  });

  document.querySelectorAll("[data-custom-delete]").forEach((btn) => {
    btn.onclick = async () => {
      if (!confirm("این سرویس برای همیشه حذف می‌شود (در صورت اتصال به پنل، از پنل هم حذف می‌شود). ادامه می‌دهید؟")) return;
      try {
        await api(`/api/admin/custom-configs/${btn.dataset.customDelete}`, { method: "DELETE" });
        tg.HapticFeedback.notificationOccurred("success");
        notify("سرویس حذف شد.");
        renderAdminUserDetail(body);
      } catch (e) { notify("⚠️ " + e.message); }
    };
  });

  document.getElementById("back-to-user-list").onclick = () => {
    adminUserView = adminUserView.returnTo || { level: "list", filter: "all", query: "" };
    renderAdminUsersSection();
  };

  document.getElementById("toggle-block-btn").onclick = async () => {
    const willBlock = !u.is_blocked;
    if (willBlock && !confirm("این کاربر بلاک شود؟ دیگر نمی‌تواند از بات یا فروشگاه استفاده کند.")) return;
    try {
      await api(`/api/admin/users/${telegramId}/block`, { method: "POST", body: JSON.stringify({ blocked: willBlock }) });
      tg.HapticFeedback.notificationOccurred("success");
      notify(willBlock ? "کاربر بلاک شد." : "بلاک کاربر برداشته شد.");
      renderAdminUsersSection();
    } catch (e) { notify("⚠️ " + e.message); }
  };

  document.getElementById("detail-wallet-save").onclick = async () => {
    const amountRaw = document.getElementById("detail-wallet-amount").value.trim();
    const amount = Number(amountRaw);
    if (!amountRaw || isNaN(amount) || amount === 0) { notify("مبلغ باید عددی غیرصفر باشد."); return; }
    try {
      const res = await api("/api/admin/wallet/adjust", {
        method: "POST",
        body: JSON.stringify({ telegram_id: telegramId, amount }),
      });
      tg.HapticFeedback.notificationOccurred("success");
      notify(`موجودی به ${fmt(res.new_balance)} تومان تغییر کرد.`);
      renderAdminUsersSection();
    } catch (e) { notify("⚠️ " + e.message); }
  };

  document.getElementById("detail-message-send").onclick = async () => {
    const text = document.getElementById("detail-message-text").value.trim();
    if (!text) { notify("متن پیام را وارد کن."); return; }
    try {
      await api(`/api/admin/users/${telegramId}/message`, { method: "POST", body: JSON.stringify({ text }) });
      tg.HapticFeedback.notificationOccurred("success");
      notify("پیام ارسال شد.");
      document.getElementById("detail-message-text").value = "";
    } catch (e) { notify("⚠️ " + e.message); }
  };
}

// ---------------------------------------------------------------------------
// تب مدیریت > لاگ فعالیت ادمین
// ---------------------------------------------------------------------------

const ADMIN_ACTION_LABELS = {
  wallet_adjust: "✏️ تغییر موجودی کیف‌پول",
  product_price_edit: "💲 ویرایش قیمت محصول",
  product_server_edit: "🔌 تغییر سرور/اینباند محصول",
  product_volume_edit: "📶 تغییر حجم محصول",
  order_approve: "✅ تایید سفارش",
  order_reject: "❌ رد سفارش",
  topup_approve: "✅ تایید شارژ کیف‌پول",
  topup_reject: "❌ رد شارژ کیف‌پول",
  admin_add: "➕ افزودن ادمین",
  admin_remove: "➖ حذف ادمین",
  admin_role_change: "🔄 تغییر نقش ادمین",
  card_change: "💳 تغییر شماره کارت",
  plisio_key_change: "🪙 تغییر کلید کریپتو (Plisio)",
  abangateway_key_change: "💳 تغییر کلید آبان گیت‌وی",
  blupal_key_change: "💳 تغییر کلید بلوپال",
  noapay_key_change: "⭐ تغییر تنظیمات NoapayBot",
  noapay_toggle: "⭐ تغییر وضعیت NoapayBot",
  extra_gateway_setting: "💠 تغییر تنظیمات درگاه پرداخت",
  extra_gateway_toggle: "💠 تغییر وضعیت درگاه پرداخت",
  backup_create: "🗄 دریافت بکاپ",
  backup_restore: "♻️ بازیابی بکاپ",
  factory_reset: "🏭 بازگشت به حالت کارخانه",
  category_add: "📂 افزودن دسته‌بندی",
  category_toggle: "📂 تغییر وضعیت دسته‌بندی",
  category_delete: "🗑 حذف دسته‌بندی",
  product_add: "📦 افزودن محصول",
  product_toggle: "📦 تغییر وضعیت محصول",
  product_delete: "🗑 حذف محصول",
  discount_add: "🎟 افزودن کد تخفیف",
  discount_toggle: "🎟 تغییر وضعیت کد تخفیف",
  discount_delete: "🗑 حذف کد تخفیف",
  broadcast: "📢 ارسال پیام همگانی",
  broadcast_expired: "📢 پیام گروهی به کاربران منقضی‌شده",
  user_message: "✉️ پیام مستقیم به کاربر",
};

let adminLogSelectedId = "";

function _renderAdminLogRows(logs) {
  if (logs.length === 0) return `<div class="hint-text" style="margin:0">هنوز رخدادی برای این ادمین ثبت نشده.</div>`;
  return logs.map((l) => `
    <div class="admin-list-row">
      <div class="admin-list-row-main">
        <span>${ADMIN_ACTION_LABELS[l.action] || l.action}</span>
        <span class="hint-text" style="margin:0">${escHtml(l.details)}</span>
        <span class="hint-text" style="margin:0">👤 ${escHtml(l.admin_name)} (${l.admin_id}) · ${toJalaliStr(l.created_at, true)}</span>
      </div>
    </div>
  `).join("");
}

async function searchAdminLogById() {
  const input = document.getElementById("adminlog-id-input");
  const resultsBox = document.getElementById("adminlog-results");
  const id = (input.value || "").trim();
  if (!id || !/^\d+$/.test(id)) {
    resultsBox.innerHTML = `<div class="hint-text" style="margin:0">لطفاً آیدی عددی ادمین را وارد کن.</div>`;
    return;
  }
  adminLogSelectedId = id;
  resultsBox.innerHTML = skeleton(3);
  try {
    const data = await api(`/api/admin/logs?limit=100&offset=0&admin_id=${id}`);
    resultsBox.innerHTML = `
      <div class="card" style="margin-top:10px">
        ${_renderAdminLogRows(data.logs)}
      </div>
      ${data.total > data.logs.length ? `<p class="hint-text" style="text-align:center">${data.logs.length} از ${data.total} رخداد نمایش داده شد.</p>` : ""}
    `;
  } catch (e) {
    resultsBox.innerHTML = errorState(e.message);
  }
}

async function renderAdminLogSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(4);
  try {
    const adminsData = await api("/api/admin/logs/admins");
    const admins = adminsData.admins || [];
    body.innerHTML = `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">📜 لاگ فعالیت ادمین</div>
        <p class="hint-text">تایید/رد سفارش و شارژ کیف‌پول، تغییر موجودی، مدیریت ادمین‌ها، محصولات، بکاپ و سایر اقدامات هر ادمین اینجا با آیدی عددی همان ادمین ثبت و نمایش داده می‌شود.</p>
        <div style="display:flex;gap:6px;margin-top:8px">
          <input type="text" inputmode="numeric" id="adminlog-id-input" placeholder="آیدی عددی ادمین را وارد کن" value="${escHtml(adminLogSelectedId)}" style="flex:1" />
          <button class="btn small" id="adminlog-search-btn" style="width:auto">جستجو</button>
        </div>
        ${admins.length ? `
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:10px">
            ${admins.map((a) => `<button class="btn small outline adminlog-chip" data-admin-id="${a.telegram_id}" style="width:auto">${escHtml(a.name) || a.telegram_id} (${a.telegram_id})</button>`).join("")}
          </div>
        ` : ""}
      </div>
      <div id="adminlog-results">
        ${adminLogSelectedId ? "" : `<div class="card"><div class="hint-text" style="margin:0">برای مشاهده‌ی لاگ، آیدی عددی یک ادمین را وارد کن یا از لیست بالا انتخاب کن.</div></div>`}
      </div>
    `;
    document.getElementById("adminlog-search-btn").addEventListener("click", searchAdminLogById);
    document.getElementById("adminlog-id-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") searchAdminLogById();
    });
    document.querySelectorAll(".adminlog-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("adminlog-id-input").value = btn.dataset.adminId;
        searchAdminLogById();
      });
    });
    if (adminLogSelectedId) await searchAdminLogById();
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > بکاپ و بازیابی (فقط مالک اصلی)
// ---------------------------------------------------------------------------

async function downloadAdminBackup() {
  const btn = document.getElementById("admin-backup-create-btn");
  const status = document.getElementById("admin-backup-status");
  if (btn) btn.disabled = true;
  status.innerHTML = `<span class="hint-text">⏳ در حال آماده‌سازی و ارسال بکاپ به چت بات...</span>`;
  try {
    const result = await api("/api/admin/backup/create", { method: "POST" });
    status.innerHTML = `<span class="hint-text">✅ بکاپ (${escHtml(result.filename)}) به چت بات ارسال شد. برای دریافت فایل، چت بات خودت را در تلگرام باز کن.</span>`;
  } catch (e) {
    status.innerHTML = errorState(e.message);
  } finally {
    if (btn) btn.disabled = false;
  }
}

let adminRestorePendingFile = null;

function renderAdminRestoreUploadUI() {
  const status = document.getElementById("admin-restore-status");
  const fileInput = document.getElementById("admin-restore-file");
  if (!adminRestorePendingFile) {
    status.innerHTML = "";
    if (fileInput) fileInput.style.display = "";
    return;
  }
  if (fileInput) fileInput.style.display = "none";
  const sizeMb = (adminRestorePendingFile.size / (1024 * 1024)).toFixed(1);
  status.innerHTML = `
    <div class="card" style="margin-top:0">
      <p class="hint-text" style="margin:0 0 8px">📦 فایل انتخاب‌شده: ${escHtml(adminRestorePendingFile.name)} (${sizeMb} مگابایت)</p>
      <p class="hint-text" style="margin:0 0 10px">⚠️ با تایید، دیتابیس فعلی جایگزین می‌شود (یک نسخه از وضعیت فعلی هم قبلش ذخیره می‌شود).</p>
      <div style="display:flex;gap:8px">
        <button class="btn small" id="admin-restore-confirm-btn" style="width:auto">✅ تایید و جایگزینی</button>
        <button class="btn small outline" id="admin-restore-cancel-btn" style="width:auto">❌ انصراف</button>
      </div>
    </div>
  `;
  document.getElementById("admin-restore-confirm-btn").onclick = confirmAdminRestore;
  document.getElementById("admin-restore-cancel-btn").onclick = cancelAdminRestore;
}

function cancelAdminRestore() {
  adminRestorePendingFile = null;
  const fileInput = document.getElementById("admin-restore-file");
  if (fileInput) fileInput.value = "";
  renderAdminRestoreUploadUI();
}

async function confirmAdminRestore() {
  const file = adminRestorePendingFile;
  const status = document.getElementById("admin-restore-status");
  if (!file) return;
  status.innerHTML = `<span class="hint-text">⏳ در حال بازیابی...</span>`;
  try {
    const formData = new FormData();
    formData.append("file", file);
    const result = await apiUpload("/api/admin/backup/restore", formData);
    adminRestorePendingFile = null;
    status.innerHTML = `<span class="hint-text">✅ دیتابیس با موفقیت بازیابی شد. نسخه‌ی قبلی هم به‌عنوان «${escHtml(result.pre_restore_backup)}» کنار دیتابیس ذخیره شد. صفحه را رفرش کن.</span>`;
    const fileInput = document.getElementById("admin-restore-file");
    if (fileInput) { fileInput.value = ""; fileInput.style.display = ""; }
  } catch (e) {
    status.innerHTML = errorState(e.message);
  }
}

function selectAdminRestoreFile(file) {
  if (!file) return;
  if (!/\.(db|sqlite|sqlite3)$/i.test(file.name)) {
    document.getElementById("admin-restore-status").innerHTML = errorState("فایل باید پسوند .db یا .sqlite داشته باشد.");
    return;
  }
  adminRestorePendingFile = file;
  renderAdminRestoreUploadUI();
}

async function renderAdminBackupSection() {
  adminRestorePendingFile = null;
  const body = document.getElementById("admin-section-body");
  body.innerHTML = `
    <div class="card">
      <div class="eyebrow" style="margin-top:0">📥 دریافت بکاپ فوری</div>
      <p class="hint-text">یک نسخه‌ی کامل از دیتابیس فعلی همین الان ساخته و به چت بات ارسال می‌شود.</p>
      <button class="btn" id="admin-backup-create-btn">📥 دریافت بکاپ فوری</button>
      <div id="admin-backup-status" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="eyebrow" style="margin-top:0">♻️ بازیابی از فایل بکاپ</div>
      <p class="hint-text">⚠️ با آپلود یک فایل بکاپ (.db)، دیتابیس فعلی کامل با آن جایگزین می‌شود. این کار قابل بازگشت نیست مگر با بکاپ دیگری. قبل از جایگزینی، یک نسخه‌ی ایمن از وضعیت فعلی هم خودکار ذخیره می‌شود.</p>
      <input type="file" id="admin-restore-file" accept=".db,.sqlite,.sqlite3" style="margin-bottom:10px" />
      <div id="admin-restore-status"></div>
    </div>
    <div class="card" style="border-color:#e11d48">
      <div class="eyebrow" style="margin-top:0">🏭 بازگشت به حالت کارخانه</div>
      <p class="hint-text">همه‌ی داده‌ی این بات (کاربرها، سفارش‌ها، محصولات، کیف پول، تیکت‌ها، تنظیمات و ...) پاک می‌شود؛ دقیقاً مثل روز اول نصب. فقط حساب خودت به‌عنوان owner باقی می‌ماند. نماینده‌های زیرمجموعه‌ی این بات دست‌نخورده می‌مانند. قبل از پاک‌سازی یک بکاپ ایمنی خودکار گرفته می‌شود.</p>
      <button class="btn" id="admin-factory-reset-open-btn" style="background:#e11d48">بازگشت به حالت کارخانه...</button>
      <div id="admin-factory-reset-status" style="margin-top:10px"></div>
    </div>
  `;
  document.getElementById("admin-backup-create-btn").onclick = downloadAdminBackup;
  document.getElementById("admin-restore-file").onchange = (e) => {
    const file = e.target.files[0];
    selectAdminRestoreFile(file);
  };
  document.getElementById("admin-factory-reset-open-btn").onclick = () => { adminFactoryResetStep = 1; renderAdminFactoryResetUI(); };
}

let adminFactoryResetStep = 0;

function renderAdminFactoryResetUI() {
  const status = document.getElementById("admin-factory-reset-status");
  if (!status) return;
  if (adminFactoryResetStep === 0) { status.innerHTML = ""; return; }
  if (adminFactoryResetStep === 1) {
    status.innerHTML = `
      <div class="card" style="margin-top:0">
        <p class="hint-text" style="margin:0 0 10px">⚠️ مرحله ۱: این کار همه‌ی داده‌ی این بات را برای همیشه پاک می‌کند. مطمئنی؟</p>
        <div style="display:flex;gap:8px">
          <button class="btn small" id="admin-factory-reset-step1-btn" style="width:auto">بله، ادامه بده</button>
          <button class="btn small outline" id="admin-factory-reset-cancel-btn" style="width:auto">انصراف</button>
        </div>
      </div>`;
    document.getElementById("admin-factory-reset-step1-btn").onclick = () => { adminFactoryResetStep = 2; renderAdminFactoryResetUI(); };
    document.getElementById("admin-factory-reset-cancel-btn").onclick = () => { adminFactoryResetStep = 0; renderAdminFactoryResetUI(); };
    return;
  }
  status.innerHTML = `
    <div class="card" style="margin-top:0">
      <p class="hint-text" style="margin:0 0 10px">⚠️ مرحله ۲ (نهایی): برای تایید، عبارت <strong>RESET</strong> رو دقیقاً تایپ کن.</p>
      <input type="text" id="admin-factory-reset-confirm-input" placeholder="RESET" style="margin-bottom:10px" />
      <div style="display:flex;gap:8px">
        <button class="btn small" id="admin-factory-reset-final-btn" style="width:auto">✅ تایید نهایی و پاک‌سازی</button>
        <button class="btn small outline" id="admin-factory-reset-cancel-btn2" style="width:auto">انصراف</button>
      </div>
      <div id="admin-factory-reset-final-status" style="margin-top:10px"></div>
    </div>`;
  document.getElementById("admin-factory-reset-cancel-btn2").onclick = () => { adminFactoryResetStep = 0; renderAdminFactoryResetUI(); };
  document.getElementById("admin-factory-reset-final-btn").onclick = async () => {
    const phrase = document.getElementById("admin-factory-reset-confirm-input").value.trim();
    const finalStatus = document.getElementById("admin-factory-reset-final-status");
    if (phrase.toUpperCase() !== "RESET") {
      finalStatus.innerHTML = errorState("عبارت را دقیقاً RESET وارد کن.");
      return;
    }
    finalStatus.innerHTML = `<span class="hint-text">⏳ در حال پاک‌سازی...</span>`;
    try {
      const formData = new FormData();
      formData.append("confirm_phrase", phrase);
      const result = await apiUpload("/api/admin/factory-reset", formData);
      adminFactoryResetStep = 0;
      finalStatus.innerHTML = `<span class="hint-text">✅ بات به حالت کارخانه بازگشت.${result.safety_backup ? ` بکاپ قبل از پاک‌سازی: «${escHtml(result.safety_backup)}».` : ""} صفحه را رفرش کن.</span>`;
    } catch (e) {
      finalStatus.innerHTML = errorState(e.message);
    }
  };
}

// ---------------------------------------------------------------------------
// تب مدیریت > فروش (رفرال / گردونه شانس / یادآوری تمدید / کدهای تخفیف)
// ---------------------------------------------------------------------------

async function renderAdminSalesSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(4);
  try {
    const [referral, wheel, renewal, volumeRem, connectAlert, earlyRenewal, discounts, allProducts, allCategories] = await Promise.all([
      api("/api/admin/settings/referral"),
      api("/api/admin/settings/wheel"),
      api("/api/admin/settings/renewal"),
      api("/api/admin/settings/volume-reminder"),
      api("/api/admin/settings/connect-alert"),
      api("/api/admin/settings/early-renewal-discount"),
      api("/api/admin/discounts"),
      api("/api/admin/products/all").catch(() => []),
      api("/api/admin/categories").catch(() => []),
    ]);

    const eligibleProducts = (allProducts || []).filter((p) => p.is_auto_provision && p.provision_server_id);
    const fcProductOptions = eligibleProducts
      .map((p) => `<option value="${p.id}" ${referral.free_config_product_id === p.id ? "selected" : ""}>${p.name} (${p.category_name})${p.is_active ? "" : " - غیرفعال"}</option>`)
      .join("");

    body.innerHTML = `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">🤝 زیرمجموعه‌گیری (رفرال) — سه مدل مستقل</div>
        <p class="hint-text">هر کدام از این سه مدل جدا فعال/غیرفعال می‌شود و هم‌زمان می‌توانند فعال باشند.</p>

        <div class="eyebrow" style="margin-top:14px">① پورسانت درصدی از خرید</div>
        <p class="hint-text">وقتی کاربری با لینک دعوت یکی دیگه وارد بشه و اولین خریدش تایید بشه، درصدی از خریدش به‌عنوان اعتبار کیف‌پول به دعوت‌کننده تعلق می‌گیره.</p>
        <div class="field-switch-row">
          <span>فعال باشد</span>
          <label class="switch"><input type="checkbox" id="ref-enabled" ${referral.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">درصد پاداش دعوت‌کننده از هر خرید زیرمجموعه (۰ تا ۱۰۰)</label>
        <input class="input" id="ref-percent" type="number" placeholder="مثال: 10" value="${referral.percent}" style="margin-bottom:10px" />
        <label class="field-label">سقف تعداد نفراتی که پورسانت خریدشان تعلق می‌گیرد (۰ = نامحدود)</label>
        <input class="input" id="ref-commission-max" type="number" placeholder="مثال: 5" value="${referral.commission_max_count}" style="margin-bottom:4px" />

        <div class="eyebrow" style="margin-top:18px">② کانفیگ رایگان با تعداد دعوت مشخص</div>
        <p class="hint-text">با رسیدن تعداد کل دعوت‌شده‌ها (بدون نیاز به خرید آن‌ها) به یک آستانه، محصول انتخابی به‌صورت خودکار روی پنل ساخته و برای دعوت‌کننده ارسال می‌شود.</p>
        <div class="field-switch-row">
          <span>فعال باشد</span>
          <label class="switch"><input type="checkbox" id="ref-fc-enabled" ${referral.free_config_enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">تعداد دعوت لازم</label>
        <input class="input" id="ref-fc-threshold" type="number" placeholder="مثال: 10" value="${referral.free_config_threshold}" style="margin-bottom:10px" />
        <label class="field-label">محصول جایزه (فقط محصولات با تحویل خودکار و متصل به پنل)</label>
        <select class="input" id="ref-fc-product" style="margin-bottom:4px">
          <option value="">— انتخاب کنید —</option>
          ${fcProductOptions}
        </select>

        <div class="eyebrow" style="margin-top:18px">③ شارژ ثابت کیف پول به‌ازای هر دعوت</div>
        <p class="hint-text">با ورود هر نفر از طریق لینک دعوت (بدون نیاز به خرید)، مبلغ ثابتی بلافاصله به کیف پول دعوت‌کننده اضافه می‌شود.</p>
        <div class="field-switch-row">
          <span>فعال باشد</span>
          <label class="switch"><input type="checkbox" id="ref-ib-enabled" ${referral.invite_bonus_enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">مبلغ شارژ به‌ازای هر دعوت (تومان)</label>
        <input class="input" id="ref-ib-amount" type="number" placeholder="مثال: 5000" value="${referral.invite_bonus_amount}" style="margin-bottom:10px" />
        <label class="field-label">سقف تعداد دعوت‌های مشمول (۰ = نامحدود)</label>
        <input class="input" id="ref-ib-max" type="number" placeholder="مثال: 10" value="${referral.invite_bonus_max_count}" style="margin-bottom:4px" />

        <div class="field-error" id="ref-error"></div>
        <button class="btn" id="ref-save" style="margin-top:8px">💾 ذخیره همه‌ی تنظیمات رفرال</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🎡 گردونه شانس</div>
        <p class="hint-text">کاربرها با گردوندن این چرخ، شانس بردن کد تخفیف دارن.</p>
        <div class="field-switch-row">
          <span>گردونه شانس فعال باشد</span>
          <label class="switch"><input type="checkbox" id="wheel-enabled" ${wheel.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">مدت اعتبار کد جایزه پس از برد (ساعت)</label>
        <input class="input" id="wheel-expiry" type="number" placeholder="مثال: 24" value="${wheel.expiry_hours}" style="margin-bottom:10px" />
        <label class="field-label">حداقل فاصله‌ی زمانی بین دو چرخش هر کاربر (ساعت)</label>
        <input class="input" id="wheel-cooldown" type="number" placeholder="مثال: 24" value="${wheel.cooldown_hours}" style="margin-bottom:4px" />
        <div class="field-error" id="wheel-error"></div>
        <button class="btn" id="wheel-save" style="margin-top:8px">💾 ذخیره</button>
        <div class="eyebrow">🎁 جوایز گردونه</div>
        <p class="hint-text" id="wheel-total"></p>
        <div id="wheel-prizes-box"></div>
        <div class="field-error" id="wheel-prize-error"></div>
        <label class="field-label">افزودن جایزه</label>
        <select class="input" id="wp-kind" style="margin-bottom:8px"><option value="discount">🎟 کد تخفیف</option><option value="config">🛰 کانفیگ هدیه</option></select>
        <div id="wp-discount-box"><input class="input" id="wp-percent" type="number" placeholder="درصد تخفیف (۱ تا ۱۰۰)" style="margin-bottom:8px" /></div>
        <div id="wp-config-box" style="display:none">
          <input class="input" id="wp-title" type="text" placeholder="نام جایزه" style="margin-bottom:8px" />
          <input class="input" id="wp-prefix" type="text" placeholder="پیشوند نام کاربری (انگلیسی)" value="gift" style="margin-bottom:8px;direction:ltr" />
          <select class="input" id="wp-panel" style="margin-bottom:8px">${(wheel.panels || []).map((x) => `<option value="${x.id}">${escHtml(x.name)}</option>`).join("")}</select>
          <input class="input" id="wp-volume" type="number" placeholder="حجم (مگابایت؛ ۱ گیگ = 1024)" style="margin-bottom:8px" />
          <input class="input" id="wp-hours" type="number" placeholder="مدت (ساعت؛ ۱ روز = 24)" style="margin-bottom:8px" />
        </div>
        <input class="input" id="wp-chance" type="number" step="0.01" placeholder="درصد شانس در هر چرخش (مثلاً 5 یا 2.5)" style="margin-bottom:8px" />
        <button class="btn" id="wp-add">➕ افزودن جایزه</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">⏰ یادآوری تمدید سرویس</div>
        <p class="hint-text">چند روز مانده به اتمام سرویس، به کاربر پیام یادآوری همراه با کد تخفیف تشویقی برای تمدید فرستاده می‌شود.</p>
        <div class="field-switch-row">
          <span>یادآوری تمدید فعال باشد</span>
          <label class="switch"><input type="checkbox" id="ren-enabled" ${renewal.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">چند روز مانده به پایان سرویس، یادآوری ارسال شود</label>
        <input class="input" id="ren-days" type="number" placeholder="مثال: 5" value="${renewal.days_before}" style="margin-bottom:10px" />
        <label class="field-label">درصد تخفیف کد تشویقی تمدید (۰ تا ۱۰۰)</label>
        <input class="input" id="ren-percent" type="number" placeholder="مثال: 20" value="${renewal.discount_percent}" style="margin-bottom:10px" />
        <label class="field-label">مدت اعتبار کد تشویقی (ساعت)</label>
        <input class="input" id="ren-expiry" type="number" placeholder="مثال: 24" value="${renewal.discount_expiry_hours}" style="margin-bottom:4px" />
        <div class="field-error" id="ren-error"></div>
        <button class="btn" id="ren-save" style="margin-top:8px">💾 ذخیره</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🎁 تخفیف تمدید کامل زودهنگام</div>
        <p class="hint-text">وقتی کاربر از «حساب من» بخواهد سرویس ساخته‌شده روی پنل را کامل تمدید کند، اگر تا انقضای واقعی سرویس حداکثر N روز مانده باشد، این تخفیف به‌صورت خودکار و بدون نیاز به کد تخفیف روی قیمت پلن اعمال می‌شود.</p>
        <div class="field-switch-row">
          <span>تخفیف تمدید زودهنگام فعال باشد</span>
          <label class="switch"><input type="checkbox" id="erd-enabled" ${earlyRenewal.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">حداکثر چند روز مانده به انقضا، تخفیف اعمال شود</label>
        <input class="input" id="erd-days" type="number" placeholder="مثال: 5" value="${earlyRenewal.days_before}" style="margin-bottom:10px" />
        <label class="field-label">درصد تخفیف (۱ تا ۱۰۰)</label>
        <input class="input" id="erd-percent" type="number" placeholder="مثال: 10" value="${earlyRenewal.percent}" style="margin-bottom:4px" />
        <div class="field-error" id="erd-error"></div>
        <button class="btn" id="erd-save" style="margin-top:8px">💾 ذخیره</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">📉 یادآوری اتمام حجم</div>
        <p class="hint-text">وقتی حجم مصرفی کاربر به آستانه‌ی تعیین‌شده برسد، پیام یادآوری همراه با کد تخفیف تشویقی برای تمدید فرستاده می‌شود. این یادآوری مستقل از یادآوری تاریخ انقضاست و برای کانفیگ‌های با حجم نامحدود اعمال نمی‌شود.</p>
        <div class="field-switch-row">
          <span>یادآوری اتمام حجم فعال باشد</span>
          <label class="switch"><input type="checkbox" id="vol-enabled" ${volumeRem.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">مبنای آستانه</label>
        <select class="input" id="vol-mode" style="margin-bottom:10px">
          <option value="percent" ${volumeRem.mode === "percent" ? "selected" : ""}>درصد مصرف</option>
          <option value="gb" ${volumeRem.mode === "gb" ? "selected" : ""}>حجم باقی‌مانده (گیگابایت)</option>
        </select>
        <label class="field-label">وقتی چند درصد از حجم مصرف شد (حالت «درصد مصرف»)</label>
        <input class="input" id="vol-percent" type="number" placeholder="مثال: 80" value="${volumeRem.percent}" style="margin-bottom:10px" />
        <label class="field-label">وقتی چند گیگابایت باقی ماند (حالت «حجم باقی‌مانده»)</label>
        <input class="input" id="vol-gb" type="number" step="0.1" placeholder="مثال: 2" value="${volumeRem.gb_left}" style="margin-bottom:10px" />
        <label class="field-label">درصد تخفیف کد تشویقی (۰ تا ۱۰۰)</label>
        <input class="input" id="vol-discount-percent" type="number" placeholder="مثال: 20" value="${volumeRem.discount_percent}" style="margin-bottom:10px" />
        <label class="field-label">مدت اعتبار کد تشویقی (ساعت)</label>
        <input class="input" id="vol-discount-expiry" type="number" placeholder="مثال: 24" value="${volumeRem.discount_expiry_hours}" style="margin-bottom:4px" />
        <div class="field-error" id="vol-error"></div>
        <button class="btn" id="vol-save" style="margin-top:8px">💾 ذخیره</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">📶 هشدار اتصال / عدم‌اتصال به کانفیگ</div>
        <p class="hint-text">چون پنل‌های VPN وضعیت آنلاین/آفلاین لحظه‌ای گزارش نمی‌دهند، «اتصال» از روی شروع مصرف سرویس تشخیص داده می‌شود. در متن پیام‌ها می‌توانید از {used_gb} و {threshold_gb} استفاده کنید.</p>

        <div class="field-switch-row">
          <span>هشدار «متصل شد» فعال باشد</span>
          <label class="switch"><input type="checkbox" id="ca-connect-enabled" ${connectAlert.connect_enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">آستانه‌ی تشخیص اتصال (مگابایت مصرف)</label>
        <input class="input" id="ca-connect-threshold" type="number" step="0.1" placeholder="مثال: 1" value="${connectAlert.connect_threshold_mb}" style="margin-bottom:10px" />
        <label class="field-label">متن پیام هشدار اتصال</label>
        <textarea class="input" id="ca-connect-text" rows="2" style="margin-bottom:14px">${escHtml(connectAlert.connect_text)}</textarea>

        <div class="field-switch-row">
          <span>هشدار «هنوز متصل نشده» فعال باشد</span>
          <label class="switch"><input type="checkbox" id="ca-no-connect-enabled" ${connectAlert.no_connect_enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">چند ساعت بعد از فعال‌سازی سرویس، بدون اتصال بررسی شود</label>
        <input class="input" id="ca-no-connect-hours" type="number" placeholder="مثال: 24" value="${connectAlert.no_connect_hours}" style="margin-bottom:10px" />
        <label class="field-label">آستانه‌ی مصرف برای «بدون اتصال» (مگابایت)</label>
        <input class="input" id="ca-no-connect-threshold" type="number" step="0.1" placeholder="مثال: 1" value="${connectAlert.no_connect_threshold_mb}" style="margin-bottom:10px" />
        <label class="field-label">متن پیام هشدار عدم‌اتصال</label>
        <textarea class="input" id="ca-no-connect-text" rows="2" style="margin-bottom:4px">${escHtml(connectAlert.no_connect_text)}</textarea>
        <div class="field-error" id="ca-error"></div>
        <button class="btn" id="ca-save" style="margin-top:8px">💾 ذخیره</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🏷️ کدهای تخفیف</div>
        <div id="discounts-list">
          ${discounts.length === 0 ? `<div class="hint-text" style="margin:0">هنوز کد تخفیفی ثبت نشده.</div>` : discounts.map((d) => {
            const constraints = [];
            if (d.min_purchase) constraints.push(`حداقل خرید ${fmt(d.min_purchase)} ت`);
            if (d.max_purchase) constraints.push(`حداکثر خرید ${fmt(d.max_purchase)} ت`);
            if (d.max_discount_amount) constraints.push(`سقف تخفیف ${fmt(d.max_discount_amount)} ت`);
            if (d.product_ids && d.product_ids.length) {
              const names = d.product_ids.map((id) => { const p = (allProducts || []).find((x) => x.id === id); return p ? p.name : "#" + id; });
              constraints.push(`مخصوص محصولات: ${names.join("، ")}`);
            } else if (d.product_id) { const p = (allProducts || []).find((x) => x.id === d.product_id); constraints.push(`مخصوص محصول: ${p ? p.name : "#" + d.product_id}`); }
            else if (d.category_id) { const c = (allCategories || []).find((x) => x.id === d.category_id); constraints.push(`مخصوص دسته: ${c ? c.name : "#" + d.category_id}`); }
            if (d.per_user_limit) constraints.push(`هر کاربر ${d.per_user_limit} بار`);
            if (d.first_purchase_only) constraints.push("فقط خرید اول");
            if (d.audience === "normal") constraints.push("فقط کاربران عادی");
            else if (d.audience === "reseller") constraints.push("فقط نمایندگان");
            if (d.expires_at) constraints.push(`انقضا: ${String(d.expires_at).slice(0, 10)}`);
            return `
            <div class="admin-list-row">
              <div class="admin-list-row-main">
                <span style="direction:ltr">${d.code}</span>
                <span class="hint-text" style="margin:0">
                  ${d.percent ? `${d.percent}٪` : `${fmt(d.fixed_amount)} تومان`} ·
                  استفاده: ${d.used_count}${d.max_uses ? "/" + d.max_uses : " (نامحدود)"}
                  ${d.is_active ? "" : "· غیرفعال"}
                </span>
                ${constraints.length ? `<span class="hint-text" style="margin:0;font-size:11px">${constraints.join(" · ")}</span>` : ""}
              </div>
              <div class="admin-list-row-actions">
                <button class="btn small outline" data-toggle-disc="${d.id}">${d.is_active ? "⛔️" : "✅"}</button>
                <button class="btn small outline danger" data-del-disc="${d.id}">🗑️</button>
              </div>
            </div>
          `;}).join("")}
        </div>
        <div style="margin-top:12px;padding-top:12px;border-top:1px solid var(--glass-brd)">
          <div class="eyebrow">افزودن کد تخفیف جدید</div>
          <label class="field-label">کد تخفیف (حروف/عدد انگلیسی، مثال: SUMMER25)</label>
          <input class="input" id="new-disc-code" type="text" placeholder="SUMMER25" style="margin-bottom:10px;direction:ltr;text-align:left" />
          <label class="field-label">درصد تخفیف (اگر می‌خوای درصدی باشه)</label>
          <input class="input" id="new-disc-percent" type="number" placeholder="مثال: 25" style="margin-bottom:10px" />
          <label class="field-label">یا مبلغ ثابت تخفیف به تومان (فقط یکی از این دو را پر کن)</label>
          <input class="input" id="new-disc-fixed" type="number" placeholder="مثال: 50000" style="margin-bottom:10px" />
          <label class="field-label">سقف مبلغ تخفیف (تومان، فقط برای تخفیف درصدی — مثلاً ۲۰٪ تا سقف ۴۰۰۰۰ تومان)</label>
          <input class="input" id="new-disc-maxdiscount" type="number" placeholder="خالی یعنی بدون سقف" style="margin-bottom:10px" />
          <label class="field-label">حداکثر تعداد دفعات استفاده (۰ یعنی نامحدود)</label>
          <input class="input" id="new-disc-maxuses" type="number" placeholder="0" value="0" style="margin-bottom:4px" />
          <label class="field-label">حداقل مبلغ سبد خرید (تومان — خالی یعنی بدون محدودیت)</label>
          <input class="input" id="new-disc-minpurchase" type="number" placeholder="مثال: 100000" style="margin-bottom:10px" />
          <label class="field-label">حداکثر مبلغ سبد خرید (تومان — خالی یعنی بدون محدودیت)</label>
          <input class="input" id="new-disc-maxpurchase" type="number" placeholder="مثال: 1000000" style="margin-bottom:10px" />
          <label class="field-label">محدود به یک محصول یا دسته‌بندی خاص (اختیاری)</label>
          <select class="input" id="new-disc-scope" style="margin-bottom:10px">
            <option value="">🌐 بدون محدودیت (همه‌ی محصولات)</option>
            ${(allCategories || []).length ? `<optgroup label="فقط یک دسته‌بندی خاص">${(allCategories || []).map((c) => `<option value="cat:${c.id}">📁 ${c.name}</option>`).join("")}</optgroup>` : ""}
            ${(allProducts || []).length ? `<optgroup label="فقط یک محصول خاص">${(allProducts || []).map((p) => `<option value="prod:${p.id}">📦 ${p.name}</option>`).join("")}</optgroup>` : ""}
            ${(allProducts || []).length ? `<option value="mprod">🧩 چند محصول خاص (انتخاب زیر)</option>` : ""}
          </select>
          <div id="new-disc-mprod-wrap" style="display:none;margin-bottom:10px;max-height:160px;overflow:auto;border:1px solid var(--glass-brd);border-radius:8px;padding:8px">
            ${(allProducts || []).map((p) => `<label style="display:flex;align-items:center;gap:6px;font-size:13px;padding:4px 0">
              <input type="checkbox" class="new-disc-mprod-item" value="${p.id}"><span>${p.name}</span></label>`).join("")}
          </div>
          <label class="field-label">تاریخ انقضا (اختیاری)</label>
          <input class="input" id="new-disc-expires" type="date" style="margin-bottom:10px" />
          <label class="field-label">سقف استفاده‌ی هر کاربر (خالی یعنی نامحدود)</label>
          <input class="input" id="new-disc-peruser" type="number" min="0" placeholder="مثال: 1" style="margin-bottom:10px" />
          <label class="field-label">قابل استفاده برای</label>
          <select class="input" id="new-disc-audience" style="margin-bottom:10px">
            <option value="all">👥 همه‌ی کاربران</option>
            <option value="normal">🙂 فقط کاربران عادی</option>
            <option value="reseller">🤝 فقط نمایندگان</option>
          </select>
          <div class="field-switch-row">
            <span>فقط برای اولین خرید کاربر</span>
            <label class="switch"><input type="checkbox" id="new-disc-firstonly" /><span class="switch-slider"></span></label>
          </div>
          <div class="field-error" id="new-disc-error"></div>
          <button class="btn" id="new-disc-save" style="margin-top:8px">➕ افزودن کد تخفیف</button>
        </div>
      </div>
    `;

    document.getElementById("ref-save").onclick = async () => {
      const errBox = document.getElementById("ref-error");
      errBox.textContent = "";
      const percentRaw = document.getElementById("ref-percent").value.trim();
      if (percentRaw === "") { errBox.textContent = "درصد پاداش را وارد کن."; return; }
      const percent = Number(percentRaw);
      if (isNaN(percent) || percent < 0 || percent > 100) { errBox.textContent = "درصد باید عددی بین ۰ تا ۱۰۰ باشد."; return; }

      const commissionMax = Number(document.getElementById("ref-commission-max").value.trim() || "0");
      if (isNaN(commissionMax) || commissionMax < 0) { errBox.textContent = "سقف تعداد نفرات نمی‌تواند منفی باشد."; return; }

      const fcEnabled = document.getElementById("ref-fc-enabled").checked;
      const fcThreshold = Number(document.getElementById("ref-fc-threshold").value.trim() || "0");
      const fcProductRaw = document.getElementById("ref-fc-product").value;
      const fcProductId = fcProductRaw ? Number(fcProductRaw) : null;
      if (fcEnabled && (!fcProductId || fcThreshold < 1)) { errBox.textContent = "برای فعال‌سازی کانفیگ رایگان، محصول جایزه و تعداد دعوت معتبر لازم است."; return; }

      const ibEnabled = document.getElementById("ref-ib-enabled").checked;
      const ibAmount = Number(document.getElementById("ref-ib-amount").value.trim() || "0");
      const ibMax = Number(document.getElementById("ref-ib-max").value.trim() || "0");
      if (ibEnabled && ibAmount <= 0) { errBox.textContent = "برای فعال‌سازی شارژ به‌ازای دعوت، مبلغ باید بزرگ‌تر از صفر باشد."; return; }
      if (isNaN(ibAmount) || ibAmount < 0 || isNaN(ibMax) || ibMax < 0) { errBox.textContent = "مقادیر عددی نمی‌توانند منفی باشند."; return; }

      try {
        await api("/api/admin/settings/referral", {
          method: "POST",
          body: JSON.stringify({
            enabled: document.getElementById("ref-enabled").checked,
            percent,
            commission_max_count: commissionMax,
            free_config_enabled: fcEnabled,
            free_config_threshold: fcThreshold,
            free_config_product_id: fcProductId,
            invite_bonus_enabled: ibEnabled,
            invite_bonus_amount: ibAmount,
            invite_bonus_max_count: ibMax,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات رفرال ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };

    document.getElementById("wheel-save").onclick = async () => {
      const errBox = document.getElementById("wheel-error");
      errBox.textContent = "";
      const expiryRaw = document.getElementById("wheel-expiry").value.trim();
      const cooldownRaw = document.getElementById("wheel-cooldown").value.trim();
      if (!expiryRaw || !cooldownRaw) { errBox.textContent = "همه‌ی کادرها باید پر شوند."; return; }
      const expiry = Number(expiryRaw);
      const cooldown = Number(cooldownRaw);
      if (isNaN(expiry) || expiry <= 0) { errBox.textContent = "اعتبار کد جایزه باید عددی بزرگ‌تر از صفر باشد."; return; }
      if (isNaN(cooldown) || cooldown <= 0) { errBox.textContent = "فاصله‌ی بین چرخش‌ها باید عددی بزرگ‌تر از صفر باشد."; return; }
      try {
        await api("/api/admin/settings/wheel", {
          method: "POST",
          body: JSON.stringify({ enabled: document.getElementById("wheel-enabled").checked, expiry_hours: expiry, cooldown_hours: cooldown }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات گردونه شانس ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };

    // جوایز گردونه: همان جدول wheel_prizes که ربات می‌خواند؛ بعد از هر تغییر دوباره از سرور خوانده می‌شود.
    const wpErr = document.getElementById("wheel-prize-error");
    const wpVol = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(2).replace(/\.?0+$/, "")} گیگ` : `${mb} مگابایت`);
    const wpDur = (h) => (h >= 24 && h % 24 === 0 ? `${h / 24} روز` : `${h} ساعت`);
    function renderWheelPrizes(w) {
      document.getElementById("wheel-total").textContent = `مجموع شانس جوایز فعال: ${w.chance_total}٪ (باقی‌مانده = باخت)`;
      const box = document.getElementById("wheel-prizes-box");
      if (!w.prizes.length) { box.innerHTML = '<p class="hint-text">هنوز جایزه‌ای تعریف نشده.</p>'; return; }
      box.innerHTML = w.prizes.map((p) => `
        <div class="card" style="margin-bottom:8px">
          <div><b>${p.is_active ? "🟢" : "🔴"} ${p.kind === "config" ? "🛰 " + escHtml(p.title) : "🎟 کد تخفیف " + p.discount_percent + "٪"}</b></div>
          ${p.kind === "config" ? `<p class="hint-text">${wpVol(p.volume_mb)} / ${wpDur(p.duration_hours)} · پنل: ${escHtml(p.panel_name || "—")} · پیشوند: ${escHtml(p.name_prefix || "")}</p>` : ""}
          <input class="input" type="number" step="0.01" value="${p.chance}" data-wp-chance="${p.id}" style="margin:6px 0" />
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="btn btn-sm" data-wp-save="${p.id}">💾 شانس</button>
            <button class="btn btn-sm" data-wp-toggle="${p.id}">${p.is_active ? "غیرفعال" : "فعال"}</button>
            <button class="btn btn-sm" data-wp-del="${p.id}">🗑 حذف</button>
          </div>
        </div>`).join("");
      const run = async (fn) => {
        wpErr.textContent = "";
        try { await fn(); } catch (e) { wpErr.textContent = e.message; }
        renderWheelPrizes(await api("/api/admin/settings/wheel"));
      };
      box.querySelectorAll("[data-wp-save]").forEach((bt) => (bt.onclick = () => run(() => api(`/api/admin/settings/wheel/prizes/${bt.dataset.wpSave}`, {
        method: "PUT", body: JSON.stringify({ chance: Number(box.querySelector(`[data-wp-chance="${bt.dataset.wpSave}"]`).value) }) }))));
      box.querySelectorAll("[data-wp-toggle]").forEach((bt) => (bt.onclick = () => {
        const pr = w.prizes.find((x) => x.id === Number(bt.dataset.wpToggle));
        return run(() => api(`/api/admin/settings/wheel/prizes/${pr.id}`, { method: "PUT", body: JSON.stringify({ is_active: !pr.is_active }) }));
      }));
      box.querySelectorAll("[data-wp-del]").forEach((bt) => (bt.onclick = () => {
        if (!confirm("این جایزه حذف شود؟")) return;
        return run(() => api(`/api/admin/settings/wheel/prizes/${bt.dataset.wpDel}`, { method: "DELETE" }));
      }));
    }
    renderWheelPrizes(wheel);
    const wpKind = document.getElementById("wp-kind");
    wpKind.onchange = () => {
      document.getElementById("wp-discount-box").style.display = wpKind.value === "discount" ? "" : "none";
      document.getElementById("wp-config-box").style.display = wpKind.value === "config" ? "" : "none";
    };
    document.getElementById("wp-add").onclick = async () => {
      wpErr.textContent = "";
      const chance = Number(document.getElementById("wp-chance").value);
      const payload = wpKind.value === "discount"
        ? { kind: "discount", chance, discount_percent: Number(document.getElementById("wp-percent").value) || 0 }
        : { kind: "config", chance, title: document.getElementById("wp-title").value.trim(),
            name_prefix: document.getElementById("wp-prefix").value.trim(),
            panel_server_id: Number(document.getElementById("wp-panel").value) || 0,
            volume_mb: Number(document.getElementById("wp-volume").value) || 0,
            duration_hours: Number(document.getElementById("wp-hours").value) || 0 };
      try {
        await api("/api/admin/settings/wheel/prizes", { method: "POST", body: JSON.stringify(payload) });
        tg.HapticFeedback.notificationOccurred("success");
        notify("جایزه ساخته شد.");
        renderWheelPrizes(await api("/api/admin/settings/wheel"));
      } catch (e) { wpErr.textContent = e.message; }
    };

    document.getElementById("ren-save").onclick = async () => {
      const errBox = document.getElementById("ren-error");
      errBox.textContent = "";
      const daysRaw = document.getElementById("ren-days").value.trim();
      const percentRaw = document.getElementById("ren-percent").value.trim();
      const expiryRaw = document.getElementById("ren-expiry").value.trim();
      if (!daysRaw || !percentRaw || !expiryRaw) { errBox.textContent = "همه‌ی کادرها باید پر شوند."; return; }
      const days = Number(daysRaw), percent = Number(percentRaw), expiry = Number(expiryRaw);
      if (isNaN(days) || days <= 0) { errBox.textContent = "تعداد روز باید عددی بزرگ‌تر از صفر باشد."; return; }
      if (isNaN(percent) || percent < 0 || percent > 100) { errBox.textContent = "درصد تخفیف باید عددی بین ۰ تا ۱۰۰ باشد."; return; }
      if (isNaN(expiry) || expiry <= 0) { errBox.textContent = "اعتبار کد باید عددی بزرگ‌تر از صفر باشد."; return; }
      try {
        await api("/api/admin/settings/renewal", {
          method: "POST",
          body: JSON.stringify({
            enabled: document.getElementById("ren-enabled").checked,
            days_before: days, discount_percent: percent, discount_expiry_hours: expiry,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات یادآوری تمدید ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };

    document.getElementById("erd-save").onclick = async () => {
      const errBox = document.getElementById("erd-error");
      errBox.textContent = "";
      const daysRaw = document.getElementById("erd-days").value.trim();
      const percentRaw = document.getElementById("erd-percent").value.trim();
      if (!daysRaw || !percentRaw) { errBox.textContent = "همه‌ی کادرها باید پر شوند."; return; }
      const days = Number(daysRaw), percent = Number(percentRaw);
      if (isNaN(days) || days <= 0) { errBox.textContent = "تعداد روز باید عددی بزرگ‌تر از صفر باشد."; return; }
      if (isNaN(percent) || percent <= 0 || percent > 100) { errBox.textContent = "درصد تخفیف باید عددی بین ۱ تا ۱۰۰ باشد."; return; }
      try {
        await api("/api/admin/settings/early-renewal-discount", {
          method: "POST",
          body: JSON.stringify({
            enabled: document.getElementById("erd-enabled").checked,
            days_before: days, percent,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات تخفیف تمدید زودهنگام ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };

    document.getElementById("vol-save").onclick = async () => {
      const errBox = document.getElementById("vol-error");
      errBox.textContent = "";
      const mode = document.getElementById("vol-mode").value;
      const percentRaw = document.getElementById("vol-percent").value.trim();
      const gbRaw = document.getElementById("vol-gb").value.trim();
      const discPercentRaw = document.getElementById("vol-discount-percent").value.trim();
      const discExpiryRaw = document.getElementById("vol-discount-expiry").value.trim();
      if (!percentRaw || !gbRaw || !discPercentRaw || !discExpiryRaw) { errBox.textContent = "همه‌ی کادرها باید پر شوند."; return; }
      const percent = Number(percentRaw), gb = Number(gbRaw);
      const discPercent = Number(discPercentRaw), discExpiry = Number(discExpiryRaw);
      if (isNaN(percent) || percent <= 0 || percent >= 100) { errBox.textContent = "درصد آستانه باید عددی بین ۱ تا ۹۹ باشد."; return; }
      if (isNaN(gb) || gb <= 0) { errBox.textContent = "آستانه‌ی گیگابایت باید عددی بزرگ‌تر از صفر باشد."; return; }
      if (isNaN(discPercent) || discPercent < 0 || discPercent > 100) { errBox.textContent = "درصد تخفیف باید عددی بین ۰ تا ۱۰۰ باشد."; return; }
      if (isNaN(discExpiry) || discExpiry <= 0) { errBox.textContent = "اعتبار کد باید عددی بزرگ‌تر از صفر باشد."; return; }
      try {
        await api("/api/admin/settings/volume-reminder", {
          method: "POST",
          body: JSON.stringify({
            enabled: document.getElementById("vol-enabled").checked,
            mode, percent, gb_left: gb,
            discount_percent: discPercent, discount_expiry_hours: discExpiry,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات یادآوری اتمام حجم ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };

    document.getElementById("ca-save").onclick = async () => {
      const errBox = document.getElementById("ca-error");
      errBox.textContent = "";
      const connectThresholdRaw = document.getElementById("ca-connect-threshold").value.trim();
      const noConnectHoursRaw = document.getElementById("ca-no-connect-hours").value.trim();
      const noConnectThresholdRaw = document.getElementById("ca-no-connect-threshold").value.trim();
      const connectText = document.getElementById("ca-connect-text").value.trim();
      const noConnectText = document.getElementById("ca-no-connect-text").value.trim();
      if (!connectThresholdRaw || !noConnectHoursRaw || !noConnectThresholdRaw) { errBox.textContent = "همه‌ی کادرهای عددی باید پر شوند."; return; }
      const connectThreshold = Number(connectThresholdRaw);
      const noConnectHours = Number(noConnectHoursRaw);
      const noConnectThreshold = Number(noConnectThresholdRaw);
      if (isNaN(connectThreshold) || connectThreshold <= 0) { errBox.textContent = "آستانه‌ی تشخیص اتصال باید عددی بزرگ‌تر از صفر باشد."; return; }
      if (isNaN(noConnectHours) || noConnectHours <= 0) { errBox.textContent = "مهلت هشدار عدم‌اتصال باید عددی بزرگ‌تر از صفر باشد."; return; }
      if (isNaN(noConnectThreshold) || noConnectThreshold <= 0) { errBox.textContent = "آستانه‌ی مصرف برای عدم‌اتصال باید عددی بزرگ‌تر از صفر باشد."; return; }
      if (!connectText || !noConnectText) { errBox.textContent = "متن پیام‌ها نمی‌توانند خالی باشند."; return; }
      try {
        await api("/api/admin/settings/connect-alert", {
          method: "POST",
          body: JSON.stringify({
            connect_enabled: document.getElementById("ca-connect-enabled").checked,
            connect_threshold_mb: connectThreshold,
            connect_text: connectText,
            no_connect_enabled: document.getElementById("ca-no-connect-enabled").checked,
            no_connect_hours: noConnectHours,
            no_connect_threshold_mb: noConnectThreshold,
            no_connect_text: noConnectText,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات هشدار اتصال/عدم‌اتصال ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };

    body.querySelectorAll("[data-toggle-disc]").forEach((el) => {
      el.onclick = async () => {
        try {
          await api(`/api/admin/discounts/${el.dataset.toggleDisc}/toggle`, { method: "POST" });
          renderAdminSalesSection();
        } catch (e) { notify(e.message); }
      };
    });
    body.querySelectorAll("[data-del-disc]").forEach((el) => {
      el.onclick = async () => {
        if (!confirm("این کد تخفیف حذف شود؟")) return;
        try {
          await api(`/api/admin/discounts/${el.dataset.delDisc}`, { method: "DELETE" });
          renderAdminSalesSection();
        } catch (e) { notify(e.message); }
      };
    });
    const discScopeEl = document.getElementById("new-disc-scope");
    const discMprodWrap = document.getElementById("new-disc-mprod-wrap");
    if (discScopeEl && discMprodWrap) {
      discScopeEl.onchange = () => { discMprodWrap.style.display = discScopeEl.value === "mprod" ? "" : "none"; };
    }
    document.getElementById("new-disc-save").onclick = async () => {
      const errBox = document.getElementById("new-disc-error");
      errBox.textContent = "";
      const code = document.getElementById("new-disc-code").value.trim();
      const percentVal = document.getElementById("new-disc-percent").value.trim();
      const fixedVal = document.getElementById("new-disc-fixed").value.trim();
      const maxUses = Number(document.getElementById("new-disc-maxuses").value) || 0;
      if (!code) { errBox.textContent = "کد تخفیف را وارد کن."; return; }
      if (!percentVal && !fixedVal) { errBox.textContent = "باید یکی از دو کادر درصد یا مبلغ ثابت را پر کنی."; return; }
      if (percentVal && fixedVal) { errBox.textContent = "فقط یکی از دو کادر درصد یا مبلغ ثابت را پر کن، نه هردو."; return; }
      const minPurchaseVal = document.getElementById("new-disc-minpurchase").value.trim();
      const maxPurchaseVal = document.getElementById("new-disc-maxpurchase").value.trim();
      const maxDiscountVal = document.getElementById("new-disc-maxdiscount").value.trim();
      const scopeVal = document.getElementById("new-disc-scope").value;
      const expiresVal = document.getElementById("new-disc-expires").value;
      let productId = null, categoryId = null, productIds = null;
      if (scopeVal.startsWith("cat:")) categoryId = Number(scopeVal.split(":")[1]);
      if (scopeVal.startsWith("prod:")) productId = Number(scopeVal.split(":")[1]);
      if (scopeVal === "mprod") {
        productIds = Array.from(document.querySelectorAll(".new-disc-mprod-item"))
          .filter((el) => el.checked).map((el) => Number(el.value));
        if (!productIds.length) { errBox.textContent = "حداقل یک محصول را برای «چند محصول خاص» انتخاب کن."; return; }
      }
      try {
        await api("/api/admin/discounts", {
          method: "POST",
          body: JSON.stringify({
            code, percent: percentVal ? Number(percentVal) : null,
            fixed_amount: fixedVal ? Number(fixedVal) : null, max_uses: maxUses,
            max_discount_amount: maxDiscountVal ? Number(maxDiscountVal) : null,
            min_purchase: minPurchaseVal ? Number(minPurchaseVal) : null,
            max_purchase: maxPurchaseVal ? Number(maxPurchaseVal) : null,
            product_id: productId, category_id: categoryId, product_ids: productIds,
            expires_at: expiresVal ? new Date(expiresVal + "T23:59:59").toISOString() : null,
            per_user_limit: Number(document.getElementById("new-disc-peruser").value) || null,
            first_purchase_only: document.getElementById("new-disc-firstonly").checked,
            audience: document.getElementById("new-disc-audience").value,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        renderAdminSalesSection();
      } catch (e) { errBox.textContent = e.message; }
    };
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > مالی و پرداخت (شماره کارت / کریپتو / آبان گیت‌وی)
// ---------------------------------------------------------------------------

async function renderAdminFinanceSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    const [card, crypto, aban, blupal, noapay, extra] = await Promise.all([
      api("/api/admin/settings/card"),
      api("/api/admin/settings/crypto"),
      api("/api/admin/settings/abangateway"),
      api("/api/admin/settings/blupal"),
      api("/api/admin/settings/noapay"),
      api("/api/admin/settings/extra-gateways"),
    ]);

    body.innerHTML = `
      <div class="card">
        <div class="eyebrow" style="margin-top:0">🏦 شماره کارت (پرداخت دستی با رسید)</div>
        <p class="hint-text">این شماره کارت به کاربر برای واریز دستی و ارسال رسید نمایش داده می‌شه.</p>
        <label class="field-label">شماره کارت</label>
        <input class="input" id="fin-card-number" type="text" placeholder="6037-XXXX-XXXX-XXXX" value="${(card.card_number || "").replace(/"/g, "&quot;")}" style="direction:ltr;text-align:left;margin-bottom:10px" />
        <label class="field-label">نام صاحب کارت</label>
        <input class="input" id="fin-card-holder" type="text" placeholder="نام و نام خانوادگی" value="${(card.card_holder || "").replace(/"/g, "&quot;")}" style="margin-bottom:4px" />
        <label class="field-label" style="margin-top:10px">نام بانک (اختیاری)</label>
        <input class="input" id="fin-card-bank" type="text" placeholder="مثلاً ملت" value="${(card.card_bank_name || "").replace(/"/g, "&quot;")}" style="margin-bottom:4px" />
        <div class="field-error" id="fin-card-error"></div>
        <button class="btn" id="fin-card-save" style="margin-top:8px">💾 ذخیره شماره کارت</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🪙 پرداخت کریپتو (Plisio)</div>
        <p class="hint-text">با فعال شدن، کاربر هم موقع خرید مستقیم و هم موقع شارژ کیف پول می‌تونه با ارز دیجیتال (BTC/ETH/USDT/...) پرداخت کنه و بلافاصله بعد از تایید تراکنش، سفارش/کیف‌پول به‌صورت خودکار تسویه می‌شه.</p>
        <label class="field-label">API Key (از plisio.net → API Settings)</label>
        <input class="input" id="fin-crypto-key" type="password" placeholder="${crypto.has_own_key ? crypto.masked_key || "•••• تنظیم شده" : "کلید را وارد کن"}" style="direction:ltr;text-align:left;margin-bottom:4px" />
        <p class="hint-text" style="margin-bottom:10px">برای تغییر کلید، کلید جدید را وارد و ذخیره کن. کادر را خالی بگذاری، کلید فعلی دست‌نخورده می‌ماند.</p>
        <div class="field-switch-row">
          <span>پرداخت کریپتو فعال باشد</span>
          <label class="switch"><input type="checkbox" id="fin-crypto-enabled" ${crypto.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <label class="field-label">نرخ تبدیل هر ۱ دلار به تومان (خالی یا ۰ = خودکار از tgju/نوبیتکس/والکس/ارزدیجیتال)</label>
        <input class="input" id="fin-crypto-rate" type="number" placeholder="خودکار" value="${crypto.usd_to_toman_rate || ""}" style="margin-bottom:10px" />
        <label class="field-label">مهلت انقضای فاکتور (دقیقه)</label>
        <input class="input" id="fin-crypto-expire" type="number" placeholder="80" value="${crypto.expire_min || 80}" style="margin-bottom:10px" />
        <label class="field-label">ارزهای مجاز (خالی = همه‌ی ارزهای فعال Plisio). با کاما جدا کن، مثل: BTC,ETH,USDT_TRX</label>
        <input class="input" id="fin-crypto-currencies" type="text" placeholder="BTC,ETH,USDT_TRX" value="${(crypto.allowed_currencies || "").replace(/"/g, "&quot;")}" style="direction:ltr;text-align:left;margin-bottom:4px" />
        <div class="field-error" id="fin-crypto-error"></div>
        <button class="btn" id="fin-crypto-save" style="margin-top:8px">💾 ذخیره</button>
        <button class="btn outline" id="fin-crypto-selftest" style="margin-top:8px">🧪 خودآزمایی امضا (بدون تراکنش واقعی)</button>
        <div id="fin-crypto-selftest-result" style="margin-top:6px;font-size:13px"></div>
        ${crypto.has_own_key ? `<button class="btn outline danger" id="fin-crypto-clear" style="margin-top:8px">🗑 حذف کلید و غیرفعال‌سازی</button>` : ""}
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🧾 لاگ وبهوک درگاه‌ها</div>
        <p class="hint-text">آخرین کال‌بک‌های دریافتی از هر درگاه، برای دیباگ سریع مشکلاتی مثل رد شدن امضا یا برنگشتن تایید پرداخت.</p>
        <button class="btn outline" id="fin-webhook-logs-btn">📋 نمایش آخرین ۵۰ لاگ</button>
        <div id="fin-webhook-logs-box" style="margin-top:10px"></div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">📊 گزارش درآمد به تفکیک درگاه</div>
        <p class="hint-text">جمع تراکنش‌های تکمیل‌شده هر درگاه (کارت‌به‌کارت دستی چون invoice مجزا ندارد در این گزارش نیست).</p>
        <button class="btn outline" id="fin-revenue-btn">📊 نمایش گزارش</button>
        <div id="fin-revenue-box" style="margin-top:10px"></div>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">💳 آبان گیت‌وی (کارت به کارت خودکار)</div>
        <p class="hint-text">با فعال شدن، پرداخت کارت به کارت به‌صورت خودکار از طریق آبان گیت‌وی تایید می‌شه، بدون نیاز به بررسی دستی رسید.</p>
        <label class="field-label">API Key (از abangateway.ir → تنظیمات API)</label>
        <input class="input" id="fin-aban-key" type="password" placeholder="${aban.has_own_key ? aban.masked_key || "•••• تنظیم شده" : "کلید را وارد کن"}" style="direction:ltr;text-align:left;margin-bottom:4px" />
        <p class="hint-text" style="margin-bottom:10px">برای تغییر کلید، کلید جدید را وارد و ذخیره کن. کادر را خالی بگذاری، کلید فعلی دست‌نخورده می‌ماند.</p>
        <div class="field-switch-row">
          <span>آبان گیت‌وی فعال باشد</span>
          <label class="switch"><input type="checkbox" id="fin-aban-enabled" ${aban.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        <div class="field-error" id="fin-aban-error"></div>
        <button class="btn" id="fin-aban-save" style="margin-top:8px">💾 ذخیره</button>
        ${aban.has_own_key ? `<button class="btn outline danger" id="fin-aban-clear" style="margin-top:8px">🗑 حذف کلید و غیرفعال‌سازی</button>` : ""}
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">💳 بلوپال (کارت به کارت خودکار)</div>
        <p class="hint-text">با فعال شدن، پرداخت کارت به کارت به‌صورت خودکار از طریق بلوپال تایید می‌شه، بدون نیاز به بررسی دستی رسید.</p>
        <label class="field-label">API Key (از blupal.net → مدیریت API Key)</label>
        <input class="input" id="fin-blupal-key" type="password" placeholder="${blupal.has_own_key ? blupal.masked_key || "•••• تنظیم شده" : "کلید را وارد کن"}" style="direction:ltr;text-align:left;margin-bottom:4px" />
        <p class="hint-text" style="margin-bottom:10px">برای تغییر کلید، کلید جدید را وارد و ذخیره کن. کادر را خالی بگذاری، کلید فعلی دست‌نخورده می‌ماند.</p>
        <div class="field-switch-row">
          <span>بلوپال فعال باشد</span>
          <label class="switch"><input type="checkbox" id="fin-blupal-enabled" ${blupal.enabled ? "checked" : ""} /><span class="switch-slider"></span></label>
        </div>
        ${blupal.webhook_url ? `
        <label class="field-label">آدرس وب‌هوک (این را در داشبورد بلوپال → تنظیمات همین API Key → Webhook URL وارد کن تا تاییدها آنی شوند)</label>
        <input class="input" type="text" readonly value="${blupal.webhook_url.replace(/"/g, "&quot;")}" style="direction:ltr;text-align:left;margin-bottom:10px;opacity:0.85" onclick="this.select()" />
        ` : `<p class="hint-text" style="margin-bottom:10px">⚠️ برای ساخت آدرس وب‌هوک، MINIAPP_URL روی سرور تنظیم نشده؛ بررسی دستی وضعیت هنوز از داخل بات کار می‌کند.</p>`}
        <div class="field-error" id="fin-blupal-error"></div>
        <button class="btn" id="fin-blupal-save" style="margin-top:8px">💾 ذخیره</button>
        ${blupal.has_own_key ? `<button class="btn outline danger" id="fin-blupal-clear" style="margin-top:8px">🗑 حذف کلید و غیرفعال‌سازی</button>` : ""}
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">⭐ NoapayBot (خرید استارز تلگرام، تایید آنی)</div>
        <p class="hint-text">کلید API، رمز وب‌هوک و نرخ تقریبی استارز را تنظیم کن.</p>
        <label class="field-label">کلید API</label>
        <input class="input" id="fin-noapay-key" type="password" placeholder="${noapay.has_own_key ? noapay.masked_key || "•••• تنظیم شده" : "کلید را وارد کن"}" style="direction:ltr;text-align:left;margin-bottom:4px" />
        <label class="field-label">رمز وب‌هوک</label>
        <input class="input" id="fin-noapay-secret" type="password" placeholder="${noapay.has_webhook_secret ? "•••• تنظیم شده" : "رمز را وارد کن"}" style="direction:ltr;text-align:left;margin-bottom:4px" />
        <label class="field-label">نرخ تقریبی تومان به‌ازای هر استارز</label>
        <input class="input" id="fin-noapay-rate" type="number" value="${noapay.rate_toman_per_star || ""}" style="margin-bottom:4px" />
        <div class="field-switch-row"><span>NoapayBot فعال باشد</span><label class="switch"><input type="checkbox" id="fin-noapay-enabled" ${noapay.enabled ? "checked" : ""} /><span class="switch-slider"></span></label></div>
        <div class="field-error" id="fin-noapay-error"></div>
        <button class="btn" id="fin-noapay-save" style="margin-top:8px">💾 ذخیره</button>
      </div>

      ${(extra.gateways || []).map((gw) => `
      <div class="card" data-xgw="${escHtml(gw.key)}">
        <div class="eyebrow" style="margin-top:0">${escHtml(gw.icon)} ${escHtml(gw.title)} (تایید آنی)</div>
        <p class="hint-text">${escHtml(gw.help)}</p>
        ${gw.fields.map((f) => `
        <label class="field-label">${escHtml(f.label)}</label>
        <input class="input xgw-field" data-setting="${escHtml(f.setting)}" type="${f.secret ? "password" : f.numeric ? "number" : "text"}"${f.numeric ? " step=\"any\"" : ""} placeholder="${f.secret ? escHtml(f.has_value ? f.masked || "•••• تنظیم شده" : "مقدار را وارد کن") : ""}" value="${escHtml(f.value)}" style="direction:ltr;text-align:left;margin-bottom:4px" />
        `).join("")}
        ${gw.hint_url ? `
        <label class="field-label">${gw.key === "nowpayments" ? "آدرس IPN (خودکار در فاکتور ارسال می‌شود)" : "آدرس برگشت (باید با دامنه‌ی ثبت‌شده در درگاه یکی باشد)"}</label>
        <input class="input" type="text" readonly value="${escHtml(gw.hint_url)}" style="direction:ltr;text-align:left;margin-bottom:10px;opacity:0.85" onclick="this.select()" />
        ` : gw.needs_base_url ? `<p class="hint-text">⚠️ MINIAPP_URL روی سرور تنظیم نشده؛ بدون آن این درگاه فعال نمی‌شود.</p>` : ""}
        <div class="field-switch-row"><span>${escHtml(gw.title)} فعال باشد</span><label class="switch"><input type="checkbox" class="xgw-enabled" ${gw.enabled ? "checked" : ""} /><span class="switch-slider"></span></label></div>
        <div class="field-error xgw-error"></div>
        <button class="btn xgw-save" style="margin-top:8px">💾 ذخیره</button>
      </div>
      `).join("")}

      <div class="card">
        <div class="eyebrow" style="margin-top:0">📶 کارت‌به‌کارت با تایید خودکار (پیامک بانک)</div>
        <p class="hint-text">با فعال شدن، پرداخت کارت‌به‌کارت با خواندن پیامک بانک (اپ BankSmsForwarder) بدون بررسی دستی رسید تایید می‌شه. کارت‌ها، مهلت/رقم یکتاساز و اتصال وب‌هوک از همین‌جا مدیریت می‌شه.</p>
        <button class="btn" id="fin-open-card-auto">📶 مدیریت کارت‌به‌کارت خودکار</button>
      </div>

      <div class="card">
        <div class="eyebrow" style="margin-top:0">🔌 درگاه‌های پرداخت سفارشی</div>
        <p class="hint-text">هر درگاه دیگری غیر از موارد بالا (داخلی، خارجی، هرچی) رو با وصل‌کردن API خودش، بدون نوشتن کد اضافه کن.</p>
        <button class="btn" id="fin-open-custom-gateways">🧩 مدیریت درگاه‌های سفارشی</button>
      </div>
    `;

    document.getElementById("fin-open-card-auto").onclick = () => {
      window.location.href = withTenant("card-to-card-auto.html?v=" + ASSET_VERSION);
    };

    document.getElementById("fin-open-custom-gateways").onclick = () => {
      window.location.href = withTenant("gateways.html?v=" + ASSET_VERSION);
    };

    document.getElementById("fin-card-save").onclick = async () => {
      const errBox = document.getElementById("fin-card-error");
      errBox.textContent = "";
      const cardNumber = document.getElementById("fin-card-number").value.trim();
      const cardHolder = document.getElementById("fin-card-holder").value.trim();
      if (!cardNumber || !cardHolder) { errBox.textContent = "هر دو کادر باید پر باشند."; return; }
      try {
        await api("/api/admin/settings/card", {
          method: "POST",
          body: JSON.stringify({ card_number: cardNumber, card_holder: cardHolder, card_bank_name: document.getElementById("fin-card-bank").value.trim() }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("شماره کارت ذخیره شد.");
      } catch (e) { errBox.textContent = e.message; }
    };

    document.getElementById("fin-crypto-save").onclick = async () => {
      const errBox = document.getElementById("fin-crypto-error");
      errBox.textContent = "";
      const rateRaw = document.getElementById("fin-crypto-rate").value.trim();
      const rate = rateRaw ? Number(rateRaw) : 0;
      if (isNaN(rate) || rate < 0) { errBox.textContent = "نرخ تبدیل باید عددی معتبر باشد (یا خالی بذار برای حالت خودکار)."; return; }
      const expireRaw = document.getElementById("fin-crypto-expire").value.trim();
      const expireMin = expireRaw ? Number(expireRaw) : 80;
      if (isNaN(expireMin) || expireMin <= 0) { errBox.textContent = "مهلت انقضا باید عددی بزرگ‌تر از صفر باشد."; return; }
      const keyInput = document.getElementById("fin-crypto-key").value;
      const currencies = document.getElementById("fin-crypto-currencies").value;
      try {
        await api("/api/admin/settings/crypto", {
          method: "POST",
          body: JSON.stringify({
            enabled: document.getElementById("fin-crypto-enabled").checked,
            usd_to_toman_rate: rate,
            api_key: keyInput === "" ? null : keyInput,
            expire_min: expireMin,
            allowed_currencies: currencies,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات پرداخت کریپتو ذخیره شد.");
        renderAdminFinanceSection();
      } catch (e) { errBox.textContent = e.message; }
    };

    const selfTestBtn = document.getElementById("fin-crypto-selftest");
    if (selfTestBtn) {
      selfTestBtn.onclick = async () => {
        const box = document.getElementById("fin-crypto-selftest-result");
        box.textContent = "در حال بررسی...";
        try {
          const r = await api("/api/admin/settings/crypto/self-test", { method: "POST" });
          box.textContent = r.message;
          box.style.color = r.ok ? "#2ecc71" : "#e55";
        } catch (e) { box.textContent = e.message; box.style.color = "#e55"; }
      };
    }

    document.getElementById("fin-webhook-logs-btn").onclick = async () => {
      const box = document.getElementById("fin-webhook-logs-box");
      box.innerHTML = skeleton(2);
      try {
        const { logs } = await api("/api/admin/payment-webhook-logs?limit=50");
        if (!logs.length) { box.innerHTML = `<p class="hint-text">هنوز لاگی ثبت نشده.</p>`; return; }
        box.innerHTML = logs.map(l => `
          <div style="border-bottom:1px solid var(--border-color,#333);padding:6px 0;font-size:13px">
            <div><b>${l.gateway}</b> — ${l.verified ? "✅ verified" : "❌ NOT verified"} — وضعیت: ${l.status || "-"}</div>
            <div style="color:#999">${l.created_at} ${l.txn_id ? "· txn: " + l.txn_id : ""}</div>
            ${l.error ? `<div style="color:#e55">${l.error}</div>` : ""}
          </div>
        `).join("");
      } catch (e) { box.innerHTML = `<p class="field-error">${e.message}</p>`; }
    };

    document.getElementById("fin-revenue-btn").onclick = async () => {
      const box = document.getElementById("fin-revenue-box");
      box.innerHTML = skeleton(1);
      try {
        const { gateways } = await api("/api/admin/reports/gateway-revenue");
        box.innerHTML = gateways.map(g => `
          <div style="display:flex;justify-content:space-between;padding:6px 0;border-bottom:1px solid var(--border-color,#333)">
            <span>${g.label}</span>
            <span>${g.count.toLocaleString("fa-IR")} تراکنش — ${g.amount_toman.toLocaleString("fa-IR")} تومان</span>
          </div>
        `).join("");
      } catch (e) { box.innerHTML = `<p class="field-error">${e.message}</p>`; }
    };

    const cryptoClearBtn = document.getElementById("fin-crypto-clear");
    if (cryptoClearBtn) {
      cryptoClearBtn.onclick = async () => {
        if (!confirm("کلید API کریپتو حذف و درگاه غیرفعال شود؟")) return;
        try {
          await api("/api/admin/settings/crypto", {
            method: "POST",
            body: JSON.stringify({ enabled: false, usd_to_toman_rate: Number(document.getElementById("fin-crypto-rate").value.trim() || 0), api_key: "" }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          notify("کلید کریپتو حذف شد.");
          renderAdminFinanceSection();
        } catch (e) { notify(e.message); }
      };
    }

    document.getElementById("fin-aban-save").onclick = async () => {
      const errBox = document.getElementById("fin-aban-error");
      errBox.textContent = "";
      const keyInput = document.getElementById("fin-aban-key").value;
      try {
        await api("/api/admin/settings/abangateway", {
          method: "POST",
          body: JSON.stringify({
            enabled: document.getElementById("fin-aban-enabled").checked,
            api_key: keyInput === "" ? null : keyInput,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات آبان گیت‌وی ذخیره شد.");
        renderAdminFinanceSection();
      } catch (e) { errBox.textContent = e.message; }
    };

    const abanClearBtn = document.getElementById("fin-aban-clear");
    if (abanClearBtn) {
      abanClearBtn.onclick = async () => {
        if (!confirm("کلید API آبان گیت‌وی حذف و درگاه غیرفعال شود؟")) return;
        try {
          await api("/api/admin/settings/abangateway", {
            method: "POST",
            body: JSON.stringify({ enabled: false, api_key: "" }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          notify("کلید آبان گیت‌وی حذف شد.");
          renderAdminFinanceSection();
        } catch (e) { notify(e.message); }
      };
    }

    document.getElementById("fin-blupal-save").onclick = async () => {
      const errBox = document.getElementById("fin-blupal-error");
      errBox.textContent = "";
      const keyInput = document.getElementById("fin-blupal-key").value;
      try {
        await api("/api/admin/settings/blupal", {
          method: "POST",
          body: JSON.stringify({
            enabled: document.getElementById("fin-blupal-enabled").checked,
            api_key: keyInput === "" ? null : keyInput,
          }),
        });
        tg.HapticFeedback.notificationOccurred("success");
        notify("تنظیمات بلوپال ذخیره شد.");
        renderAdminFinanceSection();
      } catch (e) { errBox.textContent = e.message; }
    };

    const blupalClearBtn = document.getElementById("fin-blupal-clear");
    if (blupalClearBtn) {
      blupalClearBtn.onclick = async () => {
        if (!confirm("کلید API بلوپال حذف و درگاه غیرفعال شود؟")) return;
        try {
          await api("/api/admin/settings/blupal", {
            method: "POST",
            body: JSON.stringify({ enabled: false, api_key: "" }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          notify("کلید بلوپال حذف شد.");
          renderAdminFinanceSection();
        } catch (e) { notify(e.message); }
      };
    }

    document.getElementById("fin-noapay-save").onclick = async () => {
      const errBox = document.getElementById("fin-noapay-error"); errBox.textContent = "";
      try {
        await api("/api/admin/settings/noapay", { method: "POST", body: JSON.stringify({
          enabled: document.getElementById("fin-noapay-enabled").checked,
          api_key: document.getElementById("fin-noapay-key").value || null,
          webhook_secret: document.getElementById("fin-noapay-secret").value || null,
          rate_toman_per_star: document.getElementById("fin-noapay-rate").value ? parseInt(document.getElementById("fin-noapay-rate").value, 10) : null,
        })});
        notify("تنظیمات NoapayBot ذخیره شد."); renderAdminFinanceSection();
      } catch (e) { errBox.textContent = e.message; }
    };

    body.querySelectorAll("[data-xgw]").forEach((cardEl) => {
      cardEl.querySelector(".xgw-save").onclick = async () => {
        const errBox = cardEl.querySelector(".xgw-error"); errBox.textContent = "";
        const values = {};
        cardEl.querySelectorAll(".xgw-field").forEach((input) => {
          const isSecret = input.type === "password";
          values[input.dataset.setting] = isSecret && input.value === "" ? null : input.value;
        });
        try {
          await api("/api/admin/settings/extra-gateways", { method: "POST", body: JSON.stringify({
            gateway: cardEl.dataset.xgw,
            enabled: cardEl.querySelector(".xgw-enabled").checked,
            values,
          })});
          tg.HapticFeedback.notificationOccurred("success");
          notify("تنظیمات درگاه ذخیره شد."); renderAdminFinanceSection();
        } catch (e) { errBox.textContent = e.message; }
      };
    });
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > پشتیبانی زنده
// ---------------------------------------------------------------------------

async function renderAdminLiveChatSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  clearInterval(adminLiveChatPollTimer);
  try {
    if (adminLiveChatView.level === "list") {
      await renderAdminLiveChatList(body);
      adminLiveChatPollTimer = setInterval(() => {
        if (adminLiveChatView.level === "list") renderAdminLiveChatList(body).catch(() => {});
      }, 6000);
    } else {
      await renderAdminLiveChatThread(body);
    }
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

async function renderAdminLiveChatList(body) {
  const convs = await api("/api/admin/support/conversations");
  body.innerHTML = `
    <div class="card">
      ${convs.length === 0 ? `<div class="hint-text" style="margin:0">هنوز گفتگویی ثبت نشده.</div>` : convs.map((c) => `
        <div class="admin-list-row" data-open-chat="${c.user_id}" style="cursor:pointer">
          <div class="admin-list-row-main">
            <span>${c.user_name || "کاربر"} (@${c.user_username || "---"})${c.unread ? ` <span class="badge">${c.unread}</span>` : ""}</span>
            <span class="hint-text" style="margin:0">${c.last_sender === "admin" ? "شما: " : ""}${(c.last_message || "").slice(0, 40)}${c.locked_for_me ? " · 🔒 پاسخ توسط ادمین دیگر" : ""}</span>
          </div>
        </div>
      `).join("")}
    </div>
  `;
  body.querySelectorAll("[data-open-chat]").forEach((el) => {
    el.onclick = () => {
      clearInterval(adminLiveChatPollTimer);
      adminLiveChatView = { level: "thread", userId: Number(el.dataset.openChat) };
      renderAdminLiveChatSection();
    };
  });
}

let adminChatThreadLastId = 0;

async function renderAdminLiveChatThread(body) {
  const { userId } = adminLiveChatView;
  const data = await api(`/api/admin/support/${userId}/messages`);
  const { user, messages } = data;
  adminChatThreadLastId = messages.length ? messages[messages.length - 1].id : 0;
  body.innerHTML = `
    <button class="btn outline small" id="back-to-admin-chats" style="width:auto;margin-bottom:12px">→ بازگشت به لیست گفتگوها</button>
    <div class="eyebrow" style="margin-top:0">${user.user_name || "کاربر"} (@${user.user_username || "---"}) · شناسه: ${user.user_id}</div>
    ${user.locked_for_me ? `<p class="hint-text">🔒 این گفتگو در حال حاضر توسط ادمین دیگری پاسخ داده می‌شود.</p>` : ""}
    <div class="chat-wrap">
      <div class="chat-messages" id="admin-chat-messages"></div>
      ${user.locked_for_me
        ? ""
        : `<form class="chat-input-row" id="admin-chat-form">
            <input type="text" id="admin-chat-input" placeholder="پاسخ خود را بنویسید..." autocomplete="off" />
            <button type="submit" class="chat-send-btn" aria-label="ارسال">
              <svg viewBox="0 0 24 24" fill="none"><path d="M4 12 20 4l-6 16-3-7-7-1Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>
            </button>
          </form>`}
    </div>
  `;
  document.getElementById("back-to-admin-chats").onclick = () => {
    clearInterval(adminLiveChatPollTimer);
    adminLiveChatView = { level: "list" };
    renderAdminLiveChatSection();
  };
  const box = document.getElementById("admin-chat-messages");
  if (messages.length === 0) {
    box.innerHTML = `<div class="state-msg"><span class="ic">💬</span>پیامی هنوز ثبت نشده.</div>`;
  }
  messages.forEach((m) => appendAdminChatMessage(box, m));
  box.scrollTop = box.scrollHeight;

  if (!user.locked_for_me) {
    const form = document.getElementById("admin-chat-form");
    const input = document.getElementById("admin-chat-input");
    form.onsubmit = async (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text || form.dataset.sending === "1") return;
      form.dataset.sending = "1";
      input.value = "";
      const optimistic = appendAdminChatMessage(box, { sender: "admin", message: text, created_at: new Date().toISOString() });
      box.scrollTop = box.scrollHeight;
      try {
        const res = await api(`/api/admin/support/${userId}/messages`, { method: "POST", body: JSON.stringify({ message: text }) });
        adoptChatMessageId(box, optimistic, res && res.id, (id) => { adminChatThreadLastId = Math.max(adminChatThreadLastId, id); });
      } catch (e2) {
        if (optimistic) optimistic.remove();
        notify("خطا: " + e2.message);
      } finally {
        form.dataset.sending = "0";
      }
    };
  }

  clearInterval(adminLiveChatPollTimer);
  adminLiveChatPollTimer = setInterval(async () => {
    if (adminLiveChatView.level !== "thread" || adminLiveChatView.userId !== userId) return;
    try {
      const fresh = await api(`/api/admin/support/${userId}/messages?since_id=${adminChatThreadLastId}`);
      fresh.messages.forEach((m) => appendAdminChatMessage(box, m));
      if (fresh.messages.length) box.scrollTop = box.scrollHeight;
    } catch (e) {
      // در پس‌زمینه صامت
    }
  }, 4000);
}

// پیام خوش‌بینانه (optimistic) بعد از پاسخ سرور شناسه می‌گیرد؛ اگر polling زودتر همان پیام را آورده بود، نسخه‌ی موقت حذف می‌شود.
function adoptChatMessageId(box, bubble, id, onId) {
  if (!bubble || !id) return;
  const dup = box.querySelector(`[data-mid="${id}"]`);
  if (dup && dup !== bubble) bubble.remove();
  else bubble.dataset.mid = String(id);
  if (onId) onId(id);
}

function appendAdminChatMessage(box, m) {
  if (!box) return null;
  if (m.id && box.querySelector(`[data-mid="${m.id}"]`)) return null;
  if (box.querySelector(".state-msg")) box.innerHTML = "";
  if (m.id) adminChatThreadLastId = Math.max(adminChatThreadLastId, m.id);
  const time = new Date(m.created_at).toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
  const bubble = document.createElement("div");
  bubble.className = `chat-bubble ${m.sender === "admin" ? "mine" : "admin"}`;
  bubble.innerHTML = `<div class="chat-text"></div><div class="chat-time">${time}</div>`;
  bubble.querySelector(".chat-text").textContent = m.message;
  if (m.id) bubble.dataset.mid = String(m.id);
  box.appendChild(bubble);
  return bubble;
}

// ---------------------------------------------------------------------------
// تب مدیریت > تیکت‌ها
// ---------------------------------------------------------------------------

async function renderAdminTicketsSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    if (adminTicketView.level === "list") await renderAdminTicketsList(body);
    else await renderAdminTicketThread(body);
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}

async function renderAdminTicketsList(body) {
  const tickets = await api("/api/admin/tickets");
  body.innerHTML = `
    <div class="card">
      ${tickets.length === 0 ? `<div class="hint-text" style="margin:0">هیچ تیکتی ثبت نشده.</div>` : tickets.map((t) => `
        <div class="admin-list-row" data-open-admin-ticket="${t.id}" style="cursor:pointer">
          <div class="admin-list-row-main">
            <span>${t.subject}</span>
            <span class="hint-text" style="margin:0">${t.user_name || "کاربر"} (@${t.user_username || "---"}) · ${TICKET_STATUS_LABEL[t.status] || t.status}${t.locked_for_me ? " · 🔒 پاسخ توسط ادمین دیگر" : ""}</span>
          </div>
        </div>
      `).join("")}
    </div>
  `;
  body.querySelectorAll("[data-open-admin-ticket]").forEach((el) => {
    el.onclick = () => {
      adminTicketView = { level: "thread", ticketId: Number(el.dataset.openAdminTicket) };
      renderAdminTicketsSection();
    };
  });
}

async function renderAdminTicketThread(body) {
  const { ticketId } = adminTicketView;
  const data = await api(`/api/admin/tickets/${ticketId}/messages`);
  const { ticket, messages } = data;
  const closed = ticket.status === "closed";
  const locked = ticket.locked_for_me;
  body.innerHTML = `
    <button class="btn outline small" id="back-to-admin-tickets" style="width:auto;margin-bottom:12px">→ بازگشت به لیست تیکت‌ها</button>
    <div class="eyebrow" style="margin-top:0">${ticket.subject}</div>
    <p class="hint-text">${ticket.user_name || "کاربر"} (@${ticket.user_username || "---"}) · شناسه: ${ticket.user_id} · ${TICKET_STATUS_LABEL[ticket.status] || ""}</p>
    ${locked ? `<p class="hint-text">🔒 این تیکت توسط ادمین دیگری claim شده و فقط برای او (و مالک) فعال است.</p>` : ""}
    <div class="chat-wrap">
      <div class="chat-messages" id="admin-ticket-messages"></div>
      ${closed
        ? `<p class="hint-text" style="text-align:center">این تیکت بسته شده است.</p>`
        : locked
        ? ""
        : `<form class="chat-input-row" id="admin-ticket-form">
            <input type="text" id="admin-ticket-input" placeholder="پاسخ خود را بنویسید..." autocomplete="off" />
            <button type="submit" class="chat-send-btn" aria-label="ارسال">
              <svg viewBox="0 0 24 24" fill="none"><path d="M4 12 20 4l-6 16-3-7-7-1Z" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg>
            </button>
          </form>
          <button class="btn outline small" id="admin-close-ticket-btn" style="width:auto;margin-top:8px">بستن این تیکت</button>`}
    </div>
  `;
  document.getElementById("back-to-admin-tickets").onclick = () => {
    adminTicketView = { level: "list" };
    renderAdminTicketsSection();
  };
  const box = document.getElementById("admin-ticket-messages");
  if (messages.length === 0) {
    box.innerHTML = `<div class="state-msg"><span class="ic">🎫</span>پیامی هنوز ثبت نشده.</div>`;
  }
  messages.forEach((m) => {
    if (box.querySelector(".state-msg")) box.innerHTML = "";
    const time = new Date(m.created_at).toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
    const bubble = document.createElement("div");
    bubble.className = `chat-bubble ${m.sender === "admin" ? "mine" : "admin"}`;
    bubble.innerHTML = `<div class="chat-text"></div><div class="chat-time">${time}</div>`;
    bubble.querySelector(".chat-text").textContent = m.message;
    box.appendChild(bubble);
  });
  box.scrollTop = box.scrollHeight;

  if (!closed && !locked) {
    const form = document.getElementById("admin-ticket-form");
    const input = document.getElementById("admin-ticket-input");
    form.onsubmit = async (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text) return;
      input.value = "";
      const time = new Date().toLocaleTimeString("fa-IR", { hour: "2-digit", minute: "2-digit" });
      const bubble = document.createElement("div");
      bubble.className = "chat-bubble mine";
      bubble.innerHTML = `<div class="chat-text"></div><div class="chat-time">${time}</div>`;
      bubble.querySelector(".chat-text").textContent = text;
      box.appendChild(bubble);
      box.scrollTop = box.scrollHeight;
      try {
        await api(`/api/admin/tickets/${ticketId}/messages`, { method: "POST", body: JSON.stringify({ message: text }) });
      } catch (e2) {
        notify("خطا: " + e2.message);
      }
    };
    document.getElementById("admin-close-ticket-btn").onclick = async () => {
      if (!confirm("این تیکت بسته شود؟")) return;
      try {
        await api(`/api/admin/tickets/${ticketId}/close`, { method: "POST" });
        renderAdminTicketsSection();
      } catch (e) { notify(e.message); }
    };
  }
}

// ---------------------------------------------------------------------------
// تب مدیریت > نمایندگی‌ها (فقط بات اصلی)
// ---------------------------------------------------------------------------

async function renderAdminResellersSection() {
  const body = document.getElementById("admin-section-body");
  body.innerHTML = skeleton(3);
  try {
    const resellers = await api("/api/admin/resellers");
    body.innerHTML = `
      <p class="hint-text">تغییرات فعال/غیرفعال‌کردن یا حذف، حداکثر تا ۱۰ ثانیه دیگر روی بات واقعی اعمال می‌شود.</p>
      <div class="card">
        ${resellers.length === 0 ? `<div class="hint-text" style="margin:0">هنوز نماینده‌ای ثبت نشده.</div>` : resellers.map((r) => `
          <div class="reseller-row" style="${resellers.indexOf(r) > 0 ? "border-top:1px solid var(--border,rgba(255,255,255,.08));padding-top:12px;margin-top:12px" : ""}">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
              <div style="display:flex;align-items:center;gap:6px;direction:ltr">
                <span style="font-weight:600">@${r.bot_username}</span>
                ${r.is_active ? `<span class="badge" style="background:rgba(60,220,140,.15);color:#3cdc8c">فعال</span>` : `<span class="badge" style="background:rgba(255,90,122,.15);color:var(--danger,#ff5a7a)">غیرفعال</span>`}
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap">
                ${r.miniapp_link ? `<button class="btn small outline" data-copy-res-link="${r.id}">🔗 کپی لینک</button>` : ""}
                <button class="btn small outline" data-regen-res-link="${r.id}">🔁 تغییر لینک مینی‌اپ</button>
                <button class="btn small outline" data-edit-res="${r.id}">✏️ ویرایش</button>
                <button class="btn small outline" data-change-res-token="${r.id}">🔄 تغییر بات</button>
                <button class="btn small outline" data-toggle-res="${r.id}">${r.is_active ? "⛔️ غیرفعال" : "✅ فعال"}</button>
                <button class="btn small outline danger" data-del-res="${r.id}">🗑️ حذف</button>
              </div>
            </div>
            <div class="hint-text" style="margin:8px 0 0">👤 ${r.owner_name || "بدون نام"} &nbsp;·&nbsp; شناسه: ${r.owner_telegram_id}</div>
            ${r.miniapp_link ? `
              <div class="hint-text" style="margin:4px 0 0;direction:ltr;text-align:left;word-break:break-all;opacity:.85">${r.miniapp_link}</div>
            ` : `<div class="hint-text" style="margin:4px 0 0;color:var(--danger,#ff5a7a)">⚠️ آدرس MINIAPP_URL روی سرور تنظیم نشده - لینک ساخته نمی‌شود.</div>`}
          </div>
        `).join("")}
      </div>
      <div class="card">
        <div class="eyebrow" style="margin-top:0">افزودن نماینده‌ی جدید</div>
        <input class="input" id="new-res-token" type="text" placeholder="توکن بات (از BotFather)" style="margin-bottom:8px" />
        <button class="btn outline" id="new-res-validate">🔎 بررسی توکن</button>
        <div id="new-res-step2" style="display:none;margin-top:10px">
          <p class="hint-text" id="new-res-username-line"></p>
          <input class="input" id="new-res-owner-id" type="number" placeholder="آیدی عددی نماینده" style="margin-bottom:8px" />
          <input class="input" id="new-res-owner-name" type="text" placeholder="نام نماینده (برای نمایش)" style="direction:rtl;text-align:right;font-family:var(--font-body);margin-bottom:8px" />
          <button class="btn" id="new-res-save">➕ افزودن نماینده</button>
        </div>
      </div>
    `;
    body.querySelectorAll("[data-copy-res-link]").forEach((el) => {
      el.onclick = async () => {
        const r = resellers.find((x) => x.id === Number(el.dataset.copyResLink));
        if (!r || !r.miniapp_link) return;
        try {
          await navigator.clipboard.writeText(r.miniapp_link);
          notify("لینک مینی‌اپ کپی شد ✅");
        } catch (e) {
          prompt("کپی خودکار ممکن نشد؛ لینک را دستی کپی کن:", r.miniapp_link);
        }
      };
    });
    body.querySelectorAll("[data-edit-res]").forEach((el) => {
      el.onclick = async () => {
        const r = resellers.find((x) => x.id === Number(el.dataset.editRes));
        const ownerId = prompt("آیدی عددی نماینده:", r.owner_telegram_id);
        if (ownerId === null || !ownerId.trim()) return;
        const ownerName = prompt("نام نماینده:", r.owner_name || "");
        if (ownerName === null) return;
        try {
          await api(`/api/admin/resellers/${r.id}`, {
            method: "PATCH",
            body: JSON.stringify({ owner_telegram_id: Number(ownerId), owner_name: ownerName.trim() }),
          });
          renderAdmin();
        } catch (e) { notify(e.message); }
      };
    });
    body.querySelectorAll("[data-regen-res-link]").forEach((el) => {
      el.onclick = async () => {
        const ok = confirm("لینک فعلی مینی‌اپ این نماینده از کار می‌افتد و یک لینک تازه ساخته می‌شود.\nادامه می‌دی؟");
        if (!ok) return;
        try {
          const res = await api(`/api/admin/resellers/${el.dataset.regenResLink}/regenerate-link`, { method: "POST" });
          tg.HapticFeedback.notificationOccurred("success");
          try {
            await navigator.clipboard.writeText(res.miniapp_link);
            notify("✅ لینک جدید ساخته و کپی شد.");
          } catch (e) {
            prompt("لینک جدید مینی‌اپ (کپی کن):", res.miniapp_link);
          }
          renderAdmin();
        } catch (e) { notify(e.message); }
      };
    });
    body.querySelectorAll("[data-change-res-token]").forEach((el) => {
      el.onclick = async () => {
        const r = resellers.find((x) => x.id === Number(el.dataset.changeResToken));
        const newToken = prompt(`توکن جدید بات را وارد کن (از BotFather).\nبات فعلی: @${r.bot_username}\n\n⚠️ با این کار بات نمایندگی از توکن فعلی جدا و به بات جدید وصل می‌شود.`, "");
        if (newToken === null || !newToken.trim()) return;
        try {
          const res = await api(`/api/admin/resellers/${r.id}/token`, {
            method: "PATCH",
            body: JSON.stringify({ token: newToken.trim() }),
          });
          tg.HapticFeedback.notificationOccurred("success");
          notify(`✅ لینک نماینده به @${res.username} تغییر کرد. ${res.note || ""}`);
          renderAdmin();
        } catch (e) { notify(e.message); }
      };
    });
    body.querySelectorAll("[data-toggle-res]").forEach((el) => {
      el.onclick = async () => {
        try {
          const res = await api(`/api/admin/resellers/${el.dataset.toggleRes}/toggle`, { method: "POST" });
          notify(res.note || "وضعیت تغییر کرد.");
          renderAdmin();
        } catch (e) { notify(e.message); }
      };
    });
    body.querySelectorAll("[data-del-res]").forEach((el) => {
      el.onclick = async () => {
        const purge = confirm("همراه با حذف نماینده، فایل دیتابیسش هم برای همیشه پاک شود؟\n(تایید = بله پاک شود / لغو = فقط حذف از لیست، فایل نگه داشته شود)");
        try {
          const res = await api(`/api/admin/resellers/${el.dataset.delRes}?purge_db=${purge}`, { method: "DELETE" });
          notify((res.db_purged ? "نماینده حذف و دیتابیسش پاک شد. " : "نماینده حذف شد (دیتابیس نگه داشته شد). ") + (res.note || ""));
          renderAdmin();
        } catch (e) { notify(e.message); }
      };
    });
    document.getElementById("new-res-validate").onclick = async () => {
      const token = document.getElementById("new-res-token").value.trim();
      if (!token) { notify("توکن را وارد کن."); return; }
      try {
        const res = await api("/api/admin/resellers/validate", { method: "POST", body: JSON.stringify({ token }) });
        document.getElementById("new-res-step2").style.display = "";
        document.getElementById("new-res-username-line").textContent = `✅ توکن معتبر است: @${res.username}`;
        document.getElementById("new-res-save").onclick = async () => {
          const ownerId = Number(document.getElementById("new-res-owner-id").value);
          const ownerName = document.getElementById("new-res-owner-name").value.trim();
          if (!ownerId) { notify("آیدی عددی نماینده الزامی است."); return; }
          try {
            const createRes = await api("/api/admin/resellers", {
              method: "POST",
              body: JSON.stringify({ token, username: res.username, owner_telegram_id: ownerId, owner_name: ownerName }),
            });
            tg.HapticFeedback.notificationOccurred("success");
            notify(createRes.note || "نماینده اضافه شد.");
            renderAdmin();
          } catch (e) { notify(e.message); }
        };
      } catch (e) { notify(e.message); }
    };
  } catch (e) {
    body.innerHTML = errorState(e.message);
  }
}


const tabs = {
  home: renderHome,
  store: enterStoreTab,
  services: enterServicesTab,
  profile: renderProfile,
  test: renderTestConfig,
  wheel: renderWheel,
  game: renderPinball,
  referral: renderReferral,
  support: renderSupport,
  wallet: renderWallet,
  reseller: renderResellerHome,
  admin: renderAdmin,
};

function switchTab(name) {
  document.querySelectorAll("#tabbar button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  if (name !== "game") stopPinball();
  if (name !== "support") clearInterval(supportPollTimer);
  if (name !== "admin") {
    clearInterval(adminPresenceTimer);
    clearInterval(adminLiveChatPollTimer);
  }
  content.classList.remove("fade-in");
  void content.offsetWidth; // ری‌استارت انیمیشن
  tabs[name]();
  content.classList.add("fade-in");
}

document.querySelectorAll("#tabbar button").forEach((b) => b.onclick = () => switchTab(b.dataset.tab));

const headerWalletBtn = document.getElementById("header-wallet-btn");
if (headerWalletBtn) headerWalletBtn.onclick = () => switchTab("wallet");

bootstrapEntryGates();
/*‍​‌‌​​​‌‌​‌‌​​‌​‌​‌‌​‌‌​​​‌‌​​‌​‌​‌‌​‌‌‌​​‌‌​‌‌‌‌​‌‌‌​​‌​‍*/
// 		   		 		  	 	 		 		   		  	 	 		 			  		 				 			  	 

function productDiscountHtml(prefix, product) {
  const active = product && Number(product.compare_price || 0) > Number(product.price || 0);
  const sel = (v) => (active ? "price" : "none") === v ? "selected" : "";
  let days = "";
  if (active && product.discount_expires_at) {
    const ms = new Date(String(product.discount_expires_at).replace(/Z?$/, "Z")).getTime() - Date.now();
    if (!isNaN(ms)) days = Math.max(Math.ceil(ms / 86400000), 1);
  }
  let uses = "";
  const mx = Number((active && product.discount_max_uses) || 0);
  if (mx > 0) uses = Math.max(mx - Number(product.discount_used_count || 0), 1);
  return `
      <label class="field-label">تخفیف</label>
      <select class="input" id="${prefix}-dmode" style="margin-bottom:8px">
        <option value="none" ${sel("none")}>بدون تخفیف</option>
        <option value="price" ${sel("price")}>قیمت جدید (بعد از تخفیف)</option>
        <option value="pct" ${sel("pct")}>درصدی</option>
      </select>
      <input class="input" id="${prefix}-dval" type="number" placeholder="قیمت جدید (تومان) یا درصد" value="${active ? product.price : ""}" style="margin-bottom:10px" />
      <input class="input" id="${prefix}-ddays" type="number" min="0" placeholder="مدت تخفیف (روز) - خالی = نامحدود" value="${days}" style="margin-bottom:8px" />
      <input class="input" id="${prefix}-duses" type="number" min="0" placeholder="سقف تعداد خرید - خالی = نامحدود" value="${uses}" style="margin-bottom:6px" />
      <div class="muted" style="font-size:12px;margin-bottom:10px">اگر هر دو پر باشند، هرکدام زودتر برسد تخفیف تمام می‌شود.</div>`;
}

function readProductDiscount(prefix, base, errBox) {
  const mode = document.getElementById(prefix + "-dmode").value;
  const v = Number(document.getElementById(prefix + "-dval").value) || 0;
  const days = Math.max(Math.floor(Number(document.getElementById(prefix + "-ddays").value) || 0), 0);
  const uses = Math.max(Math.floor(Number(document.getElementById(prefix + "-duses").value) || 0), 0);
  if (mode === "none") return { price: base, compare_price: 0, discount_days: 0, discount_max_uses: 0 };
  if (mode === "price") {
    if (!(v > 0 && v < base)) { errBox.textContent = "قیمت جدید باید از قیمت اصلی کمتر باشد."; return null; }
    return { price: v, compare_price: base, discount_days: days, discount_max_uses: uses };
  }
  if (!(v >= 1 && v <= 99)) { errBox.textContent = "درصد تخفیف باید بین 1 تا 99 باشد."; return null; }
  return { price: Math.max(Math.round(base * (100 - v) / 100), 1), compare_price: base, discount_days: days, discount_max_uses: uses };
}

