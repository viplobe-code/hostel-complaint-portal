const byId = (id) => document.getElementById(id);
const STATUSES = ["Open", "In progress", "Closed"];
const NEXT_STATUS = { Open: "In progress", "In progress": "Closed" };
const STATUS_COLORS = { Open: "#c27a00", "In progress": "#155dfc", Closed: "#00a63e" };
const STATUS_LABELS = { Open: "Open", "In progress": "In Progress", Closed: "Resolved" };

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || `Request failed (${response.status})`);
  return body;
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

function statusBadge(status) {
  const kind = status === "Closed" ? "closed" : status === "In progress" ? "progress" : "open";
  return element("span", `badge badge-${kind}`, STATUS_LABELS[status] || status);
}

// SQLite stores CURRENT_TIMESTAMP in UTC without a zone marker; show it in local time.
function formatDate(raw) {
  const date = new Date(`${raw.replace(" ", "T")}Z`);
  if (Number.isNaN(date.getTime())) return raw;
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

// "Optional extra": how long a ticket has been (or was) open.
function daysLabel(ticket) {
  const days = ticket.days_open;
  if (days === null || days === undefined) return "Resolved";
  const span = days === 0 ? "less than a day" : `${days} day${days === 1 ? "" : "s"}`;
  return ticket.status === "Closed" ? `Resolved in ${span}` : `Open for ${span}`;
}

let toastTimer;
function toast(message, isError = false) {
  const node = byId("toast");
  node.replaceChildren(icon(isError ? "alert" : "check"), element("span", "", message));
  node.className = `toast${isError ? " error" : ""}`;
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 3500);
}

/* ---------- Shared ---------- */
async function checkConnection() {
  const indicator = byId("live-indicator");
  try {
    await api("/api/db-check");
    indicator.className = "status online";
    indicator.lastElementChild.textContent = "System online";
  } catch {
    indicator.className = "status offline";
    indicator.lastElementChild.textContent = "Offline";
  }
}

const role = document.body.dataset.role;

function countByStatus(tickets) {
  const report = { Open: 0, "In progress": 0, Closed: 0 };
  for (const ticket of tickets) report[ticket.status] += 1;
  return report;
}

function showStats(report) {
  const total = STATUSES.reduce((sum, status) => sum + report[status], 0);
  if (byId("stat-total")) {
    byId("stat-total").textContent = total;
    byId("stat-open").textContent = report.Open;
    byId("stat-progress").textContent = report["In progress"];
    byId("stat-closed").textContent = report.Closed;
  }
}

// Wardens: the global report (also feeds the tab badge). Students have no access to it.
async function loadStats() {
  if (role !== "warden") return null;
  const report = await api("/api/reports/status");
  const total = STATUSES.reduce((sum, status) => sum + report[status], 0);
  const active = report.Open + report["In progress"];
  const badge = byId("open-count");
  if (badge) {
    badge.textContent = active;
    badge.title = `${active} unresolved complaint${active === 1 ? "" : "s"}`;
    badge.hidden = active === 0;
  }
  if (byId("stat-total")) {
    byId("stat-total").textContent = total;
    byId("stat-open").textContent = report.Open;
    byId("stat-progress").textContent = report["In progress"];
    byId("stat-closed").textContent = report.Closed;
  }
  return report;
}

async function loadCategoryOptions(select, placeholder, labelFn = (c) => c.name) {
  const categories = await api("/api/categories");
  select.replaceChildren(new Option(placeholder, ""));
  for (const category of categories) select.add(new Option(labelFn(category), category.cat_id));
  return categories;
}

/* ---------- Complaint card (Home + View Complaints) ---------- */
function complaintCard(ticket, { onAdvance } = {}) {
  const card = element("article", "card complaint");
  card.dataset.ticketId = ticket.ticket_id;

  const top = element("div", "complaint-top");
  const heading = element("div");
  const title = element("a", "complaint-title", `Ticket #${ticket.ticket_id}`);
  title.href = `/track?id=${ticket.ticket_id}`;
  heading.append(title);
  top.append(heading, statusBadge(ticket.status));

  const category = element("span", "badge badge-category", ticket.category);
  const desc = element("p", "complaint-desc", ticket.description);
  desc.title = ticket.description;

  const meta = element("div", "meta");
  const who = element("span"); who.append(icon("user"), ticket.student_name);
  const room = element("span"); room.append(icon("pin"), `Room ${ticket.room_no}`);
  const when = element("span"); when.append(icon("calendar"), formatDate(ticket.raised_at));
  const age = element("span", "age"); age.append(icon("clock"), daysLabel(ticket));
  meta.append(who, room, when, age);

  const foot = element("div", "complaint-foot");
  foot.append(element("span", "", `Handled by ${ticket.handler}`));
  const next = NEXT_STATUS[ticket.status];
  if (onAdvance && next) {
    const button = element("button", "btn btn-outline btn-sm", `Move to ${STATUS_LABELS[next]}`);
    button.type = "button";
    button.addEventListener("click", () => onAdvance(ticket, next, button));
    foot.append(button);
  } else if (!next) {
    const done = element("span", "resolved-note"); done.append(icon("check"), "Resolved");
    foot.append(done);
  }

  card.append(top, category, desc, meta, foot);
  return card;
}

