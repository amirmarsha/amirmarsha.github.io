"use strict";
/* AI PHOTO STUDIO - single page web app (no build step, no external dependencies) */
const S = { lang: localStorage.getItem("aps_lang") || "he", user: null, csrf: null, styles: null, plans: null,
            paymentsMode: "dev", poll: null, filter: "all", project: null, launch: null, launchPoll: null };
const $ = (s, el = document) => el.querySelector(s);
const t = k => (I18N[S.lang][k] ?? I18N.en[k] ?? k);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmtBytes = b => b >= 1e12 ? (b/1e12).toFixed(1)+"TB" : b >= 1e9 ? (b/1e9).toFixed(1)+"GB" : b >= 1e6 ? (b/1e6).toFixed(1)+"MB" : Math.round(b/1e3)+"KB";
const fmtDate = ts => new Date(ts * 1000).toLocaleDateString(S.lang === "he" ? "he-IL" : "en-GB");
const num = n => Number(n).toLocaleString(S.lang === "he" ? "he-IL" : "en-US");
const styleName = k => { const p = (S.styles?.presets || []).find(x => x.key === k); return p ? p["name_" + S.lang] : k; };

async function api(method, url, body, isForm) {
  const h = {};
  if (S.csrf) h["X-CSRF-Token"] = S.csrf;
  if (body && !isForm) h["Content-Type"] = "application/json";
  const r = await fetch(url, { method, headers: h, body: isForm ? body : body ? JSON.stringify(body) : undefined, credentials: "same-origin" });
  let data = null;
  try { data = await r.json(); } catch (e) {}
  if (!r.ok) {
    const tr = data?.error && (I18N[S.lang]["e_" + data.error]);
    const e = new Error(tr || data?.message || t("err_generic")); e.status = r.status; e.code = data?.error; e.data = data; throw e;
  }
  return data;
}
const fill = (s, o) => Object.entries(o).reduce((a, [k, v]) => a.replaceAll("{" + k + "}", v), s);
const hashParams = () => new URLSearchParams((location.hash.split("?")[1]) || "");
async function loadLaunch() { try { S.launch = await api("GET", "/api/launch"); } catch (e) {} return S.launch; }
function seatsText() {
  const L = S.launch; if (!L) return "";
  if (!L.remaining) return fill(t("seats_full"), { n: L.total });
  if (L.remaining === 1) return fill(t("seat_one"), { n: L.total });
  return fill(t("seats_left"), { x: L.remaining, n: L.total });
}
function seatsWidget(big = false) {
  const L = S.launch; if (!L) return "";
  const dots = Array.from({ length: L.total }, (_, i) => `<i class="${i < L.taken ? "on" : ""}"></i>`).join("");
  return `<div class="seats ${big ? "big" : ""}" data-seats><div class="dots">${dots}</div><b class="sc">${seatsText()}</b></div>`;
}
function refreshSeatWidgets() {
  document.querySelectorAll("[data-seats]").forEach(el => { el.outerHTML = seatsWidget(el.classList.contains("big")); });
}
function startLaunchPoll() {
  clearInterval(S.launchPoll);
  S.launchPoll = setInterval(async () => {
    if (!document.querySelector("[data-seats]")) return;
    const before = JSON.stringify(S.launch); await loadLaunch();
    if (JSON.stringify(S.launch) !== before) refreshSeatWidgets();
  }, 10000);
}
function toast(msg, ms = 3200) {
  const el = document.createElement("div"); el.className = "toast"; el.textContent = msg;
  document.body.appendChild(el); setTimeout(() => el.remove(), ms);
}
function setLang(l) {
  S.lang = l; localStorage.setItem("aps_lang", l);
  document.documentElement.lang = l; document.documentElement.dir = l === "he" ? "rtl" : "ltr";
  if (S.user) api("PATCH", "/api/me", { lang: l }).catch(() => {});
  clearInterval(S.launchPoll);
  route();
}

/* ------------------------------------------------------------ header */
function header() {
  const r = location.hash || "#/";
  const on = h => r.startsWith(h) ? "on" : "";
  const links = S.user
    ? `<a class="${on('#/dashboard')}${on('#/project')}" href="#/dashboard">${t("nav_dashboard")}</a>
       <a class="${on('#/styles')}" href="#/styles">${t("nav_styles")}</a>
       <a class="${on('#/launch')}" href="#/launch">${t("nav_launch")}</a>
       <a class="${on('#/account')}" href="#/account">${t("nav_account")}</a>
       ${S.user.is_admin ? `<a class="${on('#/admin')}" href="#/admin">⚙ ${t("nav_admin")}</a>` : ""}`
    : `<a href="#/launch" class="${on('#/launch')}">${t("nav_launch")}</a><a href="#/privacy" class="${on('#/privacy')}">${t("nav_privacy")}</a>
       <a href="#/login">${t("nav_login")}</a><a class="btn gold sm" href="#/register" style="color:#141109">${S.launch && !S.launch.open ? t("join_waitlist") : t("nav_start")}</a>`;
  return `<header class="top"><div class="wrap">
    <a class="logo" href="#/${S.user ? 'dashboard' : ''}"><span class="mark">AI</span>AI PHOTO STUDIO<span class="betatag">BETA</span></a>
    <button class="btn ghost sm burger" id="burger">☰</button>
    <nav class="nav" id="nav">${links}<button class="lang" id="langBtn">${S.lang === "he" ? "EN" : "עב"}</button></nav>
  </div></header>`;
}
function mount(html) {
  $("#app").innerHTML = header() + html + `<footer><div class="wrap row between wrapf"><span>${t("footer")}</span><a href="#/privacy">${t("nav_privacy")}</a></div></footer>`;
  $("#langBtn").onclick = () => setLang(S.lang === "he" ? "en" : "he");
  $("#burger").onclick = () => $("#nav").classList.toggle("open");
  if (S.user && S.user.state !== "pending" && !S.user.is_admin) {
    const fb = document.createElement("button"); fb.className = "fbbtn"; fb.textContent = "✎ " + t("feedback");
    fb.onclick = feedbackModal; $("#app").appendChild(fb);
  }
  window.scrollTo(0, 0);
}

/* ------------------------------------------------------------ before / after slider */
function baSlider(before, after, cls = "") {
  return `<div class="ba ${cls}"><img src="${before}" alt=""><img class="after" src="${after}" alt="">
    <div class="handle"></div><span class="tag l">${t("before")}</span><span class="tag r">${t("after")}</span>
    <input type="range" min="0" max="100" value="50" aria-label="before after"></div>`;
}
function bindSliders(root = document) {
  root.querySelectorAll(".ba input[type=range]").forEach(inp => {
    const ba = inp.closest(".ba");
    const upd = () => {
      const v = inp.value, rtl = getComputedStyle(ba).direction === "rtl";
      // "after" is revealed from the left in both directions; handle sits at v%
      ba.querySelector(".after").style.clipPath = `inset(0 0 0 ${v}%)`;
      ba.querySelector(".handle").style.left = v + "%";
      void rtl;
    };
    inp.oninput = upd; upd();
  });
}

