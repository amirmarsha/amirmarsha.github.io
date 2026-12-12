"use strict";
/* AI PHOTO STUDIO - browser studio UI */
const E = window.APSEngine, Z = window.APSZip;
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = n => Number(n).toLocaleString("he-IL");
const FLAGS = { blurry: "מטושטשת", soft: "רכה", noisy: "רועשת", overexposed: "חשופה מדי", underexposed: "חשוכה", low_resolution: "רזולוציה נמוכה" };
const DESC = { wedding: "בהיר ואוורירי, עור חמים וטבעי, שמלה לבנה בלי שריפה", events: "תיקון תאורת אולם, הצלת צללים, צבעים חיים", portrait: "מדידה לפי העור, עור רך וטבעי, חדות בפרטים",
  fashion: "קונטרסט נקי, צבעים מדויקים, טקסטורה חדה", newborn: "רך, חמים ועדין, קונטרסט נמוך", family: "טבעי, חמים ושמח", real_estate: "חלל בהיר, לבן נקי, פרטים חדים",
  nature: "שמיים עשירים, ירוקים חיים, טווח דינמי רחב", commercial: "צבע נאמן למוצר, לבן ניטרלי, חדות גבוהה", cinematic: "צללים כחלחלים, עור חמים, מראה של סרט" };
const ADJ = { exposure_bias: "חשיפה (EV)", temperature: "טמפרטורה", tint: "גוון", contrast: "קונטרסט", highlights: "אזורים בהירים", shadows: "צללים", clarity: "בהירות פרטים", vibrance: "חיוניות", saturation: "רוויה", sharpen: "חדות", denoise: "ניקוי רעש" };
const S = { items: [], seq: 0, filter: "all", dir: null, running: false, t0: 0, doneTimes: [] };

/* ------------------------------------------------------------ worker pool */
const POOL = Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 2) - 1, Math.floor((navigator.deviceMemory || 4) / 2)));
const workers = [], queue = [], busy = new Set(), pending = new Map();
function makeWorker() {
  const w = new Worker("worker.js?v=2");
  w.onmessage = ev => { const cb = pending.get(ev.data.id); pending.delete(ev.data.id); busy.delete(w); cb && cb(ev.data); pump(); };
  w.onerror = ev => { console.error(ev); };
  return w;
}
for (let i = 0; i < POOL; i++) workers.push(makeWorker());
let jobSeq = 0;
function job(msg, prio = 1) { return new Promise(res => { queue.push({ msg: { ...msg, id: ++jobSeq }, res, prio }); queue.sort((a, b) => a.prio - b.prio); pump(); }); }
function pump() {
  for (const w of workers) {
    if (busy.has(w) || !queue.length) continue;
    const j = queue.shift(); busy.add(w); pending.set(j.msg.id, j.res); w.postMessage(j.msg);
  }
}

/* ------------------------------------------------------------ before/after slider */
function bindSlider(root) {
  root.querySelectorAll(".ba input[type=range]").forEach(inp => {
    const ba = inp.closest(".ba"), upd = () => { ba.querySelector(".after").style.clipPath = `inset(0 0 0 ${inp.value}%)`; ba.querySelector(".handle").style.left = inp.value + "%"; };
    inp.oninput = upd; upd();
  });
}
bindSlider(document);

/* ------------------------------------------------------------ files */
const OK = /\.(jpe?g|png|webp)$/i;
function addFiles(files) {
  const list = files.filter(f => OK.test(f.name) && !f.name.startsWith("."));
  const skipped = files.length - list.length;
  for (const f of list) {
    const it = { id: ++S.seq, file: f, name: f.name, status: "inspecting", flags: [], dup: null, style: null, overrides: {} };
    S.items.push(it);
    job({ type: "inspect", file: f }, 0).then(r => {
      if (!r.ok) { it.status = "failed"; it.error = r.error; }
      else { Object.assign(it, { status: "ready", w: r.w, h: r.h, flags: r.flags, score: r.score, hash: r.hash }); it.beforeUrl = URL.createObjectURL(r.before); it.thumbUrl = URL.createObjectURL(r.thumb); }
      markDuplicates(); render();
    });
  }
  if (skipped) toast(`${skipped} קבצים דולגו (נתמכים רק JPG, PNG ו־WEBP)`);
  render();
}
function markDuplicates() {
  const ready = S.items.filter(i => i.hash);
  const dup = E.groupDuplicates(ready.map(i => ({ id: i.id, hash: i.hash, score: i.score || 0 })));
  for (const i of S.items) i.dup = dup[i.id] || null;
}
function walk(entry) {
  return new Promise(res => {
    if (entry.isFile) entry.file(f => res([f]), () => res([]));
    else if (entry.isDirectory) {
      const reader = entry.createReader(), all = [];
      const read = () => reader.readEntries(async ents => { if (!ents.length) return res((await Promise.all(all.map(walk))).flat()); all.push(...ents); read(); }, () => res([]));
      read();
    } else res([]);
  });
}

