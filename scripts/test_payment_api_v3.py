"""
WOLF OS V3 - Authenticated Payment API Regression

Uses:
- Flask's real test client
- Real application authentication checks
- A temporary SQLite database
- Synthetic stores, customer accounts and orders

Never connects to production PostgreSQL.
"""

import os
import sqlite3
import sys
import tempfile

from pathlib import Path
from datetime import datetime, timezone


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
    """
    Insert synthetic test data using the real table schema.
    """

    columns = db.execute(
        f"PRAGMA table_info({table})"
    ).fetchall()

    if not columns:
        raise RuntimeError(f"Missing table: {table}")

    schema = {
        row["name"]: dict(row)
        for row in columns
    }

    unknown = set(values) - set(schema)

    if unknown:
        raise RuntimeError(
            f"Unexpected {table} columns: {sorted(unknown)}"
        )

    record = dict(values)

    for name, column in schema.items():

        if name in record:
            continue

        if column["pk"]:
            continue

        if not column["notnull"]:
            continue

        if column["dflt_value"] is not None:
            continue

        kind = str(column["type"] or "").upper()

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

    placeholders = ", ".join("?" for _ in names)

    quoted = ", ".join(
        f'"{name}"' for name in names
    )

    sql = (
        f"INSERT INTO {table} ({quoted}) "
        f"VALUES ({placeholders})"
    )

    db.execute(
        sql,
        tuple(record[name] for name in names)
    )


def snapshot(db, order_id):

    order = db.execute(
        """
        SELECT payment_status
        FROM orders
        WHERE id = ?
        """,
        (order_id,),
    ).fetchone()

    plan = db.execute(
        """
        SELECT amount_paid_cents, balance_due_cents
        FROM order_payment_plans
        WHERE order_id = ?
        """,
        (order_id,),
    ).fetchone()

    freedom = db.execute(
        """
        SELECT payment_status, amount_cents
        FROM payment_freedom_records
        WHERE order_id = ?
        """,
        (order_id,),
    ).fetchone()

    ledger = db.execute(
        """
        SELECT COALESCE(SUM(amount_cents), 0) AS received
        FROM payment_transactions_v3
        WHERE order_id = ?
        """,
        (order_id,),
    ).fetchone()

    return (
        order["payment_status"],
        plan["amount_paid_cents"],
        plan["balance_due_cents"],
        freedom["payment_status"] if freedom else None,
        freedom["amount_cents"] if freedom else None,
        ledger["received"],
    )


