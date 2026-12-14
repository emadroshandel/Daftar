// Daftar recorder page.
import { createOrb } from "/static/orb.js";
import { renderActivity, renderTypes } from "/static/charts.js";

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const PROBLEM = ["stt_failed", "transcribing", "transcribed_only", "command_failed"];
const STATUS_TEXT = {
  documented: "Saved", transcribing: "Transcribing", stt_failed: "Speech-to-text failed",
  transcribed_only: "Transcribed only (LLM offline)", empty: "No speech detected",
  command_done: "Command done", command_failed: "Command failed",
};

// ------------------------------------------------------------------ small helpers
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* storage unavailable: ignore */ } },
};
document.querySelectorAll("input[data-remember]").forEach((cb) => {
  cb.checked = store.get(cb.dataset.remember) === "1";
  cb.addEventListener("change", () => store.set(cb.dataset.remember, cb.checked ? "1" : "0"));
});

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  if (!r.ok) {
    let t = await r.text();
    try { t = JSON.parse(t).detail || t; } catch { /* plain text */ }
    throw new Error(typeof t === "string" ? t : JSON.stringify(t));
  }
  return r.json();
}
const postJSON = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function say(msg) { $("status").textContent = msg; }
function fail(msg) { $("alert").textContent = msg ? `Error: ${msg}` : ""; }

async function waitJob(job, label, out = null) {
  for (;;) {
    const j = await api(`/api/jobs/${job.id}`);
    if (j.status === "done") { if (!out) say(""); return j.result; }
    if (j.status === "error") {
      if (out) out.innerHTML = `<p class="alert" role="alert">Error: ${esc(j.error)}</p>`;
      else { say(""); fail(j.error); }
      refreshRecent();
      throw Object.assign(new Error(j.error), { shown: true });
    }
    const msg = `${label}… (${j.status})`;
    if (out) out.innerHTML = `<p class="muted">${esc(msg)}</p>`; else say(msg);
    await new Promise((r) => setTimeout(r, 1000));
  }
}
const report = (e) => { if (!e?.shown) fail(e?.message || String(e)); };

const downloadsHTML = (list) => (list?.length
  ? `<ul class="downloads" aria-label="Downloads">${list.map((d) =>
    `<li><a class="download" href="${esc(d.url)}" download><span class="doc" aria-hidden="true">${d.name.endsWith(".docx") ? "W" : "MD"}</span>${esc(d.name)}</a></li>`).join("")}</ul>`
  : "");

// ------------------------------------------------------------------ server status
async function ping() {
  const pill = $("server");
  try {
    const h = await api("/api/health");
    pill.className = "server-pill ok";
    $("server-text").textContent = `Connected · ${h.stt} + ${h.llm}`;
  } catch {
    pill.className = "server-pill bad";
    $("server-text").textContent = "Daftar server not reachable";
  }
}

// ------------------------------------------------------------------ result card
function showEntry(e) {
  const box = $("result");
  box.hidden = false;
  const bad = PROBLEM.includes(e.status);
  const items = (e.items || []).map((i) => `<li><b>${esc(i.type)}:</b> ${esc(i.text)}</li>`).join("");
  const pills = [e.kind, e.project, e.version && `v${e.version}`, e.language || e.stt?.language].filter(Boolean)
    .map((p) => `<span class="pill">${esc(p)}</span>`).join("");
  const statusPill = `<span class="pill ${bad ? "bad" : ""}">${bad ? "⚠ " : "✓ "}${esc(STATUS_TEXT[e.status] || e.status)}</span>`;
  const res = e.result ? `<p class="${e.result.ok ? "" : "alert"}">${esc(e.result.message)}</p>` : "";
  $("result-body").innerHTML = `
    <div class="pills">${pills}${statusPill}</div>
    <h3 dir="auto" style="margin:10px 0 4px">${esc(e.title || "(untitled)")}</h3>
    ${e.summary ? `<p dir="auto" class="muted" style="margin-top:0">${esc(e.summary)}</p>` : ""}
    ${items ? `<ul class="items" dir="auto">${items}</ul>` : ""}
    ${res}
    ${e.error ? `<p class="alert">${esc(e.error)}</p>` : ""}
    ${e.word_error ? `<p class="alert">${esc(e.word_error)}</p>` : ""}
    ${downloadsHTML(e.downloads)}
    <details ${items ? "" : "open"}><summary>Text</summary><div class="txt" dir="auto">${esc(e.clean_text || e.raw_text || "")}</div></details>
    ${e.audio ? `<audio controls preload="none" src="/api/audio/${esc(e.id)}" style="width:100%;margin-top:8px" aria-label="Recording"></audio>` : ""}
    ${bad ? `<p><button type="button" data-retry="${esc(e.id)}">Retry processing</button></p>` : ""}`;
  const retry = box.querySelector("[data-retry]");
  if (retry) retry.addEventListener("click", () => reprocess(retry.dataset.retry));
  if (e.result?.path) postOutput({ path: e.result.path, markdown: "", downloads: e.downloads });
}

