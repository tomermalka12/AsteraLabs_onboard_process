const $ = (id) => document.getElementById(id);
const ANSI = /\u001b\[[0-9;]*[A-Za-z]/g;
const CHANGE_STATUSES = [
  ["applied", "Applied"], ["preview", "Preview"], ["skipped", "Skipped"],
  ["failed", "Failed"], ["info", "Info"],
];
const onboarding = {
  id: "onboarding",
  name: "Automatic onboarding",
  purpose: "Use emails valid in both services. Runs Azure groups, then Jira and Confluence access, then Atlassian groups, then Bitbucket repo permissions. Invite the target to Bitbucket first; onboarding waits for them to accept.",
  inputs: [
    {key: "source_user", label: "Source user email", type: "email"},
    {key: "target_user", label: "Target user email", type: "email"},
  ],
};
let onboardingInputs = {};

let scripts = [];
let category = "All";
let current = null;
let pollTimer = null;
let viewVersion = 0;
const lastJobs = new Map();

function needsPolling(job) {
  return job.status === "running" || job.jenkins?.status === "pending";
}

async function request(url, options = {}) {
  const res = await fetch(url, { ...options, signal: AbortSignal.timeout(15000) });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(`Request failed (HTTP ${res.status}): ${text.slice(0, 1000)}`);
  }
  return res.json();
}

async function load() {
  try {
    scripts = await request("/api/scripts");
    renderFilters();
    renderGrid();
  } catch (error) {
    $("grid").textContent = `Unable to load scripts: ${error.message}. Refresh the page to retry.`;
  }
}

function renderFilters() {
  const cats = ["All", ...new Set(scripts.map((s) => s.category))];
  $("filters").replaceChildren(...cats.map((c) => {
    const b = document.createElement("button");
    b.className = "chip" + (c === category ? " active" : "");
    b.textContent = c;
    b.onclick = () => { category = c; renderFilters(); renderGrid(); };
    return b;
  }));
}

function renderGrid() {
  const q = $("search").value.toLowerCase();
  const visible = scripts.filter((s) =>
    (category === "All" || s.category === category) &&
    (s.name + s.purpose).toLowerCase().includes(q));
  $("grid").replaceChildren(...visible.map((s) => {
    const card = document.createElement("article");
    card.className = "card";
    const tag = document.createElement("span");
    tag.className = "tag" + (s.category === "Diagnostics" ? " diag" : "");
    tag.textContent = s.category;
    const title = document.createElement("h3");
    title.textContent = s.name;
    const purpose = document.createElement("p");
    purpose.textContent = s.purpose;
    const btn = document.createElement("button");
    btn.className = "btn primary";
    btn.textContent = "Open";
    btn.onclick = () => openModal(s);
    card.append(tag, title, purpose, btn);
    return card;
  }));
}

