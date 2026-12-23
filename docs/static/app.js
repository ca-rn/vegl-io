"use strict";

const ATTENTION = new Set(["alarm", "fire", "panic", "tamper", "schedule", "fault"]);
let CAT_LABEL = {
  alarm: "Allarme", fire: "Incendio/Gas", panic: "Panico", tamper: "Manomissione", schedule: "Fuori orario",
  fault: "Guasto", restore: "Ripristino", arm: "Inserimento", disarm: "Disinserimento", test: "Test", info: "Info",
};

const STATE_LABEL = { online: "In linea", offline: "NON IN LINEA", never: "Mai collegata" };
const ARM_LABEL = { armed: "Inserito", partial: "Inserito parziale", disarmed: "Disinserito" };
const AUDIT_LABEL = {
  login: "Accesso", login_fallito: "Accesso fallito", logout: "Uscita", cambio_password: "Cambio password",
  presa_in_carico: "Presa in carico", chiusura: "Chiusura allarme", chiusura_in_blocco: "Chiusura in blocco",
  nota: "Nota", cliente_salvato: "Cliente salvato", cliente_eliminato: "Cliente eliminato",
  modalita_test: "Modalità test", utente_creato: "Utente creato", utente_modificato: "Utente modificato",
  utente_eliminato: "Utente eliminato", impostazioni: "Impostazioni", prova_notifiche: "Prova notifiche",
  sblocco_ip: "Sblocco indirizzo", backup: "Backup", backup_scaricato: "Backup scaricato", export_csv: "Esportazione CSV",
  avviso_aggiunto: "Avviso aggiunto", avviso_tolto: "Avviso tolto", pattuglia_inviata: "Pattuglia inviata",
  pattuglia_arrivata: "Pattuglia arrivata", intervento_concluso: "Intervento concluso", diario: "Nota nel diario",
  diario_tolto: "Nota tolta dal diario", push_attivate: "Notifiche app attivate", push_disattivate: "Notifiche app disattivate",
  accesso_bloccato: "Accesso bloccato (troppi tentativi)", login_2fa_fallito: "Codice doppia verifica errato",
  "2fa_attivata": "Doppia verifica attivata", "2fa_disattivata": "Doppia verifica disattivata", "2fa_azzerata": "Doppia verifica azzerata",
  "2fa_nuovi_codici": "Nuovi codici di recupero", codice_recupero_usato: "Usato un codice di recupero",
  uscita_altri_dispositivi: "Uscita dagli altri dispositivi", sessione_scaduta: "Sessione chiusa per inattività",
  gruppo_creato: "Gruppo creato", gruppo_modificato: "Gruppo modificato", gruppo_eliminato: "Gruppo eliminato",
  monitor_creato: "Monitor da abbinare", monitor_abbinato: "Monitor abbinato", monitor_modificato: "Monitor modificato",
  monitor_revocato: "Monitor revocato", ricevitore_creato: "Ricevitore aggiunto", ricevitore_modificato: "Ricevitore modificato",
  ricevitore_eliminato: "Ricevitore eliminato", ricevitore_chiave: "Nuova chiave del ricevitore", ripristino: "Ripristino da backup",
  backup_caricato: "Backup caricato", backup_eliminato: "Backup eliminato", reindicizzazione: "Backup ricontrollati",
  manutenzione: "Manutenzione database", incidente_creato: "Incidente registrato", incidente_aggiornato: "Incidente aggiornato",
  incidente_rilevato: "Incidente rilevato in automatico", registro_verificato: "Registro attività verificato",
  registro_alterato: "REGISTRO ATTIVITÀ ALTERATO", registro_esportato: "Registro attività esportato", registro_ridotto: "Registro ripulito (conservazione)",
  revisione_accessi_eseguita: "Revisione degli accessi", revisione_accessi_esportata: "Revisione accessi esportata",
  misura_dichiarata: "Misura organizzativa dichiarata", utenti_inattivi_disattivati: "Utenti inattivi disattivati",
};
const QUICK_NOTES = ["Nessuna risposta", "Cliente avvisato", "Parola d'ordine corretta", "Falso allarme confermato dal cliente",
  "Inviata vigilanza", "Chiamato il 112"];
const VIEW_INFO = {
  home: ["Cruscotto", "Centrale operativa"],
  pending: ["Allarmi", "In ordine di gravità"],
  all: ["Registro eventi", "Tutto quello che arriva dalle centrali"],
  customers: ["Impianti", "Clienti, zone, partizioni e stato in tempo reale"],
  guards: ["Guardie", "Chi è in servizio, dove si trova e i giri ronda"],
  map: ["Mappa", "Guardie e impianti in tempo reale"],
  rota: ["Turni", "Pianifica la settimana delle guardie e inviala sulla loro app"],
  report: ["Report", "Statistiche, esiti e tempi di intervento"],
  admin: ["Gestione", "Utenti e gruppi, ricevitori, backup e sicurezza"],
};
const DAYS_DEFAULT = ["Lunedì", "Martedì", "Mercoledì", "Giovedì", "Venerdì", "Sabato", "Domenica"];
const IC = {
  check: '<svg viewBox="0 0 24 24"><path d="M20 6 9 17l-5-5"/></svg>',
  bell: '<svg viewBox="0 0 24 24"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><path d="m10.3 3.9-8.2 14A2 2 0 0 0 3.8 21h16.4a2 2 0 0 0 1.7-3.1l-8.2-14a2 2 0 0 0-3.4 0z"/><path d="M12 9v4M12 17h.01"/></svg>',
  home: '<svg viewBox="0 0 24 24"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/></svg>',
  cam: '<svg viewBox="0 0 24 24"><path d="m16 13 5.2 3.5a.5.5 0 0 0 .8-.4V7.9a.5.5 0 0 0-.8-.4L16 11"/><rect x="2" y="6" width="14" height="12" rx="2"/></svg>',
  phone: '<svg viewBox="0 0 24 24"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/></svg>',
  map: '<svg viewBox="0 0 24 24"><path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/></svg>',
};

const $ = (s) => document.querySelector(s);
const state = {
  me: null,
  outcomes: {},
  all: [],
  logAccount: "",
  pending: new Map(),
  accounts: [],
  customers: [],
  unregistered: [],
  zoneTypes: [""],
  users: [],
  alertQueue: [],
  snoozeUntil: 0,
  muted: localStorage.getItem("muted") === "1",
  voice: localStorage.getItem("voice") === "1",
  theme: localStorage.getItem("theme") === "light" ? "light" : "dark",
  incident: null,       // {event, notes, customer, recent, dispatches}
  editing: null,
  editingUser: null,
  view: "home",
  dash: null,
  week: [],
  dispatches: [],
  notices: [],
  journal: [],
  operators: [],
  patrols: [],
  days: DAYS_DEFAULT,
  statRange: "today",
  feed: "journal",
  cal: { start: null, sel: null, days: [] },
};
// i permessi arrivano dal gruppo dell'utente (Gestione → Utenti e gruppi)
const can = (p) => !!state.me && (state.me.perms || []).includes(p);
const canAny = (spec) => String(spec).split("|").some(can);
function applyPerms() {
  document.querySelectorAll("[data-perm]").forEach((el) => el.classList.toggle("hidden", !canAny(el.dataset.perm)));
}

/* ------------------------------------------------------------------ utilità */
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function fmtTime(iso) {
  if (!iso) return { t: "", d: "" };
  const d = new Date(iso);
  const today = new Date().toDateString() === d.toDateString();
  return {
    t: d.toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit", second: "2-digit" }),
    d: today ? "oggi" : d.toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit", year: "2-digit" }),
  };
}
const fmtFull = (iso) => (iso ? new Date(iso).toLocaleString("it-IT") : "");
const hhmm = (iso) => (iso ? new Date(iso).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }) : "");
function ago(iso) {
  if (!iso) return "";
  const s = Math.max(0, (Date.now() - new Date(iso)) / 1000);
  if (s < 60) return "adesso";
  if (s < 3600) return `${Math.floor(s / 60)} min fa`;
  if (s < 86400) return `${Math.floor(s / 3600)} h fa`;
  return `${Math.floor(s / 86400)} g fa`;
}
function minsSince(iso) {
  const m = Math.max(0, Math.floor((Date.now() - new Date(iso)) / 60000));
  return m < 1 ? "meno di 1 min" : m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`;
}
function where(e) {
  const p = [e.site];
  if (e.zone) p.push(`Zona ${e.zone}${e.zone_name ? " · " + e.zone_name : ""}`);
  if (hasArea(e)) p.push(partLabel(e));
  if (e.user && p.length < 2) p.push(`Utente ${e.user}`);
  if (e.text && !e.zone) {   // solo la prima riga: il testo completo è nella scheda dell'allarme
    const t = e.text.split("\n")[0];
    p.push(t.length > 110 ? t.slice(0, 108) + "…" : t);
  }
  return p.join(" — ");
}
// la partizione 1 senza nome è quella di default delle centrali senza partizioni: non serve mostrarla
const hasArea = (e) => !!e.area && e.area !== "0" && (!!e.area_name || e.area !== "1");
const partLabel = (e) => `Partizione ${e.area}${e.area_name ? " · " + e.area_name : ""}`;
const needsAck = (e) => ATTENTION.has(e.category) && !e.acked_at && !e.in_test;
const telHref = (n) => "tel:" + String(n).replace(/[^\d+]/g, "");
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function mondayOf(d) {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return x;
}
function untilLabel(until) {
  if (!until) return "senza scadenza";
  const d = new Date(until);
  if (d.toDateString() === new Date().toDateString()) return `fino alle ${hhmm(until)}`;
  return `fino al ${d.toLocaleDateString("it-IT", { day: "numeric", month: "numeric" })} ${hhmm(until)}`;
}
const shortUntil = (until) => (until ? new Date(until).toLocaleDateString("it-IT", { day: "numeric", month: "numeric" }) : "sempre");
function initials(name) {
  const w = String(name || "?").trim().split(/\s+/).filter(Boolean);
  return (w.length > 1 ? w[0][0] + w[1][0] : (w[0] || "?").slice(0, 2)).toUpperCase();
}
function avColor(name) {
  let h = 0;
  for (const ch of String(name || "")) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return "c" + ((h % 6) + 1);
}
const avatarHtml = (user, full) => `<span class="av ${avColor(user)}" title="${esc(full || user)}">${esc(initials(full || user))}</span>`;
const reduceMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// numeri che "salgono" come nel cruscotto del video
function countUp(el, to) {
  if (!el) return;
  to = Number(to) || 0;
  const from = Number(el.dataset.v || 0);
  el.dataset.v = String(to);
  if (from === to || reduceMotion() || document.hidden) { el.textContent = to; return; }
  const t0 = performance.now(), dur = 750;
  const step = (t) => {
    if (el.dataset.v !== String(to)) return;
    const k = Math.min(1, (t - t0) / dur);
    el.textContent = Math.round(from + (to - from) * (1 - Math.pow(1 - k, 3)));
    if (k < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

function toast(msg, ms = 2800) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.add("hidden"), ms);
}

async function api(path, { method = "GET", body } = {}) {
  const opts = { method, headers: { "X-Requested-With": "siaip" } };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const r = await fetch(path, opts);
  if (r.status === 401 && !path.startsWith("/api/me/")) { location.href = "./"; throw new Error("Accesso richiesto"); }
  const d = await r.json().catch(() => ({}));
  if (r.status === 403 && d.code === "2fa_required") showMfaRequired();
  if (!r.ok) throw new Error(d.error || `Errore ${r.status}`);
  return d;
}

/* ------------------------------------------------------------------ eventi */
function pills(e) {
  let p = "";
  const att = ATTENTION.has(e.category);
  if (e.in_test) p += `<span class="pill test">Test</span>`;
  if (att && !e.acked_at && e.escalated_at) p += `<span class="pill late">Sollecito</span>`;
  if (att && !e.acked_at && e.restored_at) p += `<span class="pill rest">Ripristinata</span>`;
  if (e.media) p += `<span class="pill photo" title="Foto allegate">${IC.cam}${e.media}</span>`;
  return p;
}
// dettagli dell'evento (zona, partizione, utente, testo): ognuno nel suo pezzetto, senza lunghe catene di trattini
function evDetail(e) {
  const p = [];
  if (e.zone) p.push(`Zona ${e.zone}${e.zone_name ? " " + e.zone_name : ""}`);
  if (hasArea(e)) p.push(partLabel(e));
  if (e.user && p.length < 2) p.push(`Utente ${e.user}`);
  if (e.text && !e.zone) {   // solo la prima riga: il testo completo è nella scheda dell'allarme
    const t = e.text.split("\n")[0];
    p.push(t.length > 110 ? t.slice(0, 108) + "…" : t);
  }
  return p.map((x) => `<span>${esc(x)}</span>`).join("");
}
// colonna "stato": da prendere, in gestione da chi, chiuso con quale esito
function evState(e) {
  if (!ATTENTION.has(e.category)) return "";
  if (e.acked_at) return `<span class="st done">${esc(state.outcomes[e.outcome] || "Chiuso")}</span><small>${esc(e.acked_by || "")}</small>`;
  if (e.in_test) return `<span class="st">In test</span>`;
  if (e.taken_by) return `<span class="st taken">In gestione</span><small>${esc(e.taken_by)}</small>`;
  return `<span class="st free">Da prendere</span><small>${esc(minsSince(e.received_at))}</small>`;
}
function evItem(e) {
  const d = e.received_at ? new Date(e.received_at) : null;
  const today = d && new Date().toDateString() === d.toDateString();
  const hm = d ? d.toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" }) : "";
  const day = !d || today ? "" : d.toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit" });
  const li = document.createElement("li");
  li.className = `evr c-${e.category}` + (needsAck(e) ? " pending" : "") + (needsAck(e) && !e.taken_by ? " untaken" : "") +
    (e.acked_at ? " acked" : "") + (e.in_test ? " intest" : "");
  li.tabIndex = 0;
  li.innerHTML = `
    <time class="when" datetime="${esc(e.received_at || "")}" title="${esc(fmtFull(e.received_at))}"><b>${hm}</b>${day ? `<small>${day}</small>` : ""}</time>
    <span class="cat"><i></i>${esc(CAT_LABEL[e.category] || e.category)}</span>
    <div class="what"><b>${esc(e.description)}</b>${pills(e)}<small class="det">${evDetail(e)}</small></div>
    <div class="site" title="${e.account ? "Account " + esc(e.account) : ""}"><b>${esc(e.site || "")}</b></div>
    <div class="state">${evState(e)}</div>`;
  li.addEventListener("click", () => openIncident(e.id));
  li.addEventListener("keydown", (ev) => { if (ev.key === "Enter") openIncident(e.id); });
  return li;
}

function sortedPending() {
  return [...state.pending.values()].sort((a, b) => (a.priority - b.priority) || (b.id - a.id));
}

function renderPending() {
  const items = sortedPending();
  const list = $("#pendingList");
  list.replaceChildren(...items.map(evItem));
  if (!items.length) list.innerHTML = `<li class="empty">✓ Nessun allarme aperto</li>`;
  const n = items.length;
  const badge = $("#pendingCount");
  badge.textContent = n;
  badge.classList.toggle("hidden", n === 0);
  $("#ackAll").disabled = n === 0;
  const untaken = items.filter((e) => !e.taken_by).length;
  $("#pendingHint").textContent = n ? `${n} ${n > 1 ? "allarmi aperti" : "allarme aperto"}${untaken ? ` · ${untaken} da prendere in carico` : ""}` : "Nessun allarme da gestire";
  const title = state.centerName || "Vegl-IO";
  document.title = n ? `(${n}) ${title}` : title;
  if (navigator.setAppBadge) (n ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => {});
  updateSound();
  renderHome();
}

function renderSummary() {
  const regs = state.accounts.filter((a) => a.registered);
  const count = (f) => regs.filter(f).length;
  const tiles = [
    ["Impianti", regs.length, "", ""],
    ["In linea", count((a) => a.state === "online"), "restore", ""],
    ["Non in linea", count((a) => a.state === "offline"), "alarm", "offline"],
    ["Inseriti", count((a) => a.arm_state === "armed" || a.arm_state === "partial"), "arm", "armed"],
    ["Disinseriti", count((a) => a.arm_state === "disarmed"), "disarm", "disarmed"],
    ["In test", count((a) => a.in_test), "fault", "test"],
  ];
  $("#summary").innerHTML = tiles.map(([l, n, c, f]) =>
    `<div class="tile${f ? " click" : ""}${c ? " c-" + c : ""}" data-f="${f}"><b>${n}</b><span>${l}</span></div>`).join("");
  $("#summary").querySelectorAll(".tile.click").forEach((t) => t.addEventListener("click", () => goCustomers(t.dataset.f)));
}
function goCustomers(filter) {
  $("#custFilter").value = filter || "";
  showView("customers");
  renderCustomers();
}

function renderAll() {
  const q = $("#logSearch").value.trim().toLowerCase();
  const onlyAlarms = $("#logAlarms").checked;
  const list = state.all.filter((e) => (!onlyAlarms || ATTENTION.has(e.category)) &&
    (!q || [e.description, e.site, e.zone_name, e.area_name, e.user, e.code, e.account, e.text]
      .some((v) => (v || "").toLowerCase().includes(q))));
  $("#allList").replaceChildren(...list.map(evItem));
  if (!list.length) $("#allList").innerHTML = `<li class="empty">${state.all.length ? "Nessun evento con questi filtri" : "Nessun evento"}</li>`;
  if (state.feed === "events") renderFeed();
  renderHomeLog();
}

async function loadLog() {
  const acc = state.logAccount ? `&account=${encodeURIComponent(state.logAccount)}` : "";
  state.all = await api(`/api/events?limit=200${acc}`);
  $("#more").disabled = false;
  renderAll();
}

/* ------------------------------------------------------------------ cruscotto */
// una spia del quadro: numero, stato (alarm, warn, ok o spenta) e riga di spiegazione
function setLamp(id, n, level, sub) {
  const el = $(id);
  el.classList.remove("alarm", "warn", "ok");
  if (level) el.classList.add(level);
  if (sub !== undefined) $(id + "Sub").textContent = sub;
  if (n !== null) countUp($(id + "N"), n);
}
function renderHome() {
  if (state.view !== "home" || !state.me) return;
  const items = sortedPending();
  const untaken = items.filter((e) => !e.taken_by);
  const regs = state.accounts.filter((a) => a.registered);
  const on = regs.filter((a) => a.state === "online").length;
  const off = regs.filter((a) => a.state === "offline").length;
  const never = regs.length - on - off;
  const armed = regs.filter((a) => a.arm_state === "armed" || a.arm_state === "partial").length;
  const dis = regs.filter((a) => a.arm_state === "disarmed").length;
  const today = (state.dash && state.dash.today) || {};

  const oldest = untaken.reduce((m, e) => (!m || e.received_at < m.received_at ? e : m), null);
  setLamp("#annOpen", items.length, untaken.length ? "alarm" : items.length ? "warn" : "ok",
    !items.length ? "nessun allarme aperto" : untaken.length ? `${untaken.length} da prendere, il primo da ${minsSince(oldest.received_at)}` : "tutti presi in carico");
  setLamp("#annLine", null, off ? "alarm" : regs.length && on === regs.length ? "ok" : null,
    !regs.length ? "nessun impianto registrato" : off ? `${off} non in linea` : never ? `${never} mai collegati` : "tutti in linea");
  countUp($("#annOnN"), on);
  $("#annRegN").textContent = regs.length;
  $("#annLine").dataset.filter = off ? "offline" : "";
  setLamp("#annArm", armed, null, dis ? `${dis} disinseriti` : regs.length ? "nessuno disinserito" : "—");
  setLamp("#annDay", today.events || 0, null, `${today.alarms || 0} allarmi, ${today.closed || 0} chiusi`);

  $("#queueNote").textContent = items.length ? `${items.length} ${items.length > 1 ? "aperti" : "aperto"}, in ordine di gravità` : "";
  const hp = $("#homePending");
  hp.replaceChildren(...items.slice(0, 8).map(evItem));
  if (!items.length) hp.innerHTML = `<li class="empty">Nessun allarme da gestire. I nuovi compaiono qui e a tutto schermo.</li>`;
  else if (items.length > 8) hp.insertAdjacentHTML("beforeend", `<li class="empty-mini">e altri ${items.length - 8} nella coda</li>`);

  renderHomeLog();
  renderOps();
  renderStats();
  renderHomeDispatches();
  renderNoticesStrip();
  renderFeed();
}
function renderHomeLog() {
  if (state.view !== "home") return;
  const ul = $("#homeLog");
  ul.replaceChildren(...state.all.filter((e) => !state.pending.has(e.id)).slice(0, 10).map(evItem));
  if (!ul.children.length) ul.innerHTML = `<li class="empty">Nessun altro evento recente.</li>`;
}
// operatori collegati: piccole iniziali in alto, solo se ce ne sono
function renderOps() {
  const all = state.operators || [];
  const ops = all.filter((o) => !state.me || o.username !== state.me.username);
  const box = $("#topOps");
  box.innerHTML = ops.slice(0, 4).map((o) => avatarHtml(o.username, o.full_name)).join("") +
    (ops.length > 4 ? `<span class="av more">+${ops.length - 4}</span>` : "");
  box.classList.toggle("hidden", !ops.length);
  box.title = ops.length ? `Collegati: ${ops.map((o) => o.full_name || o.username).join(", ")}` : "";
  const n = $("#opsNote");
  if (n) n.textContent = all.length ? `${all.length} ${all.length === 1 ? "operatore collegato" : "operatori collegati"}` : "";
}

function renderStats() {
  let rows;
  if (state.statRange === "today") {
    const t = (state.dash && state.dash.today) || {};
    $("#statTitle").textContent = "Oggi";
    rows = [["Eventi ricevuti", t.events || 0], ["Allarmi", t.alarms || 0], ["Allarmi chiusi", t.closed || 0],
      ["Presa in carico media", t.avg_take_seconds != null ? fmtDur(t.avg_take_seconds) : "—"], ["Falsi allarmi", t.false || 0]];
  } else {
    const w = state.week || [];
    const a = w.reduce((n, d) => n + d.alarms, 0), b = w.reduce((n, d) => n + d.events, 0);
    const today = isoDay(new Date());
    const past = w.filter((d) => d.date <= today).length || 1;
    const worst = w.reduce((m, d) => (d.alarms > (m ? m.alarms : 0) ? d : m), null);
    $("#statTitle").textContent = "Ultimi 7 giorni";
    rows = [["Eventi ricevuti", b], ["Allarmi", a], ["Giorni con allarmi", w.filter((d) => d.alarms > 0).length],
      ["Eventi al giorno", Math.round(b / past)],
      ["Giorno più pesante", worst ? new Date(worst.date + "T12:00").toLocaleDateString("it-IT", { weekday: "long" }) : "—"]];
  }
  $("#statFig").innerHTML = rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("");
}

function renderHomeDispatches() {
  const ul = $("#homeDisp");
  ul.innerHTML = state.dispatches.length ? state.dispatches.map((d) => `
    <li data-ev="${d.event_id}"><b>${esc(d.patrol)} → ${esc(d.site)}</b>
      <span>${d.arrived_at ? "sul posto da " + minsSince(d.arrived_at) : "in viaggio da " + minsSince(d.sent_at)}</span></li>`).join("")
    : `<li class="empty-mini">Nessuna pattuglia in intervento</li>`;
}

function renderNoticesStrip() {
  const n = state.notices;
  $("#noticeN").textContent = n.length;
  $("#homeNotices").innerHTML = n.length ? n.map((x) => `
    <div class="ncard" data-cid="${x.customer_id}" title="${esc(untilLabel(x.until))} · ${esc(x.created_by)}">
      <div class="thumb">${IC.warn}<span class="tl">${esc(shortUntil(x.until))}</span></div>
      <b>${esc(x.name)}</b><p>${esc(x.text)}</p></div>`).join("")
    : `<p class="empty-mini">Nessun avviso attivo. Si aggiungono dalla scheda dell'impianto (es. "cliente in ferie, chiavi dal vicino").</p>`;
}

function renderFeed() {
  if (state.view !== "home") return;
  document.querySelectorAll(".feed-tabs button").forEach((b) => b.classList.toggle("on", b.dataset.feed === state.feed));
  $("#journalForm").classList.toggle("hidden", state.feed !== "journal" || !can("journal"));
  const ul = $("#feedList");
  if (state.feed === "journal") {
    ul.innerHTML = state.journal.length ? state.journal.map((j) => `
      <li class="fi">${avatarHtml(j.user)}<div class="t">${esc(j.text)}</div>
        <small>${esc(j.user)} · ${esc(fmtTime(j.at).d)} ${esc(hhmm(j.at))}</small>
        ${j.user === state.me.username || can("audit") ? `<button class="chip-btn act" data-del="${j.id}">Togli</button>` : ""}</li>`).join("")
      : `<li class="empty-mini">Nessuna nota. Scrivi qui le consegne per chi fa il turno dopo.</li>`;
  } else if (state.feed === "events") {
    const ev = state.all.slice(0, 20);
    ul.innerHTML = ev.length ? ev.map((e) => `
      <li class="fi c-${esc(e.category)}"><span class="fic"></span>
        <div class="t">${esc(CAT_LABEL[e.category] || e.category)} · ${esc(e.description)}</div>
        <small>${esc(e.site)} · ${esc(hhmm(e.received_at))}</small>
        <button class="chip-btn act" data-ev="${e.id}">Apri</button></li>`).join("")
      : `<li class="empty-mini">Nessun evento</li>`;
  } else {
    ul.innerHTML = state.operators.length ? state.operators.map((o) => `
      <li class="fi">${avatarHtml(o.username, o.full_name)}<div class="t">${esc(o.full_name || o.username)}</div>
        <small>${esc(o.username)}${o.username === state.me.username ? " · sei tu" : ""}</small>
        <span class="act dot ok"></span></li>`).join("")
      : `<li class="empty-mini">Nessun operatore collegato</li>`;
  }
}

async function loadDashboard() {
  if (!can("events.view")) return;
  try {
    const [d, week] = await Promise.all([api("/api/dashboard"), api("/api/stats/days")]);
    state.dash = d;
    state.week = week;
    state.dispatches = d.dispatches;
    state.notices = d.notices;
    state.journal = d.journal;
    state.operators = d.operators;
  } catch { return; }
  renderOps();
  renderHome();
  renderStats();
  renderCustomers();
}
let dashTimer = null;
function scheduleDash() {
  clearTimeout(dashTimer);
  dashTimer = setTimeout(() => { loadDashboard(); loadCalendar(); }, 2500);
}

