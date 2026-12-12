import { RxDb } from "./rxdb.js";
import { icon, hydrateIcons } from "./icons.js";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const SEVS = ["critical", "major", "moderate", "minor"];
const SEV_LABEL = { critical: "Critical", major: "Major", moderate: "Moderate", minor: "Minor" };
const SEV_COLOR = { critical: "#c4122f", major: "#b86e00", moderate: "#8a7a2a", minor: "#9aa49f" };
const KIND = { mechanism: "Mechanism", additive: "Combined effect", syndromes: "Drug combination", duplicates: "Duplicate",
  cascades: "Prescribing cascade", disease: "Disease conflict" };
const VERB = { INHIBITS: "blocks", INDUCES: "speeds up", SUBSTRATE_OF: "depends on", CONTRIBUTES: "adds to", MAY_CAUSE: "can cause",
  IS_A: "is a form of", TREATS: "treats", WORSENS: "worsens", MEMBER_OF: "is a", CONTAINS: "contains", SIGN_OF: "can be a sign of",
  SENSITIVE_TO: "is sensitive to" };
const LABEL_COLOR = { Patient: "#18263a", Product: "#9aa49f", Drug: "#2e6b55", Pathway: "#1f5fbf", Effect: "#b86e00",
  Condition: "#7a3e9d", Pattern: "#c4122f", DrugClass: "#7b8794" };
const EXPOSURE = new Set(["p_smoking", "p_grapefruit", "p_alcohol", "p_st_johns_wort"]);
const STORE_KEY = "rxrelate.custom.v1";

let rx, cy;
const state = { patient: null, findings: [], open: null, showMinor: false, rows: [], names: new Map() };

// ------------------------------------------------------------------ boot
(async function boot() {
  hydrateIcons();
  try {
    rx = await RxDb.open("./data/graph.json", t => { $("#loading-text").textContent = t; });
  } catch (e) {
    $("#loading-text").innerHTML = `Relate could not start: ${esc(e.message)}<br>Serve this folder over http, for example <code>python -m http.server</code>. Browsers block WebAssembly from file:// pages.`;
    throw e;
  }
  restoreCustom();
  wire();
  const first = new URLSearchParams(location.search).get("patient") || "pt_fatima";
  select(first);
  $("#loading").classList.add("off");
})();

// ------------------------------------------------------------------ data helpers
function patients() { return rx.patients(); }
function current() { return state.list.find(p => p.id === state.patient); }
function nameOf(id) {
  if (!state.names.has(id)) for (const n of rx.names([id])) state.names.set(n.id, n);
  return state.names.get(id) || { id, name: id, label: "" };
}
function primeNames(ids) {
  const missing = [...new Set(ids)].filter(id => !state.names.has(id));
  if (missing.length) for (const n of rx.names(missing)) state.names.set(n.id, n);
}
function restoreCustom() {
  try { for (const p of JSON.parse(localStorage.getItem(STORE_KEY) || "[]")) rx.setRegimen(p.id, p.name, p.products, p.conditions); } catch (e) { /* storage unavailable */ }
}
function persistCustom() {
  try {
    const custom = patients().filter(p => !p.demo).map(p => ({ id: p.id, name: p.name, products: p.products.map(x => x.id), conditions: p.conditions.map(c => c.id) }));
    localStorage.setItem(STORE_KEY, JSON.stringify(custom));
  } catch (e) { /* ignore */ }
}

// ------------------------------------------------------------------ flow
function select(id) {
  state.list = patients();
  if (!state.list.find(p => p.id === id)) id = state.list[0].id;
  state.patient = id; state.open = null; state.showMinor = false;
  $("#symptom").innerHTML = ""; $("#sym-input").value = "";
  refresh();
}