/* ------------------------------------------------------------ editing */
function styleOf(it) { return it.style || $("#style").value; }
async function edit(it) {
  it.status = "processing"; render();
  const st = styleOf(it), prof = profileFor(st);
  const r = await job({ type: "edit", file: it.file, style: prof ? "portrait" : st, overrides: it.overrides, profile: prof, strength: (+$("#pstr").value || 100) / 100 }, 1);
  if (!r.ok) { it.status = "failed"; it.error = r.error; render(); return; }
  for (const k of ["afterUrl", "thumbAfterUrl"]) if (it[k]) URL.revokeObjectURL(it[k]);
  Object.assign(it, { status: "done", blob: r.blob, crc: r.crc, size: r.size, report: r.report, error: null });
  it.afterUrl = URL.createObjectURL(r.after); it.thumbAfterUrl = URL.createObjectURL(r.thumbAfter);
  S.doneTimes.push(performance.now());
  if (S.dir) { try { await saveToDir(it); it.saved = true; } catch (e) { toast("השמירה לתיקייה נכשלה: " + e.message); } }
  render();
}
async function runAll(onlyNew = true) {
  const skipD = $("#skd").checked, skipB = $("#skb").checked;
  const todo = S.items.filter(i => (onlyNew ? ["ready", "failed"].includes(i.status) : ["ready", "failed", "done"].includes(i.status))
    && !(skipD && i.dup) && !(skipB && i.flags.includes("blurry")));
  if (!todo.length) { toast("אין תמונות חדשות לעריכה"); return; }
  S.t0 = performance.now(); S.doneTimes = []; S.batch = todo.length;
  for (const it of todo) { it.status = "queued"; if (!onlyNew) it.style = null; }
  render();
  await Promise.all(todo.map(edit));
  toast(`✓ ${num(todo.length)} תמונות נערכו`);
}
function uniqueName(name, used) {
  let n = name, i = 1; const dot = name.lastIndexOf("."), base = dot > 0 ? name.slice(0, dot) : name, ext = dot > 0 ? name.slice(dot) : "";
  while (used.has(n.toLowerCase())) n = `${base}_${i++}${ext}`;
  used.add(n.toLowerCase()); return n;
}
async function saveToDir(it) {
  S.dirUsed = S.dirUsed || new Set();
  it.outName = it.outName || uniqueName(it.name, S.dirUsed);
  const fh = await S.dir.getFileHandle(it.outName, { create: true }), w = await fh.createWritable();
  await w.write(it.blob); await w.close();
}
function download(blob, name) {
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
}
function downloadAll() {
  const done = S.items.filter(i => i.status === "done");
  if (!done.length) return;
  const used = new Set(), entries = done.map(i => ({ name: uniqueName(i.name, used), blob: i.blob, crc: i.crc, size: i.size }));
  const parts = Z.buildParts(entries);
  const stamp = new Date().toISOString().slice(0, 10);
  parts.forEach((p, k) => setTimeout(() => download(p, parts.length > 1 ? `AI-PHOTO-STUDIO_${stamp}_חלק${k + 1}.zip` : `AI-PHOTO-STUDIO_${stamp}.zip`), k * 1200));
}

