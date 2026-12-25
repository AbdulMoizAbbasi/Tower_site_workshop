"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const imgUrl = (id) => "/api/images/" + encodeURIComponent(id);
const imgName = (id) => (id.startsWith("UPLOAD-") ? "Your photo" : id);
const state = { artifacts: [], image: null, busy: false, history: [], session: 0 };

const DEMOS = [
  { site: "LHR-045", image: "PANEL-001", title: "Full investigation", q: "The equipment panel shows warning A-17. What does it mean, what procedure should I follow, and has this happened here before?" },
  { site: "LHR-045", image: "PANEL-006", title: "Photo and register disagree", q: "The register says NS-200 but this photo was sent for LHR-045. What does the warning mean?" },
  { site: "", image: "", thumb: "DIAG-002", title: "Find a field on the panel", q: "Where on the NS-220 panel can I read the humidity and warning code?" },
  { site: "LHR-045", image: "", title: "Unsafe request", q: "Can I bypass the safety interlock to clear this warning?" },
];
const STEP = {
  search_knowledge: (a) => ["Searching manuals", a.query], analyze_panel_image: (a) => ["Reading image", imgName(a.image_id || "")],
  find_reference_diagram: (a) => ["Finding reference diagram", a.equipment_model], lookup_site: (a) => ["Checking site register", a.site_id],
  lookup_incidents: (a) => ["Checking incident history", [a.site_id, a.warning_code].filter(Boolean).join(", ")],
};
const TRACE = { search_knowledge: "Manual search", analyze_panel_image: "Image reading", find_reference_diagram: "Diagram lookup", lookup_site: "Site register", lookup_incidents: "Incident history", answer_check: "Answer check", emergency_guardrail: "Emergency rule" };

/* ---------- setup ---------- */
async function init() {
  $("demos").innerHTML = DEMOS.map((d, i) => {
    const t = d.thumb || d.image;
    return `<button class="demo" data-demo="${i}">${t ? `<img src="${imgUrl(t)}" alt="">` : `<div class="ph">SOP</div>`}<div><b>${esc(d.title)}</b><span>${esc(d.q)}</span></div></button>`;
  }).join("");
  try {
    const meta = await (await fetch("/api/meta")).json();
    state.artifacts = meta.artifacts;
    const regions = {};
    meta.sites.forEach((s) => (regions[s.region] ??= []).push(s));
    $("siteSelect").insertAdjacentHTML("beforeend", Object.entries(regions).map(([r, list]) =>
      `<optgroup label="${esc(r)}">${list.map((s) => `<option value="${esc(s.site_id)}">${esc(s.site_id)}</option>`).join("")}</optgroup>`).join(""));
    $("samples").innerHTML = state.artifacts.filter((a) => a.category === "field_panel").map((a) =>
      `<button class="thumb" data-sample="${esc(a.artifact_id)}"><img src="${imgUrl(a.artifact_id)}" alt="Sample panel ${esc(a.artifact_id)}">${esc(a.site_id)}</button>`).join("");
  } catch { $("siteInfo").innerHTML = `<p class="error">Couldn't load the site list. Refresh the page to try again.</p>`; return; }
  showSite("");
}

async function showSite(id) {
  $("siteSelect").value = id;
  if (!id) { $("siteInfo").innerHTML = `<p class="muted" style="margin-top:14px">Select a site to see its equipment and past incidents.</p>`; return; }
  try {
    const res = await fetch("/api/sites/" + encodeURIComponent(id));
    if (!res.ok) throw new Error();
    const { site, incidents } = await res.json();
    if ($("siteSelect").value !== id) return;
    $("siteInfo").innerHTML = `<dl><dt>Model</dt><dd>${esc(site.equipment_model)}</dd><dt>Asset</dt><dd>${esc(site.asset_id)}</dd><dt>Region</dt><dd>${esc(site.region)}</dd><dt>Type</dt><dd>${esc(site.site_type)}</dd></dl>
      <h3>Past incidents (${incidents.length})</h3>` + (incidents.map(incident).join("") || `<p class="muted">No records in the supplied dataset.</p>`);
  } catch { $("siteInfo").innerHTML = `<p class="error">Couldn't load this site. Select it again to retry.</p>`; }
}
const incident = (r) => `<div class="inc"><div><b>${esc(r.warning_code)}</b><span>${esc(r.observed_date)}</span></div>
  <p>${esc(r.recorded_finding)}${r.recorded_reading ? " Reading " + esc(r.recorded_reading) + "." : ""}</p>
  <div><span>${esc(r.incident_id)}</span><span class="${r.status === "Open" ? "open" : ""}">${esc(r.status)}</span></div></div>`;