async function loadCalendar() {
  if (!can("events.view")) return;
  if (!state.cal.start) state.cal.start = mondayOf(new Date());
  if (!state.cal.sel) state.cal.sel = isoDay(new Date());
  try { state.cal.days = await api(`/api/stats/days?start=${isoDay(state.cal.start)}&days=7`); } catch { state.cal.days = []; }
  renderCalendar();
}
function renderCalendar() {
  const start = state.cal.start;
  if (!start) return;
  const mid = new Date(start); mid.setDate(mid.getDate() + 3);
  $("#calTitle").textContent = mid.toLocaleDateString("it-IT", { month: "long", year: "numeric" });
  const today = isoDay(new Date());
  const by = Object.fromEntries(state.cal.days.map((d) => [d.date, d]));
  let html = "";
  for (let i = 0; i < 7; i++) {
    const d = new Date(start); d.setDate(d.getDate() + i);
    const iso = isoDay(d), s = by[iso] || { events: 0, alarms: 0 };
    const dots = (s.events ? "<i></i>" : "") + (s.alarms ? '<i class="al"></i>' : "") + (s.alarms > 5 ? '<i class="al"></i>' : "");
    html += `<button class="day${iso === today ? " today" : ""}${iso === state.cal.sel ? " sel" : ""}" data-d="${iso}">
      ${esc(d.toLocaleDateString("it-IT", { weekday: "short" }).slice(0, 3))}<b>${d.getDate()}</b><span class="dots">${dots}</span></button>`;
  }
  $("#calDays").innerHTML = html;
  const sel = by[state.cal.sel];
  if (sel) {
    const d = new Date(state.cal.sel + "T12:00");
    $("#calInfo").innerHTML = `${esc(d.toLocaleDateString("it-IT", { weekday: "long", day: "numeric" }))}: <b>${sel.events}</b> ${sel.events === 1 ? "evento" : "eventi"} · <b>${sel.alarms}</b> ${sel.alarms === 1 ? "allarme" : "allarmi"}
      <button class="link" data-rep="${state.cal.sel}">Apri nel report</button>`;
  } else {
    $("#calInfo").textContent = "Tocca un giorno per vedere quanti eventi e allarmi ci sono stati.";
  }
}

/* ------------------------------------------------------------------ banner + suono + voce */
function showNextAlert() {
  while (state.alertQueue.length && !state.pending.has(state.alertQueue[state.alertQueue.length - 1])) state.alertQueue.pop();
  const id = state.alertQueue[state.alertQueue.length - 1];
  const box = $("#alert");
  if (!id || (state.incident && state.incident.event.id === id)) { box.classList.add("hidden"); return; }
  const e = state.pending.get(id);
  const { t, d } = fmtTime(e.received_at);
  box.className = `alert c-${e.category}`;
  const others = state.alertQueue.length - 1;
  $("#alertCat").textContent = (CAT_LABEL[e.category] || e.category) + (others > 0 ? `  (+${others})` : "");
  $("#alertDesc").textContent = e.description;
  $("#alertWhere").textContent = where(e);
  $("#alertTime").textContent = `${d} ${t}`;
}

const sound = {
  ctx: null, timer: null, fast: null,
  start(fast) {
    if (this.timer && this.fast === fast) return;
    this.stop();
    try { this.ctx = this.ctx || new AudioContext(); this.ctx.resume(); } catch { return; }
    this.fast = fast;
    const beep = () => {
      const o = this.ctx.createOscillator(), g = this.ctx.createGain();
      o.type = "square"; o.frequency.value = fast ? 1046 : 660;
      g.gain.setValueAtTime(0.0001, this.ctx.currentTime);
      g.gain.exponentialRampToValueAtTime(0.25, this.ctx.currentTime + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, this.ctx.currentTime + 0.35);
      o.connect(g).connect(this.ctx.destination);
      o.start(); o.stop(this.ctx.currentTime + 0.4);
    };
    beep();
    this.timer = setInterval(beep, fast ? 900 : 2500);
  },
  stop() { clearInterval(this.timer); this.timer = null; this.fast = null; },
};
// il suono continua finché c'è un allarme che nessuno ha preso in carico
function updateSound() {
  const untaken = [...state.pending.values()].filter((e) => !e.taken_by);
  if (state.muted || !untaken.length || Date.now() < state.snoozeUntil) { sound.stop(); return; }
  sound.start(untaken.some((e) => e.priority <= 2));
}
setInterval(updateSound, 5000);

// la voce legge l'allarme (come la sintesi vocale dei software di centrale)
function say(text) {
  if (!("speechSynthesis" in window)) return;
  const u = new SpeechSynthesisUtterance(text);
  u.lang = "it-IT";
  const v = speechSynthesis.getVoices().find((x) => (x.lang || "").toLowerCase().startsWith("it"));
  if (v) u.voice = v;
  speechSynthesis.speak(u);
}
function speakEvent(e) {
  if (!state.voice) return;
  const zone = e.zone ? `zona ${e.zone}${e.zone_name ? ", " + e.zone_name : ""}` : "";
  say(`${CAT_LABEL[e.category] || ""}. ${e.site}. ${e.description}. ${zone}`);
}

/* ------------------------------------------------------------------ gestione allarme */
async function openIncident(id) {
  let d;
  try { d = await api(`/api/events/${id}`); } catch (err) { toast(err.message); return; }
  const same = state.incident && state.incident.event.id === d.event.id;
  state.incident = d;
  renderIncident();
  if (!same && can("guards.manage")) loadGuards().catch(() => {});   // chi è libero adesso
  if (!same) $("#incClose").classList.add("hidden");
  $("#incident").classList.remove("hidden");
  if (!same) $("#incident").scrollTop = 0;
  showNextAlert();
}
function closeIncident() {
  state.incident = null;
  $("#incident").classList.add("hidden");
  showNextAlert();
}

function renderIncident() {
  const { event: e, notes, customer: c, recent } = state.incident;
  const open = ATTENTION.has(e.category) && !e.acked_at;
  $("#incTitle").textContent = e.site;
  let status;
  if (!ATTENTION.has(e.category)) status = "Evento informativo";
  else if (e.acked_at) status = `Chiuso da ${e.acked_by || "?"} alle ${fmtFull(e.acked_at)} · ${state.outcomes[e.outcome] || e.outcome || ""}`;
  else if (e.taken_by) status = `In gestione: ${e.taken_by} dalle ${hhmm(e.taken_at)}`;
  else status = `APERTO · nessuno lo ha preso in carico`;
  const box = $("#incHead");
  box.className = `inc-head c-${e.category}`;
  box.innerHTML = `
    <div class="cat">${esc(CAT_LABEL[e.category] || e.category)}${e.in_test ? " · IMPIANTO IN TEST" : ""}</div>
    <div class="desc">${esc(e.description)}</div>
    ${e.zone ? `<div class="zone">Zona ${esc(e.zone)}${e.zone_name ? " · " + esc(e.zone_name) : ""}</div>` : ""}
    ${hasArea(e) ? `<div class="zone">${esc(partLabel(e))}</div>` : ""}
    ${e.user ? `<div class="zone">Utente ${esc(e.user)}</div>` : ""}
    ${e.protocol === "SMTP" && e.text ? `<div class="zone">Email: ${esc(e.text.split("\n")[0])}</div>` : ""}
    <div class="meta">${esc(fmtFull(e.received_at))} (${ago(e.received_at)}) · account ${esc(e.account)}</div>
    <div class="meta"><b>${esc(status)}</b>
      ${open && e.restored_at ? `<span class="pill">zona ripristinata alle ${esc(hhmm(e.restored_at))}</span>` : ""}
      ${open && e.escalated_at ? `<span class="pill">sollecitato alle ${esc(hhmm(e.escalated_at))}</span>` : ""}</div>`;

  // avvisi temporanei dell'impianto, in evidenza
  $("#incNotices").innerHTML = ((c && c.notices) || []).map((n) => `
    <div class="notice">${IC.warn}<div>${esc(n.text)}<small>${esc(untilLabel(n.until))} · inserito da ${esc(n.created_by)}</small></div></div>`).join("");

  const me = state.me.username;
  const take = $("#incTake");
  const handle = can("events.handle");
  take.classList.toggle("hidden", !handle || !open || e.taken_by === me);
  take.textContent = e.taken_by ? `Subentro a ${e.taken_by}` : "Prendo in carico";
  $("#incCloseBtn").classList.toggle("hidden", !handle || !open);
  $("#incNoteForm").classList.toggle("hidden", !handle || (!open && !ATTENTION.has(e.category)));
  $("#incQuick").classList.toggle("hidden", !handle || !open);

  // cliente
  const cc = $("#incCustomer");
  if (!c) {
    cc.innerHTML = `<h3>Impianto</h3><p>Account <b>${esc(e.account)}</b> non registrato tra i clienti.</p>
      ${can("customers.edit") ? `<button class="btn small" id="incReg">Registra cliente</button>` : ""}`;
    const b = $("#incReg");
    if (b) b.addEventListener("click", () => { closeIncident(); openCustomer(null, e.account); });
  } else {
    const addr = [c.address, c.city].filter(Boolean).join(", ");
    const acc = state.accounts.find((a) => a.account === c.account) || {};
    const rows = [
      ["Indirizzo", addr ? `${esc(addr)}<br><a href="https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(addr)}" target="_blank" rel="noopener">Apri mappa ↗</a>` : ""],
      ["Telefono", c.phone ? `<a href="${telHref(c.phone)}">${esc(c.phone)}</a>` : ""],
      ["Parola d'ordine", c.keyword ? `<span class="keyword">${esc(c.keyword)}</span>` : ""],
      ["Centrale", esc(statusLine(acc))],
      ["Inserimento", partStatesHtml(acc, c.partitions)],
      ["Oggi", esc(c.today)],
      ["Note", esc(c.notes)],
    ].filter(([, v]) => v);
    const cams = (c.camera_list || []).map((k) =>
      `<a class="cam" href="${esc(k.url)}" target="_blank" rel="noopener noreferrer">${IC.cam}${esc(k.name)}</a>`).join("");
    cc.innerHTML = `<h3>${esc(c.name)}</h3>
      ${c.procedure ? `<div class="procedure"><b>Procedura</b>\n${esc(c.procedure)}</div>` : ""}
      <dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
      ${cams ? `<div class="cams">${cams}</div>` : ""}
      <div class="form-actions"><button class="btn ghost small" id="incCust">Scheda cliente</button></div>`;
    $("#incCust").addEventListener("click", () => openCustomer(c.id));
  }

  // rubrica
  const list = (c && c.contact_list) || [];
  const ol = $("#incContacts");
  ol.innerHTML = list.length ? list.map((p, i) => `
    <li><div class="who">${esc(p.name)} ${p.role ? `<small>· ${esc(p.role)}</small>` : ""}</div>
      ${p.notes ? `<div class="cnote">${esc(p.notes)}</div>` : ""}
      <div class="calls">
        ${p.phone ? `<a class="call" href="${telHref(p.phone)}" data-i="${i}" data-n="${esc(p.phone)}">${IC.phone} ${esc(p.phone)}</a>` : ""}
        ${p.phone2 ? `<a class="call alt" href="${telHref(p.phone2)}" data-i="${i}" data-n="${esc(p.phone2)}">${IC.phone} ${esc(p.phone2)}</a>` : ""}
      </div></li>`).join("") : `<li class="empty">Nessun contatto in rubrica</li>`;
  ol.querySelectorAll("a.call").forEach((a) => a.addEventListener("click", () => {
    if (open && can("events.handle")) addNote(`Chiamata a ${list[a.dataset.i].name} (${a.dataset.n})`);
  }));

  renderIncidentDispatches();
  renderIncidentReport();
  renderIncidentMedia();

  // cronologia
  $("#incNotes").innerHTML = notes.length ? notes.map(noteItem).join("") : `<li class="muted">Nessuna nota</li>`;
  const dn = $("#incNotes"); dn.scrollTop = dn.scrollHeight;

  $("#incRecent").replaceChildren(...recent.filter((r) => r.id !== e.id).slice(0, 12).map(evItem));

  const tech = [["Codice", e.code], ["Protocollo", `${e.protocol}${e.seq ? " · seq " + e.seq : ""}`],
    ["Ora centrale", fmtFull(e.panel_time)], ["Da", e.remote], ["Testo", e.text], ["Frame", e.raw]].filter(([, v]) => v);
  $("#incTech").innerHTML = tech.map(([k, v]) => `<dt>${k}</dt><dd class="mono">${esc(v)}</dd>`).join("");
}
/* foto arrivate via email: miniature e visione a tutto schermo */
function renderIncidentMedia() {
  const media = state.incident.media || [];
  $("#incMediaBox").classList.toggle("hidden", !media.length);
  $("#incMediaInfo").textContent = media.length ? `— ${media.length} ${media.length === 1 ? "foto" : "foto"} dal dispositivo` : "";
  const grid = $("#incMedia");
  grid.replaceChildren(...media.map((m, i) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "thumb";
    b.title = m.name || `Immagine ${i + 1}`;
    const img = document.createElement("img");
    img.loading = "lazy";
    img.alt = m.name || `Immagine ${i + 1}`;
    img.src = m.url;
    b.append(img);
    b.addEventListener("click", () => openLightbox(media, i));
    return b;
  }));
}
const lb = { list: [], i: 0 };
function openLightbox(list, i) {
  lb.list = list; lb.i = i;
  showLightbox();
  $("#lightbox").classList.remove("hidden");
}
function showLightbox() {
  const m = lb.list[lb.i];
  if (!m) return;
  $("#lbImg").src = m.url;
  $("#lbImg").alt = m.name || "";
  $("#lbOpen").href = m.url;
  $("#lbCount").textContent = `${lb.i + 1} / ${lb.list.length}`;
  $("#lbPrev").classList.toggle("invisible", lb.list.length < 2);
  $("#lbNext").classList.toggle("invisible", lb.list.length < 2);
}
function stepLightbox(d) {
  if (lb.list.length < 2) return;
  lb.i = (lb.i + d + lb.list.length) % lb.list.length;
  showLightbox();
}
function closeLightbox() { $("#lightbox").classList.add("hidden"); $("#lbImg").removeAttribute("src"); }
$("#lbClose").addEventListener("click", closeLightbox);
$("#lbPrev").addEventListener("click", () => stepLightbox(-1));
$("#lbNext").addEventListener("click", () => stepLightbox(1));
$("#lightbox").addEventListener("click", (ev) => { if (ev.target.id === "lightbox" || ev.target.id === "lbImg") closeLightbox(); });
window.addEventListener("keydown", (ev) => {   // prima degli altri tasti: Esc chiude solo la foto
  if ($("#lightbox").classList.contains("hidden")) return;
  if (["Escape", "ArrowLeft", "ArrowRight"].includes(ev.key)) { ev.stopImmediatePropagation(); ev.preventDefault(); }
  if (ev.key === "Escape") closeLightbox();
  else if (ev.key === "ArrowLeft") stepLightbox(-1);
  else if (ev.key === "ArrowRight") stepLightbox(1);
}, true);

const noteItem = (n) => `<li class="k-${esc(n.kind)}"><span class="at">${esc(fmtFull(n.at))} · ${esc(n.user)}</span>${esc(n.text)}</li>`;

function renderIncidentDispatches() {
  const { event: e, dispatches = [] } = state.incident;
  const open = ATTENTION.has(e.category) && !e.acked_at;
  $("#incDispatchBox").classList.toggle("hidden", !open && !dispatches.length);
  $("#incDispatchForm").classList.toggle("hidden", !open || !can("dispatch"));
  renderGuardPick(open);
  const step = (label, at, cls) => `<div class="step ${cls}"><b>${at ? esc(hhmm(at)) : "—"}</b>${label}</div>`;
  $("#incDispatches").innerHTML = dispatches.map((d) => {
    const st = d.ended_at ? "Intervento concluso" : d.arrived_at ? `Sul posto da ${minsSince(d.arrived_at)}` : d.guard_id && !d.accepted_at
      ? `Inviato da ${minsSince(d.sent_at)}, la guardia non ha ancora accettato` : `In viaggio da ${minsSince(d.sent_at)}`;
    const trip = d.arrived_at
      ? ` · arrivata in ${Math.max(0, Math.round((new Date(d.arrived_at) - new Date(d.sent_at)) / 60000))} min` : "";
    return `<li class="dsp">
      <div class="dsp-top"><b>${esc(d.patrol)}</b><span>${esc(st)}${esc(trip)}</span></div>
      <div class="steps">${step("Inviata", d.sent_at, "done")}
        ${step("Arrivata", d.arrived_at, d.arrived_at ? "done" : d.ended_at ? "" : "now")}
        ${step("Conclusa", d.ended_at, d.ended_at ? "done" : d.arrived_at ? "now" : "")}</div>
      ${d.report ? `<p>${esc(d.report)}</p>` : ""}
      ${d.support_at ? `<p class="dsp-support">Ha chiesto una macchina di supporto alle ${esc(hhmm(d.support_at))}${d.support_note ? ": " + esc(d.support_note) : ""}</p>` : ""}
      ${d.signature_id ? `<p class="muted small"><a href="/api/media/${d.signature_id}" target="_blank" rel="noopener">Firma della guardia</a></p>` : ""}
      ${!d.ended_at && can("dispatch") ? `<div class="dsp-act">
        ${!d.arrived_at ? `<button type="button" class="btn small ok" data-arr="${d.id}">Arrivata sul posto</button>` : ""}
        <button type="button" class="btn small dark" data-end="${d.id}">Intervento concluso…</button></div>` : ""}
    </li>`;
  }).join("");
}

// rapporto d'intervento al cliente: anteprima modificabile, destinatari dalla scheda, invii già fatti
const REP_CH = { email: "Email", sms: "SMS", whatsapp: "WhatsApp" };
function renderIncidentReport() {
  const { event: e, customer: c, dispatches = [] } = state.incident;
  const show = !!c && can("events.handle") && (dispatches.length > 0 || !!e.acked_at) && ATTENTION.has(e.category);
  $("#incReportBox").classList.toggle("hidden", !show);
  if (!show) return;
  const has = c.report_emails || c.report_phones || c.report_whatsapp;
  $("#repInfo").textContent = has
    ? (c.report_auto ? "Per questo impianto il rapporto parte da solo quando l'allarme con intervento viene chiuso." : "")
    : "Nella scheda del cliente non ci sono destinatari per il rapporto: aggiungili in «Rapporto d'intervento al cliente».";
  if (state.repEvent !== e.id) {
    state.repEvent = e.id;
    $("#repBody").classList.add("hidden");
    $("#repOpen").classList.remove("hidden");
    $("#repSent").innerHTML = "";
    loadReportSent(e.id);
  }
}
function renderRepSent(rows) {
  $("#repSent").innerHTML = rows.map((r) => `<li class="${r.ok ? "ok" : "ko"}">${esc(fmtFull(r.at))} · ${esc(REP_CH[r.channel] || r.channel)}
    a ${esc(r.recipient)} · ${r.ok ? "inviato" : "NON inviato: " + esc(r.error)}${r.auto ? " · automatico" : ` · da ${esc(r.by)}`}</li>`).join("");
}
async function loadReportSent(eid) {
  try {
    const r = await api(`/api/events/${eid}/report`);
    if (state.repEvent === eid) { state.rep = r; renderRepSent(r.sent); }
  } catch { /* scheda cliente mancante: il riquadro resta senza storico */ }
}
async function openReport() {
  const e = state.incident.event;
  let r;
  try { r = state.rep = await api(`/api/events/${e.id}/report`); } catch (err) { toast(err.message); return; }
  $("#repSubject").value = r.subject;
  $("#repText").value = r.text;
  $("#repShort").value = r.short;
  const opts = [];
  for (const ch of ["email", "sms", "whatsapp"]) {
    for (const to of r.recipients[ch] || []) {
      const ok = r.channels[ch];
      opts.push(`<label class="check${ok ? "" : " muted"}"><input type="checkbox" data-ch="${ch}" value="${esc(to)}" ${ok ? "checked" : "disabled"}>
        ${esc(REP_CH[ch])}: ${esc(to)}${ok ? "" : ch === "email" ? " (email non configurata nelle impostazioni)" : " (Twilio non configurato nelle impostazioni)"}</label>`);
    }
  }
  $("#repTo").innerHTML = opts.join("") || `<p class="muted small">Nessun destinatario nella scheda del cliente.</p>`;
  $("#repPhotosBox").classList.toggle("hidden", !r.photos.length);
  $("#repPhotos").innerHTML = r.photos.map((p) => `<label class="check"><input type="checkbox" data-photo="${p.id}">
    <a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.name || "foto")}</a></label>`).join("");
  // senza Twilio: collegamenti che aprono WhatsApp o gli SMS di questo dispositivo con il testo già scritto
  const links = [];
  for (const to of r.recipients.whatsapp || []) if (!r.channels.whatsapp) links.push(`<a href="https://wa.me/${to.replace(/\D/g, "")}?text=${encodeURIComponent(r.text)}" target="_blank" rel="noopener">WhatsApp a ${esc(to)}</a>`);
  for (const to of r.recipients.sms || []) if (!r.channels.sms) links.push(`<a href="sms:${esc(to)}?body=${encodeURIComponent(r.short)}">SMS a ${esc(to)}</a>`);
  $("#repLinks").innerHTML = links.length ? `Manda dal tuo telefono o PC: ${links.join(" · ")}` : "";
  renderRepSent(r.sent);
  $("#repBody").classList.remove("hidden");
  $("#repOpen").classList.add("hidden");
}
async function sendReport() {
  const e = state.incident.event;
  const to = [...$("#repTo").querySelectorAll("input:checked")].map((i) => ({ channel: i.dataset.ch, to: i.value }));
  if (!to.length) { toast("Scegli almeno un destinatario"); return; }
  const photos = [...$("#repPhotos").querySelectorAll("input:checked")].map((i) => Number(i.dataset.photo));
  const btn = $("#repSend");
  btn.disabled = true;
  try {
    const r = await api(`/api/events/${e.id}/report`, { method: "POST", body: {
      subject: $("#repSubject").value, text: $("#repText").value, short: $("#repShort").value, to, photos } });
    const ko = r.sent.filter((x) => !x.ok).length;
    toast(ko ? `Rapporto: ${r.sent.length - ko} inviati, ${ko} non riusciti (vedi sotto)` : "Rapporto inviato al cliente", 5000);
    renderRepSent(r.all);
    if (!ko) { $("#repBody").classList.add("hidden"); $("#repOpen").classList.remove("hidden"); }
  } catch (err) { toast(err.message, 5000); } finally { btn.disabled = false; }
}
$("#repOpen").addEventListener("click", openReport);
$("#repSend").addEventListener("click", sendReport);
$("#repClose").addEventListener("click", () => { $("#repBody").classList.add("hidden"); $("#repOpen").classList.remove("hidden"); });

async function addNote(text) {
  const e = state.incident && state.incident.event;
  if (!e || !text) return;
  try { await api(`/api/events/${e.id}/notes`, { method: "POST", body: { text } }); } catch (err) { toast(err.message); }
}

async function takeIncident() {
  const e = state.incident.event;
  try {
    const r = await api(`/api/events/${e.id}/take`, { method: "POST" });
    if (!r.taken_by) toast("L'allarme è già stato chiuso");
  } catch (err) { toast(err.message); }
}

async function closeIncidentWithOutcome(ev) {
  ev.preventDefault();
  const f = $("#incClose");
  const outcome = f.elements.outcome.value;
  if (!outcome) { toast("Scegli l'esito"); return; }
  try {
    await api(`/api/events/${state.incident.event.id}/close`, { method: "POST", body: { outcome, note: f.elements.note.value } });
    toast("Allarme chiuso");
    f.reset();
    f.classList.add("hidden");
    // passa al prossimo allarme aperto, se c'è
    const next = sortedPending().find((x) => x.id !== state.incident.event.id);
    if (next) openIncident(next.id); else closeIncident();
  } catch (err) { toast(err.message); }
}

async function ackAll() {
  const n = state.pending.size;
  const note = prompt(`Chiudere tutti i ${n} allarmi aperti?\nScrivi il motivo (obbligatorio):`, "");
  if (!note || !note.trim()) return;
  try { await api(`/api/ack_all`, { method: "POST", body: { note } }); toast("Allarmi chiusi"); } catch (err) { toast(err.message); }
}

function applyUpdate(events) {
  for (const e of events) {
    if (needsAck(e)) state.pending.set(e.id, e); else state.pending.delete(e.id);
    const i = state.all.findIndex((x) => x.id === e.id);
    if (i >= 0) state.all[i] = e;
    if (state.incident && state.incident.event.id === e.id) { state.incident.event = e; openIncident(e.id); }
  }
  renderPending(); renderAll(); showNextAlert();
  scheduleDash();
}

function onEvent(e) {
  if (!state.logAccount || state.logAccount === e.account) {
    state.all.unshift(e);
    if (state.all.length > 500) state.all.length = 500;
  }
  if (needsAck(e)) {
    state.pending.set(e.id, e);
    state.alertQueue.push(e.id);
    state.snoozeUntil = 0;
    showNextAlert();
    notifyBrowser(e);
    speakEvent(e);
  }
  renderPending(); renderAll();
  if (state.editing && state.editing.account === e.account) loadCustomerEvents(e.account);
  if (state.incident && state.incident.event.account === e.account) {
    state.incident.recent.unshift(e);
    renderIncident();
  }
  scheduleDash();
}

function onNote(n) {
  if (state.incident && state.incident.event.id === n.event_id) {
    state.incident.notes.push(n);
    $("#incNotes").innerHTML = state.incident.notes.map(noteItem).join("");
    const dn = $("#incNotes"); dn.scrollTop = dn.scrollHeight;
  }
}

function onDispatch(d) {
  state.dispatches = state.dispatches.filter((x) => x.id !== d.id);
  if (!d.ended_at) state.dispatches.unshift(d);
  // ricarica l'allarme aperto: si aggiornano la scheda della pattuglia e la cronologia
  if (state.incident && state.incident.event.id === d.event_id) openIncident(d.event_id);
  renderHome();
}

async function onNotices(account) {
  scheduleDash();
  if (state.editing && state.editing.id && state.editing.account === account) {
    try { state.editing.notices = (await api(`/api/customers/${state.editing.id}`)).notices; renderCustNotices(); } catch {}
  }
  if (state.incident && state.incident.customer && state.incident.customer.account === account) openIncident(state.incident.event.id);
}

// notifica di sistema (telefono / PC) se la pagina non è in primo piano e non ci sono le push
function notifyBrowser(e) {
  if (!("Notification" in window) || Notification.permission !== "granted" || !document.hidden || state.pushOn) return;
  try { new Notification(`${CAT_LABEL[e.category] || ""}: ${e.description}`, { body: where(e), tag: "ev" + e.id, requireInteraction: true }); } catch {}
}

