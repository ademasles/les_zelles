// les_zelles web UI: no build step, no framework, talks to /api/v1.
const API = "/api/v1";
const key = new URLSearchParams(location.search).get("api_key") || localStorage.getItem("zelles_api_key") || "";
if (key) localStorage.setItem("zelles_api_key", key);
const headers = key ? { "X-API-Key": key } : {};
const withKey = (url) => (key ? `${url}${url.includes("?") ? "&" : "?"}api_key=${encodeURIComponent(key)}` : url);

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
let current = null;

async function api(path, options = {}) {
  const res = await fetch(API + path, { ...options, headers: { ...headers, ...(options.headers || {}) } });
  if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || res.statusText);
  return res.json();
}

// ------------------------------------------------------------------ documents
async function recapWithDpgf(file) {
  if (!current || !file) return;
  const form = new FormData();
  form.append("dpgf", file);
  const id = current.sheet.document_id;
  const res = await fetch(`${API}/documents/${id}/recap.xlsx`, { method: "POST", body: form, headers });
  if (!res.ok) return alert((await res.json().catch(() => ({}))).detail || "Could not read the DPGF");
  const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") || "")?.[1] || "recap.xlsx";
  const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(await res.blob()), download: name });
  link.click();
  URL.revokeObjectURL(link.href);
}

async function refreshDocs() {
  const docs = await api("/documents");
  $("docs").innerHTML = docs.map((d) => `
    <li data-id="${d.id}" class="${current?.sheet.document_id === d.id ? "active" : ""}">
      <div class="name">${esc(d.title || d.filename)}</div>
      ${d.title ? `<div class="small muted">${esc(d.filename)}</div>` : ""}
      <div class="small muted">${d.status} · ${d.requirements} values · ${esc(d.model || "")}</div>
    </li>`).join("");
  document.querySelectorAll("#docs li").forEach((li) => li.addEventListener("click", () => openDoc(li.dataset.id)));
}

async function upload(file) {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch(`${API}/documents`, { method: "POST", body: form, headers });
  const body = await res.json();
  if (!res.ok) return alert(body.detail || "Upload failed");
  if (body.cached) return openDoc(body.document_id);
  follow(body.job_id, body.document_id);
}

function follow(jobId, docId) {
  $("job").classList.remove("hidden");
  const source = new EventSource(withKey(`${API}/jobs/${jobId}/events`));
  source.addEventListener("progress", async (e) => {
    const ev = JSON.parse(e.data);
    if (ev.message) $("job-msg").textContent = ev.message;
    if (ev.progress != null) $("job-bar").style.width = `${Math.round(ev.progress * 100)}%`;
    if (ev.status === "done" || ev.status === "failed") {
      source.close();
      if (ev.status === "failed") $("job-msg").textContent = `Failed: ${ev.error}`;
      else { setTimeout(() => $("job").classList.add("hidden"), 800); await openDoc(docId); }
      refreshDocs();
    }
  });
  refreshDocs();
}

async function openDoc(id) {
  current = await api(`/documents/${id}`);
  const s = current.sheet;
  $("empty").classList.add("hidden");
  $("doc").classList.remove("hidden");
  $("doc-title").textContent = s.title || s.filename;
  $("doc-meta").textContent = [s.title ? s.filename : null, s.lots.join(" · ") || "No lot detected", `analysed with ${s.model}`].filter(Boolean).join(" · ");
  for (const fmt of ["xlsx", "csv", "json"]) $(`x-${fmt}`).href = withKey(`${API}/documents/${id}/export.${fmt}`);
  $("x-recap").href = withKey(`${API}/documents/${id}/recap.xlsx`);
  $("x-keys").href = withKey(`${API}/documents/${id}/recap/keys.zip`);
  const verified = s.requirements.filter((r) => r.status === "verified").length;
  const cost = s.usage.cost_usd == null ? "n/a" : `$${s.usage.cost_usd.toFixed(4)}`;
  $("stats").innerHTML = [
    ["Requirements", s.requirements.length], ["Verified", `${verified}/${s.requirements.length}`],
    ["Field coverage", `${Math.round(current.coverage * 100)}%`], ["Conflicts", current.conflicts.length],
    ["LLM cost", cost], ["Time", `${s.usage.seconds.toFixed(1)} s`],
  ].map(([k, v]) => `<div class="stat"><span class="small muted">${k}</span><b>${v}</b></div>`).join("");
  $("summary").classList.toggle("hidden", !s.summary);
  $("summary").textContent = s.summary || "";
  renderSheet();
  refreshDocs();
  graphLoaded = false;
  if (!$("tab-recap").classList.contains("hidden")) loadRecap();
  if (!$("tab-questions").classList.contains("hidden")) loadQuestions();
  if (!$("tab-graph").classList.contains("hidden")) loadGraph();
}