/* ------------------------------------------------------------ rendering */
function counts() { const c = {}; for (const i of S.items) c[i.status] = (c[i.status] || 0) + 1; return c; }
function render() {
  const c = counts(), n = S.items.length, done = c.done || 0, active = (c.queued || 0) + (c.processing || 0), insp = c.inspecting || 0;
  $("#run").disabled = !n || insp === n; $("#dlz").disabled = !done;
  $("#run").textContent = n && done === n ? "↻ עריכה מחדש של הכול" : "✦ עריכה אוטומטית";
  let html = "";
  if (active) {
    const tot = S.batch || active, fin = tot - active, el = (performance.now() - S.t0) / 1000;
    const rate = S.doneTimes.length >= 2 ? (S.doneTimes[S.doneTimes.length - 1] - S.t0) / 1000 / S.doneTimes.length : null;
    const eta = rate ? Math.round(rate * active) : null;
    html = `<div class="prog"><div class="row between"><b><span class="spinner" style="display:inline-block;width:14px;height:14px;border-width:2px;vertical-align:-2px"></span>&nbsp; עורך ${num(fin)} מתוך ${num(tot)}</b>
      <span class="small muted">${Math.round(fin / tot * 100)}%${eta !== null ? ` · עוד כ־${eta >= 90 ? Math.round(eta / 60) + " דק׳" : eta + " שנ׳"}` : ""} · ${POOL} מעבדים פעילים</span></div><div class="bar"><i style="width:${fin / tot * 100}%"></i></div></div>`;
  } else if (insp) html = `<div class="prog"><b>מנתח תמונות…</b> <span class="small muted">${num(n - insp)} / ${num(n)}</span><div class="bar"><i style="width:${(n - insp) / n * 100}%"></i></div></div>`;
  else if (n && done === n) html = `<div class="prog"><b class="gold">✓ כל ${num(n)} התמונות ערוכות</b>${S.dir ? ` <span class="small muted">· נשמרו בתיקייה שבחרתם</span>` : ` <span class="small muted">· לחצו "הורדת הכול"</span>`}</div>`;
  $("#prog").innerHTML = html;
  const groups = { all: S.items, done: S.items.filter(i => i.status === "done"), flag: S.items.filter(i => i.flags.some(f => ["blurry", "overexposed", "underexposed"].includes(f))), dup: S.items.filter(i => i.dup) };
  const label = { all: "הכול", done: "ערוכות", flag: "בעייתיות", dup: "כפילויות" };
  $("#filters").innerHTML = n ? Object.entries(groups).map(([k, v]) => `<button data-f="${k}" class="${S.filter === k ? "on" : ""}">${label[k]} · ${num(v.length)}</button>`).join("") : "";
  document.querySelectorAll("#filters button").forEach(b => b.onclick = () => { S.filter = b.dataset.f; render(); });
  const grid = $("#grid"), list = groups[S.filter], keep = new Set(list.map(i => String(i.id)));
  [...grid.children].forEach(ch => { if (!keep.has(ch.dataset.id)) ch.remove(); });
  list.forEach((it, idx) => {
    let card = grid.querySelector(`[data-id="${it.id}"]`);
    const sig = it.status + (it.thumbAfterUrl || "") + (it.dup || "") + it.flags.join();
    if (!card) { card = document.createElement("div"); card.className = "icard"; card.dataset.id = it.id; card.onclick = () => viewer(it); }
    if (card.dataset.sig !== sig) {
      card.dataset.sig = sig;
      const src = it.thumbAfterUrl || it.thumbUrl;
      const st = { inspecting: ["", "מנתח"], ready: ["", "מוכנה"], queued: ["proc", "בתור"], processing: ["proc", "בעריכה"], done: ["done", "ערוכה"], failed: ["bad", "נכשלה"] }[it.status];
      card.innerHTML = (src ? `<img src="${src}" alt="${esc(it.name)}">` : "") + (["inspecting", "queued", "processing"].includes(it.status) ? `<div class="spin"><div class="spinner"></div></div>` : "")
        + `<div class="st"><span class="pill ${st[0]}">${st[1]}</span>${it.flags.filter(f => FLAGS[f]).map(f => `<span class="pill ${f === "blurry" ? "bad" : "warn"}">${FLAGS[f]}</span>`).join("")}${it.dup ? `<span class="pill dup">כפילות</span>` : ""}</div>`;
    }
    if (grid.children[idx] !== card) grid.insertBefore(card, grid.children[idx] || null);
  });
}
setInterval(() => { if (S.items.some(i => ["queued", "processing"].includes(i.status))) render(); }, 1000);