function refresh() {
  state.list = patients();
  const t = performance.now();
  state.findings = rx.analyze(state.patient);
  state.ms = performance.now() - t;
  state.rows = rx.q(`MATCH (:Patient {id: $p})-[:TAKES]->(pr:Product) RETURN pr.id AS id, pr.name AS name,
    [(pr)-[:CONTAINS]->(d:Drug) | d.id] AS drugs, [(pr)-[:CONTAINS]->(d:Drug) | d.name] AS ingredients`, { p: state.patient });
  state.rows.sort((a, b) => (EXPOSURE.has(a.id) - EXPOSURE.has(b.id)) || a.name.localeCompare(b.name));
  primeNames(state.findings.flatMap(f => f.edges.flatMap(e => [e.s, e.t])));
  if (state.open != null && state.open >= state.findings.length) state.open = null;
  renderPatients(); renderChart(); renderVerdict(); renderFindings();
  if ($("#hood").classList.contains("open")) renderHood();
  if (!current().demo) persistCustom();
}

// ------------------------------------------------------------------ top bar
function renderPatients() {
  $("#patients").innerHTML = state.list.map(p => `<button data-id="${p.id}" aria-current="${p.id === state.patient}">${esc(p.name)}</button>`).join("") +
    `<button class="new" id="new-pt">${icon("user-plus", 16)} New patient</button>`;
  $$("#patients [data-id]").forEach(b => b.onclick = () => select(b.dataset.id));
  $("#new-pt").onclick = () => {
    const n = state.list.filter(p => !p.demo).length + 1;
    const id = "pt_custom_" + Date.now().toString(36);
    rx.setRegimen(id, `Patient ${n}`, [], []);
    persistCustom(); select(id); $("#med-input").focus();
  };
}

// ------------------------------------------------------------------ left: the chart
function renderChart() {
  const p = current();
  const [nm, age] = p.name.split(/,\s*/);
  $("#pt-name").innerHTML = `${esc(nm)}${age ? `<small>${esc(age)}</small>` : ""}`;
  $("#story").textContent = p.story || "Your own patient. Saved only in this browser.";
  $("#story").hidden = false;

  $("#dx").innerHTML = p.conditions.map(c => `<span>${esc(c.name)}<button data-rc="${c.id}" aria-label="Remove ${esc(c.name)}">${icon("x", 13)}</button></span>`).join("") +
    `<button class="add-dx" id="add-dx">Add diagnosis</button>`;
  $$("#dx [data-rc]").forEach(b => b.onclick = () => { rx.removeCondition(state.patient, b.dataset.rc); refresh(); });
  $("#add-dx").onclick = () => {
    const holder = document.createElement("span"); holder.className = "dx-input";
    holder.innerHTML = `<input placeholder="e.g. kidney disease, falls" aria-label="Add diagnosis"><div class="dropdown"></div>`;
    $("#add-dx").replaceWith(holder);
    const inp = $("input", holder);
    dropdown(inp, $(".dropdown", holder), txt => rx.findCondition(txt).map(h => ({ id: h.id, title: h.name })),
      it => { rx.addCondition(state.patient, it.id); refresh(); });
    inp.focus();
    inp.addEventListener("blur", () => setTimeout(() => { if (document.body.contains(holder)) renderChart(); }, 200));
  };

  if (!state.rows.length) {
    $("#meds").innerHTML = `<li class="meds-empty">No medicines yet.</li>`;
  } else {
    $("#meds").innerHTML = state.rows.map(r => {
      const sub = r.ingredients.length > 1 ? r.ingredients.join(" + ") : (r.ingredients[0] !== r.name ? r.ingredients[0] : "");
      return `<li data-id="${r.id}" class="${EXPOSURE.has(r.id) ? "exposure" : ""}"><span class="txt"><span class="nm">${esc(r.name)}</span>${sub ? `<span class="ing">${esc(sub)}</span>` : ""}</span>
        <button class="rm" data-rm="${r.id}" aria-label="Remove ${esc(r.name)}">${icon("x", 15)}</button></li>`;
    }).join("");
  }
  $$("#meds [data-rm]").forEach(b => b.onclick = () => { rx.removeProduct(state.patient, b.dataset.rm); refresh(); });
  $$("#toggles input").forEach(cb => { cb.checked = state.rows.some(r => r.id === cb.dataset.p); });
  if (state.rows.some(r => EXPOSURE.has(r.id))) $("#life").open = true;
  requestAnimationFrame(drawLanes);
}