// ------------------------------------------------------------------ spec sheet
const CATEGORY_LABELS = {
  materials: "Materials and finishes", glazing: "Glazing", thermal: "Thermal and solar", weather_tightness: "Weather tightness (AEV)",
  acoustics: "Acoustics", security: "Security and hardware", equipment: "Shutters and ventilation", accessibility: "Accessibility",
  installation: "Installation", compliance: "Standards, labels and regulations",
};
const FIELD_CATEGORY = {
  frame_material: "materials", opening_type: "materials", profile_system: "materials", color: "materials", finish: "materials",
  glazing_composition: "glazing", glazing_type: "glazing", safety_glazing: "glazing", spacer: "glazing",
  uw: "thermal", ug: "thermal", ujn: "thermal", sw: "thermal", tlw: "thermal", aev: "weather_tightness", acoustic: "acoustics",
  security_class: "security", hardware: "security", shutters: "equipment", air_inlets: "equipment",
  accessibility: "accessibility", installation: "installation", standards: "compliance", certifications: "compliance", regulation: "compliance",
};

function renderSheet() {
  const q = $("filter").value.toLowerCase();
  const onlyVerified = $("only-verified").checked;
  const groups = {};
  current.sheet.requirements.forEach((r, i) => {
    if (onlyVerified && r.status !== "verified") return;
    const hay = `${r.field} ${r.value} ${r.scope || ""} ${r.citation?.quote || ""}`.toLowerCase();
    if (q && !hay.includes(q)) return;
    (groups[FIELD_CATEGORY[r.field]] ||= []).push([r, i]);
  });
  $("sheet").innerHTML = Object.keys(CATEGORY_LABELS).filter((c) => groups[c]).map((c) => `
    <div class="category"><h4>${CATEGORY_LABELS[c]}</h4>
      <table><thead><tr><th>Field</th><th>Value</th><th>Applies to</th><th>Source</th><th>Status</th><th></th></tr></thead>
      <tbody>${groups[c].map(([r, i]) => `
        <tr class="req" data-i="${i}">
          <td>${esc(r.field.replaceAll("_", " "))}</td><td><b>${esc(r.value)}</b></td><td>${esc(r.scope || "")}</td>
          <td class="small">${esc(r.citation?.locator || "")}</td>
          <td><span class="badge ${r.status}">${r.status}</span><span class="src">${r.source} · ${Math.round(r.confidence * 100)}%</span></td>
          <td><button class="fb" data-v="correct" data-i="${i}" title="Correct">👍</button><button class="fb" data-v="incorrect" data-i="${i}" title="Wrong">👎</button></td>
        </tr>`).join("")}</tbody></table></div>`).join("") || `<p class="muted">No requirement matches.</p>`;
  document.querySelectorAll("tr.req").forEach((tr) => tr.addEventListener("click", (e) => {
    if (e.target.classList.contains("fb")) return;
    const r = current.sheet.requirements[tr.dataset.i];
    showSource(r.citation, r.notes);
  }));
  document.querySelectorAll(".fb").forEach((b) => b.addEventListener("click", () => sendFeedback(b.dataset.i, b.dataset.v, b)));
}

async function sendFeedback(i, verdict, button) {
  const r = current.sheet.requirements[i];
  await api(`/documents/${current.sheet.document_id}/feedback`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ field: r.field, value: r.value, verdict, chunk_id: r.citation?.chunk_id }),
  });
  button.parentElement.innerHTML = `<span class="small muted">thanks</span>`;
}

