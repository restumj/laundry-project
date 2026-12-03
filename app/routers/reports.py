from datetime import date, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.home import require_staff
from app.services import reports
from app.services.points import add_months
from app.templating import templates

router = APIRouter(prefix="/reports", tags=["reports"], dependencies=[Depends(require_staff)])

# (kode di URL, judul tab). Tiap tab = satu laporan; hanya laporan yang dibuka yang di-query.
TABS = [
    ("pemasukan", "Pemasukan"),
    ("layanan", "Layanan"),
    ("pelanggan", "Pelanggan setia"),
    ("belum-order", "Belum pernah order"),
    ("belum-lunas", "Belum lunas"),
    ("staff", "Staff"),
    ("kasir", "Metode bayar"),
]
TAB_CODES = {code for code, _ in TABS}

# pilihan filter periode: kode -> (label, jumlah bulan ke belakang; None = semua waktu)
SERVICE_PERIODS = {"bulan_ini": "Bulan ini", "3_bulan": "3 bulan terakhir"}
LOYAL_PERIODS = {"3_bulan": "3 bulan terakhir", "6_bulan": "6 bulan terakhir"}
CASH_PERIODS = {"hari": "Hari ini", "bulan": "Bulan ini"}


def _choice(value: str, allowed: dict, default: str) -> str:
    return value if value in allowed else default


def _parse_year(text: str):
    return int(text) if text.isdigit() and 2000 <= int(text) <= 2100 else None


def _parse_month(text: str, fallback: date) -> date:
    """'2026-11' -> 2026-11-01. Isi yang tidak valid memakai bulan berjalan."""
    try:
        year, month = text.split("-")
        return date(int(year), int(month), 1)
    except (ValueError, TypeError):
        return fallback


@router.get("")
def reports_page(
    request: Request,
    tab: str = "pemasukan",
    page: int = 1,
    tahun: str = "",
    periode: str = "",
    bulan: str = "",
    error: str = "",
    db: Session = Depends(get_db),
):
    """Halaman laporan bertab. Semua angka dihitung di MySQL (lihat services/reports.py)."""
    today = date.today()
    tab = tab if tab in TAB_CODES else "pemasukan"
    ctx = {"today": today, "error": error, "tab": tab, "tabs": TABS, "page_no": page}

    if tab == "pemasukan":
        year = _parse_year(tahun)
        ctx.update(
            year=year,
            years=reports.revenue_years(db),
            rows=reports.revenue_per_month(db, today, year),
        )
    elif tab == "layanan":
        periode = _choice(periode, SERVICE_PERIODS, "3_bulan")
        since = {"bulan_ini": today.replace(day=1), "3_bulan": add_months(today, -3)}[periode]
        ctx.update(periode=periode, periods=SERVICE_PERIODS, rows=reports.service_usage(db, since))
    elif tab == "pelanggan":
        periode = _choice(periode, LOYAL_PERIODS, "3_bulan")
        since = add_months(today, -3 if periode == "3_bulan" else -6)
        ctx.update(
            periode=periode,
            periods=LOYAL_PERIODS,
            data=reports.loyal_customers(db, since, page),
            page_size=reports.LOYAL_PAGE_SIZE,
            cap=reports.LOYAL_CAP,
        )
    elif tab == "belum-order":
        ctx.update(data=reports.customers_without_orders(db, page))
    elif tab == "belum-lunas":
        ctx.update(rows=reports.unpaid_orders(db))
    elif tab == "staff":
        month_first = _parse_month(bulan, today.replace(day=1))
        ctx.update(
            month_first=month_first,
            month_value=month_first.strftime("%Y-%m"),
            rows=reports.staff_stats(db, month_first),
        )
    else:  # kasir
        periode = _choice(periode, CASH_PERIODS, "hari")
        if periode == "hari":
            start, end = today, today + timedelta(days=1)
        else:
            start = today.replace(day=1)
            end = add_months(start, 1)
        ctx.update(periode=periode, periods=CASH_PERIODS, rows=reports.payment_method_usage(db, start, end))

    return templates.TemplateResponse(request, "reports.html", ctx)