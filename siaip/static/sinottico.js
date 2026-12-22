"use strict";
// Sinottico Vegl-IO: sola visione dello stato degli impianti (pensato per il monitor 7" 800x480).

const CAT = { alarm: "Allarme", fire: "Incendio / Gas", panic: "Panico", tamper: "Manomissione", schedule: "Fuori orario", fault: "Guasto",
  restore: "Ripristino", arm: "Inserimento", disarm: "Disinserimento", test: "Test", info: "Info" };
const ARM = { armed: "Inserito", partial: "Inserito parziale", disarmed: "Disinserito" };
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }) : "");
function ago(iso) {
  if (!iso) return "";
  const s = Math.max(0, (Date.now() - new Date(iso)) / 1000);
  if (s < 60) return "adesso";
  if (s < 3600) return `${Math.floor(s / 60)} min fa`;
  if (s < 86400) return `${Math.floor(s / 3600)} h fa`;
  return `${Math.floor(s / 86400)} g fa`;
}
const where = (a) => [a.zone ? `Zona ${a.zone}${a.zone_name ? " " + a.zone_name : ""}` : "",
  a.area && a.area !== "0" ? `Partizione ${a.area}${a.area_name ? " " + a.area_name : ""}` : ""].filter(Boolean).join(" · ");

let data = { items: [], recent: [] };
let known = null;         // id degli allarmi già visti (per il segnale acustico sui nuovi)
let page = 0, pages = 1;

// chi sta guardando: il nome del monitor abbinato o dell'utente
fetch("/api/me", { cache: "no-store" }).then((r) => (r.ok ? r.json() : null)).then((m) => {
  if (m) document.querySelector(".brand .sub").textContent = `Sinottico · ${m.full_name || m.username}`;
}).catch(() => {});

/* ------------------------------------------------------------ dati */
async function load() {
  try {
    const r = await fetch("/api/synoptic", { cache: "no-store" });
    if (r.status === 401) { location.href = "/login"; return; }       // monitor revocato o sessione scaduta
    if (r.status === 403) { location.href = "/"; return; }            // serve la doppia verifica o il permesso
    if (!r.ok) throw new Error(r.status);
    data = await r.json();
    const ids = new Set(data.items.flatMap((i) => i.alarms.map((a) => a.id)));
    if (known && [...ids].some((id) => !known.has(id))) beep();
    known = ids;
    render();
  } catch { /* riprova al prossimo giro */ }
}
let timer = null;
const refresh = () => { clearTimeout(timer); timer = setTimeout(load, 300); };

/* ------------------------------------------------------------ disegno */
function order(i) {
  if (i.alarms.length) return (i.alarms.some((a) => !a.taken_by) ? 0 : 10) + Math.min(...i.alarms.map((a) => a.priority || 9));
  if (i.state === "offline") return 20;
  if (i.in_test) return 30;
  return 40;
}
function tile(i) {
  const el = document.createElement("div");
  const top = i.alarms[0];
  let cls, state, info1, info2;
  if (top) {
    cls = `s-al k-${top.category}${i.alarms.some((a) => !a.taken_by) ? " new" : " taken"}`;
    state = CAT[top.category] || top.category;
    info1 = [top.description, where(top)].filter(Boolean).join(" · ");
    info2 = top.taken_by ? `In gestione: ${top.taken_by}` : `Da gestire · ${hhmm(top.received_at)} (${ago(top.received_at)})`;
  } else if (i.state === "offline") {
    cls = "s-offline"; state = "Non in linea"; info1 = `Ultimo contatto ${ago(i.last_seen)}`; info2 = i.city;
  } else {
    const st = i.arm_state || "";
    cls = `s-${st || "unknown"}`;
    state = ARM[st] || (i.state === "never" ? "Mai collegata" : "Stato non noto");
    info1 = i.arm_changed_at ? `dalle ${hhmm(i.arm_changed_at)} (${ago(i.arm_changed_at)})` : (i.city || "");
    info2 = i.state === "online" ? `In linea · ${ago(i.last_seen)}` : "";
  }
  if (i.in_test) cls += " s-test";
  el.className = `tile ${cls}`;
  const parts = (i.partitions || []).map((p) =>
    `<span class="part ${esc(p.state)}" title="Partizione ${esc(p.number)}"><b>${esc(p.name || "Partizione " + p.number)}</b> ${esc((ARM[p.state] || "stato non noto").toLowerCase())}</span>`).join("");
  el.innerHTML = `
    <div class="badges">${i.in_test ? `<span class="badge test">In prova</span>` : ""}${i.alarms.length > 1 ? `<span class="badge n">${i.alarms.length} allarmi</span>` : ""}</div>
    <div class="name">${esc(i.name)}</div>
    <div class="state">${esc(state)}</div>
    ${info1 ? `<div class="info">${esc(info1)}</div>` : ""}
    ${info2 ? `<div class="info">${esc(info2)}</div>` : ""}
    ${parts ? `<div class="parts">${parts}</div>` : ""}`;
  el.addEventListener("click", () => openDetail(i.account));
  return el;
}

