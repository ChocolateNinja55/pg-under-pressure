-- Listings within about 200 m (geographic self join)
-- pl: Ogłoszenia w promieniu ok. 200 m (geograficzny self join)
SELECT a.city, round(count(*)::numeric / count(DISTINCT a.id), 1) AS "avg neighbours"
FROM listings a
JOIN listings b
  ON a.city = b.city AND a.snapshot_month = b.snapshot_month AND a.offer_type = b.offer_type AND a.id <> b.id
 AND abs(a.latitude - b.latitude) < 0.002 AND abs(a.longitude - b.longitude) < 0.003
WHERE a.offer_type = 'sale' AND a.snapshot_month = (SELECT max(snapshot_month) FROM listings)
GROUP BY 1
ORDER BY 2 DESC;
