const byId = (id) => document.getElementById(id);
const STATUSES = ["Open", "In progress", "Closed"];
const NEXT_STATUS = { Open: "In progress", "In progress": "Closed" };
const STATUS_COLORS = { Open: "#cc8a22", "In progress": "#4b93ee", Closed: "#2fb87a" };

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

function statusClass(status) {
  if (status === "Closed") return "status-closed";
  if (status === "In progress") return "status-progress";
  return "status-open";
}

function statusPill(status) {
  return element("span", `status-pill ${statusClass(status)}`, status);
}

function emptyRow(body, text) {
  const cell = body.insertRow().insertCell();
  cell.colSpan = 5;
  cell.className = "empty-cell";
  cell.textContent = text;
}

let toastTimer;
function toast(message, isError = false) {
  const node = byId("toast");
  node.textContent = message;
  node.className = `toast glass${isError ? " error" : ""}`;
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 3600);
}

/* ---------- Shared: connection indicator ---------- */
async function checkConnection() {
  const indicator = byId("live-indicator");
  try {
    await api("/api/db-check");
    indicator.className = "live-indicator online";
    indicator.lastElementChild.textContent = "System online";
  } catch {
    indicator.className = "live-indicator offline";
    indicator.lastElementChild.textContent = "Offline";
  }
}

