const state = {
  page: 1,
  pageSize: 25,
  sortBy: "published_at",
  sortOrder: "desc",
  search: "",
  keyword: "",
  bidLabel: "",
  jobs: [],
  total: 0,
  scrapeStatus: null,
};

const $ = (sel) => document.querySelector(sel);

function showStatus(message, type = "info") {
  const el = $("#status-message");
  el.textContent = message;
  el.className = `status-message ${type}`;
  if (type === "info") {
    setTimeout(() => el.classList.add("hidden"), 5000);
  }
}

function formatDate(iso) {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

function formatMoney(amount, currency, display) {
  if (display) return display;
  if (amount == null) return "—";
  return `${currency || "USD"} ${Number(amount).toLocaleString()}`;
}

function formatAmount(amount, currency = "USD") {
  if (amount == null) return null;
  return `${currency} ${Number(amount).toLocaleString()}`;
}

function hasMeaningfulFixedBudget(job) {
  const amount = Number(job.budget_amount);
  if (job.budget_amount != null && Number.isFinite(amount) && amount > 0) return true;

  if (!job.budget_display) return false;
  const normalized = String(job.budget_display).replace(/[^0-9.]/g, "");
  if (!normalized) return true;
  const displayAmount = Number(normalized);
  return !Number.isFinite(displayAmount) || displayAmount > 0;
}

function formatHourlyRate(job) {
  const min = job.hourly_budget_min;
  const max = job.hourly_budget_max;
  const currency = job.budget_currency || "USD";
  if (min == null && max == null) return null;

  if (min != null && max != null) {
    if (Number(min) === Number(max)) return `${formatAmount(min, currency)}/hr`;
    return `${formatAmount(min, currency)}-${formatAmount(max, currency)}/hr`;
  }

  if (min != null) return `${formatAmount(min, currency)}+/hr`;
  return `Up to ${formatAmount(max, currency)}/hr`;
}

function budgetHighlightHtml(job) {
  const hourly = formatHourlyRate(job);
  if (hourly) {
    return `<span class="budget-highlight hourly">Hourly: ${hourly}</span>`;
  }

  if (hasMeaningfulFixedBudget(job)) {
    return `<span class="budget-highlight fixed">${escapeHtml(
      `Fixed: ${formatMoney(job.budget_amount, job.budget_currency, job.budget_display)}`
    )}</span>`;
  }

  return "—";
}

function parseAttachments(raw) {
  if (!raw) return [];
  try {
    return JSON.parse(raw);
  } catch {
    return [];
  }
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || data.message || `Request failed (${res.status})`);
  }
  return data;
}

async function checkAuth() {
  const badge = $("#auth-status");
  const btn = $("#btn-auth");
  try {
    const data = await api("/api/auth/status");
    if (data.authenticated) {
      badge.textContent = "Connected";
      badge.className = "badge badge-ok";
      btn.textContent = "Re-connect";
    } else {
      badge.textContent = "Not connected";
      badge.className = "badge badge-warn";
      btn.textContent = "Connect Upwork";
    }
  } catch {
    badge.textContent = "Auth error";
    badge.className = "badge badge-warn";
  }
}

async function loadKeywords() {
  const keywords = await api("/api/keywords");
  const list = $("#keyword-list");
  const filter = $("#keyword-filter");

  list.innerHTML = "";
  filter.innerHTML = '<option value="">All keywords</option>';

  keywords
    .filter((k) => k.active)
    .forEach((kw) => {
      const li = document.createElement("li");
      li.innerHTML = `<span>${escapeHtml(kw.word)}</span><button type="button" title="Remove">&times;</button>`;
      li.querySelector("button").addEventListener("click", async (e) => {
        e.stopPropagation();
        await api(`/api/keywords/${kw.id}`, { method: "DELETE" });
        await loadKeywords();
      });
      list.appendChild(li);

      const opt = document.createElement("option");
      opt.value = kw.word;
      opt.textContent = kw.word;
      filter.appendChild(opt);
    });
}