/* ------------------------------------------------------------ viewer */
function viewer(it) {
  if (!it.beforeUrl) return;
  const r = it.report || {}, ov = it.overrides;
  const sliders = Object.entries(ADJ).map(([k, label]) => {
    const [lo, hi] = E.ADJUSTABLE[k], auto = ov[k] === undefined, step = k === "exposure_bias" ? 0.1 : 1;
    const def = auto ? ({ clarity: 15, sharpen: 30, denoise: 50 }[k] ?? 0) : ov[k];
    return `<div class="sl"><div class="row between"><span>${label}</span><b data-v="${k}">${auto ? "אוטו׳" : ov[k]}</b></div>
      <input type="range" data-k="${k}" min="${lo}" max="${hi}" step="${step}" value="${def}" ${auto ? 'data-auto="1"' : ""}></div>`;
  }).join("");
  const stage = it.afterUrl ? `<div class="ba"><img src="${it.beforeUrl}" alt=""><img class="after" src="${it.afterUrl}" alt=""><div class="handle"></div><span class="tag l">לפני</span><span class="tag r">אחרי</span><input type="range" min="0" max="100" value="50"></div>`
    : `<img src="${it.beforeUrl}" style="max-height:86vh;object-fit:contain">`;
  const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = `<div class="mbox viewer" style="position:relative"><button class="close" id="vx">✕</button><div class="stage">${stage}</div><div class="side">
    <h3 dir="ltr" style="text-align:right">${esc(it.name)}</h3>
    <dl class="kv"><dt>גודל</dt><dd><span dir="ltr">${it.w}×${it.h}</span></dd>${it.score != null ? `<dt>ציון איכות</dt><dd>${it.score}/100</dd>` : ""}</dl>
    ${it.report ? `<b class="small gold">מה המנוע עשה</b><dl class="kv"><dt>חשיפה</dt><dd><span dir="ltr">${r.exposure_ev > 0 ? "+" : ""}${r.exposure_ev} EV</span></dd>
      <dt>איזון לבן</dt><dd><span dir="ltr">R ${r.white_balance_gains[0]} · G ${r.white_balance_gains[1]} · B ${r.white_balance_gains[2]}</span></dd>
      <dt>מדידה</dt><dd>${r.metering === "skin-weighted" ? "לפי עור" : "לפי הסצנה"}</dd><dt>ניקוי רעש</dt><dd>${r.denoise_strength || "—"}</dd><dt>זמן</dt><dd>${r.seconds} שנ׳</dd></dl>` : ""}
    ${it.error ? `<div class="msg err">${esc(it.error)}</div>` : ""}
    <label class="f"><span>סגנון לתמונה הזו</span><select class="in" id="vst"><option value="">כמו כל התמונות</option>${styleOptions(it.style)}</select></label>
    <b class="small">התאמה ידנית</b><div style="margin-top:10px">${sliders}</div>
    <div class="row wrapf" style="margin:6px 0 14px"><button class="btn gold sm" id="re">✦ עריכה מחדש</button><button class="btn ghost sm" id="rs">איפוס</button></div>
    ${it.blob ? `<button class="btn sm" id="dl1">⇩ הורדת התמונה הערוכה</button>` : ""}
  </div></div>`;
  document.body.appendChild(m); bindSlider(m);
  const close = () => m.remove();
  m.onclick = e => { if (e.target === m) close(); }; $("#vx", m).onclick = close;
  m.querySelectorAll(".sl input").forEach(s => s.oninput = () => { delete s.dataset.auto; $(`[data-v="${s.dataset.k}"]`, m).textContent = s.value; });
  $("#re", m).onclick = () => {
    const o = {}; m.querySelectorAll(".sl input").forEach(s => { if (!s.dataset.auto) o[s.dataset.k] = +s.value; });
    it.overrides = o; it.style = $("#vst", m).value || null; close(); S.batch = 1; S.t0 = performance.now(); S.doneTimes = []; it.status = "queued"; edit(it);
  };
  $("#rs", m).onclick = () => { it.overrides = {}; it.style = null; close(); S.batch = 1; S.t0 = performance.now(); S.doneTimes = []; it.status = "queued"; edit(it); };
  if ($("#dl1", m)) $("#dl1", m).onclick = () => download(it.blob, it.name);
}
function toast(msg) { const el = document.createElement("div"); el.className = "toast"; el.textContent = msg; document.body.appendChild(el); setTimeout(() => el.remove(), 3500); }

