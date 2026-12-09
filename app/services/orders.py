"""Membuat order baru: validasi, hitung harga, lalu siapkan objek untuk disimpan.

Fungsi di sini TIDAK memanggil commit. Yang memutuskan commit atau rollback
adalah route, supaya semua perubahan menjadi satu transaksi.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Customer, Order, OrderDetail, Promo, Service, Staff
from app.services.estimation import estimate_date
from app.services.ids import next_number
from app.services.payments import add_payment
from app.services.pricing import (
    LineInput,
    OrderCalculationError,
    PromoRule,
    calculate_order,
    PriceBreakdown,
    line_subtotal
)

STATUS_PROCESS = 1          
STATUS_FINISHED = 2


@dataclass
class Quote:
    """Hasil hitung harga (belum disimpan)."""
    customer: Optional[Customer]
    services: dict
    promo: Optional[Promo]
    line_inputs: list
    price: PriceBreakdown
    balance: int


def quote_order(
    db: Session,
    *,
    cust_id: Optional[str],
    lines: list[tuple[str, Decimal, Optional[str]]],
    promo_code: Optional[str],
    pickup_fee: Decimal,
    delivery_fee: Decimal,
    points_used: int
) -> Quote:
    customer = db.get(Customer, cust_id) if cust_id else None
    if cust_id and customer is None:
        raise OrderCalculationError("Pilih pelanggan dari hasil pencarian.")
    if not lines:
        raise OrderCalculationError("Order harus memuat minimal satu layanan.")

    wanted = {service_id for service_id, _, _ in lines}
    services = {
        s.service_id: s
        for s in db.scalars(select(Service).where(Service.service_id.in_(wanted)))
    }
    for service_id in wanted:
        if service_id not in services:
            raise OrderCalculationError(f"Layanan {service_id} tidak ditemukan.")

    promo = None
    rule = None
    if promo_code:
        promo = db.get(Promo, promo_code)
        if promo is None:
            raise OrderCalculationError("Promo tidak ditemukan.")
        rule = PromoRule(
            promo_type=promo.type.promo_type_info,
            promo_value=promo.promo_value,
            min_transaction=promo.min_transaction,
            max_discount=promo.max_discount,
            is_active=promo.is_active,
        )

    balance = customer.cust_point
    line_inputs = [
        LineInput(qty=qty, unit_price=services[service_id].price)
        for service_id, qty, _ in lines
    ]
    price = calculate_order(
        line_inputs, pickup_fee, delivery_fee, rule, points_used, balance
    )
    if price.total_price > Decimal("9999999999"):
        raise OrderCalculationError("Total order terlalu besar. Periksa qty dan harga layanan.")
    return Quote(customer, services, promo, line_inputs, price, balance)


def create_order(
    db: Session,
    *,
    cust_id: str,
    staff_id: str,
    order_estimation_date: Optional[date],
    promo_code: Optional[str],
    pickup_fee: Decimal,
    delivery_fee: Decimal,
    points_used: int,
    consument_notes: Optional[str],
    lines: list[tuple[str, Decimal, Optional[str]]],
    initial_payment: Optional[tuple[int, Optional[Decimal]]] = None
) -> Order:
    today = date.today()

    if not cust_id:
        raise OrderCalculationError("Pilih pelanggan dari hasil pencarian.")
    if db.get(Staff, staff_id) is None:
        raise OrderCalculationError("Staff tidak ditemukan.")

    q = quote_order(
        db, cust_id=cust_id, lines=lines, promo_code=promo_code,
        pickup_fee=pickup_fee, delivery_fee=delivery_fee,
        points_used=points_used,
    )
    customer, services, promo, line_inputs, price = (
        q.customer, q.services, q.promo, q.line_inputs, q.price
    )

    # --- estimasi: kalau kosong, hitung dari layanan yang PALING LAMA
    if order_estimation_date is None:
        order_estimation_date = estimate_date(
            today, [services[sid].variant for sid, _, _ in lines]
        )
    if order_estimation_date < today:
        raise OrderCalculationError("Estimasi selesai tidak boleh sebelum tanggal order.")

    order_number = next_number(db, Order.order_id, "O")

    order = Order(
        order_id=f"O-{order_number}",
        order_date=today,
        order_estimation_date=order_estimation_date,
        order_status=STATUS_PROCESS,
        cust_id=cust_id,
        staff_id=staff_id,
        promo_code=promo.promo_code if promo else None,
        promo_discount_applied=price.promo_discount,
        consument_notes=consument_notes or None,
        pickup_fee=pickup_fee,
        delivery_fee=delivery_fee,
        points_used=price.points_used,
        points_earned=price.points_earned,
        total_price=price.total_price,
    )
    for i, ((service_id, qty, note), line) in enumerate(zip(lines, line_inputs)):
        order.details.append(
            OrderDetail(
                detail_id=f"D-{i + 1}",
                service_id=service_id,
                qty=qty,
                unit_price=line.unit_price,
                notes=note,
                sub_price=line_subtotal(line),
            )
        )

    # --- saldo poin pelanggan ikut diperbarui dalam transaksi yang sama.
    customer.cust_point = q.balance - price.points_used + price.points_earned

    db.add(order)
    db.flush()

    if initial_payment is not None:
        method, amount = initial_payment
        if amount is None:                      
            amount = order.total_price
        if amount > 0:                          
            add_payment(db, order, method, amount, today)
    return order


def finish_order(db: Session, order: Order) -> None:
    if order.order_status == STATUS_FINISHED:
        raise OrderCalculationError("Order ini sudah selesai.")
    if order.balance_due > 0:
        raise OrderCalculationError(
            "Order belum lunas (sisa Rp"
            + f"{int(order.balance_due):,}".replace(",", ".")
            + ")."
        )
    order.order_status = STATUS_FINISHED
    db.flush()