/* ------------------------------------------------------------ landing */
function landing() {
  const presets = S.styles?.presets || [];
  mount(`
  <div class="hero"><div class="wrap grid">
    <div>
      <div class="launchbar">✦ ${t("launch_msg")}</div>
      <h1 class="big">${t("hero_title")}</h1>
      <p class="lead">${t("hero_lead")}</p>
      ${seatsWidget(true)}
      <div class="row wrapf" style="margin-top:18px">
        <a class="btn gold lg" href="#/register">${S.launch && !S.launch.open ? t("join_waitlist") : t("hero_cta")}</a>
        <a class="btn ghost lg" href="#how">${t("hero_cta2")}</a>
      </div>
      <p class="small dim" style="margin-top:12px">${t("no_card")}</p>
      <div class="stats"><div><b>5,000+</b><span>${t("stat1")}</span></div><div><b>10</b><span>${t("stat2")}</span></div><div><b>100%</b><span>${t("stat3")}</span></div></div>
    </div>
    <div>${baSlider("/static/img/demo1-before.jpg", "/static/img/demo1-after.jpg")}</div>
  </div></div>
  <section style="background:var(--bg2)"><div class="wrap two" style="align-items:center">
    <div><h2 class="sec">${t("pain_title")}</h2><p class="lead" style="max-width:none">${t("pain_body")}</p></div>
    <div class="card"><ul class="ticks" style="margin:0">${t("pain_points").map(x => `<li style="color:var(--text);font-size:1.02rem;padding:9px 0">${x}</li>`).join("")}</ul></div>
  </div></section>
  <section><div class="wrap">
    <h2 class="sec">${t("feat_title")}</h2><p class="sub">${t("feat_sub")}</p>
    <div class="cards">${[["☀","f1"],["◐","f2"],["◉","f3"],["≋","f4"],["⌕","f5"],["◆","f6"]].map(([i,k]) =>
      `<div class="card"><div class="ico">${i}</div><h3>${t(k)}</h3><p>${t(k+"d")}</p></div>`).join("")}</div>
  </div></section>
  <section id="how" style="background:var(--bg2)"><div class="wrap">
    <h2 class="sec">${t("how_title")}</h2><div class="steps" style="margin-top:30px">
    ${["s1","s2","s3","s4"].map(k => `<div class="step"><h4>${t(k)}</h4><p>${t(k+"d")}</p></div>`).join("")}</div>
  </div></section>
  <section><div class="wrap two" style="align-items:center">
    <div><h2 class="sec">${t("styles_title")}</h2><p class="sub">${t("styles_sub")}</p>
      <div class="style-chips">${presets.map(p => `<span class="chip"><b>${esc(p["name_" + S.lang])}</b></span>`).join("")}</div></div>
    <div>${baSlider("/static/img/demo2-before.jpg", "/static/img/demo2-after.jpg")}</div>
  </div></section>
  <section style="background:var(--bg2)"><div class="wrap">
    <h2 class="sec">${t("privacy_title")}</h2>
    <div class="cards four">${t("privacy_points").map(p => `<div class="card"><div class="ico">🔒</div><p style="margin-top:12px;color:var(--text)">${p}</p></div>`).join("")}</div>
  </div></section>
  <section id="founders"><div class="wrap">${launchBlock()}</div></section>
  <section style="background:var(--bg2)"><div class="wrap prose" style="max-width:860px">
    <h2 class="sec">${t("faq_title")}</h2>
    ${t("faq").map(([q, a]) => `<details class="faq"><summary>${q}</summary><p>${a}</p></details>`).join("")}
  </div></section>
  <section><div class="wrap" style="text-align:center">
    <h2 class="sec">${t("final_title")}</h2><p class="sub" style="margin:0 auto 18px">${t("final_sub")}</p>
    <div style="display:flex;justify-content:center">${seatsWidget(true)}</div>
    <a class="btn gold lg" style="margin-top:16px" href="#/register">${S.launch && !S.launch.open ? t("join_waitlist") : t("launch_cta")}</a>
    <p class="small dim" style="margin-top:12px">${t("no_card")}</p>
  </div></section>`);
  bindSliders(); bindLaunchBlock(); startLaunchPoll();
}

/* ------------------------------------------------------------ pricing */
function pricingBlock() {
  const plans = S.plans || [];
  const cur = S.user?.plan;
  return `<h2 class="sec">${t("pricing_title")}</h2><p class="sub">${t("pricing_sub")}</p>
  <div class="plans">${plans.map(p => `<div class="plan ${p.key === 'pro' ? 'hl' : ''}">
    <div class="row between"><b>${esc(p["name_" + S.lang])}</b>${p.key === 'pro' ? `<span class="badge">${t("popular")}</span>` : ""}</div>
    <div class="price">$${p.price_usd}<small> ${t("per_month")}</small></div>
    <ul>${p["features_" + S.lang].map(f => `<li>${esc(f)}</li>`).join("")}</ul>
    ${cur === p.key ? `<button class="btn" disabled>${t("current")}</button>`
      : `<button class="btn ${p.key === 'pro' ? 'gold' : ''}" data-plan="${p.key}">${t("choose")}</button>`}
  </div>`).join("")}</div>
  ${S.paymentsMode === "dev" ? `<p class="note" style="margin-top:18px">ⓘ ${t("dev_payments")}</p>` : ""}`;
}
function bindPricing() {
  document.querySelectorAll("[data-plan]").forEach(b => b.onclick = async () => {
    if (!S.user) { location.hash = "#/register"; return; }
    try { const r = await api("POST", "/api/billing/change-plan", { plan: b.dataset.plan });
      S.user = r.user; toast(t("plan_changed")); route();
    } catch (e) { toast(e.message); }
  });
}
function pricingPage() { mount(`<div class="page"><div class="wrap">${pricingBlock()}</div></div>`); bindPricing(); }
function launchBlock() {
  const plan = (S.plans || []).find(p => p.key === "launch");
  const L = S.launch || { open: true, trial_days: 90 };
  const action = S.user ? `<a class="btn gold" href="#/dashboard">${t("nav_dashboard")}</a>`
    : L.open ? `<a class="btn gold lg" href="#/register">${t("launch_cta")}</a>` : waitlistForm();
  return `<div class="launchbox">
    <div class="launchbar">✦ ${t("launch_msg")}</div>
    <h2 class="sec" style="margin-top:16px">${t("launch_title")}</h2><p class="sub">${t("launch_sub")}</p>
    ${seatsWidget(true)}
    <div class="two" style="margin:26px 0">
      <div class="card"><h3 class="gold">${t("launch_get")}</h3><ul class="ticks">${(plan ? plan["features_" + S.lang] : []).map(f => `<li>${esc(f)}</li>`).join("")}
        <li>${fill(t("free_period"), { d: L.trial_days })}</li></ul></div>
      <div class="card"><h3>${t("launch_give")}</h3><ul class="ticks">${t("launch_gives").map(f => `<li>${esc(f)}</li>`).join("")}</ul>
        <p class="small dim" style="margin-top:12px">${t("paid_later")}</p></div>
    </div>
    <div class="row wrapf">${action}</div>
    <p class="small dim" style="margin-top:12px">${t("no_card")}</p></div>`;
}
function waitlistForm() {
  return `<form class="wl" id="wlf"><p style="margin:0 0 10px"><b>${t("closed_title")}</b><br><span class="small muted">${t("closed_sub")}</span></p>
    <div class="row wrapf"><input class="in grow" name="name" placeholder="${t("name")}" style="min-width:160px">
    <input class="in grow" name="email" type="email" required placeholder="${t("email")}" style="min-width:200px">
    <input name="website" class="hp" tabindex="-1" autocomplete="off">
    <button class="btn gold">${t("join_waitlist")}</button></div><div id="wlm"></div></form>`;
}
function bindLaunchBlock() {
  const f = $("#wlf"); if (!f) return;
  f.onsubmit = async e => {
    e.preventDefault();
    try { await api("POST", "/api/waitlist", Object.fromEntries(new FormData(f))); f.innerHTML = `<div class="msg ok">${t("waitlist_ok")}</div>`; }
    catch (err) { $("#wlm").innerHTML = `<div class="msg err" style="margin-top:10px">${esc(err.message)}</div>`; }
  };
}
async function launchPage() { await loadLaunch(); mount(`<div class="page"><div class="wrap">${launchBlock()}</div></div>`); bindLaunchBlock(); startLaunchPoll(); }
function privacyPage() { mount(`<div class="page"><div class="wrap prose">${t("privacy_page")}</div></div>`); }

/* ------------------------------------------------------------ auth */
async function authPage(mode) {
  await loadLaunch();
  const inv = hashParams().get("invite"), invEmail = hashParams().get("email") || "";
  if (mode === "register" && !inv && S.launch && !S.launch.open) {
    mount(`<div class="auth"><div class="box">${seatsWidget()}<div style="margin-top:18px">${waitlistForm()}</div>
      <p class="small muted" style="margin-top:16px"><a class="gold" href="#/login">${t("login")}</a></p></div></div>`);
    bindLaunchBlock(); startLaunchPoll(); return;
  }
  mount(`<div class="auth"><div class="box">
    ${mode === "register" ? (inv ? `<div class="msg ok">✦ ${t("invited")}</div>` : `<div class="launchbar small" style="margin-bottom:12px">✦ ${t("launch_msg")}</div>${seatsWidget()}<p class="small dim" style="margin:8px 0 16px">${t("no_card")}</p>`) : ""}
    <div class="tabs"><button class="${mode === 'login' ? 'on' : ''}" data-m="login">${t("login")}</button><button class="${mode === 'register' ? 'on' : ''}" data-m="register">${t("register")}</button></div>
    <div id="amsg"></div>
    <form id="af">
      ${mode === "register" ? `<label class="f"><span>${t("name")}</span><input class="in" name="name" required autocomplete="name"></label>` : ""}
      <label class="f"><span>${t("email")}</span><input class="in" name="email" type="email" required autocomplete="email" value="${esc(invEmail)}"></label>
      <input name="website" class="hp" tabindex="-1" autocomplete="off">
      <label class="f"><span>${t("password")}${mode === "register" ? " · " + t("pw_hint") : ""}</span><input class="in" name="password" type="password" required minlength="${mode === 'register' ? 8 : 1}" autocomplete="${mode === 'register' ? 'new-password' : 'current-password'}"></label>
      <button class="btn gold" style="width:100%;margin-top:6px">${mode === "register" ? t("create_account") : t("enter")}</button>
    </form>${mode === "login" ? `<p class="small" style="text-align:center;margin:16px 0 0"><a class="gold" href="#/forgot">${t("forgot")}</a></p>` : ""}</div></div>`);
  document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => location.hash = "#/" + b.dataset.m);
  $("#af").onsubmit = async e => {
    e.preventDefault();
    const f = Object.fromEntries(new FormData(e.target)); f.lang = S.lang; if (inv) f.invite = inv;
    try {
      const r = await api("POST", "/api/auth/" + mode, f);
      S.user = r.user; S.csrf = r.csrf; location.hash = r.user.state === "pending" ? "#/pending" : r.user.is_admin ? "#/admin" : "#/dashboard";
    } catch (err) {
      $("#amsg").innerHTML = `<div class="msg err">${esc(err.message)}</div>`;
      if (err.data?.launch) { S.launch = err.data.launch; refreshSeatWidgets(); if (!S.launch.open && !inv) setTimeout(() => authPage("register"), 1800); }
    }
  };
}

