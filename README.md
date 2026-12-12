# RxRelate

**An offline medication-safety graph that finds what pairwise interaction checkers miss. It explains every warning as a path, ranks safer alternatives with transactional what-ifs, and runs entirely inside a browser tab on [Relate](https://relatedb.ai).**

> Live demo (no install, nothing leaves your browser): **`https://<your-user>.github.io/rxrelate/`** · 2-minute video: **`<link>`**
>
> ```bash
> pip install -r requirements.txt && python -m rxrelate check --patient pt_fatima    # first result in about 10 seconds
> ```

![RxRelate in the browser](docs/img/hero.png)

---

## Use case

**The problem.** According to WHO, half of all preventable harm in medical care is medication-related, and medication errors cost about **US$42 billion a year**. Older people taking several medicines are among those at highest risk. The tools in pharmacies today mostly look up **pairs of drugs in a table**. The serious harm usually hides in **connections**:

| What goes wrong | Why a pairwise table misses it | The relationships that reveal it |
|---|---|---|
| A new antibiotic raises a statin to toxic levels, but the pair isn't in the table, or the table doesn't say why | the risk is a **mechanism**, not a pair | `(Drug)-[:INHIBITS]->(:Pathway {CYP3A4})<-[:SUBSTRATE_OF]-(Drug)` |
| Warfarin + an NSAID + an SSRI; an opioid + gabapentin + a sleep aid | each pair looks "moderate"; the **sum of 3+ drugs** is the danger | `(Drug)-[:CONTRIBUTES {weight}]->(:Effect)` summed, and raised further when another drug lifts a contributor's level |
| ACE inhibitor/ARB + diuretic + NSAID ("triple whammy" kidney injury) | it's a **3-drug syndrome** | `(:Pattern)-[:REQUIRES]->(:DrugClass)<-[:SUBCLASS_OF*]-(:DrugClass)<-[:IN_CLASS]-(Drug)` |
| Paracetamol inside "Panadol Night" **and** plain paracetamol | different **brand names** | `(:Product)-[:CONTAINS]->(:Drug)` |
| Amlodipine causes ankle swelling, so a diuretic is added (a **prescribing cascade**); levodopa causes nausea, so metoclopramide is added, which worsens Parkinson's | needs **side-effect → indication** reasoning | `(A)-[:MAY_CAUSE]->(:Condition)-[:IS_A*0..2]->(:Condition)<-[:TREATS]-(B)` |
| An NSAID for a patient with kidney disease; an anticholinergic load in dementia | needs the **patient's diagnoses** | `(:Patient)-[:HAS]->(:Condition)<-[:WORSENS]-(Drug)<-[:CONTAINS]-(:Product)<-[:TAKES]-(:Patient)` (a cycle) |

**Who it's for.** Community and hospital **pharmacists** doing a medication review, **prescribers** in clinics without an integrated record, and **caregivers** holding a bag of medicines from three doctors. RxRelate is designed for places where cloud tools don't fit: **low-connectivity clinics** (it runs offline from one static page) and **privacy-sensitive settings** (patient data never leaves the device).

<p align="center"><img src="docs/img/cascade.png" width="58%"> <img src="docs/img/safer-swap.png" width="40%"></p>

**What it does**, on top of the six lenses above:

- **Symptom detective.** The patient reports "muscle pain". The graph answers with *Simvastatin: a known adverse effect, and its level is raised by Clarithromycin via CYP3A4.*
- **Safer swap.** For any drug, every alternative with the same indication is applied inside a **Relate transaction**, all six lenses re-run, then `ROLLBACK`. For Margaret, swapping clarithromycin for amoxicillin drops her risk score from **73 to 54**. For Linda, the graph pushes paroxetine toward options that don't block tamoxifen activation. That is the pharmacist's question: *what should we use instead?*
- **Explainable by construction.** Every finding carries its graph path (`edges`), plain-language mechanism, advice and source (FDA DDI table, product labels, CredibleMeds, ACB scale, Beers 2023, ThinkCascades…).

### Five real-world demo patients (stored in the graph)

| Patient | Story | What the graph finds |
|---|---|---|
| **Margaret, 79** | 8 medicines from 3 prescribers + OTC sleep aid; walk-in clinic adds Klacid | 18 findings, **13 beyond pairwise**: critical clarithromycin→simvastatin (CYP3A4), triple whammy, hidden paracetamol duplicate, two cascades, NSAID in CKD, falls load |
| **Linda, 52** | tamoxifen for ER+ breast cancer; paroxetine for flushes/depression; tramadol | **critical**: paroxetine blocks CYP2D6 so tamoxifen is never activated (silent treatment failure); serotonin load; tramadol loses its analgesic effect |
| **Emily, 27** | starts TB treatment at a district clinic; lamotrigine for epilepsy; the pill | rifampicin induces CYP3A4/UGT: **contraceptive failure + loss of seizure control**; estrogen also lowers lamotrigine |
| **Robert, 74** | Parkinson's + early dementia; each symptom got a new prescription | levodopa → nausea → **metoclopramide (worsens Parkinson's)**, donepezil → incontinence → oxybutynin (opposing drugs), ACE-inhibitor cough → dextromethorphan + fluoxetine = **critical serotonin load** |
| **James, 66** | COVID-positive, eligible for Paxlovid | ritonavir: **critical** simvastatin; major apixaban, amlodipine, alprazolam. The co-formulated ritonavir→nirmatrelvir boost is correctly *not* flagged |

