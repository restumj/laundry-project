"""Query analitis untuk halaman Laporan (7 laporan, tiap laporan satu tab).

Semua penghitungan (SUM, AVG, COUNT, GROUP BY, HAVING, JOIN) dilakukan oleh MySQL,
bukan oleh Python: Python hanya menyusun query lewat SQLAlchemy lalu menampilkan hasilnya.
Versi SQL murninya ada di sql/queries_analitik.sql (nomor laporan sama).

Aturan tiap laporan:
  1. Pemasukan   : 12 bulan terakhir (default) atau satu tahun tertentu.
  2. Layanan     : SEMUA layanan (termasuk yang 0 order), filter periode. Gabungan "terlaris" + "pernah dipesan".
  3. Pelanggan   : top 20 belanja terbesar dalam 3/6 bulan terakhir, 10 per halaman.
  4. Belum order : pelanggan terbaru dulu, 20 per halaman.
  5. Belum lunas : semua, tanpa filter, order terlama di atas.
  6. Staff       : satu bulan (default bulan berjalan), semua staff.
  7. Metode bayar: hari ini (default) atau bulan berjalan, semua metode.
"""
from dataclasses import dataclass, field
from datetime import date
from math import ceil
from typing import Optional

from sqlalchemy import Integer, cast, distinct, func, select
from sqlalchemy.orm import Session

from app.models import (
    Customer,
    Order,
    OrderDetail,
    OrderStatus,
    Payment,
    PaymentMethod,
    Service,
    Staff,
)
from app.services.points import add_months

LOYAL_PAGE_SIZE = 10      # baris per halaman pada laporan pelanggan setia
LOYAL_CAP = 20            # hanya 20 pelanggan teratas yang masuk peringkat
NO_ORDER_PAGE_SIZE = 20   # baris per halaman pada laporan belum pernah order


@dataclass
class Page:
    """Satu halaman hasil. `total` = jumlah baris yang bisa dipaginasi, `all_total` = jumlah sebelum dibatasi."""
    rows: list
    total: int
    page: int
    pages: int
    offset: int
    all_total: int = field(default=0)


def _page_params(total: int, page: int, size: int) -> tuple[int, int, int]:
    """Kembalikan (halaman_valid, jumlah_halaman, offset). Halaman di luar jangkauan dirapikan."""
    pages = max(1, ceil(total / size))
    page = min(max(page, 1), pages)
    return page, pages, (page - 1) * size


def month_start(day: date, back: int = 0) -> date:
    """Tanggal 1 pada bulan `back` bulan sebelum bulan `day`."""
    return add_months(day.replace(day=1), -back)


# ---------------------------------------------------------------------------
# 1. Pemasukan per bulan
# ---------------------------------------------------------------------------
def revenue_years(db: Session) -> list[int]:
    """Daftar tahun yang punya pembayaran, untuk pilihan filter. SELECT DISTINCT."""
    year = func.year(Payment.payment_date).label("tahun")
    return list(db.scalars(select(year).distinct().order_by(year.desc())).all())


def revenue_per_month(db: Session, today: date, year: Optional[int] = None):
    """Pemasukan (uang yang benar-benar diterima) per bulan. SUM + COUNT + GROUP BY.
    year=None -> 12 bulan terakhir; year=2026 -> Januari-Desember 2026."""
    year_col = func.year(Payment.payment_date)
    month_col = func.month(Payment.payment_date)
    if year is None:
        start, end = month_start(today, 11), add_months(month_start(today), 1)
    else:
        start, end = date(year, 1, 1), date(year + 1, 1, 1)
    stmt = (
        select(
            year_col.label("tahun"),
            month_col.label("bulan"),
            func.count().label("jumlah_pembayaran"),
            func.sum(Payment.amount_received).label("total_pemasukan"),
        )
        .where(Payment.payment_date >= start, Payment.payment_date < end)   # rentang -> bisa pakai idx_payment_date
        .group_by(year_col, month_col)
        .order_by(year_col.desc(), month_col.desc())
    )
    return db.execute(stmt).all()


