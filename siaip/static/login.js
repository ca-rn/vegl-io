"use strict";
document.documentElement.dataset.theme = localStorage.getItem("theme") === "light" ? "light" : "dark";
const form = document.getElementById("login");
const err = document.getElementById("err");
// il nome della centrale che usa Veglio (impostato in Gestione)
fetch("/api/brand").then((r) => r.json()).then((b) => {
  if (b.center_name) {
    document.getElementById("centerName").textContent = b.center_name;
    document.title = `Accesso · ${b.center_name}`;
  }
}).catch(() => {});
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  err.textContent = "";
  const btn = form.querySelector("button");
  btn.disabled = true;
  try {
    const r = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Requested-With": "siaip" },
      body: JSON.stringify({ username: form.username.value, password: form.password.value }),
    });
    if (r.ok) { location.href = "/"; return; }
    const d = await r.json().catch(() => ({}));
    err.textContent = d.error || "Accesso non riuscito";
    form.password.value = "";
    form.password.focus();
  } catch {
    err.textContent = "Server non raggiungibile";
  } finally {
    btn.disabled = false;
  }
});
