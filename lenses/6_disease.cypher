// id: disease
// name: Drug–disease conflicts
// order: 6
// description: Closes the loop Patient -[HAS]-> Condition <-[WORSENS]- Drug <-[CONTAINS]- Product <-[TAKES]- Patient, and the two-hop version through effects: Condition -[SENSITIVE_TO]-> Effect <-[CONTRIBUTES]- Drug (e.g. dementia + anticholinergic load).
MATCH (pt:Patient {id: $patient})-[:HAS]->(c:Condition)<-[w:WORSENS]-(d:Drug)<-[:CONTAINS]-(:Product)<-[:TAKES]-(pt)
WITH DISTINCT c, w, d
RETURN 'disease' AS lens, w.severity AS severity,
  d.name + ' in ' + c.name AS title, w.note + '.' AS detail,
  'Review whether ' + d.name + ' is needed; choose an alternative that is safe in ' + toLower(c.name) + '.' AS advice,
  [d.id] AS drugs, [{s: d.id, r: 'WORSENS', t: c.id}] AS edges, w.source AS source
UNION ALL
MATCH (pt:Patient {id: $patient})-[:HAS]->(c:Condition)-[:SENSITIVE_TO]->(e:Effect)<-[k:CONTRIBUTES]-(d:Drug)<-[:CONTAINS]-(:Product)<-[:TAKES]-(pt)
WHERE NOT (d)-[:WORSENS]->(c)
WITH DISTINCT c, e, d, k
WITH c, e, collect({id: d.id, name: d.name, w: k.weight}) AS ds, sum(k.weight) AS load
WHERE load >= 2
RETURN 'disease' AS lens,
  CASE WHEN load >= 5 THEN 'major' WHEN load >= 3 THEN 'moderate' ELSE 'minor' END AS severity,
  c.name + ' × ' + e.name AS title,
  'This patient has ' + toLower(c.name) + ', which is especially vulnerable to ' + toLower(e.name) + '. Contributors: ' +
    reduce(t = '', x IN ds | t + CASE WHEN t = '' THEN '' ELSE ', ' END + x.name + ' +' + toString(x.w)) + '.' AS detail,
  e.advice AS advice,
  [x IN ds | x.id] AS drugs,
  [x IN ds | {s: x.id, r: 'CONTRIBUTES', t: e.id}] + [{s: c.id, r: 'SENSITIVE_TO', t: e.id}] AS edges,
  'Beers 2023 / STOPP-START v3' AS source
