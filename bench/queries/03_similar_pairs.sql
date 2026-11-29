-- Similar listing pairs (self join)
-- pl: Pary podobnych ogłoszeń (self join)
SELECT a.city,
  count(*) AS "similar pairs",
  round(avg(abs(a.price - b.price))) AS "avg price gap"
FROM listings a
JOIN listings b
  ON a.city = b.city AND a.snapshot_month = b.snapshot_month AND a.offer_type = b.offer_type
 AND a.rooms = b.rooms AND a.id < b.id
 AND abs(a.square_meters - b.square_meters) < 1
WHERE a.offer_type = 'sale'
  AND a.snapshot_month = (SELECT max(snapshot_month) FROM listings)
GROUP BY 1
ORDER BY 2 DESC;
