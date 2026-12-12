"""RxRelate analysis engine: runs the lens queries stored *inside* the graph.

The engine has no clinical rules of its own. It reads (:Lens) nodes from the
Relate store and executes their Cypher with the patient id as a parameter, so
the browser (WASM) and this Python engine produce identical findings.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable

os.environ.setdefault("RELATE_SNAPSHOT_FORMAT", "json")
import relate  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORE = ROOT / "store" / "rxrelate.rl"

SEVERITY_WEIGHT = {"critical": 10, "major": 6, "moderate": 3, "minor": 1}
SEVERITY_ORDER = {"critical": 0, "major": 1, "moderate": 2, "minor": 3}

RESOLVE = """
CALL db.index.fulltext.queryNodes('name_search', $q) YIELD node, score
WITH node, score ORDER BY score DESC LIMIT $limit
OPTIONAL MATCH (node)<-[:CONTAINS]-(g:Product {id: 'p_' + node.id})
WITH coalesce(g, node) AS p, max(score) AS score
WHERE p:Product
RETURN p.id AS id, p.name AS name, p.kind AS kind,
       [(p)-[:CONTAINS]->(d:Drug) | d.name] AS ingredients, score
ORDER BY score DESC
"""

SYMPTOM = """
MATCH (hit:Condition {id: $symptom})
MATCH (pt:Patient {id: $patient})-[:TAKES]->(:Product)-[:CONTAINS]->(d:Drug)
WITH hit, collect(DISTINCT d) AS regimen
UNWIND regimen AS d
OPTIONAL MATCH (d)-[:MAY_CAUSE]->(s:Condition)-[:IS_A*0..2]->(hit)
OPTIONAL MATCH (hit)-[:SIGN_OF]->(e:Effect)<-[k:CONTRIBUTES]-(d)
WITH hit, regimen, d, collect(DISTINCT s.name) AS direct,
     [x IN collect(DISTINCT {id: e.id, effect: e.name, w: k.weight}) WHERE x.id IS NOT NULL] AS via
WHERE size(direct) > 0 OR size(via) > 0
OPTIONAL MATCH (d)-[sub:SUBSTRATE_OF]->(pw:Pathway)<-[i:INHIBITS]-(amp:Drug)
  WHERE amp IN regimen AND amp <> d AND sub.route = 'clearance'
    AND i.strength IN ['strong', 'moderate'] AND sub.level IN ['sensitive', 'moderate']
WITH hit, d, direct, via, [a IN collect(DISTINCT {id: amp.id, name: amp.name, pw: pw.id, pwname: pw.name}) WHERE a.id IS NOT NULL] AS amps
WITH hit, d, direct, via, amps,
     (CASE WHEN size(direct) > 0 THEN 3 ELSE 0 END) + reduce(s = 0, x IN via | s + x.w) + (CASE WHEN size(amps) > 0 THEN 3 ELSE 0 END) AS likelihood
RETURN hit.id AS symptom_id, hit.name AS symptom, d.id AS drug_id, d.name AS drug, direct, via, amps, likelihood,
       [x IN via | {s: d.id, r: 'CONTRIBUTES', t: x.id}] + [x IN via | {s: hit.id, r: 'SIGN_OF', t: x.id}] +
       CASE WHEN size(direct) > 0 THEN [{s: d.id, r: 'MAY_CAUSE', t: hit.id}] ELSE [] END +
       reduce(acc = [], a IN amps | acc + [{s: a.id, r: 'INHIBITS', t: a.pw}, {s: d.id, r: 'SUBSTRATE_OF', t: a.pw}]) AS edges