async function showSource(citation, notes = []) {
  if (!citation) return;
  const id = current.sheet.document_id;
  $("viewer").classList.remove("hidden");
  $("viewer-title").textContent = citation.locator || citation.chunk_id;
  $("viewer-quote").textContent = citation.quote;
  $("viewer-notes").textContent = [`match ${Math.round(citation.match_score * 100)}%`, ...notes].join(" · ");
  if (current.paginated && citation.page) {
    $("viewer-img").classList.remove("hidden");
    $("viewer-text").classList.add("hidden");
    $("viewer-img").src = withKey(`${API}/documents/${id}/pages/${citation.page}.png?chunk_id=${citation.chunk_id}&quote=${encodeURIComponent(citation.quote.slice(0, 200))}`);
  } else {
    const chunk = await api(`/documents/${id}/chunks/${citation.chunk_id}`);
    $("viewer-img").classList.add("hidden");
    $("viewer-text").classList.remove("hidden");
    $("viewer-text").textContent = chunk.text;
  }
}

// ------------------------------------------------------------------ recap review
let reviewed = null;
const pct = (x) => `${Math.round(x * 100)}%`;

async function loadRecap() {
  const id = current.sheet.document_id;
  const data = await api(`/documents/${id}/recap`);
  if (current?.sheet.document_id !== id) return;  // another document was opened meanwhile
  reviewed = data;
  renderRecap();
}

function recapLine(v, c, r, i) {
  const page = v.page == null ? "" : ` <span class="muted small">p. ${v.page}</span>`;
  const label = v.label ? ` <span class="muted">(${esc(v.label)})</span>` : "";
  const hint = v.review === "edited" ? `Draft: ${v.drafted}` : v.review === "added" ? "Added in the review" : v.quote;
  const acts = v.review === "removed"
    ? `<button class="act" data-a="restore" title="Bring it back">↺</button>`
    : `<button class="act" data-a="edit" title="Correct">✎</button><button class="act" data-a="remove" title="Remove">✕</button>`
      + (v.review === "edited" ? `<button class="act" data-a="restore" title="Back to the draft">↺</button>` : "");
  return `<div class="line ${v.review}" data-c="${c}" data-r="${r}" data-i="${i}" title="${esc(hint)}">
    <span class="text">${v.inherited ? "↑ " : ""}${esc(v.value)}${label}${page}</span><span class="acts">${acts}</span></div>`;
}

function checkLine(v, c, r, i, items = 0) {
  const page = v.page == null ? "" : ` <span class="muted small">p. ${v.page}</span>`;
  const label = v.label ? ` (${esc(v.label)})` : "";
  const them = `${items} item${items > 1 ? "s" : ""}`;
  const on = items ? ` <span class="muted small">· ${them}</span>` : "";
  const hint = `To check: ${v.check || "its rule is often wrong"}.`
    + (items ? ` Taking it takes it on the ${them} that inherit it.` : "") + (v.quote ? ` ${v.quote}` : "");
  return `<div class="line check" data-c="${c}" data-r="${r}" data-i="${i}" title="${esc(hint)}">
    <span class="text">? ${v.inherited ? "↑ " : ""}${esc(v.value)}${label}${page}${on}</span><span class="acts"><button class="act" data-a="take" title="Take it into the recap">✓</button></span></div>`;
}

// A general clause to check is offered once, in the general clauses, with the number of items
// it binds: its copies on those items stay hidden, and taking it there takes it on them. A
// clause several items inherit from their parent heading is offered once too, on the first.
function checkLines(cols) {
  const same = (a, b) => a.field === b.field && a.value === b.value;
  const clause = (a, b) => a.inherited && b.inherited && a.chunk_id != null && same(a, b) && a.chunk_id === b.chunk_id;
  const general = cols.filter((col) => col.kind == null).flatMap((col) => (col.to_check || []).flat());
  const copy = (col, v) => col.kind != null && v.inherited && general.some((g) => same(g, v));
  const items = (v) => cols.filter((col) => (col.to_check || []).some((cell) => cell.some((w) => copy(col, w) && same(w, v)))).length;
  const holders = (v) => cols.filter((col) => col.kind != null && (col.to_check || []).some((cell) => cell.some((w) => clause(w, v))));
  return (col, c, r) => (col.to_check?.[r] || []).map((v, i) => {
    if (copy(col, v)) return "";
    if (col.kind == null) return checkLine(v, c, r, i, items(v));
    const them = v.inherited && v.chunk_id != null ? holders(v) : [];
    if (them.length > 1) return them[0] === col ? checkLine(v, c, r, i, them.length) : "";
    return checkLine(v, c, r, i, 0);
  }).join("");
}

