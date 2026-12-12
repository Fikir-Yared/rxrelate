// RxRelate in the browser: the same graph and the same Cypher lenses as the
// Python engine, running inside Relate's WebAssembly build. No server, no
// network calls after load: patient data never leaves this tab.
import init, { RelateDb } from "../vendor/relate/relate.js";

const SEV_ORDER = { critical: 0, major: 1, moderate: 2, minor: 3 };

export class RxDb {
  static async open(graphUrl = "./data/graph.json", onStep = () => {}) {
    const t0 = performance.now();
    onStep("Starting Relate (WebAssembly)…");
    await init({ module_or_path: new URL("../vendor/relate/relate_bg.wasm", import.meta.url) });
    const db = new RelateDb();
    const rx = new RxDb(db);
    onStep("Fetching knowledge graph…");
    const data = await (await fetch(graphUrl)).json();
    rx.queries = data.queries;
    rx.weights = data.severity_weight;
    onStep("Loading graph into Relate…");
    rx.load(data);
    rx.lenses = rx.q("MATCH (l:Lens) RETURN l.id AS id, l.name AS name, l.description AS description, l.cypher AS cypher ORDER BY l.ord");
    rx.loadMs = Math.round(performance.now() - t0);
    rx.stats = rx.q("MATCH (n) WITH count(n) AS n MATCH ()-[r]->() RETURN n, count(r) AS r")[0];
    return rx;
  }

  constructor(db) { this.db = db; this.log = []; }

  q(cypher, params = null, { record = false, label = "" } = {}) {
    const t = performance.now();
    const env = JSON.parse(this.db.execute(cypher, params ? JSON.stringify(params) : null));
    const ms = performance.now() - t;
    if (env.error) throw new Error(env.error + "\n" + cypher.slice(0, 200));
    if (record) this.log.unshift({ label, cypher, params, ms, rows: env.rows.length });
    if (this.log.length > 40) this.log.length = 40;
    return env.rows;
  }

  load(data) {
    for (const label of Object.keys(data.nodes)) {
      this.q(`CREATE CONSTRAINT ${label.toLowerCase()}_id IF NOT EXISTS FOR (n:${label}) REQUIRE n.id IS UNIQUE`);
    }
    for (const [label, rows] of Object.entries(data.nodes)) {
      this.q(`UNWIND $rows AS r CREATE (n:${label}) SET n = r`, { rows });
    }
    for (const g of data.rels) {
      this.q(`UNWIND $rows AS r MATCH (a:${g.from} {id: r.s}), (b:${g.to} {id: r.t}) CREATE (a)-[x:${g.type}]->(b) SET x = r.p`, { rows: g.rows });
    }
    this.q("CREATE FULLTEXT INDEX name_search IF NOT EXISTS FOR (n:Drug|Product) ON EACH [n.name, n.aka]");
    this.q("CREATE FULLTEXT INDEX condition_search IF NOT EXISTS FOR (n:Condition) ON EACH [n.name, n.synonyms]");
  }

  score(findings) { return findings.reduce((s, f) => s + (this.weights[f.severity] || 0), 0); }

  patients() {
    return this.q(`MATCH (p:Patient) RETURN p.id AS id, p.name AS name, p.story AS story, p.age AS age, coalesce(p.demo, false) AS demo,
      [(p)-[:TAKES]->(x:Product) | {id: x.id, name: x.name, ingredients: [(x)-[:CONTAINS]->(d:Drug) | d.name]}] AS products,
      [(p)-[:HAS]->(c:Condition) | {id: c.id, name: c.name}] AS conditions ORDER BY p.demo DESC, coalesce(p.ord, 99), p.id`);
  }

  analyze(patient, { record = true } = {}) {
    const out = [];
    for (const lens of this.lenses) {
      const rows = this.q(lens.cypher, { patient }, { record, label: lens.name });
      for (const r of rows) out.push({ ...r, lens_name: lens.name });
    }
    out.sort((a, b) => (SEV_ORDER[a.severity] - SEV_ORDER[b.severity]) || a.lens.localeCompare(b.lens) || a.title.localeCompare(b.title));
    return out;
  }