/* ---------- Student home: only this student's complaints ---------- */
async function initHome() {
  const list = byId("recent-list");
  try {
    const tickets = (await api("/api/my/tickets")).reverse();
    showStats(countByStatus(tickets));
    list.replaceChildren(...(tickets.length
      ? tickets.map((t) => complaintCard(t))
      : [element("div", "card empty", "You haven't submitted any complaints yet.")]));
  } catch (error) {
    list.replaceChildren(element("div", "card empty", error.message));
  }
}

/* ---------- Submit complaint ---------- */
function initRaise() {
  loadStats().catch(() => {});
  const form = byId("complaint-form");
  const message = byId("submit-message");
  loadCategoryOptions(byId("category-select"), "Select complaint category", (c) => `${c.name} — ${c.handler}`)
    .catch((error) => {
      message.className = "feedback error";
      message.textContent = `Could not load categories: ${error.message}`;
    });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button[type=submit]");
    message.className = "feedback";
    message.textContent = "";
    button.disabled = true;
    const payload = Object.fromEntries(new FormData(form).entries());
    payload.cat_id = Number(payload.cat_id);
    try {
      const result = await api("/api/tickets", { method: "POST", body: JSON.stringify(payload) });
      toast("Complaint submitted successfully!");
      message.replaceChildren(`Your ticket number is #${result.ticket_id}. `);
      const link = element("a", "", "Track it →");
      link.href = `/track?id=${result.ticket_id}`;
      message.append(link);
      form.reset();
      loadStats().catch(() => {});
    } catch (error) {
      message.className = "feedback error";
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}

/* ---------- Track ---------- */
function renderTicket(container, ticket) {
  container.className = "ticket-result";
  const head = element("div", "ticket-head");
  const titleBox = element("div");
  titleBox.append(element("h3", "", `Ticket #${ticket.ticket_id}`));
  const badges = element("div", "ticket-badges");
  badges.append(statusBadge(ticket.status), element("span", "badge badge-category", ticket.category));
  head.append(titleBox, badges);

  const stepper = element("ol", "stepper");
  const currentIndex = STATUSES.indexOf(ticket.status);
  STATUSES.forEach((status, index) => {
    const step = element("li");
    if (index <= currentIndex) step.classList.add("done");
    if (index === currentIndex) step.classList.add("current");
    step.append(element("span", "node", index <= currentIndex ? "✓" : ""), element("span", "", STATUS_LABELS[status]));
    stepper.append(step);
  });

  const details = element("dl", "detail-list");
  for (const [label, value] of [
    ["Student", ticket.student_name], ["Room", ticket.room_no],
    ["Handled by", ticket.handler], ["Submitted", formatDate(ticket.raised_at)],
    ["Time open", daysLabel(ticket)],
    ...(ticket.closed_at ? [["Resolved on", formatDate(ticket.closed_at)]] : []),
  ]) {
    const item = element("div");
    item.append(element("dt", "", label), element("dd", "", value));
    details.append(item);
  }

  container.replaceChildren(head, stepper, element("p", "complaint-desc description", ticket.description), details);
}

async function trackTicket(ticketNumber) {
  const result = byId("ticket-result");
  result.className = "ticket-result empty";
  result.textContent = "Looking up ticket…";
  try {
    renderTicket(result, await api(`/api/tickets/${encodeURIComponent(ticketNumber)}`));
    history.replaceState(null, "", `?id=${encodeURIComponent(ticketNumber)}`);
  } catch (error) {
    result.className = "ticket-result empty";
    result.textContent = error.message;
  }
}

function initTrack() {
  loadStats().catch(() => {});
  const input = byId("ticket-number");
  byId("track-form").addEventListener("submit", (event) => {
    event.preventDefault();
    trackTicket(input.value);
  });
  const fromUrl = new URLSearchParams(location.search).get("id");
  if (fromUrl && /^\d+$/.test(fromUrl)) {
    input.value = fromUrl;
    trackTicket(fromUrl);
  }
}

/* ---------- View complaints (warden) ---------- */
let allTickets = [];

function renderTicketList(highlightId) {
  const list = byId("ticket-list");
  const query = byId("search").value.trim().toLowerCase();
  const status = byId("status-filter").value;
  const categoryId = byId("category-filter").value;
  const categoryName = categoryId ? byId("category-filter").selectedOptions[0].textContent : "";
  const newestFirst = byId("sort-order").value === "newest";

  const shown = allTickets
    .filter((t) => !status || t.status === status)
    .filter((t) => !categoryName || t.category === categoryName)
    .filter((t) => !query || [`#${t.ticket_id}`, t.student_name, t.room_no, t.description, t.category]
      .some((field) => String(field).toLowerCase().includes(query)))
    .sort((a, b) => (newestFirst ? b.ticket_id - a.ticket_id : a.ticket_id - b.ticket_id));

  byId("result-count").textContent = `${shown.length} complaint${shown.length === 1 ? "" : "s"} found`;
  if (!shown.length) {
    list.replaceChildren(element("div", "card empty", "No complaints found matching your criteria."));
    return;
  }
  list.replaceChildren(...shown.map((ticket) => {
    const card = complaintCard(ticket, { onAdvance: advanceTicket });
    if (ticket.ticket_id === highlightId) card.classList.add("flash");
    return card;
  }));
}

async function loadTickets(highlightId) {
  try {
    allTickets = await api("/api/warden/tickets");
    renderTicketList(highlightId);
  } catch (error) {
    byId("result-count").textContent = "";
    byId("ticket-list").replaceChildren(element("div", "card empty", error.message));
  }
}

async function advanceTicket(ticket, next, button) {
  button.disabled = true;
  try {
    await api(`/api/warden/tickets/${ticket.ticket_id}/status`, {
      method: "PATCH", body: JSON.stringify({ status: next }),
    });
    toast(`Ticket #${ticket.ticket_id} moved to ${STATUS_LABELS[next]}.`);
  } catch (error) {
    toast(error.message, true);
  }
  await Promise.all([loadStats(), loadTickets(ticket.ticket_id)]);
}

function initTickets() {
  const categorySelect = byId("category-filter");
  const preset = sessionStorage.getItem("queueCategory");
  sessionStorage.removeItem("queueCategory");
  loadCategoryOptions(categorySelect, "All Categories")
    .then(() => {
      if (preset) categorySelect.value = preset;
      renderTicketList();
    })
    .catch(() => {});
  for (const id of ["status-filter", "category-filter", "sort-order"]) {
    byId(id).addEventListener("change", () => renderTicketList());
  }
  byId("search").addEventListener("input", () => renderTicketList());
  loadStats().catch(() => {});
  loadTickets();
}

/* ---------- Categories ---------- */
async function loadCategoryCards() {
  const grid = byId("category-grid");
  try {
    const [categories, report] = await Promise.all([api("/api/categories"), api("/api/reports/category")]);
    const counts = Object.fromEntries(report.map((row) => [row.category, row.total_tickets]));
    grid.replaceChildren(...categories.map((category) => {
      const card = element("article", "card category");
      card.append(element("h3", "", category.name), element("p", "", category.handler));
      const total = counts[category.name] ?? 0;
      const foot = element("div", "category-foot");
      const count = element("span");
      count.append(element("strong", "", String(total)), ` complaint${total === 1 ? "" : "s"}`);
      const link = element("a", "link", "View");
      link.href = "/tickets";
      link.addEventListener("click", () => sessionStorage.setItem("queueCategory", category.cat_id));
      foot.append(count, link);
      card.append(foot);
      return card;
    }));
  } catch (error) {
    grid.replaceChildren(element("div", "card empty", error.message));
  }
}

function initCategories() {
  loadStats().catch(() => {});
  const form = byId("category-form");
  const message = byId("category-message");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(form).entries());
    message.className = "feedback";
    message.textContent = "";
    try {
      await api("/api/categories", { method: "POST", body: JSON.stringify(payload) });
      toast(`Category “${payload.name.trim()}” added.`);
      form.reset();
      await loadCategoryCards();
    } catch (error) {
      message.className = "feedback error";
      message.textContent = error.message;
    }
  });
  loadCategoryCards();
}

