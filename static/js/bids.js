// Bid tracker page: search jobs, mark them as actually bid, and record the outcome.

const state = {
  page: 1,
  pageSize: 25,
  search: "",
  scope: "i_bid",
  outcome: "",
  jobs: [],
  total: 0,
};

const $ = (sel) => document.querySelector(sel);

// Ordered funnel: each stage is "further along" than the previous one.
const OUTCOMES = [
  { value: "no_response", label: "No response" },
  { value: "replied", label: "Replied" },
  { value: "interviewed", label: "Interviewed" },
  { value: "offer", label: "Offer" },
  { value: "completed", label: "Completed" },
];

function escapeHtml(str) {
  return String(str ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );
}

function formatDate(iso) {
  if (!iso) return "—";
  // API sends naive UTC timestamps; mark them so they aren't read as local time
  const hasZone = /[Zz]$|[+-]\d{2}:?\d{2}$/.test(iso);
  const date = new Date(hasZone ? iso : `${iso}Z`);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function showStatus(message, type = "info") {
  const el = $("#status-message");
  el.textContent = message;
  el.className = `status-message ${type}`;
  if (type === "info") setTimeout(() => el.classList.add("hidden"), 4000);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.message || `Request failed (${res.status})`);
  return data;
}

async function loadFunnel() {
  try {
    const s = await api("/api/jobs/classification/stats");
    const stages = [
      { label: "Bid", value: s.human_i_bid },
      { label: "No response", value: s.outcome_no_response },
      { label: "Replied", value: s.outcome_replied },
      { label: "Interviewed", value: s.outcome_interviewed },
      { label: "Offer", value: s.outcome_offer },
      { label: "Completed", value: s.outcome_completed },
    ];
    $("#funnel").innerHTML = stages
      .map(
        (st) => `<div class="funnel-stage">
          <div class="funnel-value">${st.value ?? 0}</div>
          <div class="funnel-label">${st.label}</div>
        </div>`
      )
      .join("");
  } catch {
    $("#funnel").innerHTML = '<p class="hint">Could not load stats.</p>';
  }
}

async function loadBids() {
  const params = new URLSearchParams({
    page: state.page,
    page_size: state.pageSize,
    sort_by: "published_at",
    sort_order: "desc",
  });
  if (state.search) params.set("search", state.search);
  if (state.scope === "i_bid") params.set("bid_label", "human_i_bid");
  if (state.outcome) params.set("bid_outcome", state.outcome);

  const list = $("#bid-list");
  list.innerHTML = '<p class="empty">Loading…</p>';

  try {
    const data = await api(`/api/jobs?${params}`);
    state.jobs = data.jobs;
    state.total = data.total;
    renderBids();
    $("#bid-count").textContent = `${data.total} job(s)`;
    const totalPages = Math.max(1, Math.ceil(data.total / data.page_size));
    $("#bid-page-info").textContent = `Page ${data.page} of ${totalPages}`;
    $("#bid-prev").disabled = data.page <= 1;
    $("#bid-next").disabled = data.page >= totalPages;
  } catch (err) {
    list.innerHTML = `<p class="empty">${escapeHtml(err.message)}</p>`;
  }
}

function outcomeButtonsHtml(job) {
  if (job.bid_label !== "i_bid") {
    return `<button type="button" class="btn-i-bid" data-mark="${job.id}">Mark as “I bid”</button>`;
  }
  const buttons = OUTCOMES.map((o) => {
    const active = job.bid_outcome === o.value ? " active" : "";
    return `<button type="button" class="btn-outcome outcome-${o.value}${active}"
      data-outcome="${o.value}" data-id="${job.id}">${o.label}</button>`;
  }).join("");
  return `${buttons}<button type="button" class="btn-clear-label" data-unmark="${job.id}">Not a bid</button>`;
}

function renderBids() {
  const list = $("#bid-list");
  if (!state.jobs.length) {
    list.innerHTML =
      '<p class="empty">No jobs found. Switch to “Search all jobs” to mark a new bid.</p>';
    return;
  }

  list.innerHTML = state.jobs
    .map(
      (job) => `<div class="bid-card" data-id="${job.id}">
        <div class="bid-card-head">
          <span class="bid-card-title">${escapeHtml(job.title)}</span>
          ${
            job.job_url
              ? `<a class="btn-upwork-link" href="${escapeHtml(job.job_url)}"
                   target="_blank" rel="noopener">Upwork ↗</a>`
              : ""
          }
        </div>
        <div class="bid-card-meta">
          Published ${formatDate(job.published_at)} ·
          ${job.total_applicants ?? "—"} proposals ·
          ${escapeHtml([job.client_country, job.client_city].filter(Boolean).join(", ") || "—")}
          ${job.bid_outcome_at ? ` · updated ${formatDate(job.bid_outcome_at)}` : ""}
        </div>
        <div class="bid-card-actions">${outcomeButtonsHtml(job)}</div>
      </div>`
    )
    .join("");

  bindCardButtons();
}

function bindCardButtons() {
  const list = $("#bid-list");

  list.querySelectorAll("[data-outcome]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.id);
      try {
        await api(`/api/jobs/${id}/outcome`, {
          method: "PATCH",
          body: JSON.stringify({ outcome: btn.dataset.outcome }),
        });
        showStatus("Outcome saved.");
        await Promise.all([loadBids(), loadFunnel()]);
      } catch (err) {
        showStatus(err.message, "error");
      }
    });
  });

  list.querySelectorAll("[data-mark]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.mark);
      try {
        await api(`/api/jobs/${id}/classify`, {
          method: "PATCH",
          body: JSON.stringify({ label: "i_bid" }),
        });
        showStatus("Marked as bid — outcome set to “No response”.");
        await Promise.all([loadBids(), loadFunnel()]);
      } catch (err) {
        showStatus(err.message, "error");
      }
    });
  });

  list.querySelectorAll("[data-unmark]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = Number(btn.dataset.unmark);
      if (!window.confirm("Remove the “I bid” label and its outcome from this job?")) return;
      try {
        await api(`/api/jobs/${id}/classify`, {
          method: "PATCH",
          body: JSON.stringify({ label: "bid" }),
        });
        showStatus("Reverted to “can bid”.");
        await Promise.all([loadBids(), loadFunnel()]);
      } catch (err) {
        showStatus(err.message, "error");
      }
    });
  });
}

function bindEvents() {
  let searchTimer;
  $("#bid-search").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    const value = e.target.value;
    // Debounce so typing does not fire a request per keystroke.
    searchTimer = setTimeout(() => {
      state.search = value;
      state.page = 1;
      loadBids();
    }, 300);
  });

  $("#scope-filter").addEventListener("change", (e) => {
    state.scope = e.target.value;
    state.page = 1;
    loadBids();
  });

  $("#outcome-filter").addEventListener("change", (e) => {
    state.outcome = e.target.value;
    state.page = 1;
    loadBids();
  });

  $("#bid-prev").addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      loadBids();
    }
  });

  $("#bid-next").addEventListener("click", () => {
    state.page += 1;
    loadBids();
  });
}

// Adopt restored control values before the first fetch, so a reloaded page never
// shows one filter while listing another.
function syncStateFromControls() {
  state.search = $("#bid-search").value || "";
  state.scope = $("#scope-filter").value ?? "i_bid";
  state.outcome = $("#outcome-filter").value || "";
}

async function init() {
  bindEvents();
  syncStateFromControls();
  await loadFunnel();
  await loadBids();
}

init();