/* ------------------------------------------------------------ first-time setup */
function setupPage(open) {
  mount(`<div class="auth"><div class="box"><h2 style="margin-top:0">${open ? t("setup_title") : t("setup_closed")}</h2>
    ${open ? `<p class="small muted">${t("setup_sub")}</p><div id="sm"></div><form id="sf">
      <label class="f"><span>${t("name")}</span><input class="in" name="name" required></label>
      <label class="f"><span>${t("email")}</span><input class="in" name="email" type="email" required></label>
      <label class="f"><span>${t("setup_pw")}</span><input class="in" name="password" type="password" minlength="12" required autocomplete="new-password"></label>
      <button class="btn gold" style="width:100%">${t("setup_btn")}</button></form>` : ""}</div></div>`);
  if (!open) return;
  $("#sf").onsubmit = async e => {
    e.preventDefault();
    try { const r = await api("POST", "/api/setup", Object.fromEntries(new FormData(e.target))); S.user = r.user; S.csrf = r.csrf; S.setup = null; location.hash = "#/admin"; route(); }
    catch (err) { $("#sm").innerHTML = `<div class="msg err">${esc(err.message)}</div>`; }
  };
}

/* ------------------------------------------------------------ password reset */
function forgotPage() {
  mount(`<div class="auth"><div class="box"><h2 style="margin-top:0">${t("forgot_title")}</h2><p class="small muted">${t("forgot_sub")}</p>
    <div id="fm"></div><form id="ff"><label class="f"><span>${t("email")}</span><input class="in" name="email" type="email" required autocomplete="email"></label>
    <button class="btn gold" style="width:100%">${t("forgot_btn")}</button></form>
    <p class="small" style="text-align:center;margin:16px 0 0"><a class="gold" href="#/login">${t("back_login")}</a></p></div></div>`);
  $("#ff").onsubmit = async e => {
    e.preventDefault();
    try { await api("POST", "/api/auth/forgot", Object.fromEntries(new FormData(e.target))); $("#ff").remove(); $("#fm").innerHTML = `<div class="msg ok">${t("forgot_sent")}</div>`; }
    catch (err) { $("#fm").innerHTML = `<div class="msg err">${esc(err.message)}</div>`; }
  };
}
function resetPage() {
  const token = hashParams().get("token") || "";
  mount(`<div class="auth"><div class="box"><h2 style="margin-top:0">${t("reset_title")}</h2><div id="rm"></div>
    <form id="rf"><label class="f"><span>${t("new_pw")} · ${t("pw_hint")}</span><input class="in" name="password" type="password" minlength="8" required autocomplete="new-password"></label>
    <label class="f"><span>${t("pw_repeat")}</span><input class="in" name="password2" type="password" minlength="8" required autocomplete="new-password"></label>
    <button class="btn gold" style="width:100%">${t("reset_btn")}</button></form></div></div>`);
  $("#rf").onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    if (f.password !== f.password2) { $("#rm").innerHTML = `<div class="msg err">${t("pw_mismatch")}</div>`; return; }
    try {
      await api("POST", "/api/auth/reset", { token, password: f.password });
      S.user = S.csrf = null;
      $("#rf").remove(); $("#rm").innerHTML = `<div class="msg ok">${t("reset_ok")}</div><a class="btn gold" style="width:100%" href="#/login">${t("login")}</a>`;
    } catch (err) { $("#rm").innerHTML = `<div class="msg err">${esc(err.message)}</div>`; }
  };
}

/* ------------------------------------------------------------ verification */
function pendingPage() {
  mount(`<div class="auth"><div class="box" style="text-align:center">
    <div class="ico" style="margin:0 auto 14px;width:56px;height:56px;font-size:1.6rem">✉</div>
    <h2 style="margin:0 0 8px">${t("pending_title")}</h2>
    <p class="muted">${fill(t("pending_sub"), { e: `<b dir="ltr">${esc(S.user.email)}</b>`, h: 24 })}</p>
    <div id="pm"></div>
    <div class="row" style="justify-content:center;margin-top:16px"><button class="btn gold" id="rs">${t("resend")}</button><button class="btn ghost" id="lo">${t("logout")}</button></div>
    <p class="small dim" style="margin-top:16px">${t("wrong_email")}</p></div></div>`);
  $("#rs").onclick = async () => { try { await api("POST", "/api/auth/resend"); $("#pm").innerHTML = `<div class="msg ok">${t("resent")}</div>`; } catch (e) { $("#pm").innerHTML = `<div class="msg err">${esc(e.message)}</div>`; } };
  $("#lo").onclick = async () => { await api("POST", "/api/auth/logout"); S.user = S.csrf = null; location.hash = "#/"; };
  clearInterval(S.poll);
  S.poll = setInterval(async () => {           // verified in another tab / on the phone -> continue automatically
    if (location.hash !== "#/pending") { clearInterval(S.poll); return; }
    try { await refreshMe(); if (S.user.state !== "pending") { clearInterval(S.poll); location.hash = "#/dashboard"; } } catch (e) {}
  }, 4000);
}
async function verifyPage() {
  mount(`<div class="auth"><div class="box" style="text-align:center" id="vb"><div class="spinner" style="margin:0 auto 12px"></div>${t("verifying")}</div></div>`);
  try {
    await api("GET", "/api/auth/verify?token=" + encodeURIComponent(hashParams().get("token") || ""));
    try { await refreshMe(); } catch (e) {}
    $("#vb").innerHTML = `<div class="ico" style="margin:0 auto 12px">✓</div><h2>${t("verified_ok")}</h2>
      <a class="btn gold" href="${S.user ? "#/dashboard" : "#/login"}">${S.user ? t("nav_dashboard") : t("login")}</a>`;
  } catch (e) { $("#vb").innerHTML = `<div class="msg err">${t("verify_fail")}</div><a class="btn" href="#/login">${t("login")}</a>`; }
}
function feedbackModal() {
  let rating = 0;
  const m = modal(`<h2 style="margin-top:0">${t("feedback_title")}</h2><p class="small muted">${t("feedback_sub")}</p>
    <div class="stars" id="st">${[1,2,3,4,5].map(i => `<button type="button" data-r="${i}">★</button>`).join("")}</div>
    <textarea class="in" id="fbm" rows="5" maxlength="4000"></textarea><div id="fbr"></div>
    <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn ghost" id="fx">${t("cancel")}</button><button class="btn gold" id="fs">${t("send")}</button></div>`);
  m.querySelectorAll("#st button").forEach(b => b.onclick = () => { rating = +b.dataset.r; m.querySelectorAll("#st button").forEach(x => x.classList.toggle("on", +x.dataset.r <= rating)); });
  $("#fx", m).onclick = () => m.remove();
  $("#fs", m).onclick = async () => {
    try { await api("POST", "/api/feedback", { rating, message: $("#fbm", m).value, page: location.hash }); m.remove(); toast(t("thanks")); }
    catch (e) { $("#fbr", m).innerHTML = `<div class="msg err" style="margin-top:10px">${esc(e.message)}</div>`; }
  };
}

