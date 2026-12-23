/* Demo di Vegl-IO senza server: risponde al posto della centrale con i dati registrati da tools/pages_demo.py.
   Gli allarmi si possono prendere in carico e chiudere, il diario funziona, ogni tanto arriva un allarme nuovo.
   Nulla viene salvato: ricaricando la pagina si riparte da capo. */
(function () {
  "use strict";
  const snap = window.VEGLIO_DEMO;
  if (!snap) return;
  if (/[?&]foto/.test(location.search)) document.documentElement.classList.add("foto");   // immagini per il README, senza avviso

  /* --- sposta tutte le date in avanti, come se la registrazione fosse appena avvenuta --- */
  const shift = Date.now() - Date.parse(snap.recorded_at);
  const dayShift = Math.round(shift / 86400000);
  const pad = (n) => String(n).padStart(2, "0");
  const localIso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  const reTs = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$/;
  const reDay = /^\d{4}-\d{2}-\d{2}$/;
  function move(v) {
    if (typeof v === "string") {
      if (reTs.test(v)) {
        const hasTz = /(Z|[+-]\d{2}:?\d{2})$/.test(v);
        const d = new Date(Date.parse(v) + shift);
        return hasTz ? d.toISOString().replace(".000Z", "+00:00") : localIso(d);
      }
      if (reDay.test(v) && dayShift) {
        const d = new Date(v + "T12:00:00");
        d.setDate(d.getDate() + dayShift);
        return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
      }
      return v;
    }
    if (Array.isArray(v)) return v.map(move);
    if (v && typeof v === "object") { const o = {}; for (const k in v) o[k] = move(v[k]); return o; }
    return v;
  }
  const G = move(snap.get);
  const details = move(snap.events || {});
  const customers = move(snap.customers || {});
  const now = () => new Date().toISOString().replace(/\.\d+Z$/, "+00:00");
  const ME = (G["/api/me"] && G["/api/me"].username) || "demo";

  /* --- eventi vivi: un'unica copia, aggiornata da prese in carico e chiusure --- */
  const events = new Map();
  for (const e of G["/api/events"] || []) events.set(e.id, e);
  for (const id in details) events.set(Number(id), Object.assign(events.get(Number(id)) || {}, details[id].event));
  for (const id in details) details[id].event = events.get(Number(id));
  let nextId = Math.max(0, ...events.keys()) + 1, nextNote = 1, nextJournal = 1000;
  let journal = (G["/api/journal"] || (G["/api/dashboard"] || {}).journal || []).slice();

  /* --- finto collegamento in tempo reale --- */
  const sockets = new Set();
  const send = (msg) => sockets.forEach((s) => { try { s.onmessage && s.onmessage({ data: JSON.stringify(msg) }); } catch (e) { console.error(e); } });
  class DemoSocket {
    constructor() { this.readyState = 0; sockets.add(this); setTimeout(() => { this.readyState = 1; this.onopen && this.onopen({}); }, 150); }
    send() {}
    close() { sockets.delete(this); }
  }
  DemoSocket.CONNECTING = 0; DemoSocket.OPEN = 1; DemoSocket.CLOSING = 2; DemoSocket.CLOSED = 3;
  window.WebSocket = DemoSocket;

  /* --- risposte --- */
  const json = (data, status = 200) => Promise.resolve(new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }));
  const deny = () => json({ error: "Nella demo questa modifica non si può salvare: installa Vegl-IO per provarla davvero." }, 403);
  const ATT = new Set(["alarm", "fire", "panic", "tamper", "schedule", "fault"]);
  const sorted = () => [...events.values()].sort((a, b) => b.id - a.id);
  const pending = () => sorted().filter((e) => !e.acked_at && ATT.has(e.category) && !e.in_test);

  /* --- la demo viene registrata in pochi secondi: qui gli eventi si distribuiscono sulle ultime ore
         e qualche allarme risulta già preso in carico o chiuso da un collega, come in un turno vero --- */
  (function realistic() {
    const iso = (ms) => new Date(ms).toISOString().replace(/\.\d+Z$/, "+00:00");
    const list = [...events.values()].sort((a, b) => b.id - a.id);
    let t = Date.now() - 70 * 1000;
    list.forEach((e, i) => { e.received_at = iso(t); t -= (3 + ((i * 7) % 11)) * 60 * 1000; });
    // il sollecito resta solo sull'allarme che aspetta da più tempo, come succederebbe davvero
    list.forEach((e) => { e.escalated_at = null; });
    const al = list.filter((e) => ATT.has(e.category) && !e.acked_at && !e.in_test);
    for (const i of [2, 4]) {
      const e = al[i];
      if (e) { e.taken_by = "laura"; e.taken_at = iso(Date.parse(e.received_at) + 50 * 1000); }
    }
    const c = al[al.length - 1];
    if (c && al.length > 5) {
      Object.assign(c, { taken_by: "laura", taken_at: iso(Date.parse(c.received_at) + 40 * 1000),
        acked_at: iso(Date.parse(c.received_at) + 6 * 60 * 1000), acked_by: "laura", outcome: "false" });
    }
    const late = al.filter((e) => !e.taken_by).slice(-1)[0];
    if (late) late.escalated_at = iso(Date.parse(late.received_at) + 5 * 60 * 1000);
    if (!journal.length) {
      journal.push({ id: nextJournal++, at: iso(Date.now() - 95 * 60 * 1000), user: "laura",
        text: "Villa Rossi: i proprietari sono via fino al 6 gennaio, le chiavi le ha il vicino al civico 12." });
    }
  })();

  function synoptic() {
    const s = JSON.parse(JSON.stringify(G["/api/synoptic"] || { items: [], recent: [] }));
    for (const it of s.items || []) {
      if (!Array.isArray(it.alarms)) continue;
      it.alarms = it.alarms.filter((a) => { const e = events.get(a.id); return !e || !e.acked_at; })
        .map((a) => { const e = events.get(a.id); return e ? Object.assign(a, { taken_by: e.taken_by, taken_at: e.taken_at }) : a; });
    }
    return s;
  }

  // i numeri di oggi si contano sugli eventi della demo, così restano giusti a qualunque ora la si apra
  function today() {
    const t0 = new Date(); t0.setHours(0, 0, 0, 0);
    const evs = [...events.values()].filter((e) => new Date(e.received_at) >= t0);
    const al = evs.filter((e) => ATT.has(e.category) && !e.in_test);
    const base = (G["/api/dashboard"] || {}).today || {};
    return Object.assign({}, base, { events: evs.length, alarms: al.length, closed: al.filter((e) => e.acked_at).length });
  }
  let nextChat = 900000;
  function addNote(id, kind, text) {
    const n = { id: nextNote++, event_id: id, at: now(), user: ME, kind, text };
    if (details[id]) details[id].notes = (details[id].notes || []).concat(n);
    return n;
  }

  function route(method, url, body) {
    const u = new URL(url, location.href);
    const p = u.pathname.replace(/^.*?(\/api\/)/, "/api/");
    const q = u.searchParams;
    let m;
    if (method === "GET") {
      if (p === "/api/events") {
        if (q.get("before")) return json([]);
        if (q.get("unacked")) return json(pending());
        const acc = q.get("account");
        return json(sorted().filter((e) => !acc || e.account === acc).slice(0, Number(q.get("limit") || 200)));
      }
      if ((m = p.match(/^\/api\/events\/(\d+)$/))) return details[m[1]] ? json(details[m[1]]) : json({ error: "Evento non trovato" }, 404);
      if ((m = p.match(/^\/api\/customers\/(\d+)$/))) return customers[m[1]] ? json(customers[m[1]]) : json({ error: "Cliente non trovato" }, 404);
      if (p === "/api/synoptic") return json(synoptic());
      if (p === "/api/journal") return json(journal);
      if (p === "/api/dashboard") return json(Object.assign({}, G["/api/dashboard"], { journal, today: today(), now: now() }));
      if (G[p] !== undefined) return json(G[p]);
      return json({ error: "Non disponibile nella demo" }, 404);
    }
    if (p === "/api/login" || p === "/api/logout") return json({ ok: true });
    if ((m = p.match(/^\/api\/events\/(\d+)\/take$/))) {
      const e = events.get(Number(m[1]));
      if (!e) return json({ error: "Evento non trovato" }, 404);
      if (!e.acked_at) { e.taken_at = now(); e.taken_by = ME; addNote(e.id, "take", "Preso in carico"); }
      send({ type: "update", events: [e] });
      return json(e);
    }
    if ((m = p.match(/^\/api\/events\/(\d+)\/close$/)) || p === "/api/ack_all") {
      const list = m ? [events.get(Number(m[1]))].filter((e) => e && !e.acked_at) : sorted().filter((e) => !e.acked_at);
      if (m && !(body && body.outcome)) return json({ error: "Scegli l'esito" }, 400);
      const outcome = m ? body.outcome : "bulk";
      for (const e of list) {
        Object.assign(e, { acked_at: now(), acked_by: ME, outcome, taken_at: e.taken_at || now(), taken_by: e.taken_by || ME });
        addNote(e.id, "close", "Chiuso" + (body && body.note ? " — " + body.note : ""));
      }
      send({ type: "update", events: list });
      return json({ ok: true, ids: list.map((e) => e.id) });
    }
    if ((m = p.match(/^\/api\/events\/(\d+)\/notes$/))) {
      const n = addNote(Number(m[1]), "note", String((body && body.text) || ""));
      send({ type: "note", note: n });
      return json(n);
    }
    /* chat con le guardie: il messaggio arriva e la guardia risponde dopo qualche secondo */
    if ((m = p.match(/^\/api\/guards\/(\d+)\/chat(\/read)?$/))) {
      const gid = Number(m[1]);
      const key = `/api/guards/${gid}/chat`;
      const box = G[key] || (G[key] = { messages: [] });
      const guard = ((G["/api/guards"] || {}).guards || []).find((x) => x.id === gid);
      if (m[2]) { if (guard) guard.unread = 0; send({ type: "chat", guard_id: gid, read: "sala" }); return json({ ok: true }); }
      const text = String((body && body.text) || "").trim();
      if (!text) return json({ error: "Scrivi un messaggio" }, 400);
      const msg = { id: nextChat++, guard_id: gid, from_guard: false, author: ME, text, at: now(), created_at: now(), read_at: null, photo: "", site: "" };
      box.messages.push(msg);
      if (guard) guard.unread = 0;
      setTimeout(() => {
        msg.read_at = now();
        send({ type: "chat", guard_id: gid, read: "guard" });
        const r = { id: nextChat++, guard_id: gid, from_guard: true, author: guard ? guard.name : "Guardia", text: "Ricevuto, vado a controllare.", at: now(), created_at: now(), read_at: null, photo: "", site: "" };
        box.messages.push(r);
        send({ type: "chat", guard_id: gid, message: r });
      }, 6000);
      return json(msg);
    }
    if (p === "/api/journal" && method === "POST") {
      const j = { id: nextJournal++, at: now(), user: ME, text: String((body && body.text) || "") };
      journal = [j].concat(journal);
      send({ type: "journal", entry: j });
      return json(j);
    }
    if ((m = p.match(/^\/api\/journal\/(\d+)$/)) && method === "DELETE") {
      journal = journal.filter((j) => j.id !== Number(m[1]));
      send({ type: "journal_deleted", id: Number(m[1]) });
      return json({ ok: true });
    }
    return deny();
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const url = typeof input === "string" ? input : input.url;
    if (!/(^|\/)api\//.test(url)) return realFetch(input, init);
    const method = ((init && init.method) || "GET").toUpperCase();
    let body = null;
    try { body = init && init.body ? JSON.parse(init.body) : null; } catch (e) { body = null; }
    return route(method, url, body);
  };

  /* --- ogni tanto arriva un allarme nuovo, copiato da quelli registrati --- */
  const models = [...events.values()].filter((e) => ATT.has(e.category) && !e.in_test && details[e.id]);
  let arrived = 0;
  function arrive() {
    if (!models.length || arrived >= 8) return;
    arrived++;
    const src = models[Math.floor(Math.random() * models.length)];
    const e = Object.assign({}, src, { id: nextId++, received_at: now(), panel_time: now(), acked_at: null, acked_by: null, taken_at: null, taken_by: null, outcome: null, escalated_at: null });
    events.set(e.id, e);
    details[e.id] = Object.assign({}, details[src.id], { event: e, notes: [], dispatches: [] });
    send({ type: "event", event: e });
    setTimeout(arrive, 70000 + Math.random() * 40000);
  }
  setTimeout(arrive, 35000);
})();