// una guardia sul posto chiede una macchina di supporto: avviso ben visibile, suono breve e notifica
function onSupport(msg) {
  const d = msg.dispatch || {};
  const text = `${d.patrol || "La guardia"} chiede una macchina di supporto a ${d.site || d.account}` + (msg.note ? `: ${msg.note}` : "");
  toast(text, 15000);
  try {
    sound.ctx = sound.ctx || new AudioContext(); sound.ctx.resume();
    const o = sound.ctx.createOscillator(), g = sound.ctx.createGain();
    o.type = "square"; o.frequency.value = 880; g.gain.value = 0.2;
    o.connect(g).connect(sound.ctx.destination); o.start(); o.stop(sound.ctx.currentTime + 1.2);
  } catch {}
  if ("Notification" in window && Notification.permission === "granted" && document.hidden && !state.pushOn) {
    try { new Notification("Supporto richiesto", { body: text, tag: "sup" + d.id, requireInteraction: true }); } catch {}
  }
}

/* ------------------------------------------------------------------ clienti */
async function loadCustomers() {
  const d = await api("/api/customers");
  state.customers = d.customers;
  state.unregistered = d.unregistered;
  state.zoneTypes = d.zone_types;
  mergeStatus();
  renderCustomers();
  renderCustomerSelects();
}

function mergeStatus() {
  const by = Object.fromEntries(state.accounts.map((a) => [a.account, a]));
  for (const c of state.customers) c.status = by[c.account] || c.status;
  state.unregistered = state.accounts.filter((a) => !a.registered);
}

function statusLine(s) {
  if (!s || !s.last_seen) return "Mai collegata";
  return `${STATE_LABEL[s.state] || s.state} · ${ago(s.last_seen)}`;
}
// stato di inserimento per partizione: elenca anche le partizioni definite ma mai segnalate
function partStatesHtml(s, defined = []) {
  s = s || {};
  const known = Object.fromEntries((s.partitions || []).map((p) => [p.area, p]));
  if (known["0"]) return `<span class="arm ${known["0"].state}">${ARM_LABEL[known["0"].state]}</span> <span class="muted small">(tutto l'impianto · ${ago(known["0"].changed_at)})</span>`;
  const rows = [];
  const names = Object.fromEntries((defined || []).map((p) => [p.number, p.name]));
  const areas = [...new Set([...(defined || []).map((p) => p.number), ...Object.keys(known)])]
    .sort((a, b) => (parseInt(a, 10) || 0) - (parseInt(b, 10) || 0));
  for (const a of areas) {
    const k = known[a];
    const name = names[a] || (k && k.name) || "";
    rows.push(`<span class="pstate ${k ? k.state : "unknown"}" title="${k ? esc(k.detail || "") + " · " + esc(fmtFull(k.changed_at)) : "mai segnalata"}">` +
      `<b>${esc(a)}</b>${name ? " " + esc(name) : ""} · ${k ? ARM_LABEL[k.state] : "?"}</span>`);
  }
  return rows.length ? `<span class="pstates">${rows.join("")}</span>` : `<span class="muted">non noto</span>`;
}
function partCount(s) {
  const parts = ((s && s.partitions) || []).filter((p) => p.area !== "0");
  if (parts.length < 2) return "";
  const on = parts.filter((p) => p.state !== "disarmed").length;
  return ` <span class="muted small">(${on}/${parts.length} partizioni inserite)</span>`;
}
const armHtml = (s) => (s && s.arm_state ? `<span class="arm ${s.arm_state}">${ARM_LABEL[s.arm_state]}</span>` : `<span class="muted">Stato inserimento non noto</span>`);

function renderCustomers() {
  const q = $("#custSearch").value.trim().toLowerCase();
  const f = $("#custFilter").value;
  const noticeBy = {};
  for (const n of state.notices) noticeBy[n.customer_id] = (noticeBy[n.customer_id] || 0) + 1;
  const match = (c) => {
    const s = c.status || {};
    if (q && ![c.name, c.account, c.city, c.address, c.phone].some((v) => (v || "").toLowerCase().includes(q))) return false;
    if (f === "offline") return s.state === "offline";
    if (f === "armed") return s.arm_state === "armed" || s.arm_state === "partial";
    if (f === "disarmed") return s.arm_state === "disarmed";
    if (f === "test") return s.in_test;
    if (f === "alarm") return s.unacked > 0;
    if (f === "notice") return !!noticeBy[c.id];
    return true;
  };
  const list = state.customers.filter(match);
  const ul = $("#custList");
  ul.innerHTML = list.length ? "" : `<li class="empty">${state.customers.length ? "Nessun impianto trovato" : "Nessun impianto registrato"}</li>`;
  for (const c of list) {
    const s = c.status || {};
    const st = s.state || "never";
    const li = document.createElement("li");
    li.className = `acc ${st}${s.unacked ? " alarm" : ""}`;
    li.innerHTML = `
      <div class="acc-top"><span class="acc-ic">${IC.home}</span>
        <div><h3>${esc(c.name)}</h3><p>Account ${esc(c.account)}${c.aes_key ? " · AES" : ""}${c.city ? " · " + esc(c.city) : ""}</p></div>
        ${noticeBy[c.id] ? `<span class="badge warn" title="Avvisi attivi">avviso</span>` : ""}${s.unacked ? `<span class="badge">${s.unacked}</span>` : ""}</div>
      <div>${armHtml(s)}${partCount(s)}${s.in_test ? `<span class="pill test">TEST</span>` : ""}${c.today ? ` <span class="muted small">· oggi ${esc(c.today)}</span>` : ""}</div>
      <div class="acc-foot"><span class="st"><span class="dot${st === "online" ? " ok" : st === "never" ? " never" : ""}"></span>${esc(STATE_LABEL[st] || st)}</span>
        <span>${s.last_seen ? esc(ago(s.last_seen)) : ""}</span></div>`;
    li.addEventListener("click", () => openCustomer(c.id));
    ul.appendChild(li);
  }
  const unreg = state.unregistered;
  $("#unregTitle").classList.toggle("hidden", !unreg.length);
  const ur = $("#unregList");
  ur.innerHTML = "";
  for (const a of unreg) {
    const li = document.createElement("li");
    li.className = `acc unreg ${a.state}`;
    li.innerHTML = `<div class="acc-top"><span class="acc-ic">${IC.warn}</span>
        <div><h3>Account ${esc(a.account)}</h3><p>${esc(a.remote || "")}</p></div>${a.unacked ? `<span class="badge">${a.unacked}</span>` : ""}</div>
      <div class="acc-foot"><span class="st">${esc(statusLine(a))}</span><span>${can("customers.edit") ? "Tocca per registrarlo" : ""}</span></div>`;
    if (can("customers.edit")) li.addEventListener("click", () => openCustomer(null, a.account));
    ur.appendChild(li);
  }
  const off = state.accounts.filter((a) => a.state === "offline").length;
  const b = $("#offlineCount");
  b.textContent = off;
  b.classList.toggle("hidden", off === 0);
  renderSummary();
  renderHome();
}

function renderCustomerSelects() {
  const opts = state.customers.map((c) => `<option value="${esc(c.account)}">${esc(c.name)} (${esc(c.account)})</option>`).join("");
  for (const [sel, first] of [["#logFilter", "Tutti i clienti"], ["#repAccount", "Tutti"]]) {
    const el = $(sel);
    const cur = el.value;
    el.innerHTML = `<option value="">${first}</option>` + opts;
    el.value = cur;
  }
}

function cell(label, html) { return `<td data-l="${esc(label)}">${html}</td>`; }
function zoneRow(z = {}) {
  const tr = document.createElement("tr");
  const types = state.zoneTypes.map((t) => `<option value="${esc(t)}"${t === (z.type || "") ? " selected" : ""}>${t ? esc(t) : "— tipo —"}</option>`).join("");
  tr.innerHTML =
    cell("N.", `<input class="input mono" data-f="number" value="${esc(z.number)}" maxlength="4" inputmode="numeric">`) +
    cell("Nome", `<input class="input" data-f="name" value="${esc(z.name)}" maxlength="80" placeholder="es. Ingresso">`) +
    cell("Tipo", `<select class="input" data-f="type">${types}</select>`) +
    cell("Partizione", `<input class="input" data-f="area" value="${esc(z.area)}" maxlength="4" inputmode="numeric" list="partList" placeholder="—">`) +
    cell("Note", `<input class="input" data-f="notes" value="${esc(z.notes)}" maxlength="200">`) +
    `<td><button type="button" class="rm admin-only" title="Togli">✕</button></td>`;
  tr.querySelector(".rm").addEventListener("click", () => tr.remove());
  return tr;
}
function partRow(p = {}) {
  const tr = document.createElement("tr");
  tr.innerHTML =
    cell("N.", `<input class="input mono" data-f="number" value="${esc(p.number)}" maxlength="4" inputmode="numeric">`) +
    cell("Nome", `<input class="input" data-f="name" value="${esc(p.name)}" maxlength="80" placeholder="es. Piano terra, Garage">`) +
    cell("Note", `<input class="input" data-f="notes" value="${esc(p.notes)}" maxlength="200">`) +
    `<td><button type="button" class="rm admin-only" title="Togli">✕</button></td>`;
  tr.querySelector(".rm").addEventListener("click", () => { tr.remove(); refreshPartList(); });
  tr.addEventListener("input", refreshPartList);
  return tr;
}
// suggerimenti per la colonna "Partizione" delle zone
function refreshPartList() {
  $("#partList").innerHTML = rowsData($("#partRows")).filter((p) => p.number)
    .map((p) => `<option value="${esc(p.number)}">${esc(p.name)}</option>`).join("");
}
function puRow(u = {}) {
  const tr = document.createElement("tr");
  tr.innerHTML =
    cell("N.", `<input class="input mono" data-f="number" value="${esc(u.number)}" maxlength="4" inputmode="numeric">`) +
    cell("Nome", `<input class="input" data-f="name" value="${esc(u.name)}" maxlength="80">`) +
    `<td><button type="button" class="rm admin-only" title="Togli">✕</button></td>`;
  tr.querySelector(".rm").addEventListener("click", () => tr.remove());
  return tr;
}
function ctRow(p = {}) {
  const tr = document.createElement("tr");
  tr.innerHTML =
    cell("Nome", `<input class="input" data-f="name" value="${esc(p.name)}" maxlength="80">`) +
    cell("Ruolo", `<input class="input" data-f="role" value="${esc(p.role)}" maxlength="60" placeholder="titolare, vicino, custode…">`) +
    cell("Telefono", `<input class="input" data-f="phone" value="${esc(p.phone)}" maxlength="40" inputmode="tel">`) +
    cell("Altro tel.", `<input class="input" data-f="phone2" value="${esc(p.phone2)}" maxlength="40" inputmode="tel">`) +
    cell("Note", `<input class="input" data-f="notes" value="${esc(p.notes)}" maxlength="200" placeholder="orari, ha le chiavi…">`) +
    `<td><button type="button" class="rm admin-only" title="Togli">✕</button></td>`;
  tr.querySelector(".rm").addEventListener("click", () => tr.remove());
  return tr;
}
const rowsData = (tbody, key = "number") => [...tbody.querySelectorAll("tr")].map((tr) =>
  Object.fromEntries([...tr.querySelectorAll("[data-f]")].map((i) => [i.dataset.f, i.value.trim()])))
  .filter((r) => r[key] || r.name || r.phone);
const nextNumber = (tbody) => Math.max(0, ...rowsData(tbody).map((r) => parseInt(r.number, 10) || 0)) + 1;
const CUST_FIELDS = ["name", "account", "address", "city", "phone", "email", "keyword", "notes", "procedure", "aes_key",
  "supervision_timeout", "schedule_grace", "closed_days", "cameras", "lat", "lon", "key_code", "report_emails",
  "report_phones", "report_whatsapp"];

// orari di apertura: una riga per giorno, giorno vuoto = chiuso
function renderSchedule(raw) {
  let s = {};
  try { s = raw ? JSON.parse(raw) : {}; } catch { s = {}; }
  $("#schedRows").innerHTML = state.days.map((name, i) => {
    const v = s[String(i + 1)];
    return `<tr data-day="${i + 1}"><td>${esc(name)}</td>
      <td><input class="input" type="time" data-p="0" value="${v ? esc(v[0]) : ""}" aria-label="Apertura ${esc(name)}"></td>
      <td><input class="input" type="time" data-p="1" value="${v ? esc(v[1]) : ""}" aria-label="Chiusura ${esc(name)}"></td>
      <td><button type="button" class="rm admin-only" title="Chiuso tutto il giorno" data-clear>✕</button></td></tr>`;
  }).join("");
}
function scheduleData() {
  const out = {};
  for (const tr of $("#schedRows").querySelectorAll("tr")) {
    const [o, c] = [...tr.querySelectorAll('input[type="time"]')].map((i) => i.value.slice(0, 5));
    if (!o && !c) { out[tr.dataset.day] = null; continue; }
    if (!o || !c) throw new Error(`${tr.cells[0].textContent}: manca l'orario di ${o ? "chiusura" : "apertura"}`);
    out[tr.dataset.day] = [o, c];
  }
  return out;
}

async function openCustomer(id, account = "") {
  let c = { account, name: "", zones: [], users: [], partitions: [], contact_list: [], supervision_timeout: 0,
    schedule: "", schedule_grace: 30, check_open: 0, closed_days: "", cameras: "", notices: [] };
  if (id) {
    try { c = await api(`/api/customers/${id}`); } catch (err) { toast(err.message); return; }
  }
  state.editing = c;
  const f = $("#custForm");
  state.geoFound = null;
  for (const k of CUST_FIELDS) f.elements[k].value = c[k] ?? "";
  f.elements.check_open.checked = !!c.check_open;
  f.elements.report_auto.checked = !!c.report_auto;
  renderPosInfo(c);
  $("#custTitle").textContent = id ? c.name : "Nuovo impianto";
  $("#custErr").textContent = "";
  renderCustLive();
  renderCustNotices();
  renderSchedule(c.schedule);
  $("#zoneRows").replaceChildren(...c.zones.map(zoneRow));
  $("#puRows").replaceChildren(...c.users.map(puRow));
  $("#partRows").replaceChildren(...(c.partitions || []).map(partRow));
  refreshPartList();
  $("#ctRows").replaceChildren(...(c.contact_list || []).map(ctRow));
  if (!c.zones.length && can("customers.edit")) $("#zoneRows").appendChild(zoneRow({ number: "1" }));
  if (!(c.contact_list || []).length && can("customers.edit")) $("#ctRows").appendChild(ctRow());
  // gli operatori vedono la scheda in sola lettura (ma possono mettere avvisi)
  f.querySelectorAll("input, textarea, select").forEach((el) => { if (!el.classList.contains("keep")) el.disabled = !can("customers.edit"); });
  f.querySelectorAll(".admin-only").forEach((el) => el.classList.toggle("hidden", !can("customers.edit")));
  f.querySelectorAll(".keep").forEach((el) => { el.disabled = !can("customers.notes"); });
  $("#custSave").classList.toggle("hidden", !can("customers.edit"));
  $("#custDelete").classList.toggle("hidden", !id || !can("customers.delete"));
  $("#custEventsBox").classList.toggle("hidden", !c.account);
  if (c.account) loadCustomerEvents(c.account);
  loadSmtpBox(c);
  $("#custEditor").classList.remove("hidden");
  $("#custEditor").scrollTop = 0;
}

/* accesso SMTP del cliente: dati da scrivere nella telecamera / NVR */
async function loadSmtpBox(c) {
  const box = $("#smtpBox");
  box.classList.toggle("hidden", !c.id);
  if (!c.id) return;
  let d;
  try { d = await api(`/api/customers/${c.id}/smtp`); } catch { box.classList.add("hidden"); return; }
  if (!state.editing || state.editing.id !== c.id) return;
  renderSmtpBox(c, d, "");
}
function renderSmtpBox(c, d, password) {
  const s = d.server || {};
  const login = d.login;
  const ports = [...(s.ports || []).map((p) => `${p}${s.tls ? " (STARTTLS facoltativo)" : ""}`),
    ...(s.tls_ports || []).map((p) => `${p} (SSL/TLS)`)].join(" · ");
  const row = (k, v, copy) => `<dt>${k}</dt><dd><span class="mono">${esc(v)}</span>${copy ? ` <button type="button" class="btn tiny ghost" data-copy="${esc(v)}">Copia</button>` : ""}</dd>`;
  let html = s.enabled ? "" : `<p class="notice-inline">${IC.warn} Il ricevitore email non è attivo sul server: va acceso nella configurazione.</p>`;
  html += `<dl class="smtp-dl">
    ${row("Server SMTP", s.hostname || "—", true)}
    ${row("Porta", ports || "—", false)}
    ${row("Utente", d.username, true)}
    ${password ? row("Password", password, true) : `<dt>Password</dt><dd>${login ? "impostata" : "<b>non ancora creata</b>"}</dd>`}
    <dt>Mittente / destinatario</dt><dd class="muted small">qualsiasi indirizzo (es. ${esc(d.username)}@${esc(s.hostname || "server")})</dd>
    <dt>Ultima email</dt><dd>${login && login.last_used ? `${esc(fmtFull(login.last_used))} da ${esc(login.last_remote || "")}` : "nessuna"}</dd>
  </dl>`;
  if (password) html += `<p class="notice-inline ok">${IC.check} Copia ora la password: per sicurezza non verrà più mostrata.</p>`;
  if (can("customers.secrets")) {
    html += `<div class="form-actions left">
      <button type="button" class="btn small ${login ? "ghost" : "primary"}" id="smtpNew">${login ? "Genera nuova password" : "Crea password"}</button>
      ${login ? `<button type="button" class="btn small danger" id="smtpOff">Disattiva</button>` : ""}</div>`;
  }
  const box = $("#smtpInfo");
  box.innerHTML = html;
  box.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); toast("Copiato"); } catch { toast("Copia non riuscita: selezionalo a mano"); }
  }));
  const nb = $("#smtpNew");
  if (nb) nb.addEventListener("click", async () => {
    if (login && !confirm("La password attuale smetterà di funzionare: andrà aggiornata nei dispositivi. Continuare?")) return;
    try { const r = await api(`/api/customers/${c.id}/smtp`, { method: "POST" }); renderSmtpBox(c, r, r.password); }
    catch (err) { toast(err.message); }
  });
  const ob = $("#smtpOff");
  if (ob) ob.addEventListener("click", async () => {
    if (!confirm("I dispositivi di questo impianto non potranno più inviare email alla centrale. Disattivare?")) return;
    try { const r = await api(`/api/customers/${c.id}/smtp`, { method: "DELETE" }); renderSmtpBox(c, r, ""); }
    catch (err) { toast(err.message); }
  });
}

function renderCustLive() {
  const c = state.editing;
  const box = $("#custLive");
  if (!c || !c.account) { box.innerHTML = ""; return; }
  const s = state.accounts.find((a) => a.account === c.account);
  let html = `<span class="chip">Centrale: <b>${esc(statusLine(s))}</b>${s && s.remote ? ` · ${esc(s.remote)}` : ""}</span>`;
  if (c.id) {
    html += `<span class="chip">${partStatesHtml(s, c.partitions)}${s && s.arm_changed_at ? ` <span class="muted small">ultimo cambio ${ago(s.arm_changed_at)}${s.arm_detail ? " · " + esc(s.arm_detail) : ""}</span>` : ""}</span>`;
    if (c.today) html += `<span class="chip">Oggi: <b>${esc(c.today)}</b></span>`;
    if (s && s.in_test) html += `<span class="chip"><span class="pill test">IN TEST</span> fino alle ${esc(fmtFull(s.test_until))}</span>`;
    if (can("customers.notes")) {
      html += s && s.in_test
        ? `<button type="button" class="btn small ok" data-test="0">Fine test</button>`
        : `<span class="muted small">Mettere in test:</span>` + [1, 4, 24].map((h) => `<button type="button" class="btn small" data-test="${h}">${h} h</button>`).join("");
    }
  }
  box.innerHTML = html;
  box.querySelectorAll("[data-test]").forEach((b) => b.addEventListener("click", () => setTest(Number(b.dataset.test))));
}

function renderCustNotices() {
  const c = state.editing;
  $("#custNoticesBox").classList.toggle("hidden", !c || !c.id);
  if (!c || !c.id) return;
  const list = c.notices || [];
  $("#custNotices").innerHTML = list.length ? list.map((n) => `
    <li><div>${esc(n.text)}<small>${esc(untilLabel(n.until))} · ${esc(n.created_by)}</small></div>
      ${can("customers.notes") ? `<button type="button" class="rm" data-nid="${n.id}" title="Togli l'avviso">✕</button>` : ""}</li>`).join("")
    : `<li class="none">Nessun avviso attivo</li>`;
}
async function addNotice() {
  const c = state.editing;
  const text = $("#noticeText").value.trim();
  if (!c || !c.id) return;
  if (!text) { toast("Scrivi l'avviso"); $("#noticeText").focus(); return; }
  try {
    await api(`/api/customers/${c.id}/notices`, { method: "POST", body: { text, hours: Number($("#noticeHours").value) } });
    $("#noticeText").value = "";
    toast("Avviso aggiunto");
  } catch (err) { toast(err.message); }
}

async function setTest(hours) {
  try {
    await api(`/api/customers/${state.editing.id}/test`, { method: "POST", body: { hours } });
    toast(hours ? `Impianto in test per ${hours} ore: gli allarmi non suonano` : "Test terminato");
  } catch (err) { toast(err.message); }
}

async function loadCustomerEvents(account) {
  try {
    const ev = await api(`/api/events?limit=30&account=${encodeURIComponent(account)}`);
    $("#custEvents").replaceChildren(...ev.map(evItem));
    if (!ev.length) $("#custEvents").innerHTML = `<li class="empty">Nessun evento ricevuto</li>`;
  } catch { /* ignora */ }
}

function closeCustomer() {
  state.editing = null;
  $("#custEditor").classList.add("hidden");
}

async function saveCustomer(ev) {
  ev.preventDefault();
  if (!can("customers.edit")) return;
  const f = $("#custForm");
  const data = Object.fromEntries(CUST_FIELDS.map((k) => [k, f.elements[k].value.trim()]));
  data.supervision_timeout = parseInt(data.supervision_timeout || "0", 10) || 0;
  data.schedule_grace = data.schedule_grace === "" ? 30 : parseInt(data.schedule_grace, 10);
  data.report_auto = f.elements.report_auto.checked;
  const gf = state.geoFound;
  if (gf && gf.lat === data.lat && gf.lon === data.lon) data.pos_auto = gf.label;
  data.check_open = f.elements.check_open.checked;
  try { data.schedule = scheduleData(); } catch (err) {
    $("#custErr").textContent = err.message;
    $("#custEditor").scrollTop = 0;
    return;
  }
  data.zones = rowsData($("#zoneRows"));
  data.users = rowsData($("#puRows"));
  data.partitions = rowsData($("#partRows"));
  data.contact_list = rowsData($("#ctRows"), "name");
  const btn = $("#custSave");
  btn.disabled = true;
  try {
    const saved = state.editing.id
      ? await api(`/api/customers/${state.editing.id}`, { method: "PUT", body: data })
      : await api(`/api/customers`, { method: "POST", body: data });
    toast(`Impianto ${saved.name} salvato`);
    await loadCustomers();
    openCustomer(saved.id);
  } catch (err) {
    $("#custErr").textContent = err.message;
    $("#custEditor").scrollTop = 0;
  } finally {
    btn.disabled = false;
  }
}

async function deleteCustomer() {
  const c = state.editing;
  if (!c || !c.id) return;
  if (!confirm(`Eliminare il cliente "${c.name}" con zone, rubrica e utenti?\nGli eventi già ricevuti restano nel registro.`)) return;
  try {
    await api(`/api/customers/${c.id}`, { method: "DELETE" });
    toast("Cliente eliminato");
    closeCustomer();
    loadCustomers();
  } catch (err) { $("#custErr").textContent = err.message; }
}

