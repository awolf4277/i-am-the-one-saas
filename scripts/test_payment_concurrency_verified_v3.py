import os
import sys
import tempfile

from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

passed = 0

def check(name, condition):
    global passed
    if not condition:
        raise AssertionError(name)
    passed += 1
    print(f"PASS: {name}")

def insert_fixture(db, table, values):
    columns = db.execute(
        f"PRAGMA table_info({table})"
    ).fetchall()

    if not columns:
        raise RuntimeError(f"Missing table: {table}")

    record = dict(values)

    for col in columns:
        name = col["name"]

        if name in record:
            continue

        if col["pk"]:
            continue

        if not col["notnull"]:
            continue

        if col["dflt_value"] is not None:
            continue

        kind = str(col["type"] or "").upper()

        if name.endswith("_at"):
            record[name] = datetime.now(
                timezone.utc
            ).isoformat()
        elif "INT" in kind or "REAL" in kind:
            record[name] = 0
        elif "BLOB" in kind:
            record[name] = b""
        else:
            record[name] = f"v3-test-{name}"

    names = list(record)
    quoted = ", ".join(f'"{n}"' for n in names)
    marks = ", ".join("?" for _ in names)

    db.execute(
        f"INSERT INTO {table} ({quoted}) VALUES ({marks})",
        tuple(record[n] for n in names),
    )

test_root = ROOT / "backups"
test_root.mkdir(exist_ok=True)

with tempfile.TemporaryDirectory(
    prefix="wolf-v3-concurrency-",
    dir=str(test_root),
) as temporary:

    os.environ["DATABASE_URL"] = ""
    os.environ["DB_PATH"] = str(
        Path(temporary) / "test.sqlite3"
    )
    os.environ["ADMIN_PASSWORD"] = "ISOLATED-V3-TEST"
    os.environ["OWNER_API_TOKEN"] = "ISOLATED-V3-TOKEN"

    from app import create_app
    from app.db_compat import connect_database
    from app.payment_ledger_db_v3 import create_ledger_schema
    from app.payment_freedom_bridge_v3 import record_payment_and_sync

    app = create_app()
    app.config["TESTING"] = True

    check(
        "Isolated SQLite database verified",
        app.config["DATABASE_ENGINE"] == "sqlite"
        and str(app.config["DB_PATH"]) == os.environ["DB_PATH"],
    )

    STORE = "wolf-race-store"
    ORDER = "WOLF-RACE-ORDER"
    TOTAL = 100000
    PAYMENT = 60000

    db = connect_database(app)

    try:
        create_ledger_schema(db)

        # V3 concurrency test database only.
        # Match the Payment Freedom production schema.
        db.execute("""
            CREATE TABLE IF NOT EXISTS payment_freedom_records (
                order_id TEXT PRIMARY KEY,
                payment_status TEXT NOT NULL DEFAULT 'unpaid',
                payment_method TEXT NOT NULL DEFAULT 'manual',
                provider TEXT NOT NULL DEFAULT 'owner_directed',
                payment_link TEXT NOT NULL DEFAULT '',
                payment_reference TEXT NOT NULL DEFAULT '',
                amount_cents INTEGER NOT NULL DEFAULT 0,
                note TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """)

        insert_fixture(db, "stores", {
            "id": STORE,
            "slug": STORE,
            "name": "WOLF Concurrency Test",
            "brand": "WOLF OS",
            "system": "WOLF OS",
            "plan": "demo",
            "status": "active",
        })

        insert_fixture(db, "orders", {
            "id": ORDER,
            "store_id": STORE,
            "store_slug": STORE,
            "buyer_name": "Test Buyer",
            "buyer_email": "race@example.com",
            "total_cents": TOTAL,
            "currency": "USD",
            "payment_mode": "manual",
            "payment_status": "unpaid",
            "status": "new",
        })

        now = datetime.now(timezone.utc).isoformat()

        insert_fixture(db, "order_payment_plans", {
            "order_id": ORDER,
            "payment_plan": "full",
            "deposit_percent": 100,
            "amount_due_now_cents": TOTAL,
            "amount_paid_cents": 0,
            "balance_due_cents": TOTAL,
            "payment_terms": "",
            "created_at": now,
            "updated_at": now,
        })

        db.commit()

    finally:
        db.close()

    barrier = Barrier(2)

    def pay(transaction_id):
        connection = connect_database(app)

        try:
            barrier.wait(timeout=15)

            record_payment_and_sync(
                connection,
                transaction_id=transaction_id,
                store_id=STORE,
                order_id=ORDER,
                amount_cents=PAYMENT,
                payment_reference=transaction_id,
            )

            return ("ACCEPTED", transaction_id)

        except Exception as exc:
            return (
                "REJECTED",
                transaction_id,
                type(exc).__name__,
                str(exc),
            )

        finally:
            connection.close()

    print()
    print("=== SIMULTANEOUS $600 PAYMENTS ===")

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(pay, "RACE-TX-001"),
            executor.submit(pay, "RACE-TX-002"),
        ]

        results = [
            future.result(timeout=60)
            for future in futures
        ]

    for result in results:
        print("RESULT:", result)

    accepted = [
        r for r in results if r[0] == "ACCEPTED"
    ]

    rejected = [
        r for r in results if r[0] == "REJECTED"
    ]

    check(
        "Exactly one payment accepted",
        len(accepted) == 1,
    )

    check(
        "Second payment rejected",
        len(rejected) == 1,
    )

    check(
        "Rejection is not a database locking failure",
        len(rejected) == 1
        and rejected[0][2] != "OperationalError"
        and not any(
            term in rejected[0][3].lower()
            for term in (
                "database is locked",
                "timeout",
                "deadlock",
                "no such table",
                "cannot start a transaction",
            )
        ),
    )

    db = connect_database(app)

    try:
        ledger = db.execute(
            """
            SELECT COUNT(*) AS count,
                   COALESCE(SUM(amount_cents), 0) AS paid
            FROM payment_transactions_v3
            WHERE order_id = ?
            """,
            (ORDER,),
        ).fetchone()

        plan = db.execute(
            """
            SELECT amount_paid_cents, balance_due_cents
            FROM order_payment_plans
            WHERE order_id = ?
            """,
            (ORDER,),
        ).fetchone()

        order = db.execute(
            "SELECT payment_status FROM orders WHERE id = ?",
            (ORDER,),
        ).fetchone()

        freedom = db.execute(
            """
            SELECT payment_status, amount_cents
            FROM payment_freedom_records
            WHERE order_id = ?
            """,
            (ORDER,),
        ).fetchone()

        check(
            "Exactly one ledger entry saved",
            int(ledger["count"]) == 1,
        )

        check(
            "Total recorded payment is $600",
            int(ledger["paid"]) == PAYMENT,
        )

        check(
            "Payment plan shows $600 received",
            int(plan["amount_paid_cents"]) == PAYMENT,
        )

        check(
            "Remaining balance is $400",
            int(plan["balance_due_cents"]) == 40000,
        )

        check(
            "Payment Freedom synchronized",
            freedom is not None
            and int(freedom["amount_cents"]) == PAYMENT
            and freedom["payment_status"] == "partially_paid",
        )

        check(
            "Order remains partially paid",
            order["payment_status"] == "partially_paid",
        )

    finally:
        db.close()

    print()
    print("=" * 55)
    print(
        f"WOLF OS V3 SQLITE CONCURRENCY: {passed}/10 PASS"
    )
    print("=" * 55)

    assert passed == 10

print()
print("TEMPORARY TEST DATABASE REMOVED")
print("PRODUCTION DATABASE UNCHANGED")