function rowsFor(f) {
  const ids = new Set(f.drugs);
  return state.rows.map((r, i) => (r.drugs.some(d => ids.has(d)) ? i : -1)).filter(i => i >= 0);
}

// Each problem is a line joining the medicines it involves, like a pharmacist's pen marks on a chart.
function drawLanes() {
  const svg = $("#lanes"), list = $("#meds");
  const items = $$("#meds li[data-id]");
  if (!items.length) { svg.innerHTML = ""; return; }
  const W = list.clientWidth;
  const textEnd = Math.min(250, Math.max(...items.map(li => $(".txt", li).offsetLeft + $(".txt", li).offsetWidth)) + 14);
  const ys = items.map(li => li.offsetTop + li.offsetHeight / 2);
  const shown = state.findings.map((f, i) => ({ f, i, rows: rowsFor(f) })).filter(x => x.f.severity !== "minor" && x.rows.length);
  const room = W - textEnd - 40;
  const gap = Math.max(7, Math.min(15, room / Math.max(1, shown.length)));
  let out = "";
  shown.forEach(({ f, i, rows }, lane) => {
    const x = textEnd + 16 + lane * gap, c = SEV_COLOR[f.severity], r = 5;
    const ry = rows.map(k => ys[k]);
    const y1 = Math.min(...ry), y2 = Math.max(...ry);
    let d = "";
    if (rows.length === 1) d = `M${textEnd} ${y1} H${x}`;
    else {
      d = `M${textEnd} ${y1} H${x - r} Q${x} ${y1} ${x} ${y1 + r} V${y2 - r} Q${x} ${y2} ${x - r} ${y2} H${textEnd}`;
      for (const y of ry.slice(1, -1)) d += ` M${textEnd} ${y} H${x}`;
    }
    const dots = ry.map(y => `<circle cx="${textEnd}" cy="${y}" r="3.2" fill="${c}"/>`).join("") + (rows.length === 1 ? `<circle cx="${x}" cy="${y1}" r="3.2" fill="${c}"/>` : "");
    out += `<g class="lane" data-i="${i}"><path d="${d}" fill="none" stroke="transparent" stroke-width="10"/><path d="${d}" fill="none" stroke="${c}" stroke-width="${f.severity === "critical" ? 2.6 : 2}" stroke-linecap="round"/>${dots}<title>${esc(f.title)}</title></g>`;
  });
  svg.innerHTML = out;
  $$(".lane", svg).forEach(g => {
    g.onclick = () => openFinding(+g.dataset.i, true);
    g.onmouseenter = () => focusLanes(+g.dataset.i);
    g.onmouseleave = () => focusLanes(state.open);
  });
  focusLanes(state.open);
}

function focusLanes(i) {
  const svg = $("#lanes");
  svg.classList.toggle("focus", i != null);
  $$(".lane", svg).forEach(g => g.classList.toggle("on", +g.dataset.i === i));
  const rows = i != null ? new Set(rowsFor(state.findings[i])) : null;
  $$("#meds li[data-id]").forEach((li, k) => { li.classList.toggle("lit", !!rows && rows.has(k)); li.classList.toggle("dim", !!rows && !rows.has(k)); });
  $$(".finding[data-i]").forEach(el => el.classList.toggle("hl", +el.dataset.i === i && state.open !== i));
}

// ------------------------------------------------------------------ right: verdict + findings
function isBeyond(f) {
  if (f.lens === "mechanism") return false;
  if (f.lens === "additive") return f.drugs.length >= 3 || /level raised/.test(f.detail);
  if (f.lens === "syndromes") return f.drugs.length >= 3;
  if (f.lens === "duplicates") return /products/.test(f.title);
  return true;
}

