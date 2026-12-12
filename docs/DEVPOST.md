# Devpost submission: copy and paste

## Project name
RxRelate

## Elevator pitch (≤200 chars)
An offline medication-safety graph on Relate that finds what pairwise checkers miss: enzyme paths, 3-drug syndromes, prescribing cascades. Runs in a browser tab; patient data never leaves it.

## About the project

### Inspiration
According to WHO, half of all preventable harm in medical care is medication-related, and medication errors cost about US$42 billion a year. Older people on many medicines are among the most exposed. Yet the checkers in most pharmacies still look up **two drugs at a time in a table**. Real patients take eight, from three prescribers and a pharmacy counter. The harm hides in the **connections**:

- an antibiotic blocks the enzyme that clears a statin;
- three "moderate" bleeding or sedation risks add up to one severe one;
- a side effect gets treated with yet another drug (a *prescribing cascade*);
- the same ingredient sits inside two brand names;
- a drug is fine in general but wrong for *this* patient's kidney disease or dementia.

All of these are graph problems, so we built a graph.

### What it does
RxRelate models patients, products, ingredients, enzymes and transporters, pharmacodynamic effects, drug classes, conditions and multi-drug syndromes as **one connected graph** in a single Relate file. Six **lenses** (Cypher queries stored *inside* the graph as `Lens` nodes) read a regimen:

1. **Hidden mechanisms**: `Drug-[:INHIBITS|INDUCES]->Pathway<-[:SUBSTRATE_OF]-Drug` across CYP3A4/2D6/2C9/2C19/1A2, P-gp, UGT, xanthine oxidase, renal lithium/methotrexate handling, and gut chelation/acid. It understands **prodrugs**: blocking CYP2D6 means tamoxifen or codeine *fails*, rather than becoming toxic.
2. **Additive effects of 3+ drugs**: sums each drug's weighted contribution to QT, serotonin, bleeding, CNS depression, potassium, anticholinergic burden, falls, bradycardia, sodium and seizure threshold. If another drug raises a contributor's blood level through a pathway, its weight goes up, so mechanisms and effects are composed.
3. **Multi-drug syndromes**: `Pattern-[:REQUIRES]->DrugClass` slots filled through class hierarchies (the "triple whammy", nitrate + PDE-5, methotrexate + trimethoprim…). The rules are data.
4. **Hidden duplicates**: the same ingredient inside two brands; two drugs of one class.
5. **Prescribing cascades**: `A-[:MAY_CAUSE]->symptom-[:IS_A*]->condition<-[:TREATS]-B`. A diagnosis that justifies B downgrades the alert; if B worsens one of the patient's diseases (metoclopramide in Parkinson's), it is raised.
6. **Drug–disease conflicts**: the cycle `Patient-[:HAS]->Condition<-[:WORSENS]-Drug<-[:CONTAINS]-Product<-[:TAKES]-Patient`, plus two-hop versions through effects (dementia × anticholinergic load).

On top of the lenses:
- **Symptom detective**: "muscle pain?" → *Simvastatin: a known adverse effect, and its level is raised by clarithromycin via CYP3A4.*
- **Safer swap**: every alternative with the same indication is applied inside a **Relate transaction**, all lenses re-run, then **ROLLBACK**. Candidates are ranked by the resulting risk. Margaret's score drops from 73 to 54 with amoxicillin instead of clarithromycin.
- **Explainability**: every finding returns its graph path, a plain-language mechanism, advice and a citation.

For **Margaret, 79** (8 medicines), RxRelate finds 18 issues. **13 of them need 3+ drugs, her diagnoses, side-effect chains or hidden ingredients, which a pairwise table can't produce.** Other demo patients cover tamoxifen + paroxetine (silent cancer-treatment failure), TB treatment + the pill + lamotrigine at a district clinic, a Parkinson's cascade, and a Paxlovid-day check.