function openModal(script) {
  clearTimeout(pollTimer);
  viewVersion += 1;
  current = script;
  const workflow = script === onboarding;
  $("modal").classList.toggle("onboarding", workflow);
  $("run").textContent = workflow ? "Start onboarding" : "Run script";
  $("m-title").textContent = script.name;
  $("m-purpose").textContent = script.purpose;
  $("m-warning").classList.toggle("hidden", !workflow && !script.modifies);
  $("m-warning").textContent = workflow
    ? "This adds missing groups and app access in Azure and Atlassian, then Bitbucket repo permissions. If a step fails, earlier additions are not undone."
    : "This script can modify users, groups or permissions.";
  $("onboarding-steps").classList.toggle("hidden", !workflow);
  if (workflow) renderSteps();
  $("status").classList.add("hidden");
  $("output-wrap").classList.add("hidden");
  $("output").textContent = "";
  $("live").classList.add("hidden");
  $("run").disabled = false;
  $("retry-status").classList.add("hidden");
  $("progress-section").classList.add("hidden");
  $("summary").classList.add("hidden");
  $("changes").classList.add("hidden");
  $("group-failures").classList.add("hidden");
  $("errors").classList.add("hidden");
  $("jenkins-tracking").classList.add("hidden");

  $("form").replaceChildren(...script.inputs.map((f) => {
    const label = document.createElement("label");
    label.textContent = f.label;
    let el;
    if (f.type === "select") {
      el = document.createElement("select");
      f.options.forEach((o) => {
        const opt = document.createElement("option");
        opt.value = o;
        opt.textContent = o === "y" ? "Yes - apply changes" : o === "n" ? "No - preview only" : o;
        el.append(opt);
      });
      el.value = f.default || f.options[0];
    } else {
      el = document.createElement("input");
      el.type = f.type || "text";
      el.autocomplete = "off";
      if (workflow) {
        el.required = true;
        el.value = onboardingInputs[f.key] || "";
      }
    }
    el.name = f.key;
    label.append(el);
    return label;
  }));
  $("modal").classList.remove("hidden");
  const job = lastJobs.get(script.id);
  if (job) {
    showJob(job);
    $("run").disabled = job.status === "running";
    if (job.id && needsPolling(job)) poll(job.id, script.id, viewVersion);
  }
  $("modal").querySelector(".panel").scrollTop = 0;
  if (workflow) {
    $("form").oninput = () => $("form").elements.target_user.setCustomValidity("");
    if (job) $("onboarding-steps").scrollIntoView({block: "start"});
    else $("form").elements.source_user.focus();
  } else {
    $("form").oninput = null;
  }
}

function closeModal() {
  viewVersion += 1;
  clearTimeout(pollTimer);
  $("modal").classList.add("hidden");
  if (current === onboarding) $("open-onboarding").focus();
}

function renderSteps(steps = [
  {name: "Azure Mirror User Groups", status: "pending"},
  {name: "Atlassian Grant Jira & Confluence Access", status: "pending"},
  {name: "Atlassian Mirror User Groups", status: "pending"},
  {name: "Bitbucket Mirror Repo Permissions", status: "pending"},
]) {
  const labels = {
    pending: "Waiting", running: "Running", success: "Succeeded", partial: "Completed with issues",
    failed: "Failed", skipped: "Not run",
  };
  $("onboarding-steps").replaceChildren(...steps.map((step, i) => {
    const item = document.createElement("li");
    item.className = step.status;
    const title = document.createElement("strong");
    title.textContent = `${i + 1}. ${step.name}`;
    const status = document.createElement("span");
    status.className = `badge ${step.status}`;
    status.textContent = labels[step.status] + (step.status === "running" ? ` ${step.progress}%` : "");
    item.append(title, status);
    if (step.summary || step.status === "running") {
      const detail = document.createElement("small");
      detail.textContent = step.summary || step.phase;
      item.append(detail);
    }
    return item;
  }));
}

function renderChanges(job) {
  const changes = job.changes || [];
  const finished = job.status !== "running";
  $("changes").classList.toggle("hidden", !changes.length && !finished);
  const counts = CHANGE_STATUSES
    .map(([status, label]) => [label, changes.filter((c) => c.status === status).length])
    .filter(([, n]) => n > 0)
    .map(([label, n]) => `${n} ${label}`);
  $("changes-counts").textContent = changes.length
    ? counts.join(" · ")
    : "This script did not report any changes.";
  $("changes-list").replaceChildren(...changes.map((c) => {
    const li = document.createElement("li");
    const badge = document.createElement("span");
    badge.className = "change-status " + c.status;
    badge.textContent = (CHANGE_STATUSES.find(([s]) => s === c.status) || [, c.status])[1];
    const text = document.createElement("span");
    text.textContent = `${c.action}: ${c.target}` + (c.detail ? ` - ${c.detail}` : "");
    li.append(badge, text);
    return li;
  }));
}

function renderErrors(job) {
  const errors = [...(job.issues || [])];
  if (!job.group_failures) {
    (job.changes || []).filter((c) => c.status === "failed").forEach((c) => {
      errors.push(`${c.action}: ${c.target}` + (c.detail ? ` - ${c.detail}` : ""));
    });
  }
  const unique = [...new Set(errors)];
  $("errors").classList.toggle("hidden", !unique.length);
  $("errors-list").replaceChildren(...unique.map((error) => {
    const li = document.createElement("li");
    li.textContent = error;
    return li;
  }));
}

