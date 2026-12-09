from datetime import date

from app.services.dates import add_months


def test_add_months_biasa_dan_akhir_bulan():
    assert add_months(date(2026, 11, 8), 3) == date(2027, 2, 8)
    assert add_months(date(2026, 11, 30), 3) == date(2027, 2, 28)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)