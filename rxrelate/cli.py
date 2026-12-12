"""rxrelate command line.

  rxrelate build                         rebuild store/rxrelate.rl from knowledge/*.csv + lenses/*.cypher
  rxrelate patients                      list the demo patients stored in the graph
  rxrelate check --patient pt_fatima     run every lens for a stored patient
  rxrelate check "Klacid, Zocor 20, Brufen" --has "kidney disease, falls"
                                         ad-hoc check: brand names are resolved by fuzzy full-text search;
                                         the patient is created inside a transaction that is rolled back
  rxrelate symptom pt_fatima "muscle pain"   which of her medicines could explain the symptom?
  rxrelate swap pt_fatima clarithromycin     rank safer alternatives via what-if transactions
  rxrelate lenses                        print the Cypher of every lens (stored in the graph)
  rxrelate cypher "MATCH (d:Drug)-[:INHIBITS]->(p:Pathway {id:'CYP3A4'}) RETURN d.name"   read-only Cypher
  rxrelate export-web                    write web/data/graph.json from the store for the browser build
  rxrelate mcp                           serve the tools over MCP (stdio) for Claude / any agent
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import textwrap

from .engine import DEFAULT_STORE, RxRelate, score

C = {"critical": "\033[1;97;41m", "major": "\033[1;91m", "moderate": "\033[1;93m", "minor": "\033[2m",
     "b": "\033[1m", "dim": "\033[2m", "x": "\033[0m", "g": "\033[92m", "c": "\033[96m"}
if not sys.stdout.isatty() or os.environ.get("NO_COLOR"):
    C = {k: "" for k in C}


def wrap(s: str, indent: int = 6) -> str:
    return textwrap.fill(s or "", width=min(110, shutil.get_terminal_size((100, 20)).columns), initial_indent=" " * indent, subsequent_indent=" " * indent)


def print_findings(findings: list[dict], title: str):
    print(f"\n{C['b']}{title}{C['x']}  —  {len(findings)} findings, risk score {C['b']}{score(findings)}{C['x']}\n")
    for f in findings:
        sev = f["severity"].upper()
        print(f"  {C[f['severity']]} {sev:8} {C['x']} {C['dim']}{f['lens_name']:<28}{C['x']} {C['b']}{f['title']}{C['x']}")
        print(wrap(f["detail"]))
        print(wrap("→ " + f["advice"]))
        path = "  ".join(f"({e['s']})-[:{e['r']}]->({e['t']})" for e in f["edges"][:4])
        print(f"{C['c']}{wrap('graph: ' + path)}{C['x']}")
        print(f"{C['dim']}{wrap('source: ' + str(f.get('source') or ''))}{C['x']}\n")


def cmd_check(rx: RxRelate, a):
    if a.patient:
        print_findings(rx.analyze(a.patient), f"Patient {a.patient}")
        return
    names = [n.strip() for n in a.medicines.split(",") if n.strip()]
    products, conditions = [], []
    for n in names:
        hits = rx.resolve(n, 1)
        if not hits:
            print(f"  ? could not resolve '{n}'")
            continue
        print(f"  {C['g']}ok{C['x']} {n!r:28} → {hits[0]['name']}  [{', '.join(hits[0]['ingredients'])}]")
        products.append(hits[0]["id"])
    for n in [x.strip() for x in (a.has or "").split(",") if x.strip()]:
        hits = rx.find_condition(n)
        if hits:
            print(f"  {C['g']}ok{C['x']} condition {n!r:18} → {hits[0]['name']}")
            conditions.append(hits[0]["id"])
    with rx.what_if():  # nothing is persisted unless --save
        rx.create_patient("pt_cli", "Command-line patient", products, conditions)
        findings = rx.analyze("pt_cli")
    if a.save:
        rx.create_patient(a.save, a.save, products, conditions)
        print(f"  saved as Patient {{id: '{a.save}'}}")
    print_findings(findings, "Ad-hoc regimen")


def cmd_symptom(rx: RxRelate, a):
    r = rx.symptom(a.patient, a.text)
    if not r["symptom"]:
        print("no matching symptom")
        return
    print(f"\n{C['b']}'{a.text}' → {r['symptom']['name']}{C['x']}\n")
    if not r["suspects"]:
        print("  none of this patient's medicines are linked to that symptom in the graph")
    for s in r["suspects"]:
        why = []
        if s["direct"]:
            why.append("known adverse effect (" + ", ".join(s["direct"]) + ")")
        for v in s["via"]:
            why.append(f"contributes to {v['effect']} (+{v['w']})")
        for m in s["amps"]:
            why.append(f"its level is raised by {m['name']} via {m['pwname']}")
        print(f"  {C['b']}{s['drug']:<22}{C['x']} likelihood {s['likelihood']:>2}   " + "; ".join(why))


def cmd_swap(rx: RxRelate, a):
    r = rx.alternatives(a.patient, a.drug)
    print(f"\n{C['b']}What if we replace {a.drug}?{C['x']} (each option evaluated inside a rolled-back transaction)")
    print(f"  current regimen score {r['baseline']}   ·   simply stopping it: {r['stop_score']}\n")
    for o in r["options"]:
        col = C["g"] if o["delta"] < 0 else C["major"]
        print(f"  {o['name']:<22} score {o['score']:>3}  ({col}{o['delta']:+d}{C['x']})  resolves {len(o['resolved'])}, "
              f"new: {', '.join(o['new']) or 'none'}")


def main(argv=None):
    try:
        _main(argv)
    except BrokenPipeError:  # e.g. `rxrelate patients | head`
        sys.stderr.close()


def _main(argv=None):
    ap = argparse.ArgumentParser(prog="rxrelate", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default=str(DEFAULT_STORE))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build")
    sub.add_parser("patients")
    p = sub.add_parser("check"); p.add_argument("medicines", nargs="?"); p.add_argument("--patient")
    p.add_argument("--has", help="comma-separated diagnoses"); p.add_argument("--save", help="persist as this patient id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("symptom"); p.add_argument("patient"); p.add_argument("text")
    p = sub.add_parser("swap"); p.add_argument("patient"); p.add_argument("drug")
    sub.add_parser("lenses")
    p = sub.add_parser("cypher"); p.add_argument("query"); p.add_argument("--params", default="{}")
    sub.add_parser("export-web")
    sub.add_parser("mcp")
    a = ap.parse_args(argv)

    if a.cmd == "build":
        from .build import build
        build(a.store if a.store != str(DEFAULT_STORE) else DEFAULT_STORE)
        return
    if a.cmd == "export-web":
        from .export import export
        export(a.store)
        return
    if a.cmd == "mcp":
        from .mcp_server import serve
        serve(a.store)
        return

    with RxRelate(a.store) as rx:
        if a.cmd == "patients":
            for p in rx.patients():
                print(f"{C['b']}{p['id']:<12}{C['x']} {p['name']:<14} {', '.join(p['products'])}")
                print(wrap(p["story"], 13))
        elif a.cmd == "check":
            if getattr(a, "json", False) and a.patient:
                print(json.dumps(rx.analyze(a.patient), indent=2, ensure_ascii=False))
            else:
                cmd_check(rx, a)
        elif a.cmd == "symptom":
            cmd_symptom(rx, a)
        elif a.cmd == "swap":
            cmd_swap(rx, a)
        elif a.cmd == "lenses":
            for l in rx.lenses:
                print(f"\n{C['b']}// {l['name']} ({l['id']}){C['x']}\n{C['dim']}// {l['description']}{C['x']}\n{l['cypher']}")
        elif a.cmd == "cypher":
            rows = rx.read_only_query(a.query, json.loads(a.params))
            print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
