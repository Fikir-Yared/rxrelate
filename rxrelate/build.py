"""Build the RxRelate knowledge graph into a single-file Relate store.

    python -m rxrelate.build            # -> store/rxrelate.rl

Everything in knowledge/*.csv, the lens queries in lenses/*.cypher and the
demo patients in knowledge/patients.json end up in ONE file. The store is
written with a JSON snapshot so the very same bundle format is also readable
by Relate's WebAssembly build.
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KNOW = ROOT / "knowledge"
LENSES = ROOT / "lenses"
DEFAULT_STORE = ROOT / "store" / "rxrelate.rl"

# JSON snapshot codec: readable by every Relate surface, including wasm32.
os.environ.setdefault("RELATE_SNAPSHOT_FORMAT", "json")
import relate  # noqa: E402  (must come after the env var)


def rows(name: str) -> list[dict]:
    with open(KNOW / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def split(v: str) -> list[str]:
    return [x.strip() for x in (v or "").split(";") if x.strip()]


def boolean(v: str) -> bool:
    return str(v).strip().lower() in ("true", "1", "yes")


def load_lenses() -> list[dict]:
    out = []
    for f in sorted(LENSES.glob("*.cypher")):
        meta, body = {}, []
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith("// ") and ":" in line and not body:
                k, v = line[3:].split(":", 1)
                meta[k.strip()] = v.strip()
            else:
                body.append(line)
        out.append({"id": meta["id"], "name": meta["name"], "description": meta.get("description", ""),
                    "ord": int(meta.get("order", 99)), "cypher": "\n".join(body).strip(), "file": f"lenses/{f.name}"})
    return out


def build(store: Path = DEFAULT_STORE, quiet: bool = False) -> dict:
    t0 = time.time()
    store = Path(store)
    if store.exists():
        shutil.rmtree(store) if store.is_dir() else store.unlink()
    store.parent.mkdir(parents=True, exist_ok=True)
    db = relate.connect(str(store))
    run = lambda q, p=None: db.execute(q, p or {})  # noqa: E731

    # ---- schema first: unique ids + full-text search -------------------------
    for label in ["Drug", "DrugClass", "Product", "Pathway", "Effect", "Condition", "Pattern", "Patient", "Lens"]:
        run(f"CREATE CONSTRAINT {label.lower()}_id IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE")

    # ---- nodes ----------------------------------------------------------------
    classes = rows("classes.csv")
    run("UNWIND $rows AS r CREATE (:DrugClass {id: r.id, name: r.name, duplicate_alert: r.dup})",
        {"rows": [{"id": c["id"], "name": c["name"], "dup": boolean(c["duplicate_alert"])} for c in classes]})
    run("UNWIND $rows AS r MATCH (c:DrugClass {id: r.id}), (p:DrugClass {id: r.parent}) CREATE (c)-[:SUBCLASS_OF]->(p)",
        {"rows": [c for c in classes if c["parent"]]})

    drugs = rows("drugs.csv")
    combo_only = {"clavulanate"}  # never sold alone
    drug_rows = [{
        "id": d["id"], "name": d["name"], "aka": split(d["aka"]), "kind": d["kind"],
        "prodrug": boolean(d["prodrug"]), "narrow_ti": boolean(d["narrow_ti"]),
        "efficacy_critical": boolean(d["efficacy_critical"]),
        "standalone": d["id"] not in combo_only and d["kind"] == "drug",
        "classes": split(d["classes"]),
    } for d in drugs]
    run("""UNWIND $rows AS r
           CREATE (d:Drug {id: r.id, name: r.name, aka: r.aka, kind: r.kind, prodrug: r.prodrug,
                           narrow_ti: r.narrow_ti, efficacy_critical: r.efficacy_critical, standalone: r.standalone})""",
        {"rows": drug_rows})
    run("""UNWIND $rows AS r UNWIND r.classes AS cid
           MATCH (d:Drug {id: r.id}), (c:DrugClass {id: cid}) CREATE (d)-[:IN_CLASS]->(c)""", {"rows": drug_rows})

    # Every ingredient you can buy on its own gets a generic product; combos and brands come from products.csv.
    generic = [{"id": "p_" + d["id"], "name": d["name"], "aka": d["aka"], "kind": "generic" if d["kind"] == "drug" else d["kind"],
                "ingredients": [d["id"]]} for d in drug_rows if d["id"] not in combo_only]
    combos = [{"id": p["id"], "name": p["name"], "aka": split(p["aka"]), "kind": "combination",
               "ingredients": split(p["ingredients"])} for p in rows("products.csv")]
    run("""UNWIND $rows AS r
           CREATE (p:Product {id: r.id, name: r.name, aka: r.aka, kind: r.kind})
           WITH p, r UNWIND r.ingredients AS ing
           MATCH (d:Drug {id: ing}) CREATE (p)-[:CONTAINS]->(d)""", {"rows": generic + combos})

    run("UNWIND $rows AS r CREATE (:Pathway {id: r.id, name: r.name, kind: r.kind, description: r.description})",
        {"rows": rows("pathways.csv")})
    roles = rows("pathway_roles.csv")
    run("""UNWIND $rows AS r MATCH (d:Drug {id: r.drug}), (p:Pathway {id: r.pathway})
           CREATE (d)-[:SUBSTRATE_OF {level: r.level, route: r.route, source: r.source}]->(p)""",
        {"rows": [r for r in roles if r["role"] == "substrate"]})
    run("""UNWIND $rows AS r MATCH (d:Drug {id: r.drug}), (p:Pathway {id: r.pathway})
           CREATE (d)-[:INHIBITS {strength: r.level, source: r.source}]->(p)""",
        {"rows": [r for r in roles if r["role"] == "inhibitor"]})
    run("""UNWIND $rows AS r MATCH (d:Drug {id: r.drug}), (p:Pathway {id: r.pathway})
           CREATE (d)-[:INDUCES {strength: r.level, source: r.source}]->(p)""",
        {"rows": [r for r in roles if r["role"] == "inducer"]})

    run("""UNWIND $rows AS r CREATE (:Effect {id: r.id, name: r.name, moderate_at: toInteger(r.moderate_at),
           major_at: toInteger(r.major_at), critical_at: toInteger(r.critical_at), min_drugs: toInteger(r.min_drugs),
           why: r.why, advice: r.advice})""", {"rows": rows("effects.csv")})
    run("""UNWIND $rows AS r MATCH (d:Drug {id: r.drug}), (e:Effect {id: r.effect})
           CREATE (d)-[:CONTRIBUTES {weight: toInteger(r.weight), source: r.source}]->(e)""",
        {"rows": rows("effect_contributions.csv")})

    conds = rows("conditions.csv")
    run("UNWIND $rows AS r CREATE (:Condition {id: r.id, name: r.name, kind: r.kind, synonyms: r.syn})",
        {"rows": [{"id": c["id"], "name": c["name"], "kind": c["kind"], "syn": split(c["synonyms"])} for c in conds]})
    run("UNWIND $rows AS r MATCH (a:Condition {id: r.id}), (b:Condition {id: r.is_a}) CREATE (a)-[:IS_A]->(b)",
        {"rows": [c for c in conds if c["is_a"]]})
    run("""UNWIND $rows AS r UNWIND r.fx AS f MATCH (a:Condition {id: r.id}), (e:Effect {id: f})
           CREATE (a)-[:SIGN_OF]->(e)""", {"rows": [{"id": c["id"], "fx": split(c["sign_of"])} for c in conds]})
    run("""UNWIND $rows AS r UNWIND r.fx AS f MATCH (a:Condition {id: r.id}), (e:Effect {id: f})
           CREATE (a)-[:SENSITIVE_TO]->(e)""", {"rows": [{"id": c["id"], "fx": split(c["sensitive_to"])} for c in conds]})

    run("""UNWIND $rows AS r MATCH (d:Drug {id: r.drug}), (c:Condition {id: r.condition})
           CREATE (d)-[:MAY_CAUSE {frequency: r.frequency, cascade: r.cascade <> 'false', expected: r.cascade = 'expected',
                                   source: r.source}]->(c)""", {"rows": rows("adverse_effects.csv")})
    run("UNWIND $rows AS r MATCH (d:Drug {id: r.drug}), (c:Condition {id: r.condition}) CREATE (d)-[:TREATS]->(c)",
        {"rows": rows("treats.csv")})
    run("""UNWIND $rows AS r MATCH (d:Drug {id: r.drug}), (c:Condition {id: r.condition})
           CREATE (d)-[:WORSENS {severity: r.severity, note: r.note, source: r.source}]->(c)""",
        {"rows": rows("disease_cautions.csv")})

    pats = rows("patterns.csv")
    run("""UNWIND $rows AS r CREATE (:Pattern {id: r.id, name: r.name, severity: r.severity, why: r.why,
           advice: r.advice, source: r.source})""", {"rows": pats})
    req = [{"p": p["id"], "slot": i, "c": c} for p in pats for i, slot in enumerate(p["slots"].split(";")) for c in slot.split("|")]
    run("""UNWIND $rows AS r MATCH (p:Pattern {id: r.p}), (c:DrugClass {id: r.c})
           CREATE (p)-[:REQUIRES {slot: r.slot}]->(c)""", {"rows": req})

    # ---- analysis logic travels inside the same file ------------------------
    lenses = load_lenses()
    run("""UNWIND $rows AS r CREATE (:Lens {id: r.id, name: r.name, description: r.description, ord: r.ord,
           cypher: r.cypher, file: r.file})""", {"rows": lenses})

    # ---- demo patients (persisted, inspectable) -------------------------------
    patients = json.loads((KNOW / "patients.json").read_text(encoding="utf-8"))
    for k, p in enumerate(patients):
        run("CREATE (:Patient {id: $id, name: $name, age: $age, sex: $sex, story: $story, demo: true, ord: $ord})", {**p, "ord": k})
        run("UNWIND $c AS cid MATCH (pt:Patient {id: $id}), (c:Condition {id: cid}) CREATE (pt)-[:HAS]->(c)",
            {"id": p["id"], "c": p["conditions"]})
        run("UNWIND $p AS pid MATCH (pt:Patient {id: $id}), (pr:Product {id: pid}) CREATE (pt)-[:TAKES]->(pr)",
            {"id": p["id"], "p": p["products"]})

    # full-text indexes power fuzzy brand/generic lookup and symptom search
    run("CREATE FULLTEXT INDEX name_search IF NOT EXISTS FOR (n:Drug|Product) ON EACH [n.name, n.aka]")
    run("CREATE FULLTEXT INDEX condition_search IF NOT EXISTS FOR (n:Condition) ON EACH [n.name, n.synonyms]")

    stats = {
        "nodes": db.execute("MATCH (n) RETURN count(n) AS c").fetchone()["c"],
        "relationships": db.execute("MATCH ()-[r]->() RETURN count(r) AS c").fetchone()["c"],
        "by_label": {r["l"]: r["c"] for r in db.execute("MATCH (n) RETURN labels(n)[0] AS l, count(*) AS c ORDER BY l")},
        "by_type": {r["t"]: r["c"] for r in db.execute("MATCH ()-[r]->() RETURN type(r) AS t, count(*) AS c ORDER BY t")},
    }
    run("CREATE (:About {id: 'about', name: 'RxRelate knowledge graph', version: '1.0.0', built: $built, "
        "nodes: $n, relationships: $r, disclaimer: $d})",
        {"built": time.strftime("%Y-%m-%d"), "n": stats["nodes"], "r": stats["relationships"],
         "d": "Clinical decision support for education and pharmacist review. Not a substitute for professional judgement."})
    db.flush()
    db.close()
    stats["seconds"] = round(time.time() - t0, 2)
    stats["store"] = str(store.relative_to(ROOT)) if store.is_relative_to(ROOT) else str(store)
    stats["bytes"] = store.stat().st_size if store.is_file() else sum(f.stat().st_size for f in store.rglob("*") if f.is_file())
    if not quiet:
        print(json.dumps(stats, indent=2))
    return stats


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_STORE)
