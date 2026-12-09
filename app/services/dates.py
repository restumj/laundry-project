import calendar
from datetime import date

def add_months(day: date, months: int) -> date:
    """Tambah bulan; jika tanggalnya tidak ada (31 Mei + 1 bulan), pakai hari terakhir bulan itu."""
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))