with tempfile.TemporaryDirectory(
    prefix="wolf-v3-api-"
) as temporary:

    # Isolate all application database operations.
    os.environ["DATABASE_URL"] = ""

    os.environ["DB_PATH"] = str(
        Path(temporary) / "wolf_api_test.sqlite3"
    )

    # Test-only credentials; never read real passwords.
    os.environ["ADMIN_PASSWORD"] = (
        "V3-TEST-OWNER-ONLY-2026"
    )

    os.environ["OWNER_API_TOKEN"] = (
        "V3-TEST-OWNER-BEARER-TOKEN"
    )

    from app import create_app, customer_token_digest
    from app.db_compat import connect_database
    from app.payment_ledger_db_v3 import (
        create_ledger_schema,
        insert_payment,
    )

    app = create_app()
    app.config["TESTING"] = True

    expected_path = str(
        Path(temporary) / "wolf_api_test.sqlite3"
    )

    assert app.config["DATABASE_ENGINE"] == "sqlite"
    assert str(app.config["DB_PATH"]) == expected_path

    print("PASS: Temporary SQLite isolation verified")

    db = connect_database(app)

    STORE_A = "v3-api-store-a"
    STORE_B = "v3-api-store-b"

    LEGACY = "V3-API-LEGACY-A"
    PROTECTED = "V3-API-PROTECTED-A"

    TOKEN_A = "v3-api-customer-a-test-token"
    TOKEN_B = "v3-api-customer-b-test-token"

    try:

        create_ledger_schema(db)

        db.execute(
            """
            CREATE TABLE IF NOT EXISTS payment_freedom_records (
                order_id TEXT PRIMARY KEY,
                payment_status TEXT NOT NULL DEFAULT 'unpaid',
                payment_method TEXT NOT NULL DEFAULT 'manual',
                provider TEXT NOT NULL DEFAULT 'owner_directed',
                payment_link TEXT NOT NULL DEFAULT '',
                payment_reference TEXT NOT NULL DEFAULT '',
                amount_cents INTEGER NOT NULL DEFAULT 0,
                note TEXT NOT NULL DEFAULT '',
                updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Synthetic stores.
        for store_id, slug in [
            (STORE_A, "v3-api-store-a"),
            (STORE_B, "v3-api-store-b"),
        ]:

            insert_fixture(
                db,
                "stores",
                {
                    "id": store_id,
                    "slug": slug,
                    "name": slug,
                    "brand": "WOLF OS TEST",
                    "system": "WOLF OS",
                    "plan": "demo",
                    "status": "active",
                },
            )

        # Synthetic authenticated customer accounts.
        for account_id, store_id, email, token in [
            (
                "v3-api-account-a",
                STORE_A,
                "v3-a@example.com",
                TOKEN_A,
            ),
            (
                "v3-api-account-b",
                STORE_B,
                "v3-b@example.com",
                TOKEN_B,
            ),
        ]:

            insert_fixture(
                db,
                "customer_accounts",
                {
                    "id": account_id,
                    "store_id": store_id,
                    "email": email,
                    "display_name": "V3 Test Owner",
                    "active": 1,
                    "token_hash": customer_token_digest(token),
                },
            )

        # One normal legacy order and one V3-managed order.
        for order_id, status in [
            (LEGACY, "unpaid"),
            (PROTECTED, "partially_paid"),
        ]:

            insert_fixture(
                db,
                "orders",
                {
                    "id": order_id,
                    "store_id": STORE_A,
                    "store_slug": "v3-api-store-a",
                    "buyer_name": "V3 Test Buyer",
                    "buyer_email": "v3-buyer@example.com",
                    "total_cents": 100000,
                    "currency": "USD",
                    "payment_mode": "manual",
                    "payment_status": status,
                    "status": "new",
                },
            )

            paid = (
                15000
                if order_id == PROTECTED
                else 0
            )

            insert_fixture(
                db,
                "order_payment_plans",
                {
                    "order_id": order_id,
                    "payment_plan": "full",
                    "deposit_percent": 100,
                    "amount_due_now_cents": 100000,
                    "amount_paid_cents": paid,
                    "balance_due_cents": 100000 - paid,
                    "payment_terms": "",
                    "created_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "updated_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                },
            )

        # Seed one genuine V3 transaction in the test ledger.
        insert_payment(
            db,
            "V3-TEST-TX-001",
            STORE_A,
            PROTECTED,
            15000,
            "V3-TEST-REFERENCE",
        )

        insert_fixture(
            db,
            "payment_freedom_records",
            {
                "order_id": PROTECTED,
                "payment_status": "partially_paid",
                "amount_cents": 15000,
                "payment_reference": "V3-TEST-REFERENCE",
            },
        )

        db.commit()

    finally:
        db.close()

    client = app.test_client()

    owner_path = (
        f"/api/owner/orders/{PROTECTED}/payment-status"
    )

    customer_path = (
        f"/api/customer-owner/payment-freedom/{PROTECTED}"
    )

    legacy_customer_path = (
        f"/api/customer-owner/payment-freedom/{LEGACY}"
    )

    legacy_owner_path = (
        f"/api/owner/orders/{LEGACY}/payment-status"
    )

    customer_a = {
        "Authorization": f"Bearer {TOKEN_A}"
    }

    customer_b = {
        "Authorization": f"Bearer {TOKEN_B}"
    }

    print()
    print("=== AUTHENTICATED API REGRESSION ===")

    response = client.put(
        owner_path,
        json={"payment_status": "paid"},
    )

    check(
        "Unauthenticated master owner rejected",
        response.status_code == 401,
    )

    response = client.put(
        customer_path,
        json={"payment_status": "paid"},
    )

    check(
        "Unauthenticated customer owner rejected",
        response.status_code == 401,
    )

    response = client.post(
        "/api/owner/login",
        json={
            "password": "V3-TEST-OWNER-ONLY-2026"
        },
    )

    check(
        "Master owner test login",
        response.status_code == 200,
    )

    login_data = response.get_json() or {}

    owner_bearer = next(
        (
            value
            for key, value in login_data.items()
            if "token" in key.lower()
            and isinstance(value, str)
            and value
            and key.lower() != "token_type"
        ),
        None,
    )

    if not owner_bearer:
        raise AssertionError(
            "Owner login returned no bearer token. "
            f"Available fields: {list(login_data)}"
        )

    owner_headers = {
        "Authorization": f"Bearer {owner_bearer}"
    }

    response = client.put(
        legacy_owner_path,
        headers=owner_headers,
        json={"payment_status": "pending"},
    )

    check(
        "Master owner legacy update allowed",
        response.status_code == 200,
    )

    response = client.put(
        legacy_customer_path,
        headers=customer_a,
        json={
            "payment_status": "partially_paid",
            "amount_cents": 10000,
            "payment_reference": "API-TEST-PARTIAL",
        },
    )

    check(
        "Customer owner legacy update allowed",
        response.status_code == 200,
    )

    db = connect_database(app)

    try:
        plan = db.execute(
            """
            SELECT amount_paid_cents, balance_due_cents
            FROM order_payment_plans
            WHERE order_id = ?
            """,
            (LEGACY,),
        ).fetchone()

        check(
            "Legacy balances updated correctly",
            int(plan["amount_paid_cents"]) == 10000
            and int(plan["balance_due_cents"]) == 90000,
        )

        before = snapshot(db, PROTECTED)

    finally:
        db.close()

    response = client.put(
        customer_path,
        headers=customer_b,
        json={"payment_status": "paid"},
    )

    check(
        "Cross-tenant protected order returns 404",
        response.status_code == 404,
    )

    response = client.put(
        customer_path,
        headers=customer_a,
        json={
            "payment_status": "paid",
            "amount_cents": 100000,
        },
    )

    check(
        "Customer owner V3 overwrite blocked",
        response.status_code == 409,
    )

    response = client.put(
        owner_path,
        headers=owner_headers,
        json={"payment_status": "paid"},
    )

    check(
        "Master owner V3 overwrite blocked",
        response.status_code == 409,
    )

    db = connect_database(app)

    try:
        after = snapshot(db, PROTECTED)

        check(
            "Protected payment records unchanged",
            before == after,
        )

    finally:
        db.close()

    print()
    print("=" * 55)
    print(
        f"WOLF OS V3 AUTHENTICATED API TESTS: {passed}/10 PASS"
    )
    print("=" * 55)

    assert passed == 10

print()
print("TEMPORARY TEST DATABASE REMOVED")
print("NO PRODUCTION PAYMENT RECORDS MODIFIED")
