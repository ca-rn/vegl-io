"use strict";
document.documentElement.dataset.theme = localStorage.getItem("theme") === "light" ? "light" : "dark";
const $ = (s) => document.querySelector(s);
const err = $("#err");
let ticket = "";
let centerName = "Vegl-IO";

// nome della centrale e avviso all'accesso (impostati in Gestione)
fetch("/api/brand").then((r) => r.json()).then((b) => {
  if (b.center_name) {
    centerName = b.center_name;
    $("#centerName").textContent = b.center_name;
    document.title = `Accesso · ${b.center_name}`;
  }
  if (b.banner) {
    $("#banner").textContent = b.banner;
    $("#banner").classList.remove("hidden");
  }
}).catch(() => {});

const q = new URLSearchParams(location.search);
if (q.get("monitor") === "scaduto") {
  $("#notice").textContent = "Il link per abbinare questo monitor è scaduto o è già stato usato: chiedine uno nuovo all'amministratore.";
  $("#notice").classList.remove("hidden");
  history.replaceState(null, "", "/login");
}

// telefono o tablet: il QR non si può inquadrare con lo stesso schermo, meglio aprire l'app direttamente
const touch = matchMedia("(pointer: coarse)").matches;

function step(id) {
  document.querySelectorAll(".login-step").forEach((el) => el.classList.toggle("hidden", el.id !== id));
  // la prima attivazione usa un riquadro più largo e mostra a che punto si è
  const wizard = id === "setup" || id === "recovery";
  $("#card").classList.toggle("wide", wizard);
  $("#mfaSteps").classList.toggle("hidden", !wizard);
  document.querySelectorAll("#mfaSteps li[data-s]").forEach((li) => {
    li.classList.toggle("now", li.dataset.s === id);
    li.classList.toggle("done", id === "recovery" && li.dataset.s === "setup");
  });
  err.textContent = "";
  const first = document.querySelector(`#${id} input:not([type=checkbox])`);
  if (first) { first.value = ""; if (!(touch && id === "setup")) first.focus(); }
}

async function post(path, body) {
  const r = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "siaip" },
    body: JSON.stringify(body),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "Accesso non riuscito");
  return d;
}

function busy(form, on) {
  form.querySelectorAll("button").forEach((b) => { b.disabled = on; });
}

function flash(btn, text) {
  const was = btn.textContent;
  btn.textContent = text;
  setTimeout(() => { btn.textContent = was; }, 1600);
}

async function copy(text, btn) {
  try { await navigator.clipboard.writeText(text); flash(btn, "Copiato"); } catch { /* si copia a mano */ }
}

let codes = [];
function done(d) {
  if (d.recovery_codes && d.recovery_codes.length) {
    codes = d.recovery_codes;
    $("#codes").innerHTML = "";
    for (const c of codes) {
      const li = document.createElement("li");
      li.innerHTML = "<code></code>";
      li.firstChild.textContent = c;
      $("#codes").append(li);
    }
    step("recovery");
    return;
  }
  location.href = "/";
}

function showSetup(s) {
  const img = $("#qrImg");
  if (s.qr) img.src = s.qr;
  $("#qrTile").classList.toggle("hidden", !s.qr || touch);
  $("#secret").textContent = s.secret.replace(/(.{4})/g, "$1 ").trim();
  $("#openApp").href = s.uri;
  // nome con cui la voce compare nell'app (Centrale:utente)
  try { $("#acctName").textContent = decodeURIComponent(s.uri.split("/totp/")[1].split("?")[0]); } catch { /* resta Vegl-IO */ }
  const [title, help, keyTitle, open] = touch
    ? ["Aggiungi Vegl-IO all'app", "Tocca il pulsante qui sotto: l'app di autenticazione si apre e salva la voce. Se non succede nulla, inserisci la chiave a mano.",
      "Inserisci la chiave a mano", false]
    : !s.qr
      ? ["Inserisci la chiave nell'app", "Nell'app scegli «Inserisci chiave» o «Inserisci un codice» e scrivi la chiave qui sotto.",
        "Chiave da inserire nell'app", true]
      : ["Inquadra il codice QR", "Nell'app tocca «+» o «Aggiungi account», poi inquadra il riquadro.",
        "Non riesci a inquadrarlo? Inserisci la chiave a mano", false];
  $("#scanTitle").textContent = title;
  $("#scanHelp").textContent = help;
  $("#keyTitle").textContent = keyTitle;
  $(".manual-key").open = open;
  $("#openApp").classList.toggle("hidden", !touch);
  $("#setup").classList.toggle("no-qr", !s.qr || touch);
  step("setup");
}