/* ------------------------------------------------------------ admin */
const ago = ts => { if (!ts) return t("never"); const d = (Date.now() / 1000 - ts); if (d < 3600) return Math.max(1, Math.round(d / 60)) + "m"; if (d < 86400) return Math.round(d / 3600) + "h"; return Math.round(d / 86400) + "d"; };
async function adminPage() {
  const o = await api("GET", "/api/admin/overview");
  S.launch = o.launch;
  const T = o.totals;
  const stPill = u => `<span class="pill ${{active: "done", pending: "warn", expired: "bad", cancelled: "bad"}[u.state] || ""}">${u.is_admin ? t("st_admin") : t("st_" + u.state)}</span>`;
  const members = o.users.filter(u => !u.is_admin);
  const actions = u => {
    const b = [];
    if (u.state === "pending") b.push(`<button class="btn sm gold" data-a="verify" data-u="${u.id}">${t("adm_grant")}</button>`);
    if (u.state === "active" || u.state === "expired") b.push(`<button class="btn sm" data-a="extend" data-u="${u.id}">${t("adm_extend")}</button>`, `<button class="btn sm" data-a="reset-quota" data-u="${u.id}">${t("adm_reset")}</button>`);
    if (u.state === "cancelled") b.push(`<button class="btn sm gold" data-a="reactivate" data-u="${u.id}">${t("adm_reactivate")}</button>`);
    else b.push(`<button class="btn sm ghost" data-a="cancel" data-u="${u.id}">${t("adm_cancel")}</button>`);
    b.push(`<button class="btn sm danger" data-a="delete" data-u="${u.id}">${t("adm_delete")}</button>`);
    return b.join("");
  };
  mount(`<div class="page"><div class="wrap">
    <div class="ph"><h1>${t("adm_title")}</h1><button class="btn ghost sm" id="rf">↻</button></div>
    <div class="panel">${seatsWidget(true)}</div>
    <div class="meters four">
      ${[["adm_active", T.active], ["adm_pending", T.pending], ["adm_edited", num(T.images_edited)], ["adm_wait", T.waitlist], ["adm_fb", T.feedback], ["storage", fmtBytes(T.storage_used)]]
        .map(([k, v]) => `<div class="meter"><div class="small muted">${t(k)}</div><div class="v">${v}</div></div>`).join("")}
    </div>
    <div class="panel"><h2>${t("adm_users")} · ${members.length}</h2><div class="tablewrap"><table class="tbl">
      <thead><tr><th>${t("name")}</th><th>${t("adm_seat")}</th><th>${t("adm_status")}</th><th>${t("adm_usage")}</th><th>${t("adm_storage")}</th><th>${t("adm_trial")}</th><th>${t("adm_last")}</th><th></th></tr></thead>
      <tbody>${members.map(u => `<tr>
        <td><b>${esc(u.name)}</b><div class="small dim" dir="ltr">${esc(u.email)}</div><div class="small dim">${t("adm_joined")} ${fmtDate(u.created_at)}</div></td>
        <td>${u.seat_no ? (u.seat_kind === "granted" ? `<span class="pill dup">${t("granted")}</span>` : "#" + u.seat_no) : "—"}</td>
        <td>${stPill(u)}</td>
        <td><b dir="ltr">${num(u.images_used)} / ${num(o.beta_quota)}</b> <div class="bar" style="margin:4px 0;max-width:120px"><i style="width:${Math.min(100, u.images_used / o.beta_quota * 100)}%"></i></div><span class="small dim">${num(u.images_total)} ${t("edited")}</span><div class="small dim">${num(u.projects)} ${t("projects_w")} · ${num(u.images_uploaded)} ${t("photos")}${u.feedback_count ? ` · ✎ ${u.feedback_count}` : ""}</div></td>
        <td>${fmtBytes(u.storage_used)}</td>
        <td>${u.trial_ends_at ? fmtDate(u.trial_ends_at) : "—"}</td>
        <td>${ago(u.last_active_at)}</td>
        <td><div class="row wrapf" style="gap:6px">${actions(u)}</div></td></tr>`).join("") || `<tr><td colspan="8" class="muted">—</td></tr>`}
      </tbody></table></div></div>
    <div class="panel"><h2>⚑ ${t("adm_reports")} · ${o.reports.filter(r => r.status === "open").length}</h2><div style="max-height:520px;overflow:auto">
      ${o.reports.map(r => `<div class="rep ${r.status}"><div class="row between wrapf"><b>${esc(r.user || "—")} · <span dir="ltr" class="small">${esc(r.filename || "")}</span></b><span class="small dim">${fmtDate(r.created_at)} · ${esc(styleName(r.style))}</span></div>
        <div class="row wrapf" style="gap:6px;margin:6px 0">${r.reasons.map(x => `<span class="pill warn">${t("rs_" + x)}</span>`).join("")}</div>
        ${r.comment ? `<div style="white-space:pre-wrap">${esc(r.comment)}</div>` : ""}
        <div class="small dim" dir="ltr" style="margin-top:4px">EV ${r.numbers.exposure_ev} · WB ${(r.numbers.wb || []).join("/")} · ${esc(r.numbers.metering || "")} · noise ${r.numbers.noise?.toFixed?.(1)} · L ${r.numbers.median_L?.toFixed?.(2)} · ${r.numbers.size?.join("×")}</div>
        ${r.share_image ? `<div class="row" style="gap:8px;margin-top:8px"><img class="repimg" src="/api/admin/reports/${r.id}/before"><img class="repimg" src="/api/admin/reports/${r.id}/after"></div>` : `<div class="small dim" style="margin-top:6px">🔒 ${t("adm_not_shared")}</div>`}
        ${r.status === "open" ? `<button class="btn sm ghost" style="margin-top:8px" data-res="${r.id}">✓ ${t("adm_resolve")}</button>` : ""}</div>`).join("") || `<p class="muted small">—</p>`}</div></div>
    <div class="two">
      <div class="panel"><h2>${t("adm_invite")}</h2>
        <form id="invf" class="row wrapf"><input class="in grow" type="email" name="email" required placeholder="${t("email")}" style="min-width:200px"><button class="btn gold">${t("adm_invite_btn")}</button></form>
        <div id="invm"></div>
        <h2 style="margin-top:22px">${t("adm_wait")} · ${o.waitlist.length}</h2>
        ${o.waitlist.map(w => `<div class="row between" style="padding:8px 0;border-bottom:1px solid var(--line)"><div><b>${esc(w.name || "—")}</b> <span class="small dim" dir="ltr">${esc(w.email)}</span>
          <div class="small dim">${fmtDate(w.created_at)}${w.invited_at ? " · ✓ " + t("adm_invite_from_wl") : ""}</div></div>
          <div class="row" style="gap:6px"><button class="btn sm" data-inv="${esc(w.email)}">${t("adm_invite_from_wl")}</button><button class="btn sm danger" data-wl="${w.id}">✕</button></div></div>`).join("") || `<p class="muted small">—</p>`}
      </div>
      <div class="panel"><h2>${t("adm_fb")} · ${o.feedback.length}</h2><div style="max-height:420px;overflow:auto">
        ${o.feedback.map(f => `<div style="padding:10px 0;border-bottom:1px solid var(--line)"><div class="row between"><b>${esc(f.name || "—")}</b><span class="gold">${"★".repeat(f.rating || 0)}</span></div>
          <div style="white-space:pre-wrap;margin:4px 0">${esc(f.message)}</div><div class="small dim">${fmtDate(f.created_at)} · ${esc(f.page || "")}</div></div>`).join("") || `<p class="muted small">—</p>`}</div></div>
    </div>
    <div class="two">
      <div class="panel"><h2>${t("adm_outbox")}</h2>${o.smtp ? "" : `<p class="note small">ⓘ ${t("adm_no_smtp")}</p>`}<div style="max-height:360px;overflow:auto">
        ${o.outbox.map(m => `<div style="padding:8px 0;border-bottom:1px solid var(--line)"><div class="row between"><span class="small" dir="ltr">${esc(m.to_email)}</span><span class="pill ${m.status === "sent" ? "done" : m.status === "failed" ? "bad" : "warn"}">${esc(m.status)}</span></div>
          <div class="small muted">${esc(m.subject)} · ${ago(m.created_at)}</div>${m.link ? `<button class="btn sm ghost" style="margin-top:6px" data-copy="${esc(m.link)}">⧉ ${t("adm_copy")}</button>` : ""}</div>`).join("") || `<p class="muted small">—</p>`}</div></div>
      <div class="panel"><h2>${t("adm_audit")}</h2><div style="max-height:360px;overflow:auto">
        ${o.audit.map(a => `<div class="small" style="padding:6px 0;border-bottom:1px solid var(--line)">${fmtDate(a.created_at)} · <b>${esc(a.action)}</b> <span class="dim" dir="ltr">${esc(a.target || "")} ${esc(a.detail || "")}</span></div>`).join("") || `<p class="muted small">—</p>`}</div></div>
    </div>
  </div></div>`);
  $("#rf").onclick = adminPage;
  document.querySelectorAll("[data-res]").forEach(b => b.onclick = async () => { await api("POST", `/api/admin/reports/${b.dataset.res}/resolve`); adminPage(); });
  const copy = async txt => { try { await navigator.clipboard.writeText(txt); toast(t("copied")); } catch (e) { prompt(t("adm_copy"), txt); } };
  document.querySelectorAll("[data-copy]").forEach(b => b.onclick = () => copy(b.dataset.copy));
  document.querySelectorAll("[data-a]").forEach(b => b.onclick = async () => {
    const id = b.dataset.u, a = b.dataset.a;
    try {
      if (a === "extend") { const d = prompt(t("adm_days"), "30"); if (!d) return; await api("POST", `/api/admin/users/${id}/extend`, { days: +d }); }
      else if (a === "cancel") { if (!confirm(t("adm_confirm_cancel"))) return; await api("POST", `/api/admin/users/${id}/cancel`, { release_seat: true }); }
      else if (a === "delete") { if (!confirm(t("adm_confirm_delete"))) return; await api("DELETE", `/api/admin/users/${id}`); }
      else if (a === "reset-quota") { if (!confirm(t("adm_confirm_reset"))) return; await api("POST", `/api/admin/users/${id}/reset-quota`); }
      else await api("POST", `/api/admin/users/${id}/${a}`);
      toast(t("saved")); adminPage();
    } catch (e) { toast(e.message); }
  });
  const invite = async email => {
    try { const r = await api("POST", "/api/admin/invite", { email, lang: S.lang }); $("#invm").innerHTML = `<div class="msg ok" style="margin-top:10px">${t("adm_invite_ok")}<br><span class="small" dir="ltr" style="word-break:break-all">${esc(r.link)}</span></div>`; copy(r.link); setTimeout(adminPage, 2500); }
    catch (e) { $("#invm").innerHTML = `<div class="msg err" style="margin-top:10px">${esc(e.message)}</div>`; }
  };
  $("#invf").onsubmit = e => { e.preventDefault(); invite(e.target.email.value); };
  document.querySelectorAll("[data-inv]").forEach(b => b.onclick = () => invite(b.dataset.inv));
  document.querySelectorAll("[data-wl]").forEach(b => b.onclick = async () => { await api("DELETE", "/api/admin/waitlist/" + b.dataset.wl); adminPage(); });
}