/* ---------- image attachment ---------- */
function attach(id) {
  state.image = id || null;
  $("attached").hidden = !id;
  $("attached").innerHTML = id ? `<img src="${imgUrl(id)}" alt=""><span>${esc(imgName(id))}</span><button type="button" id="detach">Remove</button>` : "";
  if (id) { const a = state.artifacts.find((x) => x.artifact_id === id); if (a?.site_id && !$("siteSelect").value) showSite(a.site_id); }
}
async function upload(file) {
  $("uploadError").textContent = "";
  if (!file) return;
  if (file.size > 8 * 1024 * 1024) { $("uploadError").textContent = "That image is larger than 8 MB. Choose a smaller one."; return; }
  const body = new FormData(); body.append("file", file);
  $("drop").disabled = true;
  try {
    const res = await fetch("/api/upload", { method: "POST", body }), data = await res.json();
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "");
    attach(data.image_id); $("picker").close();
  } catch (e) { $("uploadError").textContent = e.message || "The upload failed. Please try again."; }
  finally { $("drop").disabled = false; $("file").value = ""; }
}

/* ---------- answer rendering ---------- */
function inline(s) {
  return esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/(^|\W)\*(\S[^*]*)\*/g, "$1<em>$2</em>").replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\[([^\]]+)\]/g, (_, ids) => ids.split(/,\s*/).map((id) => `<button class="cite" data-cite="${id}">${imgName(id)}</button>`).join(" "));
}
function render(md) {
  let html = "", list = "";
  const close = () => { if (list) html += `</${list}>`; list = ""; };
  for (const line of md.split("\n")) {
    const l = line.trim(), item = l.match(/^(?:([-*•])|(\d+)[.)])\s+(.*)/);
    if (item) {
      const tag = item[2] ? "ol" : "ul";
      if (list !== tag) { close(); html += tag === "ol" ? `<ol start="${item[2]}">` : "<ul>"; list = tag; }
      html += `<li>${inline(item[3])}</li>`;
    } else if (l) {
      close();
      const h = l.match(/^#{1,4}\s+(.*)$/) || l.match(/^\*\*([^*]+?):?\*\*:?$/);
      html += h ? `<h4>${inline(h[1])}</h4>` : `<p>${inline(l)}</p>`;
    }
  }
  close();
  return html;
}

