-- =====================================================================
-- QUERY ANALITIS & DML - Tahap 5 (Implementasi SQL)
-- Jalankan setelah sql/laundry_database.sql dan sql/data_uji_tambahan.sql
--   mysql -u root -p laundry_db < sql/queries_analitik.sql
--
-- Peta syarat Tahap 5 -> query:
--   SELECT/WHERE/ORDER BY ... Q1-Q8     DISTINCT ......... Q8
--   COUNT/SUM/AVG/MIN/MAX ... Q1, Q2, Q3, Q6, Q7
--   GROUP BY + HAVING ....... Q1-Q3, Q5-Q7 (HAVING: Q5)
--   INNER JOIN .............. Q2, Q3, Q5, Q6, Q7, Q8      OUTER JOIN (LEFT) ... Q4, Q5
--   INSERT .................. data_uji_tambahan.sql       UPDATE/DELETE ...... bagian DML
-- =====================================================================
USE laundry_db;

-- ---------------------------------------------------------------------
-- Q1. Berapa pemasukan (uang yang benar-benar diterima) per bulan?
--     Kegunaan: pemilik melihat tren pendapatan. Dihitung dari PAYMENT, bukan total order,
--     karena order yang belum lunas belum menjadi uang masuk.
-- ---------------------------------------------------------------------
SELECT DATE_FORMAT(payment_date, '%Y-%m') AS bulan,
       COUNT(*)                           AS jumlah_pembayaran,
       SUM(amount_received)               AS total_pemasukan
FROM payment
GROUP BY DATE_FORMAT(payment_date, '%Y-%m')
ORDER BY bulan;

-- ---------------------------------------------------------------------
-- Q2. 5 layanan yang paling banyak dipesan (berdasarkan total kilogram)
--     Kegunaan: menentukan layanan yang perlu dipromosikan / dijaga stoknya (deterjen, dll).
-- ---------------------------------------------------------------------
SELECT s.service_name,
       s.variant,
       SUM(d.qty)       AS total_kg,
       SUM(d.sub_price) AS total_pendapatan
FROM order_detail d
INNER JOIN service s ON s.service_id = d.service_id
GROUP BY s.service_id, s.service_name, s.variant
ORDER BY total_kg DESC, total_pendapatan DESC
LIMIT 5;

-- ---------------------------------------------------------------------
-- Q3. Pelanggan setia: 10 pelanggan dengan belanja terbesar dalam 90 hari terakhir
--     Kegunaan: menentukan pelanggan yang layak diberi promo khusus.
--     Dibatasi 90 hari (sama dengan siklus poin) agar angkanya tidak menumpuk selamanya dan
--     pelanggan baru tetap bisa masuk daftar. Syarat tanggal memanfaatkan idx_orders_date.
-- ---------------------------------------------------------------------
SELECT c.cust_id,
       c.cust_name,
       COUNT(o.order_id)  AS jumlah_order,
       SUM(o.total_price) AS total_belanja
FROM customer c
INNER JOIN orders o ON o.cust_id = c.cust_id
WHERE o.order_date >= CURDATE() - INTERVAL 90 DAY
GROUP BY c.cust_id, c.cust_name
ORDER BY total_belanja DESC, c.cust_id
LIMIT 10;

-- ---------------------------------------------------------------------
-- Q4. Pelanggan terdaftar yang belum pernah membuat order
--     Kegunaan: target promosi untuk mengaktifkan pelanggan baru.
--     LEFT JOIN mempertahankan semua pelanggan; yang tidak punya order berisi NULL.
-- ---------------------------------------------------------------------
SELECT c.cust_id, c.cust_name, c.cust_phone
FROM customer c
LEFT JOIN orders o ON o.cust_id = c.cust_id
WHERE o.order_id IS NULL
ORDER BY c.cust_id
LIMIT 10;