/* ------------------------------------------------------------------ report */
function repParams() {
  const f = $("#repForm");
  const p = new URLSearchParams();
  for (const k of ["from", "to", "account", "category", "outcome", "q"]) if (f.elements[k].value) p.set(k, f.elements[k].value);
  return p.toString();
}
async function runReport(ev) {
  if (ev) ev.preventDefault();
  let d;
  try { d = await api(`/api/report?${repParams()}`); } catch (err) { toast(err.message); return; }
  const s = d.stats;
  const att = [...ATTENTION].reduce((n, k) => n + (s.by_category[k] || 0), 0);
  const tiles = [["Eventi", s.total, ""], ["Allarmi e guasti", att, "alarm"]];
  if (s.avg_take_seconds != null) tiles.push(["Presa in carico media", fmtDur(s.avg_take_seconds), "arm"]);
  tiles.push(["Interventi pattuglia", s.dispatches || 0, "disarm"]);
  if (s.avg_arrival_seconds != null) tiles.push(["Arrivo medio pattuglia", fmtDur(s.avg_arrival_seconds), "disarm"]);
  for (const [k, n] of Object.entries(s.by_outcome)) tiles.push([state.outcomes[k] || k, n, "restore"]);
  for (const [k, n] of Object.entries(s.by_category)) if (ATTENTION.has(k)) tiles.push([CAT_LABEL[k] || k, n, k]);
  $("#repStats").innerHTML = tiles.map(([l, n, c]) => `<div class="tile${c ? " c-" + c : ""}"><b>${esc(n)}</b><span>${esc(l)}</span></div>`).join("");

  const sites = s.by_site || [];
  const max = Math.max(1, ...sites.map((x) => x.alarms));
  $("#repSites").innerHTML = sites.length
    ? `<tr><th>Impianto</th><th class="n">Allarmi</th><th class="n">Falsi</th><th class="n">Reali</th><th class="n">Aperti</th></tr>` +
      sites.map((x) => `<tr><td>${esc(x.site)} <span class="muted small">${esc(x.account)}</span><span class="mbar" data-w="${Math.round((100 * x.alarms) / max)}"></span></td>
        <td class="n">${x.alarms}</td><td class="n">${x.false}</td><td class="n">${x.real}</td><td class="n">${x.open}</td></tr>`).join("")
    : `<tr><td class="muted">Nessun allarme nel periodo</td></tr>`;
  $("#repSites").querySelectorAll(".mbar").forEach((b) => b.style.setProperty("width", b.dataset.w + "%"));
  const ops = s.by_operator || [];
  $("#repOps").innerHTML = ops.length
    ? `<tr><th>Operatore</th><th class="n">Gestiti</th><th class="n">Presa in carico</th></tr>` +
      ops.map((o) => `<tr><td>${esc(o.user || "?")}</td><td class="n">${o.handled}</td><td class="n">${esc(fmtDur(o.avg_take_seconds))}</td></tr>`).join("")
    : `<tr><td class="muted">Nessun allarme gestito nel periodo</td></tr>`;

  $("#repList").replaceChildren(...d.events.map(evItem));
  if (!d.events.length) $("#repList").innerHTML = `<li class="empty">Nessun evento nel periodo</li>`;
  else if (s.total > d.events.length) $("#repList").insertAdjacentHTML("beforeend", `<li class="empty">Mostrati ${d.events.length} su ${s.total}: esporta il CSV per averli tutti</li>`);
}
function fmtDur(s) {
  s = Math.round(s || 0);
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60} s`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}
function initReport() {
  const f = $("#repForm");
  const to = new Date(), from = new Date(Date.now() - 6 * 86400000);
  f.elements.from.value = isoDay(from);
  f.elements.to.value = isoDay(to);
  $("#repCategory").innerHTML = `<option value="">Tutti</option><option value="attention">Solo allarmi e guasti</option>` +
    Object.entries(CAT_LABEL).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  $("#repOutcome").innerHTML = `<option value="">Tutti</option>` +
    Object.entries(state.outcomes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
}
function reportForDay(iso) {
  const f = $("#repForm");
  f.elements.from.value = iso;
  f.elements.to.value = iso;
  showView("report");
  runReport();
}

/* ------------------------------------------------------------------ amministrazione */
const dlg = (id, open) => $(id).classList.toggle("hidden", !open);
const listOr = (rows, empty) => rows.length ? rows.join("") : `<li class="empty">${esc(empty)}</li>`;
const portsTxt = (l) => (l || []).join(", ");
const bytes = (n) => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} kB`;
const localInput = (iso) => {        // ISO -> valore per <input type="datetime-local">
  if (!iso) return "";
  const d = new Date(iso);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const fromLocalInput = (v) => (v ? new Date(v).toISOString() : "");
async function copyText(txt, what = "Copiato") {
  try { await navigator.clipboard.writeText(txt); toast(what); } catch { toast("Seleziona il testo e copialo a mano"); }
}

/* ---- utenti e gruppi */
async function loadUsers() {
  if (!can("users")) return;
  const d = await api("/api/users");
  state.users = d.users;
  state.groups = d.groups;
  $("#userList").innerHTML = listOr(state.users.map((u) => {
    const { t, d: dd } = fmtTime(u.last_login);
    const warn = u.needs_2fa ? `<span class="pill late">senza doppia verifica</span>` : u.totp_enabled ? `<span class="pill closed">2FA</span>` : "";
    return `<li class="ev ${u.enabled ? "c-arm" : "c-test acked"}" data-uid="${u.id}">
      <div class="main">${esc(u.username)}${u.full_name ? ` <span class="muted">· ${esc(u.full_name)}</span>` : ""} ${warn}</div>
      <div class="sub">${esc(u.group_name || "senza gruppo")}${u.enabled ? "" : " · disattivato"}</div>
      <div class="when">${u.last_login ? `ultimo accesso<strong>${dd} ${t.slice(0, 5)}</strong>` : "mai entrato"}</div></li>`;
  }), "Nessun utente");
  $("#userList").querySelectorAll("[data-uid]").forEach((li) => li.addEventListener("click", () =>
    openUser(state.users.find((u) => u.id === Number(li.dataset.uid)))));
  $("#groupList").innerHTML = listOr(state.groups.map((g) => `<li class="ev c-info" data-gid="${g.id}">
      <div class="main">${esc(g.name)} ${g.require_2fa ? `<span class="pill closed">2FA obbligatoria</span>` : ""}</div>
      <div class="sub">${esc(g.description || "")} · ${g.perms.length} permessi · ${g.accounts.length ? g.accounts.length + " impianti" : "tutti gli impianti"}</div>
      <div class="when"><strong>${g.users}</strong>utenti</div></li>`), "Nessun gruppo");
  $("#groupList").querySelectorAll("[data-gid]").forEach((li) => li.addEventListener("click", () =>
    openGroup(state.groups.find((g) => g.id === Number(li.dataset.gid)))));
  $("#auditUser").innerHTML = `<option value="">Tutti gli utenti</option>` +
    state.users.map((u) => `<option>${esc(u.username)}</option>`).join("") + `<option>monitor</option><option>sistema</option>`;
}

function openUser(u) {
  state.editingUser = u || null;
  const f = $("#userForm");
  f.reset();
  f.elements.group_id.innerHTML = (state.groups || []).map((g) => `<option value="${g.id}">${esc(g.name)}</option>`).join("");
  f.elements.username.value = u ? u.username : "";
  f.elements.username.disabled = !!u;
  f.elements.full_name.value = u ? u.full_name || "" : "";
  f.elements.mfa_email.value = u ? u.mfa_email || "" : "";
  f.elements.mfa_phone.value = u ? u.mfa_phone || "" : "";
  const op = (state.groups || []).find((g) => g.key === "operator");
  f.elements.group_id.value = u ? u.group_id : (op ? op.id : "");
  f.elements.enabled.checked = u ? !!u.enabled : true;
  f.elements.password.required = !u;
  f.elements.password.minLength = state.pwMin || 12;
  $("#pwHint").textContent = u ? "(vuota = non cambiarla)" : `(almeno ${state.pwMin || 12} caratteri)`;
  $("#userTitle").textContent = u ? `Utente ${u.username}` : "Nuovo utente";
  $("#userDelete").classList.toggle("hidden", !u || u.id === state.me.id);
  $("#user2faReset").classList.toggle("hidden", !u || !u.totp_enabled);
  $("#user2fa").textContent = !u ? "" : u.totp_enabled ? "Doppia verifica attiva." :
    u.needs_2fa ? "Doppia verifica richiesta: la configura al prossimo accesso." : "Doppia verifica non attiva.";
  $("#userErr").textContent = "";
  dlg("#userEditor", true);
}

async function saveUser(ev) {
  ev.preventDefault();
  const f = $("#userForm");
  const data = { full_name: f.elements.full_name.value.trim(), group_id: Number(f.elements.group_id.value), enabled: f.elements.enabled.checked,
    mfa_email: f.elements.mfa_email.value.trim(), mfa_phone: f.elements.mfa_phone.value.trim() };
  if (f.elements.password.value) data.password = f.elements.password.value;
  try {
    if (state.editingUser) await api(`/api/users/${state.editingUser.id}`, { method: "PUT", body: data });
    else await api(`/api/users`, { method: "POST", body: { ...data, username: f.elements.username.value.trim() } });
    dlg("#userEditor", false);
    toast("Utente salvato");
    loadUsers();
  } catch (err) { $("#userErr").textContent = err.message; }
}

async function deleteUser() {
  const u = state.editingUser;
  if (!u || !confirm(`Eliminare l'utente ${u.username}?`)) return;
  try {
    await api(`/api/users/${u.id}`, { method: "DELETE" });
    dlg("#userEditor", false);
    toast("Utente eliminato");
    loadUsers();
  } catch (err) { $("#userErr").textContent = err.message; }
}

async function reset2fa() {
  const u = state.editingUser;
  if (!u || !confirm(`Togliere la doppia verifica a ${u.username}? Al prossimo accesso dovrà configurarla di nuovo.`)) return;
  try { await api(`/api/users/${u.id}/2fa/reset`, { method: "POST" }); dlg("#userEditor", false); toast("Doppia verifica azzerata"); loadUsers(); }
  catch (err) { $("#userErr").textContent = err.message; }
}

function openGroup(g) {
  state.editingGroup = g || null;
  const f = $("#groupForm");
  f.reset();
  f.elements.name.value = g ? g.name : "";
  f.elements.description.value = g ? g.description || "" : "";
  f.elements.require_2fa.checked = g ? g.require_2fa : false;
  const isAdm = g && g.key === "admin";
  const perms = new Set(g ? g.perms : ["events.view", "synoptic", "customers.view"]);
  const bySec = {};
  for (const p of state.permissions || []) (bySec[p.section] = bySec[p.section] || []).push(p);
  $("#groupPerms").innerHTML = Object.entries(bySec).map(([sec, list]) => `<fieldset><legend>${esc(sec)}</legend>` +
    list.map((p) => `<label class="check"><input type="checkbox" data-perm-key="${p.key}"${perms.has(p.key) ? " checked" : ""}${isAdm ? " disabled" : ""}> ${esc(p.label)}</label>`).join("") +
    `</fieldset>`).join("");
  const accs = new Set(g ? g.accounts : []);
  $("#groupAll").checked = !accs.size;
  $("#groupAll").disabled = isAdm;
  const known = [...new Set([...(state.customers || []).map((c) => c.account), ...accs])].sort();
  const names = Object.fromEntries((state.customers || []).map((c) => [c.account, c.name]));
  $("#groupAccounts").innerHTML = known.map((a) => `<label class="check"><input type="checkbox" data-acc="${esc(a)}"${accs.has(a) ? " checked" : ""}> <b>${esc(a)}</b> ${esc(names[a] || "")}</label>`).join("")
    || `<p class="muted small">Nessun impianto registrato</p>`;
  $("#groupAccounts").classList.toggle("hidden", !accs.size);
  $("#groupTitle").textContent = g ? `Gruppo ${g.name}` : "Nuovo gruppo";
  $("#groupDelete").classList.toggle("hidden", !g || isAdm);
  $("#groupErr").textContent = isAdm ? "Gli amministratori hanno sempre tutti i permessi e vedono tutti gli impianti." : "";
  dlg("#groupEditor", true);
}

async function saveGroup(ev) {
  ev.preventDefault();
  const f = $("#groupForm");
  const body = {
    name: f.elements.name.value.trim(), description: f.elements.description.value.trim(), require_2fa: f.elements.require_2fa.checked,
    perms: [...f.querySelectorAll("[data-perm-key]:checked")].map((x) => x.dataset.permKey),
    accounts: $("#groupAll").checked ? [] : [...f.querySelectorAll("[data-acc]:checked")].map((x) => x.dataset.acc),
  };
  if (!$("#groupAll").checked && !body.accounts.length) { $("#groupErr").textContent = "Scegli almeno un impianto o «Tutti gli impianti»"; return; }
  try {
    const g = state.editingGroup;
    await api(g ? `/api/groups/${g.id}` : "/api/groups", { method: g ? "PUT" : "POST", body });
    dlg("#groupEditor", false);
    toast("Gruppo salvato");
    loadUsers();
  } catch (err) { $("#groupErr").textContent = err.message; }
}

async function deleteGroup() {
  const g = state.editingGroup;
  if (!g || !confirm(`Eliminare il gruppo ${g.name}?`)) return;
  try { await api(`/api/groups/${g.id}`, { method: "DELETE" }); dlg("#groupEditor", false); toast("Gruppo eliminato"); loadUsers(); }
  catch (err) { $("#groupErr").textContent = err.message; }
}

/* ---- impostazioni */
function setPatrols(list) {
  state.patrols = list || [];
  $("#patrolList").innerHTML = state.patrols.map((p) => `<option value="${esc(p)}"></option>`).join("");
}
function fillForm(f, s) {
  for (const [k, v] of Object.entries(s)) {
    const el = f.elements[k];
    if (!el || el instanceof RadioNodeList) continue;
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
  }
}
async function loadSettings() {
  const s = await api("/api/settings");
  state.settings = s;
  fillForm($("#sub-notify"), s);
  fillForm($("#sec-policy"), s);
  $("#notifyCats").innerHTML = Object.entries(CAT_LABEL).map(([k, v]) =>
    `<label class="check"><input type="checkbox" data-cat="${k}"${(s.notify_categories || []).includes(k) ? " checked" : ""}> ${esc(v)}</label>`).join("");
  $("#autoCats").innerHTML = "<span class=\"muted small\">Per quali allarmi:</span>" + ["alarm", "panic", "fire", "tamper", "schedule"]
    .map((k) => `<label class="check"><input type="checkbox" data-acat="${k}"${(s.auto_dispatch_categories || []).includes(k) ? " checked" : ""}> ${esc(CAT_LABEL[k] || k)}</label>`).join("");
  setPatrols(String(s.patrols || "").split("\n").map((p) => p.trim()).filter(Boolean));
}
/* ---- servizio di mappe */
const NOMINATIM = "https://nominatim.openstreetmap.org/search";
async function loadMaps() {
  const [s, c] = await Promise.all([api("/api/settings"), api("/api/settings/maps")]);
  state.settings = s;
  state.mapCat = c;
  const f = $("#sub-maps");
  $("#mapProvider").innerHTML = c.providers.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  fillForm(f, s);
  f.elements.map_provider.value = c.current;
  if (c.current !== "custom") f.elements.map_tiles.value = "";
  $("#geoMode").value = !s.geocoder_url ? "off" : s.geocoder_url === NOMINATIM ? "osm" : "custom";
  $("#mapErr").textContent = "";
  showMapFields();
}
function showMapFields() {
  const f = $("#sub-maps"), list = state.mapCat.providers;
  const p = list.find((x) => x.id === f.elements.map_provider.value) || list[0];
  const cur = list.find((x) => x.id === state.mapCat.current) || {};
  f.querySelectorAll(".map-key").forEach((el) => el.classList.toggle("hidden", !p.key));
  f.querySelectorAll(".map-custom").forEach((el) => el.classList.toggle("hidden", p.id !== "custom"));
  f.querySelector(".geo-custom").classList.toggle("hidden", $("#geoMode").value !== "custom");
  // la chiave salvata vale solo per il suo fornitore
  if (p.family !== cur.family && f.elements.map_key.value === state.settings.map_key) f.elements.map_key.value = "";
  if (p.family === cur.family && !f.elements.map_key.value) f.elements.map_key.value = state.settings.map_key || "";
  $("#mapHelp").innerHTML = p.key
    ? `Serve una chiave: la crei <a href="${esc(p.signup)}" target="_blank" rel="noopener noreferrer">sul sito del fornitore</a>, dove trovi anche prezzi e condizioni. Limitala al dominio di questa centrale: la chiave arriva al browser di chi apre la mappa.`
    : esc(p.help || "Indirizzo https con {z}, {x} e {y} e immagini da 256 pixel. Scrivi l'attribuzione che chiede il servizio.");
  $("#mapTestMsg").textContent = "";
}
function mapValues() {
  const data = formValues($("#sub-maps"));
  if (data.map_provider !== "custom") { delete data.map_tiles; delete data.map_attribution; delete data.map_invert; }
  const mode = $("#geoMode").value;
  if (mode !== "custom") data.geocoder_url = mode === "osm" ? NOMINATIM : "";
  return data;
}
async function testMap() {
  const msg = $("#mapTestMsg"), btn = $("#mapTest");
  btn.disabled = true; msg.className = "small muted"; msg.textContent = "Prova in corso…";
  try {
    await api("/api/settings/maps/test", { method: "POST", body: mapValues() });
    msg.className = "small ok"; msg.textContent = "Funziona. Salva per usarlo.";
  } catch (err) { msg.className = "small ko"; msg.textContent = err.message; }
  btn.disabled = false;
}
async function saveMaps(ev) {
  ev.preventDefault();
  const data = mapValues();
  if ($("#geoMode").value === "custom" && !data.geocoder_url) { $("#mapErr").textContent = "Scrivi l'indirizzo del servizio di posizione, oppure scegli «Spento»"; return; }
  try {
    const before = JSON.stringify(state.mapCat.map);
    await api("/api/settings", { method: "PUT", body: data });
    const now = await api("/api/settings/maps");
    toast("Mappe salvate");
    // il permesso di caricare immagini dal servizio nuovo arriva con la pagina: si ricarica
    if (JSON.stringify(now.map) !== before) { localStorage.removeItem("mapStyle"); setTimeout(() => location.reload(), 700); } else loadMaps();
  } catch (err) { $("#mapErr").textContent = err.message; }
}

/* ---- versione installata e aggiornamenti */
const fmtDay = (d) => /^\d{4}-\d{2}-\d{2}/.test(d || "") ? new Date(d.slice(0, 10) + "T12:00:00").toLocaleDateString("it-IT", { day: "numeric", month: "long", year: "numeric" }) : "";
async function loadVersion() { renderVersion(await api("/api/version")); }
function renderVersion(v) {
  const u = v.update || {}, l = u.latest;
  $("#verDot").classList.toggle("hidden", u.status !== "update");
  const mine = v.news.find((n) => n.version === v.version) || {};
  $("#verTiles").innerHTML = [
    [v.version, `Installata${mine.date ? " · " + fmtDay(mine.date) : ""}`, "arm"],
    [l ? l.version : "—", l ? `Ultima pubblicata${l.date ? " · " + fmtDay(l.date) : ""}` : "Ultima pubblicata", u.status === "update" ? "schedule" : ""],
    [v.started ? minsSince(v.started) : "—", "In funzione da", ""],
  ].map(([n, t, c]) => `<div class="tile${c ? " c-" + c : ""}"><b>${esc(n)}</b><span>${esc(t)}</span></div>`).join("");
  const line = { update: ["", `È disponibile Vegl-IO ${l && l.version}`],
    current: ["ok", "Hai l'ultima versione"],
    ahead: ["ok", "La tua versione è più recente dell'ultima pubblicata: non c'è niente da aggiornare"],
    unknown: ["", ""] }[u.status] || ["", ""];
  $("#verState").innerHTML = (line[1] ? `<div class="notice-inline ${line[0]}">${line[0] ? "" : IC.warn}${esc(line[1])}</div>` : "")
    + (u.error ? `<p class="error small">Ultimo controllo non riuscito: ${esc(u.error)}</p>` : "")
    + `<p class="muted small">${u.checked_at ? "Controllato " + esc(ago(u.checked_at)) : "Non ancora controllato da quando la centrale è partita"}</p>`;
  $("#verAuto").checked = v.auto;
  for (const id of ["#verAutoBox", "#verCheck", "#verNote"]) $(id).classList.toggle("hidden", !v.can_check);
  $("#verNew").innerHTML = u.status === "update" ? `<fieldset><legend>Vegl-IO ${esc(l.version)}</legend>
      ${l.notes ? `<div class="ver-notes">${esc(l.notes)}</div>` : ""}
      <p><a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer">Note complete su GitHub</a></p>
      <p><b>Come si aggiorna:</b> fai un backup da Gestione › Backup, poi rilancia sul server lo stesso comando usato per installare Vegl-IO. Configurazione e dati restano.</p></fieldset>` : "";
  const old = v.nodes.filter((n) => !n.same);
  $("#verNodes").innerHTML = v.nodes.length ? `<h3 class="section-title">Ricevitori</h3>
    ${old.length ? `<div class="notice-inline">${IC.warn}Non hanno la stessa versione della centrale: ${esc(old.map((n) => n.name).join(", "))}. Aggiornali.</div>` : ""}
    <ul class="list compact">${v.nodes.map((n) => `<li class="ev ${n.same ? "c-restore" : "c-fault"}"><div class="main">${esc(n.name)}</div><div class="sub">Versione ${esc(n.version)}${n.local ? " · su questo server" : ""}</div></li>`).join("")}</ul>` : "";
  $("#verNews").innerHTML = v.news.map((n) => `<section><h4>${esc(n.version)} ${esc(n.name)}<small>${esc(fmtDay(n.date))}</small></h4>
    <ul>${n.items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></section>`).join("");
}
async function checkVersion() {
  const b = $("#verCheck");
  b.disabled = true; b.textContent = "Controllo…";
  try { renderVersion(await api("/api/version/check", { method: "POST" })); } catch (err) { toast(err.message); }
  b.disabled = false; b.textContent = "Controlla adesso";
}
async function saveAutoCheck() {
  const box = $("#verAuto");
  try { await api("/api/settings", { method: "PUT", body: { update_check: box.checked } }); toast(box.checked ? "Controllo automatico acceso" : "Controllo automatico spento"); }
  catch (err) { box.checked = !box.checked; toast(err.message); }
}
function formValues(f) {
  const data = {};
  for (const el of f.querySelectorAll("input[name], select[name], textarea[name]")) {
    data[el.name] = el.type === "checkbox" ? el.checked : el.type === "number" ? Number(el.value) : el.value;
  }
  return data;
}
async function saveSettings(ev) {
  ev.preventDefault();
  const data = formValues($("#sub-notify"));
  data.notify_categories = [...$("#sub-notify").querySelectorAll("[data-cat]:checked")].map((x) => x.dataset.cat);
  data.auto_dispatch_categories = [...$("#sub-notify").querySelectorAll("[data-acat]:checked")].map((x) => x.dataset.acat);
  if (data.auto_dispatch && !(state.settings || {}).auto_dispatch
      && !confirm("Accendere l'invio automatico? Gli allarmi scelti partiranno da soli verso la guardia libera più vicina, senza che un operatore decida.")) return;
  try {
    await api("/api/settings", { method: "PUT", body: data });
    $("#setErr").textContent = "";
    toast("Impostazioni salvate");
    loadSettings();
  } catch (err) { $("#setErr").textContent = err.message; }
}
async function savePolicy(ev) {
  ev.preventDefault();
  const data = formValues($("#sec-policy"));
  if (!data.mfa_privileged && !confirm("Togliere la doppia verifica obbligatoria per gli amministratori? NIS2 e ISO 27001 la richiedono.")) return;
  try {
    await api("/api/settings", { method: "PUT", body: data });
    $("#polErr").textContent = "";
    state.pwMin = data.password_min_length;
    toast("Regole di sicurezza salvate");
  } catch (err) { $("#polErr").textContent = err.message; }
}
async function testSettings() {
  $("#setErr").textContent = "Invio in corso…";
  try { await api("/api/settings/test", { method: "POST" }); $("#setErr").textContent = ""; toast("Messaggio di prova inviato"); }
  catch (err) { $("#setErr").textContent = err.message; }
}

/* ---- registro attività */
async function loadAudit() {
  const u = $("#auditUser").value;
  $("#auditCsv").href = `/api/security/audit.csv${u ? "?user=" + encodeURIComponent(u) : ""}`;
  const rows = await api(`/api/audit?limit=500${u ? "&user=" + encodeURIComponent(u) : ""}`);
  $("#auditList").innerHTML = listOr(rows.map((r) => {
    const { t, d } = fmtTime(r.at);
    const bad = /fallito|bloccato|errato|incidente|alterato/.test(r.action);
    return `<li class="ev ${bad ? "c-alarm" : "c-info"}"><div class="main">${esc(AUDIT_LABEL[r.action] || r.action.replace(/_/g, " "))} <span class="muted">· ${esc(r.user)}</span></div>
      <div class="sub">${esc([r.detail, r.ip].filter(Boolean).join(" · "))}</div><div class="when"><strong>${t.slice(0, 5)}</strong>${d}</div></li>`;
  }), "Nessuna attività");
}
async function verifyAudit() {
  $("#auditMsg").textContent = "Verifica in corso…";
  try {
    const r = await api("/api/security/audit/verify", { method: "POST" });
    $("#auditMsg").textContent = r.ok
      ? `Registro integro: ${r.rows} righe verificate, nessuna modificata o tolta.${r.unsigned_rows ? ` ${r.unsigned_rows} righe precedenti alla versione 1.2 non hanno l'impronta.` : ""}`
      : `ATTENZIONE: ${r.errors.length} alterazioni (${r.errors.slice(0, 3).map((e) => `riga ${e.id}: ${e.why}`).join("; ")}). È stato aperto un incidente di sicurezza.`;
    $("#auditMsg").classList.toggle("error", !r.ok);
  } catch (err) { $("#auditMsg").textContent = err.message; }
}

/* ---- backup */
async function loadBackups() {
  const d = await api("/api/backups");
  const s = d.db;
  $("#dbInfo").innerHTML = [[bytes(s.size), "Database"], [s.events, "Eventi archiviati"], [d.backups.length, `Backup (ne tengo ${d.keep})`],
    [d.backups.filter((b) => !b.info.ok).length, "Backup non validi"]]
    .map(([n, l], i) => `<div class="tile${i === 3 && n ? " c-alarm" : ""}"><b>${esc(n)}</b><span>${esc(l)}</span></div>`).join("");
  $("#backupList").innerHTML = listOr(d.backups.map((b) => {
    const { t, d: dd } = fmtTime(b.at);
    const i = b.info || {};
    const span = i.first ? `${new Date(i.first).toLocaleDateString("it-IT")} → ${new Date(i.last).toLocaleDateString("it-IT")}` : "nessun evento";
    return `<li class="ev ${i.ok ? "c-restore" : "c-alarm"}"><div class="main">${esc(b.name)} ${i.ok ? "" : `<span class="pill">${i.tampered ? "ALTERATO" : "NON VALIDO"}</span>`}</div>
      <div class="sub">${bytes(b.size)} · ${i.ok ? `${i.events} eventi (${span}), ${i.customers} impianti, ${i.users} utenti` : esc(i.error || "")}
        ${i.sha256 ? `<br><span class="mono small" title="Impronta SHA-256">${esc(i.sha256.slice(0, 16))}…</span>` : ""}</div>
      <div class="when"><strong>${t.slice(0, 5)}</strong>${dd}
        <span class="row-act"><a class="chip-btn" href="/api/backups/${encodeURIComponent(b.name)}" download>Scarica</a>
        ${i.ok ? `<button class="chip-btn" data-restore="${esc(b.name)}">Ripristina</button>` : ""}
        <button class="chip-btn" data-bdel="${esc(b.name)}">Elimina</button></span></div></li>`;
  }), "Ancora nessun backup");
  $("#backupList").querySelectorAll("[data-restore]").forEach((b) => b.addEventListener("click", () => restoreBackup(b.dataset.restore)));
  $("#backupList").querySelectorAll("[data-bdel]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm(`Eliminare il backup ${b.dataset.bdel}? Non si può annullare.`)) return;
    try { await api(`/api/backups/${encodeURIComponent(b.dataset.bdel)}`, { method: "DELETE" }); loadBackups(); } catch (err) { toast(err.message); }
  }));
}
async function restoreBackup(name) {
  const typed = prompt(`Ripristinare ${name}?\n\nTutti i dati tornano a quel momento: eventi, impianti, utenti e impostazioni. ` +
    `Lo stato attuale viene salvato prima in un nuovo backup.\n\nPer confermare scrivi il nome del backup:`);
  if (typed === null) return;
  $("#backupMsg").textContent = "Ripristino in corso…";
  try {
    const r = await api(`/api/backups/${encodeURIComponent(name)}/restore`, { method: "POST", body: { confirm: typed.trim() } });
    $("#backupMsg").textContent = `Ripristinato. Lo stato precedente è in ${r.safety}.`;
    setTimeout(() => location.reload(), 1500);
  } catch (err) { $("#backupMsg").textContent = err.message; }
}
async function uploadBackup(file) {
  if (!file) return;
  $("#backupMsg").textContent = `Caricamento di ${file.name}…`;
  const fd = new FormData();
  fd.append("file", file);
  try {
    const r = await fetch("/api/backups/upload", { method: "POST", body: fd, headers: { "X-Requested-With": "siaip" } });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.error || `Errore ${r.status}`);
    $("#backupMsg").textContent = `Caricato come ${d.name}: ${d.info.events} eventi. Ora puoi ripristinarlo dall'elenco.`;
    loadBackups();
  } catch (err) { $("#backupMsg").textContent = err.message; }
  $("#backupUpload").value = "";
}
async function maintenance() {
  const vacuum = confirm("Compattare anche il database? Recupera spazio ma per qualche secondo la centrale rallenta.\n\nOK = controlla, ricostruisci gli indici e compatta\nAnnulla = solo controllo e indici");
  $("#backupMsg").textContent = "Manutenzione in corso…";
  try {
    const r = await api("/api/maintenance", { method: "POST", body: { vacuum } });
    $("#backupMsg").textContent = `Integrità: ${r.integrity}. Indici ricostruiti in ${r.seconds} s` +
      (r.vacuum ? `, da ${bytes(r.size_before)} a ${bytes(r.size_after)}.` : ".");
    loadBackups();
  } catch (err) { $("#backupMsg").textContent = err.message; }
}