function renderRecap() {
  const { recap, counts, minutes, unmatched } = reviewed;
  const time = minutes == null ? "" : ` · ${minutes < 1 ? "under a minute" : `${Math.round(minutes)} min`} from your first change to your last`;
  const check = counts.to_check || counts.taken ? ` · ${counts.to_check} lines to check${counts.taken ? ` (${counts.taken} taken)` : ""}` : "";
  $("recap-counts").innerHTML = `<b>${pct(counts.pasteable)}</b> of the ${counts.drafted} drafted lines kept as they are`
    + ` · ${counts.edited} corrected · ${counts.removed} removed · ${counts.added} added${check}${time}`
    + (unmatched ? ` · ${unmatched} earlier changes name lines the draft no longer shows` : "");
  $("recap-questions").innerHTML = questionList(reviewed.questions || []) + gapList(reviewed.gaps || []);
  const cols = recap.columns;
  const offered = checkLines(cols);
  let r = 0;
  const body = recap.template.sections.map((section) => `
    <tr class="section"><th class="rowhead">${esc(section.title)}</th><td colspan="${cols.length}"></td></tr>
    ${section.rows.map((row) => { const at = r++; return `<tr><th class="rowhead">${esc(row.label)}</th>${cols.map((col, c) => `
      <td>${col.cells[at].map((v, i) => recapLine(v, c, at, i)).join("")}${offered(col, c, at)}<button class="add" data-c="${c}" data-r="${at}" title="Add a line">+</button></td>`).join("")}</tr>`; }).join("")}`).join("");
  $("recap").innerHTML = `<table class="recap"><thead><tr><th class="rowhead"></th>${cols.map((col, c) => `
    <th>${esc(col.title)}${col.codes.length ? `<div class="small muted">${esc(col.codes.join(", "))}</div>` : ""}${apartLine(col, c)}${sizeLines(col, c)}</th>`).join("")}</tr></thead>
    <tbody>${body}</tbody></table>`;
  document.querySelectorAll("#recap .line .text").forEach((t) => t.addEventListener("click", () => {
    const { c, r: row, i } = t.parentElement.dataset;
    const v = (t.parentElement.classList.contains("check") ? cols[c].to_check : cols[c].cells)[row][i];
    const locator = `${cols[c].title} · ${recapRows()[row].label}`;
    if (v.chunk_id) showSource({ chunk_id: v.chunk_id, page: v.page, quote: v.quote, locator, match_score: 1 });
  }));
  document.querySelectorAll("#recap .size").forEach((t) => t.addEventListener("click", () => {
    const col = cols[t.dataset.c];
    const s = col.sizes[t.dataset.i];
    if (s.chunk_id) showSource({ chunk_id: s.chunk_id, page: s.page, quote: s.quote, locator: `${col.title} · size`, match_score: 1 });
  }));
  document.querySelectorAll("#recap .apart").forEach((t) => t.addEventListener("click", () => {
    const col = cols[t.dataset.c];
    const p = col.priced_apart;
    if (p.chunk_id) showSource({ chunk_id: p.chunk_id, page: p.page, quote: p.quote, locator: `${col.title} · priced apart`, match_score: 1 });
  }));
  document.querySelectorAll("#recap .act").forEach((b) => b.addEventListener("click", () => lineAction(b)));
  document.querySelectorAll("#recap .add").forEach((b) => b.addEventListener("click", () => addLine(b)));
}

function recapRows() { return reviewed.recap.template.sections.flatMap((s) => s.rows); }

// the classes or colours an item still shows two of, each a question to ask before pricing
function questionList(asked) {
  if (!asked.length) return "";
  const items = (q) => `${q.items.length} item${q.items.length > 1 ? "s" : ""}: ${q.items.join("; ")}`;
  // the sentence that gives each value: two values may describe two parts of one item
  const sources = (q) => q.values.map((v) => `<div class="small muted">${esc(v.value)}${v.page != null ? `, p. ${v.page}` : ""}: "${esc(v.quote)}"</div>`).join("");
  return `<details class="questions" open><summary><b>${asked.length} question${asked.length > 1 ? "s" : ""} to ask</b>
    <span class="muted">· an item is given two classes or colours where it takes one</span></summary><ul>${asked.map((q) => `
    <li>${esc(q.row)}: ${esc(q.text)} <span class="muted">· ${esc(items(q))}</span>${sources(q)}</li>`).join("")}</ul></details>`;
}