/* ------------------------------------------------------------ learned personal styles */
const P = { list: [], after: [], before: [] };
try { P.list = JSON.parse(localStorage.getItem("aps_profiles") || "[]"); } catch (e) { P.list = []; }
const saveProfiles = () => { try { localStorage.setItem("aps_profiles", JSON.stringify(P.list)); } catch (e) { toast("לא ניתן לשמור בדפדפן הזה - השתמשו בייצוא לקובץ"); } };
function styleOptions(selected) {
  return Object.entries(E.PRESETS).map(([k, p]) => `<option value="${k}" ${selected === k ? "selected" : ""}>${p.he}</option>`).join("")
    + (P.list.length ? `<optgroup label="הסגנונות שלי">${P.list.map(p => `<option value="my:${p.id}" ${selected === "my:" + p.id ? "selected" : ""}>★ ${esc(p.name)}</option>`).join("")}</optgroup>` : "");
}
function profileFor(styleKey) { if (!styleKey || !styleKey.startsWith("my:")) return null; const p = P.list.find(x => "my:" + x.id === styleKey); return p ? p.profile : null; }
function renderProfiles() {
  const cur = $("#style").value;
  $("#style").innerHTML = styleOptions(cur || "wedding"); if (cur) $("#style").value = cur;
  $("#plist").innerHTML = P.list.map(p => `<div class="prow"><b>★ ${esc(p.name)}</b><span class="small dim">נלמד מ־${p.profile.count} תמונות${p.profile.pairs ? ` (${p.profile.pairs} זוגות לפני/אחרי)` : ""}</span><span class="grow"></span>
    <button class="btn sm" data-use="${p.id}">שימוש</button><button class="btn sm ghost" data-exp="${p.id}">ייצוא לקובץ</button><button class="btn sm danger" data-del="${p.id}">מחיקה</button></div>`).join("");
  document.querySelectorAll("[data-use]").forEach(b => b.onclick = () => { $("#style").value = "my:" + b.dataset.use; showDesc(); toast("הסגנון נבחר לכל התמונות"); });
  document.querySelectorAll("[data-del]").forEach(b => b.onclick = () => { P.list = P.list.filter(x => x.id !== b.dataset.del); saveProfiles(); renderProfiles(); });
  document.querySelectorAll("[data-exp]").forEach(b => b.onclick = () => { const p = P.list.find(x => x.id === b.dataset.exp); download(new Blob([JSON.stringify(p, null, 1)], { type: "application/json" }), `סגנון-${p.name}.json`); });
}
const baseName = f => f.name.replace(/\.[^.]+$/, "").toLowerCase();
$("#pa").onclick = () => $("#fa").click(); $("#pb").onclick = () => $("#fb").click();
$("#fa").onchange = e => { P.after = [...e.target.files].filter(f => OK.test(f.name)); $("#pac").textContent = P.after.length ? `${P.after.length} תמונות` : "לא נבחרו"; $("#plearn").disabled = P.after.length < 3; };
$("#fb").onchange = e => { P.before = [...e.target.files].filter(f => OK.test(f.name)); const m = P.after.filter(a => P.before.some(b => baseName(b) === baseName(a))).length; $("#pbc").textContent = `${P.before.length} תמונות · ${m} זוגות תואמים`; };
$("#plearn").onclick = async () => {
  const name = ($("#pname").value || "הסגנון שלי").trim().slice(0, 40), total = P.after.length;
  if (total < 3) { toast("צריך לפחות 3 תמונות ערוכות"); return; }
  $("#plearn").disabled = true; let done = 0;
  const bar = () => { $("#lprog").innerHTML = `<div class="prog"><b>לומד את הסגנון… ${done} / ${total}</b><div class="bar"><i style="width:${done / total * 100}%"></i></div></div>`; }; bar();
  const parts = await Promise.all(P.after.map(a => job({ type: "learn", file: a, before: P.before.find(b => baseName(b) === baseName(a)) || null }, 0).then(r => { done++; bar(); return r.ok ? r.part : null; })));
  const ok = parts.filter(Boolean);
  $("#lprog").innerHTML = ""; $("#plearn").disabled = false;
  if (ok.length < 3) { toast("הלמידה נכשלה: נדרשות לפחות 3 תמונות תקינות"); return; }
  const prof = E.combineStyle(ok, name), id = String(Date.now());
  P.list.push({ id, name, profile: prof, created: Date.now() }); saveProfiles(); renderProfiles();
  $("#style").value = "my:" + id; showDesc();
  toast(`✓ הסגנון "${name}" נלמד מ־${ok.length} תמונות ונבחר לעריכה`);
};
$("#pstr").oninput = () => { $("#pstrv").textContent = $("#pstr").value + "%"; };
$("#pimp").onclick = () => $("#fimp").click();
$("#fimp").onchange = async e => {
  try { const p = JSON.parse(await e.target.files[0].text()); if (!p.profile || !p.profile.curve) throw new Error();
    p.id = String(Date.now()); P.list.push(p); saveProfiles(); renderProfiles(); toast(`✓ הסגנון "${p.name}" יובא`); }
  catch (err) { toast("הקובץ אינו קובץ סגנון תקין"); }
};