/* ---------- Shared: number count-up ---------- */
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function countTo(node, value) {
  const start = Number(node.textContent) || 0;
  if (reduceMotion || start === value) {
    node.textContent = value;
    return;
  }
  const duration = 900;
  const began = performance.now();
  const step = (now) => {
    const t = Math.min(1, (now - began) / duration);
    const eased = 1 - (1 - t) ** 3;
    node.textContent = Math.round(start + (value - start) * eased);
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* ---------- Shared: stat cards ---------- */
async function loadStats() {
  if (!byId("stat-open")) return null;
  const report = await api("/api/reports/status");
  const total = STATUSES.reduce((sum, status) => sum + report[status], 0);
  countTo(byId("stat-open"), report.Open);
  countTo(byId("stat-progress"), report["In progress"]);
  countTo(byId("stat-closed"), report.Closed);
  countTo(byId("stat-total"), total);
  return report;
}

/* ---------- Home ---------- */
async function loadRecent() {
  const list = byId("recent-list");
  try {
    const tickets = (await api("/api/warden/tickets")).slice(-5).reverse();
    list.replaceChildren();
    if (!tickets.length) {
      list.append(element("li", "empty-cell", "No complaints yet. Everything looks good!"));
      return;
    }
    for (const ticket of tickets) {
      const link = element("a");
      link.href = `/track?id=${ticket.ticket_id}`;
      link.append(element("span", "ticket-id", `#${ticket.ticket_id}`));
      const info = element("span");
      info.append(element("span", "primary issue-text", ticket.description));
      info.append(element("span", "secondary", `${ticket.category} · Room ${ticket.room_no}`));
      link.append(info, statusPill(ticket.status));
      const item = element("li");
      item.append(link);
      list.append(item);
    }
  } catch (error) {
    list.replaceChildren(element("li", "empty-cell", error.message));
  }
}

/* ---------- Raise a complaint ---------- */
async function loadCategoryOptions(select, placeholder) {
  const categories = await api("/api/categories");
  select.replaceChildren(new Option(placeholder, ""));
  for (const category of categories) {
    const label = select.id === "category-select" ? `${category.name} — ${category.handler}` : category.name;
    select.add(new Option(label, category.cat_id));
  }
  return categories;
}

function initRaise() {
  const form = byId("complaint-form");
  const message = byId("submit-message");
  loadCategoryOptions(byId("category-select"), "Choose a category").catch((error) => {
    message.className = "feedback error";
    message.textContent = `Could not load categories: ${error.message}`;
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button[type=submit]");
    message.className = "feedback";
    message.textContent = "Submitting…";
    button.disabled = true;
    const payload = Object.fromEntries(new FormData(form).entries());
    payload.cat_id = Number(payload.cat_id);
    try {
      const result = await api("/api/tickets", { method: "POST", body: JSON.stringify(payload) });
      message.replaceChildren(`Complaint submitted. Your ticket number is #${result.ticket_id}. `);
      const link = element("a", "", "Track it →");
      link.href = `/track?id=${result.ticket_id}`;
      message.append(link);
      form.reset();
    } catch (error) {
      message.className = "feedback error";
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}

/* ---------- Track a ticket ---------- */
function renderTicket(container, ticket) {
  container.className = "ticket-result ticket-detail";
  container.replaceChildren();

  const header = element("header");
  header.append(element("h3", "", `Ticket #${ticket.ticket_id}`), statusPill(ticket.status));

  const stepper = element("ol", "stepper");
  const currentIndex = STATUSES.indexOf(ticket.status);
  STATUSES.forEach((status, index) => {
    const step = element("li");
    if (index <= currentIndex) step.classList.add("done");
    if (index === currentIndex) step.classList.add("current");
    step.append(element("span", "node", index <= currentIndex ? "✓" : ""), element("span", "", status));
    stepper.append(step);
  });

  const meta = element("dl", "meta-grid");
  for (const [label, value] of [
    ["Category", ticket.category],
    ["Handled by", ticket.handler],
    ["Student", ticket.student_name],
    ["Room", ticket.room_no],
    ["Submitted", ticket.raised_at],
  ]) {
    const item = element("div");
    item.append(element("dt", "", label), element("dd", "", value));
    meta.append(item);
  }

  container.append(header, stepper, element("p", "description", ticket.description), meta);
}

async function trackTicket(ticketNumber) {
  const result = byId("ticket-result");
  result.className = "ticket-result empty-state";
  result.textContent = "Looking up ticket…";
  try {
    renderTicket(result, await api(`/api/tickets/${encodeURIComponent(ticketNumber)}`));
    history.replaceState(null, "", `?id=${encodeURIComponent(ticketNumber)}`);
  } catch (error) {
    result.className = "ticket-result empty-state";
    result.textContent = error.message;
  }
}

function initTrack() {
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

/* ---------- Warden queue ---------- */
const queueFilter = { status: "", category: "" };

async function loadTickets(highlightId) {
  const body = byId("ticket-list");
  const params = new URLSearchParams();
  if (queueFilter.status) params.set("status", queueFilter.status);
  if (queueFilter.category) params.set("category_id", queueFilter.category);
  const query = params.toString() ? `?${params}` : "";
  try {
    const tickets = await api(`/api/warden/tickets${query}`);
    body.replaceChildren();
    if (!tickets.length) {
      emptyRow(body, "No complaints match this filter yet.");
      return;
    }
    for (const ticket of tickets) {
      const row = body.insertRow();
      if (ticket.ticket_id === highlightId) row.classList.add("flash");

      const idLink = element("a", "ticket-id", `#${ticket.ticket_id}`);
      idLink.href = `/track?id=${ticket.ticket_id}`;
      row.insertCell().append(idLink);

      row.insertCell().append(
        element("span", "primary", ticket.student_name),
        element("span", "secondary", `Room ${ticket.room_no} · ${ticket.category}`),
      );

      const issueCell = row.insertCell();
      issueCell.append(element("span", "issue-text", ticket.description));
      issueCell.title = ticket.description;

      row.insertCell().append(statusPill(ticket.status));

      const actionCell = row.insertCell();
      const next = NEXT_STATUS[ticket.status];
      if (!next) {
        actionCell.append(element("span", "closed-label", "Resolved ✓"));
        continue;
      }
      const button = element("button", "advance-button", `Move to ${next} →`);
      button.type = "button";
      button.addEventListener("click", async () => {
        button.disabled = true;
        try {
          await api(`/api/warden/tickets/${ticket.ticket_id}/status`, {
            method: "PATCH", body: JSON.stringify({ status: next }),
          });
          toast(`Ticket #${ticket.ticket_id} moved to ${next}.`);
        } catch (error) {
          toast(error.message, true);
        }
        await Promise.all([loadStats(), loadTickets(ticket.ticket_id)]);
      });
      actionCell.append(button);
    }
  } catch (error) {
    body.replaceChildren();
    emptyRow(body, error.message);
  }
}

function initTickets() {
  const group = byId("status-filter");
  group.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-status]");
    if (!button) return;
    for (const other of group.querySelectorAll("button")) {
      other.classList.toggle("active", other === button);
      other.setAttribute("aria-pressed", String(other === button));
    }
    queueFilter.status = button.dataset.status;
    loadTickets();
  });
  const categorySelect = byId("category-filter");
  categorySelect.addEventListener("change", () => {
    queueFilter.category = categorySelect.value;
    loadTickets();
  });
  loadCategoryOptions(categorySelect, "All categories")
    .then(() => { categorySelect.value = queueFilter.category; })
    .catch(() => {});
  loadStats().catch(() => {});
  loadTickets();
}

/* ---------- Categories ---------- */
async function loadCategoryCards() {
  const grid = byId("category-grid");
  try {
    const [categories, report] = await Promise.all([api("/api/categories"), api("/api/reports/category")]);
    const counts = Object.fromEntries(report.map((row) => [row.category, row.total_tickets]));
    grid.replaceChildren();
    for (const category of categories) {
      const card = element("article", "category-card glass");
      card.append(element("h3", "", category.name), element("p", "", category.handler));
      const count = element("div", "count");
      const total = counts[category.name] ?? 0;
      count.append(element("strong", "", String(total)), total === 1 ? "ticket" : "tickets");
      const link = element("a", "", "View →");
      link.href = "/tickets";
      link.addEventListener("click", () => sessionStorage.setItem("queueCategory", category.cat_id));
      count.append(link);
      card.append(count);
      grid.append(card);
    }
  } catch (error) {
    grid.replaceChildren(element("p", "empty-cell", error.message));
  }
}

function initCategories() {
  const form = byId("category-form");
  const message = byId("category-message");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(form).entries());
    message.className = "feedback";
    try {
      await api("/api/categories", { method: "POST", body: JSON.stringify(payload) });
      message.textContent = `Category “${payload.name.trim()}” added.`;
      form.reset();
      await loadCategoryCards();
    } catch (error) {
      message.className = "feedback error";
      message.textContent = error.message;
    }
  });
  loadCategoryCards();
}