/* ------------------------------------------------------------ dashboard */
async function refreshMe() { const r = await api("GET", "/api/me"); S.user = r.user; S.csrf = r.csrf; S.paymentsMode = r.payments_mode; }
function meters() {
  const u = S.user.usage, plan = (S.plans || []).find(p => p.key === S.user.plan);
  const pct = (a, b) => Math.min(100, b ? a / b * 100 : 0).toFixed(1);
  return `<div class="meters">
    <div class="meter"><div class="small muted">${u.beta ? t("beta_used") : t("images_month")}</div><div class="v"><span dir="ltr">${num(u.images_used)} <span class="dim small">/ ${num(u.images_limit)}</span></span></div><div class="bar"><i style="width:${pct(u.images_used, u.images_limit)}%"></i></div>
      <div class="small dim" style="margin-top:6px">${u.beta ? fill(t("beta_left"), { x: num(Math.max(0, u.images_limit - u.images_used)) }) : t("resets") + fmtDate(u.period_resets_at)}</div></div>
    <div class="meter"><div class="small muted">${t("storage")}</div><div class="v"><span dir="ltr">${fmtBytes(u.storage_used)} <span class="dim small">/ ${fmtBytes(u.storage_limit)}</span></span></div><div class="bar"><i style="width:${pct(u.storage_used, u.storage_limit)}%"></i></div></div>
    <div class="meter"><div class="small muted">${t("plan")}</div><div class="v gold">${esc(plan ? plan["name_" + S.lang] : S.user.plan)}</div>
      ${S.user.trial_ends_at ? `<div class="small dim">${t("free_until")}${fmtDate(S.user.trial_ends_at)}</div>` : ""}</div>
  </div>${S.user.state === "expired" ? `<div class="msg err" style="margin:-12px 0 24px">${t("trial_over")}</div>` : ""}
  ${u.beta && u.images_used >= u.images_limit ? `<div class="msg err" style="margin:-12px 0 24px">${t("beta_full")}</div>` : ""}`;
}
async function dashboard() {
  await refreshMe();
  const { projects } = await api("GET", "/api/projects");
  mount(`<div class="page"><div class="wrap">
    <div class="ph"><h1>${t("my_projects")}</h1><button class="btn gold" id="np">＋ ${t("new_project")}</button></div>
    ${meters()}
    ${projects.length ? `<div class="pgrid">${projects.map(p => `<div class="pcard" data-id="${p.id}">
        <div class="cv" ${p.cover ? `style="background-image:url('/api/images/${p.cover}/${p.cover_done ? 'thumb_after' : 'thumb'}')"` : ""}>${p.cover ? "" : "◇"}</div>
        <div class="meta"><h3>${esc(p.name)}</h3><div class="small muted">${esc(styleName(p.style))} · ${num(p.total)} ${t("photos")} · ${num(p.counts.done || 0)} ${t("edited")}</div>
          ${(p.counts.queued || 0) + (p.counts.processing || 0) ? `<div class="bar" style="margin-top:10px"><i style="width:${(p.counts.done || 0) / Math.max(1, (p.counts.done || 0) + (p.counts.queued || 0) + (p.counts.processing || 0)) * 100}%"></i></div>` : ""}</div>
      </div>`).join("")}</div>` : `<div class="empty">${t("no_projects")}<br><br><button class="btn gold" id="np2">＋ ${t("new_project")}</button></div>`}
  </div></div>`);
  document.querySelectorAll(".pcard").forEach(c => c.onclick = () => location.hash = "#/project/" + c.dataset.id);
  [$("#np"), $("#np2")].forEach(b => b && (b.onclick = newProjectModal));
}
function modal(html, cls = "") {
  const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = `<div class="mbox ${cls}" style="position:relative">${html}</div>`;
  m.onclick = e => { if (e.target === m) m.remove(); };
  document.body.appendChild(m);
  const onKey = e => { if (e.key === "Escape") { m.remove(); document.removeEventListener("keydown", onKey); } };
  document.addEventListener("keydown", onKey);
  return m;
}
function styleOptions(selected, profiles = [], selectedProfile = null) {
  return S.styles.presets.map(p => `<option value="${p.key}" ${!selectedProfile && p.key === selected ? "selected" : ""}>${esc(p["name_" + S.lang])}</option>`).join("")
    + (profiles.length ? `<optgroup label="${t("my_styles")}">${profiles.map(p => `<option value="profile:${p.id}" ${selectedProfile === p.id ? "selected" : ""}>★ ${esc(p.name)}</option>`).join("")}</optgroup>` : "");
}
async function newProjectModal() {
  const { profiles } = await api("GET", "/api/profiles");
  const m = modal(`<h2 style="margin-top:0">${t("new_project")}</h2>
    <form id="npf"><label class="f"><span>${t("project_name")}</span><input class="in" name="name" required maxlength="100" placeholder="${S.lang === 'he' ? 'חתונה – נועה ואיתי' : 'Smith wedding'}"></label>
    <label class="f"><span>${t("style")}</span><select class="in" name="style">${styleOptions("wedding", profiles)}</select></label>
    <p class="small muted" id="sdesc"></p>
    <div class="row" style="justify-content:flex-end;margin-top:8px"><button type="button" class="btn ghost" id="cx">${t("cancel")}</button><button class="btn gold">${t("create")}</button></div></form>`);
  const sel = $("select", m), desc = () => { const p = S.styles.presets.find(x => x.key === sel.value); $("#sdesc").textContent = p ? p["desc_" + S.lang] : ""; };
  sel.onchange = desc; desc();
  $("#cx", m).onclick = () => m.remove();
  $("#npf", m).onsubmit = async e => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.target));
    const isProf = f.style.startsWith("profile:");
    const r = await api("POST", "/api/projects", { name: f.name, style: isProf ? "portrait" : f.style });
    if (isProf) await api("PATCH", `/api/projects/${r.project.id}`, { profile_id: +f.style.split(":")[1] });
    m.remove(); location.hash = "#/project/" + r.project.id;
  };
  setTimeout(() => $("input", m).focus(), 50);
}