---

## How it uses Relate

### Mode: **single file** (`store/rxrelate.rl`), and why

| Requirement | Why a single-file Relate store fits |
|---|---|
| Ship the knowledge **to pharmacies and clinics, including offline ones** | one 600 KB artifact you can version, checksum, email, put on a USB stick, or host as a static file |
| **Knowledge and logic travel together** | the six analysis lenses are stored *inside the graph* as `(:Lens {cypher})` nodes. Updating the `.rl` file updates the rules everywhere, with no code deploy |
| Judges and auditors can **inspect it** | open it with `relate --database store/rxrelate.rl` or `relate.connect("store/rxrelate.rl")`; everything is Cypher-queryable |
| Must also run **in a browser tab** | it is written with the **JSON snapshot codec** (`RELATE_SNAPSHOT_FORMAT=json`), the codec Relate's wasm32 build reads |

The **browser** runs Relate **in memory** (`new RelateDb()` in WebAssembly). The npm 1.6.0 wasm build doesn't yet expose `openBundle`, so `rxrelate export-web` dumps the `.rl` store to `web/data/graph.json`. The page replays it into Relate-WASM with batched `UNWIND` statements in about 0.8 s, including engine start-up. The `.rl` file stays the single source of truth. In-memory is right for the browser because demo-patient edits and what-ifs are per session; your own patients are kept in `localStorage` and replayed at start-up.

### What the graph models

```
(:Patient)-[:TAKES]->(:Product)-[:CONTAINS]->(:Drug)-[:IN_CLASS]->(:DrugClass)-[:SUBCLASS_OF*]->(:DrugClass)
(:Patient)-[:HAS]->(:Condition)-[:IS_A*]->(:Condition)
(:Drug)-[:SUBSTRATE_OF {level, route: clearance|activation|absorption}]->(:Pathway)   // CYP3A4/2D6/2C9/2C19/1A2, P-gp, UGT, xanthine oxidase, renal Li/OAT, chelation, acid
(:Drug)-[:INHIBITS|INDUCES {strength}]->(:Pathway)
(:Drug)-[:CONTRIBUTES {weight}]->(:Effect)          // QT, serotonin, bleeding, CNS depression, K+, ACB, falls, bradycardia, Na+, seizures
(:Drug)-[:MAY_CAUSE {cascade}]->(:Condition)   (:Drug)-[:TREATS]->(:Condition)   (:Drug)-[:WORSENS {severity}]->(:Condition)
(:Condition)-[:SIGN_OF]->(:Effect)   (:Condition)-[:SENSITIVE_TO]->(:Effect)
(:Pattern)-[:REQUIRES {slot}]->(:DrugClass)   (:Lens {cypher})   (:About)
```