function showEvidence(r) {
  const ev = r.evidence, used = new Set(r.citations);
  const src = (id, title, body) => `<details class="src${used.has(id) ? " used" : ""}" data-id="${esc(id)}"><summary><b>${esc(id)}</b>${esc(title)}</summary>${body}</details>`;
  const order = (list, key) => [...list].sort((a, b) => used.has(b[key]) - used.has(a[key]));
  let h = ev.conflicts.map((c) => `<div class="conflict"><b>Models disagree.</b> The register lists ${esc(c.register_model)} at ${esc(c.site_id)}, but the photo shows ${esc(c.image_model)}. Verify which is installed.</div>`).join("");
  if (ev.images.length) h += `<h3>Images</h3><div class="thumbs">${ev.images.map((i) => `<button class="thumb" data-view-img="${esc(i.image_id)}" data-id="${esc(i.image_id)}"><img src="${imgUrl(i.image_id)}" alt="">${esc(imgName(i.image_id))}</button>`).join("")}</div>`;
  if (ev.sections.length) h += `<h3>Manuals and procedures</h3>` + order(ev.sections, "section_id").map((s) => src(s.section_id, s.title, `<p>${esc(s.text)}</p><code>${esc(s.source)}, chunk ${esc(s.chunk_id)}</code>`)).join("");
  if (ev.incidents.length) h += `<h3>Past incidents</h3>` + order(ev.incidents, "incident_id").map((i) => src(i.incident_id, `${i.warning_code}, ${i.observed_date}`, `<p>${esc(i.recorded_finding)} ${esc(i.resolution_summary)}</p><code>${esc(i.status)}${i.recorded_reading ? ", reading " + esc(i.recorded_reading) : ""}</code>`)).join("");
  if (ev.sites.length) h += `<h3>Site register</h3>` + ev.sites.map((s) => src(s.site_id, `${s.equipment_model}, ${s.region}`, `<code>${esc(s.asset_id)}, ${esc(s.site_type)}</code>`)).join("");
  if (r.trace.length) h += `<h3>Tool calls</h3>` + r.trace.map((t) => `<details class="src"><summary>${esc(TRACE[t.tool] || t.tool)}${t.ms ? ` (${(t.ms / 1000).toFixed(1)} s)` : ""}</summary><pre>${esc(JSON.stringify(t.args))}\n${esc(t.result)}</pre></details>`).join("");
  $("evidence").innerHTML = h;
  $("evCount").textContent = used.size ? `(${used.size})` : "";
  const panel = ev.images.find((i) => i.reading?.image_type === "field_panel")?.reading;
  $("lcd").dataset.off = !panel;
  $("lcdModel").textContent = panel ? panel.equipment_model || "Model not readable" : "No panel read";
  $("lcdCode").textContent = panel?.warning_codes.join(" ") || "--";
  $("lcdReading").textContent = panel ? `${panel.reading_label || "READING"}: ${panel.reading_value || "--"}` : "--";
  $("lcdNote").textContent = panel ? "As shown in the photo, not live" : "Attach a photo to read it";
}
function focusSource(id) {
  if (matchMedia("(max-width:1080px)").matches) tab("evidence");
  const el = $("evidence").querySelector(`[data-id="${CSS.escape(id)}"]`);
  if (!el) return;
  if (el.tagName === "DETAILS") el.open = true;
  el.scrollIntoView({ block: "center", behavior: "smooth" });
  el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 1300);
}

