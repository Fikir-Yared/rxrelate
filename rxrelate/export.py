"""Export the Relate store to the JSON the browser build replays into Relate-WASM.

The npm build of Relate's WebAssembly engine (1.6.0) starts from an empty
in-memory graph, so the browser rebuilds *the same graph* from this dump with
batched UNWIND statements (about 0.1 s). The dump is generated from
store/rxrelate.rl, never from the CSVs, so the .rl file stays the single source of truth.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import engine
from .engine import DEFAULT_STORE, ROOT, RxRelate

OUT = ROOT / "web" / "data" / "graph.json"


def export(store=DEFAULT_STORE, out: Path = OUT) -> dict:
    with RxRelate(store, read_only=False) as rx:
        nodes: dict[str, list] = {}
        for r in rx.q("MATCH (n) RETURN labels(n)[0] AS label, properties(n) AS p ORDER BY label, n.id"):
            nodes.setdefault(r["label"], []).append(r["p"])
        rels: dict[str, list] = {}
        for r in rx.q("MATCH (a)-[r]->(b) RETURN labels(a)[0] AS sl, type(r) AS t, labels(b)[0] AS tl, "
                      "a.id AS s, b.id AS e, properties(r) AS p"):
            key = f"{r['sl']}|{r['t']}|{r['tl']}"
            rels.setdefault(key, []).append({"s": r["s"], "t": r["e"], "p": r["p"]})
    queries = {k.lower(): getattr(engine, k).strip() for k in ("RESOLVE", "FIND_CONDITION", "SYMPTOM", "CANDIDATES", "SWAP")}
    data = {"format": "rxrelate-graph/1", "source": "store/rxrelate.rl", "queries": queries,
            "severity_weight": engine.SEVERITY_WEIGHT, "nodes": nodes,
            "rels": [{"from": k.split("|")[0], "type": k.split("|")[1], "to": k.split("|")[2], "rows": v} for k, v in rels.items()]}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str), encoding="utf-8")
    n = sum(len(v) for v in nodes.values()); m = sum(len(v) for v in rels.values())
    print(f"wrote {out.relative_to(ROOT)}: {n} nodes, {m} relationships, {out.stat().st_size // 1024} KB")
    return data


if __name__ == "__main__":
    export()