/* ---- ricevitori SIA IP e nodo di riserva */
const RX_STATE = { online: "In linea", offline: "NON IN LINEA", never: "Mai collegato", disabled: "Disattivato" };
async function loadReceiver() {
  const d = await api("/api/receivers");
  state.rx = d;
  renderNodeInfo(d.node);
  $("#rxList").innerHTML = listOr(d.receivers.map((r) => {
    const st = r.status || {};
    const cls = r.state === "online" ? "c-restore" : r.state === "offline" ? "c-alarm" : "c-test";
    const what = r.kind === "replica" ? "Nodo di riserva" : r.role === "primary" ? "Ricevitore principale" : "Ricevitore di backup";
    const ports = r.kind === "replica" ? "" : ` · TCP ${portsTxt(r.tcp_ports) || "—"} · UDP ${portsTxt(r.udp_ports) || "—"}`;
    const errs = Object.entries(st.errors || {}).map(([k, v]) => `${k}: ${v}`).join("; ");
    const queue = st.queue ? ` · <b>${st.queue} in coda</b>` : "";
    return `<li class="ev ${cls}" data-rid="${r.id}"><div class="main">${esc(r.name)} <span class="pill ${r.state === "online" ? "closed" : ""}">${RX_STATE[r.state] || r.state}</span>${r.local ? ` <span class="pill">su questo server</span>` : ""}</div>
      <div class="sub">${what}${ports}${r.last_ip ? " · da " + esc(r.last_ip) : ""}${queue}${st.version ? " · v" + esc(st.version) : ""}${errs ? `<br><span class="error">${esc(errs)}</span>` : ""}</div>
      <div class="when">${r.last_seen ? `<strong>${hhmm(r.last_seen)}</strong>${ago(r.last_seen)}` : "mai"}</div></li>`;
  }), "Nessun ricevitore");
  $("#rxList").querySelectorAll("[data-rid]").forEach((li) => li.addEventListener("click", () =>
    openRx(d.receivers.find((r) => r.id === Number(li.dataset.rid)))));
  $("#rxUnknown").checked = d.accept_unknown;
  $("#rxBan").checked = d.ban_enabled;
  const main = d.receivers.find((r) => r.kind === "receiver" && r.role === "primary") || {};
  const port = (main.tcp_ports || main.udp_ports || [10001])[0] || 10001;
  $("#rxHelp").textContent = `Nelle centrali imposta come ricevitore l'IP pubblico o il dominio di questo server, porta ${port}, ` +
    `protocollo SIA DC-09 con cifratura AES; come secondo ricevitore l'indirizzo del ricevitore di backup. Le porte si cambiano ` +
    `toccando il ricevitore: ricordati di aprirle anche nel firewall. Un indirizzo che manda ${d.ban_limit} dati non validi in un minuto viene bloccato per ${d.ban_minutes} minuti.`;
  // chi si è collegato: dal ricevitore principale (o dal primo che ha dati)
  const withSrc = d.receivers.find((r) => (r.status || {}).sources && r.status.sources.length) || main;
  const src = ((withSrc && withSrc.status) || {}).sources || [];
  $("#rxSourcesTitle").textContent = `Chi si è collegato${withSrc && withSrc.name ? " a «" + withSrc.name + "»" : ""}`;
  $("#rxSources").innerHTML = listOr(src.map((s) => {
    const cls = s.banned ? "c-alarm" : s.ok ? "c-restore" : "c-fault";
    return `<li class="ev ${cls}"><div class="main">${esc(s.ip)}${s.banned ? `<span class="pill">BLOCCATO</span>` : ""}${s.connections ? `<span class="pill taken">${s.connections} conn.</span>` : ""}</div>
      <div class="sub">${s.ok} validi · ${s.bad} non validi${(s.accounts || []).length ? " · account " + esc(s.accounts.join(", ")) : ""}${s.last_error ? " · ultimo errore: " + esc(s.last_error) : ""}</div>
      <div class="when"><strong>${hhmm(s.last)}</strong>${s.banned ? `<button class="btn small" data-unban="${esc(s.ip)}">Sblocca</button>` : ago(s.last)}</div></li>`;
  }), "Nessun collegamento");
  $("#rxSources").querySelectorAll("[data-unban]").forEach((b) => b.addEventListener("click", async (ev) => {
    ev.stopPropagation();
    try { await api(`/api/receivers/${withSrc.id}/unban`, { method: "POST", body: { ip: b.dataset.unban } }); toast("Sbloccato (entro 10 secondi sul ricevitore)"); }
    catch (err) { toast(err.message); }
  }));
  let m = null;
  try { m = await api("/api/smtp"); } catch { /* ricevitore email non disponibile */ }
  $("#rxSmtp").innerHTML = m ? [
    [m.enabled ? [...m.ports, ...(m.tls ? m.tls_ports : [])].join(" · ") : "spento", m.enabled ? `Porte email ${m.tls ? "(cifratura attiva)" : "(senza certificato)"}` : "Ricezione email (si accende in config.toml)"],
    [m.messages, `Email ricevute dall'avvio${m.last ? " · ultima " + hhmm(m.last) : ""}`], [m.rejected, "Email o accessi rifiutati"],
  ].map(([n, l]) => `<div class="tile"><b>${esc(n)}</b><span>${esc(l)}</span></div>`).join("") : "";
}
function renderNodeInfo(n) {
  if (!n) return;
  const box = $("#nodeInfo");
  if (n.role === "replica") {
    box.innerHTML = `<div class="notice">${IC.warn}<div><b>Questo è il nodo di riserva</b> (${n.state === "active" ? "ATTIVO: il principale non risponde" : "in attesa, sola lettura"}).
      Principale: ${esc(n.primary)} · ultimo contatto ${n.last_contact ? ago(n.last_contact) : "mai"} · ultima copia ${n.last_copy ? ago(n.last_copy) : "mai"}
      ${n.pending_handover ? ` · ${n.pending_handover} allarmi da restituire` : ""}${n.error ? `<small>${esc(n.error)}</small>` : ""}</div></div>`;
  } else {
    box.innerHTML = n.replicas && n.replicas.length
      ? `<p class="muted small">Nodo principale. Riserva: ${n.replicas.map((r) => `${esc(r.name)} (${r.last_seen ? "ultimo contatto " + ago(r.last_seen) : "mai collegata"})`).join(", ")}</p>`
      : `<p class="muted small">Nodo principale, senza riserva: aggiungi un nodo di riserva su un altro server per non perdere allarmi se questo si ferma.</p>`;
  }
}
function renderNodeBar(n) {
  state.node = n;
  const bar = $("#nodeBar");
  const show = n && n.role === "replica";
  bar.classList.toggle("hidden", !show);
  bar.classList.toggle("warn", !!show && n.state === "active");
  if (show) bar.textContent = n.state === "active"
    ? "Nodo di riserva ATTIVO: il server principale non risponde. Gli allarmi arrivano qui e verranno restituiti al principale quando torna."
    : `Nodo di riserva in sola lettura: lavora sul principale (${n.primary}).`;
}
function openRx(r, kind = "receiver") {
  state.editingRx = r || null;
  kind = r ? r.kind : kind;
  const f = $("#rxForm");
  f.reset();
  f.dataset.kind = kind;
  f.querySelectorAll(".rx-only").forEach((el) => el.classList.toggle("hidden", kind === "replica"));
  f.elements.name.value = r ? r.name : (kind === "replica" ? "Riserva" : "Backup");
  f.elements.role.value = r ? r.role : "backup";
  f.elements.tcp_ports.value = r ? portsTxt(r.tcp_ports) : "10001";
  f.elements.udp_ports.value = r ? portsTxt(r.udp_ports) : "10001";
  f.elements.host.value = r ? r.host || "0.0.0.0" : "0.0.0.0";
  f.elements.enabled.checked = r ? r.enabled : true;
  f.elements.notes.value = r ? r.notes || "" : "";
  $("#rxTitle").textContent = r ? r.name : kind === "replica" ? "Nuovo nodo di riserva" : "Nuovo ricevitore";
  $("#rxDelete").classList.toggle("hidden", !r);
  $("#rxNewToken").classList.toggle("hidden", !r);
  $("#rxToken").classList.add("hidden");
  $("#rxErr").textContent = r && r.local ? "Ricevitore installato su questo server (container veglio-rx): le porte nuove si applicano da sole entro 10 secondi." : "";
  dlg("#rxEditor", true);
}
function showToken(tok, install, local) {
  const box = $("#rxToken");
  const lines = install ? Object.entries(install) : [];
  box.innerHTML = `<p><b>Chiave del ricevitore</b> (mostrata una volta sola: copiala ora)</p>
    <code class="secret" id="tokVal">${esc(tok)}</code> <button type="button" class="chip-btn" data-copy="#tokVal">Copia</button>
    ${local ? `<p class="muted small">Ricevitore di questo server: la chiave nuova è già stata scritta nel suo file, si ricollega da solo.</p>` : ""}
    ${lines.map(([k, v], i) => `<p class="muted small">${{ script: "Installazione su un altro server Linux", docker: "Con Docker", python: "Con Python", config: "Nel config.toml del server di riserva" }[k] || k}:</p>
      <pre class="cmd" id="cmd${i}">${esc(v)}</pre><button type="button" class="chip-btn" data-copy="#cmd${i}">Copia</button>`).join("")}`;
  box.classList.remove("hidden");
  box.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", () => copyText($(b.dataset.copy).textContent)));
}
async function saveRx(ev) {
  ev.preventDefault();
  const f = $("#rxForm");
  const r = state.editingRx;
  const body = { name: f.elements.name.value.trim(), enabled: f.elements.enabled.checked, notes: f.elements.notes.value };
  if (f.dataset.kind !== "replica") Object.assign(body, { role: f.elements.role.value, tcp_ports: f.elements.tcp_ports.value,
    udp_ports: f.elements.udp_ports.value, host: f.elements.host.value.trim() });
  if (!r) body.kind = f.dataset.kind;
  try {
    const d = await api(r ? `/api/receivers/${r.id}` : "/api/receivers", { method: r ? "PUT" : "POST", body });
    state.editingRx = d.receiver;
    $("#rxDelete").classList.remove("hidden");
    $("#rxNewToken").classList.remove("hidden");
    if (d.token) showToken(d.token, d.install, false); else { dlg("#rxEditor", false); toast("Salvato"); }
    loadReceiver();
  } catch (err) { $("#rxErr").textContent = err.message; }
}
async function newRxToken() {
  const r = state.editingRx;
  if (!r || !confirm(`Creare una chiave nuova per «${r.name}»? La vecchia smette subito di funzionare.`)) return;
  try { const d = await api(`/api/receivers/${r.id}/token`, { method: "POST" }); showToken(d.token, d.install, d.local); }
  catch (err) { $("#rxErr").textContent = err.message; }
}
async function deleteRx() {
  const r = state.editingRx;
  if (!r || !confirm(`Eliminare «${r.name}»? Non potrà più consegnare allarmi a questa centrale.`)) return;
  try { await api(`/api/receivers/${r.id}`, { method: "DELETE" }); dlg("#rxEditor", false); loadReceiver(); }
  catch (err) { $("#rxErr").textContent = err.message; }
}
async function saveRxRule(values) {
  try { await api("/api/settings", { method: "PUT", body: values }); toast("Impostazione salvata: i ricevitori la ricevono entro 10 secondi"); loadReceiver(); }
  catch (err) { toast(err.message); }
}

/* ---- monitor del sinottico */
async function loadMonitors() {
  const d = await api("/api/monitors");
  $("#monList").innerHTML = listOr(d.monitors.map((m) => `<li class="ev ${m.enabled ? (m.paired ? "c-arm" : "c-test") : "c-test acked"}">
      <div class="main">${esc(m.name)} ${m.paired ? "" : `<span class="pill late">in attesa di abbinamento</span>`}${m.enabled ? "" : ` <span class="pill">sospeso</span>`}</div>
      <div class="sub">${m.paired ? `ultimo collegamento ${m.last_seen ? ago(m.last_seen) : "mai"}${m.last_ip ? " da " + esc(m.last_ip) : ""}` : `link valido fino alle ${hhmm(m.pair_expires)}`} · creato da ${esc(m.created_by || "")}</div>
      ${m.paired ? `<div class="sub">Mostra anche: stato dei servizi <b>${m.show_services ? "sì" : "no"}</b> · guardie in servizio e posizioni <b>${m.show_guards ? "sì" : "no"}</b></div>` : ""}
      <div class="when"><span class="row-act">${m.paired ? `<button class="chip-btn" data-mopt="show_services" data-mid="${m.id}" data-on="${m.show_services ? 0 : 1}">${m.show_services ? "Nascondi servizi" : "Mostra servizi"}</button>
        <button class="chip-btn" data-mopt="show_guards" data-mid="${m.id}" data-on="${m.show_guards ? 0 : 1}">${m.show_guards ? "Nascondi guardie" : "Mostra guardie"}</button>
        <button class="chip-btn" data-mtoggle="${m.id}" data-en="${m.enabled ? 0 : 1}">${m.enabled ? "Sospendi" : "Riattiva"}</button>` : ""}
        <button class="chip-btn" data-mdel="${m.id}">Revoca</button></span></div></li>`), "Nessun monitor abbinato");
  $("#monList").querySelectorAll("[data-mdel]").forEach((b) => b.addEventListener("click", async () => {
    if (!confirm("Revocare il monitor? Lo schermo torna alla pagina di accesso.")) return;
    try { await api(`/api/monitors/${b.dataset.mdel}`, { method: "DELETE" }); loadMonitors(); } catch (err) { toast(err.message); }
  }));
  $("#monList").querySelectorAll("[data-mtoggle]").forEach((b) => b.addEventListener("click", async () => {
    try { await api(`/api/monitors/${b.dataset.mtoggle}`, { method: "PUT", body: { enabled: b.dataset.en === "1" } }); loadMonitors(); } catch (err) { toast(err.message); }
  }));
  $("#monList").querySelectorAll("[data-mopt]").forEach((b) => b.addEventListener("click", async () => {
    const on = b.dataset.on === "1";
    if (on && b.dataset.mopt === "show_guards" &&
        !confirm("Il monitor mostrerà nomi e posizioni delle guardie in servizio a chiunque lo veda. Attivare?")) return;
    try { await api(`/api/monitors/${b.dataset.mid}`, { method: "PUT", body: { [b.dataset.mopt]: on } }); loadMonitors(); } catch (err) { toast(err.message); }
  }));
  $("#monHelp").textContent = (d.trusted.length ? `Attenzione: questi indirizzi vedono il sinottico senza abbinamento (config.toml, [web] trusted): ${d.trusted.join(", ")}. ` : "") +
    (d.legacy_key ? "È ancora attiva la vecchia chiave del monitor nel config.toml: ogni schermo che la usa compare qui e si può revocare; meglio toglierla e abbinare i monitor con il link." : "");
}
async function newMonitor() {
  const name = prompt("Nome del monitor (es. Sala operativa, Raspberry ingresso):", "Monitor");
  if (name === null) return;
  try {
    const d = await api("/api/monitors", { method: "POST", body: { name } });
    const box = $("#monLink");
    box.innerHTML = `<p>Apri questo link <b>una volta</b> sul monitor entro ${d.minutes} minuti: il monitor resta abbinato finché non lo revochi.</p>
      <code class="secret" id="monUrl">${esc(d.link)}</code> <button type="button" class="chip-btn" id="monCopy">Copia</button>`;
    box.classList.remove("hidden");
    $("#monCopy").addEventListener("click", () => copyText(d.link, "Link copiato"));
    loadMonitors();
  } catch (err) { toast(err.message); }
}

/* ---- sicurezza: conformità, incidenti, revisione accessi */
const STATUS_TXT = { ok: "Fatto", warn: "Da migliorare", bad: "Da sistemare", todo: "Da dichiarare" };
const SEV_TXT = { bassa: "Bassa", media: "Media", alta: "Alta", critica: "Critica" };
const INC_STATUS_TXT = { da_valutare: "Da valutare", aperto: "Aperto", contenuto: "Contenuto", chiuso: "Chiuso" };
const INC_CAT_TXT = { accesso_non_autorizzato: "Accesso non autorizzato", malware: "Malware", disponibilita: "Disponibilità del servizio",
  continuita: "Continuità operativa", integrita: "Integrità dei dati", riservatezza: "Riservatezza dei dati", fornitore: "Fornitore",
  errore_umano: "Errore umano", fisico: "Evento fisico", altro: "Altro" };
function showSec(name) {
  document.querySelectorAll("#secTabs button").forEach((b) => b.classList.toggle("active", b.dataset.sec === name));
  document.querySelectorAll(".secpanel").forEach((p) => p.classList.toggle("active", p.id === "sec-" + name));
  const load = { compliance: loadCompliance, incidents: loadIncidents, access: loadAccess, policy: loadSettings }[name];
  load().catch((err) => toast(err.message));
}
async function loadSecurity() {
  const visible = [...document.querySelectorAll("#secTabs button")].filter((b) => !b.classList.contains("hidden"));
  const cur = visible.find((b) => b.classList.contains("active")) || visible[0];
  if (cur) showSec(cur.dataset.sec);
}
async function loadCompliance() {
  const c = await api("/api/security/compliance");
  state.compliance = c;
  $("#compSummary").textContent = `${c.counts.ok} misure a posto · ${c.counts.warn} da migliorare · ${c.counts.bad} da sistemare · ${c.counts.todo} da dichiarare`;
  $("#compNote").textContent = c.note;
  $("#compRows").innerHTML = c.items.map((i) => `<tr class="st-${i.status}">
      <td><b>${esc(i.title)}</b><small>${esc(i.detail)}${i.fix && i.status !== "ok" ? ` — ${esc(i.fix)}` : ""}</small></td>
      <td><span class="badge st-${i.status}">${STATUS_TXT[i.status]}</span>${i.kind === "organizzativa"
        ? `<button class="chip-btn" data-attest="${i.key}">${i.status === "ok" ? "Rinnova" : "Dichiara"}</button>` : ""}</td>
      <td class="small">${esc(i.nis2)}</td><td class="small">${esc(i.iso)}</td></tr>`).join("");
  $("#compRows").querySelectorAll("[data-attest]").forEach((b) => b.addEventListener("click", async () => {
    const note = prompt("Dichiari che questa misura è in atto? Aggiungi un riferimento (documento, data, responsabile):", "");
    if (note === null) return;
    try { await api("/api/security/compliance/attest", { method: "POST", body: { key: b.dataset.attest, note } }); loadCompliance(); }
    catch (err) { toast(err.message); }
  }));
}
function deadlinesHtml(i) {
  return (i.deadlines || []).map((d) => `<span class="dl ${d.done ? "done" : d.overdue ? "over" : ""}">${esc(d.label)}: ${d.done ? "fatto " + fmtFull(d.done) : (d.overdue ? "SCADUTO " : "entro ") + fmtFull(d.due)}</span>`).join("");
}
async function loadIncidents() {
  const d = await api("/api/security/incidents");
  state.incMeta = d;
  $("#siList").innerHTML = listOr(d.incidents.map((i) => `<li class="ev ${i.status === "chiuso" ? "c-restore acked" : i.overdue ? "c-alarm" : i.status === "da_valutare" ? "c-fault" : "c-tamper"}" data-iid="${i.id}">
      <div class="main">${esc(i.title)} <span class="pill">${SEV_TXT[i.severity] || i.severity}</span> <span class="pill ${i.status === "chiuso" ? "closed" : ""}">${INC_STATUS_TXT[i.status] || i.status}</span>${i.significant ? ` <span class="pill late">NIS2</span>` : ""}</div>
      <div class="sub">${esc(INC_CAT_TXT[i.category] || i.category)} · ${i.source === "manuale" ? "registrato da " + esc(i.created_by || "") : "rilevato in automatico"}${i.deadlines.length ? "<br>" + deadlinesHtml(i) : ""}</div>
      <div class="when"><strong>${hhmm(i.detected_at)}</strong>${fmtTime(i.detected_at).d}</div></li>`), "Nessun incidente registrato");
  $("#siList").querySelectorAll("[data-iid]").forEach((li) => li.addEventListener("click", () =>
    openIncidentSec(d.incidents.find((i) => i.id === Number(li.dataset.iid)))));
}
function openIncidentSec(i) {
  state.editingInc = i || null;
  const m = state.incMeta || { category: [], severity: [], status: [] };
  const f = $("#siForm");
  f.reset();
  f.elements.category.innerHTML = m.category.map((k) => `<option value="${k}">${esc(INC_CAT_TXT[k] || k)}</option>`).join("");
  f.elements.severity.innerHTML = m.severity.map((k) => `<option value="${k}">${esc(SEV_TXT[k] || k)}</option>`).join("");
  f.elements.status.innerHTML = m.status.map((k) => `<option value="${k}">${esc(INC_STATUS_TXT[k] || k)}</option>`).join("");
  const v = i || { category: "altro", severity: "media", status: "aperto", detected_at: new Date().toISOString() };
  for (const k of ["title", "category", "severity", "status", "description", "impact", "actions", "root_cause", "authority_ref"]) f.elements[k].value = v[k] || "";
  for (const k of ["detected_at", "early_warning_at", "notification_at", "final_report_at"]) f.elements[k].value = localInput(v[k]);
  f.elements.significant.checked = !!v.significant;
  $("#siDeadlines").innerHTML = i ? deadlinesHtml(i) : `<span class="muted small">Se è significativo: preallarme entro 24 ore, notifica entro 72 ore, relazione finale entro un mese` +
    `${m.contact ? ". Referente: " + esc(m.contact) : ""}.</span>`;
  $("#siTitle").textContent = i ? `Incidente n. ${i.id}` : "Nuovo incidente di sicurezza";
  $("#siErr").textContent = "";
  dlg("#siEditor", true);
}
async function saveIncidentSec(ev) {
  ev.preventDefault();
  const f = $("#siForm");
  const body = { significant: f.elements.significant.checked };
  for (const k of ["title", "category", "severity", "status", "description", "impact", "actions", "root_cause", "authority_ref"]) body[k] = f.elements[k].value;
  for (const k of ["detected_at", "early_warning_at", "notification_at", "final_report_at"]) body[k] = fromLocalInput(f.elements[k].value);
  try {
    const i = state.editingInc;
    await api(i ? `/api/security/incidents/${i.id}` : "/api/security/incidents", { method: i ? "PUT" : "POST", body });
    dlg("#siEditor", false);
    toast("Incidente salvato");
    loadIncidents();
  } catch (err) { $("#siErr").textContent = err.message; }
}
async function loadAccess() {
  const d = await api("/api/security/access");
  const missing = d.users.filter((u) => u.enabled && u.mfa_missing).length;
  $("#accSummary").textContent = `${d.users.filter((u) => u.enabled).length} utenti attivi, ${missing} senza la doppia verifica richiesta · ` +
    (d.reviewed_at ? `ultima revisione ${fmtFull(d.reviewed_at)}` : "revisione mai eseguita") + ` · ${d.monitors.length} monitor`;
  $("#accRows").innerHTML = d.users.map((u) => `<tr class="${u.enabled ? "" : "muted"}">
      <td><b>${esc(u.username)}</b>${u.full_name ? `<small>${esc(u.full_name)}</small>` : ""}${u.enabled ? "" : "<small>disattivato</small>"}</td>
      <td>${esc(u.group)}${u.privileged ? ` <span class="pill">amministrazione</span>` : ""}</td>
      <td>${u.totp_enabled ? "sì" : u.mfa_missing ? `<span class="badge st-bad">manca</span>` : "no"}</td>
      <td class="small">${u.accounts.length ? esc(u.accounts.join(", ")) : "tutti"}</td>
      <td class="small">${u.last_login ? fmtFull(u.last_login) + (u.days_since_login > (d.inactive_days || 90) ? ` <span class="badge st-warn">${u.days_since_login} giorni</span>` : "") : "mai"}</td>
      <td>${u.sessions}</td></tr>`).join("");
}
async function accessReviewed() {
  const note = prompt("Confermi di aver controllato utenti, gruppi, permessi e monitor? Aggiungi una nota (facoltativa):", "");
  if (note === null) return;
  try { await api("/api/security/access/reviewed", { method: "POST", body: { note } }); toast("Revisione registrata"); loadAccess(); }
  catch (err) { toast(err.message); }
}

/* ---- schede di Gestione */
function showSub(name) {
  const tab = document.querySelector(`.subtab[data-sub="${name}"]`);
  if (!tab || tab.classList.contains("hidden")) {
    const first = [...document.querySelectorAll(".subtab")].find((b) => !b.classList.contains("hidden"));
    if (!first) return;
    name = first.dataset.sub;
  }
  document.querySelectorAll(".subtab").forEach((x) => x.classList.toggle("active", x.dataset.sub === name));
  document.querySelector(".subtab.active").scrollIntoView({ block: "nearest", inline: "center" });
  document.querySelectorAll(".subpanel").forEach((v) => v.classList.toggle("active", v.id === "sub-" + name));
  const load = { users: loadUsers, notify: loadSettings, audit: loadAudit, backup: loadBackups, receiver: loadReceiver,
    monitors: loadMonitors, security: loadSecurity, maps: loadMaps, version: loadVersion }[name];
  sessionStorage.setItem("sub", name);
  load().catch((err) => toast(err.message));
}