// sceglie quante colonne usare perché tutti i riquadri stiano sullo schermo; se non stanno, li mostra a pagine
function layout(n) {
  const b = $("#board");
  const W = b.clientWidth - 16, H = b.clientHeight - 16, gap = 8;
  let best = null;
  for (let c = 1; c <= Math.max(1, n); c++) {
    const r = Math.ceil(n / c);
    const w = (W - gap * (c - 1)) / c, h = (H - gap * (r - 1)) / r;
    if (w < 150 || h < 92) continue;
    const score = Math.min(w / 1.7, h);
    if (!best || score > best.score) best = { c, r, score };
  }
  if (best) return { cols: best.c, rows: best.r, perPage: n };
  const cols = Math.max(1, Math.floor((W + gap) / (170 + gap)));
  const rows = Math.max(1, Math.floor((H + gap) / (100 + gap)));
  return { cols, rows, perPage: cols * rows };
}

function render() {
  const items = [...data.items].sort((a, b) => order(a) - order(b) || a.name.localeCompare(b.name));
  const board = $("#board");
  if (!items.length) {
    board.innerHTML = `<div class="empty">Nessun impianto registrato</div>`;
  } else {
    const L = layout(items.length);
    board.style.setProperty("--cols", L.cols);
    board.style.setProperty("--rowh", `${Math.floor((board.clientHeight - 16 - 8 * (L.rows - 1)) / L.rows)}px`);
    pages = Math.ceil(items.length / L.perPage);
    if (page >= pages) page = 0;
    // le pagine girano da sole, ma con un allarme si resta sulla prima
    if (items.some((i) => i.alarms.length)) page = 0;
    board.replaceChildren(...items.slice(page * L.perPage, (page + 1) * L.perPage).map(tile));
  }
  const n = (f) => data.items.filter(f).length;
  const al = data.items.reduce((s, i) => s + i.alarms.length, 0);
  const off = n((i) => i.state === "offline");
  const reg = data.items.filter((i) => i.registered);
  $("#counters").innerHTML = [
    [al, "allarmi", al ? "hot" : ""],
    [off, "non in linea", off ? "warn" : ""],
    [reg.filter((i) => i.arm_state === "armed" || i.arm_state === "partial").length, "inseriti", ""],
    [reg.filter((i) => i.arm_state === "disarmed").length, "disinseriti", ""],
    [reg.length, "impianti", "dark"],
  ].map(([v, l, c]) => `<div class="cnt ${c}"><b>${v}</b><span>${l}</span></div>`).join("");
  $("#recent").innerHTML = data.recent.map((e) =>
    `<span class="k-${esc(e.category)}"><i>${hhmm(e.received_at)}</i>${esc(e.site)} · ${esc(e.description)}${where(e) ? " · " + esc(where(e)) : ""}${e.in_test ? " (test)" : ""}</span>`).join("");
}