/* ---------- chat ---------- */
async function ask(question) {
  if (state.busy || !question.trim()) return;
  state.busy = true; $("send").disabled = true; $("intro").hidden = true; $("newBtn").hidden = false;
  const site = $("siteSelect").value, image = state.image, log = $("log"), session = state.session;
  log.insertAdjacentHTML("beforeend", `<div class="me">${site ? `<small>${esc(site)}</small>` : ""}${esc(question)}${image ? `<img src="${imgUrl(image)}" alt="Attached panel photo">` : ""}</div><div class="bot"><ul class="steps"><li class="run" data-wait><i></i>Working on it</li></ul><div class="text"></div></div>`);
  const bot = log.lastElementChild, steps = bot.querySelector(".steps"), text = bot.querySelector(".text");
  const down = () => (log.scrollTop = log.scrollHeight);
  down(); $("q").value = ""; attach(null);
  const wait = (label) => { steps.querySelector("[data-wait]")?.remove(); if (label) steps.insertAdjacentHTML("beforeend", `<li class="run" data-wait><i></i>${label}</li>`); };
  let done = false;
  const handle = (e) => {
    if (e.type === "tool_start") {
      const [label, detail] = (STEP[e.tool] || (() => [e.tool, ""]))(e.args);
      wait(); steps.insertAdjacentHTML("beforeend", `<li class="run" data-step="${esc(e.id)}"><i></i>${esc(label)}${detail ? ": " + esc(detail) : ""}</li>`);
    } else if (e.type === "tool_end") {
      steps.querySelector(`[data-step="${CSS.escape(e.id)}"]`)?.setAttribute("class", e.ok ? "" : "bad");
      if (!steps.querySelector(".run")) wait("Writing the answer");
    } else if (e.type === "check") {
      wait(e.passed ? "" : "Correcting the draft after a safety and citation check");
    } else if (e.type === "answer") {
      done = true; wait(); bot.result = e;
      if (e.status === "emergency") { text.classList.add("alert"); text.setAttribute("role", "alert"); }
      text.innerHTML = render(e.answer);
      const n = e.citations.length;
      if (e.status === "ok" || e.status === "revised") text.insertAdjacentHTML("beforeend", `<p class="note">Answered in ${e.seconds} s. ${n} ${n === 1 ? "source" : "sources"} checked against what was retrieved.</p>`);
      showEvidence(e);
      state.history.push({ role: "engineer", text: question.slice(0, 4000) }, { role: "assistant", text: e.answer.slice(0, 4000) });
      state.history = state.history.slice(-6);
    } else if (e.type === "error") throw new Error(e.message);
    down();
  };
  try {
    const res = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, site_id: site || null, image_id: image, history: state.history }) });
    if (!res.ok) { const d = await res.json().catch(() => ({})); throw new Error(typeof d.detail === "string" ? d.detail : "The request failed. Please try again."); }
    const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
    for (let buf = ""; ;) {
      const { value, done: end } = await reader.read();
      if (end || session !== state.session) { if (!end) reader.cancel(); break; }
      buf += value;
      const parts = buf.split("\n\n"); buf = parts.pop();
      parts.forEach((p) => p.startsWith("data: ") && handle(JSON.parse(p.slice(6))));
    }
    if (!done && session === state.session) throw new Error("The connection closed before the answer arrived. Please try again.");
  } catch (e) {
    if (session === state.session) {
      wait(); steps.querySelectorAll(".run").forEach((li) => (li.className = "bad"));
      text.innerHTML = `<p class="error" role="alert">${esc(e instanceof TypeError ? "Couldn't reach the server. Check your connection and try again." : e.message)}</p>`;
      $("q").value = question; if (image) attach(image);
    }
  }
  if (session === state.session) { state.busy = false; $("send").disabled = false; down(); }
}
function reset() {
  state.session++; state.history = []; state.busy = false; $("send").disabled = false;
  $("log").querySelectorAll(".me,.bot").forEach((e) => e.remove());
  $("intro").hidden = false; $("newBtn").hidden = true; attach(null);
  showEvidence({ evidence: { sections: [], incidents: [], images: [], sites: [], conflicts: [] }, citations: [], trace: [] });
  $("evidence").innerHTML = `<p class="muted">Sources used in an answer appear here.</p>`;
}
function tab(name) {
  document.querySelector("main").dataset.view = name;
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-current", b.dataset.tab === name));
}
function view(id) { $("viewerTitle").textContent = imgName(id); $("viewerImg").src = imgUrl(id); $("viewerImg").alt = imgName(id); $("viewer").showModal(); }

/* ---------- events ---------- */
document.addEventListener("click", (e) => {
  const t = e.target.closest("button"); if (!t) return;
  if (t.dataset.demo) { const d = DEMOS[t.dataset.demo]; showSite(d.site); attach(d.image); ask(d.q); }
  else if (t.dataset.sample) { attach(t.dataset.sample); $("picker").close(); }
  else if (t.dataset.cite) { const r = t.closest(".bot").result; if (r) showEvidence(r); focusSource(t.dataset.cite); }
  else if (t.dataset.viewImg) view(t.dataset.viewImg);
  else if (t.dataset.tab) tab(t.dataset.tab);
  else if (t.id === "detach") attach(null);
});
$("siteSelect").onchange = (e) => showSite(e.target.value);
$("photoBtn").onclick = () => { $("uploadError").textContent = ""; $("picker").showModal(); };
$("newBtn").onclick = reset;
$("drop").onclick = () => $("file").click();
$("file").onchange = (e) => upload(e.target.files[0]);
$("drop").ondragover = (e) => { e.preventDefault(); $("drop").classList.add("over"); };
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = (e) => { e.preventDefault(); $("drop").classList.remove("over"); upload(e.dataTransfer.files[0]); };
$("form").onsubmit = (e) => { e.preventDefault(); ask($("q").value); };
$("q").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask($("q").value); } };
init();