// the cells an item needs that nothing read fills, with what the other items of its
// chapter say: read the item's article again, then ask
function gapList(found) {
  if (!found.length) return "";
  const items = (g) => `${g.items.length} item${g.items.length > 1 ? "s" : ""}: ${g.items.join("; ")}`;
  const sources = (g) => g.said.map((v, i) => `<div class="small muted">${esc(g.said_by[i])}: ${esc(v.value)}${v.page != null ? `, p. ${v.page}` : ""}: "${esc(v.quote)}"</div>`).join("");
  return `<details class="questions"><summary><b>${found.length} question${found.length > 1 ? "s" : ""} on empty cells</b>
    <span class="muted">· an item needs its frame material, glazing, Uw or colour: read its article, then ask</span></summary><ul>${found.map((g) => `
    <li>${esc(g.row)}: ${esc(g.text)} <span class="muted">· ${esc(items(g))}</span>${sources(g)}</li>`).join("")}</ul></details>`;
}

// the sizes the CCTP gives an item, in mm, each checked against the item's DPGF lines
// an item its text prices as a variant, an option or for the record: not in the base price
function apartLine(col, c) {
  const p = col.priced_apart;
  if (!p) return "";
  return `<div class="small apart" data-c="${c}" title="Its text prices it apart from the base offer: check before adding it to the base price. Click for the source">`
    + `<span class="badge unverified">priced apart</span> <span class="muted">${esc(p.quote)}</span></div>`;
}

function sizeLines(col, c) {
  if (!col.sizes || !col.sizes.length) return "";
  const check = (s) => s.dpgf === false
    ? ` <span class="badge invalid" title="The item's DPGF lines give other sizes">≠ DPGF</span>`
    : s.dpgf ? ` <span class="muted" title="A DPGF line of the item gives the same size">= DPGF</span>` : "";
  const source = (s) => s.from_dpgf ? "Given by the item's DPGF line: the CCTP gives it no size" : "Click for the source";
  const dpgf = (s) => s.from_dpgf ? ` <span class="muted">DPGF ${esc(s.from_dpgf)}</span>` : "";
  return `<div class="small">${col.sizes.map((s, i) => `<span class="size" data-c="${c}" data-i="${i}" title="${source(s)}">${esc(s.size)} mm</span>${s.written ? ` <span class="muted" title="As the CCTP writes it: its parts are added up, check what they are">written ${esc(s.written)}</span>` : ""}${s.note ? ` <span class="muted">${esc(s.note)}</span>` : ""}${dpgf(s)}${check(s)}`).join("<br>")}</div>`;
}

async function review(change) {
  try {
    await api(`/documents/${current.sheet.document_id}/recap/review`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(change),
    });
  } catch (err) { $("recap-counts").innerHTML = `<span class="badge invalid">${esc(err.message)}</span>`; return; }
  await loadRecap();
}

function lineAction(button) {
  const line = button.closest(".line");
  const { c, r, i } = line.dataset;
  const column = reviewed.recap.columns[c];
  if (button.dataset.a === "take") {
    const v = column.to_check[r][i];
    return review({ column: column.title, row: recapRows()[r].label, field: v.field, action: "add", new_value: v.value });
  }
  const v = column.cells[r][i];
  const change = { column: column.title, row: recapRows()[r].label, field: v.field, value: v.value };
  if (button.dataset.a === "remove") return review({ ...change, action: "remove" });
  if (button.dataset.a === "restore") return review({ ...change, action: "restore", value: v.drafted ?? v.value });
  const input = Object.assign(document.createElement("input"), { value: v.value });
  line.replaceChildren(input);
  input.focus();
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") renderRecap();
    if (e.key === "Enter" && input.value.trim() && input.value.trim() !== v.value) review({ ...change, action: "edit", new_value: input.value });
  });
}

function addLine(button) {
  const { c, r } = button.dataset;
  const fields = recapRows()[r].fields;
  const form = document.createElement("div");
  form.className = "adder";
  form.innerHTML = (fields.length > 1 ? `<select>${fields.map((f) => `<option value="${f}">${esc(f.replaceAll("_", " "))}</option>`).join("")}</select>` : "")
    + `<input placeholder="New line, Enter to add">`;
  button.replaceWith(form);
  const input = form.querySelector("input");
  input.focus();
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") renderRecap();
    if (e.key !== "Enter" || !input.value.trim()) return;
    const field = form.querySelector("select")?.value || fields[0];
    review({ column: reviewed.recap.columns[c].title, row: recapRows()[r].label, field, action: "add", new_value: input.value });
  });
}

