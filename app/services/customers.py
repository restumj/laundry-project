from datetime import date
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Customer, Order
from app.services.ids import next_number
from app.services.parsing import parse_name, parse_phone
from app.services.dates import add_months
from app.services.pricing import OrderCalculationError


def register_customer(db: Session, name: str, phone: str) -> Customer:
    today = date.today()
    name = parse_name(name)
    phone = parse_phone(phone)

    # cek udh apa atau blum
    existing = db.scalar(select(Customer).where(Customer.cust_phone == phone))
    if existing is not None:    
        raise OrderCalculationError(
            f"Nomor {phone} sudah terdaftar atas nama {existing.cust_name} (ID: {existing.cust_id})."
        )

    customer = Customer(
        cust_id=f"CU-{next_number(db, Customer.cust_id, 'CU')}",
        cust_name=name,
        cust_phone=phone,
        cust_point=0,
        cust_point_expired_date=add_months(today, 3),
    )
    db.add(customer)
    db.flush()
    return customer


def delete_customer_without_orders(db: Session, cust_id: str) -> None:
    """Hapus pelanggan yang salah daftar. Pelanggan yang sudah punya order tidak boleh dihapus
    (database juga menolak lewat FK ON DELETE RESTRICT, ini hanya agar pesannya jelas)."""
    customer = db.get(Customer, cust_id)
    if customer is None:
        raise OrderCalculationError("Pelanggan tidak ditemukan.")
    order_count = db.scalar(select(func.count()).select_from(Order).where(Order.cust_id == cust_id))
    if order_count:
        raise OrderCalculationError(
            f"{customer.cust_name} sudah punya {order_count} order, tidak bisa dihapus."
        )
    db.delete(customer)
    db.flush()