/* ------------------------------------------------------------ project */
const UP = { queue: [], active: 0, done: 0, total: 0, failed: 0 };
async function projectPage(id) {
  const [{ profiles }] = await Promise.all([api("GET", "/api/profiles")]);
  let data;
  try { data = await api("GET", `/api/projects/${id}`); } catch (e) { location.hash = "#/dashboard"; return; }
  S.project = data; S.filter = "all";
  const p = data.project;
  mount(`<div class="page"><div class="wrap">
    <div class="ph"><div><a class="small muted" href="#/dashboard">← ${t("my_projects")}</a><h1>${esc(p.name)}</h1>
      <div class="small dim">${t("expires")}${fmtDate(p.expires_at)}</div></div>
      <div class="row wrapf"><button class="btn danger sm" id="delp">${t("delete_project")}</button></div></div>
    <div class="toolbar">
      <select class="in" id="stsel" style="width:auto;min-width:190px">${styleOptions(p.style, profiles, p.profile_id)}</select>
      <label class="switch small"><input type="checkbox" id="skd"><span>${t("skip_dupes")}</span></label>
      <label class="switch small"><input type="checkbox" id="skb"><span>${t("skip_blurry")}</span></label>
      <span class="grow"></span>
      <span class="chip small" id="qchip"></span>
      <button class="btn ghost" id="rra" title="${t("rerun_all")}">↻</button>
      <button class="btn" id="dlz">⇩ ${t("download_zip")}</button>
      <button class="btn gold" id="run">✦ ${t("run")}</button>
    </div>
    <div class="drop" id="drop"><div class="ico" style="margin:0 auto">⇪</div><b>${t("drop_title")}</b><span class="small muted">${t("drop_sub")}</span>
      <div class="row" style="justify-content:center;margin-top:14px"><button class="btn sm" id="pf">${t("choose_files")}</button><button class="btn sm" id="pd">${t("choose_folder")}</button></div>
      <input type="file" id="fi" multiple accept=".jpg,.jpeg,.png,.tif,.tiff,.webp" hidden><input type="file" id="fd" webkitdirectory multiple hidden></div>
    <div id="prog"></div>
    <div class="filters" id="filters"></div>
    <div class="igrid" id="grid"></div>
  </div></div>`);
  $("#stsel").onchange = async e => {
    const v = e.target.value;
    await api("PATCH", `/api/projects/${id}`, v.startsWith("profile:") ? { profile_id: +v.split(":")[1] } : { style: v });
    toast(t("saved"));
  };
  $("#delp").onclick = async () => { if (!confirm(t("confirm_delete_project"))) return; await api("DELETE", `/api/projects/${id}`); location.hash = "#/dashboard"; };
  $("#dlz").onclick = () => { location.href = `/api/projects/${id}/download`; };
  $("#rra").onclick = async () => {
    try { const r = await api("POST", `/api/projects/${id}/process`, { reprocess_all: true, skip_duplicates: $("#skd").checked, skip_blurry: $("#skb").checked });
      toast(r.queued ? t("queued_n") + num(r.queued) : t("nothing_to_run")); refreshProject(id); } catch (e) { toast(e.message); }
  };
  $("#run").onclick = async () => {
    const anyDone = S.project.images.some(i => i.status === "done");
    const allDone = S.project.images.length && S.project.images.every(i => i.status === "done");
    try {
      const r = await api("POST", `/api/projects/${id}/process`, { skip_duplicates: $("#skd").checked, skip_blurry: $("#skb").checked, reprocess_all: allDone && anyDone });
      toast(r.queued ? t("queued_n") + num(r.queued) : t("nothing_to_run")); refreshProject(id);
    } catch (e) { toast(e.message); }
  };
  const drop = $("#drop");
  $("#pf").onclick = e => { e.stopPropagation(); $("#fi").click(); };
  $("#pd").onclick = e => { e.stopPropagation(); $("#fd").click(); };
  drop.onclick = () => $("#fi").click();
  $("#fi").onchange = e => enqueueFiles(id, [...e.target.files]);
  $("#fd").onchange = e => enqueueFiles(id, [...e.target.files]);
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = async e => {
    e.preventDefault(); drop.classList.remove("over");
    const items = [...(e.dataTransfer.items || [])].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
    const files = items.length ? (await Promise.all(items.map(walkEntry))).flat() : [...e.dataTransfer.files];
    enqueueFiles(id, files);
  };
  renderProject(); startPolling(id);
}
function walkEntry(entry) {
  return new Promise(res => {
    if (entry.isFile) entry.file(f => res([f]), () => res([]));
    else if (entry.isDirectory) {
      const reader = entry.createReader(), all = [];
      const read = () => reader.readEntries(async ents => {
        if (!ents.length) { res((await Promise.all(all.map(walkEntry))).flat()); return; }
        all.push(...ents); read();
      }, () => res([]));
      read();
    } else res([]);
  });
}
function enqueueFiles(pid, files) {
  const ok = files.filter(f => /\.(jpe?g|png|tiff?|webp)$/i.test(f.name) && !f.name.startsWith("."));
  if (!ok.length) return;
  UP.queue.push(...ok.map(f => ({ f, pid }))); UP.total += ok.length;
  for (let i = 0; i < 4; i++) pumpUploads();
  renderProgress();
}
async function pumpUploads() {
  if (UP.active >= 4 || !UP.queue.length) return;
  const { f, pid } = UP.queue.shift(); UP.active++;
  const fd = new FormData(); fd.append("file", f, f.name);
  try { await api("POST", `/api/projects/${pid}/images`, fd, true); S.dirty = true; }
  catch (e) {
    UP.failed++;
    if (e.status === 402 || e.status === 403) { toast(e.message, 6000); UP.total -= UP.queue.length; UP.queue = []; }
  }
  UP.active--; UP.done++; renderProgress();
  if (UP.queue.length) pumpUploads();
  else if (!UP.active) { refreshProject(pid); setTimeout(() => { UP.done = UP.total = UP.failed = 0; renderProgress(); }, 1200); }
}
function renderQuotaChip() {
  const c = $("#qchip"); if (!c || !S.user) return;
  const u = S.user.usage; c.dir = "ltr"; c.textContent = `${num(u.images_used)} / ${num(u.images_limit)}`; c.title = u.beta ? t("beta_used") : t("images_month");
}
function renderProgress() {
  renderQuotaChip();
  const el = $("#prog"); if (!el || !S.project) return;
  const imgs = S.project.images, n = imgs.length;
  const c = s => imgs.filter(i => i.status === s).length;
  const done = c("done"), active = c("queued") + c("processing"), analyzing = c("uploaded");
  let html = "";
  if (UP.total) html += `<div class="prog"><div class="row between"><b>${t("uploading")} ${num(UP.done)} ${t("of")} ${num(UP.total)}</b>${UP.failed ? `<span class="small" style="color:var(--bad)">✕ ${UP.failed}</span>` : ""}</div><div class="bar"><i style="width:${UP.done / UP.total * 100}%"></i></div></div>`;
  if (active) {
    const tot = done + active;
    const eta = S.project.eta_seconds || 0, etaTxt = eta ? " · " + fill(t("eta"), { m: eta >= 90 ? Math.round(eta / 60) + " " + t("min_short") : eta + " " + t("sec_short") }) : "";
    html += `<div class="prog"><div class="row between"><b><span class="spinner" style="display:inline-block;width:14px;height:14px;border-width:2px;vertical-align:-2px"></span>&nbsp; ${t("processing")} ${num(done)} ${t("of")} ${num(tot)}</b><span class="small muted">${Math.round(done / tot * 100)}%${etaTxt}</span></div><div class="bar"><i style="width:${done / tot * 100}%"></i></div></div>`;
  } else if (analyzing) {
    html += `<div class="prog"><div class="row between"><b>${t("analyzing")}…</b><span class="small muted">${num(n - analyzing)} / ${num(n)}</span></div><div class="bar"><i style="width:${(n - analyzing) / n * 100}%"></i></div></div>`;
  } else if (n && done === n) {
    html += `<div class="prog"><b class="gold">✓ ${t("done_all")}</b> <span class="small muted">· ${num(n)} ${t("photos")}</span></div>`;
  }
  el.innerHTML = html;
}
function flagPills(i) {
  return (i.flags || []).filter(f => f !== "low_resolution" || true).map(f => `<span class="pill ${f === 'blurry' ? 'bad' : 'warn'}">${t("fl_" + f)}</span>`).join("")
    + (i.duplicate_of ? `<span class="pill dup">${t("dup")}</span>` : "");
}
function statusPill(i) {
  const cls = { done: "done", failed: "bad", processing: "proc", queued: "proc" }[i.status] || "";
  return `<span class="pill ${cls}">${t("st_" + i.status)}</span>`;
}
function renderProject() {
  const imgs = S.project.images;
  const groups = { all: imgs, done: imgs.filter(i => i.status === "done"), pending: imgs.filter(i => i.status !== "done"),
    flag: imgs.filter(i => (i.flags || []).some(f => ["blurry", "overexposed", "underexposed"].includes(f))), dup: imgs.filter(i => i.duplicate_of) };
  $("#filters").innerHTML = Object.entries(groups).map(([k, v]) => `<button data-f="${k}" class="${S.filter === k ? 'on' : ''}">${t("f_" + k)} · ${num(v.length)}</button>`).join("");
  document.querySelectorAll("#filters button").forEach(b => b.onclick = () => { S.filter = b.dataset.f; renderProject(); });
  const list = groups[S.filter];
  const grid = $("#grid");
  const keep = new Set(list.map(i => String(i.id)));
  [...grid.children].forEach(c => { if (!keep.has(c.dataset.id)) c.remove(); });
  list.forEach((i, idx) => {
    let card = grid.querySelector(`[data-id="${i.id}"]`);
    const sig = i.status + i.updated_at + i.duplicate_of + (i.flags || []).join();
    if (!card) { card = document.createElement("div"); card.className = "icard"; card.dataset.id = i.id; card.onclick = () => viewer(i.id); }
    if (card.dataset.sig !== sig) {
      card.dataset.sig = sig;
      const hasThumb = i.status !== "uploaded";
      const src = i.status === "done" ? `/api/images/${i.id}/thumb_after?v=${i.updated_at}` : `/api/images/${i.id}/thumb`;
      card.innerHTML = (hasThumb ? `<img loading="lazy" src="${src}" alt="${esc(i.filename)}">` : "")
        + (["uploaded", "queued", "processing"].includes(i.status) ? `<div class="spin"><div class="spinner"></div></div>` : "")
        + `<div class="st">${statusPill(i)}${flagPills(i)}</div>`;
    }
    if (grid.children[idx] !== card) grid.insertBefore(card, grid.children[idx] || null);
  });
  if (!imgs.length) grid.innerHTML = "";
  renderProgress();
}
async function refreshProject(id) {
  if (!S.project || S.project.project.id !== +id || !location.hash.startsWith("#/project/")) return;
  try { S.dirty = false; S.project = await api("GET", `/api/projects/${id}`); renderProject(); } catch (e) {}
  const doneNow = S.project ? S.project.images.filter(i => i.status === "done").length : 0;
  if (doneNow !== S._doneSeen || !S._meT || Date.now() - S._meT > 15000) {
    S._doneSeen = doneNow; S._meT = Date.now(); refreshMe().then(renderQuotaChip).catch(() => {});
  }
}
function startPolling(id) {
  clearInterval(S.poll);
  S.poll = setInterval(() => {
    if (!location.hash.startsWith("#/project/")) { clearInterval(S.poll); return; }
    const busy = S.dirty || UP.total || S.project.pending_jobs || S.project.images.some(i => ["uploaded", "queued", "processing"].includes(i.status));
    if (busy) refreshProject(id);
  }, 1500);
}