ORDER BY likelihood DESC
"""

CANDIDATES = """
MATCH (pt:Patient {id: $patient})-[:TAKES]->(:Product)-[:CONTAINS]->(x:Drug {id: $drug})
MATCH (x)-[:TREATS]->(c:Condition)
WITH pt, x, collect(DISTINCT c) AS indications
WITH pt, x, indications, [c IN indications WHERE (pt)-[:HAS]->(c)] AS mine
UNWIND (CASE WHEN size(mine) > 0 THEN mine ELSE indications END) AS t
MATCH (t)-[:IS_A*0..2]->(:Condition)<-[:TREATS]-(alt:Drug)
WHERE alt <> x AND alt.standalone AND NOT EXISTS { (pt)-[:TAKES]->(:Product)-[:CONTAINS]->(alt) }
RETURN alt.id AS id, alt.name AS name, collect(DISTINCT t.name) AS treats
ORDER BY name
"""

FIND_CONDITION = """
CALL db.index.fulltext.queryNodes('condition_search', $q) YIELD node, score
RETURN node.id AS id, node.name AS name, node.kind AS kind, score ORDER BY score DESC LIMIT 5
"""

SWAP = """
MATCH (pt:Patient {id: $patient})-[t:TAKES]->(p:Product)-[:CONTAINS]->(:Drug {id: $drug})
OPTIONAL MATCH (p)-[:CONTAINS]->(keep:Drug) WHERE keep.id <> $drug
WITH pt, t, collect(keep.id) AS keep_ids
DELETE t
WITH pt, keep_ids + (CASE WHEN $alt IS NULL THEN [] ELSE [$alt] END) AS add_ids
UNWIND add_ids AS gid
MATCH (gp:Product {id: 'p_' + gid})
MERGE (pt)-[:TAKES]->(gp)
"""


def score(findings: Iterable[dict]) -> int:
    return sum(SEVERITY_WEIGHT.get(f["severity"], 0) for f in findings)


class RxRelate:
    """Thin wrapper around one embedded Relate connection."""

    def __init__(self, store: str | Path = DEFAULT_STORE, read_only: bool = False):
        self.store = str(store)
        self.db = relate.connect(self.store, read_only=read_only)
        self.lenses = [dict(r) for r in self.db.execute(
            "MATCH (l:Lens) RETURN l.id AS id, l.name AS name, l.description AS description, l.cypher AS cypher "
            "ORDER BY l.ord")]

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def q(self, cypher: str, params: dict | None = None) -> list[dict]:
        return [dict(r) for r in self.db.execute(cypher, params or {})]

    def read_only_query(self, cypher: str, params: dict | None = None, limit_ms: int = 5000) -> list[dict]:
        """Run untrusted (agent/user) Cypher safely: EXPLAIN-classify first, refuse anything but a pure read."""
        planned = self.db.execute("EXPLAIN " + cypher, params or {}).consume()
        if planned.query_type != "r":
            raise PermissionError(f"only read queries are allowed (this one is {planned.query_type!r})")
        return self.q(cypher, params)

    # -- lookup ---------------------------------------------------------------
    def resolve(self, text: str, limit: int = 5) -> list[dict]:
        """Fuzzy brand/generic name lookup (full-text index with edit distance)."""
        terms = [t for t in text.replace("-", " ").split() if t]
        if not terms:
            return []
        q = " AND ".join(f"{t}~" if len(t) > 4 else f"{t}*" for t in terms)
        hits = self.q(RESOLVE, {"q": q, "limit": limit * 3})
        if not hits:
            hits = self.q(RESOLVE, {"q": " ".join(f"{t}~" for t in terms), "limit": limit * 3})
        return hits[:limit]

    def patients(self) -> list[dict]:
        return self.q("MATCH (p:Patient) RETURN p.id AS id, p.name AS name, p.story AS story, "
                      "[(p)-[:TAKES]->(x:Product) | x.name] AS products, [(p)-[:HAS]->(c:Condition) | c.name] AS conditions "
                      "ORDER BY p.id")

    # -- patient workspace ------------------------------------------------------
    def create_patient(self, pid: str, name: str, products: list[str], conditions: list[str] = ()):  # noqa: B006
        self.q("MERGE (p:Patient {id: $id}) SET p.name = $name, p.demo = false", {"id": pid, "name": name})
        self.q("MATCH (p:Patient {id: $id})-[r:TAKES|HAS]->() DELETE r", {"id": pid})
        self.q("UNWIND $ps AS x MATCH (p:Patient {id: $id}), (pr:Product {id: x}) MERGE (p)-[:TAKES]->(pr)",
               {"id": pid, "ps": list(products)})
        self.q("UNWIND $cs AS x MATCH (p:Patient {id: $id}), (c:Condition {id: x}) MERGE (p)-[:HAS]->(c)",
               {"id": pid, "cs": list(conditions)})

    # -- analysis -------------------------------------------------------------
    def analyze(self, patient: str) -> list[dict]:
        findings = []
        for lens in self.lenses:
            for row in self.q(lens["cypher"], {"patient": patient}):
                row["lens_name"] = lens["name"]
                findings.append(row)
        findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["lens"], f["title"]))
        return findings

    def find_condition(self, text: str) -> list[dict]:
        """Exact full-text match first; fall back to fuzzy (typo-tolerant) terms."""
        terms = [t for t in text.replace("'", " ").replace("-", " ").split() if t]
        if not terms:
            return []
        for q in (" AND ".join(terms), " AND ".join(f"{t}~" for t in terms),
                  " ".join(terms), " ".join(f"{t}~" for t in terms)):
            hits = self.q(FIND_CONDITION, {"q": q})
            if hits:
                return hits
        return []

    def symptom(self, patient: str, text: str) -> dict:
        hits = self.find_condition(text)
        if not hits:
            return {"symptom": None, "suspects": []}
        hit = hits[0]
        return {"symptom": hit, "suspects": self.q(SYMPTOM, {"patient": patient, "symptom": hit["id"]})}

    @contextmanager
    def what_if(self):
        """Hypothetical edits inside a Relate transaction that is always rolled back."""
        self.db.autocommit = False
        try:
            yield self
        finally:
            self.db.rollback()
            self.db.autocommit = True

    def swap(self, patient: str, drug: str, alt: str | None) -> dict:
        with self.what_if():
            self.q(SWAP, {"patient": patient, "drug": drug, "alt": alt})
            findings = self.analyze(patient)
        return {"alt": alt, "score": score(findings), "findings": findings}

    def alternatives(self, patient: str, drug: str) -> dict:
        base = self.analyze(patient)
        key = lambda f: f["lens"] + ":" + f["title"].split(" — ")[0]  # noqa: E731
        base_titles = {key(f) for f in base}
        options = []
        for c in self.q(CANDIDATES, {"patient": patient, "drug": drug}):
            r = self.swap(patient, drug, c["id"])
            titles = {key(f) for f in r["findings"]}
            options.append({**c, "score": r["score"], "delta": r["score"] - score(base),
                            "resolved": sorted(t.split(":", 1)[1] for t in base_titles - titles),
                            "new": sorted(t.split(":", 1)[1] for t in titles - base_titles),
                            "worst": r["findings"][0]["severity"] if r["findings"] else "none"})
        stop = self.swap(patient, drug, None)
        options.sort(key=lambda o: (o["score"], o["name"]))
        return {"drug": drug, "baseline": score(base), "stop_score": stop["score"], "options": options}