### How we built it, and why Relate
- **Single-file store (`store/rxrelate.rl`)**: knowledge, analysis rules and demo patients in one 600 KB artifact that can be versioned, emailed, or carried on a USB stick to a clinic without reliable internet. We write it with the **JSON snapshot codec** so the same bundle format is readable by Relate's wasm32 build.
- **Relate WebAssembly**: the whole app runs **inside a browser tab**. 511 nodes and 1,259 relationships load in under a second, six lenses run in 15–140 ms, and a 12-transaction safer-swap ranking takes about 0.25 s. No server, no account, works offline, and **patient data never leaves the device**. That matters in healthcare.
- **Embedded Python (`relate-db`)**: build pipeline, CLI and golden tests (31 clinical cases in 0.6 s). The **same Cypher** runs in Python and in the browser, with identical scores.
- **Fuzzy full-text indexes**: brand and generic names with typos (`klacd` → Clarithromycin, `panadol night` → paracetamol + diphenhydramine).
- **Transactions as a what-if engine**: `autocommit=False` + `rollback()` in Python; `begin()`/`rollback()` in WASM.
- **MCP server**: Claude and other agents can call `check_medicines`, `explain_symptom`, `safer_alternatives` and a read-only `graph_query`. Writes are refused through EXPLAIN classification in Python and the engine's `readOnly` mode in WASM.

### Challenges
- **Clinical calibration**: severity = inhibitor strength × substrate sensitivity, a direction (toxicity vs treatment failure, including prodrugs), and a bump for narrow-therapeutic-index or efficacy-critical drugs. We tuned it against well-known cases and encoded them as tests.
- **Avoiding false alarms**: ritonavir *intentionally* boosts nirmatrelvir in Paxlovid, so co-formulated ingredients are excluded. Cascades are downgraded when the patient's diagnosis already justifies the second drug.
- The npm WASM build doesn't expose `openBundle` yet, so the browser replays an export of the `.rl` store with batched `UNWIND`s. The `.rl` file stays the single source of truth.

### Designed for the people who use it
The interface is a medication review sheet, not a dashboard. Each problem is one line; the chart on the left draws a line between the medicines involved, like a pharmacist's pen marks. Details open in place: the graph path written as plain statements ("Clarithromycin blocks CYP3A4", "Simvastatin depends on CYP3A4"), what to do, and a ranked list of safer alternatives. The Cypher, the graph view and the query log live in an "Under the hood" drawer. The typeface is Atkinson Hyperlegible, designed by the Braille Institute for low-vision readers, and the palette comes from the pharmacy counter: prescription-pad green, ink, red pen and amber glass.

### Accomplishments we're proud of
- Findings no pairwise table can produce, each with its graph path and a citation.
- One file, three runtimes (Python, MCP agent, browser) running the same queries.
- Fully offline and private by design: a realistic tool for clinics in low-connectivity regions.

### What we learned
Clinical knowledge is naturally a graph. Once mechanisms, effects, classes and conditions are nodes, new kinds of safety check become a few lines of Cypher rather than a new rules engine. An embedded graph database that runs in a browser makes that deployable where it's needed most.

### What's next
RxNorm/ATC and full FDA DDI tables; dose and eGFR on relationships; pharmacogenomic `HAS_PHENOTYPE` edges (a CYP2D6 poor metaboliser is just another path); loading `.rl` directly via WASM `openBundle`; `relate push` to Neo4j Aura for population-level pharmacovigilance across clinics.

### Disclaimer
Hackathon prototype for decision support and education. It is not a medical device and not a substitute for professional judgement.

## Built with
relate, relate-db, relate-wasm, webassembly, cypher, python, javascript, cytoscape.js, lucide, atkinson-hyperlegible, mcp, neo4j

## Relate capabilities, third-party tools, AI use (required statement)
- **Relate**: embedded Python library (`relate-db` 1.6.0) with a single-file `.rl` store (JSON snapshot codec); `@relate/relate-wasm` 1.6.0 in the browser; Cypher multi-hop and variable-length patterns, pattern comprehensions, EXISTS subqueries, UNION ALL; full-text indexes with fuzzy and wildcard search; uniqueness constraints; explicit transactions with rollback for what-if analysis; read-only enforcement (EXPLAIN query_type / readOnly execution).
- **Third-party**: Cytoscape.js (MIT) for the graph view; Lucide icons (ISC); Atkinson Hyperlegible typeface (OFL); MCP Python SDK; pytest. Clinical facts come from public sources cited per fact (FDA drug-interaction tables, product labels, CredibleMeds categories, ACB scale, AGS Beers 2023, STOPP/START, ThinkCascades).
- **AI**: Claude (Anthropic) was used substantially as a coding and research assistant to write the code, curate the knowledge base and draft the documentation. Clinical facts were checked against the cited sources and are covered by golden tests.
- **No paid APIs or keys are required.**

## Links
- Repo: https://github.com/<your-user>/rxrelate (topics: `relate`, `relate-neo4j-hackathon`)
- Live demo: https://<your-user>.github.io/rxrelate/
- Video: <YouTube link>