/* ------------------------------------------------------------ single image viewer */
function viewer(iid) {
  const i = S.project.images.find(x => x.id === iid); if (!i) return;
  const r = i.report || {}, ov = i.overrides || {};
  const adj = S.styles.adjustable;
  const ORDER = ["exposure_bias", "temperature", "tint", "contrast", "highlights", "shadows", "clarity", "vibrance", "saturation", "sharpen", "denoise"];
  const sliders = ORDER.filter(k => adj[k]).map(k => { const [lo, hi] = adj[k];
    const step = k === "exposure_bias" ? 0.1 : 1, v = ov[k] ?? (["clarity", "sharpen", "denoise"].includes(k) ? "" : 0);
    return `<div class="sl"><div class="row between"><span>${t("adj_" + k)}</span><b data-v="${k}">${v === "" ? "auto" : v}</b></div>
      <input type="range" data-k="${k}" min="${["clarity","sharpen","denoise"].includes(k) ? 0 : lo}" max="${hi}" step="${step}" value="${v === "" ? (k === "denoise" ? 50 : k === "sharpen" ? 30 : 15) : v}" ${v === "" ? 'data-auto="1"' : ""}></div>`;
  }).join("");
  const stage = i.status === "done"
    ? baSlider(`/api/images/${i.id}/before`, `/api/images/${i.id}/after?v=${i.updated_at}`)
    : (i.status !== "uploaded" ? `<img src="/api/images/${i.id}/before" style="max-height:86vh;object-fit:contain">` : `<div class="spinner"></div>`);
  const m = modal(`<button class="close" id="vx">✕</button>
    <div class="stage">${stage}</div>
    <div class="side">
      <h3>${esc(i.filename)}</h3>
      <div class="row wrapf" style="margin:8px 0">${statusPill(i)}${flagPills(i)}</div>
      <dl class="kv">
        <dt>${t("size")}</dt><dd><span dir="ltr">${i.width || "?"}×${i.height || "?"} · ${esc(i.format || "")} · ${fmtBytes(i.size)}</span></dd>
        ${i.score != null ? `<dt>${t("quality")}</dt><dd>${i.score}/100</dd>` : ""}
      </dl>
      ${i.status === "done" ? `<b class="small gold">${t("what_ai_did")}</b><dl class="kv">
        <dt>${t("exposure")}</dt><dd><span dir="ltr">${r.exposure_ev > 0 ? "+" : ""}${r.exposure_ev} EV</span></dd>
        <dt>${t("wb")}</dt><dd><span dir="ltr">R ${r.white_balance_gains?.[0]} · G ${r.white_balance_gains?.[1]} · B ${r.white_balance_gains?.[2]}</span></dd>
        <dt>${t("metering")}</dt><dd>${r.metering === "skin-weighted" ? t("m_skin") : t("m_scene")}</dd>
        <dt>${t("denoise")}</dt><dd>${r.denoise_strength || "—"}</dd>
        <dt>${t("time")}</dt><dd>${r.seconds}s</dd></dl>` : ""}
      ${i.error ? `<div class="msg err">${esc(i.error)}</div>` : ""}
      <label class="f" style="margin-top:6px"><span>${t("photo_style")}</span><select class="in" id="vst">
        <option value="">${t("project_style")}</option>${S.styles.presets.map(p => `<option value="${p.key}" ${ov.style === p.key ? "selected" : ""}>${esc(p["name_" + S.lang])}</option>`).join("")}</select></label>
      <b class="small">${t("adjust")}</b><div style="margin-top:10px">${sliders}</div>
      <div class="row wrapf" style="margin:6px 0 16px"><button class="btn gold sm" id="re">✦ ${t("reedit")}</button><button class="btn ghost sm" id="rs">${t("reset")}</button></div>
      <div class="row wrapf">
        ${i.status === "done" ? `<a class="btn sm" href="/api/images/${i.id}/edited">⇩ ${t("dl_edited")}</a>` : ""}
        <a class="btn ghost sm" href="/api/images/${i.id}/original">${t("dl_original")}</a>
        <button class="btn danger sm" id="di">${t("delete_image")}</button>
      </div>
      ${i.status === "done" ? `<button class="btn ghost sm" id="rp" style="margin-top:12px;width:100%">⚑ ${t("report")}</button>` : ""}
    </div>`, "viewer");
  bindSliders(m);
  m.querySelectorAll(".sl input").forEach(s => s.oninput = () => { delete s.dataset.auto; $(`[data-v="${s.dataset.k}"]`, m).textContent = s.value; });
  $("#vx", m).onclick = () => m.remove();
  $("#rs", m).onclick = async () => { await api("POST", `/api/images/${iid}/reedit`, { overrides: {} }); m.remove(); refreshProject(S.project.project.id); };
  if ($("#rp", m)) $("#rp", m).onclick = () => reportModal(iid);
  $("#re", m).onclick = async () => {
    const o = {}; m.querySelectorAll(".sl input").forEach(s => { if (!s.dataset.auto) o[s.dataset.k] = +s.value; });
    await api("POST", `/api/images/${iid}/reedit`, { overrides: o, style: $("#vst", m).value || null }); m.remove(); refreshProject(S.project.project.id);
  };
  $("#di", m).onclick = async () => { if (!confirm(t("confirm_delete_image"))) return; await api("DELETE", `/api/images/${iid}`); m.remove(); refreshProject(S.project.project.id); };
}

function reportModal(iid) {
  const reasons = ["exposure", "white_balance", "skin", "colors", "noise", "sharpness", "too_strong", "too_weak", "other"];
  const m = modal(`<h2 style="margin-top:0">${t("report_title")}</h2><p class="small muted">${t("report_sub")}</p>
    <div class="reasons">${reasons.map(r => `<label class="rchip"><input type="checkbox" value="${r}"><span>${t("rs_" + r)}</span></label>`).join("")}</div>
    <label class="f" style="margin-top:12px"><span>${t("report_comment")}</span><textarea class="in" id="rpc" rows="3" maxlength="2000"></textarea></label>
    <label class="switch small"><input type="checkbox" id="rsh"><span>${t("share_photo")}</span></label>
    <p class="small dim">${t("share_hint")}</p><div id="rpm"></div>
    <div class="row" style="justify-content:flex-end;margin-top:10px"><button class="btn ghost" id="rpx">${t("cancel")}</button><button class="btn gold" id="rps">${t("send")}</button></div>`);
  $("#rpx", m).onclick = () => m.remove();
  $("#rps", m).onclick = async () => {
    const rs = [...m.querySelectorAll(".reasons input:checked")].map(x => x.value);
    try { await api("POST", `/api/images/${iid}/report`, { reasons: rs, comment: $("#rpc", m).value, share_image: $("#rsh", m).checked }); m.remove(); toast(t("report_ok")); }
    catch (e) { $("#rpm", m).innerHTML = `<div class="msg err">${esc(e.message)}</div>`; }
  };
}