  resolve(text, limit = 6) {
    const terms = text.replace(/[-+()\/\\:"*?~^]/g, " ").split(/\s+/).filter(Boolean);
    if (!terms.length) return [];
    const tries = [terms.map(t => t.length > 3 ? `${t}*` : t).join(" AND "),
                   terms.map(t => t.length > 4 ? `${t}~` : `${t}*`).join(" AND "),
                   terms.map(t => `${t}~`).join(" ")];
    for (const qq of tries) {
      try {
        const hits = this.q(this.queries.resolve, { q: qq, limit: limit * 3 });
        if (hits.length) return hits.slice(0, limit);
      } catch (e) { /* malformed partial input: try next spelling */ }
    }
    return [];
  }

  findCondition(text) {
    const terms = text.replace(/[-+()\/\\:"*?~^']/g, " ").split(/\s+/).filter(Boolean);
    if (!terms.length) return [];
    for (const qq of [terms.join(" AND "), terms.map(t => `${t}~`).join(" AND "), terms.join(" "), terms.map(t => `${t}~`).join(" ")]) {
      try { const h = this.q(this.queries.find_condition, { q: qq }); if (h.length) return h; } catch (e) { /* next */ }
    }
    return [];
  }

  conditions() { return this.q("MATCH (c:Condition) WHERE c.kind = 'disease' RETURN c.id AS id, c.name AS name ORDER BY c.name"); }

  symptom(patient, text) {
    const hits = this.findCondition(text);
    if (!hits.length) return { symptom: null, suspects: [] };
    return { symptom: hits[0], suspects: this.q(this.queries.symptom, { patient, symptom: hits[0].id }, { record: true, label: "Symptom detective" }) };
  }

  setRegimen(pid, name, productIds, conditionIds) {
    this.q("MERGE (p:Patient {id: $id}) SET p.name = $name, p.demo = false", { id: pid, name });
    this.q("MATCH (p:Patient {id: $id})-[r:TAKES|HAS]->() DELETE r", { id: pid });
    this.q("UNWIND $ps AS x MATCH (p:Patient {id: $id}), (pr:Product {id: x}) MERGE (p)-[:TAKES]->(pr)", { id: pid, ps: productIds });
    this.q("UNWIND $cs AS x MATCH (p:Patient {id: $id}), (c:Condition {id: x}) MERGE (p)-[:HAS]->(c)", { id: pid, cs: conditionIds });
  }

  addProduct(pid, productId) { this.q("MATCH (p:Patient {id: $id}), (pr:Product {id: $x}) MERGE (p)-[:TAKES]->(pr)", { id: pid, x: productId }); }
  removeProduct(pid, productId) { this.q("MATCH (p:Patient {id: $id})-[t:TAKES]->(:Product {id: $x}) DELETE t", { id: pid, x: productId }); }
  addCondition(pid, cid) { this.q("MATCH (p:Patient {id: $id}), (c:Condition {id: $x}) MERGE (p)-[:HAS]->(c)", { id: pid, x: cid }); }
  removeCondition(pid, cid) { this.q("MATCH (p:Patient {id: $id})-[h:HAS]->(:Condition {id: $x}) DELETE h", { id: pid, x: cid }); }

  // A hypothetical regimen change evaluated inside a Relate transaction that is always rolled back.
  whatIf(patient, drug, alt) {
    this.db.begin();
    try {
      this.q(this.queries.swap, { patient, drug, alt });
      return this.analyze(patient, { record: false });
    } finally {
      this.db.rollback();
    }
  }

  alternatives(patient, drug) {
    const key = f => f.lens + ":" + f.title.split(" — ")[0];
    const base = this.analyze(patient, { record: false });
    const baseKeys = new Set(base.map(key));
    const baseline = this.score(base);
    const cands = this.q(this.queries.candidates, { patient, drug }, { record: true, label: "Safer-swap candidates" });
    const t = performance.now();
    const options = cands.map(c => {
      const f = this.whatIf(patient, drug, c.id);
      const keys = new Set(f.map(key));
      return { ...c, score: this.score(f), delta: this.score(f) - baseline,
        resolved: [...baseKeys].filter(k => !keys.has(k)).map(k => k.split(":").slice(1).join(":")),
        added: f.filter(x => !baseKeys.has(key(x))), findings: f };
    });
    const stop = this.whatIf(patient, drug, null);
    options.sort((a, b) => a.score - b.score || a.name.localeCompare(b.name));
    const ms = Math.round(performance.now() - t);
    this.log.unshift({ label: `What-if × ${cands.length + 1} (BEGIN … ROLLBACK each)`, cypher: this.queries.swap, params: { patient, drug, alt: "…" }, ms, rows: cands.length + 1 });
    return { drug, baseline, stopScore: this.score(stop), stopFindings: stop, options, ms };
  }

  names(ids) {
    return this.q("MATCH (n) WHERE n.id IN $ids RETURN n.id AS id, labels(n)[0] AS label, n.name AS name", { ids });
  }
}
