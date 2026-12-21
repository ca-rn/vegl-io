"use strict";
document.documentElement.dataset.theme = localStorage.getItem("theme") === "light" ? "light" : "dark";
const $ = (s) => document.querySelector(s);
const err = $("#err");
let ticket = "";

// nome della centrale e avviso all'accesso (impostati in Gestione)
fetch("/api/brand").then((r) => r.json()).then((b) => {
  if (b.center_name) {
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

function step(id) {
  document.querySelectorAll(".login-step").forEach((el) => el.classList.toggle("hidden", el.id !== id));
  err.textContent = "";
  const first = document.querySelector(`#${id} input`);
  if (first) { first.value = ""; first.focus(); }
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

function done(d) {
  if (d.recovery_codes && d.recovery_codes.length) {
    $("#codes").innerHTML = d.recovery_codes.map((c) => `<li><code>${c}</code></li>`).join("");
    step("recovery");
    return;
  }
  location.href = "/";
}

$("#login").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  busy(f, true);
  err.textContent = "";
  try {
    const d = await post("/api/login", { username: f.username.value, password: f.password.value });
    if (d.need_2fa) { ticket = d.ticket; step("code"); return; }
    if (d.setup_2fa) {
      ticket = d.ticket;
      const s = await post("/api/login/2fa/setup", { ticket });
      $("#qr").innerHTML = s.qr || "";
      $("#qr").classList.toggle("hidden", !s.qr);
      $("#secret").textContent = s.secret.replace(/(.{4})/g, "$1 ").trim();
      step("setup");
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

for (const id of ["#code", "#setup"]) {
  $(id).addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.target;
    busy(f, true);
    try {
      done(await post("/api/login/2fa", { ticket, code: f.code.value.trim() }));
    } catch (ex) {
      err.textContent = ex.message;
      f.code.select();
      if (/rifai l'accesso|scadut/i.test(ex.message)) setTimeout(() => step("login"), 1500);
    } finally {
      busy(f, false);
    }
  });
}
document.querySelectorAll("[data-back]").forEach((b) => b.addEventListener("click", () => { ticket = ""; step("login"); }));
$("#goOn").addEventListener("click", () => { location.href = "/"; });
$("#copyCodes").addEventListener("click", async () => {
  const txt = [...document.querySelectorAll("#codes code")].map((c) => c.textContent).join("\n");
  try { await navigator.clipboard.writeText(txt); $("#copyCodes").textContent = "Copiati"; } catch { /* copia a mano */ }
});