$("#userNew").addEventListener("click", () => openUser(null));
$("#userCancel").addEventListener("click", () => dlg("#userEditor", false));
$("#roundNew").addEventListener("click", () => openRound());
$("#roundList").addEventListener("click", (ev) => {
  const li = ev.target.closest("[data-round]");
  if (li) openRound((state.rounds || []).find((r) => r.id === Number(li.dataset.round)));
});
$("#roundForm").addEventListener("submit", saveRound);
$("#roundCancel").addEventListener("click", () => dlg("#roundEditor", false));
$("#roundDelete").addEventListener("click", deleteRound);
$("#roundPrint").addEventListener("click", printRoundQr);
$("#pointAdd").addEventListener("click", () => { const tr = pointRow(); $("#pointRows").appendChild(tr); tr.querySelector("input").focus(); });
$("#userForm").addEventListener("submit", saveUser);
$("#userDelete").addEventListener("click", deleteUser);
$("#user2faReset").addEventListener("click", reset2fa);
$("#groupNew").addEventListener("click", () => openGroup(null));
$("#groupCancel").addEventListener("click", () => dlg("#groupEditor", false));
$("#groupForm").addEventListener("submit", saveGroup);
$("#groupDelete").addEventListener("click", deleteGroup);
$("#groupAll").addEventListener("change", (e) => $("#groupAccounts").classList.toggle("hidden", e.target.checked));
$("#sub-notify").addEventListener("submit", saveSettings);
$("#sec-policy").addEventListener("submit", savePolicy);
$("#sub-maps").addEventListener("submit", saveMaps);
$("#mapProvider").addEventListener("change", showMapFields);
$("#geoMode").addEventListener("change", showMapFields);
$("#mapTest").addEventListener("click", testMap);
$("#verCheck").addEventListener("click", checkVersion);
$("#verAuto").addEventListener("change", saveAutoCheck);
$("#meVersion").addEventListener("click", () => {
  $("#meSheet").classList.add("hidden");
  sessionStorage.setItem("sub", "version");
  showView("admin");
});
$("#setTest").addEventListener("click", testSettings);
$("#auditUser").addEventListener("change", () => loadAudit().catch((e) => toast(e.message)));
$("#auditVerify").addEventListener("click", verifyAudit);
$("#backupNow").addEventListener("click", async () => {
  try { const d = await api("/api/backups", { method: "POST" }); toast(`Backup creato: ${d.name}`); loadBackups(); } catch (err) { toast(err.message); }
});
$("#backupReindex").addEventListener("click", async () => {
  $("#backupMsg").textContent = "Controllo di tutti i backup in corso…";
  try {
    const r = await api("/api/backups/reindex", { method: "POST" });
    $("#backupMsg").textContent = `${r.files} backup ricontrollati: ${r.invalid ? r.invalid + " non validi o alterati" : "tutti integri"}.`;
    loadBackups();
  } catch (err) { $("#backupMsg").textContent = err.message; }
});
$("#backupUpload").addEventListener("change", (e) => uploadBackup(e.target.files[0]));
$("#dbMaint").addEventListener("click", maintenance);
$("#rxNew").addEventListener("click", () => openRx(null, "receiver"));
$("#replicaNew").addEventListener("click", () => openRx(null, "replica"));
$("#rxCancel").addEventListener("click", () => dlg("#rxEditor", false));
$("#rxForm").addEventListener("submit", saveRx);
$("#rxNewToken").addEventListener("click", newRxToken);
$("#rxDelete").addEventListener("click", deleteRx);
$("#rxUnknown").addEventListener("change", (e) => saveRxRule({ accept_unknown: e.target.checked }));
$("#rxBan").addEventListener("change", (e) => saveRxRule({ ban_enabled: e.target.checked }));
$("#monNew").addEventListener("click", newMonitor);
document.querySelectorAll("#secTabs button").forEach((b) => b.addEventListener("click", () => showSec(b.dataset.sec)));
$("#siNew").addEventListener("click", () => openIncidentSec(null));
$("#siCancel").addEventListener("click", () => dlg("#siEditor", false));
$("#siForm").addEventListener("submit", saveIncidentSec);
$("#accDone").addEventListener("click", accessReviewed);
$("#compPrint").addEventListener("click", () => { document.body.classList.add("print-compliance"); window.print(); document.body.classList.remove("print-compliance"); });

/* ------------------------------------------------------------------ app sul telefono: service worker e notifiche push */
const isIOS = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const isStandalone = () => navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;
const pushCapable = () => window.isSecureContext && false && "PushManager" in window && "Notification" in window;
function b64uBytes(s) {
  const b = atob(s.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((s.length + 3) % 4));
  return Uint8Array.from(b, (c) => c.charCodeAt(0));
}
async function swReg() {
  if (!(false) || !window.isSecureContext) return null;
  return (await navigator.serviceWorker.getRegistration("/")) || navigator.serviceWorker.register("/sw.js", { scope: "/" });
}
async function pushSubscription() {
  try { const reg = await swReg(); return reg ? await reg.pushManager.getSubscription() : null; } catch { return null; }
}

async function renderPushBox() {
  const box = $("#pushBox");
  const install = isIOS()
    ? `In Safari tocca <b>Condividi</b> (il quadrato con la freccia) → <b>Aggiungi alla schermata Home</b>, poi apri <b>Vegl-IO</b> dalla Home.`
    : /Windows|Macintosh|Linux x86/.test(navigator.userAgent) && !/Android/.test(navigator.userAgent)
      ? `Sul PC apri la pagina con <b>Edge</b> o <b>Chrome</b> e premi <b>Installa app</b> in alto (oppure l'icona con il monitor nella barra dell'indirizzo). ` +
        `Vegl-IO diventa un'app con la sua finestra, l'icona nel menu Start e sulla barra delle applicazioni, il numero di allarmi sull'icona e le notifiche di Windows.`
      : `Dal menu del browser scegli <b>Installa app</b> o <b>Aggiungi a schermata Home</b>.`;
  if (!window.isSecureContext) {
    box.innerHTML = `<p><b>Per le notifiche sull'iPhone serve l'indirizzo sicuro https://</b> (un dominio con certificato).
      Adesso la pagina è aperta da <span class="mono">${esc(location.origin)}</span> e Apple non permette le notifiche push.</p>
      <p>Puoi comunque mettere l'icona sulla Home: ${install} Con l'indirizzo https:// torni qui e attivi le notifiche.</p>`;
    return;
  }
  if (isIOS() && !isStandalone()) {
    box.innerHTML = `<p>Per installare l'app e ricevere gli allarmi anche con il telefono bloccato:</p><p>${install} Poi torna qui (tocca il tuo nome in alto) e attiva le notifiche.</p>`;
    return;
  }
  if (!pushCapable()) {
    box.innerHTML = `<p>Questo browser non supporta le notifiche push. Su iPhone serve iOS 16.4 o più recente e l'app aggiunta alla schermata Home.</p>`;
    return;
  }
  if (Notification.permission === "denied") {
    box.innerHTML = `<p>Le notifiche sono bloccate su questo dispositivo. Riattivale da <b>Impostazioni → Notifiche → Vegl-IO</b> (o dalle impostazioni del sito nel browser), poi riapri questa scheda.</p>`;
    return;
  }
  let key = null;
  try { key = await api("/api/push/key"); } catch { /* ignora */ }
  const sub = await pushSubscription();
  state.pushOn = !!sub;
  const off = key && !key.enabled ? `<p class="muted small">Attenzione: l'amministratore ha spento le notifiche push in Gestione → Centrale e notifiche.</p>` : "";
  box.innerHTML = sub
    ? `<p>✓ <b>Notifiche attive su questo dispositivo.</b> Gli allarmi arrivano anche con l'app chiusa.</p>${off}
       <div class="btns"><button type="button" class="btn small dark" id="pushTest">Invia una prova</button><button type="button" class="btn small ghost" id="pushOff">Disattiva</button></div>`
    : `<p>Ricevi gli allarmi anche con l'app chiusa o il telefono bloccato, con suono e messaggio sullo schermo.</p>${off}
       <div class="btns"><button type="button" class="btn small primary" id="pushOn">Attiva le notifiche su questo dispositivo</button></div>`;
  if (!isStandalone() && !isIOS()) box.insertAdjacentHTML("beforeend", `<p class="muted small">${install}</p>`);
  const on = $("#pushOn"), test = $("#pushTest"), offBtn = $("#pushOff");
  if (on) on.addEventListener("click", enablePush);
  if (test) test.addEventListener("click", async () => {
    try { await api("/api/push/test", { method: "POST" }); toast("Notifica di prova inviata"); } catch (err) { toast(err.message); }
  });
  if (offBtn) offBtn.addEventListener("click", disablePush);
}
async function enablePush() {
  try {
    const perm = await Notification.requestPermission();
    if (perm !== "granted") { toast("Permesso per le notifiche non concesso"); renderPushBox(); return; }
    const { key } = await api("/api/push/key");
    const reg = await swReg();
    await navigator.serviceWorker.ready;
    let sub = await reg.pushManager.getSubscription();
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64uBytes(key) });
    await api("/api/push/subscribe", { method: "POST", body: { subscription: sub.toJSON() } });
    toast("Notifiche attivate");
  } catch (err) { toast("Non riesco ad attivare le notifiche: " + err.message); }
  renderPushBox();
}
async function disablePush() {
  try {
    const sub = await pushSubscription();
    if (sub) {
      await api("/api/push/unsubscribe", { method: "POST", body: { endpoint: sub.endpoint } });
      await sub.unsubscribe();
    }
    toast("Notifiche disattivate su questo dispositivo");
  } catch (err) { toast(err.message); }
  renderPushBox();
}
function openFromUrl(url) {
  const m = String(url || "").match(/#ev=(\d+)/);
  if (m) openIncident(Number(m[1]));
}

/* ------------------------------------------------------------------ utente corrente e preferenze */
function openMe() {
  const m = state.me;
  $("#meTitle").textContent = m.full_name || m.username;
  const isMon = m.role === "monitor";
  $("#meRole").textContent = isMon ? `Monitor · ${m.full_name || ""} · abbinato a questo dispositivo`
    : `${(m.group && m.group.name) || "Senza gruppo"} · ${m.username}${m.scoped ? " · vedi solo alcuni impianti" : ""}`;
  if (!isMon) renderTfa();
  document.querySelectorAll(".me-pw, #logout").forEach((el) => el.classList.toggle("hidden", isMon));
  $("#meForm").reset();
  $("#meErr").textContent = "";
  $("#swSound").checked = !state.muted;
  $("#swVoice").checked = state.voice;
  $("#swDark").checked = state.theme === "dark";
  $("#meMfaEmail").value = state.me.mfa_email || "";
  $("#meMfaPhone").value = state.me.mfa_phone || "";
  $("#meVerTxt").textContent = "Vegl-IO " + (((state.meta || {}).node || {}).version || "");
  $("#meVersion").classList.toggle("hidden", isMon || document.querySelector('.tab[data-view="admin"]').classList.contains("hidden"));
  renderPushBox();
  $("#meSheet").classList.remove("hidden");
}
async function changePassword(ev) {
  ev.preventDefault();
  const f = $("#meForm");
  try {
    await api("/api/me/password", { method: "POST", body: { old: f.elements.old.value, new: f.elements.new.value } });
    $("#meSheet").classList.add("hidden");
    toast("Password cambiata");
  } catch (err) { $("#meErr").textContent = err.message; }
}
async function saveMyContacts() {
  try {
    state.me = { ...state.me, ...(await api("/api/me/contacts", { method: "POST", body: {
      mfa_email: $("#meMfaEmail").value.trim(), mfa_phone: $("#meMfaPhone").value.trim(), password: $("#meMfaPw").value } })) };
    $("#meMfaPw").value = "";
    $("#meMfaPhone").value = state.me.mfa_phone || "";
    $("#meErr").textContent = "";
    toast("Recapiti per il codice di riserva salvati");
  } catch (err) { $("#meErr").textContent = err.message; }
}
$("#meMfaSave").addEventListener("click", saveMyContacts);
async function refreshMe() {
  try { state.me = { ...state.me, ...(await api("/api/me")) }; } catch { /* resta com'era */ }
}
async function showMfaRequired() {
  if (state.mfaShown) return;
  state.mfaShown = true;
  $("#mfaBar").classList.remove("hidden");
  if (!state.me || state.me.role === "monitor") return;
  await refreshMe();
  openMe();
  $("#tfaBox").scrollIntoView({ block: "center" });
}
function renderTfa(setup) {
  const m = state.me;
  const box = $("#tfaBox");
  if (setup) {
    box.innerHTML = `<p class="muted small">Inquadra il codice con l'app di autenticazione (Google o Microsoft Authenticator, Aegis, 1Password…)
      oppure inserisci a mano la chiave, poi scrivi il codice che compare e la tua password.</p>
      <div class="qr">${setup.qr ? `<img src="${esc(setup.qr)}" alt="Codice QR da inquadrare con l'app" width="200" height="200">` : ""}</div><code class="secret">${esc(setup.secret.replace(/(.{4})/g, "$1 ").trim())}</code>
      <div class="grid"><label>Codice dall'app<input id="tfaCode" class="input code-input" inputmode="numeric" autocomplete="one-time-code" maxlength="7"></label>
      <label>La tua password<input id="tfaPw" class="input" type="password" autocomplete="current-password"></label></div>
      <div class="form-actions"><button type="button" class="btn ghost" id="tfaCancel">Annulla</button><button type="button" class="btn primary" id="tfaOn">Attiva</button></div>`;
    $("#tfaCancel").addEventListener("click", () => renderTfa());
    $("#tfaOn").addEventListener("click", async () => {
      try {
        const d = await api("/api/me/2fa/enable", { method: "POST", body: { code: $("#tfaCode").value.trim(), password: $("#tfaPw").value } });
        await refreshMe();
        $("#mfaBar").classList.add("hidden");
        state.reloadAfterCodes = state.mfaShown;     // la pagina era bloccata: si ricarica dopo aver salvato i codici
        showRecovery(d.recovery_codes);
      } catch (err) { $("#meErr").textContent = err.message; }
    });
    $("#tfaCode").focus();
    return;
  }
  if (!m.totp_enabled) {
    box.innerHTML = `<p class="${m.mfa_required ? "error" : "muted small"}">${m.mfa_required
      ? "Obbligatoria per i permessi del tuo gruppo: finché non la attivi puoi usare solo questo profilo."
      : "Non attiva. Oltre alla password chiede un codice dal telefono: protegge l'accesso se la password viene rubata."}</p>
      <button type="button" class="btn primary" id="tfaStart">Attiva la doppia verifica</button>`;
    $("#tfaStart").addEventListener("click", async () => {
      try { renderTfa(await api("/api/me/2fa/setup", { method: "POST" })); } catch (err) { $("#meErr").textContent = err.message; }
    });
    return;
  }
  box.innerHTML = `<p class="muted small">Attiva. Codici di recupero rimasti: <b>${m.recovery_left ?? "?"}</b>${m.sessions > 1 ? ` · ${m.sessions} dispositivi collegati` : ""}.</p>
    <label>La tua password (per le operazioni qui sotto)<input id="tfaPw" class="input" type="password" autocomplete="current-password"></label>
    <div class="form-actions wrap">
      <button type="button" class="btn ghost" id="tfaCodes">Nuovi codici di recupero</button>
      ${m.sessions > 1 ? `<button type="button" class="btn ghost" id="tfaOthers">Esci dagli altri dispositivi</button>` : ""}
      ${m.mfa_required ? "" : `<button type="button" class="btn danger" id="tfaOff">Disattiva</button>`}</div>`;
  $("#tfaCodes").addEventListener("click", async () => {
    try { showRecovery((await api("/api/me/2fa/recovery", { method: "POST", body: { password: $("#tfaPw").value } })).recovery_codes); await refreshMe(); }
    catch (err) { $("#meErr").textContent = err.message; }
  });
  if ($("#tfaOthers")) $("#tfaOthers").addEventListener("click", async () => {
    try { await api("/api/me/logout_others", { method: "POST" }); toast("Gli altri dispositivi sono stati scollegati"); await refreshMe(); renderTfa(); }
    catch (err) { $("#meErr").textContent = err.message; }
  });
  if ($("#tfaOff")) $("#tfaOff").addEventListener("click", async () => {
    if (!confirm("Disattivare la doppia verifica? L'accesso sarà protetto solo dalla password.")) return;
    try { await api("/api/me/2fa/disable", { method: "POST", body: { password: $("#tfaPw").value } }); await refreshMe(); renderTfa(); toast("Doppia verifica disattivata"); }
    catch (err) { $("#meErr").textContent = err.message; }
  });
}
function showRecovery(codes) {
  $("#tfaBox").innerHTML = `<p><b>Codici di recupero</b>: ognuno vale una volta sola, se perdi il telefono. Salvali ora, non verranno più mostrati.</p>
    <ol class="rc-grid">${codes.map((c) => `<li><code>${esc(c)}</code></li>`).join("")}</ol>
    <div class="form-actions"><button type="button" class="btn ghost" id="tfaCopy">Copia</button><button type="button" class="btn primary" id="tfaDone">Li ho salvati</button></div>`;
  $("#tfaCopy").addEventListener("click", () => copyText(codes.join("\n"), "Codici copiati"));
  $("#tfaDone").addEventListener("click", () => { if (state.reloadAfterCodes) location.reload(); else renderTfa(); });
}
async function logout() {
  try { await api("/api/logout", { method: "POST" }); } catch {}
  location.href = "./";
}

function setMuted(v) {
  state.muted = v;
  localStorage.setItem("muted", v ? "1" : "0");
  $("#mute").classList.toggle("off", v);
  updateSound();
}
function setVoice(v) {
  state.voice = v;
  localStorage.setItem("voice", v ? "1" : "0");
  $("#voice").classList.toggle("on", v);
  if (v) say("Voce attivata");
}
function setTheme(t) {
  state.theme = t === "dark" ? "dark" : "light";
  localStorage.setItem("theme", state.theme);
  document.documentElement.dataset.theme = state.theme;
  $('meta[name="theme-color"]').setAttribute("content", state.theme === "dark" ? "#0a1016" : "#e8edf1");
  $("#theme").classList.toggle("off", state.theme === "dark");
}

/* ------------------------------------------------------------------ avvio + websocket */
async function loadAll() {
  const [pending, accounts] = await Promise.all([api("/api/events?unacked=1&limit=500"), api("/api/accounts")]);
  state.pending = new Map(pending.map((e) => [e.id, e]));
  state.accounts = accounts;
  await Promise.all([loadLog(), loadCustomers(), loadDashboard(), loadCalendar(), loadGuards().catch(() => {}), loadRounds().catch(() => {})]);
  renderPending(); showNextAlert();
}

let wsDelay = 1000, offlineTimer = null, firstLoad = true;
// tiene acceso lo schermo (monitor, telefono in turno) quando il browser lo permette
let wakeLock = null;
async function keepAwake() {
  try { if ("wakeLock" in navigator && !document.hidden && !wakeLock) { wakeLock = await navigator.wakeLock.request("screen"); wakeLock.addEventListener("release", () => { wakeLock = null; }); } } catch {}
}
document.addEventListener("visibilitychange", keepAwake);
function setLink(ok) {
  $("#link").classList.toggle("ok", ok);
  $("#linkTxt").textContent = ok ? "In linea" : "Non collegato";
}
function connect() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  ws.onopen = async () => {
    wsDelay = 1000;
    setLink(true);
    clearTimeout(offlineTimer);
    $("#offlineBar").classList.add("hidden");
    try { await loadAll(); } catch {}
    reloadChat();                       // messaggi arrivati mentre la pagina era scollegata
    if (firstLoad) {
      firstLoad = false;
      if (/^#ev=\d+$/.test(location.hash)) { openFromUrl(location.hash); history.replaceState(null, "", location.pathname); }
    }
  };
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.type === "event") onEvent(msg.event);
    else if (msg.type === "update") applyUpdate(msg.events);
    else if (msg.type === "note") onNote(msg.note);
    else if (msg.type === "dispatch") onDispatch(msg.dispatch);
    else if (msg.type === "guards") scheduleGuards();
    else if (msg.type === "rota") scheduleRota();
    else if (msg.type === "chat") onChat(msg);
    else if (msg.type === "guard_pos") {
      const g = (state.guards || []).find((x) => x.id === msg.user_id);
      if (g) { g.position = msg.pos; if (state.view === "guards") renderGuards(); }
      if (state.incident) loadNearest(false);
      onGuardPos(msg);
    }
    else if (msg.type === "round_run") { scheduleGuards(); scheduleRounds(); }
    else if (msg.type === "notices") onNotices(msg.account);
    else if (msg.type === "presence") { state.operators = msg.operators || []; renderOps(); renderHome(); }
    else if (msg.type === "node") { renderNodeBar(msg.node); if (state.view === "admin") renderNodeInfo(msg.node); }
    else if (msg.type === "reload") location.reload();
    else if (msg.type === "incident") {
      const i = msg.incident;
      if (i && i.source !== "manuale" && i.status === "da_valutare") toast(`Sicurezza: ${i.title}`);
      if (!$("#sec-incidents").classList.contains("hidden") && $("#sec-incidents").classList.contains("active") && state.view === "admin") loadIncidents().catch(() => {});
    }
    else if (msg.type === "journal") {
      if (!state.journal.some((j) => j.id === msg.entry.id)) state.journal.unshift(msg.entry);
      renderFeed();
    } else if (msg.type === "journal_deleted") {
      state.journal = state.journal.filter((j) => j.id !== msg.id);
      renderFeed();
    } else if (msg.type === "customers") {
      if (state.view === "customers" || state.view === "map") loadCustomers().catch(() => {});
    } else if (msg.type === "support") {
      onSupport(msg);
    } else if (msg.type === "accounts") {
      const sig = (l) => l.map((a) => a.account + a.registered).join();
      const changed = sig(state.accounts) !== sig(msg.accounts);
      state.accounts = msg.accounts;
      mergeStatus(); renderCustomers();
      if (state.editing) renderCustLive();
      if (changed) loadCustomers().catch(() => {});
    }
  };
  ws.onclose = () => {
    setLink(false);
    clearTimeout(offlineTimer);
    offlineTimer = setTimeout(() => $("#offlineBar").classList.remove("hidden"), 5000);
    setTimeout(async () => {
      try { await api("/api/me"); } catch { return; }
      connect();
    }, wsDelay);
    wsDelay = Math.min(wsDelay * 2, 15000);
  };
}

// ------------------------------------------------------------------ guardie e giri ronda
const DAY_SHORT = ["Lun", "Mar", "Mer", "Gio", "Ven", "Sab", "Dom"];
let guardsTimer = null, runsTimer = null;
function scheduleGuards() { clearTimeout(guardsTimer); guardsTimer = setTimeout(() => loadGuards().catch(() => {}), 400); }
function scheduleRounds() { clearTimeout(runsTimer); runsTimer = setTimeout(() => loadRounds().catch(() => {}), 600); }

async function loadGuards() {
  if (!can("guards.manage")) return;
  const d = await api("/api/guards");
  state.guards = d.guards || [];
  state.guardPositions = !!d.positions;
  state.mapCfg = d.map || {};
  if (state.map) state.map.setConfig(state.mapCfg);
  state.guardEvery = d.position_seconds || 10;
  renderGuards();
  if (state.view === "map") renderMap();
  if (state.incident) renderIncidentDispatches();
}
async function loadRounds() {
  if (!can("guards.manage")) return;
  const [r, x] = await Promise.all([api("/api/rounds"), api("/api/runs?limit=60")]);
  state.rounds = r.rounds || [];
  state.runs = x.runs || [];
  renderRounds();
}

function guardStatus(g) {
  if (g.jobs && g.jobs.length) {
    const j = g.jobs[0];
    return { cls: "busy", txt: !j.accepted_at ? `Intervento non ancora accettato · ${j.site || j.account}`
      : j.arrived_at ? `Sul posto · ${j.site || j.account}` : `In viaggio · ${j.site || j.account}` };
  }
  if (g.run) return { cls: "busy", txt: `Giro «${g.run.round_name}» · ${g.run.done}/${g.run.points} punti` };
  if (g.shift) return { cls: "free", txt: "In servizio, libera" };
  return { cls: "off", txt: "Fuori servizio" };
}
function posLine(g) {
  if (!state.guardPositions) return "";
  const p = g.position;
  if (!g.shift) return p ? `<span class="muted">Ultima posizione ${esc(ago(p.at))}</span>` : "";
  if (!p) return `<span class="warn-txt">Posizione non ancora arrivata</span>`;
  const late = (Date.now() - new Date(p.at)) / 1000 > Math.max(60, state.guardEvery * 4);
  const map = `https://www.openstreetmap.org/?mlat=${p.lat}&mlon=${p.lon}#map=17/${p.lat}/${p.lon}`;
  return `<span class="${late ? "warn-txt" : "muted"}">Posizione ${esc(ago(p.at))}${p.acc ? ` · ±${Math.round(p.acc)} m` : ""}</span>
    <a class="link" href="${esc(map)}" target="_blank" rel="noopener noreferrer">Mappa</a>`;
}
function renderGuards() {
  const list = state.guards || [];
  const on = list.filter((g) => g.shift).length;
  $("#guardsInfo").textContent = list.length
    ? `${on} in servizio su ${list.length}${state.guardPositions ? "" : " · posizioni visibili solo a chi segue tutti gli impianti"}`
    : "";
  $("#guardList").innerHTML = list.length ? list.map((g) => {
    const st = guardStatus(g);
    return `<li class="acc guard g-${st.cls}">
      <div class="acc-top">${avatarHtml(g.username, g.name)}<div><h3>${esc(g.name)}</h3><p>${esc(st.txt)}</p></div>
        ${state.guardPositions ? `<button type="button" class="btn ghost small chat-btn" data-chat="${g.id}" title="Chat con ${esc(g.name)}">Chat${g.unread ? ` <b class="count">${g.unread}</b>` : ""}</button>` : ""}
        <span class="link-dot ${g.connected ? "ok" : ""}" title="${g.connected ? "App collegata adesso" : "App non collegata"}"></span></div>
      ${g.shift || posLine(g) ? `<div class="acc-foot">${g.shift ? `<span>In servizio dalle ${esc(hhmm(g.shift.started_at))}</span>` : "<span></span>"}${posLine(g)}</div>` : ""}
    </li>`;
  }).join("") : `<li class="empty">Nessuna guardia. Crea gli utenti delle guardie in Gestione › Utenti, nel gruppo «Guardie»: poi entrano dall'app sul telefono.</li>`;
  updateGuardBadge();
}