async function reprocess(id) {
  fail("");
  try {
    const job = await api(`/api/entries/${encodeURIComponent(id)}/reprocess?word=${$("word-rec").checked}`, { method: "POST" });
    const e = await waitJob(job, "Re-processing");
    showEntry(e); say(`Saved: ${e.title || "note"}`);
  } catch (err) { report(err); }
  refreshRecent(); refreshProjects();
}

// ------------------------------------------------------------------ recording
const orb = createOrb($("orb"));
if (!orb) $("orb").closest(".orb-wrap").classList.add("no-webgl");
let media = null, chunks = [], t0 = 0, tick = null, actx = null, raf = null;

function formFields() {
  return { mode: $("mode").value, language: $("lang").value, project: $("project").value.trim(),
    version: $("version").value.trim(), word: $("word-rec").checked };
}

async function sendAudio(blob, name) {
  fail("");
  const fd = new FormData();
  fd.append("file", blob, name);
  for (const [k, v] of Object.entries(formFields())) fd.append(k, String(v));
  say("Uploading…");
  const job = await api("/api/record", { method: "POST", body: fd });
  const e = await waitJob(job, "Transcribing & documenting");
  showEntry(e);
  say(e.status === "documented" ? `Saved: ${e.title || "note"}` : (STATUS_TEXT[e.status] || e.status));
  refreshRecent(); refreshProjects();
}

function setRecUI(on) {
  const btn = $("rec");
  btn.setAttribute("aria-pressed", String(on));
  btn.querySelector(".rec-label").textContent = on ? "Stop" : "Record";
  btn.setAttribute("aria-label", on ? "Stop recording" : "Start recording");
  orb?.setRecording(on);
}

