const state = {
  page: 1,
  pageSize: 25,
  sortBy: localStorage.getItem("sortBy") || "published_at",
  sortOrder: "desc",
  daysLimit: localStorage.getItem("daysLimit") || "",
  search: "",
  keyword: "",
  bidLabel: "",
  customExclude: localStorage.getItem("customExclude") !== "false",
  budgetFilter: localStorage.getItem("budgetFilter") === "true",
  hourlyMin: localStorage.getItem("hourlyMin") || "",
  hourlyMax: localStorage.getItem("hourlyMax") || "",
  fixedMin: localStorage.getItem("fixedMin") || "",
  fixedMax: localStorage.getItem("fixedMax") || "",
  jobs: [],
  total: 0,
  scrapeStatus: null,
};

const $ = (sel) => document.querySelector(sel);

function parseOptionalNumber(value) {
  if (value === "" || value == null) return null;
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function saveBudgetFilterState() {
  localStorage.setItem("budgetFilter", state.budgetFilter ? "true" : "false");
  localStorage.setItem("hourlyMin", state.hourlyMin);
  localStorage.setItem("hourlyMax", state.hourlyMax);
  localStorage.setItem("fixedMin", state.fixedMin);
  localStorage.setItem("fixedMax", state.fixedMax);
}

function showStatus(message, type = "info") {
  const el = $("#status-message");
  el.textContent = message;
  el.className = `status-message ${type}`;
  if (type === "info") {
    setTimeout(() => el.classList.add("hidden"), 5000);
  }
}

// The API sends naive UTC timestamps (no Z), which the browser would otherwise
// read as local time — hours off, and negative ages for recent jobs.
function parseUtc(iso) {
  if (!iso) return null;
  const hasZone = /[Zz]$|[+-]\d{2}:?\d{2}$/.test(iso);
  const date = new Date(hasZone ? iso : `${iso}Z`);
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatDate(iso) {
  const date = parseUtc(iso);
  if (!date) return "—";
  return date.toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

// "3h ago" / "2d ago" — how long since the job was posted.
function formatAge(iso) {
  const date = parseUtc(iso);
  if (!date) return "";
  const seconds = (Date.now() - date.getTime()) / 1000;
  if (seconds < 0) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  const months = Math.floor(days / 30);
  return `${months}mo ago`;
}

// Fresher jobs are worth bidding on sooner, so colour-band the age.
function jobAgeHtml(iso) {
  const date = parseUtc(iso);
  if (!date) return "";
  const hours = (Date.now() - date.getTime()) / 3600000;
  const band = hours < 6 ? "fresh" : hours < 24 ? "recent" : hours < 72 ? "aging" : "old";
  return `<span class="job-age ${band}">${formatAge(iso)}</span>`;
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

  // Print the currency once ("USD 30-45/hr"), not on both ends of the range —
  // the repeat was making the budget column much wider than it needs to be.
  if (min != null && max != null) {
    if (Number(min) === Number(max)) return `${formatAmount(min, currency)}/hr`;
    return `${formatAmount(min, currency)}-${Number(max).toLocaleString()}/hr`;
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
      el.textContent =
        `Me: ★${stats.human_i_bid} bid · ${stats.human_bid} can bid · ${stats.human_not_bid} can't · ` +
        `${stats.unclassified} unlabeled · ML: ${stats.ml_bid} bid · ${stats.ml_not_bid} skip`;
    }
  } catch {
    /* ignore */
  }
}

const BID_FILTER_LABELS = {
  unclassified: "unclassified",
  unclassified_ml_bid: "unclassified · ML bid",
  unclassified_ml_not_bid: "unclassified · ML no bid",
  unclassified_no_ml: "unclassified · no ML",
  human_bid: "can bid",
  human_not_bid: "can't bid",
  human_i_bid: "I bid",
  ml_bid: "ALL ML bid — includes labeled",
  ml_not_bid: "ALL ML no bid — includes labeled",
};

// Show which classification filter is active next to the count. The two ml_*
// filters deliberately include already-labeled jobs, which is easy to mistake
// for a bug, so the count spells it out.
function renderJobCount() {
  const filterNote = BID_FILTER_LABELS[state.bidLabel]
    ? ` · ${BID_FILTER_LABELS[state.bidLabel]}`
    : "";
  $("#job-count").textContent = `${state.total} job(s)${
    state.customExclude ? " · quality ON" : ""
  }${filterNote}`;
}

// Does a job still belong in the list under the active classification filter?
// Mirrors _apply_label_filter() in app/routers/jobs.py — keep the two in sync.
function matchesBidFilter(job, filter) {
  switch (filter) {
    case "":
    case undefined:
    case null:
      return true;
    case "unclassified":
      return job.bid_label == null;
    case "unclassified_ml_bid":
      return job.bid_label == null && job.ml_label === "bid";
    case "unclassified_ml_not_bid":
      return job.bid_label == null && job.ml_label === "not_bid";
    case "unclassified_no_ml":
      return job.bid_label == null && job.ml_label == null;
    case "human_bid":
    case "bid":
      return job.bid_label === "bid";
    case "human_not_bid":
    case "not_bid":
      return job.bid_label === "not_bid";
    case "human_i_bid":
      return job.bid_label === "i_bid";
    case "ml_bid":
      return job.ml_label === "bid";
    case "ml_not_bid":
      return job.ml_label === "not_bid";
    default:
      return true;
  }
}

// Drop a row that no longer matches the active filter, and keep state.jobs and
// the total count in step so pagination and modal navigation stay correct.
function removeJobFromList(jobId) {
  const idx = state.jobs.findIndex((j) => j.id === jobId);
  if (idx >= 0) {
    state.jobs.splice(idx, 1);
    state.total = Math.max(0, state.total - 1);
  }
  const row = $(`#jobs-body tr[data-id="${jobId}"]`);
  if (row) row.remove();

  renderJobCount();

  if (!state.jobs.length) {
    $("#jobs-body").innerHTML =
      '<tr><td colspan="14" class="empty">No jobs match your filters.</td></tr>';
  }
  return idx;
}

async function classifyJob(jobId, action) {
  const body =
    action === "clear"
      ? { label: null }
      : action === "verify"
        ? { verify: true }
        : { label: action };

  const updated = await api(`/api/jobs/${jobId}/classify`, {
    method: "PATCH",
    body: JSON.stringify(body),
  });

  const idx = state.jobs.findIndex((j) => j.id === jobId);
  if (idx >= 0) state.jobs[idx] = updated;

  const modal = $("#job-modal");
  const modalOpen = !modal.classList.contains("hidden");
  const modalJobId = Number(modal.dataset.jobId);
  const fromModal = modalOpen && modalJobId === jobId;
  const advances =
    fromModal &&
    (action === "bid" || action === "not_bid" || action === "i_bid" || action === "verify");

  // If the new label pushes this job out of the active filter (e.g. labelling
  // while viewing "Unclassified"), drop the row instead of leaving a stale one
  // that contradicts the filter.
  const stillMatches = matchesBidFilter(updated, state.bidLabel);

  if (!stillMatches) {
    removeJobFromList(jobId);
    // The removal shifts the next job into this index, so advance to `idx`
    // itself rather than idx + 1.
    if (advances) {
      openAdjacentJob(idx, 0, { closeIfNone: true });
    } else if (fromModal) {
      $("#job-modal").classList.add("hidden");
      delete $("#job-modal").dataset.jobId;
    }
    loadClassificationStats();
    return updated;
  }

  // Patch just this row instead of re-rendering the table, so labelling from the
  // list never moves the page under the cursor.
  updateJobRow(updated);

  if (advances) {
    openAdjacentJob(idx, 1, { closeIfNone: true });
    loadClassificationStats();
    return updated;
  }

  if (fromModal) {
    renderModalClassify(updated);
  }

  loadClassificationStats();
  return updated;
}

// Re-render a single <tr> in place. Keeps scroll position and avoids the full
// loadJobs() round-trip that used to jump the list back to the top.
function updateJobRow(job) {
  const row = $(`#jobs-body tr[data-id="${job.id}"]`);
  if (!row) return;
  row.className =
    job.bid_label === "bid" ? "row-bid" : job.bid_label === "not_bid" ? "row-not-bid" : "";
  const titleCell = row.querySelector(".job-title");
  if (titleCell) {
    titleCell.innerHTML = `${labelBadgeHtml(job)}${signalBadgesHtml(job)}<span class="job-title-row">${escapeHtml(
      job.title
    )}${upworkLinkHtml(job)}</span>`;
  }
  const classifyCell = row.querySelector(".classify-cell");
  if (classifyCell) {
    classifyCell.innerHTML = classifyButtonsHtml(job, true);
    bindClassifyButtons(classifyCell);
  }
}

// Move the modal to the previous/next job in the current list.
// step = +1 for next, -1 for previous.
function openAdjacentJob(fromIndex, step, { closeIfNone = false } = {}) {
  const modal = $("#job-modal");
  const target = fromIndex + step;

  if (target >= 0 && target < state.jobs.length) {
    openModal(state.jobs[target]);
    scrollRowIntoView(state.jobs[target].id);
    return true;
  }

  if (closeIfNone) {
    modal.classList.add("hidden");
    delete modal.dataset.jobId;
  }
  return false;
}

function currentModalIndex() {
  const modal = $("#job-modal");
  if (modal.classList.contains("hidden")) return -1;
  return state.jobs.findIndex((j) => j.id === Number(modal.dataset.jobId));
}

// Keep the underlying row visible so closing the modal lands you in context
// rather than back at the top of the table.
function scrollRowIntoView(jobId) {
  const row = $(`#jobs-body tr[data-id="${jobId}"]`);
  if (row) row.scrollIntoView({ block: "nearest" });
}

function classifyButtonsHtml(job, compact = false) {
  const bidActive = job.bid_label === "bid" ? " active" : "";
  const notActive = job.bid_label === "not_bid" ? " active" : "";
  const iBidActive = job.bid_label === "i_bid" ? " active" : "";
  const clearBtn =
    job.bid_label && !compact
      ? `<button type="button" class="btn-clear-label" data-action="clear" data-id="${job.id}">Clear my label</button>`
      : "";
  const verifyBtn =
    !compact && !job.bid_label && job.ml_label
      ? `<button type="button" class="btn-verify-ml" data-action="verify" data-id="${job.id}">Verify ML</button>`
      : "";

  return `<div class="classify-btns">
    <button type="button" class="btn-not-bid${notActive}" data-action="not_bid" data-id="${job.id}">Can't bid</button>
    <button type="button" class="btn-bid${bidActive}" data-action="bid" data-id="${job.id}">Can bid</button>
    <button type="button" class="btn-i-bid${iBidActive}" data-action="i_bid" data-id="${job.id}">I bid ✓</button>
    ${verifyBtn}
    ${clearBtn}
  </div>`;
}

const OUTCOME_LABELS = {
  no_response: "No response",
  replied: "Replied",
  interviewed: "Interviewed",
  offer: "Offer",
  completed: "Completed",
};

function humanLabelBadgeHtml(job) {
  if (job.bid_label === "i_bid") {
    const outcome = job.bid_outcome
      ? `<span class="label-badge outcome outcome-${job.bid_outcome}">${
          OUTCOME_LABELS[job.bid_outcome] || job.bid_outcome
        }</span>`
      : "";
    return `<span class="label-badge i-bid human">★ I bid</span>${outcome}`;
  }
  if (job.bid_label === "bid") {
    return '<span class="label-badge bid human">✓ Can bid</span>';
  }
  if (job.bid_label === "not_bid") {
    return '<span class="label-badge not-bid human">✓ Can\'t bid</span>';
  }
  return "";
}

// Keep near-certain scores distinguishable: 99.99% and 99.94% both round to
// "100%", which makes a probability-ordered list look mis-sorted.
function formatMlProbability(value) {
  const pct = value * 100;
  if (pct >= 99.5 && pct < 100) return `${(Math.floor(pct * 100) / 100).toFixed(2)}%`;
  return `${Math.round(pct)}%`;
}

// Cosine similarity between the job text and the profile, 0-100.
// Banded so the list can be skimmed: strong matches stand out from noise.
function profileMatchHtml(job) {
  const score = job.profile_match_score;
  if (score == null) return '<span class="match-score none" title="Not scored yet — run Resync profile">—</span>';
  const band = score >= 60 ? "high" : score >= 45 ? "mid" : score >= 30 ? "low" : "poor";
  return `<span class="match-score ${band}" title="Profile similarity">${score.toFixed(1)}</span>`;
}

function mlLabelBadgeHtml(job) {
  if (!job.ml_label) return "";
  const prob =
    job.ml_bid_probability != null ? ` ${formatMlProbability(job.ml_bid_probability)}` : "";
  if (job.ml_label === "bid") {
    return `<span class="label-badge ml ml-bid">ML: bid${prob}</span>`;
  }
  if (job.ml_label === "not_bid") {
    return `<span class="label-badge ml ml-not-bid">ML: no bid${prob}</span>`;
  }
  return "";
}

function labelBadgeHtml(job) {
  const human = humanLabelBadgeHtml(job);
  const ml = mlLabelBadgeHtml(job);
  if (!human && !ml) return "";
  return `<div class="label-row">${human}${ml}</div>`;
}

function upworkLinkHtml(job) {
  if (!job.job_url) return "";
  return `<a href="${escapeHtml(job.job_url)}" class="btn-upwork-link" target="_blank" rel="noopener noreferrer">Upwork</a>`;
}

function locationBlocksIndia(job) {
  const pref = (job.preferred_locations || "").trim();
  if (!pref) return false;
  return !pref.toLowerCase().includes("india");
}

function locationBarrierHtml(job) {
  const hasLocationPreference = Boolean(job.preferred_locations);
  if (!(job.location_mandatory || (job.preferred_locations && job.preferred_locations.length))) {
    return "—";
  }
  const blocks = locationBlocksIndia(job);
  // Show each country on its own line so the column can stay narrow instead of
  // stretching to fit a long comma-separated list.
  const countries = (job.preferred_locations || "")
    .split(",")
    .map((part) => part.trim())
    .filter(Boolean);
  const detail = countries.length
    ? `<ul class="location-list">${countries
        .map((c) => `<li>${escapeHtml(c)}</li>`)
        .join("")}</ul>`
    : "";
  return `<span class="location-yes ${job.location_mandatory ? "required" : "preferred"}${
    blocks ? " location-blocks-india" : ""
  }">${job.location_mandatory ? "Required" : "Preferred"}${
    blocks ? " (no India)" : ""
  }</span>${detail}`;
}

function updateQualityFilterUi() {
  const label = $("#custom-exclude-label");
  const badge = $("#custom-exclude-state");
  const on = Boolean(state.customExclude);
  if (label) label.classList.toggle("is-on", on);
  if (badge) badge.textContent = on ? "ON" : "OFF";
}

function getUnansweredInvites(job) {
  if (job.total_unanswered_invites != null) {
    return Math.max(0, Number(job.total_unanswered_invites));
  }
  const invites = Number(job.total_invites_sent || 0);
  const interviews = Number(job.total_interviewed || 0);
  if (invites <= 0 || interviews >= invites) return 0;
  return invites - interviews;
}

// Invite-only: (invites sent - unanswered invites) >= interviewed > 0.
// interviewed > (invites - unanswered) means the client is interviewing
// proposal applicants too, which is a good sign — not invite-only.
// Needs real unanswered data; deriving it would make every job look invite-only.
function isInviteOnlyInterviewing(job) {
  const interviews = Number(job.total_interviewed || 0);
  if (interviews <= 0) return false;
  if (job.total_unanswered_invites == null || job.total_invites_sent == null) return false;
  const answered = Number(job.total_invites_sent) - Number(job.total_unanswered_invites);
  return answered >= interviews;
}

function signalBadgesHtml(job) {
  const badges = [];
  const unansweredInvites = getUnansweredInvites(job);

  if ((job.total_hired || 0) > 0) {
    badges.push(`<span class="signal-badge hired">Hired: ${job.total_hired}</span>`);
  }

  if ((job.total_interviewed || 0) > 0) {
    const inviteOnlyNote = isInviteOnlyInterviewing(job) ? " (invite-only)" : "";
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

function parseSkills(raw) {
  if (!raw) return [];
  return String(raw)
    .split(",")
    .map((skill) => skill.trim())
    .filter(Boolean);
}

function bindClassifyButtons(root) {
  root.querySelectorAll("[data-action]").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      const id = Number(btn.dataset.id);
      const action = btn.dataset.action;
      try {
        await classifyJob(id, action);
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
  if (state.customExclude) params.set("custom_exclude", "true");
  const daysLimit = parseOptionalNumber(state.daysLimit);
  if (daysLimit != null && daysLimit >= 1) params.set("days", String(Math.floor(daysLimit)));
  if (state.budgetFilter) {
    params.set("budget_filter", "true");
    const hourlyMin = parseOptionalNumber(state.hourlyMin);
    const hourlyMax = parseOptionalNumber(state.hourlyMax);
    const fixedMin = parseOptionalNumber(state.fixedMin);
    const fixedMax = parseOptionalNumber(state.fixedMax);
    if (hourlyMin != null) params.set("hourly_min", String(hourlyMin));
    if (hourlyMax != null) params.set("hourly_max", String(hourlyMax));
    if (fixedMin != null) params.set("fixed_min", String(fixedMin));
    if (fixedMax != null) params.set("fixed_max", String(fixedMax));
  }

  const tbody = $("#jobs-body");
  tbody.innerHTML = '<tr><td colspan="14" class="empty">Loading…</td></tr>';

  try {
    const data = await api(`/api/jobs?${params}`);
    state.jobs = data.jobs;
    state.total = data.total;
    renderJobs();
    updatePagination(data);
    updateSortHeaders();
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="14" class="empty">${escapeHtml(err.message)}</td></tr>`;
  }
}

function renderJobs() {
  const tbody = $("#jobs-body");
  renderJobCount();

  if (!state.jobs.length) {
    tbody.innerHTML = '<tr><td colspan="14" class="empty">No jobs match your filters.</td></tr>';
    return;
  }

  tbody.innerHTML = state.jobs
    .map((job) => {
      const attachments = parseAttachments(job.attachments);
      const unansweredInvites = getUnansweredInvites(job);
      const hasInviteOnlyInterviews = isInviteOnlyInterviewing(job);
      const hasLocationPreference = Boolean(job.preferred_locations);
      const locBarrier = locationBarrierHtml(job);

      const clientParts = [job.client_country, job.client_city].filter(Boolean).join(", ");
      const rowClass =
        job.bid_label === "bid" ? "row-bid" : job.bid_label === "not_bid" ? "row-not-bid" : "";

      return `<tr data-id="${job.id}" class="${rowClass}">
        <td class="job-title">${labelBadgeHtml(job)}${signalBadgesHtml(job)}<span class="job-title-row">${escapeHtml(job.title)}${upworkLinkHtml(job)}</span></td>
        <td>${profileMatchHtml(job)}</td>
        <td>${formatDate(job.published_at)}${jobAgeHtml(job.published_at)}</td>
        <td>${job.total_applicants ?? "—"}</td>
        <td class="${unansweredInvites > 0 ? "metric-alert" : ""}">${job.total_invites_sent ?? "—"}</td>
        <td class="${job.total_interviewed > 0 ? "metric-positive" : unansweredInvites > 0 ? "metric-alert" : ""}">${
          job.total_interviewed ?? "—"
        }${
          hasInviteOnlyInterviews ? `<br><small>(only invite interviewing)</small>` : ""
        }${unansweredInvites > 0 ? `<br><small>Unanswered: ${unansweredInvites}</small>` : ""}</td>
        <td>${budgetHighlightHtml(job)}</td>
        <td>${escapeHtml(clientParts || "—")}<br><small>${job.client_verification || ""}</small></td>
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
      if (e.target.closest("[data-action], .btn-upwork-link")) return;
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
  const mlHint = job.ml_label
    ? `<p class="hint">ML suggests: <strong>${job.ml_label === "bid" ? "bid" : "no bid"}</strong>${
        job.ml_bid_probability != null ? ` (${formatMlProbability(job.ml_bid_probability)} bid confidence)` : ""
      }</p>`
    : `<p class="hint">No ML label yet. Run scrape after training a model.</p>`;
  const current = job.bid_label
    ? `<p class="hint">Your label: <strong>${job.bid_label === "bid" ? "bid" : "no bid"}</strong></p>`
    : `<p class="hint">You have not labeled this job yet.</p>`;
  el.innerHTML = `<h3>My label (used for training)</h3>${current}${mlHint}${classifyButtonsHtml(
    job,
    false
  )}`;
  bindClassifyButtons(el);
}

function updateModalNav(job) {
  const idx = state.jobs.findIndex((j) => j.id === job.id);
  const posEl = $("#modal-position");
  const prevBtn = $("#modal-prev");
  const nextBtn = $("#modal-next");
  if (!posEl || !prevBtn || !nextBtn) return;

  const offset = (state.page - 1) * state.pageSize;
  posEl.textContent = idx >= 0 ? `${offset + idx + 1} / ${state.total}` : "";
  prevBtn.disabled = idx <= 0;
  nextBtn.disabled = idx < 0 || idx >= state.jobs.length - 1;
}

function openModal(job) {
  const modal = $("#job-modal");
  modal.dataset.jobId = job.id;
  $("#modal-title").textContent = job.title;
  const attachments = parseAttachments(job.attachments);
  const unansweredInvites = getUnansweredInvites(job);
  const hourly = formatHourlyRate(job);
  const skills = parseSkills(job.skills);
  $("#modal-meta").innerHTML = [
    modalMetaChipHtml(
      `Published: ${formatDate(job.published_at)}${
        job.published_at ? ` (${formatAge(job.published_at)})` : ""
      }`
    ),
    modalMetaChipHtml(`Proposals: ${job.total_applicants ?? "—"}`),
    skills.length ? modalMetaChipHtml(`Skills: ${skills.length}`) : null,
    modalMetaChipHtml(`Invites: ${job.total_invites_sent ?? "—"}`, unansweredInvites > 0 ? "alert" : ""),
    modalMetaChipHtml(
      `Interviews: ${job.total_interviewed ?? "—"}${
        isInviteOnlyInterviewing(job) ? " (only invite interviewing)" : ""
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
    modalMetaChipHtml(`Client hires: ${job.client_total_hires ?? "—"}`),
    modalMetaChipHtml(`Client spent: ${formatMoney(job.client_total_spent, job.client_spent_currency)}`),
    job.preferred_locations ? modalMetaChipHtml(`Location: ${job.preferred_locations}`, "location") : null,
    attachments.length ? modalMetaChipHtml(`Files: ${attachments.map((a) => a.fileName).join(", ")}`) : null,
  ]
    .filter(Boolean)
    .join("");

  const skillsEl = $("#modal-skills");
  if (skills.length) {
    skillsEl.classList.remove("hidden");
    skillsEl.innerHTML = `
      <h3>Required Skills</h3>
      <div class="modal-skills-list">
        ${skills.map((skill) => `<span class="tag">${escapeHtml(skill)}</span>`).join("")}
      </div>
    `;
  } else {
    skillsEl.classList.add("hidden");
    skillsEl.innerHTML = "";
  }

  $("#modal-description").textContent = job.description || "No description.";
  renderModalClassify(job);
  updateModalNav(job);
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

function formatDuration(totalSeconds) {
  const secs = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = secs % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  if (m > 0) return `${m}m ${String(s).padStart(2, "0")}s`;
  return `${s}s`;
}

// Ticks once a second: elapsed time since the last scrape, plus the remaining
// cooldown while one is active. Timestamps arrive as UTC (…Z).
function renderScrapeTimer() {
  const el = $("#scrape-timer");
  if (!el) return;

  const status = state.scrapeStatus;
  if (!status || !status.last_scrape_at) {
    el.textContent = "";
    el.className = "scrape-timer";
    return;
  }

  const last = new Date(status.last_scrape_at);
  if (Number.isNaN(last.getTime())) {
    el.textContent = "";
    return;
  }

  const now = Date.now();
  const sinceLast = formatDuration((now - last.getTime()) / 1000);

  if (status.scrape_in_progress) {
    el.textContent = `scraping… started ${sinceLast} ago`;
    el.className = "scrape-timer running";
    return;
  }

  if (status.next_allowed_at) {
    const nextAt = new Date(status.next_allowed_at);
    const remainingMs = nextAt.getTime() - now;
    if (remainingMs > 0) {
      el.textContent = `last ${sinceLast} ago · next in ${formatDuration(remainingMs / 1000)}`;
      el.className = "scrape-timer cooldown";
      return;
    }
    // Cooldown just elapsed — re-enable the button without needing a reload
    if ($("#btn-scrape").disabled) loadScrapeStatus();
  }

  el.textContent = `last scrape ${sinceLast} ago`;
  el.className = "scrape-timer ready";
}

async function loadScrapeStatus() {
  try {
    state.scrapeStatus = await api("/api/jobs/scrape/status");
    const btn = $("#btn-scrape");
    if (state.scrapeStatus && !state.scrapeStatus.allowed) {
      btn.disabled = true;
      const hours = state.scrapeStatus.min_hours_between_scrapes;
      btn.title = `Cooldown (${hours}h between runs): try again after ${state.scrapeStatus.next_allowed_at}`;
    } else {
      btn.disabled = false;
      btn.title = "Read-only scrape via official Upwork API";
    }
  } catch {
    state.scrapeStatus = null;
  }

  // Keep the banner's cooldown text in step with the server setting
  const hint = $("#cooldown-hint");
  if (hint && state.scrapeStatus && state.scrapeStatus.min_hours_between_scrapes != null) {
    hint.textContent = `${state.scrapeStatus.min_hours_between_scrapes}h`;
  }

  renderScrapeTimer();
}

// Re-embeds ProfileDescription.md and rescores every job against it. The
// profile is always embedded fresh, so edits to the file take effect here.
async function resyncProfileMatch() {
  const btn = $("#btn-resync-profile");
  let status = null;
  try {
    status = await api("/api/jobs/profile-match/status");
  } catch {
    /* fall through — the resync call reports the real error */
  }

  if (status && !status.profile_exists) {
    showStatus(`Profile file ${status.profile_path} not found.`, "error");
    return;
  }

  const total = status ? status.total : 0;
  const confirmed = window.confirm(
    "Resync profile match:\n\n" +
      `• Re-reads and re-embeds ${status ? status.profile_path : "the profile"}\n` +
      `• Rescores ${total || "all"} job(s) against it\n` +
      "• Jobs whose text is unchanged reuse their cached embedding\n" +
      "• This runs on CPU and can take a few minutes\n\n" +
      "Continue?"
  );
  if (!confirmed) return;

  const original = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Resyncing…";
  showStatus("Re-embedding profile and rescoring jobs — this can take a few minutes…", "info");

  try {
    const result = await api("/api/jobs/profile-match/resync", { method: "POST" });
    showStatus(
      `Profile resynced · ${result.updated} job(s) scored ` +
        `(${result.encoded} newly embedded, ${result.reused} reused` +
        `${result.skipped ? `, ${result.skipped} skipped` : ""})`,
      "success"
    );
    await loadJobs();
  } catch (err) {
    showStatus(`Profile resync failed: ${err.message}`, "error");
  } finally {
    btn.disabled = false;
    btn.textContent = original;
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
      "• ML classifies each scraped job (bid / no bid) as it is saved\n" +
      `• Next scrape blocked for ${cooldown} hours after this run\n\n` +
      "Continue?"
  );
  if (!confirmed) return;

  const btn = $("#btn-scrape");
  btn.disabled = true;
  btn.textContent = "Scraping + ML…";
  showStatus("Running scrape and ML classification…", "info");

  try {
    const result = await api("/api/jobs/scrape", { method: "POST" });
    const mlNote = result.ml_model_loaded === false
      ? " — ML model not loaded"
      : result.jobs_ml_classified != null
        ? `, ${result.jobs_ml_classified} ML classified`
        : "";
    const sample = (result.ml_predictions_sample || [])
      .slice(0, 3)
      .map((p) => `${p.ml_label} (${Math.round((p.ml_bid_probability || 0) * 100)}%)`)
      .join(", ");
    showStatus(
      `Done — ${result.jobs_found} processed (${result.jobs_new} new, ${result.jobs_updated} updated${mlNote})${
        sample ? ` · e.g. ${sample}` : ""
      }${result.ml_classify_error ? ` — ML: ${result.ml_classify_error}` : ""}`,
      result.ml_classify_error ? "error" : "info"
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

  $("#btn-resync-profile").addEventListener("click", resyncProfileMatch);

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

  const customExcludeEl = $("#custom-exclude");
  customExcludeEl.checked = state.customExclude;
  updateQualityFilterUi();
  customExcludeEl.addEventListener("change", (e) => {
    state.customExclude = e.target.checked;
    localStorage.setItem("customExclude", state.customExclude ? "true" : "false");
    updateQualityFilterUi();
    state.page = 1;
    loadJobs();
  });

  const budgetFilterEl = $("#budget-filter");
  const hourlyMinEl = $("#hourly-min");
  const hourlyMaxEl = $("#hourly-max");
  const fixedMinEl = $("#fixed-min");
  const fixedMaxEl = $("#fixed-max");

  budgetFilterEl.checked = state.budgetFilter;
  hourlyMinEl.value = state.hourlyMin;
  hourlyMaxEl.value = state.hourlyMax;
  fixedMinEl.value = state.fixedMin;
  fixedMaxEl.value = state.fixedMax;

  let budgetTimer;
  function scheduleBudgetReload() {
    clearTimeout(budgetTimer);
    budgetTimer = setTimeout(() => {
      saveBudgetFilterState();
      state.page = 1;
      loadJobs();
    }, 300);
  }

  budgetFilterEl.addEventListener("change", (e) => {
    state.budgetFilter = e.target.checked;
    saveBudgetFilterState();
    state.page = 1;
    loadJobs();
  });

  [hourlyMinEl, hourlyMaxEl, fixedMinEl, fixedMaxEl].forEach((el) => {
    el.addEventListener("input", (e) => {
      state.hourlyMin = hourlyMinEl.value.trim();
      state.hourlyMax = hourlyMaxEl.value.trim();
      state.fixedMin = fixedMinEl.value.trim();
      state.fixedMax = fixedMaxEl.value.trim();
      if (state.budgetFilter) scheduleBudgetReload();
      else saveBudgetFilterState();
    });
  });

  $("#sort-by").addEventListener("change", (e) => {
    state.sortBy = e.target.value;
    localStorage.setItem("sortBy", state.sortBy);
    state.page = 1;
    loadJobs();
  });

  const daysLimitInput = $("#days-limit");
  if (daysLimitInput) {
    daysLimitInput.addEventListener("change", (e) => {
      const raw = e.target.value.trim();
      const parsed = parseOptionalNumber(raw);
      state.daysLimit = parsed != null && parsed >= 1 ? String(Math.floor(parsed)) : "";
      e.target.value = state.daysLimit;
      localStorage.setItem("daysLimit", state.daysLimit);
      state.page = 1;
      loadJobs();
    });
  }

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

  $("#modal-prev").addEventListener("click", () => {
    const idx = currentModalIndex();
    if (idx >= 0) openAdjacentJob(idx, -1);
  });
  $("#modal-next").addEventListener("click", () => {
    const idx = currentModalIndex();
    if (idx >= 0) openAdjacentJob(idx, 1);
  });

  // Arrow keys step through jobs while the modal is open; Escape closes it.
  document.addEventListener("keydown", (e) => {
    if ($("#job-modal").classList.contains("hidden")) return;
    if (e.target.matches("input, textarea, select")) return;

    if (e.key === "Escape") {
      $("#job-modal").classList.add("hidden");
      return;
    }
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;

    const idx = currentModalIndex();
    if (idx < 0) return;
    e.preventDefault();
    openAdjacentJob(idx, e.key === "ArrowDown" ? 1 : -1);
  });

  $("#modal-close").addEventListener("click", () => $("#job-modal").classList.add("hidden"));
  $("#job-modal").addEventListener("click", (e) => {
    if (e.target.id === "job-modal") $("#job-modal").classList.add("hidden");
  });
}

// Browsers restore <select>/<input> values across a reload, so a control can show
// a filter that state.* never learned about — the list would then load unfiltered
// while the UI claims a filter is active. Adopt whatever the controls actually show.
function syncStateFromControls() {
  const bidFilter = $("#bid-filter");
  if (bidFilter) state.bidLabel = bidFilter.value || "";

  const search = $("#search-input");
  if (search) state.search = search.value || "";

  const keyword = $("#keyword-filter");
  if (keyword) state.keyword = keyword.value || "";

  const sortBy = $("#sort-by");
  if (sortBy) {
    // Restore the saved sort if the option still exists, else follow the control
    if (state.sortBy && [...sortBy.options].some((o) => o.value === state.sortBy)) {
      sortBy.value = state.sortBy;
    } else if (sortBy.value) {
      state.sortBy = sortBy.value;
    }
  }

  const sortOrder = $("#sort-order");
  if (sortOrder && sortOrder.value) state.sortOrder = sortOrder.value;

  const daysLimit = $("#days-limit");
  if (daysLimit) daysLimit.value = state.daysLimit || "";
}

async function init() {
  bindEvents();
  syncStateFromControls();
  await checkAuth();
  await loadScrapeStatus();
  await loadKeywords();
  // loadKeywords() rebuilds #keyword-filter, dropping any restored selection,
  // so put it back before the list is fetched.
  if (state.keyword) {
    const keywordSelect = $("#keyword-filter");
    if (keywordSelect) keywordSelect.value = state.keyword;
  }
  await loadClassificationStats();
  await loadJobs();

  const params = new URLSearchParams(window.location.search);
  if (params.get("auth") === "success") {
    showStatus("Upwork connected successfully!", "info");
    window.history.replaceState({}, "", "/");
    await checkAuth();
  }

  // Tick the "time since last scrape" display locally, and re-check the server
  // every 60s so a scrape started elsewhere shows up here too.
  setInterval(renderScrapeTimer, 1000);
  setInterval(loadScrapeStatus, 60000);
}

init();