// ------------------------------------------------------------------ chat con le guardie
// Una conversazione per guardia, condivisa da chi segue le guardie. Le foto mandate dal posto
// sono anche nella scheda dell'allarme.
const chat = { gid: null, msgs: new Map() };
function chatUnreadTotal() { return (state.guards || []).reduce((n, g) => n + (g.unread || 0), 0); }
function updateGuardBadge() {
  const late = state.lateRounds || 0, unread = chatUnreadTotal();
  const b = $("#guardAlertCount");
  b.textContent = late + unread;
  b.classList.toggle("hidden", !(late + unread));
  b.title = [unread ? `${unread} messaggi delle guardie da leggere` : "", late ? `${late} giri in ritardo` : ""].filter(Boolean).join(", ");
}
function chatBeep() {
  try {
    sound.ctx = sound.ctx || new AudioContext(); sound.ctx.resume();
    const c = sound.ctx;
    for (const [f, t] of [[880, 0], [1320, 0.16]]) {
      const o = c.createOscillator(), g = c.createGain();
      o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, c.currentTime + t);
      g.gain.exponentialRampToValueAtTime(0.2, c.currentTime + t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, c.currentTime + t + 0.25);
      o.connect(g).connect(c.destination);
      o.start(c.currentTime + t); o.stop(c.currentTime + t + 0.3);
    }
  } catch {}
}
function renderChat() {
  const list = [...chat.msgs.values()].sort((a, b) => a.id - b.id);
  const g = (state.guards || []).find((x) => x.id === chat.gid);
  const name = g ? g.name : "la guardia";
  $("#chatList").innerHTML = list.length ? list.map((m) => {
    const head = [m.author, hhmm(m.at), m.site].filter(Boolean).map(esc).join(" · ");
    const photo = m.photo ? `<a href="${esc(m.photo)}" target="_blank" rel="noopener"><img src="${esc(m.photo)}" alt="Foto dal posto" loading="lazy"></a>` : "";
    const status = m.from_guard ? "" : `<small>${m.read_at ? "Letto dalla guardia" : "Arrivato"}</small>`;
    return `<li class="chat-msg${m.from_guard ? "" : " me"}"><small>${head}</small>${photo}${m.text ? `<p>${esc(m.text)}</p>` : ""}${status}</li>`;
  }).join("") : `<li class="empty">Nessun messaggio con ${esc(name)}. Il messaggio arriva sul telefono della guardia con un suono.</li>`;
  const ul = $("#chatList");
  ul.scrollTop = ul.scrollHeight;
}
async function chatRead(gid) {
  const g = (state.guards || []).find((x) => x.id === gid);
  if (g && g.unread) { g.unread = 0; renderGuards(); }
  try { await api(`/api/guards/${gid}/chat/read`, { method: "POST" }); } catch {}
}
async function openChat(gid) {
  const g = (state.guards || []).find((x) => x.id === gid);
  chat.gid = gid; chat.msgs = new Map();
  $("#chatTitle").textContent = `Chat con ${g ? g.name : "la guardia"}`;
  $("#chatList").innerHTML = `<li class="empty">Caricamento…</li>`;
  dlg("#chatSheet", true);
  try {
    const d = await api(`/api/guards/${gid}/chat`);
    for (const m of d.messages || []) chat.msgs.set(m.id, m);
    renderChat();
    chatRead(gid);
    $("#chatText").focus();
  } catch (e) { $("#chatList").innerHTML = `<li class="empty">${esc(e.message)}</li>`; }
}
async function reloadChat() {
  if (chat.gid == null) return;
  try {
    const d = await api(`/api/guards/${chat.gid}/chat`);
    for (const m of d.messages || []) chat.msgs.set(m.id, m);
    renderChat();
  } catch {}
}
function closeChat() { chat.gid = null; dlg("#chatSheet", false); }
function onChat(msg) {
  const g = (state.guards || []).find((x) => x.id === msg.guard_id);
  if (msg.read === "sala" && g) g.unread = 0;
  const m = msg.message;
  if (m) {
    if (chat.gid === msg.guard_id) {
      chat.msgs.set(m.id, m); renderChat();
      if (m.from_guard) chatRead(msg.guard_id);
    } else if (m.from_guard) {
      if (g) g.unread = (g.unread || 0) + 1;
      chatBeep();
      toast(`${m.author || "Guardia"}: ${m.text || "ha mandato una foto"}`);
    }
  } else if (msg.read === "guard" && chat.gid === msg.guard_id) {
    api(`/api/guards/${msg.guard_id}/chat`).then((d) => { for (const x of d.messages || []) chat.msgs.set(x.id, x); renderChat(); }).catch(() => {});
  }
  renderGuards();
}
$("#chatForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const t = $("#chatText").value.trim();
  if (!t || chat.gid == null) return;
  try {
    const m = await api(`/api/guards/${chat.gid}/chat`, { method: "POST", body: { text: t } });
    $("#chatText").value = "";
    chat.msgs.set(m.id, m); renderChat();
  } catch (e) { toast(e.message); }
});
$("#chatText").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); $("#chatForm").requestSubmit(); }
});
$("#chatClose").addEventListener("click", closeChat);
$("#chatSheet").addEventListener("click", (ev) => { if (ev.target === $("#chatSheet")) closeChat(); });
$("#guardList").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-chat]");
  if (b) openChat(Number(b.dataset.chat));
});

function whenShort(iso) { const f = fmtTime(iso); return f.d === "oggi" ? `oggi alle ${f.t.slice(0, 5)}` : `${f.d} ${f.t.slice(0, 5)}`; }
function roundWhen(r) {
  const parts = [];
  const h = r.every_minutes / 60;
  parts.push(!r.every_minutes ? "quando serve" : r.every_minutes === 60 ? "ogni ora"
    : Number.isInteger(h) ? `ogni ${h} ore` : `ogni ${r.every_minutes} min`);
  if (r.from_time) parts.push(`dalle ${r.from_time} alle ${r.to_time}`);
  if (r.days && r.days.length < 7) parts.push([...r.days].map((d) => DAY_SHORT[d - 1]).join(" "));
  return parts.join(", ");
}
function renderRounds() {
  const rounds = state.rounds || [];
  const late = rounds.filter((r) => r.late_minutes != null).length;
  state.lateRounds = late;
  updateGuardBadge();
  $("#roundList").innerHTML = rounds.length ? rounds.map((r) => {
    const last = r.last_run;
    const lastTxt = !last ? "Mai fatto" : last.ended_at
      ? `Ultimo ${whenShort(last.started_at)} · ${esc(last.guard_name)} · ${last.done}/${last.points} punti`
      : `In corso · ${esc(last.guard_name)} · ${last.done}/${last.points} punti`;
    const cust = r.account ? (state.accounts.find((a) => a.account === r.account) || {}).name || r.account : "";
    return `<li class="acc rnd${r.enabled ? "" : " off"}" data-round="${r.id}">
      <div class="acc-top"><div><h3>${esc(r.name)}</h3><p>${esc(cust ? cust + " · " : "")}${r.points.length} punti, ${esc(roundWhen(r))}</p></div>
        ${!r.enabled ? `<span class="pill closed">Sospeso</span>` : r.late_minutes != null ? `<span class="pill late">In ritardo di ${r.late_minutes} min</span>` : ""}</div>
      <div class="acc-foot"><span>${lastTxt}</span>${r.due_at && r.late_minutes == null ? `<span>Prossimo entro le ${esc(r.due_at.slice(11, 16))}</span>` : ""}</div>
    </li>`;
  }).join("") : `<li class="empty">Nessun giro ronda. Creane uno: scegli i punti da controllare e stampa i QR da attaccare sul posto.</li>`;
  const runs = state.runs || [];
  $("#runTable").innerHTML = runs.length ? `<thead><tr><th>Giro</th><th>Guardia</th><th>Inizio</th><th class="n">Durata</th><th class="n">Punti</th><th>Note</th></tr></thead><tbody>` +
    runs.map((x) => {
      const dur = x.ended_at ? fmtDur((new Date(x.ended_at) - new Date(x.started_at)) / 1000) : "in corso";
      const miss = x.ended_at && x.done < x.points;
      return `<tr><td>${esc(x.round_name)}</td><td>${esc(x.guard_name)}</td><td>${esc(fmtFull(x.started_at))}</td>
        <td class="n">${esc(dur)}</td><td class="n${miss ? " bad-txt" : ""}">${x.done}/${x.points}</td><td>${esc(x.note || "")}</td></tr>`;
    }).join("") + "</tbody>" : `<tbody><tr><td class="muted">Nessun giro fatto finora.</td></tr></tbody>`;
}

function pointRow(p = {}) {
  const tr = document.createElement("tr");
  if (p.id) tr.dataset.id = p.id;
  tr.innerHTML =
    cell("Nome del punto", `<input class="input" data-f="name" value="${esc(p.name)}" maxlength="120" placeholder="es. Cancello carraio" required>`) +
    cell("Latitudine", `<input class="input mono" data-f="lat" value="${esc(p.lat ?? "")}" inputmode="decimal" placeholder="—">`) +
    cell("Longitudine", `<input class="input mono" data-f="lon" value="${esc(p.lon ?? "")}" inputmode="decimal" placeholder="—">`) +
    cell("Distanza", `<input class="input mono" data-f="radius" value="${esc(p.radius ?? 150)}" inputmode="numeric">`) +
    cell("Note", `<input class="input" data-f="notes" value="${esc(p.notes)}" maxlength="500">`) +
    `<td><button type="button" class="rm" title="Togli il punto">✕</button></td>`;
  tr.querySelector(".rm").addEventListener("click", () => tr.remove());
  return tr;
}
function openRound(r) {
  state.editingRound = r || null;
  const f = $("#roundForm");
  f.reset();
  f.elements.account.innerHTML = `<option value="">— nessuno —</option>` +
    state.accounts.map((a) => `<option value="${esc(a.account)}">${esc(a.name || a.account)} (${esc(a.account)})</option>`).join("");
  for (const k of ["name", "account", "every_minutes", "max_minutes", "from_time", "to_time", "notes"]) f.elements[k].value = r ? r[k] ?? "" : f.elements[k].defaultValue;
  f.elements.enabled.checked = r ? !!r.enabled : true;
  const days = r && r.days ? r.days : "";
  $("#roundDays").innerHTML = `<span class="muted small">Giorni (nessuno = tutti):</span>` +
    DAY_SHORT.map((d, i) => `<label class="check"><input type="checkbox" data-day="${i + 1}"${days.includes(String(i + 1)) ? " checked" : ""}> ${d}</label>`).join("");
  const body = $("#pointRows");
  body.innerHTML = "";
  (r ? r.points : [{}]).forEach((p) => body.appendChild(pointRow(p)));
  $("#roundTitle").textContent = r ? `Giro «${r.name}»` : "Nuovo giro ronda";
  $("#roundDelete").classList.toggle("hidden", !r);
  $("#roundPrint").classList.toggle("hidden", !r);
  $("#roundErr").textContent = "";
  dlg("#roundEditor", true);
}
function roundValues() {
  const f = $("#roundForm"), num = (v) => (v === "" ? null : Number(String(v).replace(",", ".")));
  const points = [...$("#pointRows").querySelectorAll("tr")].map((tr) => {
    const v = (k) => tr.querySelector(`[data-f="${k}"]`).value.trim();
    return { id: tr.dataset.id ? Number(tr.dataset.id) : undefined, name: v("name"), lat: num(v("lat")), lon: num(v("lon")),
      radius: Number(v("radius")) || 150, notes: v("notes") };
  });
  return {
    name: f.elements.name.value.trim(), account: f.elements.account.value, notes: f.elements.notes.value.trim(),
    every_minutes: Number(f.elements.every_minutes.value) || 0, max_minutes: Number(f.elements.max_minutes.value) || 0,
    from_time: f.elements.from_time.value, to_time: f.elements.to_time.value, enabled: f.elements.enabled.checked,
    days: [...$("#roundDays").querySelectorAll("[data-day]:checked")].map((x) => x.dataset.day).join(""), points,
  };
}
async function saveRound(ev) {
  ev.preventDefault();
  const r = state.editingRound;
  try {
    const saved = await api(r ? `/api/rounds/${r.id}` : "/api/rounds", { method: r ? "PUT" : "POST", body: roundValues() });
    dlg("#roundEditor", false);
    toast(r ? "Giro salvato" : "Giro creato: ora stampa i QR dei punti");
    await loadRounds();
    if (!r && saved && saved.id) openRound(state.rounds.find((x) => x.id === saved.id) || saved);
  } catch (err) { $("#roundErr").textContent = err.message; }
}
async function deleteRound() {
  const r = state.editingRound;
  if (!r || !confirm(`Eliminare il giro «${r.name}»? I QR già attaccati non varranno più. I giri già fatti restano nello storico.`)) return;
  try { await api(`/api/rounds/${r.id}`, { method: "DELETE" }); dlg("#roundEditor", false); toast("Giro eliminato"); loadRounds(); }
  catch (err) { toast(err.message); }
}
async function printRoundQr() {
  const r = state.editingRound;
  if (!r) return;
  let d;
  try { d = await api(`/api/rounds/${r.id}/qr`); } catch (err) { toast(err.message); return; }
  $("#printQr").innerHTML = d.points.map((p) => `<figure class="qr-card">
      <figcaption><b>${esc(d.round)}</b><span>Punto ${p.position} · ${esc(p.name)}</span></figcaption>
      ${p.qr ? `<img src="${esc(p.qr)}" alt="QR del punto ${esc(p.name)}">` : ""}
      <code>${esc(p.code)}</code>
      <small>Inquadra con l'app Vegl-IO Guardie durante il giro</small>
    </figure>`).join("");
  // si stampa solo quando le immagini dei QR sono pronte, altrimenti i fogli possono uscire vuoti
  await Promise.all([...$("#printQr").querySelectorAll("img")].map((i) => i.decode().catch(() => {})));
  document.body.classList.add("print-qr");
  window.addEventListener("afterprint", () => document.body.classList.remove("print-qr"), { once: true });
  window.print();
}

const fmtDist = (m) => (m == null ? "" : m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1).replace(".", ",")} km`);

// distanze delle guardie dall'impianto dell'allarme aperto: le calcola il server (al massimo ogni 15 secondi)
function loadNearest(force) {
  const e = state.incident && state.incident.event;
  if (!e || state.nearestBusy) return;
  const n = state.nearest;
  if (!force && n && n.event === e.id && Date.now() - n.at < 15000) return;
  state.nearestBusy = true;
  api(`/api/events/${e.id}/nearest`)
    .then((d) => { state.nearest = { ...d, event: e.id, at: Date.now() }; })
    .catch(() => { state.nearest = { event: e.id, at: Date.now(), failed: true }; })
    .finally(() => {
      state.nearestBusy = false;
      const cur = state.incident && state.incident.event;
      if (cur && cur.id === e.id) renderGuardPick(ATTENTION.has(cur.category) && !cur.acked_at);
    });
}

// scelta della guardia nella scheda dell'allarme: dalla più vicina all'impianto, se si conoscono le posizioni
function renderGuardPick(open) {
  const box = $("#guardPick");
  const list = state.guards || [];
  const show = open && can("dispatch") && can("guards.manage") && list.length;
  box.classList.toggle("hidden", !show);
  if (!show) return;
  const n = state.nearest;
  const near = n && !n.failed && n.event === state.incident.event.id ? n : null;
  const info = new Map((near ? near.guards : []).map((x) => [x.id, x]));
  const rank = (g) => (g.shift ? (g.jobs.length || g.run ? 1 : 0) : 2);
  const sorted = near
    ? [...near.guards.map((x) => list.find((g) => g.id === x.id)).filter(Boolean), ...list.filter((g) => !info.has(g.id))]
    : list.slice().sort((a, b) => rank(a) - rank(b));
  const best = near && near.has_place ? near.guards.find((x) => x.eligible) : null;
  const head = !near ? "Manda l'intervento sul telefono di una guardia:"
    : !near.has_place ? "L'impianto non ha la posizione, quindi le guardie non si possono ordinare per distanza: scrivila nella scheda del cliente."
    : best ? "Guardie dalla più vicina all'impianto (distanza in linea d'aria):"
    : "Nessuna guardia libera con una posizione recente. Puoi comunque scegliere:";
  box.innerHTML = `<p class="muted small">${esc(head)}</p>` +
    (best ? `<button type="button" class="btn primary gp-best" data-guard="${best.id}">Manda alla più vicina: ${esc(best.name)}, ${esc(fmtDist(best.m))}</button>` : "") +
    sorted.map((g) => {
      const st = guardStatus(g);
      const x = info.get(g.id);
      const sub = x && x.m != null ? `${fmtDist(x.m)} · ${x.eligible ? st.txt : x.why}` : st.txt;
      return `<button type="button" class="gp gp-${st.cls}" data-guard="${g.id}"${g.shift ? "" : ` title="Fuori servizio: riceverà l'intervento quando apre l'app"`}>
        <span class="link-dot ${g.connected ? "ok" : ""}"></span><b>${esc(g.name)}</b><small>${esc(sub)}</small></button>`;
    }).join("");
  loadNearest(false);
}

/* ------------------------------------------------------------------ mappa di guardie e impianti */
// la mappa (mappa.js) si crea alla prima apertura della vista; i dati sono quelli di «Guardie» e «Impianti»
function openMap() {
  if (!state.mapCfg) {
    if (!can("guards.manage")) return;
    loadGuards().then(openMap).catch((e) => toast(e.message)); return; }
  if (!state.map) {
    const m = state.mapCfg || {};
    state.map = new TileMap($("#mapBox"), {
      map: m,
      onSelect: (id) => { state.mapSel = id; if (!id) state.mapTrack = null; renderMap(); },
      onFit: () => fitMap(true),
    });
  }
  loadGuards().then(() => { if (!state.mapFitted) fitMap(false); }).catch((e) => toast(e.message));
  clearInterval(state.mapTimer);
  // ogni 5 secondi ridisegna: l'età delle posizioni cambia anche se non arriva niente
  state.mapTimer = setInterval(() => { if (state.view === "map") renderMap(); else clearInterval(state.mapTimer); }, 5000);
  renderMap();
}

function mapGuards() {
  if (!state.guardPositions) return [];
  return (state.guards || []).filter((g) => g.position && g.position.lat != null && (g.shift || g.jobs?.length));
}
function mapSites() {
  return (state.customers || []).filter((c) => c.lat != null && c.lon != null && c.lat !== "" && c.lon !== "");
}
// impianti con un allarme da gestire (il più grave per primo)
function mapAlarms() {
  const by = new Map();
  for (const e of sortedPending()) if (!by.has(e.account)) by.set(e.account, e);
  return by;
}
const guardStale = (g) => (Date.now() - new Date(g.position.at)) / 1000 > Math.max(60, (state.guardEvery || 10) * 6);

function fitMap(always) {
  if (!state.map) return;
  const pts = mapGuards().map((g) => g.position);
  if ($("#mapSites").checked) pts.push(...mapSites().map((c) => ({ lat: Number(c.lat), lon: Number(c.lon) })));
  if (state.map.fit(pts, 16)) state.mapFitted = true;
  else if (always) toast("Ancora nessuna guardia o impianto con la posizione");
}

function renderMap() {
  if (!state.map || state.view !== "map") return;
  const guards = mapGuards(), alarms = mapAlarms();
  const sites = $("#mapSites").checked ? mapSites() : [];
  const markers = [], circles = [], lines = [];
  for (const c of sites) {
    const a = alarms.get(c.account);
    markers.push({ id: `c${c.id}`, lat: Number(c.lat), lon: Number(c.lon),
      cls: `mk-site${a ? " alarm" : ""}${c.status?.state === "offline" ? " offline" : ""}${state.mapSel === `c${c.id}` ? " sel" : ""}`,
      label: a || state.mapSel === `c${c.id}` ? c.name : "",
      title: `${c.name} (${c.account})${a ? ` · ${CAT_LABEL[a.category] || a.category}` : ""}` });
  }
  for (const g of guards) {
    const st = guardStatus(g), p = g.position, sel = state.mapSel === `g${g.id}`;
    const stale = guardStale(g);
    if (p.acc) circles.push({ lat: p.lat, lon: p.lon, m: p.acc, cls: `${st.cls}${stale ? " stale" : ""}` });
    markers.push({ id: `g${g.id}`, lat: p.lat, lon: p.lon,
      cls: `mk-guard g-${st.cls}${stale ? " stale" : ""}${sel ? " sel" : ""}`,
      label: initials(g.name), title: `${g.name} · ${st.txt} · posizione ${ago(p.at)}` });
  }
  const t = state.mapTrack;
  if (t && t.pts.length > 1) lines.push({ pts: t.pts.map((q) => [q.lat, q.lon]), cls: "track" });
  // segnaposto delle guardie sopra quelli degli impianti, quello selezionato sopra tutti
  markers.sort((a, b) => (a.id[0] === "g") - (b.id[0] === "g") || a.cls.includes(" sel") - b.cls.includes(" sel"));
  state.map.setLayers({ markers, circles, lines });
  renderMapSide(guards, alarms);
}

function renderMapSide(guards, alarms) {
  $("#mapGuards").innerHTML = guards.length ? guards.map((g) => {
    const st = guardStatus(g), p = g.position;
    return `<li><button type="button" class="map-row g-${st.cls}${state.mapSel === `g${g.id}` ? " sel" : ""}" data-sel="g${g.id}">
      <i class="dot"></i><b>${esc(g.name)}</b><span>${esc(st.txt)}</span>
      <small class="${guardStale(g) ? "warn-txt" : "muted"}">${esc(ago(p.at))}${p.acc ? ` · ±${Math.round(p.acc)} m` : ""}</small></button></li>`;
  }).join("") : `<li class="empty small">${state.guardPositions
    ? "Nessuna guardia in servizio con la posizione. La guardia la manda dall'app quando inizia il servizio."
    : "Le posizioni delle guardie sono visibili solo a chi segue tutti gli impianti."}</li>`;
  const missing = (state.customers || []).length - mapSites().length;
  $("#mapNote").textContent = missing > 0
    ? `${missing} ${missing === 1 ? "impianto non ha" : "impianti non hanno"} la posizione: aggiungila nella scheda dell'impianto (Latitudine e Longitudine) o arriva da sola quando una guardia segna «Sul posto».`
    : "";
  const info = $("#mapInfo"), sel = state.mapSel || "";
  const g = sel[0] === "g" && guards.find((x) => `g${x.id}` === sel);
  const c = sel[0] === "c" && (state.customers || []).find((x) => `c${x.id}` === sel);
  info.classList.toggle("hidden", !g && !c);
  if (g) {
    const st = guardStatus(g), p = g.position;
    info.innerHTML = `<h4>${esc(g.name)}</h4><p>${esc(st.txt)}</p>
      <p class="muted small">Posizione ${esc(ago(p.at))}${p.acc ? `, precisione ±${Math.round(p.acc)} m` : ""}${p.speed ? ` · ${Math.round(p.speed * 3.6)} km/h` : ""}${p.battery != null ? ` · batteria ${Math.round(p.battery)}%` : ""}</p>
      <div class="row-btns"><button type="button" class="btn small" data-mact="track">${state.mapTrack?.gid === g.id ? "Nascondi il percorso" : "Percorso delle ultime 2 ore"}</button>
      <button type="button" class="btn ghost small" data-mact="chat">Chat</button>
      <button type="button" class="btn ghost small" data-mact="center">Centra</button></div>`;
  } else if (c) {
    const a = alarms.get(c.account);
    info.innerHTML = `<h4>${esc(c.name)}</h4><p class="muted small">${esc([c.account, c.address, c.city].filter(Boolean).join(" · "))}</p>
      ${a ? `<p class="warn-txt">${esc(CAT_LABEL[a.category] || a.category)} · ${esc(a.description || "")}</p>` : `<p class="muted small">${esc(statusLine(c.status))}</p>`}
      <div class="row-btns">${a ? `<button type="button" class="btn primary small" data-mact="incident" data-ev="${a.id}">Gestisci l'allarme</button>` : ""}
      <button type="button" class="btn ghost small" data-mact="customer">Scheda dell'impianto</button></div>`;
  }
}

async function toggleTrack(g) {
  if (state.mapTrack?.gid === g.id) { state.mapTrack = null; renderMap(); return; }
  const since = new Date(Date.now() - 2 * 3600e3).toISOString().slice(0, 19);
  const d = await api(`/api/guards/${g.id}/track?since=${encodeURIComponent(since)}`);
  state.mapTrack = { gid: g.id, pts: d.points || [] };
  if (state.mapTrack.pts.length < 2) toast("Nessun percorso nelle ultime 2 ore");
  renderMap();
}

// posizione nuova di una guardia dal canale in tempo reale
function onGuardPos(msg) {
  const t = state.mapTrack;
  if (t && t.gid === msg.user_id && msg.pos) t.pts.push(msg.pos);
  if (state.view === "map" && !state.mapRaf) {
    state.mapRaf = requestAnimationFrame(() => { state.mapRaf = 0; renderMap(); });
  }
}

$("#mapSites").addEventListener("change", renderMap);
$("#mapGuards").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-sel]");
  if (!b) return;
  state.mapSel = b.dataset.sel;
  const g = mapGuards().find((x) => `g${x.id}` === state.mapSel);
  if (g) state.map.setView(g.position.lat, g.position.lon, Math.max(state.map.z, 15));
  renderMap();
});
$("#mapInfo").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-mact]");
  if (!b) return;
  const id = Number((state.mapSel || "").slice(1));
  const g = (state.guards || []).find((x) => x.id === id);
  const act = b.dataset.mact;
  if (act === "track" && g) toggleTrack(g).catch((e) => toast(e.message));
  else if (act === "chat" && g) openChat(g.id);
  else if (act === "center" && g?.position) state.map.setView(g.position.lat, g.position.lon, Math.max(state.map.z, 16));
  else if (act === "incident") openIncident(Number(b.dataset.ev));
  else if (act === "customer") openCustomer(id);
});

/* ------------------------------------------------------------------ turni delle guardie */
// settimana da lunedì a domenica, ora locale della sala; il server tiene tutto in UTC
function weekStart(d = new Date()) {
  const x = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  x.setDate(x.getDate() - ((x.getDay() + 6) % 7));
  return x;
}
const addDays = (d, n) => { const x = new Date(d); x.setDate(x.getDate() + n); return x; };
const dayKey = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

async function loadRota() {
  if (!can("guards.manage")) return;
  if (!state.rotaWeek) state.rotaWeek = weekStart();
  const from = state.rotaWeek, to = addDays(from, 7);
  const d = await api(`/api/rota?from=${encodeURIComponent(from.toISOString())}&to=${encodeURIComponent(to.toISOString())}`);
  state.rota = d.shifts || [];
  state.rotaGuards = d.guards || [];
  renderRota();
}
let rotaTimer = null;
function scheduleRota() { clearTimeout(rotaTimer); rotaTimer = setTimeout(() => { if (state.view === "rota") loadRota().catch(() => {}); }, 500); }

function rotaStatus(r) {
  if (!r.sent_at) return ["draft", "Da inviare", "Non ancora inviato alla guardia"];
  if (r.seen_at) return ["seen", "Visto", `Inviato ${whenShort(r.sent_at)}, visto dalla guardia ${whenShort(r.seen_at)}`];
  return ["sent", "Inviato", `Inviato ${whenShort(r.sent_at)}, la guardia non l'ha ancora aperto`];
}
// confronto con il servizio fatto davvero (per i turni già iniziati)
function rotaActual(r) {
  const start = new Date(r.start_at), now = Date.now();
  if (start > now) return "";
  if (r.actual) {
    const late = (new Date(r.actual.started_at) - start) / 60000;
    return `<small class="${late > 10 ? "warn-txt" : "ok-txt"}">Iniziato alle ${esc(hhmm(r.actual.started_at))}${late > 10 ? `, ${Math.round(late)} min dopo` : ""}</small>`;
  }
  return now - start > 15 * 60000 ? `<small class="err-txt">Servizio non iniziato</small>` : "";
}