async function loadClassificationStats() {
  try {
    const stats = await api("/api/jobs/classification/stats");
    const el = $("#classification-stats");
    if (el) {
      el.textContent = `Labeled: ${stats.bid} bid · ${stats.not_bid} skip · ${stats.unclassified} left`;
    }
  } catch {
    /* ignore */
  }
}

async function classifyJob(jobId, label) {
  const updated = await api(`/api/jobs/${jobId}/classify`, {
    method: "PATCH",
    body: JSON.stringify({ label }),
  });

  const idx = state.jobs.findIndex((j) => j.id === jobId);
  if (idx >= 0) state.jobs[idx] = updated;

  const modalJob = $("#job-modal").dataset.jobId;
  if (modalJob && Number(modalJob) === jobId) {
    renderModalClassify(updated);
  }

  renderJobs();
  await loadClassificationStats();
  return updated;
}

function classifyButtonsHtml(job, compact = false) {
  const bidActive = job.bid_label === "bid" ? " active" : "";
  const notActive = job.bid_label === "not_bid" ? " active" : "";
  const clearBtn =
    job.bid_label && !compact
      ? `<button type="button" class="btn-clear-label" data-action="clear" data-id="${job.id}">Clear</button>`
      : "";

  return `<div class="classify-btns">
    <button type="button" class="btn-bid${bidActive}" data-action="bid" data-id="${job.id}">Bid</button>
    <button type="button" class="btn-not-bid${notActive}" data-action="not_bid" data-id="${job.id}">No bid</button>
    ${clearBtn}
  </div>`;
}

function labelBadgeHtml(job) {
  if (job.bid_label === "bid") return '<span class="label-badge bid">To bid</span>';
  if (job.bid_label === "not_bid") return '<span class="label-badge not-bid">No bid</span>';
  return "";
}

function getUnansweredInvites(job) {
  const invites = Number(job.total_invites_sent || 0);
  const interviews = Number(job.total_interviewed || 0);
  if (invites <= 0 || interviews >= invites) return 0;
  return invites - interviews;
}

function signalBadgesHtml(job) {
  const badges = [];
  const unansweredInvites = getUnansweredInvites(job);

  if ((job.total_hired || 0) > 0) {
    badges.push(`<span class="signal-badge hired">Hired: ${job.total_hired}</span>`);
  }

  if ((job.total_interviewed || 0) > 0) {
    const inviteOnlyNote = unansweredInvites > 0 ? " (invite-only)" : "";
    badges.push(
      `<span class="signal-badge interview">Interviews: ${job.total_interviewed}${inviteOnlyNote}</span>`
    );
  }

  if (unansweredInvites > 0) {
    badges.push(`<span class="signal-badge unanswered">Unanswered invites: ${unansweredInvites}</span>`);
  }

  return badges.join("");
}

function modalMetaChipHtml(content, variant = "") {
  const cls = variant ? `modal-meta-chip ${variant}` : "modal-meta-chip";
  return `<span class="${cls}">${escapeHtml(content)}</span>`;
}

function bindClassifyButtons(root) {
  root.querySelectorAll("[data-action]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = Number(btn.dataset.id);
      const action = btn.dataset.action;
      const label = action === "clear" ? null : action;
      try {
        await classifyJob(id, label);
      } catch (err) {
        showStatus(err.message, "error");
      }
    });
  });
}