$("rec").addEventListener("click", async () => {
  if (media && media.state === "recording") { media.stop(); return; }
  fail("");
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, noiseSuppression: true, echoCancellation: true } });
  } catch (e) {
    fail(`Microphone not available (${e.message}). Open this page on localhost or the https:// Tailscale address, and allow the microphone.`);
    return;
  }
  const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "";
  media = new MediaRecorder(stream, mime ? { mimeType: mime, audioBitsPerSecond: 64000 } : {});
  chunks = [];
  media.ondataavailable = (e) => e.data.size && chunks.push(e.data);
  media.onstop = () => {
    clearInterval(tick); cancelAnimationFrame(raf); actx?.close();
    stream.getTracks().forEach((t) => t.stop());
    setRecUI(false);
    $("meter-bar").style.width = "0";
    say("Recording stopped.");
    sendAudio(new Blob(chunks, { type: media.mimeType || "audio/webm" }), "recording.webm").catch(report);
  };
  media.start(1000);
  t0 = Date.now();
  setRecUI(true);
  say("Recording… press Stop when you are done.");
  tick = setInterval(() => {
    const s = Math.floor((Date.now() - t0) / 1000);
    $("timer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }, 250);
  actx = new AudioContext();
  const analyser = actx.createAnalyser();
  analyser.fftSize = 1024;
  actx.createMediaStreamSource(stream).connect(analyser);
  const buf = new Uint8Array(analyser.fftSize);
  (function level() {
    analyser.getByteTimeDomainData(buf);
    let sum = 0;
    for (const v of buf) { const d = (v - 128) / 128; sum += d * d; }
    const rms = Math.min(1, Math.sqrt(sum / buf.length) * 4);
    $("meter-bar").style.width = `${Math.round(rms * 100)}%`;
    orb?.setLevel(rms);
    raf = requestAnimationFrame(level);
  })();
});

$("file").addEventListener("change", (e) => {
  const f = e.target.files[0];
  if (f) sendAudio(f, f.name).catch(report);
  e.target.value = "";
});

$("sendText").addEventListener("click", async () => {
  const text = $("typed").value.trim();
  if (!text) { fail("Type a note first."); $("typed").focus(); return; }
  fail("");
  try {
    const f = formFields();
    const job = await postJSON("/api/text", { text, mode: f.mode, project: f.project || null, version: f.version || null, word: f.word });
    const e = await waitJob(job, "Documenting");
    showEntry(e); $("typed").value = "";
    say(`Saved: ${e.title || "note"}`);
  } catch (err) { report(err); }
  refreshRecent(); refreshProjects();
});

// ------------------------------------------------------------------ output panel
function postOutput(r) {
  const body = (r.markdown || "").replace(/^---\n[\s\S]*?\n---\n+/, "");   // hide the file's front matter
  const md = body ? `<pre class="md" dir="auto" tabindex="0" aria-label="Generated Markdown">${esc(body)}</pre>` : "";
  $("output").innerHTML = `<p class="hint">${esc(r.path)}</p>${downloadsHTML(r.downloads)}${r.word_error ? `<p class="alert">${esc(r.word_error)}</p>` : ""}${md}`;
}

// ------------------------------------------------------------------ recent list (refreshes every 5 s)
let recentSig = "", entries = [];
async function refreshRecent() {
  const list = await api("/api/entries?limit=40");
  const sig = JSON.stringify(list.map((e) => [e.id, e.status, e.title]));
  if (sig === recentSig) return;               // unchanged: keep DOM (and keyboard focus) as is
  recentSig = sig; entries = list;
  const ul = $("recent-list");
  const focusedId = document.activeElement?.dataset?.entry;
  ul.innerHTML = list.length ? list.map((e, i) => {
    const bad = PROBLEM.includes(e.status);
    const st = e.status !== "documented" ? ` · <span class="${bad ? "bad" : ""}">${bad ? "⚠ " : ""}${esc(STATUS_TEXT[e.status] || e.status)}</span>` : "";
    return `<li><button type="button" class="entry" data-entry="${esc(e.id)}" data-i="${i}">
      <span class="t" dir="auto">${esc(e.title || "(untitled)")}</span>
      <span class="m">${esc(e.created.slice(0, 16).replace("T", " "))} · ${esc(e.kind || "")}${e.project ? " · " + esc(e.project) : ""}${e.version ? " · v" + esc(e.version) : ""}${st}</span>
    </button></li>`;
  }).join("") : `<li class="muted" style="padding:8px 0">No notes yet. Press Record and start talking.</li>`;
  if (focusedId) ul.querySelector(`[data-entry="${CSS.escape(focusedId)}"]`)?.focus();
}
$("recent-list").addEventListener("click", (ev) => {
  const b = ev.target.closest("[data-entry]");
  if (b) { showEntry(entries[+b.dataset.i]); $("result").scrollIntoView({ block: "nearest" }); }
});

// ------------------------------------------------------------------ projects
let projects = [];
async function refreshProjects() {
  projects = await api("/api/projects");
  $("projlist").innerHTML = projects.map((p) => `<option value="${esc(p.name)}">`).join("");
  const wordOn = store.get("word-rel") === "1";
  $("project-list").innerHTML = projects.length ? projects.map((p, i) => `
    <li>
      <h3 dir="auto">${esc(p.name)}</h3>
      <p class="hint">${p.notes} notes · ${p.unreleased} unreleased${p.versions.length ? " · versions: " + p.versions.map(esc).join(", ") : ""}${p.releases.length ? " · released: " + p.releases.map(esc).join(", ") : ""}</p>
      <div class="proj-form">
        <div class="field"><label for="rv${i}">Version</label><input id="rv${i}" autocomplete="off"></div>
        <div class="field"><label for="rl${i}">Language</label>
          <select id="rl${i}"><option value="">Default</option><option value="en">English</option><option value="fa" lang="fa">فارسی</option></select></div>
        <label class="check"><input type="checkbox" class="word-rel" ${wordOn ? "checked" : ""}> Also save as Word (.docx)</label>
        <button type="button" class="primary" data-release="${i}" ${p.notes ? "" : "disabled"}>Build release notes</button>
      </div>
    </li>`).join("") : `<li class="muted">Projects appear after your first project update.</li>`;
  if (!$("panel-insights").hidden) loadInsights();
}
$("project-list").addEventListener("change", (ev) => {
  if (ev.target.classList.contains("word-rel")) {
    store.set("word-rel", ev.target.checked ? "1" : "0");
    document.querySelectorAll(".word-rel").forEach((c) => { c.checked = ev.target.checked; });
  }
});
$("project-list").addEventListener("click", async (ev) => {
  const b = ev.target.closest("[data-release]");
  if (!b) return;
  const i = +b.dataset.release, p = projects[i];
  const li = b.closest("li");
  b.disabled = true;
  try {
    const job = await postJSON("/api/release", { project: p.name, version: $(`rv${i}`).value.trim() || null,
      language: $(`rl${i}`).value || null, word: li.querySelector(".word-rel").checked });
    postOutput(await waitJob(job, "Writing release notes", $("output")));
    $("out-h").scrollIntoView({ block: "nearest" });
  } catch (e) { if (!e.shown) $("output").innerHTML = `<p class="alert" role="alert">Error: ${esc(e.message)}</p>`; }
  b.disabled = false;
  refreshProjects();
});

// ------------------------------------------------------------------ diary summary
$("sum-btn").addEventListener("click", async () => {
  const b = $("sum-btn");
  b.disabled = true;
  try {
    const job = await postJSON("/api/summary", { start: $("s-from").value || null, end: $("s-to").value || null,
      language: $("s-lang").value || null, word: $("word-sum").checked });
    postOutput(await waitJob(job, "Summarising", $("output")));
    $("out-h").scrollIntoView({ block: "nearest" });
  } catch (e) { if (!e.shown) $("output").innerHTML = `<p class="alert" role="alert">Error: ${esc(e.message)}</p>`; }
  b.disabled = false;
});

// ------------------------------------------------------------------ insights
let stats = null;
async function loadInsights() {
  if (!window.d3) { $("totals").textContent = "Charts library failed to load."; return; }
  stats = await api("/api/stats?days=30");
  const t = stats.totals;
  $("totals").textContent = `Last 30 days: ${t.diary} diary ${t.diary === 1 ? "entry" : "entries"}, ` +
    `${t.project} project ${t.project === 1 ? "update" : "updates"}, ${t.minutes} minutes recorded.`;
  renderActivity($("activity-chart"), $("activity-table"), $("activity-readout"), stats.days);
  const sel = $("proj-select"), prev = sel.value;
  sel.innerHTML = stats.projects.map((p) => `<option>${esc(p.name)}</option>`).join("") || "<option value=''>No projects yet</option>";
  if (prev && stats.projects.some((p) => p.name === prev)) sel.value = prev;
  renderTypes($("types-chart"), stats.projects.find((p) => p.name === sel.value));
}
$("proj-select").addEventListener("change", () => renderTypes($("types-chart"), stats?.projects.find((p) => p.name === $("proj-select").value)));

// ------------------------------------------------------------------ tabs (WAI-ARIA tabs pattern)
const tabs = [...document.querySelectorAll('[role="tab"]')];
function selectTab(tab, focus = true) {
  tabs.forEach((t) => {
    const on = t === tab;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    $(t.getAttribute("aria-controls")).hidden = !on;
  });
  if (focus) tab.focus();
  if (tab.id === "tab-insights") loadInsights().catch(report);
}
tabs.forEach((t, i) => {
  t.addEventListener("click", () => selectTab(t));
  t.addEventListener("keydown", (e) => {
    const n = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (n === undefined) return;
    e.preventDefault();
    selectTab(tabs[(n + tabs.length) % tabs.length]);
  });
});

// ------------------------------------------------------------------ start
ping(); setInterval(ping, 15000);
refreshRecent().catch(report); refreshProjects().catch(report);
setInterval(() => { if (!document.hidden) refreshRecent().catch(() => {}); }, 5000);