function renderVerdict() {
  const f = state.findings, meds = state.rows.filter(r => !EXPOSURE.has(r.id)).length;
  if (!meds) {
    $("#verdict").innerHTML = `<div class="empty"><h2>Start with the medicines</h2>Add everything this person takes, including over-the-counter products. The review updates as you type.</div>`;
    return;
  }
  if (!f.length) {
    $("#verdict").innerHTML = `<div class="empty"><h2>No problems found</h2>None of the six checks found an issue with these ${meds} medicines. Add diagnoses to check them against the patient's conditions too.</div>`;
    return;
  }
  const beyond = f.filter(isBeyond).length;
  const counts = SEVS.map(s => [s, f.filter(x => x.severity === s).length]).filter(([, n]) => n);
  $("#verdict").innerHTML = `
    <h2>${f.length} ${f.length === 1 ? "problem" : "problems"} across ${meds} ${meds === 1 ? "medicine" : "medicines"}.</h2>
    ${beyond ? `<p><b>${beyond} of them would not show up in a two-drug interaction check.</b> They involve three or more medicines, the patient's diagnoses, or an ingredient hidden inside a brand.</p>` : ""}
    <div class="tally" role="img" aria-label="${counts.map(([s, n]) => `${n} ${s}`).join(", ")}">${counts.map(([s, n]) => `<i style="flex:${n};background:${SEV_COLOR[s]}"></i>`).join("")}</div>
    <div class="tally-key">${counts.map(([s, n]) => `<span style="--c:${SEV_COLOR[s]}">${n} ${s}</span>`).join("")}</div>`;
}

function renderFindings() {
  const main = state.findings.map((f, i) => [f, i]).filter(([f]) => f.severity !== "minor");
  const minor = state.findings.map((f, i) => [f, i]).filter(([f]) => f.severity === "minor");
  const rowsHtml = list => list.map(([f, i]) => `
    <li class="finding ${state.open === i ? "open" : ""}" data-i="${i}">
      <button aria-expanded="${state.open === i}">
        <span class="sev" style="--c:${SEV_COLOR[f.severity]}">${SEV_LABEL[f.severity]}</span>
        <span class="t">${esc(f.title.replace(/ — combined load \d+/, ""))}</span>
        <span class="k">${KIND[f.lens] || ""}</span>
        <span class="chev">${icon("chev", 18)}</span>
      </button>
      <div class="body"><div class="inner">${state.open === i ? detailHtml(f, i) : ""}</div></div>
    </li>`).join("");
  let html = rowsHtml(main);
  if (minor.length) html += state.showMinor ? rowsHtml(minor) :
    `<li class="more-row"><button id="more-minor">Show ${minor.length} minor ${minor.length === 1 ? "note" : "notes"}</button></li>`;
  $("#findings").innerHTML = html;
  $$(".finding > button").forEach(b => {
    const i = +b.parentElement.dataset.i;
    b.onclick = () => openFinding(state.open === i ? null : i);
    b.onmouseenter = () => focusLanes(i);
    b.onmouseleave = () => focusLanes(state.open);
  });
  const more = $("#more-minor"); if (more) more.onclick = () => { state.showMinor = true; renderFindings(); };
  wireDetail();
}

function openFinding(i, scroll = false) {
  if (i != null && state.findings[i]?.severity === "minor") state.showMinor = true;
  state.open = i;
  renderFindings(); focusLanes(i);
  if (scroll && i != null) $(`.finding[data-i="${i}"]`)?.scrollIntoView({ behavior: "smooth", block: "center" });
}

function chainHtml(f) {
  const seen = new Set(), lines = [];
  for (const e of f.edges) {
    if (e.r === "REQUIRES") continue;
    const k = `${e.s}|${e.r}|${e.t}`; if (seen.has(k)) continue; seen.add(k);
    const s = nameOf(e.s), t = nameOf(e.t);
    const tok = n => `<span class="n ${n.label === "Drug" || n.label === "Product" ? "" : "mid"}">${esc(n.name)}</span>`;
    lines.push(`<li>${tok(s)}<span class="v">${VERB[e.r] || e.r.toLowerCase()}</span>${tok(t)}</li>`);
  }
  return `<ul class="chain">${lines.join("")}</ul>`;
}

function detailHtml(f, i) {
  const mine = new Set(state.rows.flatMap(r => r.drugs));
  const swappable = f.drugs.filter(d => mine.has(d) && !["smoking", "grapefruit", "alcohol"].includes(d)).slice(0, 2);
  return `<div class="pad">
    ${chainHtml(f)}
    <p class="detail">${esc(f.detail)}</p>
    <p class="todo"><b>What to do:</b> ${esc(f.advice)}</p>
    <div class="acts">
      ${swappable.map(d => `<button class="btn" data-swap="${d}">${icon("swap", 15)} Alternatives to ${esc(nameOf(d).name)}</button>`).join("")}
      <button class="btn quiet" data-query="${esc(f.lens_name)}">${icon("code", 15)} Show the query</button>
    </div>
    <div class="swapbox" id="swap-${i}"></div>
    <p class="src">Source: ${esc(f.source || "")}</p>
  </div>`;
}

function wireDetail() {
  $$("[data-swap]").forEach(b => b.onclick = () => runSwap(b.dataset.swap, b.closest(".finding").querySelector(".swapbox")));
  $$("[data-query]").forEach(b => b.onclick = () => openHood(b.dataset.query));
}

// ------------------------------------------------------------------ safer swap (Relate transactions)
function runSwap(drug, box, all = false) {
  const r = rx.alternatives(state.patient, drug);
  const name = nameOf(drug).name;
  const list = all ? r.options : r.options.slice(0, 4);
  const row = (o, best) => `<div class="opt ${best ? "best" : ""}">
      <span class="nm">${esc(o.name)}<small>${o.added.length ? "new: " + esc(o.added.map(a => a.title.replace(/ — combined load \d+/, "")).join("; ")) : `resolves ${o.resolved.length}, adds nothing new`}</small></span>
      <span class="sc">${o.score}</span><span class="d ${o.delta < 0 ? "down" : o.delta > 0 ? "up" : ""}">${o.delta > 0 ? "+" : ""}${o.delta}</span>
      <button class="btn" data-apply="${o.id}">Use this</button></div>`;
  box.innerHTML = `<div class="swap">
    <p>Each option was tried inside a Relate transaction, all six checks re-ran, then it was rolled back: ${r.options.length + 1} what-ifs in ${r.ms} ms. Current risk score ${r.baseline}.</p>
    ${list.map((o, k) => row(o, k === 0 && o.delta < 0)).join("")}
    <div class="opt"><span class="nm">Stop ${esc(name)}<small>check whether it is still needed</small></span><span class="sc">${r.stopScore}</span>
      <span class="d ${r.stopScore < r.baseline ? "down" : ""}">${r.stopScore - r.baseline}</span><button class="btn" data-apply="">Stop it</button></div>
    ${!all && r.options.length > 4 ? `<button class="btn quiet" data-all>Show all ${r.options.length} alternatives</button>` : ""}
  </div>`;
  $$("[data-apply]", box).forEach(b => b.onclick = () => applySwap(drug, b.dataset.apply || null));
  const allBtn = $("[data-all]", box); if (allBtn) allBtn.onclick = () => runSwap(drug, box, true);
}

function applySwap(drug, alt) {
  const before = state.rows.map(r => r.id);
  rx.q(rx.queries.swap, { patient: state.patient, drug, alt }, { record: true, label: "Apply change" });
  const msg = alt ? `Replaced ${nameOf(drug).name} with ${nameOf(alt).name}.` : `Stopped ${nameOf(drug).name}.`;
  state.open = null; refresh();
  toast(msg, () => {
    rx.q("MATCH (:Patient {id: $p})-[t:TAKES]->() DELETE t", { p: state.patient });
    rx.q("UNWIND $ids AS x MATCH (p:Patient {id: $p}), (pr:Product {id: x}) MERGE (p)-[:TAKES]->(pr)", { p: state.patient, ids: before });
    refresh();
  });
}

// ------------------------------------------------------------------ symptom
function runSymptom() {
  const txt = $("#sym-input").value.trim();
  if (!txt) { $("#symptom").innerHTML = ""; focusLanes(state.open); return; }
  const r = rx.symptom(state.patient, txt);
  const box = $("#symptom");
  if (!r.symptom) { box.innerHTML = `<div class="symptom"><h3>No symptom matches “${esc(txt)}”</h3>Try different words, for example dizzy, confused or swollen ankles.</div>`; return; }
  const body = r.suspects.length ? r.suspects.map(s => `<div class="suspect"><b>${esc(s.drug)}</b><ul>
      ${s.direct.length ? `<li>Known side effect</li>` : ""}
      ${s.via.map(v => `<li>Adds to ${esc(v.effect.toLowerCase())}</li>`).join("")}
      ${s.amps.map(a => `<li class="amp">${icon("alert", 14)}Level raised by ${esc(a.name)} (${esc(a.pwname)})</li>`).join("")}</ul></div>`).join("")
    : `<p>None of these medicines is linked to it in the graph.</p>`;
  box.innerHTML = `<div class="symptom"><button class="icon-btn close" aria-label="Close">${icon("x", 16)}</button>
    <h3>${esc(r.symptom.name)}: ${r.suspects.length ? "most likely causes" : "no likely cause"}</h3>${body}</div>`;
  $(".close", box).onclick = () => { box.innerHTML = ""; $("#sym-input").value = ""; focusLanes(state.open); };
  const ids = new Set(r.suspects.map(s => s.drug_id));
  $$("#meds li[data-id]").forEach((li, k) => { const hit = state.rows[k].drugs.some(d => ids.has(d)); li.classList.toggle("lit", hit); li.classList.toggle("dim", !hit && ids.size > 0); });
}

// ------------------------------------------------------------------ inputs
function wire() {
  dropdown($("#med-input"), $("#med-dd"), txt => rx.resolve(txt, 6).map(h => ({ id: h.id, title: h.name,
      sub: h.kind === "combination" ? "contains " + h.ingredients.join(" + ") : (h.ingredients[0] !== h.name ? h.ingredients.join(", ") : "") })),
    it => { rx.addProduct(state.patient, it.id); refresh(); });
  $$("#toggles input").forEach(cb => cb.onchange = () => { cb.checked ? rx.addProduct(state.patient, cb.dataset.p) : rx.removeProduct(state.patient, cb.dataset.p); refresh(); });
  $("#sym-input").addEventListener("keydown", e => { if (e.key === "Enter") runSymptom(); if (e.key === "Escape") { e.target.value = ""; runSymptom(); } });
  $("#hood-btn").onclick = () => openHood();
  $("#hood-close").onclick = closeHood; $("#scrim").onclick = closeHood;
  document.addEventListener("keydown", e => { if (e.key === "Escape" && $("#hood").classList.contains("open")) closeHood(); });
  window.addEventListener("resize", () => requestAnimationFrame(drawLanes));
  $("#cy-go").onclick = runCypher;
  const ex = {
    "Strong inhibitors of each pathway": "MATCH (d:Drug)-[:INHIBITS {strength: 'strong'}]->(p:Pathway)\nRETURN p.name AS pathway, collect(d.name) AS strong_inhibitors",
    "Every two-step route from clarithromycin to simvastatin": "MATCH path = (a:Drug {id: 'clarithromycin'})-[*2]-(b:Drug {id: 'simvastatin'})\nRETURN [n IN nodes(path) | coalesce(n.name, n.id)] AS route, [r IN relationships(path) | type(r)] AS via",
    "Medicines that can start a cascade into ankle swelling": "MATCH (a:Drug)-[:MAY_CAUSE]->(s:Condition {id: 'c_peripheral_edema'})-[:IS_A*0..2]->(t)<-[:TREATS]-(b:Drug)\nRETURN a.name AS cause, collect(DISTINCT b.name) AS then_treated_with",
    "Most anticholinergic medicines": "MATCH (d:Drug)-[c:CONTRIBUTES]->(:Effect {id: 'fx_acb'})\nRETURN d.name AS medicine, c.weight AS acb_score ORDER BY acb_score DESC, medicine LIMIT 12",
    "The six checks stored in the graph": "MATCH (l:Lens) RETURN l.name AS check, l.description AS what_it_does ORDER BY l.ord",
  };
  $("#cy-examples").innerHTML = Object.keys(ex).map(k => `<option>${esc(k)}</option>`).join("");
  $("#cy-input").value = Object.values(ex)[0];
  $("#cy-examples").onchange = e => { $("#cy-input").value = ex[e.target.value]; runCypher(); };
}

function dropdown(input, dd, search, pick) {
  let items = [], sel = 0, timer;
  const close = () => dd.classList.remove("on");
  const draw = () => {
    dd.innerHTML = items.length ? items.map((it, i) => `<div class="dd-item ${i === sel ? "sel" : ""}" data-i="${i}" role="option">${esc(it.title)}${it.sub ? `<small>${esc(it.sub)}</small>` : ""}</div>`).join("")
      : `<div class="dd-item"><small>Nothing in the knowledge graph matches that yet.</small></div>`;
    dd.classList.add("on");
    $$(".dd-item[data-i]", dd).forEach(el => el.onmousedown = e => { e.preventDefault(); choose(+el.dataset.i); });
  };
  const choose = i => { if (!items[i]) return; pick(items[i]); input.value = ""; close(); };
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { const v = input.value.trim(); if (v.length < 2) return close(); items = search(v); sel = 0; draw(); }, 80); });
  input.addEventListener("keydown", e => {
    if (e.key === "ArrowDown") { sel = Math.min(sel + 1, items.length - 1); draw(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); draw(); e.preventDefault(); }
    else if (e.key === "Enter") { choose(sel); e.preventDefault(); }
    else if (e.key === "Escape") close();
  });
  input.addEventListener("blur", () => setTimeout(close, 120));
}

// ------------------------------------------------------------------ under the hood
function openHood(lensName = null) {
  $("#hood").classList.add("open"); $("#hood").setAttribute("aria-hidden", "false"); $("#scrim").classList.add("on");
  renderHood();
  if (lensName) {
    const q = $$("#qlog details").find(d => d.dataset.label === lensName);
    if (q) { q.open = true; q.classList.add("flash"); setTimeout(() => q.scrollIntoView({ behavior: "smooth", block: "center" }), 320); }
  }
}
function closeHood() { $("#hood").classList.remove("open"); $("#hood").setAttribute("aria-hidden", "true"); $("#scrim").classList.remove("on"); }

function renderHood() {
  $("#engine").textContent = `Relate's WebAssembly engine, in memory in this tab: ${rx.stats.n} nodes and ${rx.stats.r.toLocaleString()} relationships, ready in ${(rx.loadMs / 1000).toFixed(1)} s. This review ran six Cypher checks in ${state.ms.toFixed(0)} ms.`;
  const seen = new Set();
  const entries = rx.log.filter(l => { if (seen.has(l.label)) return false; seen.add(l.label); return true; }).slice(0, 12);
  $("#qlog").innerHTML = entries.map(l => `<details class="q" data-label="${esc(l.label)}"><summary><span>${esc(l.label)}</span><span>${l.rows} rows in ${l.ms.toFixed(1)} ms</span></summary><pre>${esc(l.cypher)}</pre></details>`).join("");
  renderAbout();
  requestAnimationFrame(renderGraph);
}

