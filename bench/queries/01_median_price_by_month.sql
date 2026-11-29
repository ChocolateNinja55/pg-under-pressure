-- Median price per m² by month (percentile_cont)
-- pl: Mediana ceny za m² wg miesiąca (percentile_cont)
SELECT to_char(snapshot_month, 'YYYY-MM') AS month,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'warszawa') AS warszawa,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'krakow') AS krakow,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'gdansk') AS gdansk,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'wroclaw') AS wroclaw,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'poznan') AS poznan,
  percentile_cont(0.5) WITHIN GROUP (ORDER BY price / square_meters) FILTER (WHERE city = 'lodz') AS lodz
FROM listings
WHERE offer_type = 'sale'
GROUP BY 1
ORDER BY 1;
