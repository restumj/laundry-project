from sqlalchemy import Integer, cast, func, select
from sqlalchemy.orm import Session


def next_number(db: Session, column, prefix: str, where=None) -> int:
    start = len(prefix) + 2
    stmt = select(func.max(cast(func.substr(column, start), Integer)))
    if where is not None:
        stmt = stmt.where(where)
    last = db.scalar(stmt)
    return (last or 0) + 1