/* ---------- Dashboard ---------- */
function attachTip(node, text) {
  const tip = byId("chart-tip");
  node.addEventListener("mousemove", (event) => {
    tip.textContent = text;
    tip.hidden = false;
    tip.style.left = `${event.clientX + 14}px`;
    tip.style.top = `${event.clientY + 14}px`;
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
      attachTip(segment, `${status}: ${value} (${pct}%)`);
      bar.append(segment);
    }
    const item = element("li");
    const swatch = element("span", "swatch");
    swatch.style.background = STATUS_COLORS[status];
    item.append(swatch, status, element("span", "value", String(value)), element("span", "pct", `${pct}%`));
    legend.append(item);
  }
  bar.setAttribute("aria-label", STATUSES.map((s) => `${s} ${report[s]}`).join(", "));
  const rate = byId("resolve-rate");
  rate.replaceChildren(element("strong", "", total ? `${Math.round((report.Closed / total) * 100)}%` : "—"), " resolved");
}

function renderCategoryChart(rows) {
  const container = byId("category-bars");
  const table = byId("category-table");
  container.replaceChildren();
  table.replaceChildren();
  const max = Math.max(1, ...rows.map((row) => row.total_tickets));
  for (const row of rows) {
    const line = element("div", "bar-row");
    const track = element("div", "track");
    const fill = element("div", "fill");
    fill.style.width = `${(row.total_tickets / max) * 100}%`;
    track.append(fill);
    line.append(element("span", "label", row.category), track, element("span", "value", String(row.total_tickets)));
    attachTip(line, `${row.category}: ${row.total_tickets} ticket${row.total_tickets === 1 ? "" : "s"}`);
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
    byId("category-bars").replaceChildren(element("p", "empty-cell", error.message));
  }
}

/* ---------- Boot ---------- */
const pages = {
  home: () => { loadStats().catch(() => {}); loadRecent(); },
  raise: initRaise,
  track: initTrack,
  tickets: () => {
    const preset = sessionStorage.getItem("queueCategory");
    if (preset) {
      sessionStorage.removeItem("queueCategory");
      queueFilter.category = preset;
    }
    initTickets();
  },
  categories: initCategories,
  dashboard: initDashboard,
};

document.addEventListener("pointermove", (event) => {
  const card = event.target.closest?.(".glass");
  if (!card) return;
  const rect = card.getBoundingClientRect();
  card.style.setProperty("--mx", `${event.clientX - rect.left}px`);
  card.style.setProperty("--my", `${event.clientY - rect.top}px`);
});

document.querySelector(".nav a.active")?.scrollIntoView({ block: "nearest", inline: "center" });
checkConnection();
pages[document.body.dataset.page]?.();