# ---------------------------------------------------------------------------
# 2. Layanan (gabungan "terlaris" dan "pernah dipesan")
# ---------------------------------------------------------------------------
def service_usage(db: Session, since: Optional[date]):
    """Semua layanan beserta pemakaiannya pada periode (since=None -> semua waktu).
    Layanan yang tidak dipesan tetap muncul dengan angka 0 (LEFT JOIN), supaya pemilik bisa
    melihat layanan yang sepi. Bagian dalam: INNER JOIN + COUNT(DISTINCT) + SUM + MAX + GROUP BY."""
    pakai_stmt = (
        select(
            OrderDetail.service_id.label("service_id"),
            func.count(distinct(OrderDetail.order_id)).label("jumlah_order"),
            func.sum(OrderDetail.qty).label("total_kg"),
            func.sum(OrderDetail.sub_price).label("pendapatan"),
        )
        .select_from(OrderDetail)
        .join(Order, Order.order_id == OrderDetail.order_id)
        .group_by(OrderDetail.service_id)
    )
    if since is not None:
        pakai_stmt = pakai_stmt.where(Order.order_date >= since)
    pakai = pakai_stmt.subquery("pemakaian")

    # "Terakhir dipesan" dihitung dari SEMUA waktu (bukan hanya periode), supaya layanan yang
    # sepi pada periode ini tetap kelihatan kapan terakhir laku.
    terakhir = (
        select(OrderDetail.service_id.label("service_id"), func.max(Order.order_date).label("tanggal"))
        .select_from(OrderDetail)
        .join(Order, Order.order_id == OrderDetail.order_id)
        .group_by(OrderDetail.service_id)
        .subquery("terakhir")
    )

    total_kg = func.coalesce(pakai.c.total_kg, 0)
    stmt = (
        select(
            Service.service_name,
            Service.variant,
            func.coalesce(pakai.c.jumlah_order, 0).label("jumlah_order"),
            total_kg.label("total_kg"),
            func.coalesce(pakai.c.pendapatan, 0).label("pendapatan"),
            terakhir.c.tanggal.label("terakhir_dipesan"),
        )
        .select_from(Service)
        .outerjoin(pakai, pakai.c.service_id == Service.service_id)
        .outerjoin(terakhir, terakhir.c.service_id == Service.service_id)
        .order_by(total_kg.desc(), Service.service_name, Service.variant)
    )
    return db.execute(stmt).all()


# ---------------------------------------------------------------------------
# 3. Pelanggan setia
# ---------------------------------------------------------------------------
def loyal_customers(db: Session, since: date, page: int = 1) -> Page:
    """Top LOYAL_CAP pelanggan dengan total belanja terbesar sejak `since`, dibagi per halaman.
    JOIN + SUM + COUNT + GROUP BY + ORDER BY + LIMIT/OFFSET. Diurutkan berdasarkan NILAI belanja (SUM),
    bukan frekuensi datang."""
    active = db.scalar(
        select(func.count(distinct(Order.cust_id))).where(Order.order_date >= since)
    ) or 0
    total = min(active, LOYAL_CAP)
    page, pages, offset = _page_params(total, page, LOYAL_PAGE_SIZE)

    spend = func.sum(Order.total_price)
    stmt = (
        select(
            Customer.cust_id,
            Customer.cust_name,
            func.count(Order.order_id).label("jumlah_order"),
            spend.label("total_belanja"),
        )
        .select_from(Customer)
        .join(Order, Order.cust_id == Customer.cust_id)
        .where(Order.order_date >= since)
        .group_by(Customer.cust_id, Customer.cust_name)
        .order_by(spend.desc(), Customer.cust_id)
    )
    limit = min(LOYAL_PAGE_SIZE, total - offset)   # jangan melewati batas peringkat LOYAL_CAP
    rows = db.execute(stmt.limit(limit).offset(offset)).all() if limit > 0 else []
    return Page(rows=rows, total=total, page=page, pages=pages, offset=offset, all_total=active)


# ---------------------------------------------------------------------------
# 4. Pelanggan yang belum pernah order
# ---------------------------------------------------------------------------
def customers_without_orders(db: Session, page: int = 1) -> Page:
    """Pelanggan tanpa order, yang terbaru terdaftar lebih dulu. LEFT (OUTER) JOIN + LIMIT/OFFSET.
    Tabel customer belum punya kolom tanggal daftar, jadi 'terbaru' dibaca dari nomor ID (CU-12 > CU-9)."""
    base = (
        select(Customer)
        .select_from(Customer)
        .outerjoin(Order, Order.cust_id == Customer.cust_id)
        .where(Order.order_id.is_(None))
    )
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    page, pages, offset = _page_params(total, page, NO_ORDER_PAGE_SIZE)
    id_number = cast(func.substr(Customer.cust_id, 4), Integer)   # "CU-12" -> 12
    rows = db.scalars(
        base.order_by(id_number.desc()).limit(NO_ORDER_PAGE_SIZE).offset(offset)
    ).all()
    return Page(rows=rows, total=total, page=page, pages=pages, offset=offset, all_total=total)