function showJob(job) {
  if (current === onboarding) {
    renderSteps(job.steps);
    const failures = job.group_failures || [];
    $("group-failures").classList.toggle("hidden", !failures.length);
    $("group-failures-list").replaceChildren(...failures.map(({service, group, detail}) => {
      const item = document.createElement("li");
      item.textContent = `${service}: ${group}${detail ? ` - ${detail}` : ""}`;
      return item;
    }));
    for (const input of $("form").elements) input.readOnly = job.status === "running";
  }
  const badge = $("status");
  badge.className = "badge " + job.status;
  badge.textContent = job.status === "running" ? "Running..." :
    job.status === "partial" ? "Completed with issues" :
    job.status === "success" ? "Succeeded" : job.steps ? "Failed" : `Failed (exit ${job.exit_code})`;
  $("progress-section").className = "run-progress " + job.status;
  $("progress-phase").textContent = job.phase;
  const track = $("progress-track");
  const fill = $("progress-fill");
  const percent = $("progress-percent");
  track.classList.toggle("indeterminate", job.progress === null && job.status === "running");
  if (job.progress === null) {
    fill.style.width = job.status === "running" ? "" : "0%";
    track.removeAttribute("aria-valuenow");
    percent.textContent = job.status === "running" ? "Starting…" : "Stopped";
  } else {
    fill.style.width = `${job.progress}%`;
    track.setAttribute("aria-valuenow", job.progress);
    percent.textContent = `${job.progress}%`;
  }
  const end = job.finished_at || Date.now() / 1000;
  $("progress-elapsed").textContent = job.started_at
    ? `Elapsed ${formatElapsed(end - job.started_at)}` : "";
  $("summary").className = "run-summary " + job.status + (job.status === "running" ? " hidden" : "");
  $("summary-title").textContent = job.status === "success" ? "Run complete" :
    job.status === "partial" ? "Completed with issues" : "Run issue summary";
  $("summary-text").textContent = job.summary || "";
  renderChanges(job);
  renderErrors(job);
  $("retry-status").classList.add("hidden");
  const tracking = job.jenkins;
  const trackingVisible = tracking && tracking.status !== "disabled";
  $("jenkins-tracking").className = "run-summary" +
    (tracking?.status === "failed" ? " failed" : "") + (trackingVisible ? "" : " hidden");
  $("jenkins-message").textContent = tracking?.error ||
    (tracking?.status === "pending" ? "Requesting an observer build..." :
      "Observer build requested. Jenkins tracks this run without executing the script again.");
  const link = $("jenkins-link");
  link.classList.toggle("hidden", !tracking?.url);
  if (tracking?.url) link.href = tracking.url;
  else link.removeAttribute("href");
  renderLive(job);
  const out = $("output");
  $("output-wrap").classList.remove("hidden");
  out.textContent = job.output.join("\n").replace(ANSI, "");
  out.scrollTop = out.scrollHeight;
}

