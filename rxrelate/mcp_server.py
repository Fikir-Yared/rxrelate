"""MCP server: lets Claude Desktop, Claude Code or any MCP agent use RxRelate as a pharmacist's graph.

    python -m rxrelate mcp            # stdio transport

Tools return structured JSON with the graph path behind every finding, so the
agent can explain *why* instead of guessing. Writes only happen inside rolled-back
what-if transactions; free-form Cypher is EXPLAIN-checked and refused unless read-only.
"""
from __future__ import annotations

import atexit
import concurrent.futures
import json

from mcp.server.fastmcp import FastMCP

from .engine import DEFAULT_STORE, RxRelate, score


def serve(store=DEFAULT_STORE):
    # A Relate connection is thread-affine: own it on one worker thread and route every call to it.
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    holder: dict = {}

    def run(fn):
        def _job():
            if "rx" not in holder:
                holder["rx"] = RxRelate(store)
            return fn(holder["rx"])
        return pool.submit(_job).result()

    def _close():  # close on the owning thread, before the interpreter tears down
        if "rx" in holder:
            pool.submit(holder.pop("rx").close).result()
        pool.shutdown()
    atexit.register(_close)

    app = FastMCP("rxrelate", instructions=(
        "RxRelate is a medication-safety knowledge graph (Relate embedded graph DB). Use check_medicines for a list of "
        "medicine names (brands/typos OK) plus diagnoses; explain each finding with its 'edges' path and 'source'. "
        "Use explain_symptom when a patient reports a new symptom, and safer_alternatives before recommending a change. "
        "Always present results as decision support for a pharmacist or prescriber, not as a diagnosis."))

    @app.tool()
    def check_medicines(medicines: list[str], diagnoses: list[str] | None = None) -> str:
        """Analyse a regimen. medicines: brand or generic names (fuzzy matched). diagnoses: free text like
        'kidney disease', 'falls', 'dementia'. Returns resolved products and findings from six graph lenses."""
        def f(rx: RxRelate):
            resolved, products, conds = [], [], []
            for m in medicines:
                h = rx.resolve(m, 1)
                resolved.append({"input": m, "match": h[0]["name"] if h else None, "ingredients": h[0]["ingredients"] if h else []})
                if h:
                    products.append(h[0]["id"])
            for d in diagnoses or []:
                h = rx.find_condition(d)
                if h:
                    conds.append(h[0]["id"])
            with rx.what_if():
                rx.create_patient("pt_mcp", "MCP patient", products, conds)
                findings = rx.analyze("pt_mcp")
            return {"resolved": resolved, "risk_score": score(findings), "findings": findings}
        return json.dumps(run(f), ensure_ascii=False, default=str)

    @app.tool()
    def list_demo_patients() -> str:
        """Demo patients stored in the graph (ids usable with analyze_patient / explain_symptom / safer_alternatives)."""
        return json.dumps(run(lambda rx: rx.patients()), ensure_ascii=False)

    @app.tool()
    def analyze_patient(patient_id: str) -> str:
        """Run all lenses for a stored patient id, e.g. 'pt_fatima'."""
        return json.dumps(run(lambda rx: rx.analyze(patient_id)), ensure_ascii=False, default=str)

    @app.tool()
    def explain_symptom(patient_id: str, symptom: str) -> str:
        """Which of the patient's medicines could cause this symptom (directly, via a shared effect, or because another
        drug raises its level)? Ranked with graph evidence."""
        return json.dumps(run(lambda rx: rx.symptom(patient_id, symptom)), ensure_ascii=False, default=str)

    @app.tool()
    def safer_alternatives(patient_id: str, drug_id: str) -> str:
        """Rank replacements for one drug (id like 'clarithromycin'). Each candidate is applied in a Relate transaction,
        every lens re-runs, then the transaction is rolled back."""
        def f(rx):
            r = rx.alternatives(patient_id, drug_id)
            return {**r, "options": r["options"][:8]}
        return json.dumps(run(f), ensure_ascii=False, default=str)

    @app.tool()
    def graph_query(cypher: str) -> str:
        """Read-only Cypher against the knowledge graph. Labels: Drug, Product, DrugClass, Pathway, Effect, Condition,
        Pattern, Patient, Lens. Rels: CONTAINS, IN_CLASS, SUBCLASS_OF, SUBSTRATE_OF, INHIBITS, INDUCES, CONTRIBUTES,
        MAY_CAUSE, TREATS, WORSENS, IS_A, SIGN_OF, SENSITIVE_TO, REQUIRES, TAKES, HAS. Writes are refused."""
        try:
            return json.dumps(run(lambda rx: rx.read_only_query(cypher)[:200]), ensure_ascii=False, default=str)
        except Exception as e:  # noqa: BLE001 - return the engine's explanation to the agent
            return json.dumps({"error": str(e)})

    try:
        app.run()
    finally:
        _close()


if __name__ == "__main__":
    serve()
