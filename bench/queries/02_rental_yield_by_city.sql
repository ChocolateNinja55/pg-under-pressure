-- Rental yield by city (sale and rent medians)
-- pl: Rentowność najmu wg miasta (mediany sprzedaży i najmu)
WITH sale AS (
  SELECT city, rooms, percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS price
  FROM listings WHERE offer_type = 'sale' GROUP BY 1, 2
), rent AS (
  SELECT city, rooms, percentile_cont(0.5) WITHIN GROUP (ORDER BY price) AS price
  FROM listings WHERE offer_type = 'rent' GROUP BY 1, 2
)
SELECT sale.city, round(avg(12 * rent.price / sale.price * 100)::numeric, 2) AS "yield %"
FROM sale JOIN rent USING (city, rooms)
GROUP BY 1
ORDER BY 2 DESC;
