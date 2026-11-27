import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db_compat import DatabaseConnection
from app.payment_ledger_db_v3 import create_ledger_schema, insert_payment
from app.payment_protection_v3 import (
    has_v3_payments,
    require_legacy_payment_write_allowed,
    V3PaymentProtected,
)

raw = sqlite3.connect(":memory:")
raw.row_factory = sqlite3.Row

db = DatabaseConnection(raw, "sqlite")

passed = 0


def check(name, condition):
    global passed
    assert condition, name
    passed += 1
    print(f"PASS: {name}")


try:
    check(
        "Legacy order allowed before V3 schema",
        require_legacy_payment_write_allowed(
            db, "ORD-LEGACY"
        ) is True,
    )

    create_ledger_schema(db)
    db.commit()

    check(
        "Order without V3 payments allowed",
        not has_v3_payments(db, "ORD-100"),
    )

    insert_payment(
        db,
        "TX-PROTECT-001",
        "STORE-A",
        "ORD-100",
        150000,
    )
    db.commit()

    check(
        "V3 payment detected",
        has_v3_payments(db, "ORD-100"),
    )

    blocked = False

    try:
        require_legacy_payment_write_allowed(
            db, "ORD-100"
        )
    except V3PaymentProtected:
        blocked = True

    check(
        "Legacy overwrite blocked",
        blocked,
    )

    check(
        "Unrelated order remains available",
        require_legacy_payment_write_allowed(
            db, "ORD-200"
        ) is True,
    )

    insert_payment(
        db,
        "TX-PROTECT-002",
        "STORE-B",
        "ORD-300",
        25000,
    )
    db.commit()

    check(
        "Additional tenant transaction detected",
        has_v3_payments(db, "ORD-300"),
    )

    print()
    print("=" * 50)
    print(f"WOLF OS V3 PROTECTION TESTS: {passed}/6 PASS")
    print("=" * 50)

    assert passed == 6

finally:
    db.close()