function renderRota() {
  const from = state.rotaWeek, days = [...Array(7)].map((_, i) => addDays(from, i));
  const last = days[6];
  $("#rotaWeek").textContent = from.getMonth() === last.getMonth()
    ? `${from.getDate()}–${last.getDate()} ${last.toLocaleDateString("it-IT", { month: "long", year: "numeric" })}`
    : `${from.toLocaleDateString("it-IT", { day: "numeric", month: "short" })} – ${last.toLocaleDateString("it-IT", { day: "numeric", month: "short", year: "numeric" })}`;
  const drafts = state.rota.filter((r) => !r.sent_at && new Date(r.end_at) > Date.now()).length;
  const send = $("#rotaSend");
  send.textContent = drafts ? `Invia i turni (${drafts})` : "Tutti i turni inviati";
  send.disabled = !drafts;
  $("#rotaCopy").disabled = !state.rota.length;
  const guards = [...state.rotaGuards];
  for (const r of state.rota) if (!guards.some((g) => g.id === r.user_id)) guards.push({ id: r.user_id, name: r.name });
  const today = dayKey(new Date());
  const head = `<thead><tr><th>Guardia</th>${days.map((d) => `<th class="${dayKey(d) === today ? "today" : ""}">
    ${esc(d.toLocaleDateString("it-IT", { weekday: "short" }))} <b>${d.getDate()}</b></th>`).join("")}</tr></thead>`;
  const rows = guards.map((g) => {
    const mine = state.rota.filter((r) => r.user_id === g.id);
    const hours = mine.reduce((h, r) => h + (new Date(r.end_at) - new Date(r.start_at)) / 3600e3, 0);
    return `<tr><th scope="row">${esc(g.name)}${hours ? `<small>${Math.round(hours * 10) / 10} ore</small>` : ""}</th>${days.map((d) => {
      const k = dayKey(d);
      const chips = mine.filter((r) => dayKey(new Date(r.start_at)) === k).map((r) => {
        const [cls, txt, long] = rotaStatus(r);
        return `<button type="button" class="rchip ${cls}" data-rid="${r.id}" title="${esc(long)}">
          <b>${esc(hhmm(r.start_at))}–${esc(hhmm(r.end_at))}</b>${r.place ? `<span>${esc(r.place)}</span>` : ""}
          <small class="rst">${esc(txt)}</small>${rotaActual(r)}</button>`;
      }).join("");
      return `<td class="${k === today ? "today" : ""}" data-gid="${g.id}" data-day="${k}">${chips}
        <button type="button" class="radd" data-gid="${g.id}" data-day="${k}" aria-label="Nuovo turno per ${esc(g.name)}, ${esc(d.toLocaleDateString("it-IT", { weekday: "long", day: "numeric" }))}">+</button></td>`;
    }).join("")}</tr>`;
  }).join("");
  $("#rotaTable").innerHTML = head + `<tbody>${rows || `<tr><td colspan="8" class="empty">Nessuna guardia. Crea gli utenti delle guardie in Gestione › Utenti, nel gruppo «Guardie».</td></tr>`}</tbody>`;
}

function openRota(r, gid, day) {
  const f = $("#rotaForm");
  f.reset();
  state.rotaEditing = r || null;
  f.user_id.innerHTML = state.rotaGuards.map((g) => `<option value="${g.id}">${esc(g.name)}</option>`).join("");
  if (r) {
    const s = new Date(r.start_at);
    f.user_id.value = r.user_id;
    f.day.value = dayKey(s);
    f.from.value = hhmm(r.start_at);
    f.to.value = hhmm(r.end_at);
    f.place.value = r.place || "";
    f.notes.value = r.notes || "";
    const [, , long] = rotaStatus(r);
    $("#rotaState").textContent = r.sent_at ? `${long}. Se lo cambi, va inviato di nuovo.` : "Non ancora inviato alla guardia.";
  } else {
    f.user_id.value = gid || (state.rotaGuards[0] || {}).id || "";
    f.day.value = day || dayKey(new Date());
    f.from.value = "06:00"; f.to.value = "14:00";
    $("#rotaState").textContent = "La guardia lo vede sull'app quando premi «Invia i turni».";
  }
  $("#rotaTitle").textContent = r ? "Modifica turno" : "Nuovo turno";
  $("#rotaDelete").classList.toggle("hidden", !r);
  $("#rotaErr").textContent = "";
  rotaNightHint();
  dlg("#rotaEditor", true);
  f.from.focus();
}
function rotaTimes() {
  const f = $("#rotaForm");
  const start = new Date(`${f.day.value}T${f.from.value}`);
  let end = new Date(`${f.day.value}T${f.to.value}`);
  if (end <= start) end = addDays(end, 1);           // 22–6: finisce il giorno dopo
  return [start, end];
}
function rotaNightHint() {
  const f = $("#rotaForm");
  $("#rotaNight").classList.toggle("hidden", !(f.from.value && f.to.value && f.to.value <= f.from.value));
}

$("#rotaTable").addEventListener("click", (ev) => {
  const c = ev.target.closest("[data-rid]");
  if (c) return openRota(state.rota.find((r) => r.id === Number(c.dataset.rid)));
  const a = ev.target.closest("[data-day]");
  if (a) openRota(null, Number(a.dataset.gid), a.dataset.day);
});
$("#rotaPrev").addEventListener("click", () => { state.rotaWeek = addDays(state.rotaWeek, -7); loadRota().catch((e) => toast(e.message)); });
$("#rotaNext").addEventListener("click", () => { state.rotaWeek = addDays(state.rotaWeek, 7); loadRota().catch((e) => toast(e.message)); });
$("#rotaToday").addEventListener("click", () => { state.rotaWeek = weekStart(); loadRota().catch((e) => toast(e.message)); });
$("#rotaForm").addEventListener("input", rotaNightHint);
$("#rotaForm").querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
  const [a, z] = b.dataset.preset.split("-");
  $("#rotaForm").from.value = a; $("#rotaForm").to.value = z;
  rotaNightHint();
}));
$("#rotaCancel").addEventListener("click", () => dlg("#rotaEditor", false));
$("#rotaEditor").addEventListener("click", (ev) => { if (ev.target === $("#rotaEditor")) dlg("#rotaEditor", false); });
$("#rotaForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target, r = state.rotaEditing;
  const [start, end] = rotaTimes();
  const body = { user_id: Number(f.user_id.value), start: start.toISOString(), end: end.toISOString(),
    place: f.place.value, notes: f.notes.value };
  try {
    const saved = await api(r ? `/api/rota/${r.id}` : "/api/rota", { method: r ? "PUT" : "POST", body });
    dlg("#rotaEditor", false);
    toast(r && r.sent_at && !saved.sent_at ? "Turno cambiato: invialo di nuovo alla guardia" : "Turno salvato");
    loadRota();
  } catch (e) { $("#rotaErr").textContent = e.message; }
});
$("#rotaDelete").addEventListener("click", async () => {
  const r = state.rotaEditing;
  if (!r || !confirm(r.sent_at ? "Eliminare il turno? La guardia lo vedrà sparire dall'app." : "Eliminare il turno?")) return;
  try { await api(`/api/rota/${r.id}`, { method: "DELETE" }); dlg("#rotaEditor", false); toast("Turno eliminato"); loadRota(); }
  catch (e) { $("#rotaErr").textContent = e.message; }
});
$("#rotaSend").addEventListener("click", async () => {
  const from = state.rotaWeek, to = addDays(from, 7);
  try {
    const d = await api("/api/rota/send", { method: "POST", body: { from: from.toISOString(), to: to.toISOString() } });
    toast(d.sent ? `Inviati ${d.sent} turni a ${d.guards.join(", ")}` : "Nessun turno da inviare");
    loadRota();
  } catch (e) { toast(e.message); }
});
$("#rotaCopy").addEventListener("click", async () => {
  if (!confirm("Copiare i turni di questa settimana nella settimana dopo?\nQuelli che si sovrappongono a turni già presenti restano fuori. Le copie sono da inviare.")) return;
  const from = state.rotaWeek, to = addDays(from, 7);
  try {
    const d = await api("/api/rota/copy", { method: "POST", body: { from: from.toISOString(), to: to.toISOString() } });
    toast(`${d.copied} turni copiati${d.skipped ? `, ${d.skipped} saltati perché già occupati` : ""}`);
    state.rotaWeek = to;
    loadRota();
  } catch (e) { toast(e.message); }
});

function showView(name) {
  if (!document.getElementById("view-" + name)) name = "home";
  state.view = name;
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.view === name));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
  const [title, sub] = VIEW_INFO[name] || ["", ""];
  $("#viewTitle").textContent = title;
  $("#viewSub").textContent = sub;
  if (name === "home") { renderHome(); renderCalendar(); }
  if (name === "admin") showSub(sessionStorage.getItem("sub") || "users");
  if (name === "report" && !$("#repList").children.length) runReport();
  if (name === "map") openMap();
  if (name === "rota") loadRota().catch((e) => toast(e.message));
  if (name === "guards") { loadGuards().catch((e) => toast(e.message)); loadRounds().catch((e) => toast(e.message)); }
  sessionStorage.setItem("view", name);
}

document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
document.querySelectorAll(".subtab").forEach((b) => b.addEventListener("click", () => showSub(b.dataset.sub)));
document.querySelectorAll("[data-go]").forEach((el) => el.addEventListener("click", () => {
  if (el.dataset.filter !== undefined) goCustomers(el.dataset.filter); else showView(el.dataset.go);
}));
$("#homeDisp").addEventListener("click", (ev) => {
  const li = ev.target.closest("[data-ev]");
  if (li) openIncident(Number(li.dataset.ev));
});
$("#homeNotices").addEventListener("click", (ev) => {
  const c = ev.target.closest("[data-cid]");
  if (c) openCustomer(Number(c.dataset.cid));
});
document.querySelectorAll(".seg-toggle button").forEach((b) => b.addEventListener("click", () => {
  state.statRange = b.dataset.range;
  document.querySelectorAll(".seg-toggle button").forEach((x) => x.classList.toggle("on", x === b));
  renderStats();
}));
document.querySelectorAll(".feed-tabs button").forEach((b) => b.addEventListener("click", () => { state.feed = b.dataset.feed; renderFeed(); }));
$("#feedList").addEventListener("click", async (ev) => {
  const del = ev.target.closest("[data-del]"), open = ev.target.closest("[data-ev]");
  if (open) openIncident(Number(open.dataset.ev));
  if (del && confirm("Togliere questa nota dal diario?")) {
    try { await api(`/api/journal/${del.dataset.del}`, { method: "DELETE" }); } catch (err) { toast(err.message); }
  }
});
$("#journalForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const i = ev.target.elements.text;
  const text = i.value.trim();
  if (!text) return;
  try { await api("/api/journal", { method: "POST", body: { text } }); i.value = ""; } catch (err) { toast(err.message); }
});
$("#calDays").addEventListener("click", (ev) => {
  const d = ev.target.closest("[data-d]");
  if (d) { state.cal.sel = d.dataset.d; renderCalendar(); }
});
$("#calInfo").addEventListener("click", (ev) => {
  const r = ev.target.closest("[data-rep]");
  if (r) reportForDay(r.dataset.rep);
});
for (const [id, delta] of [["#calPrev", -7], ["#calNext", 7]]) {
  $(id).addEventListener("click", () => {
    const s = new Date(state.cal.start); s.setDate(s.getDate() + delta);
    state.cal.start = s;
    loadCalendar();
  });
}

$("#ackAll").addEventListener("click", ackAll);
$("#alertOpen").addEventListener("click", () => {
  const id = state.alertQueue.pop();
  if (id) openIncident(id);
});
$("#alertLater").addEventListener("click", () => {
  state.alertQueue = [];
  state.snoozeUntil = Date.now() + 60000;   // silenzio per un minuto
  showNextAlert(); updateSound();
});
$("#incBack").addEventListener("click", closeIncident);
$("#incTake").addEventListener("click", takeIncident);
$("#incCloseBtn").addEventListener("click", () => {
  const f = $("#incClose");
  f.classList.toggle("hidden");
  if (!f.classList.contains("hidden")) f.elements.outcome.focus();
});
$("#incCloseCancel").addEventListener("click", () => $("#incClose").classList.add("hidden"));
$("#incClose").addEventListener("submit", closeIncidentWithOutcome);
$("#incNoteForm").addEventListener("submit", (ev) => {
  ev.preventDefault();
  const i = ev.target.elements.text;
  addNote(i.value.trim());
  i.value = "";
});
$("#incQuick").innerHTML = QUICK_NOTES.map((q) => `<button type="button">${esc(q)}</button>`).join("");
$("#incQuick").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => addNote(b.textContent)));
$("#incDispatchForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const i = ev.target.elements.patrol;
  const patrol = i.value.trim();
  if (!patrol) { toast("Scrivi o scegli la pattuglia"); i.focus(); return; }
  try {
    await api(`/api/events/${state.incident.event.id}/dispatch`, { method: "POST", body: { patrol } });
    i.value = "";
    toast(`${patrol} inviata`);
  } catch (err) { toast(err.message); }
});
$("#guardPick").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-guard]");
  if (!b || b.disabled) return;
  const g = (state.guards || []).find((x) => x.id === Number(b.dataset.guard));
  if (g && g.jobs.length && !confirm(`${g.name} sta già seguendo un intervento. Mandare anche questo?`)) return;
  b.disabled = true;
  try {
    await api(`/api/events/${state.incident.event.id}/dispatch`, { method: "POST", body: { guard_id: Number(b.dataset.guard) } });
    toast(`Intervento mandato a ${g ? g.name : "la guardia"}`);
  } catch (err) { toast(err.message); }
  b.disabled = false;
});
$("#incDispatches").addEventListener("click", async (ev) => {
  const arr = ev.target.closest("[data-arr]"), end = ev.target.closest("[data-end]");
  try {
    if (arr) await api(`/api/dispatches/${arr.dataset.arr}/arrive`, { method: "POST" });
    if (end) {
      const report = prompt("Com'è andato l'intervento? (cosa ha trovato la pattuglia)", "");
      if (report === null) return;
      await api(`/api/dispatches/${end.dataset.end}/end`, { method: "POST", body: { report } });
    }
  } catch (err) { toast(err.message); }
});
$("#more").addEventListener("click", async () => {
  const last = state.all[state.all.length - 1];
  if (!last) return;
  const acc = state.logAccount ? `&account=${encodeURIComponent(state.logAccount)}` : "";
  const older = await api(`/api/events?limit=200&before=${last.id}${acc}`);
  state.all.push(...older);
  renderAll();
  if (!older.length) $("#more").disabled = true;
});
$("#logFilter").addEventListener("change", (e) => { state.logAccount = e.target.value; loadLog(); });
$("#custSearch").addEventListener("input", renderCustomers);
$("#custFilter").addEventListener("change", renderCustomers);
$("#custNew").addEventListener("click", () => openCustomer(null));
$("#custCancel").addEventListener("click", closeCustomer);
$("#custForm").addEventListener("submit", saveCustomer);
// posizione incollata da una mappa («44.0605, 12.5605») nel campo della latitudine: si divide nei due campi
$("#custForm").elements.lat.addEventListener("input", (ev) => {
  const m = ev.target.value.match(/^\s*(-?\d{1,2}\.\d+)\s*[,;\s]\s*(-?\d{1,3}\.\d+)\s*$/);
  if (m) { ev.target.value = m[1]; $("#custForm").elements.lon.value = m[2]; }
});
// posizione: da dove viene (calcolata, scritta a mano, GPS della guardia) e ricerca dall'indirizzo
const POS_SOURCE = { auto: "calcolata dall'indirizzo", manual: "scritta a mano", guard: "presa dal GPS della guardia sul posto" };
function renderPosInfo(c) {
  const src = c && c.lat != null ? (POS_SOURCE[c.pos_source] || "scritta a mano") : "";
  const approx = c && c.pos_source === "auto" && String(c.pos_label || "").startsWith("approssimata");
  $("#custPosInfo").textContent = !c || c.lat == null
    ? (c && c.address && c.city ? "Posizione non ancora calcolata." : "")
    : `Posizione ${src}${approx ? " (approssimata: controllala sulla mappa)" : ""}.`;
  $("#custGeo").classList.toggle("hidden", !can("customers.edit"));
}
async function findPosition() {
  const f = $("#custForm");
  const address = f.elements.address.value.trim(), city = f.elements.city.value.trim();
  if (!address || !city) { toast("Scrivi prima indirizzo e città"); return; }
  const btn = $("#custGeo");
  btn.disabled = true;
  try {
    const r = await api("/api/geocode", { method: "POST", body: { address, city } });
    f.elements.lat.value = r.lat;
    f.elements.lon.value = r.lon;
    state.geoFound = { lat: String(r.lat), lon: String(r.lon), label: (r.approx ? "approssimata: " : "") + r.label };
    $("#custPosInfo").textContent = `Trovata: ${r.label}${r.approx ? " (approssimata: controllala sulla mappa)" : ""}. Salva per tenerla. © OpenStreetMap`;
  } catch (err) { toast(err.message); } finally { btn.disabled = false; }
}
$("#custGeo").addEventListener("click", findPosition);
$("#custDelete").addEventListener("click", deleteCustomer);
$("#noticeAdd").addEventListener("click", addNotice);
$("#noticeText").addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); addNotice(); } });
$("#custNotices").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-nid]");
  if (!b || !confirm("Togliere questo avviso?")) return;
  try { await api(`/api/notices/${b.dataset.nid}`, { method: "DELETE" }); toast("Avviso tolto"); } catch (err) { toast(err.message); }
});
$("#schedRows").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-clear]");
  if (b) b.closest("tr").querySelectorAll("input").forEach((i) => { i.value = ""; });
});
$("#schedCopy").addEventListener("click", () => {
  const rows = [...$("#schedRows").querySelectorAll("tr")];
  const src = [...rows[0].querySelectorAll("input")].map((i) => i.value);
  rows.slice(1, 5).forEach((tr) => tr.querySelectorAll("input").forEach((i, k) => { i.value = src[k]; }));
});
$("#zoneAdd").addEventListener("click", () => {
  const tr = zoneRow({ number: String(nextNumber($("#zoneRows"))) });
  $("#zoneRows").appendChild(tr);
  tr.querySelector('[data-f="name"]').focus();
});
$("#zoneBulk").addEventListener("click", () => {
  const n = parseInt(prompt("Quante zone vuoi aggiungere?", "8") || "0", 10);
  if (!(n > 0 && n <= 256)) return;
  const start = nextNumber($("#zoneRows"));
  for (let i = 0; i < n; i++) $("#zoneRows").appendChild(zoneRow({ number: String(start + i) }));
});
$("#puAdd").addEventListener("click", () => {
  const tr = puRow({ number: String(nextNumber($("#puRows"))) });
  $("#puRows").appendChild(tr);
  tr.querySelector('[data-f="name"]').focus();
});
$("#partAdd").addEventListener("click", () => {
  const tr = partRow({ number: String(nextNumber($("#partRows"))) });
  $("#partRows").appendChild(tr);
  refreshPartList();
  tr.querySelector('[data-f="name"]').focus();
});
$("#logSearch").addEventListener("input", renderAll);
$("#logAlarms").addEventListener("change", renderAll);
$("#ctAdd").addEventListener("click", () => {
  const tr = ctRow();
  $("#ctRows").appendChild(tr);
  tr.querySelector('[data-f="name"]').focus();
});
$("#repForm").addEventListener("submit", runReport);
$("#repCsv").addEventListener("click", () => { location.href = `/api/report.csv?${repParams()}`; });
$("#repPrint").addEventListener("click", () => window.print());
$("#userBtn").addEventListener("click", openMe);
$("#meClose").addEventListener("click", () => $("#meSheet").classList.add("hidden"));
$("#mfaBarBtn").addEventListener("click", () => { openMe(); $("#tfaBox").scrollIntoView({ block: "center" }); });
$("#meForm").addEventListener("submit", changePassword);
$("#logout").addEventListener("click", logout);
$("#railOut").addEventListener("click", () => { if (confirm("Uscire dalla centrale?")) logout(); });
$("#mute").addEventListener("click", () => setMuted(!state.muted));
$("#voice").addEventListener("click", () => setVoice(!state.voice));
$("#theme").addEventListener("click", () => setTheme(state.theme === "dark" ? "light" : "dark"));
$("#swSound").addEventListener("change", (e) => setMuted(!e.target.checked));
$("#swVoice").addEventListener("change", (e) => setVoice(e.target.checked));
$("#swDark").addEventListener("change", (e) => setTheme(e.target.checked ? "dark" : "light"));
for (const id of ["#userEditor", "#meSheet", "#roundEditor"]) {
  $(id).addEventListener("click", (ev) => { if (ev.target === $(id)) $(id).classList.add("hidden"); });
}
document.addEventListener("keydown", (ev) => {
  if (ev.key !== "Escape") return;
  if (!$("#chatSheet").classList.contains("hidden")) return closeChat();
  for (const id of ["#userEditor", "#meSheet", "#roundEditor", "#rotaEditor"]) if (!$(id).classList.contains("hidden")) return $(id).classList.add("hidden");
  if (!$("#custEditor").classList.contains("hidden")) return closeCustomer();
  if (!$("#incident").classList.contains("hidden")) return closeIncident();
});
document.addEventListener("pointerdown", () => { try { sound.ctx = sound.ctx || new AudioContext(); sound.ctx.resume(); } catch {} }, { once: true });
window.addEventListener("hashchange", () => {
  if (/^#ev=\d+$/.test(location.hash)) { openFromUrl(location.hash); history.replaceState(null, "", location.pathname); }
});
if (false && window.isSecureContext) {
  navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => {});
  // tocco su una notifica push con l'app già aperta
  navigator.serviceWorker.addEventListener("message", (ev) => {
    if (ev.data && ev.data.type === "open") openFromUrl(ev.data.url);
  });
  pushSubscription().then((s) => { state.pushOn = !!s; });
}

/* ------------------------------------------------------------------ app per PC (Windows, Mac, Linux) */
// Chrome ed Edge propongono l'installazione: la teniamo per il pulsante "Installa app" in alto
let installPrompt = null;
document.documentElement.classList.toggle("standalone", isStandalone());
window.addEventListener("beforeinstallprompt", (ev) => {
  ev.preventDefault();
  installPrompt = ev;
  $("#installBtn").classList.remove("hidden");
});
window.addEventListener("appinstalled", () => {
  installPrompt = null;
  $("#installBtn").classList.add("hidden");
  toast("App installata: la trovi nel menu Start e puoi fissarla sulla barra delle applicazioni");
});
$("#installBtn").addEventListener("click", async () => {
  if (!installPrompt) return;
  installPrompt.prompt();
  const { outcome } = await installPrompt.userChoice;
  if (outcome === "accepted") $("#installBtn").classList.add("hidden");
  installPrompt = null;
});
// l'app installata riaperta da una scorciatoia: va sulla vista richiesta invece di aprire un'altra finestra
if ("launchQueue" in window) {
  window.launchQueue.setConsumer((p) => {
    if (!p || !p.targetURL || !state.me) return;
    const u = new URL(p.targetURL);
    const v = u.searchParams.get("vista");
    if (v) showView(v);
    if (/^#ev=\d+$/.test(u.hash)) openFromUrl(u.hash);
  });
}

// tasti rapidi per chi lavora al PC: Alt+1…7 schede, Alt+A prossimo allarme, Alt+M audio, F2 cerca impianto
const VIEW_KEYS = ["home", "pending", "all", "customers", "guards", "report", "admin"];
window.addEventListener("keydown", (ev) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement && document.activeElement.tagName);
  if (ev.altKey && !ev.ctrlKey && !ev.metaKey) {
    const n = Number(ev.key);
    if (n >= 1 && n <= VIEW_KEYS.length) {
      const tab = document.querySelector(`.tab[data-view="${VIEW_KEYS[n - 1]}"]`);
      if (tab && !tab.classList.contains("hidden")) {
        ev.preventDefault();
        if (!$("#incident").classList.contains("hidden")) closeIncident();
        showView(VIEW_KEYS[n - 1]);
      }
      return;
    }
    const k = ev.key.toLowerCase();
    if (k === "a") {
      ev.preventDefault();
      const next = sortedPending().find((e) => !e.taken_by) || sortedPending()[0];
      if (next) openIncident(next.id); else toast("Nessun allarme aperto");
    } else if (k === "m") {
      ev.preventDefault();
      setMuted(!state.muted);
      toast(state.muted ? "Audio spento" : "Audio acceso");
    }
    return;
  }
  if (ev.key === "F2" && !typing) {
    ev.preventDefault();
    showView("customers");
    const s = document.querySelector("#view-customers input[type=search], #view-customers input");
    if (s) s.focus();
  }
});

function tick() {
  const now = new Date();
  $("#clock").textContent = now.toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" });
  $("#dateTxt").textContent = now.toLocaleDateString("it-IT", { weekday: "long", day: "numeric", month: "long" });
}
setInterval(tick, 5000); tick();
setInterval(() => { renderCustomers(); if (state.editing) renderCustLive(); }, 60000);   // aggiorna "x min fa"
setInterval(() => { loadDashboard(); loadCalendar(); }, 300000);
setMuted(state.muted);
$("#voice").classList.toggle("on", state.voice);
setTheme(state.theme);

(async () => {
  try {
    [state.me] = await Promise.all([api("/api/me"), api("/api/meta").then((m) => {
      state.outcomesAll = m.outcomes;
      CAT_LABEL = { ...CAT_LABEL, ...m.categories };
      if (Array.isArray(m.days) && m.days.length === 7) state.days = m.days;
      state.centerName = m.center_name || "";
      if (state.centerName) VIEW_INFO.home[1] = state.centerName;
      setPatrols(m.patrols);
      state.meta = m;
    })]);
  } catch { return; }
  state.outcomes = state.outcomesAll;   // nelle liste mostra anche "chiuso in blocco"
  $("#incOutcome").innerHTML = `<option value="">— scegli —</option>` +
    Object.entries(state.outcomesAll).filter(([k]) => k !== "bulk").map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join("");
  const name = state.me.full_name || state.me.username;
  $("#meName").textContent = name;
  for (const id of ["#meAv", "#meAv2"]) {
    $(id).textContent = initials(name);
    $(id).classList.add(avColor(state.me.username));
  }
  applyPerms();
  state.permissions = state.meta.permissions || [];
  state.pwMin = 12;
  renderNodeBar(state.meta.node);
  if (state.me.mfa_required) showMfaRequired();
  initReport();
  if (can("settings")) api("/api/version").then((v) => $("#verDot").classList.toggle("hidden", v.update.status !== "update")).catch(() => {});
  // ?vista=... arriva dalle scorciatoie dell'app installata (menu Start / barra delle applicazioni)
  const wanted = new URLSearchParams(location.search).get("vista");
  if (wanted) history.replaceState(null, "", location.pathname + location.hash);
  showView(wanted || sessionStorage.getItem("view") || "home");
  keepAwake();
  connect();
})();
