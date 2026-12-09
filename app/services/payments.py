from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from app.models import Order, Payment, PaymentMethod
from app.services.ids import next_number
from app.services.pricing import OrderCalculationError, resolve_payment


def add_payment(
    db: Session,
    order: Order,
    method: int,
    amount: Decimal,
    pay_date: date,
    settle: bool = False,
) -> Payment:
    if db.get(PaymentMethod, method) is None:
        raise OrderCalculationError("Metode pembayaran tidak ditemukan.")
    amount, _change = resolve_payment(amount, order.balance_due, settle)

    payment = Payment(
        payment_id=f"PA-{next_number(db, Payment.payment_id, 'PA', Payment.order_id == order.order_id)}",
        order_id=order.order_id,
        payment_date=pay_date,
        payment_method=method,
        amount_received=amount,
    )
    order.payments.append(payment)
    db.flush()
    return payment