/* ------------------------------------------------------------ wiring */
const sel = $("#style");
sel.innerHTML = styleOptions("wedding");
try { const v = localStorage.getItem("aps_style"); if (v && [...sel.options].some(o => o.value === v)) sel.value = v; } catch (e) {}
function showDesc() { $("#styledesc").textContent = sel.value.startsWith("my:") ? "הסגנון האישי שנלמד מהתמונות שלכם: תיקון אוטומטי, ועליו המראה שלכם" : (DESC[sel.value] || ""); try { localStorage.setItem("aps_style", sel.value); } catch (e) {} }
sel.onchange = showDesc; renderProfiles(); showDesc();
$("#pf").onclick = e => { e.stopPropagation(); $("#fi").click(); };
$("#pd").onclick = e => { e.stopPropagation(); $("#fd").click(); };
$("#drop").onclick = () => $("#fi").click();
$("#fi").onchange = e => { addFiles([...e.target.files]); e.target.value = ""; };
$("#fd").onchange = e => { addFiles([...e.target.files]); e.target.value = ""; };
const drop = $("#drop");
drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
drop.ondragleave = () => drop.classList.remove("over");
drop.ondrop = async e => {
  e.preventDefault(); drop.classList.remove("over");
  const ents = [...(e.dataTransfer.items || [])].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  addFiles(ents.length ? (await Promise.all(ents.map(walk))).flat() : [...e.dataTransfer.files]);
};
$("#run").onclick = () => { const n = S.items.length, done = counts().done || 0; runAll(!(n && done === n)); };
$("#dlz").onclick = downloadAll;
if (window.showDirectoryPicker) {
  $("#dir").hidden = false;
  $("#dir").onclick = async () => {
    try { S.dir = await window.showDirectoryPicker({ mode: "readwrite" }); S.dirUsed = new Set(); $("#dir").textContent = "📁 נשמר ל: " + S.dir.name; toast("כל תמונה ערוכה תישמר מיד בתיקייה הזו");
      for (const it of S.items.filter(i => i.status === "done" && !i.saved)) { await saveToDir(it); it.saved = true; } render();
    } catch (e) { /* cancelled */ }
  };
}
window.addEventListener("beforeunload", e => { if (S.items.some(i => i.status === "done" && !i.saved) || S.items.some(i => ["queued", "processing"].includes(i.status))) { e.preventDefault(); e.returnValue = ""; } });
render();
window.APS_STATE = S;   // for automated tests