// ------------------------------------------------------------------ ask, product, questions
$("ask-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const question = $("question").value;
  $("answer").innerHTML = `<p class="muted">Thinking…</p>`;
  try {
    if ($("use-agent").checked) {
      const res = await api("/agent", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, document_id: current.sheet.document_id }) });
      $("answer").innerHTML = `<div class="answer">${esc(res.answer)}</div>
        <details class="small"><summary>${res.steps.length} steps</summary>${res.steps.map((s) => `<div>· ${esc(s.action)} ${esc(JSON.stringify(s.arguments))}</div>`).join("")}</details>`;
      return;
    }
    const res = await api(`/documents/${current.sheet.document_id}/ask`, { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
    $("answer").innerHTML = `<div class="answer">${esc(res.answer)}
      ${res.citations.map((c, i) => `<a class="cite" data-i="${i}">${c.match_score >= 0.88 ? "✓" : "?"} [${esc(c.chunk_id)}] ${esc(c.locator)}</a>`).join("")}</div>`;
    document.querySelectorAll(".cite").forEach((a) => a.addEventListener("click", () => showSource(res.citations[a.dataset.i])));
  } catch (err) { $("answer").innerHTML = `<p class="badge invalid">${esc(err.message)}</p>`; }
});

$("product-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(e.target));
  const product = { name: data.name, colors: data.colors ? data.colors.split(",").map((c) => c.trim()) : [] };
  for (const k of ["frame_material", "aev", "security_class"]) if (data[k]) product[k] = data[k];
  for (const k of ["uw", "ug", "sw", "tlw", "acoustic_db"]) if (data[k]) product[k] = Number(data[k]);
  const checks = await api(`/documents/${current.sheet.document_id}/check-product`, { method: "POST",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(product) });
  $("product-result").innerHTML = checks.length ? `<table><thead><tr><th>Field</th><th>Required</th><th>Applies to</th><th>Offered</th><th>Verdict</th><th>Why</th></tr></thead><tbody>
    ${checks.map((c) => `<tr><td>${esc(c.field)}</td><td>${esc(c.required)}</td><td>${esc(c.scope || "")}</td><td>${esc(c.offered || "")}</td>
      <td><span class="badge ${c.verdict}">${c.verdict}</span></td><td class="small">${esc(c.reason)}</td></tr>`).join("")}</tbody></table>`
    : `<p class="muted">Nothing to compare: fill in some performances.</p>`;
});

async function loadQuestions() {
  const qs = await api(`/documents/${current.sheet.document_id}/clarifications`);
  $("questions").innerHTML = qs.length
    ? `<p class="muted small">Draft questions for the project owner, in French, ready to paste into a request for clarification.</p>` +
      qs.map((q) => `<div class="question"><span class="badge ${q.reason === "missing" ? "unverified" : "invalid"}">${q.reason}</span> ${esc(q.question)}</div>`).join("")
    : `<p class="muted">No missing or conflicting requirement detected.</p>`;
}

// ------------------------------------------------------------------ graph (small force layout)
let graphLoaded = false;
async function loadGraph() {
  if (graphLoaded) return;
  graphLoaded = true;
  const data = await api(`/documents/${current.sheet.document_id}/graph`);
  drawGraph(data);
}

