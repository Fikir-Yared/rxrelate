// id: additive
// name: Additive effects (3+ drugs)
// order: 2
// description: Sums each drug's contribution to a shared effect (QT, serotonin, bleeding, CNS depression, potassium, anticholinergic burden, falls...). If another drug raises a contributor's blood level via a pathway, its weight goes up by one. Pairwise checkers cannot add up three small risks into one big one.
MATCH (:Patient {id: $patient})-[:TAKES]->(:Product)-[:CONTAINS]->(d:Drug)
WITH collect(DISTINCT d) AS regimen
UNWIND regimen AS d
MATCH (d)-[c:CONTRIBUTES]->(e:Effect)
OPTIONAL MATCH (d)-[s:SUBSTRATE_OF]->(pw:Pathway)<-[i:INHIBITS]-(amp:Drug)
  WHERE amp IN regimen AND amp <> d AND s.route = 'clearance'
    AND i.strength IN ['strong', 'moderate'] AND s.level IN ['sensitive', 'moderate']
WITH e, d, c, collect(DISTINCT {id: amp.id, name: amp.name, pw: pw.id, pwname: pw.name}) AS amps0
WITH e, d, c, [a IN amps0 WHERE a.id IS NOT NULL] AS amps
WITH e, d, c.weight + CASE WHEN size(amps) > 0 THEN 1 ELSE 0 END AS w, amps, c.source AS src
WITH e, collect({id: d.id, name: d.name, w: w, amps: amps, src: src}) AS contrib, sum(w) AS load
WHERE size(contrib) >= e.min_drugs AND load >= e.moderate_at
RETURN 'additive' AS lens,
  CASE WHEN load >= e.critical_at THEN 'critical' WHEN load >= e.major_at THEN 'major' ELSE 'moderate' END AS severity,
  e.name + ' — combined load ' + toString(load) AS title,
  e.why + ' Contributors: ' + reduce(t = '', x IN contrib | t + CASE WHEN t = '' THEN '' ELSE ', ' END + x.name + ' +' + toString(x.w) +
     CASE WHEN size(x.amps) > 0 THEN ' (level raised by ' + reduce(u = '', a IN x.amps | u + CASE WHEN u = '' THEN '' ELSE '/' END + a.name + ' via ' + a.pwname) + ')' ELSE '' END) + '.' AS detail,
  e.advice AS advice,
  [x IN contrib | x.id] AS drugs,
  [x IN contrib | {s: x.id, r: 'CONTRIBUTES', t: e.id}] +
    reduce(acc = [], x IN contrib | acc + reduce(a2 = [], a IN x.amps | a2 + [{s: a.id, r: 'INHIBITS', t: a.pw}, {s: x.id, r: 'SUBSTRATE_OF', t: a.pw}])) AS edges,
  head([x IN contrib | x.src]) AS source