function renderGraph() {
  if (!cy) cy = cytoscape({ container: $("#cy"), minZoom: 0.3, maxZoom: 2.5, style: [
    { selector: "node", style: { "background-color": "data(color)", label: "data(short)", "font-size": 9, "font-family": "Atkinson, sans-serif", color: "#18263a", "text-valign": "bottom", "text-margin-y": 3, width: 12, height: 12 } },
    { selector: "node[label='Patient']", style: { width: 20, height: 20, shape: "round-rectangle", "font-weight": 700 } },
    { selector: "edge", style: { width: 1.2, "line-color": "data(color)", "target-arrow-color": "data(color)", "target-arrow-shape": "triangle", "arrow-scale": 0.6, "curve-style": "bezier", opacity: 0.7 } },
  ]});
  const p = current(), nodes = new Map(), edges = new Map();
  const add = (id, label, name) => { if (!nodes.has(id)) nodes.set(id, { id, label, name }); };
  const link = (s, r, t, color = "#c9d3cd") => { const k = `${s}|${r}|${t}`; if (!edges.has(k)) edges.set(k, { s, t, color }); };
  add(p.id, "Patient", p.name.split(",")[0]);
  for (const r of state.rows) { add(r.id, "Product", r.name); link(p.id, "TAKES", r.id); r.drugs.forEach((d, k) => { add(d, "Drug", r.ingredients[k]); link(r.id, "CONTAINS", d); }); }
  for (const c of p.conditions) { add(c.id, "Condition", c.name); link(p.id, "HAS", c.id); }
  for (const f of state.findings) for (const e of f.edges) { for (const id of [e.s, e.t]) { const n = nameOf(id); add(id, n.label, n.name); } link(e.s, e.r, e.t, SEV_COLOR[f.severity]); }
  const col = { Patient: 0, Product: 1, Drug: 2, Pathway: 3, DrugClass: 3, Effect: 4, Pattern: 4, Condition: 5 };
  const by = {}; for (const n of nodes.values()) (by[col[n.label] ?? 3] ||= []).push(n);
  const W = $("#cy").clientWidth || 580, H = $("#cy").clientHeight || 340, els = [];
  for (const [c, list] of Object.entries(by)) list.forEach((n, i) => els.push({ group: "nodes",
    data: { id: n.id, label: n.label, short: n.name.length > 16 ? n.name.slice(0, 15) + "…" : n.name, color: LABEL_COLOR[n.label] || "#999" },
    position: { x: 30 + (+c) * ((W - 60) / 5), y: list.length === 1 ? H / 2 : 20 + i * ((H - 40) / (list.length - 1)) } }));
  for (const [k, e] of edges) if (nodes.has(e.s) && nodes.has(e.t)) els.push({ group: "edges", data: { id: k, source: e.s, target: e.t, color: e.color } });
  cy.elements().remove(); cy.add(els); cy.resize(); cy.fit(undefined, 16);
}