/* ---------- Reports ---------- */
function attachTip(node, text) {
  const tip = byId("chart-tip");
  node.addEventListener("mousemove", (event) => {
    tip.textContent = text;
    tip.hidden = false;
    tip.style.left = `${event.clientX + 12}px`;
    tip.style.top = `${event.clientY + 12}px`;
  });
  node.addEventListener("mouseleave", () => { tip.hidden = true; });
}

function renderStatusChart(report) {
  const total = STATUSES.reduce((sum, status) => sum + report[status], 0);
  const bar = byId("status-bar");
  const legend = byId("status-legend");
  bar.replaceChildren();
  legend.replaceChildren();
  for (const status of STATUSES) {
    const value = report[status];
    const pct = total ? Math.round((value / total) * 100) : 0;
    if (value) {
      const segment = element("span");
      segment.style.flexGrow = value;
      segment.style.background = STATUS_COLORS[status];
      attachTip(segment, `${STATUS_LABELS[status]}: ${value} (${pct}%)`);
      bar.append(segment);
    }
    const item = element("li");
    const swatch = element("span", "swatch");
    swatch.style.background = STATUS_COLORS[status];
    item.append(swatch, STATUS_LABELS[status], element("span", "value", String(value)), element("span", "pct", `${pct}%`));
    legend.append(item);
  }
  bar.setAttribute("aria-label", STATUSES.map((s) => `${STATUS_LABELS[s]} ${report[s]}`).join(", "));
  byId("resolve-rate").textContent = total ? `${Math.round((report.Closed / total) * 100)}% resolved` : "";
}

