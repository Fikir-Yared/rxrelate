// id: syndromes
// name: Multi-drug syndromes
// order: 3
// description: Matches Pattern nodes whose REQUIRES slots are each filled by a drug in the regimen through IN_CLASS/SUBCLASS_OF hierarchies (e.g. ACE inhibitor/ARB + diuretic + NSAID = "triple whammy" kidney injury). The rules are data in the graph, not code.
MATCH (:Patient {id: $patient})-[:TAKES]->(:Product)-[:CONTAINS]->(d:Drug)
WITH collect(DISTINCT d) AS regimen
MATCH (pat:Pattern)-[req:REQUIRES]->(cls:DrugClass)
OPTIONAL MATCH (m:Drug)-[:IN_CLASS]->(:DrugClass)-[:SUBCLASS_OF*0..3]->(cls)
  WHERE m IN regimen
WITH pat, req.slot AS slot, collect(DISTINCT {d: m.id, name: m.name, c: cls.id}) AS hits0
WITH pat, slot, [h IN hits0 WHERE h.d IS NOT NULL] AS hits
WITH pat, collect({slot: slot, hits: hits}) AS slots
WHERE all(s IN slots WHERE size(s.hits) > 0)
WITH pat, slots, reduce(a = [], s IN slots | a + s.hits) AS allhits
RETURN 'syndromes' AS lens, pat.severity AS severity, pat.name AS title,
  pat.why + ' In this regimen: ' + reduce(t = '', h IN allhits | t + CASE WHEN t = '' THEN '' ELSE ' + ' END + h.name) + '.' AS detail,
  pat.advice AS advice,
  [h IN allhits | h.d] AS drugs,
  [h IN allhits | {s: h.d, r: 'MEMBER_OF', t: h.c}] + [h IN allhits | {s: pat.id, r: 'REQUIRES', t: h.c}] AS edges,
  pat.source AS source