function drawGraph({ nodes, links }) {
  const canvas = $("graph");
  const ratio = window.devicePixelRatio || 1;
  const W = canvas.clientWidth, H = 560;
  canvas.width = W * ratio; canvas.height = H * ratio;
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  const colors = { Document: "#2f6fde", Lot: "#7c4dff", Section: "#5c6bc0", Passage: "#9aa5b1", Requirement: "#1f8a4c",
    Standard: "#d97706", Certification: "#c2410c", Material: "#0891b2", Topic: "#db2777" };
  const byId = Object.fromEntries(nodes.map((n, i) => [n.id, Object.assign(n, { x: W / 2 + Math.cos(i) * 200 * Math.random(), y: H / 2 + Math.sin(i) * 200 * Math.random(), vx: 0, vy: 0 })]));
  const edges = links.map((l) => [byId[l.source], byId[l.target], l.type]).filter(([a, b]) => a && b);
  let dragging = null, ticks = 0;
  function step() {
    for (const a of nodes) for (const b of nodes) {
      if (a === b) continue;
      const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 0.01;
      if (d2 < 40000) { const f = 120 / d2; a.vx += dx * f; a.vy += dy * f; }
    }
    for (const [a, b] of edges) {
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.sqrt(dx * dx + dy * dy) || 1, f = (d - 50) * 0.01;
      a.vx += (dx / d) * f; a.vy += (dy / d) * f; b.vx -= (dx / d) * f; b.vy -= (dy / d) * f;
    }
    for (const n of nodes) {
      if (n === dragging) continue;
      n.vx += (W / 2 - n.x) * 0.002; n.vy += (H / 2 - n.y) * 0.002;
      n.x = Math.max(8, Math.min(W - 8, n.x + (n.vx *= 0.82))); n.y = Math.max(8, Math.min(H - 8, n.y + (n.vy *= 0.82)));
    }
  }
  function draw() {
    ctx.clearRect(0, 0, W, H);
    ctx.strokeStyle = "rgba(128,128,128,.25)";
    for (const [a, b, t] of edges) {
      ctx.strokeStyle = t === "CONFLICTS_WITH" ? "#c53030" : t === "REFERS_TO" ? "#7c4dff" : "rgba(128,128,128,.25)";
      ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
    }
    for (const n of nodes) {
      ctx.fillStyle = colors[n.type] || "#888";
      ctx.beginPath(); ctx.arc(n.x, n.y, n.type === "Passage" ? 3 : 6, 0, Math.PI * 2); ctx.fill();
      if (["Lot", "Standard", "Topic", "Material", "Certification"].includes(n.type)) {
        ctx.fillStyle = getComputedStyle(document.body).color; ctx.font = "11px sans-serif"; ctx.fillText(n.label.slice(0, 28), n.x + 8, n.y + 4);
      }
    }
  }
  (function loop() { if (ticks++ < 400 || dragging) step(); draw(); requestAnimationFrame(loop); })();
  const pick = (e) => { const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    return nodes.find((n) => (n.x - x) ** 2 + (n.y - y) ** 2 < 64); };
  canvas.onmousedown = (e) => { dragging = pick(e); if (dragging) showNode(dragging); };
  canvas.onmousemove = (e) => { if (!dragging) return; const r = canvas.getBoundingClientRect(); dragging.x = e.clientX - r.left; dragging.y = e.clientY - r.top; };
  canvas.onmouseup = () => { dragging = null; ticks = 300; };
  function showNode(n) {
    const rel = edges.filter(([a, b]) => a === n || b === n).map(([a, b, t]) => `${t} → ${esc((a === n ? b : a).label)}`);
    $("graph-detail").innerHTML = `<b>${esc(n.type)}</b>: ${esc(n.label)}<br>${rel.slice(0, 12).join("<br>")}`;
  }
  const legend = Object.entries(colors).map(([k, c]) => `<span style="color:${c}">●</span> ${k}`).join("  ");
  $("graph-detail").innerHTML = `<span class="muted">${legend}</span>`;
}

// ------------------------------------------------------------------ wiring
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".tabs button").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("hidden", t.id !== `tab-${b.dataset.tab}`));
  if (b.dataset.tab === "recap") loadRecap();
  if (b.dataset.tab === "questions") loadQuestions();
  if (b.dataset.tab === "graph") loadGraph();
}));
$("filter").addEventListener("input", renderSheet);
$("only-verified").addEventListener("change", renderSheet);
$("viewer-close").addEventListener("click", () => $("viewer").classList.add("hidden"));
$("file").addEventListener("change", (e) => e.target.files[0] && upload(e.target.files[0]));
const drop = $("drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); e.dataTransfer.files[0] && upload(e.dataTransfer.files[0]); });

api("/info").then((i) => {
  $("engine").textContent = `model: ${i.llm} · embeddings: ${i.embeddings} · v${i.version}`;
  const where = (i.sends_text_to || []).join(", ");
  if (!where) return;
  $("sent").textContent = `Tender text is sent to ${where}`;
  $("sent").title = "The model or the embeddings run outside this computer's network: each analysis and each question sends tender text there.";
  $("drop-sent").textContent = `Its text will be sent to ${where}`;
  ["sent", "drop-sent"].forEach((id) => $(id).classList.remove("hidden"));
}).catch(() => {});
refreshDocs().catch(() => {});

$("dpgf-file").addEventListener("change", async (e) => {
  await recapWithDpgf(e.target.files[0]);
  e.target.value = "";  // the same file can be chosen again
});
