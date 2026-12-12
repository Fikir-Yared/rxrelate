// id: cascades
// name: Prescribing cascades
// order: 5
// description: Finds Drug A -[MAY_CAUSE]-> symptom -[IS_A*0..2]-> condition <-[TREATS]- Drug B, where both drugs are taken. B may be treating a side effect of A. Patient diagnoses (HAS) that justify B lower the alert; if B worsens one of the patient's diseases it is raised.
MATCH (pt:Patient {id: $patient})-[:TAKES]->(:Product)-[:CONTAINS]->(d:Drug)
WITH pt, collect(DISTINCT d) AS regimen
UNWIND regimen AS a
MATCH (a)-[mc:MAY_CAUSE {cascade: true}]->(s:Condition)-[:IS_A*0..2]->(t:Condition)<-[:TREATS]-(b:Drug)
WHERE b IN regimen AND b <> a AND NOT (a)-[:TREATS]->(t)
WITH pt, a, b, mc, s, collect(DISTINCT t) AS ts
WITH pt, a, b, mc, s, head(ts) AS t,
     [(pt)-[:HAS]->(j:Condition)-[:IS_A*0..2]->(k:Condition)<-[:TREATS]-(b) WHERE j <> s AND NOT k IN ts | j.name] +
     [(pt)-[:HAS]->(j:Condition)-[:IS_A*1..2]->(k:Condition) WHERE k IN ts AND j <> s | j.name] AS justified,
     [(pt)-[:HAS]->(j:Condition) WHERE j IN ts | j.name] AS aggravated,
     EXISTS { (b)-[:WORSENS]->(:Condition)<-[:HAS]-(pt) } AS harmful
WITH a, mc, s, t, collect(DISTINCT {id: b.id, name: b.name, justified: justified, aggravated: aggravated, harmful: harmful}) AS bs
WITH a, mc, s, t, bs,
     any(x IN bs WHERE x.harmful AND size(x.justified) = 0) AS harmful,
     all(x IN bs WHERE size(x.justified) > 0) AS justified,
     any(x IN bs WHERE size(x.aggravated) > 0) AS aggravated
WITH a, mc, s, t, bs, harmful, justified, aggravated,
     reduce(x = '', b IN bs | x + CASE WHEN x = '' THEN '' ELSE ' / ' END + b.name) AS bnames,
     reduce(x = [], n IN reduce(y = [], b IN bs | y + b.justified) | CASE WHEN n IN x THEN x ELSE x + n END) AS why
RETURN 'cascades' AS lens,
  CASE WHEN harmful THEN 'major'
       WHEN coalesce(mc.expected, false) THEN 'minor'
       WHEN aggravated THEN 'moderate'
       WHEN justified THEN 'minor'
       ELSE 'moderate' END AS severity,
  a.name + ' → ' + s.name + ' → ' + bnames AS title,
  CASE WHEN aggravated
       THEN a.name + ' can cause ' + toLower(s.name) + ', which may be making the patient’s ' + toLower(t.name) + ' worse — the very condition ' + bnames + ' is treating.'
       ELSE bnames + ' may have been started to treat ' + toLower(s.name) + ' caused by ' + a.name + ' (a prescribing cascade).' END +
  CASE WHEN size(why) > 0 AND NOT aggravated THEN ' Possibly justified by: ' + reduce(x = '', n IN why | x + CASE WHEN x = '' THEN '' ELSE ', ' END + n) + '.' ELSE '' END +
  CASE WHEN harmful THEN ' ' + bnames + ' also worsens one of this patient’s diseases.' ELSE '' END AS detail,
  CASE WHEN coalesce(mc.expected, false) THEN 'Expected effect; prophylactic treatment is appropriate.'
       ELSE 'Before adding or continuing ' + bnames + ', ask whether ' + a.name + ' can be reduced, stopped or swapped.' END AS advice,
  [a.id] + [b IN bs | b.id] AS drugs,
  [{s: a.id, r: 'MAY_CAUSE', t: s.id}] + CASE WHEN s <> t THEN [{s: s.id, r: 'IS_A', t: t.id}] ELSE [] END + [b IN bs | {s: b.id, r: 'TREATS', t: t.id}] AS edges,
  mc.source AS source