function renderCategoryChart(rows) {
  const container = byId("category-bars");
  const table = byId("category-table");
  const max = Math.max(1, ...rows.map((row) => row.total_tickets));
  container.replaceChildren();
  table.replaceChildren();
  for (const row of rows) {
    const line = element("div", "bar-row");
    const track = element("div", "track");
    const fill = element("div", "fill");
    fill.style.width = `${(row.total_tickets / max) * 100}%`;
    track.append(fill);
    line.append(element("span", "label", row.category), track, element("span", "value", String(row.total_tickets)));
    attachTip(line, `${row.category}: ${row.total_tickets} complaint${row.total_tickets === 1 ? "" : "s"}`);
    container.append(line);
    const tr = table.insertRow();
    tr.insertCell().textContent = row.category;
    tr.insertCell().textContent = row.total_tickets;
  }
}

async function initDashboard() {
  try {
    const [report, categories] = await Promise.all([loadStats(), api("/api/reports/category")]);
    renderStatusChart(report);
    renderCategoryChart(categories);
  } catch (error) {
    byId("category-bars").replaceChildren(element("p", "muted", error.message));
  }
}

/* ---------- Login, sign-up, logout ---------- */
// Only follow ?next= to a path on this site (blocks redirects to other domains).
function nextPage(fallback) {
  const next = new URLSearchParams(location.search).get("next") || "";
  return next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : fallback;
}

function initAuthForm(form, endpoint, buildPayload) {
  const message = byId("auth-message");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    message.textContent = "";
    const payload = buildPayload(Object.fromEntries(new FormData(form).entries()));
    if (!payload) return;
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await api(endpoint, { method: "POST", body: JSON.stringify(payload) });
      location.assign(nextPage(form.dataset.home));
    } catch (error) {
      message.textContent = error.message;
      button.disabled = false;
    }
  });
}

function initLogin() {
  const form = byId("login-form");
  initAuthForm(form, `/api/auth/${form.dataset.role}/login`, (data) => data);
}

function initRegister() {
  const form = byId("register-form");
  initAuthForm(form, "/api/auth/student/register", ({ confirm, ...data }) => {
    if (confirm !== data.password) {
      byId("auth-message").textContent = "Passwords do not match";
      return null;
    }
    return data;
  });
}

byId("logout-button")?.addEventListener("click", async () => {
  try {
    await api("/api/auth/logout", { method: "POST", body: "{}" });
  } finally {
    location.assign("/");
  }
});

/* ---------- Boot ---------- */
const pages = {
  "student-login": initLogin,
  "warden-login": initLogin,
  "student-register": initRegister,
  home: initHome,
  raise: initRaise,
  track: initTrack,
  tickets: initTickets,
  categories: initCategories,
  dashboard: initDashboard,
};

document.querySelector(".tabs a.active")?.scrollIntoView({ block: "nearest", inline: "center" });
checkConnection();
pages[document.body.dataset.page]?.();