/* ------------------------------------------------------------ dettaglio in sola lettura */
let detailTimer = null;
function openDetail(account) {
  const i = data.items.find((x) => x.account === account);
  if (!i) return;
  $("#dTitle").textContent = i.name;
  const parts = (i.partitions || []).map((p) =>
    `<span class="part ${esc(p.state)}"><b>Partizione ${esc(p.number)}</b> ${esc(p.name || "")} · ${esc(ARM[p.state] || "stato non noto")}${p.changed_at && ARM[p.state] ? " dalle " + hhmm(p.changed_at) : ""}</span>`).join("");
  $("#dBody").innerHTML = `
    <div class="row">${esc(i.state === "online" ? "In linea" : i.state === "offline" ? "NON IN LINEA" : "Mai collegata")}
      ${i.last_seen ? ` · ultimo contatto ${esc(ago(i.last_seen))}` : ""} · ${esc(ARM[i.arm_state] || "inserimento non noto")}
      ${i.in_test ? ` · <b>IN TEST</b> fino alle ${hhmm(i.test_until)}` : ""}</div>
    ${parts ? `<div class="row">${parts}</div>` : ""}
    ${i.alarms.map((a) => `<div class="al"><b>${esc(CAT[a.category] || a.category)}</b> · ${esc(a.description)}${where(a) ? " · " + esc(where(a)) : ""}
      <small>${hhmm(a.received_at)} (${ago(a.received_at)}) · ${a.taken_by ? "in gestione: " + esc(a.taken_by) : "da gestire in centrale"}</small></div>`).join("")}`;
  $("#detail").classList.remove("hidden");
  clearTimeout(detailTimer);
  detailTimer = setTimeout(closeDetail, 20000);
}
function closeDetail() { $("#detail").classList.add("hidden"); }
$("#detail").addEventListener("click", closeDetail);

/* ------------------------------------------------------------ suono, orologio, collegamento */
let audio = null;
function beep() {
  try {
    audio = audio || new AudioContext();
    audio.resume();
    for (let k = 0; k < 3; k++) {
      const t = audio.currentTime + k * 0.5;
      const o = audio.createOscillator(), g = audio.createGain();
      o.type = "square"; o.frequency.value = 988;
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, t + 0.3);
      o.connect(g).connect(audio.destination);
      o.start(t); o.stop(t + 0.35);
    }
  } catch { /* audio non disponibile */ }
}

function tick() {
  const d = new Date();
  $("#time").textContent = d.toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" });
  $("#date").textContent = d.toLocaleDateString("it-IT", { weekday: "short", day: "2-digit", month: "short" });
}

let wsDelay = 1000, lostTimer = null;
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = () => {
    wsDelay = 1000;
    $("#dot").classList.add("ok");
    clearTimeout(lostTimer);
    $("#lost").classList.add("hidden");
    load();
  };
  ws.onmessage = (m) => {
    const t = JSON.parse(m.data).type;
    if (t === "event" || t === "update" || t === "accounts") refresh();
  };
  ws.onclose = () => {
    $("#dot").classList.remove("ok");
    clearTimeout(lostTimer);
    lostTimer = setTimeout(() => $("#lost").classList.remove("hidden"), 5000);
    setTimeout(connect, wsDelay);
    wsDelay = Math.min(wsDelay * 2, 15000);
  };
}

setInterval(tick, 5000); tick();
setInterval(load, 30000);                                   // aggiorna anche i "x min fa"
setInterval(() => { if (pages > 1) { page = (page + 1) % pages; render(); } }, 8000);
window.addEventListener("resize", render);
document.addEventListener("pointerdown", () => { try { audio = audio || new AudioContext(); audio.resume(); } catch {} }, { once: true });
load();
connect();
