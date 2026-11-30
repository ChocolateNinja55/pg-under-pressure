-- Price per m² by distance to the centre
-- pl: Cena za m² wg odległości od centrum
SELECT floor(centre_distance)::int || '-' || floor(centre_distance)::int + 1 || ' km' AS distance,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE offer_type = 'sale') AS "sale PLN/m²",
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE offer_type = 'rent') * 100 AS "rent PLN/m² x100"
FROM listings
WHERE centre_distance < 12
GROUP BY floor(centre_distance)
ORDER BY floor(centre_distance);
