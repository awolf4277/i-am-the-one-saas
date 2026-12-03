"""
WOLF OS V3 - PostgreSQL Financial Certification
Restricted to the isolated localhost laboratory.
"""

import sys
import uuid
import getpass

from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

HOST = "127.0.0.1"
PORT = 55432
DATABASE = "wolf_v3_test"
USER = "wolf_lab_admin"

PASSWORD = getpass.getpass("PostgreSQL laboratory password: ")

SCHEMA = "wolf_cert_" + uuid.uuid4().hex[:12]

passed = 0

def check(name, condition):
    global passed

    if not condition:
        raise AssertionError(name)

    passed += 1
    print(f"PASS: {name}", flush=True)


def raw_connection():
    return psycopg.connect(
        host=HOST,
        port=PORT,
        dbname=DATABASE,
        user=USER,
        password=PASSWORD,
        connect_timeout=10,
        row_factory=dict_row,
    )


with raw_connection() as verification:
    identity = verification.execute("""
        SELECT
            current_database() AS db,
            host(inet_server_addr()) AS host,
            inet_server_port() AS port,
            current_setting('data_directory') AS directory,
            current_setting('listen_addresses') AS listeners,
            current_setting('data_checksums') AS checksums
    """).fetchone()

    check(
        "Isolated PostgreSQL laboratory",
        identity["db"] == DATABASE
        and identity["host"] == HOST
        and identity["port"] == PORT
        and identity["listeners"] == HOST
        and identity["checksums"] == "on"
        and identity["directory"].replace("\\", "/").lower().rstrip("/")
            == "x:/wolf-postgres-lab/data",
    )


from app.db_compat import DatabaseConnection

from app.payment_ledger_db_v3 import (
    create_ledger_schema,
)

from app.payment_freedom_bridge_v3 import (
    record_payment_and_sync,
)

from app.atomic_payment_service_v3 import (
    PaymentConflict,
    PaymentNotFound,
)

from app.payment_protection_v3 import (
    V3PaymentProtected,
    require_legacy_payment_write_allowed,
)


def connect():
    raw = raw_connection()

    try:
        raw.execute(f'SET search_path TO "{SCHEMA}"')
        raw.execute("SET statement_timeout = '20s'")
        raw.execute("SET lock_timeout = '15s'")
        raw.commit()

        return DatabaseConnection(raw, "postgresql")

    except Exception:
        raw.close()
        raise


STORE = "wolf-test-store"
OTHER_STORE = "wolf-other-store"
ORDER = "wolf-test-order"
TOTAL = 100000
PAYMENT = 60000


def pay(tx, amount, store=STORE):
    db = connect()

    try:
        return record_payment_and_sync(
            db,
            transaction_id=tx,
            store_id=store,
            order_id=ORDER,
            amount_cents=amount,
            payment_reference=tx,
        )
    finally:
        db.close()


def snapshot():
    db = connect()

    try:
        ledger = db.execute("""
            SELECT COUNT(*) AS count,
                   COALESCE(SUM(amount_cents), 0) AS paid
            FROM payment_transactions_v3
            WHERE store_id = ? AND order_id = ?
        """, (STORE, ORDER)).fetchone()

        plan = db.execute("""
            SELECT amount_paid_cents, balance_due_cents
            FROM order_payment_plans
            WHERE order_id = ?
        """, (ORDER,)).fetchone()

        order = db.execute("""
            SELECT payment_status
            FROM orders
            WHERE id = ?
        """, (ORDER,)).fetchone()

        freedom = db.execute("""
            SELECT amount_cents, payment_status
            FROM payment_freedom_records
            WHERE order_id = ?
        """, (ORDER,)).fetchone()

        return {
            "count": int(ledger["count"]),
            "paid": int(ledger["paid"]),
            "plan_paid": int(plan["amount_paid_cents"]),
            "balance": int(plan["balance_due_cents"]),
            "status": order["payment_status"],
            "freedom_paid": (
                int(freedom["amount_cents"])
                if freedom else 0
            ),
            "freedom_status": (
                freedom["payment_status"]
                if freedom else None
            ),
        }

    finally:
        db.close()


schema_created = False