# ---------------------------------------------------------------------------
# 5. Order diproses yang belum lunas
# ---------------------------------------------------------------------------
def unpaid_orders(db: Session):
    """Semua order PROCESS yang masih ada sisa tagihan, tanpa batas dan tanpa filter tanggal
    (ini laporan piutang). Order terlama di atas. JOIN + LEFT JOIN + SUM + GROUP BY + HAVING."""
    paid = func.coalesce(func.sum(Payment.amount_received), 0)
    stmt = (
        select(
            Order.order_id,
            Customer.cust_name,
            Order.order_date,
            Order.order_estimation_date,
            Order.total_price,
            paid.label("sudah_dibayar"),
            (Order.total_price - paid).label("sisa_tagihan"),
        )
        .select_from(Order)
        .join(Customer, Customer.cust_id == Order.cust_id)
        .join(OrderStatus, OrderStatus.order_status == Order.order_status)
        .outerjoin(Payment, Payment.order_id == Order.order_id)   # order tanpa pembayaran tetap muncul
        .where(OrderStatus.order_status_info == "PROCESS")
        .group_by(
            Order.order_id,
            Customer.cust_name,
            Order.order_date,
            Order.order_estimation_date,
            Order.total_price,
        )
        .having(Order.total_price - paid > 0)
        .order_by(Order.order_date, Order.order_id)
    )
    return db.execute(stmt).all()


# ---------------------------------------------------------------------------
# 6. Nilai order per staff
# ---------------------------------------------------------------------------
def staff_stats(db: Session, month_first: date):
    """Kinerja semua staff pada satu bulan. Staff tanpa order tetap muncul (LEFT JOIN, angka 0).
    COUNT/SUM/AVG/MIN/MAX + GROUP BY."""
    kinerja = (
        select(
            Order.staff_id.label("staff_id"),
            func.count().label("jumlah_order"),
            func.sum(Order.total_price).label("total_nilai"),
            func.avg(Order.total_price).label("rata_rata"),
            func.min(Order.total_price).label("terkecil"),
            func.max(Order.total_price).label("terbesar"),
        )
        .where(Order.order_date >= month_first, Order.order_date < add_months(month_first, 1))
        .group_by(Order.staff_id)
        .subquery("kinerja")
    )
    n = func.coalesce(kinerja.c.jumlah_order, 0)
    stmt = (
        select(
            Staff.staff_name,
            n.label("jumlah_order"),
            kinerja.c.total_nilai,
            kinerja.c.rata_rata,
            kinerja.c.terkecil,
            kinerja.c.terbesar,
        )
        .select_from(Staff)
        .outerjoin(kinerja, kinerja.c.staff_id == Staff.staff_id)
        .order_by(n.desc(), Staff.staff_name)
    )
    return db.execute(stmt).all()


# ---------------------------------------------------------------------------
# 7. Metode pembayaran (tutup kasir)
# ---------------------------------------------------------------------------
def payment_method_usage(db: Session, start: date, end: date):
    """Uang masuk per metode pada rentang [start, end). Semua metode tampil, termasuk yang 0.
    COUNT + SUM + GROUP BY + LEFT JOIN."""
    rekap = (
        select(
            Payment.payment_method.label("payment_method"),
            func.count().label("jumlah_transaksi"),
            func.sum(Payment.amount_received).label("total_diterima"),
        )
        .where(Payment.payment_date >= start, Payment.payment_date < end)
        .group_by(Payment.payment_method)
        .subquery("rekap")
    )
    total = func.coalesce(rekap.c.total_diterima, 0)
    stmt = (
        select(
            PaymentMethod.payment_method_info.label("metode"),
            func.coalesce(rekap.c.jumlah_transaksi, 0).label("jumlah_transaksi"),
            total.label("total_diterima"),
        )
        .select_from(PaymentMethod)
        .outerjoin(rekap, rekap.c.payment_method == PaymentMethod.payment_method)
        .order_by(total.desc(), PaymentMethod.payment_method)
    )
    return db.execute(stmt).all()