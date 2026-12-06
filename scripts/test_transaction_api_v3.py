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

    # WOLF_OS_V3_TRANSACTION_API_CERTIFICATION

    passed = 0

    def verify(name, condition):
        global passed

        if not condition:
            raise AssertionError(name)

        passed += 1
        print(f"PASS: {name}", flush=True)

    def request(method, url, headers=None, payload=None):
        kwargs = {"headers": headers or {}}

        if payload is not None:
            kwargs["json"] = payload

        response = client.open(
            url,
            method=method,
            **kwargs,
        )

        print(
            f"{method} {url}: HTTP {response.status_code}",
            flush=True,
        )


        # WOLF_V3_RESPONSE_DIAGNOSTICS
        if response.status_code >= 400:
            print(
                "RESPONSE DETAIL:",
                response.get_json(silent=True)
                or response.get_data(as_text=True),
                flush=True,
            )

        return response

    def totals(order_id):
        connection = connect_database(app)

        try:
            row = connection.execute(
                '''
                SELECT
                    COUNT(*) AS count,
                    COALESCE(SUM(amount_cents), 0) AS received
                FROM payment_transactions_v3
                WHERE order_id = ?
                ''',
                (order_id,),
            ).fetchone()

            plan = connection.execute(
                '''
                SELECT amount_paid_cents, balance_due_cents
                FROM order_payment_plans
                WHERE order_id = ?
                ''',
                (order_id,),
            ).fetchone()

            return (
                int(row["count"]),
                int(row["received"]),
                int(plan["amount_paid_cents"]),
                int(plan["balance_due_cents"]),
            )

        finally:
            connection.close()

    headers_a = {
        "Authorization": f"Bearer {TOKEN_A}"
    }

    headers_b = {
        "Authorization": f"Bearer {TOKEN_B}"
    }

    customer_url = (
        f"/api/customer-owner/payment-transactions/{LEGACY}"
    )

    owner_url = (
        f"/api/owner/payment-transactions/{LEGACY}"
    )

    print()
    print("=== OWNER AUTHENTICATION ===")

    login = client.post(
        "/api/owner/login",
        json={
            "password": os.environ["ADMIN_PASSWORD"]
        },
    )

    verify("Owner login", login.status_code == 200)

    login_data = login.get_json() or {}

    owner_token = (
        login_data.get("token")
        or login_data.get("access_token")
        or login_data.get("owner_token")
        or os.environ["OWNER_API_TOKEN"]
    )

    owner_headers = {
        "Authorization": f"Bearer {owner_token}"
    }

    response = request(
        "GET",
        owner_url,
        owner_headers,
    )

    verify(
        "Authenticated master owner access",
        response.status_code == 200,
    )

    response = request(
        "GET",
        customer_url,
        headers_a,
    )

    verify(
        "Authenticated customer owner access",
        response.status_code == 200,
    )

    verify(
        "Initial transaction history empty",
        response.get_json()["transactions"] == [],
    )

    initial = totals(LEGACY)

    verify(
        "Initial financial balance correct",
        initial == (0, 0, 0, 100000),
    )

    print()
    print("=== TENANT ISOLATION ===")

    response = request(
        "GET",
        customer_url,
        headers_b,
    )

    verify(
        "Cross-tenant history denied",
        response.status_code == 404,
    )

    response = request(
        "POST",
        customer_url,
        headers_b,
        {
            "transaction_id": "V3-CROSS-TENANT",
            "amount_cents": 10000,
        },
    )

    verify(
        "Cross-tenant payment denied",
        response.status_code == 404,
    )

    response = request(
        "POST",
        customer_url,
        headers_a,
        {
            "transaction_id": "V3-FORGED-TENANT",
            "amount_cents": 10000,
            "store_id": STORE_B,
        },
    )

    verify(
        "Forged store identity rejected",
        response.status_code == 400,
    )

    verify(
        "Tenant violations created no financial changes",
        totals(LEGACY) == initial,
    )

    print()
    print("=== INPUT VALIDATION ===")

    for label, amount in [
        ("Negative amount", -1),
        ("Zero amount", 0),
        ("Fractional amount", 10.5),
        ("Boolean amount", True),
        ("String amount", "100"),
    ]:

        response = request(
            "POST",
            customer_url,
            headers_a,
            {
                "transaction_id": "V3-INVALID",
                "amount_cents": amount,
            },
        )

        verify(
            label + " rejected",
            response.status_code == 400,
        )

    verify(
        "Invalid inputs created no payments",
        totals(LEGACY) == initial,
    )

    print()
    print("=== PAYMENT EXECUTION ===")

    payment = {
        "transaction_id": "V3-API-PAYMENT-001",
        "amount_cents": 25000,
        "payment_reference": "TEST-DEPOSIT",
    }

    response = request(
        "POST",
        customer_url,
        headers_a,
        payment,
    )

    if response.status_code != 201:
        print("PAYMENT RESPONSE:", response.get_json())

    verify(
        "First payment accepted",
        response.status_code == 201,
    )

    verify(
        "Ledger and payment plan synchronized",
        totals(LEGACY) == (1, 25000, 25000, 75000),
    )

    print()
    print("=== DUPLICATE PROTECTION ===")

    response = request(
        "POST",
        customer_url,
        headers_a,
        payment,
    )

    verify(
        "Duplicate payment recognized",
        response.status_code == 200
        and response.get_json().get("duplicate") is True,
    )

    verify(
        "Duplicate payment not recorded twice",
        totals(LEGACY) == (1, 25000, 25000, 75000),
    )

    conflict = dict(payment)
    conflict["amount_cents"] = 10000

    response = request(
        "POST",
        customer_url,
        headers_a,
        conflict,
    )

    verify(
        "Conflicting transaction ID rejected",
        response.status_code == 409,
    )

    response = request(
        "POST",
        owner_url,
        owner_headers,
        {
            "transaction_id": "V3-OVERPAYMENT",
            "amount_cents": 75001,
        },
    )

    verify(
        "Overpayment rejected",
        response.status_code == 409,
    )

    verify(
        "Rejected payments preserved balance",
        totals(LEGACY) == (1, 25000, 25000, 75000),
    )

    print()
    print("=== CONCURRENT API PAYMENTS ===")

    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(2)

    def concurrent_payment(tx):

        with app.test_client() as worker:

            barrier.wait(timeout=15)

            result = worker.post(
                customer_url,
                headers=headers_a,
                json={
                    "transaction_id": tx,
                    "amount_cents": 50000,
                },
            )

            return result.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:

        futures = [
            executor.submit(
                concurrent_payment,
                "V3-RACE-001",
            ),
            executor.submit(
                concurrent_payment,
                "V3-RACE-002",
            ),
        ]

        statuses = [
            future.result(timeout=60)
            for future in futures
        ]

    print("CONCURRENT RESULTS:", statuses)

    verify(
        "Only one concurrent payment accepted",
        sorted(statuses) == [201, 409],
    )

    verify(
        "Concurrent financial balance correct",
        totals(LEGACY) == (2, 75000, 75000, 25000),
    )

    print()
    print("=== LEGACY WRITE PROTECTION ===")

    response = request(
        "PUT",
        f"/api/customer-owner/payment-freedom/{LEGACY}",
        headers_a,
        {
            "payment_status": "paid",
            "amount_cents": 100000,
        },
    )

    verify(
        "Customer legacy overwrite blocked",
        response.status_code == 409,
    )

    response = request(
        "PUT",
        f"/api/owner/orders/{LEGACY}/payment-status",
        owner_headers,
        {
            "payment_status": "paid",
        },
    )

    verify(
        "Owner legacy overwrite blocked",
        response.status_code == 409,
    )

    verify(
        "Legacy attempts preserved financial balance",
        totals(LEGACY) == (2, 75000, 75000, 25000),
    )

    print()
    print("=== FINAL PAYMENT ===")

    response = request(
        "POST",
        owner_url,
        owner_headers,
        {
            "transaction_id": "V3-FINAL-PAYMENT",
            "amount_cents": 25000,
        },
    )

    verify(
        "Final payment accepted",
        response.status_code == 201,
    )

    verify(
        "Final balance zero",
        totals(LEGACY) == (3, 100000, 100000, 0),
    )

    response = request(
        "GET",
        customer_url,
        headers_a,
    )

    history = response.get_json() or {}

    verify(
        "Transaction history contains three payments",
        response.status_code == 200
        and len(history.get("transactions", [])) == 3,
    )

    verify(
        "Transaction history total correct",
        history.get("v3_received_cents") == 100000,
    )

    response = request(
        "POST",
        customer_url,
        headers_a,
        {
            "transaction_id": "V3-EXCESS-PAYMENT",
            "amount_cents": 1,
        },
    )

    verify(
        "Additional payment on settled order blocked",
        response.status_code == 409,
    )

    verify(
        "Final financial records unchanged",
        totals(LEGACY) == (3, 100000, 100000, 0),
    )

    assert passed == 33, f"Unexpected check count: {passed}"

    del client
    del app

print()
print("TEMPORARY TEST DATABASE REMOVED")
print("=" * 65)
print(f"WOLF OS V3 AUTHENTICATED API: {passed}/33 PASS")
print("=" * 65)
