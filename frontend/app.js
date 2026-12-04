const $ = (id) => document.getElementById(id);
const ANSI = /\u001b\[[0-9;]*[A-Za-z]/g;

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
  $("m-title").textContent = script.name;
  $("m-purpose").textContent = script.purpose;
  $("m-warning").classList.toggle("hidden", !script.modifies);
  $("status").classList.add("hidden");
  $("output").classList.add("hidden");
  $("output").textContent = "";
  $("run").disabled = false;
  $("retry-status").classList.add("hidden");
  $("progress-section").classList.add("hidden");
  $("summary").classList.add("hidden");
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
      el.type = "text";
      el.autocomplete = "off";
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
    if (needsPolling(job)) poll(job.id, script.id, viewVersion);
  }
}

function closeModal() {
  viewVersion += 1;
  clearTimeout(pollTimer);
  $("modal").classList.add("hidden");
}

function showJob(job) {
  const badge = $("status");
  badge.className = "badge " + job.status;
  badge.textContent = job.status === "running" ? "Running..." :
    job.status === "success" ? "Succeeded" : `Failed (exit ${job.exit_code})`;
  $("progress-section").className = "run-progress " + job.status;
  $("progress-phase").textContent = job.phase;
  const bar = $("progress-bar");
  if (job.progress === null) {
    bar.removeAttribute("value");
    $("progress-percent").textContent = job.status === "running" ? "Measuring..." : "Stopped";
  } else {
    bar.value = job.progress;
    $("progress-percent").textContent = `${job.progress}%`;
  }
  $("summary").className = "run-summary " + job.status + (job.status === "running" ? " hidden" : "");
  $("summary-title").textContent = job.status === "success" ? "Run complete" : "Run issue summary";
  $("summary-text").textContent = job.summary || "";
  $("summary-issues").replaceChildren(...(job.issues || []).map((issue) => {
    const li = document.createElement("li");
    li.textContent = issue;
    return li;
  }));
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
  const out = $("output");
  out.classList.remove("hidden");
  out.textContent = job.output.join("\n").replace(ANSI, "");
  out.scrollTop = out.scrollHeight;
}

function showProblem(message) {
  $("summary").className = "run-summary failed";
  $("summary-title").textContent = "Unable to confirm run status";
  $("summary-text").textContent = message;
  $("summary-issues").replaceChildren();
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
  const inputs = Object.fromEntries(new FormData($("form")).entries());
  if (current.modifies && !confirm(`Run "${current.name}"? This can change data.`)) return;
  const version = ++viewVersion;
  clearTimeout(pollTimer);
  $("run").disabled = true;
  showJob({
    status: "running", progress: null, phase: "Starting script",
    output: [], summary: null, issues: [],
  });
  try {
    const job = await request(`/api/scripts/${scriptId}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ inputs }),
    });
    lastJobs.set(scriptId, job);
    if (version !== viewVersion) return;
    showJob(job);
    $("run").disabled = job.status === "running";
    if (needsPolling(job)) {
      poll(job.id, scriptId, version);
    } else {
      $("run").disabled = false;
    }
  } catch (error) {
    if (version !== viewVersion) return;
    showProblem(`${error.message}. If the connection was interrupted, the run may have started; check before retrying.`);
    $("run").disabled = false;
  }
}

$("search").oninput = renderGrid;
$("close").onclick = closeModal;
$("run").onclick = run;
$("retry-status").onclick = () => {
  const job = lastJobs.get(current.id);
  if (job) poll(job.id, current.id, viewVersion);
};
$("modal").onclick = (e) => { if (e.target === $("modal")) closeModal(); };
load();
