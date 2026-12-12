// id: duplicates
// name: Hidden duplicates
// order: 4
// description: Product -[CONTAINS]-> Drug and Drug -[IN_CLASS]-> class hierarchies reveal the same ingredient hidden in two brands (paracetamol in a "night" tablet plus plain paracetamol) and two drugs of one class from different prescribers.
MATCH (:Patient {id: $patient})-[:TAKES]->(p:Product)-[:CONTAINS]->(d:Drug)
WITH d, collect(DISTINCT p) AS prods
WHERE size(prods) >= 2
RETURN 'duplicates' AS lens,
  CASE WHEN d.id = 'paracetamol' OR d.narrow_ti THEN 'major' ELSE 'moderate' END AS severity,
  d.name + ' is in ' + toString(size(prods)) + ' products' AS title,
  'The same ingredient is in: ' + reduce(t = '', p IN prods | t + CASE WHEN t = '' THEN '' ELSE ', ' END + p.name) + '. Doses add up without anyone noticing.' +
    CASE WHEN d.id = 'paracetamol' THEN ' Paracetamol above 4 g/day (lower in frail or low-weight older adults and in liver disease) causes liver failure.' ELSE '' END AS detail,
  'Keep one product; check the total daily dose of ' + d.name + '.' AS advice,
  [d.id] AS drugs,
  [p IN prods | {s: p.id, r: 'CONTAINS', t: d.id}] AS edges,
  'Product composition' AS source
UNION ALL
MATCH (:Patient {id: $patient})-[:TAKES]->(:Product)-[:CONTAINS]->(d:Drug)-[:IN_CLASS]->(:DrugClass)-[:SUBCLASS_OF*0..2]->(dc:DrugClass {duplicate_alert: true})
WITH dc, collect(DISTINCT d) AS ds
WHERE size(ds) >= 2
RETURN 'duplicates' AS lens,
  CASE WHEN dc.id IN ['cls_anticoagulant', 'cls_nsaid', 'cls_opioid', 'cls_benzo'] THEN 'major' ELSE 'moderate' END AS severity,
  'Two ' + dc.name + 's at once' AS title,
  reduce(t = '', d IN ds | t + CASE WHEN t = '' THEN '' ELSE ' and ' END + d.name) + ' belong to the same class (' + dc.name + '). Therapeutic duplication usually means two prescribers each started one.' AS detail,
  'Confirm which one is intended and stop the other.' AS advice,
  [d IN ds | d.id] AS drugs,
  [d IN ds | {s: d.id, r: 'MEMBER_OF', t: dc.id}] AS edges,
  'Class hierarchy' AS source