/* ------------------------------------------------------------ styles */
async function stylesPage() {
  await refreshMe();
  const { profiles } = await api("GET", "/api/profiles");
  const adj = S.styles.adjustable;
  const keys = ["temperature", "tint", "contrast", "highlights", "shadows", "clarity", "vibrance", "saturation", "sharpen"];
  mount(`<div class="page"><div class="wrap">
    <div class="ph"><h1>${t("nav_styles")}</h1></div>
    <div class="two">
      <div>
        <div class="panel"><h2>${t("my_styles")}</h2>
        ${profiles.length ? profiles.map(p => `<div class="row between" style="padding:10px 0;border-bottom:1px solid var(--line)">
          <div><b>★ ${esc(p.name)}</b><div class="small muted">${t("base_style")}: ${esc(styleName(p.base_preset))}${p.has_reference ? " · " + t("learned") : ""}</div></div>
          <button class="btn danger sm" data-del="${p.id}">${t("delete")}</button></div>`).join("") : `<p class="muted">${t("no_styles")}</p>`}
        </div>
        <div class="panel"><h2>${t("presets")}</h2>${S.styles.presets.map(p => `<div style="padding:9px 0;border-bottom:1px solid var(--line)"><b>${esc(p["name_" + S.lang])}</b><div class="small muted">${esc(p["desc_" + S.lang])}</div></div>`).join("")}</div>
      </div>
      <div class="panel"><h2>${t("new_style")}</h2>
        <div id="smsg"></div>
        <form id="sf">
          <label class="f"><span>${t("style_name")}</span><input class="in" name="name" required maxlength="60"></label>
          <label class="f"><span>${t("base_style")}</span><select class="in" name="base">${styleOptions("wedding")}</select></label>
          ${keys.map(k => `<div class="sl"><div class="row between"><span>${t("adj_" + k)}</span><b data-v="${k}">0</b></div>
            <input type="range" data-k="${k}" min="${adj[k][0]}" max="${adj[k][1]}" value="${["clarity","sharpen"].includes(k) ? 20 : 0}"></div>`).join("")}
          <label class="f" style="margin-top:16px"><span>${t("reference")}</span><input class="in" type="file" name="reference" accept=".jpg,.jpeg,.png,.tif,.tiff,.webp">
            <span class="small dim" style="margin-top:6px">${t("reference_hint")}</span></label>
          <button class="btn gold">${t("save_style")}</button>
        </form></div>
    </div></div></div>`);
  document.querySelectorAll("#sf .sl input").forEach(s => { const u = () => $(`[data-v="${s.dataset.k}"]`).textContent = s.value; s.oninput = u; u(); });
  document.querySelectorAll("[data-del]").forEach(b => b.onclick = async () => { await api("DELETE", "/api/profiles/" + b.dataset.del); stylesPage(); });
  $("#sf").onsubmit = async e => {
    e.preventDefault();
    const fm = e.target, params = {};
    fm.querySelectorAll(".sl input").forEach(s => params[s.dataset.k] = +s.value);
    const fd = new FormData();
    fd.append("data", JSON.stringify({ name: fm.name.value, base_preset: fm.base.value, params }));
    if (fm.reference.files[0]) fd.append("reference", fm.reference.files[0]);
    try { await api("POST", "/api/profiles", fd, true); toast(t("saved")); stylesPage(); }
    catch (err) { $("#smsg").innerHTML = `<div class="msg err">${esc(err.message)}</div>`; }
  };
}

/* ------------------------------------------------------------ account */
async function accountPage() {
  await refreshMe();
  const u = S.user;
  mount(`<div class="page"><div class="wrap">
    <div class="ph"><h1>${t("account")}</h1><button class="btn ghost" id="lo">${t("logout")}</button></div>
    ${meters()}
    <div class="two">
      <div>
        <div class="panel"><h2>${t("profile")}</h2>
          <label class="f"><span>${t("name")}</span><input class="in" id="nm" value="${esc(u.name)}"></label>
          <label class="f"><span>${t("email")}</span><input class="in" value="${esc(u.email)}" disabled></label>
          <label class="f"><span>${t("language")}</span><select class="in" id="lg"><option value="he" ${S.lang === "he" ? "selected" : ""}>עברית</option><option value="en" ${S.lang === "en" ? "selected" : ""}>English</option></select></label>
          <button class="btn gold" id="svp">${t("save")}</button></div>
        <div class="panel"><h2>🔒 ${t("nav_privacy")}</h2>
          <label class="switch"><input type="checkbox" id="cons" ${u.training_consent ? "checked" : ""}><span>${t("consent")}</span></label>
          <p class="small dim">${t("consent_hint")}</p><a class="small gold" href="#/privacy">${t("nav_privacy")} →</a></div>
      </div>
      <div>
        <div class="panel"><h2>${t("change_pw")}</h2><div id="pwm"></div>
          <label class="f"><span>${t("current_pw")}</span><input class="in" type="password" id="cp" autocomplete="current-password"></label>
          <label class="f"><span>${t("new_pw")} · ${t("pw_hint")}</span><input class="in" type="password" id="np" minlength="8" autocomplete="new-password"></label>
          <button class="btn" id="cpw">${t("save")}</button></div>
        <div class="panel"><h2>${t("plan")}</h2><p class="gold" style="margin:0 0 6px"><b>${esc(((S.plans || []).find(p => p.key === S.user.plan) || {})["name_" + S.lang] || S.user.plan)}</b></p>
          ${S.user.trial_ends_at ? `<p class="small muted" style="margin:0">${t("free_until")}${fmtDate(S.user.trial_ends_at)}</p>` : ""}
          <p class="small dim">${t("no_card")}</p></div>
        <div class="panel" style="border-color:rgba(224,122,108,.3)"><h2 style="color:var(--bad)">${t("danger")}</h2>
          <label class="f"><span>${t("confirm_pw")}</span><input class="in" type="password" id="dp"></label>
          <button class="btn danger" id="da">${t("delete_account")}</button></div>
      </div>
    </div></div></div>`);
  $("#lo").onclick = async () => { await api("POST", "/api/auth/logout"); S.user = S.csrf = null; location.hash = "#/"; };
  $("#svp").onclick = async () => { await api("PATCH", "/api/me", { name: $("#nm").value }); toast(t("saved")); if ($("#lg").value !== S.lang) setLang($("#lg").value); };
  $("#cons").onchange = async e => { await api("PATCH", "/api/me", { training_consent: e.target.checked }); toast(t("saved")); };
  $("#cpw").onclick = async () => {
    try { await api("PATCH", "/api/me", { current_password: $("#cp").value, new_password: $("#np").value }); $("#pwm").innerHTML = `<div class="msg ok">${t("saved")}</div>`; }
    catch (e) { $("#pwm").innerHTML = `<div class="msg err">${esc(e.message)}</div>`; }
  };
  $("#da").onclick = async () => {
    if (!confirm(t("confirm_delete_account"))) return;
    try { await api("DELETE", "/api/me", { password: $("#dp").value }); S.user = S.csrf = null; location.hash = "#/"; }
    catch (e) { toast(e.message); }
  };
}

/* ------------------------------------------------------------ router */
async function route() {
  document.documentElement.lang = S.lang; document.documentElement.dir = S.lang === "he" ? "rtl" : "ltr";
  document.querySelectorAll(".modal").forEach(m => m.remove());
  const full = location.hash || "#/", h = full.split("?")[0];
  if (S.setup && S.setup.needed) return setupPage(S.setup.open);
  const priv = ["#/dashboard", "#/project/", "#/styles", "#/account", "#/admin", "#/pending"].some(p => h.startsWith(p));
  if (priv && !S.user) { location.hash = "#/login"; return; }
  if (S.user && S.user.state === "pending" && priv && h !== "#/pending" && h !== "#/account") { location.hash = "#/pending"; return; }
  try {
    if (h.startsWith("#/project/")) return await projectPage(+h.split("/")[2]);
    if (h === "#/dashboard") return await dashboard();
    if (h === "#/styles") return await stylesPage();
    if (h === "#/account") return await accountPage();
    if (h === "#/pricing") return S.paidPlans ? pricingPage() : (location.hash = "#/launch");
    if (h === "#/launch") return await launchPage();
    if (h === "#/verify") return await verifyPage();
    if (h === "#/forgot") return forgotPage();
    if (h === "#/reset") return resetPage();
    if (h === "#/pending") return S.user.state === "pending" ? pendingPage() : (location.hash = "#/dashboard");
    if (h === "#/admin") return S.user.is_admin ? await adminPage() : (location.hash = "#/dashboard");
    if (h === "#/privacy") return privacyPage();
    if (h === "#/login") return S.user ? (location.hash = S.user.is_admin ? "#/admin" : "#/dashboard") : await authPage("login");
    if (h === "#/register") return S.user ? (location.hash = "#/dashboard") : await authPage("register");
    if (h === "#how") return;
    return S.user ? (location.hash = S.user.is_admin ? "#/admin" : "#/dashboard") : landing();
  } catch (e) {
    if (e.status === 401) { S.user = null; location.hash = "#/login"; }
    else if (e.code === "not_verified") location.hash = "#/pending";
    else toast(e.message);
  }
}
(async function init() {
  const [st, pl, setup] = await Promise.all([api("GET", "/api/styles"), api("GET", "/api/plans"), api("GET", "/api/setup"), loadLaunch()]);
  S.setup = setup;
  S.styles = st; S.plans = pl.plans; S.paymentsMode = pl.payments_mode; S.paidPlans = pl.paid_plans_enabled;
  try { await refreshMe(); if (S.user.lang && !localStorage.getItem("aps_lang")) S.lang = S.user.lang; } catch (e) {}
  window.addEventListener("hashchange", () => { if (location.hash !== "#how") route(); else document.getElementById("how")?.scrollIntoView({ behavior: "smooth" }); });
  route();
})();
