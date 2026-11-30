-- Biggest price drops of the same listing (lag window function)
-- pl: Największe spadki ceny tego samego ogłoszenia (funkcja okna lag)
SELECT city, to_char(snapshot_month, 'YYYY-MM') AS month, rooms, square_meters AS "m²",
  previous_price AS "previous price", price, round(100.0 * (price - previous_price) / previous_price, 1) AS "change %"
FROM (
  SELECT *, lag(price) OVER (PARTITION BY listing_id, offer_type ORDER BY snapshot_month) AS previous_price
  FROM listings
  WHERE offer_type = 'sale'
) t
WHERE previous_price IS NOT NULL
ORDER BY (price - previous_price)::float / previous_price
LIMIT 20;