try:
    with raw_connection() as admin:
        admin.execute(f'CREATE SCHEMA "{SCHEMA}"')

    schema_created = True

    print(f"ISOLATED TEST SCHEMA: {SCHEMA}")

    db = connect()

    try:
        db.execute("""
            CREATE TABLE orders (
                id TEXT PRIMARY KEY,
                store_id TEXT NOT NULL,
                total_cents BIGINT NOT NULL,
                payment_status TEXT NOT NULL
            )
        """)

        db.execute("""
            CREATE TABLE order_payment_plans (
                order_id TEXT PRIMARY KEY,
                amount_paid_cents BIGINT NOT NULL DEFAULT 0,
                balance_due_cents BIGINT NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        db.execute("""
            CREATE TABLE payment_freedom_records (
                order_id TEXT PRIMARY KEY,
                payment_status TEXT NOT NULL DEFAULT 'unpaid',
                amount_cents BIGINT NOT NULL DEFAULT 0,
                payment_reference TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        create_ledger_schema(db)

        db.execute("""
            INSERT INTO orders (
                id, store_id, total_cents, payment_status
            ) VALUES (?, ?, ?, ?)
        """, (ORDER, STORE, TOTAL, "unpaid"))

        db.execute("""
            INSERT INTO order_payment_plans (
                order_id, amount_paid_cents, balance_due_cents
            ) VALUES (?, ?, ?)
        """, (ORDER, 0, TOTAL))

        db.commit()

    finally:
        db.close()

    check("Financial fixture created", snapshot()["paid"] == 0)

    print("\n=== CONCURRENT OVERPAYMENT TEST ===")

    barrier = Barrier(2)

    def worker(tx):
        barrier.wait(timeout=15)

        try:
            pay(tx, PAYMENT)
            return ("ACCEPTED", tx)

        except PaymentConflict as exc:
            return ("REJECTED", tx, str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(worker, "TX-RACE-001"),
            pool.submit(worker, "TX-RACE-002"),
        ]

        results = [f.result(timeout=45) for f in futures]

    for result in results:
        print("RESULT:", result)

    accepted = [r for r in results if r[0] == "ACCEPTED"]
    rejected = [r for r in results if r[0] == "REJECTED"]

    check("Exactly one concurrent payment accepted", len(accepted) == 1)

    check(
        "Second payment rejected for overpayment",
        len(rejected) == 1
        and "exceeds remaining balance" in rejected[0][2].lower(),
    )

    state = snapshot()

    check("Exactly one ledger entry", state["count"] == 1)
    check("Recorded payment equals $600", state["paid"] == 60000)
    check("Remaining balance equals $400", state["balance"] == 40000)
    check("Payment plan synchronized", state["plan_paid"] == 60000)

    check(
        "Payment Freedom synchronized",
        state["freedom_paid"] == 60000
        and state["freedom_status"] == "partially_paid",
    )

    check("Order partially paid", state["status"] == "partially_paid")

    print("\n=== IDEMPOTENCY TEST ===")

    duplicate = pay(accepted[0][1], PAYMENT)

    check("Duplicate transaction recognized", duplicate["duplicate"])
    check("Duplicate produced no financial changes", snapshot() == state)

    try:
        pay(accepted[0][1], 100)
    except PaymentConflict:
        check("Conflicting transaction ID rejected", True)
    else:
        raise AssertionError("Conflicting transaction ID accepted")

    print("\n=== TENANT ISOLATION TEST ===")

    try:
        pay("TX-CROSS-TENANT", 100, OTHER_STORE)
    except PaymentNotFound:
        check("Cross-tenant payment rejected", True)
    else:
        raise AssertionError("Cross-tenant payment accepted")

    check("Cross-tenant attempt made no changes", snapshot() == state)

    print("\n=== LEGACY PAYMENT PROTECTION ===")

    db = connect()

    try:
        try:
            require_legacy_payment_write_allowed(db, ORDER)

        except V3PaymentProtected:
            check("Legacy payment overwrite blocked", True)

        else:
            raise AssertionError("Legacy overwrite permitted")

    finally:
        db.close()

    print("\n=== FORCED TRANSACTION ROLLBACK ===")

    db = connect()

    try:
        db.execute("""
            ALTER TABLE payment_freedom_records
            ADD CONSTRAINT force_rollback_test
            CHECK (amount_cents <= 60000)
        """)

        db.commit()

    finally:
        db.close()

    try:
        pay("TX-ROLLBACK", 10000)

    except psycopg.errors.CheckViolation:
        check("Database write failure correctly raised", True)

    else:
        raise AssertionError("Forced rollback did not fail")

    check(
        "Failed transaction left all financial records unchanged",
        snapshot() == state,
    )

    db = connect()

    try:
        db.execute("""
            ALTER TABLE payment_freedom_records
            DROP CONSTRAINT force_rollback_test
        """)

        db.commit()

    finally:
        db.close()

    print("\n=== FINAL BALANCE COLLECTION ===")

    result = pay("TX-FINAL", 40000)

    check("Final payment accepted", result["ok"])

    state = snapshot()

    check("Exactly $1000 collected", state["paid"] == TOTAL)
    check("Remaining balance zero", state["balance"] == 0)

    check(
        "All financial records fully synchronized",
        state["plan_paid"] == TOTAL
        and state["freedom_paid"] == TOTAL
        and state["status"] == "paid"
        and state["freedom_status"] == "paid",
    )

    try:
        pay("TX-OVERPAID", 1)

    except PaymentConflict:
        check("Additional payment on paid order rejected", True)

    else:
        raise AssertionError("Paid order accepted another payment")

    check("Final ledger unchanged", snapshot() == state)

finally:
    if schema_created:
        with raw_connection() as admin:
            admin.execute(f'DROP SCHEMA "{SCHEMA}" CASCADE')

        print("\nISOLATED TEST SCHEMA REMOVED")


assert passed == 24, f"Unexpected check count: {passed}"

print("\n" + "=" * 60)
print(f"WOLF OS V3 POSTGRESQL FINANCIAL CERTIFICATION: {passed}/24 PASS")
print("=" * 60)