function formatElapsed(seconds) {
  const s = Math.max(0, Math.floor(seconds));
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

// Classifies a raw output line so the live feed can color it.
function lineKind(text) {
  if (/[✖✗]|\b(error|failed(?! 0\b)|exception|traceback)\b/i.test(text)) return "bad";
  if (/[✔✓]|\b(success|granted|added|matched|found)\b/i.test(text)) return "ok";
  if (/[•]|\bskipp?ed\b|\bwarning\b/i.test(text)) return "skip";
  return "info";
}

function renderLive(job) {
  const lines = job.output
    .map((l) => l.replace(ANSI, "").trim())
    .filter((l) => l && !/^[=\-_\s]+$/.test(l) && !l.startsWith("ASTERA_"));
  $("live").classList.toggle("hidden", !lines.length);
  $("live").classList.toggle("done", job.status !== "running");
  const last = lines[lines.length - 1] || "";
  $("live-now").textContent = job.status === "running" ? `Now: ${job.steps ? job.phase : last}` : "Finished";
  $("live-feed").replaceChildren(...lines.slice(-12).reverse().map((text) => {
    const li = document.createElement("li");
    li.className = lineKind(text);
    li.textContent = text;
    return li;
  }));
}

function showProblem(message) {
  $("summary").className = "run-summary failed";
  $("summary-title").textContent = "Unable to confirm run status";
  $("summary-text").textContent = message;
  $("errors").classList.add("hidden");
  $("status").className = "badge failed";
  $("status").textContent = "Connection / request issue";
}

async function poll(jobId, scriptId, version) {
  try {
    const job = await request(`/api/jobs/${jobId}`);
    lastJobs.set(scriptId, job);
    if (version !== viewVersion) return;
    showJob(job);
    $("run").disabled = job.status === "running";
    if (needsPolling(job)) {
      pollTimer = setTimeout(() => poll(jobId, scriptId, version), 1000);
    } else {
      $("run").disabled = false;
    }
  } catch (error) {
    if (version !== viewVersion) return;
    showProblem(`${error.message}. The script may still be running. Refresh its status before starting another run.`);
    $("retry-status").classList.remove("hidden");
  }
}

async function run() {
  const scriptId = current.id;
  const workflow = current === onboarding;
  if (workflow && !$("form").reportValidity()) return;
  const inputs = Object.fromEntries(new FormData($("form")).entries());
  if (workflow) {
    if (inputs.source_user.toLowerCase() === inputs.target_user.toLowerCase()) {
      $("form").elements.target_user.setCustomValidity("Choose a different target user.");
      $("form").reportValidity();
      return;
    }
    if (!confirm(`Add ${inputs.target_user} to missing groups from ${inputs.source_user} in Azure, grant Jira and Confluence access, add missing Atlassian groups, then mirror Bitbucket repo permissions once they accept the Bitbucket invitation?`)) return;
    onboardingInputs = inputs;
  } else if (current.modifies && !confirm(`Run "${current.name}"? This can change data.`)) return;
  const version = ++viewVersion;
  clearTimeout(pollTimer);
  $("run").disabled = true;
  const starting = {
    status: "running", progress: workflow ? 0 : null, phase: workflow ? "Starting onboarding" : "Starting script",
    output: [], summary: null, issues: [],
  };
  if (workflow) lastJobs.set(scriptId, starting);
  showJob(starting);
  if (workflow) $("onboarding-steps").scrollIntoView({block: "start"});
  try {
    const job = await request(workflow ? "/api/onboarding/run" : `/api/scripts/${scriptId}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(workflow ? {...inputs, confirm: true} : {inputs}),
    });
    lastJobs.set(scriptId, job);
    if (version !== viewVersion) {
      if (workflow && current === onboarding && !$("modal").classList.contains("hidden")) openModal(onboarding);
      return;
    }
    showJob(job);
    $("run").disabled = job.status === "running";
    if (needsPolling(job)) {
      poll(job.id, scriptId, version);
    } else {
      $("run").disabled = false;
    }
  } catch (error) {
    if (workflow) lastJobs.delete(scriptId);
    if (version !== viewVersion && !(workflow && current === onboarding)) return;
    if (workflow) {
      $("progress-section").classList.add("hidden");
      for (const input of $("form").elements) input.readOnly = false;
    }
    showProblem(`${error.message}. If the connection was interrupted, the run may have started; check before retrying.`);
    $("run").disabled = false;
  }
}

$("search").oninput = renderGrid;
$("open-onboarding").onclick = () => openModal(onboarding);
$("close").onclick = closeModal;
$("run").onclick = run;
$("retry-status").onclick = () => {
  const job = lastJobs.get(current.id);
  if (job) poll(job.id, current.id, viewVersion);
};
$("modal").onclick = (e) => { if (e.target === $("modal")) closeModal(); };
load();