function runCypher() {
  const q = $("#cy-input").value.trim(); if (!q) return;
  const t = performance.now();
  const env = JSON.parse(rx.db.execute(q, null, { readOnly: true }));
  const ms = (performance.now() - t).toFixed(1);
  if (env.error) { $("#cy-out").innerHTML = `<p class="err">${esc(env.error)}</p>`; return; }
  const cols = env.columns || Object.keys(env.rows[0] || {});
  const cell = v => esc(typeof v === "object" && v !== null ? (Array.isArray(v) ? v.join(", ") : JSON.stringify(v)) : v);
  $("#cy-out").innerHTML = `<p class="note">${env.rows.length} rows in ${ms} ms. Read-only mode is enforced by the engine.</p>
    <table class="res"><tr>${cols.map(c => `<th>${esc(c)}</th>`).join("")}</tr>${env.rows.slice(0, 40).map(r => `<tr>${cols.map(c => `<td>${cell(r[c])}</td>`).join("")}</tr>`).join("")}</table>`;
}

function renderAbout() {
  const labels = rx.q("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c ORDER BY c DESC");
  const rels = rx.q("MATCH (a)-[r]->(b) RETURN labels(a)[0] AS a, type(r) AS t, labels(b)[0] AS b, count(*) AS c ORDER BY c DESC");
  $("#about").innerHTML = `<p class="note">One Relate file, <code>store/rxrelate.rl</code>, holds the knowledge, the six checks and the demo patients. ${labels.map(l => `${l.c} ${esc(l.l)}`).join(", ")}.</p>
    <table class="res"><tr><th>Relationship</th><th>Count</th></tr>${rels.map(r => `<tr><td><code>(:${esc(r.a)})-[:${esc(r.t)}]->(:${esc(r.b)})</code></td><td>${r.c}</td></tr>`).join("")}</table>`;
}

function toast(msg, undo) {
  $$(".toast").forEach(t => t.remove());
  const t = document.createElement("div"); t.className = "toast"; t.innerHTML = `<span>${esc(msg)}</span>${undo ? "<button>Undo</button>" : ""}`;
  document.body.appendChild(t);
  if (undo) $("button", t).onclick = () => { t.remove(); undo(); };
  setTimeout(() => t.remove(), 5000);
}

window.rxrelate = { get rx() { return rx; }, state, select, openFinding, runSwap, runSymptom, openHood, closeHood };