-- ---------------------------------------------------------------------
-- Q5. Order yang masih PROCESS dan belum lunas, beserta sisa tagihan dan apakah terlambat
--     Kegunaan: daftar tagihan yang harus ditagih/diselesaikan kasir.
--     LEFT JOIN ke PAYMENT agar order yang belum punya pembayaran sama sekali tetap muncul.
-- ---------------------------------------------------------------------
SELECT o.order_id,
       c.cust_name,
       o.order_estimation_date,
       CASE WHEN o.order_estimation_date < CURDATE() THEN 'Ya' ELSE 'Tidak' END AS terlambat,
       o.total_price,
       COALESCE(SUM(p.amount_received), 0)                  AS sudah_dibayar,
       o.total_price - COALESCE(SUM(p.amount_received), 0)  AS sisa_tagihan
FROM orders o
INNER JOIN customer c      ON c.cust_id = o.cust_id
INNER JOIN order_status st ON st.order_status = o.order_status
LEFT JOIN  payment p       ON p.order_id = o.order_id
WHERE st.order_status_info = 'PROCESS'
GROUP BY o.order_id, c.cust_name, o.order_estimation_date, o.total_price
HAVING o.total_price - COALESCE(SUM(p.amount_received), 0) > 0
ORDER BY o.order_estimation_date, o.order_id
LIMIT 10;

-- ---------------------------------------------------------------------
-- Q6. Statistik nilai order yang ditangani tiap staff (jumlah, rata-rata, terkecil, terbesar)
--     Kegunaan: evaluasi beban kerja dan kontribusi staff.
-- ---------------------------------------------------------------------
SELECT st.staff_name,
       COUNT(*)           AS jumlah_order,
       AVG(o.total_price) AS rata_rata_order,
       MIN(o.total_price) AS order_terkecil,
       MAX(o.total_price) AS order_terbesar
FROM orders o
INNER JOIN staff st ON st.staff_id = o.staff_id
GROUP BY st.staff_id, st.staff_name
ORDER BY jumlah_order DESC;

-- ---------------------------------------------------------------------
-- Q7. Metode pembayaran yang paling sering dipakai
--     Kegunaan: memutuskan metode yang perlu disiapkan (mis. QRIS / uang kembalian).
-- ---------------------------------------------------------------------
SELECT pm.payment_method_info AS metode,
       COUNT(*)               AS jumlah_transaksi,
       SUM(p.amount_received) AS total_diterima
FROM payment p
INNER JOIN payment_method pm ON pm.payment_method = p.payment_method
GROUP BY pm.payment_method, pm.payment_method_info
ORDER BY jumlah_transaksi DESC, total_diterima DESC;

-- ---------------------------------------------------------------------
-- Q8. Nama layanan yang pernah dipesan (tanpa duplikat, varian digabung)
--     Kegunaan: melihat layanan mana yang benar-benar laku. DISTINCT membuang nama yang berulang.
-- ---------------------------------------------------------------------
SELECT DISTINCT s.service_name
FROM order_detail d
INNER JOIN service s ON s.service_id = d.service_id
ORDER BY s.service_name;

-- =====================================================================
-- DML: UPDATE dan DELETE
-- =====================================================================

-- UPDATE: harga Cuci Komplit naik. Transaksi lama TIDAK berubah karena unit_price disalin
-- saat order dibuat (aturan R7). Bandingkan kolom harga_sekarang dan harga_saat_transaksi.
UPDATE service SET price = 6500 WHERE service_id = 'SE-1';

SELECT d.order_id, s.service_name, s.price AS harga_sekarang, d.unit_price AS harga_saat_transaksi
FROM order_detail d
INNER JOIN service s ON s.service_id = d.service_id
WHERE d.service_id = 'SE-1'
ORDER BY d.order_id;

UPDATE service SET price = 6000 WHERE service_id = 'SE-1';   -- kembalikan ke harga awal

-- DELETE: hapus promo yang tidak aktif dan tidak pernah dipakai order mana pun (PROMOLAMA).
-- Subquery memastikan promo yang pernah dipakai tidak ikut terhapus.
DELETE FROM promo
WHERE is_active = FALSE
  AND promo_code NOT IN (SELECT promo_code FROM orders WHERE promo_code IS NOT NULL);

-- Demo aturan ON DELETE RESTRICT (hilangkan tanda -- untuk mencoba; hasilnya error 1451):
-- DELETE FROM service WHERE service_id = 'SE-1';