**510 nodes · 1,259 relationships**: 144 ingredients (including grapefruit, smoking, alcohol and St John's wort, which act on pathways too), 161 products (generics, brands and real combinations such as Panadol Night, Co-codamol, Hyzaar, Exforge and Paxlovid), 12 pathways, 10 effects, 76 conditions, 11 multi-drug syndromes, 6 lenses, 5 patients. Every clinical fact is in human-readable CSV under [`knowledge/`](knowledge) with a `source` column.

### Relate capabilities used

| Capability | Where |
|---|---|
| Embedded Python library (`relate-db`), single-file `.rl` store, JSON snapshot codec | [`rxrelate/build.py`](rxrelate/build.py), [`rxrelate/engine.py`](rxrelate/engine.py) |
| **Relate WebAssembly** (`@relate/relate-wasm`) running the *identical* lens Cypher in the browser | [`web/js/rxdb.js`](web/js/rxdb.js) |
| Multi-hop & variable-length patterns (`[:IS_A*0..2]`, `[:SUBCLASS_OF*0..3]`), pattern comprehensions, `EXISTS {}`, list `reduce`, `UNION ALL` | [`lenses/*.cypher`](lenses) |
| **Full-text indexes** with **fuzzy** matching (`klacd~`, `simvastatn~`, wildcard `pana*`) for brand/generic/typo lookup and symptom search | `name_search`, `condition_search` |
| **Transactions** as a what-if engine (Python `autocommit=False` + `rollback()`, WASM `begin()`/`rollback()`) | `RxRelate.what_if()`, `RxDb.whatIf()` |
| Read-only safety for agent/user Cypher (`EXPLAIN` → `query_type` in Python; `execute(q, p, {readOnly:true})` in WASM) | `read_only_query()`, Cypher console |
| Uniqueness constraints as id indexes; `properties()` export | build / export |
| **MCP**: agents (Claude Desktop, Claude Code…) call the graph as tools | [`rxrelate/mcp_server.py`](rxrelate/mcp_server.py) |

Performance: a full 6-lens analysis takes **6–20 ms** in Python and **15–140 ms** in the browser. A safer-swap ranking (12 transactions × 6 lenses) takes **about 0.25 s** in the browser. The store builds in **0.16 s**.

```mermaid
flowchart LR
  CSV[knowledge/*.csv<br/>sourced facts] --> B(rxrelate build)
  L[lenses/*.cypher] --> B
  B --> RL[(store/rxrelate.rl<br/>single-file Relate store<br/>knowledge + Lens nodes + patients)]
  RL --> PY[Python engine / CLI<br/>relate-db embedded]
  RL --> MCP[MCP server<br/>Claude & other agents]
  RL -- export-web --> J[web/data/graph.json]
  J --> W[Browser: Relate WASM<br/>same lenses, offline, private]
```

---

## Setup and run

### 1 · Browser (nothing to install)
Open the **live demo** link above. To run it locally, use any static server (browsers block WebAssembly from `file://`):
```bash
git clone https://github.com/<your-user>/rxrelate && cd rxrelate
python -m http.server 8000 -d web          # then open http://localhost:8000
```
Pick a demo patient from the tabs. Each problem is one line, and the chart on the left draws a line between the medicines it involves. Open a problem to see why (the graph path), what to do, and **Alternatives**, which ranks safer swaps. Type a symptom into the search box to see which medicine is the likely cause. **Under the hood** shows the patient's graph, the exact Cypher that ran, and a read-only query console. Use **New patient** to type real brand names (typos are fine).

### 2 · Python CLI (Python 3.10+)
```bash
pip install -r requirements.txt            # relate-db (Relate's Python library), mcp, pytest
python -m rxrelate patients
python -m rxrelate check --patient pt_fatima
python -m rxrelate check "Klacid, Zocor, Brufen, Panadol Night, Coumadin, Exforge" --has "kidney disease, falls"
python -m rxrelate symptom pt_fatima "muscle pain"
python -m rxrelate swap pt_sara paroxetine
python -m rxrelate lenses                  # the Cypher stored in the graph
python -m rxrelate cypher "MATCH (d:Drug)-[:INHIBITS {strength:'strong'}]->(p:Pathway) RETURN p.name, collect(d.name)"
pytest -q                                  # 31 golden clinical cases
```
Rebuild the store after editing `knowledge/` or `lenses/`: `python -m rxrelate build && python -m rxrelate export-web`.

### 3 · Use it from an AI agent (MCP)
```json
{ "mcpServers": { "rxrelate": { "command": "python", "args": ["-m", "rxrelate", "mcp"], "cwd": "/path/to/rxrelate" } } }
```
Tools: `check_medicines`, `analyze_patient`, `explain_symptom`, `safer_alternatives`, `list_demo_patients`, `graph_query` (read-only). Ask Claude: *"My dad takes Coumadin, Brufen and Panadol Night and has kidney disease. Anything I should ask his pharmacist?"*

With the Relate CLI installed you can also inspect the store directly: `relate --database store/rxrelate.rl --read-only "MATCH (l:Lens) RETURN l.name"` or serve it with `relate serve --mcp stdio --database store/rxrelate.rl --read-only`.

**No API keys and no paid services are needed for any feature.**

---

## Where the data lives

| Path | What |
|---|---|
| **`store/rxrelate.rl`** | **the persistent Relate store** (single file, JSON snapshot): knowledge graph + `Lens` rules + 5 demo patients |
| `knowledge/*.csv`, `knowledge/patients.json` | human-auditable source facts, each with a `source` column |
| `lenses/*.cypher` | the six analysis lenses (also stored in the graph) |
| `web/data/graph.json` | export of the store that the browser replays into Relate-WASM |
| `web/vendor/relate/` | Relate WebAssembly build 1.6.0 (Apache-2.0), vendored so the page works offline |

---

## Project structure
```
rxrelate/  build.py  engine.py  cli.py  export.py  mcp_server.py
lenses/    1_mechanism  2_additive  3_syndromes  4_duplicates  5_cascades  6_disease (.cypher)
knowledge/ drugs  classes  products  pathways  pathway_roles  effects  effect_contributions
           conditions  adverse_effects  treats  disease_cautions  patterns (.csv)  patients.json
web/       index.html  js/app.js  js/rxdb.js  css/style.css  data/graph.json  vendor/
tests/     test_clinical_cases.py
```

## Clinical scope and limits (please read)
RxRelate is a **hackathon prototype for decision support and education**. It is **not a medical device** and not a substitute for a pharmacist's or prescriber's judgement. The knowledge base is hand-curated (about 140 common ingredients) from public references cited on every finding. Severity calibration is simplified: strength × sensitivity, with a bump for narrow-therapeutic-index drugs and drugs whose failure is critical. It does not yet model doses, renal function values, pharmacogenomics or timing. These are natural next steps: they are all just more nodes and relationships, which is the point.

## What's next
Load RxNorm/ATC and the full FDA DDI tables; add dose and eGFR as relationship properties; pharmacogenomic `(:Patient)-[:HAS_PHENOTYPE]->(:Pathway)` edges (CYP2D6 poor metabolisers become one more path); WASM `openBundle` for direct `.rl` loading; `relate push` to Neo4j Aura for population-level pharmacovigilance across clinics.

## Built with, and AI disclosure
Relate 1.6.0 (Python `relate-db`, `@relate/relate-wasm`), Cytoscape.js, Lucide icons (ISC, vendored in `web/js/icons.js`), the Atkinson Hyperlegible typeface (SIL OFL, chosen for low-vision legibility), the MCP Python SDK. **AI use:** the code, knowledge-base curation and documentation were written with substantial help from Claude (Anthropic) as a coding and research assistant; clinical facts were checked against the cited public sources and are covered by the golden tests in `tests/`.

License: MIT (code). Third-party licences are in `LICENSE`.