async function loadJobs() {
  const params = new URLSearchParams({
    page: state.page,
    page_size: state.pageSize,
    sort_by: state.sortBy,
    sort_order: state.sortOrder,
  });
  if (state.search) params.set("search", state.search);
  if (state.keyword) params.set("keyword", state.keyword);
  if (state.bidLabel) params.set("bid_label", state.bidLabel);

  const tbody = $("#jobs-body");
  tbody.innerHTML = '<tr><td colspan="13" class="empty">Loading…</td></tr>';

  try {
    const data = await api(`/api/jobs?${params}`);
    state.jobs = data.jobs;
    state.total = data.total;
    renderJobs();
    updatePagination(data);
    updateSortHeaders();
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="13" class="empty">${escapeHtml(err.message)}</td></tr>`;
  }
}

function renderJobs() {
  const tbody = $("#jobs-body");
  $("#job-count").textContent = `${state.total} job(s)`;

  if (!state.jobs.length) {
    tbody.innerHTML = '<tr><td colspan="13" class="empty">No jobs match your filters.</td></tr>';
    return;
  }

  tbody.innerHTML = state.jobs
    .map((job) => {
      const attachments = parseAttachments(job.attachments);
      const unansweredInvites = getUnansweredInvites(job);
      const hasInviteOnlyInterviews = (job.total_interviewed || 0) > 0 && unansweredInvites > 0;
      const hasLocationPreference = Boolean(job.preferred_locations);
      const locBarrier =
        job.location_mandatory || (job.preferred_locations && job.preferred_locations.length)
          ? `<span class="location-yes ${job.location_mandatory ? "required" : "preferred"}">${
              job.location_mandatory ? "Required" : "Preferred"
            }</span>${
              job.preferred_locations
                ? `<br><small class="location-detail">${escapeHtml(job.preferred_locations)}</small>`
                : ""
            }`
          : "—";

      const clientParts = [job.client_country, job.client_city].filter(Boolean).join(", ");
      const hasClientHires = (job.client_total_hires || 0) > 0;
      const rowClass =
        job.bid_label === "bid" ? "row-bid" : job.bid_label === "not_bid" ? "row-not-bid" : "";

      return `<tr data-id="${job.id}" class="${rowClass}">
        <td class="job-title">${labelBadgeHtml(job)}${signalBadgesHtml(job)}${escapeHtml(job.title)}</td>
        <td>${formatDate(job.published_at)}</td>
        <td>${job.total_applicants ?? "—"}</td>
        <td class="${unansweredInvites > 0 ? "metric-alert" : ""}">${job.total_invites_sent ?? "—"}</td>
        <td class="${job.total_interviewed > 0 ? "metric-positive" : unansweredInvites > 0 ? "metric-alert" : ""}">${
          job.total_interviewed ?? "—"
        }${
          hasInviteOnlyInterviews ? `<br><small>(only invite interviewing)</small>` : ""
        }${unansweredInvites > 0 ? `<br><small>Unanswered: ${unansweredInvites}</small>` : ""}</td>
        <td>${budgetHighlightHtml(job)}</td>
        <td class="${hasClientHires ? "client-cell-highlight" : ""}">${escapeHtml(clientParts || "—")}<br><small>${
          job.client_verification || ""
        }</small>${hasClientHires ? `<br><small class="client-hire-detail">Client hires: ${job.client_total_hires}</small>` : ""}</td>
        <td>${job.client_feedback_score != null ? job.client_feedback_score.toFixed(2) : "—"}</td>
        <td>${formatMoney(job.client_total_spent, job.client_spent_currency)}</td>
        <td class="${hasLocationPreference || job.location_mandatory ? "location-cell-highlight" : ""}">${locBarrier}</td>
        <td class="${attachments.length ? "attachments-yes" : ""}">${
          attachments.length ? attachments.map((a) => escapeHtml(a.fileName)).join(", ") : "—"
        }</td>
        <td>${(job.matched_keywords || []).map((k) => `<span class="tag">${escapeHtml(k)}</span>`).join("")}</td>
        <td class="classify-cell">${classifyButtonsHtml(job, true)}</td>
      </tr>`;
    })
    .join("");

  bindClassifyButtons(tbody);

  tbody.querySelectorAll("tr[data-id]").forEach((row) => {
    row.addEventListener("click", (e) => {
      if (e.target.closest("[data-action]")) return;
      const job = state.jobs.find((j) => j.id === Number(row.dataset.id));
      if (job) openModal(job);
    });
  });
}

function updatePagination(data) {
  const totalPages = Math.max(1, Math.ceil(data.total / data.page_size));
  $("#page-info").textContent = `Page ${data.page} of ${totalPages}`;
  $("#btn-prev").disabled = data.page <= 1;
  $("#btn-next").disabled = data.page >= totalPages;
}

function updateSortHeaders() {
  document.querySelectorAll("#jobs-table th[data-sort]").forEach((th) => {
    th.classList.remove("sorted-asc", "sorted-desc");
    if (th.dataset.sort === state.sortBy) {
      th.classList.add(state.sortOrder === "asc" ? "sorted-asc" : "sorted-desc");
    }
  });
}

function renderModalClassify(job) {
  const el = $("#modal-classify");
  el.innerHTML = `<h3>Classifier label</h3>${classifyButtonsHtml(job, false)}`;
  bindClassifyButtons(el);
}

function openModal(job) {
  const modal = $("#job-modal");
  modal.dataset.jobId = job.id;
  $("#modal-title").textContent = job.title;
  const attachments = parseAttachments(job.attachments);
  const unansweredInvites = getUnansweredInvites(job);
  const hourly = formatHourlyRate(job);
  $("#modal-meta").innerHTML = [
    modalMetaChipHtml(`Published: ${formatDate(job.published_at)}`),
    modalMetaChipHtml(`Proposals: ${job.total_applicants ?? "—"}`),
    modalMetaChipHtml(`Invites: ${job.total_invites_sent ?? "—"}`, unansweredInvites > 0 ? "alert" : ""),
    modalMetaChipHtml(
      `Interviews: ${job.total_interviewed ?? "—"}${
        job.total_interviewed > 0 && unansweredInvites > 0 ? " (only invite interviewing)" : ""
      }`,
      job.total_interviewed > 0 ? "positive" : unansweredInvites > 0 ? "alert" : ""
    ),
    (job.total_hired || 0) > 0 ? modalMetaChipHtml(`Hired: ${job.total_hired}`, "hired") : null,
    unansweredInvites > 0 ? modalMetaChipHtml(`Unanswered invites: ${unansweredInvites}`, "alert") : null,
    hourly ? modalMetaChipHtml(`Hourly rate: ${hourly}`, "hourly") : null,
    hasMeaningfulFixedBudget(job)
      ? modalMetaChipHtml(
          `Fixed budget: ${formatMoney(job.budget_amount, job.budget_currency, job.budget_display)}`,
          "fixed"
        )
      : null,
    modalMetaChipHtml(`Client hires: ${job.client_total_hires ?? "—"}`, (job.client_total_hires || 0) > 0 ? "client-hired" : ""),
    modalMetaChipHtml(`Client spent: ${formatMoney(job.client_total_spent, job.client_spent_currency)}`),
    job.preferred_locations ? modalMetaChipHtml(`Location: ${job.preferred_locations}`, "location") : null,
    attachments.length ? modalMetaChipHtml(`Files: ${attachments.map((a) => a.fileName).join(", ")}`) : null,
  ]
    .filter(Boolean)
    .join("");

  $("#modal-description").textContent = job.description || "No description.";
  renderModalClassify(job);
  const link = $("#modal-link");
  link.href = job.job_url || "#";
  link.style.display = job.job_url ? "inline-block" : "none";
  $("#job-modal").classList.remove("hidden");
}

function escapeHtml(str) {
  if (str == null) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function loadScrapeStatus() {
  try {
    state.scrapeStatus = await api("/api/jobs/scrape/status");
    const btn = $("#btn-scrape");
    if (state.scrapeStatus && !state.scrapeStatus.allowed) {
      btn.disabled = true;
      btn.title = `Cooldown: try again after ${state.scrapeStatus.next_allowed_at}`;
    } else {
      btn.disabled = false;
      btn.title = "Read-only scrape via official Upwork API";
    }
  } catch {
    state.scrapeStatus = null;
  }
}

async function runScrape() {
  await loadScrapeStatus();
  const limits = state.scrapeStatus || {};
  const maxPerKw = limits.max_jobs_per_keyword || 40;
  const cooldown = limits.min_hours_between_scrapes || 6;

  const confirmed = window.confirm(
    "Safe scrape (read-only official API):\n\n" +
      "• Does NOT submit proposals or send messages\n" +
      "• Does NOT scrape the Upwork website in a browser\n" +
      `• Fetches up to ~${maxPerKw} jobs per keyword with delays between requests\n` +
      `• Next scrape blocked for ${cooldown} hours after this run\n\n` +
      "Continue?"
  );
  if (!confirmed) return;

  const btn = $("#btn-scrape");
  btn.disabled = true;
  btn.textContent = "Scraping…";
  showStatus("Running safe read-only scrape…", "info");

  try {
    const result = await api("/api/jobs/scrape", { method: "POST" });
    showStatus(
      `Done — ${result.jobs_found} processed (${result.jobs_new} new, ${result.jobs_updated} updated)`,
      "info"
    );
    state.page = 1;
    await loadJobs();
    await loadScrapeStatus();
  } catch (err) {
    showStatus(err.message, "error");
    await loadScrapeStatus();
  } finally {
    btn.textContent = "Run Scrape";
  }
}

function bindEvents() {
  $("#btn-auth").addEventListener("click", () => {
    window.location.href = "/api/auth/login";
  });

  $("#btn-scrape").addEventListener("click", runScrape);

  $("#btn-add-keyword").addEventListener("click", async () => {
    const input = $("#keyword-input");
    const word = input.value.trim();
    if (!word) return;
    try {
      await api("/api/keywords", { method: "POST", body: JSON.stringify({ word }) });
      input.value = "";
      await loadKeywords();
    } catch (err) {
      showStatus(err.message, "error");
    }
  });

  $("#keyword-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") $("#btn-add-keyword").click();
  });

  let searchTimer;
  $("#search-input").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.search = e.target.value.trim();
      state.page = 1;
      loadJobs();
    }, 300);
  });

  $("#keyword-filter").addEventListener("change", (e) => {
    state.keyword = e.target.value;
    state.page = 1;
    loadJobs();
  });

  $("#bid-filter").addEventListener("change", (e) => {
    state.bidLabel = e.target.value;
    state.page = 1;
    loadJobs();
  });

  $("#sort-by").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    state.page = 1;
    loadJobs();
  });

  $("#sort-order").addEventListener("change", (e) => {
    state.sortOrder = e.target.value;
    state.page = 1;
    loadJobs();
  });

  document.querySelectorAll("#jobs-table th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const field = th.dataset.sort;
      if (state.sortBy === field) {
        state.sortOrder = state.sortOrder === "asc" ? "desc" : "asc";
      } else {
        state.sortBy = field;
        state.sortOrder = "desc";
      }
      $("#sort-by").value = state.sortBy;
      $("#sort-order").value = state.sortOrder;
      state.page = 1;
      loadJobs();
    });
  });

  $("#btn-prev").addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      loadJobs();
    }
  });

  $("#btn-next").addEventListener("click", () => {
    state.page += 1;
    loadJobs();
  });

  $("#modal-close").addEventListener("click", () => $("#job-modal").classList.add("hidden"));
  $("#job-modal").addEventListener("click", (e) => {
    if (e.target.id === "job-modal") $("#job-modal").classList.add("hidden");
  });
}

async function init() {
  bindEvents();
  await checkAuth();
  await loadScrapeStatus();
  await loadKeywords();
  await loadClassificationStats();
  await loadJobs();

  const params = new URLSearchParams(window.location.search);
  if (params.get("auth") === "success") {
    showStatus("Upwork connected successfully!", "info");
    window.history.replaceState({}, "", "/");
    await checkAuth();
  }
}

init();