$("#login").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  busy(f, true);
  err.textContent = "";
  try {
    const d = await post("/api/login", { username: f.username.value, password: f.password.value });
    if (d.need_2fa) { ticket = d.ticket; step("code"); showFallback(d.fallback || []); return; }
    if (d.setup_2fa) {
      ticket = d.ticket;
      showSetup(await post("/api/login/2fa/setup", { ticket }));
      return;
    }
    done(d);
  } catch (ex) {
    err.textContent = ex.message === "Failed to fetch" ? "Server non raggiungibile" : ex.message;
    f.password.value = "";
    f.password.focus();
  } finally {
    busy(f, false);
  }
});

// codice di riserva per email, SMS o WhatsApp, se l'amministratore lo permette e l'utente ha un recapito
const FB_LABEL = { email: "per email", sms: "per SMS", whatsapp: "su WhatsApp" };
function showFallback(list) {
  $("#fallback").classList.toggle("hidden", !list.length);
  $("#fallbackMsg").textContent = "";
  $("#fallbackBtns").replaceChildren(...list.map((c) => {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "btn ghost small";
    b.textContent = `Mandami un codice ${FB_LABEL[c.channel] || c.channel} (${c.to})`;
    b.addEventListener("click", () => askCode(c.channel, b));
    return b;
  }));
}
async function askCode(channel, btn) {
  btn.disabled = true;
  err.textContent = "";
  try {
    const r = await post("/api/login/2fa/send", { ticket, channel });
    $("#fallbackMsg").textContent = `${r.message}. Scrivilo qui sopra.`;
    $("#code").code.focus();
  } catch (ex) {
    err.textContent = ex.message;
    if (/rifai l'accesso|scadut/i.test(ex.message)) setTimeout(() => step("login"), 1500);
  } finally {
    setTimeout(() => { btn.disabled = false; }, 30000);
  }
}

async function sendCode(f) {
  if (f.dataset.sending) return;
  f.dataset.sending = "1";
  busy(f, true);
  try {
    done(await post("/api/login/2fa", { ticket, code: f.code.value.trim() }));
  } catch (ex) {
    err.textContent = ex.message;
    f.code.select();
    if (/rifai l'accesso|scadut/i.test(ex.message)) setTimeout(() => step("login"), 1500);
  } finally {
    delete f.dataset.sending;
    busy(f, false);
  }
}

for (const id of ["#code", "#rcode", "#setup"]) {
  const f = $(id);
  f.addEventListener("submit", (e) => { e.preventDefault(); sendCode(f); });
}
// le 6 cifre: solo numeri, e appena sono complete si verifica da solo
for (const id of ["#code", "#setup"]) {
  const f = $(id);
  f.code.addEventListener("input", () => {
    const v = f.code.value.replace(/\D/g, "").slice(0, 6);
    if (v !== f.code.value) f.code.value = v;
    err.textContent = "";
    if (v.length === 6) sendCode(f);
  });
}

document.querySelectorAll("[data-back]").forEach((b) => b.addEventListener("click", () => { ticket = ""; step("login"); }));
$("#useRecovery").addEventListener("click", () => step("rcode"));
$("#usePhone").addEventListener("click", () => step("code"));
$("#copyKey").addEventListener("click", (e) => copy($("#secret").textContent.replace(/\s/g, ""), e.target));

const codesText = () => `Codici di recupero di ${centerName}\n`
  + "Ognuno vale una volta sola, al posto del codice del telefono.\n\n" + codes.join("\n") + "\n";
$("#copyCodes").addEventListener("click", (e) => copy(codes.join("\n"), e.target));
$("#saveCodes").addEventListener("click", () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([codesText()], { type: "text/plain" }));
  a.download = "veglio-codici-recupero.txt";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
});
$("#printCodes").addEventListener("click", () => window.print());
$("#savedOk").addEventListener("change", (e) => { $("#goOn").disabled = !e.target.checked; });
$("#goOn").addEventListener("click", () => { location.href = "/"; });
