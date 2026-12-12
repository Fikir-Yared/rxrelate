// id: mechanism
// name: Hidden mechanisms
// order: 1
// description: Follows Drug -[INHIBITS|INDUCES]-> Pathway <-[SUBSTRATE_OF]- Drug paths through enzymes, transporters, renal and absorption pathways. Catches pairs no table lists, and explains WHY (exposure up = toxicity, prodrug not activated = treatment failure).
MATCH (:Patient {id: $patient})-[:TAKES]->(:Product)-[:CONTAINS]->(d:Drug)
WITH collect(DISTINCT d) AS regimen
UNWIND regimen AS victim
MATCH (victim)-[s:SUBSTRATE_OF]->(pw:Pathway)<-[m:INHIBITS|INDUCES]-(perp:Drug)
WHERE perp IN regimen AND perp <> victim
  AND NOT EXISTS { (:Patient {id: $patient})-[:TAKES]->(co:Product)-[:CONTAINS]->(victim), (co)-[:CONTAINS]->(perp) }
WITH victim, perp, pw, s, m, type(m) AS action,
     (CASE m.strength WHEN 'strong' THEN 3 WHEN 'moderate' THEN 2 ELSE 1 END) *
     (CASE s.level WHEN 'sensitive' THEN 3 WHEN 'moderate' THEN 2 ELSE 1 END) AS score
WITH victim, perp, pw, s, m, action, score,
     CASE WHEN s.route = 'clearance' THEN (CASE action WHEN 'INHIBITS' THEN 'up' ELSE 'down' END)
          ELSE (CASE action WHEN 'INHIBITS' THEN 'down' ELSE 'up' END) END AS direction
WITH victim, perp, pw, s, m, action, score, direction,
     CASE WHEN direction = 'up' THEN 'toxicity' ELSE 'loss' END AS risk,
     CASE WHEN score >= 9 THEN 4 WHEN score >= 6 THEN 3 WHEN score >= 3 THEN 2 WHEN score >= 2 AND ((direction = 'up' AND victim.narrow_ti) OR (direction = 'down' AND victim.efficacy_critical)) THEN 1 ELSE 0 END AS tier
WITH victim, perp, pw, s, m, action, direction, risk,
     tier + CASE WHEN tier IN [1, 2] AND ((risk = 'toxicity' AND victim.narrow_ti) OR (risk = 'loss' AND victim.efficacy_critical)) THEN 1 ELSE 0 END AS tier
WHERE tier > 0
WITH victim, perp, risk, max(tier) AS tier,
     collect({pw: pw.id, pwname: pw.name, kind: pw.kind, action: action, strength: m.strength, level: s.level, route: s.route, src: s.source + ' / ' + m.source}) AS via
WITH victim, perp, risk, tier, via, head(via) AS v
RETURN 'mechanism' AS lens,
  ['', 'minor', 'moderate', 'major', 'critical'][tier] AS severity,
  perp.name + ' → ' + victim.name AS title,
  reduce(t = '', x IN via | t + CASE WHEN t = '' THEN '' ELSE ' Also: ' END +
    CASE
      WHEN x.kind = 'absorption' THEN perp.name + ' blocks the ' + toLower(x.pwname) + ' of ' + victim.name + ' in the gut, so less ' + victim.name + ' reaches the blood.'
      WHEN x.route = 'activation' AND x.action = 'INHIBITS' THEN victim.name + ' is a prodrug activated by ' + x.pwname + '; ' + perp.name + ' is a ' + x.strength + ' ' + x.pwname + ' inhibitor, so little active drug is formed.'
      WHEN x.route = 'activation' THEN perp.name + ' induces ' + x.pwname + ' (' + x.strength + '), so ' + victim.name + ' is converted to its active form faster.'
      WHEN x.action = 'INHIBITS' THEN perp.name + ' is a ' + x.strength + ' inhibitor of ' + x.pwname + ', which clears ' + victim.name + ' (' + x.level + ' substrate), so ' + victim.name + ' levels rise.'
      ELSE perp.name + ' is a ' + x.strength + ' inducer of ' + x.pwname + ', which clears ' + victim.name + ' (' + x.level + ' substrate), so ' + victim.name + ' levels fall.'
    END) AS detail,
  CASE risk
    WHEN 'toxicity' THEN 'Risk of ' + victim.name + ' toxicity. Avoid the combination, or reduce the ' + victim.name + ' dose and monitor; or pick an alternative to ' + perp.name + ' that does not act on ' + v.pwname + '.'
    ELSE CASE WHEN v.kind = 'absorption' THEN 'Separate the doses (take ' + victim.name + ' 2 h before or 4-6 h after ' + perp.name + ').'
         ELSE 'Expect ' + victim.name + ' to work less well (treatment failure). Use an alternative to ' + perp.name + ' or to ' + victim.name + '.' END
  END AS advice,
  [victim.id, perp.id] AS drugs,
  reduce(e = [], x IN via | e + [{s: perp.id, r: x.action, t: x.pw}, {s: victim.id, r: 'SUBSTRATE_OF', t: x.pw}]) AS edges,
  reduce(t = '', x IN via | t + CASE WHEN t = '' THEN '' ELSE '; ' END + x.src) AS source
