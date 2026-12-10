# app/db/bulk.py
"""Veritabanından bağımsız toplu upsert (INSERT ... ON CONFLICT DO UPDATE)."""
from typing import Any

from sqlalchemy.orm import Session


def _dialect_insert(db: Session):
    name = db.get_bind().dialect.name
    if name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif name == "sqlite":  # testler SQLite ile çalışır
        from sqlalchemy.dialects.sqlite import insert
    else:
        raise NotImplementedError(f"Toplu upsert desteklenmiyor: {name}")
    return insert


def bulk_upsert(
    db: Session,
    model: Any,
    rows: list[dict[str, Any]],
    *,
    conflict_cols: list[str],
    update_cols: list[str],
    chunk_size: int = 1000,
) -> None:
    """
    rows içindeki kayıtları tek SQL ifadesiyle ekler; conflict_cols çakışırsa
    update_cols alanlarını günceller. Commit ÇAĞIRAN tarafındır.
    """
    if not rows:
        return
    insert = _dialect_insert(db)
    # PostgreSQL tek ifadede en fazla 65535 parametre alır -> parça parça gönder
    for i in range(0, len(rows), chunk_size):
        stmt = insert(model).values(rows[i : i + chunk_size])
        stmt = stmt.on_conflict_do_update(
            index_elements=conflict_cols,
            set_={col: getattr(stmt.excluded, col) for col in update_cols},
        )
        db.execute(stmt)
