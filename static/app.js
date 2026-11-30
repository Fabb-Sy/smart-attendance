"use strict";

const byId = id => document.getElementById(id);
const dayInput = byId("date");
const searchInput = byId("search");
const register = byId("register");
const dateFormat = new Intl.DateTimeFormat("id-ID", {
  dateStyle: "full", timeZone: "Asia/Jakarta",
});
const dayParts = new Intl.DateTimeFormat("en-CA", {
  year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Asia/Jakarta",
});
let filters;
let page = 1;
let logRequest = 0;
let usersRequest = 0;

function today() {
  const parts = Object.fromEntries(dayParts.formatToParts().map(({ type, value }) => [type, value]));
  return [parts.year, parts.month, parts.day].join("-");
}

function message(id, text, error = false) {
  const element = byId(id);
  element.textContent = text;
  element.classList.toggle("error", error);
}

async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.pesan || "Permintaan gagal.");
  return data;
}

function participantRow(person) {
  const row = document.createElement("tr");
  const name = row.insertCell();
  const detail = document.createElement("small");
  detail.textContent = person.nim;
  name.append(person.nama, detail);
  return row;
}

async function loadLogs() {
  const id = ++logRequest;
  const params = new URLSearchParams(filters);
  const day = filters.date;
  byId("export").removeAttribute("href");
  byId("day-label").textContent = dateFormat.format(new Date(day + "T00:00:00+07:00"));
  byId("log-table").hidden = true;
  byId("pagination").hidden = true;
  for (const key of ["hadir", "masuk", "keluar"]) byId(key).textContent = "—";
  message("log-message", "Memuat riwayat…");
  try {
    const data = await request("/api/logs?" + new URLSearchParams({ ...filters, page }));
    if (id !== logRequest) return;
    for (const [key, value] of Object.entries(data.stats)) byId(key).textContent = value;
    const rows = data.logs.map(log => {
      const row = participantRow(log);
      row.insertCell().textContent = log.scanned_at.slice(11, 19);
      const badge = document.createElement("span");
      badge.className = "badge " + log.status.toLowerCase();
      badge.textContent = log.status;
      row.insertCell().append(badge);
      return row;
    });
    byId("log-rows").replaceChildren(...rows);
    byId("log-table").hidden = rows.length === 0;
    message("log-message", rows.length ? "" : "Belum ada tap untuk filter ini.");
    const pages = Math.ceil(data.total / 25);
    byId("pagination").hidden = pages <= 1;
    byId("previous").disabled = page <= 1;
    byId("next").disabled = page >= pages;
    byId("page-label").textContent = `${page} / ${pages}`;
    byId("export").href = "/api/export?" + params;
  } catch (error) {
    if (id === logRequest) message("log-message", error.message, true);
  }
}

async function loadUsers() {
  const id = ++usersRequest;
  byId("user-table").hidden = true;
  message("users-message", "Memuat kartu…");
  try {
    const { users } = await request("/api/users");
    if (id !== usersRequest) return;
    const rows = document.createDocumentFragment();
    for (const user of users) {
      const row = participantRow(user);
      const card = row.insertCell();
      if (user.rfid_uid) {
        card.textContent = user.rfid_uid;
      } else {
        const pair = document.createElement("button");
        pair.type = "button";
        pair.className = "secondary";
        pair.textContent = "Pasang kartu";
        pair.setAttribute("aria-label", "Pasang kartu untuk " + user.nama);
        pair.addEventListener("click", () => {
          if (!register.querySelector("[type=submit]").disabled) setPairing(user);
        });
        card.append(pair);
      }
      rows.append(row);
    }
    byId("user-rows").replaceChildren(rows);
    byId("user-table").hidden = users.length === 0;
    message("users-message", users.length ? "" : "Belum ada peserta terdaftar.");
  } catch (error) {
    if (id === usersRequest) message("users-message", error.message, true);
  }
}

function setPairing(user = null) {
  const fields = register.elements;
  register.reset();
  fields.nama.readOnly = fields.nim.readOnly = Boolean(user);
  fields.nama.value = user?.nama ?? "";
  fields.nim.value = user?.nim ?? "";
  byId("register-title").textContent = user ? "Pasang kartu peserta" : "Daftarkan kartu";
  byId("cancel-pair").hidden = !user;
  message("register-message", "");
  if (user) fields.rfid_uid.focus();
}

byId("cancel-pair").addEventListener("click", () => {
  setPairing();
  register.elements.nama.focus();
});

function applyFilters() {
  filters = { date: dayInput.value, q: searchInput.value.trim() };
  page = 1;
  loadLogs();
}

for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => {
    const view = button.dataset.view;
    document.querySelector("[aria-current]").removeAttribute("aria-current");
    button.setAttribute("aria-current", "page");
    byId("attendance").hidden = view !== "attendance";
    byId("cards").hidden = view !== "cards";
    if (view === "cards") loadUsers();
    else loadLogs();
  });
}
byId("filters").addEventListener("submit", event => {
  event.preventDefault();
  applyFilters();
});
byId("today").addEventListener("click", () => {
  dayInput.value = today();
  searchInput.value = "";
  applyFilters();
});
byId("previous").addEventListener("click", () => { page -= 1; loadLogs(); });
byId("next").addEventListener("click", () => { page += 1; loadLogs(); });
register.addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = event.submitter;
  const cancel = byId("cancel-pair");
  const pairing = form.elements.nim.readOnly;
  const data = Object.fromEntries(new FormData(form));
  submit.disabled = cancel.disabled = true;
  message("register-message", "Menyimpan kartu…");
  try {
    await request(pairing ? "/api/users/card" : "/api/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    setPairing();
    message("register-message", pairing ? "Kartu berhasil dipasangkan." : "Kartu berhasil didaftarkan.");
    loadUsers();
  } catch (error) {
    message("register-message", error.message, true);
  } finally {
    submit.disabled = cancel.disabled = false;
  }
});

dayInput.value = today();
applyFilters();
