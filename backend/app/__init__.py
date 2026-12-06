# Copyright © 2026 Andrew Wolverton. All Rights Reserved.
from __future__ import annotations

import hashlib

from uuid import uuid4

import os
import secrets
from .db_compat import DatabaseConnection, connect_database, database_engine
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, request
from flask_cors import CORS




def _clean_owner_env_value(raw: object, fallback: str = "") -> str:
    value = str(raw or "").strip().strip('"').strip("'")

    if not value:
        return fallback

    value = value.replace("\r", "\n")
    parts = [part.strip() for part in value.split("\n") if part.strip()]

    # Handles bad Render paste:
    # OWNER_API_TOKEN
    # wolf-owner-local-token
    if len(parts) >= 2 and parts[0].upper().replace(" ", "_") in {"OWNER_API_TOKEN", "ADMIN_PASSWORD"}:
        value = parts[-1]

    # Handles bad Render paste:
    # OWNER_API_TOKEN=wolf-owner-local-token
    if "=" in value:
        left, right = value.split("=", 1)
        if left.strip().upper().replace(" ", "_") in {"OWNER_API_TOKEN", "ADMIN_PASSWORD"}:
            value = right.strip()

    return value.strip().strip('"').strip("'") or fallback


def insecure_local_auth_enabled() -> bool:
    return os.getenv(
        "WOLF_ALLOW_INSECURE_LOCAL_AUTH",
        "",
    ).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def owner_api_token() -> str:
    configured = _clean_owner_env_value(
        os.getenv("OWNER_API_TOKEN", ""),
        "",
    )

    if configured:
        return configured

    if insecure_local_auth_enabled():
        return "wolf-owner-local-token"

    return ""


OWNER = os.getenv("APP_OWNER", "Andrew Wolverton")
BRAND = os.getenv("APP_BRAND", "I AM THE ONE™")
SYSTEM = os.getenv("APP_SYSTEM", "WOLF OS™")
APP_NAME = os.getenv("APP_NAME", "I AM THE ONE™ SaaS v3 API")


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12].upper()}"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def money(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def cors_origins() -> str | list[str]:
    raw = os.getenv("CORS_ORIGINS", "*").strip()
    if not raw or raw == "*":
        return "*"
    return [x.strip() for x in raw.split(",") if x.strip()]


def db_path_for(app: Flask) -> str:
    raw = os.getenv("DB_PATH", "").strip()
    if raw:
        path = Path(raw)
    else:
        path = Path(app.root_path).parent / "data" / "i_am_the_one_saas.sqlite3"

    if not path.is_absolute():
        path = Path(app.root_path).parent / path

    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def connect(app: Flask) -> DatabaseConnection:
    return connect_database(app)


def table_columns(con: DatabaseConnection, table: str) -> set[str]:
    rows = con.execute(f"PRAGMA table_info({table})").fetchall()
    return {str(row["name"]) for row in rows}


def add_column(con: DatabaseConnection, table: str, name: str, ddl: str) -> None:
    cols = table_columns(con, table)
    if name not in cols:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")


def ensure_schema(app: Flask) -> None:
    con = connect(app)
    try:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS stores (
                id TEXT PRIMARY KEY,
                slug TEXT,
                name TEXT,
                brand TEXT,
                system TEXT,
                plan TEXT,
                status TEXT,
                created_at TEXT
            )
            """
        )


        # CUSTOMER_LAUNCH_MANAGER_TENANT_FOUNDATION_V1
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_accounts (
                id TEXT PRIMARY KEY,
                store_id TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL DEFAULT '',
                password_salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                token_hash TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

        con.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_customer_accounts_store_id
            ON customer_accounts (store_id)
            """
        )

        con.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_customer_accounts_token_hash
            ON customer_accounts (token_hash)
            """
        )

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY,
                store_id TEXT,
                sku TEXT,
                name TEXT,
                category TEXT,
                description TEXT,
                price_cents INTEGER,
                stock INTEGER,
                image_url TEXT,
                created_at TEXT,
                updated_at TEXT
            )
            """
        )

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                store_id TEXT,
                store_slug TEXT,
                buyer_name TEXT,
                buyer_email TEXT,
                buyer_phone TEXT,
                notes TEXT,
                subtotal_cents INTEGER,
                tax_cents INTEGER,
                shipping_cents INTEGER,
                discount_cents INTEGER,
                total_cents INTEGER,
                currency TEXT,
                payment_mode TEXT,
                payment_status TEXT,
                status TEXT,
                created_at TEXT
            )
            """
        )

        # PAYMENT_FREEDOM_CHECKOUT_PLANS_V2
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS order_payment_plans (
                order_id TEXT PRIMARY KEY,
                payment_plan TEXT NOT NULL DEFAULT 'full',
                deposit_percent INTEGER NOT NULL DEFAULT 100,
                amount_due_now_cents INTEGER NOT NULL DEFAULT 0,
                amount_paid_cents INTEGER NOT NULL DEFAULT 0,
                balance_due_cents INTEGER NOT NULL DEFAULT 0,
                payment_terms TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT,
                product_id TEXT,
                sku TEXT,
                name TEXT,
                qty INTEGER,
                unit_amount_cents INTEGER,
                line_total_cents INTEGER
            )
            """
        )

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS setup_requests (
                id TEXT PRIMARY KEY,
                name TEXT,
                business_name TEXT,
                email TEXT,
                phone TEXT,
                what_i_sell TEXT,
                budget_range TEXT,
                timeline TEXT,
                website TEXT,
                message TEXT,
                source TEXT,
                status TEXT,
                created_at TEXT
            )
            """
        )

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS pipeline_deals (
                lead_id TEXT PRIMARY KEY,
                stage TEXT NOT NULL DEFAULT 'New',
                deal_value INTEGER NOT NULL DEFAULT 0,
                next_action TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
            """
        )

        con.execute(
            """
            CREATE TABLE IF NOT EXISTS pipeline_activity (
                id TEXT PRIMARY KEY,
                lead_id TEXT NOT NULL,
                activity_type TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                summary TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        con.execute(
            """
            CREATE INDEX IF NOT EXISTS
            idx_pipeline_activity_lead_created
            ON pipeline_activity (
                lead_id,
                created_at DESC
            )
            """
        )

        for name, ddl in {
            "id": "TEXT",
            "slug": "TEXT",
            "name": "TEXT",
            "brand": "TEXT",
            "system": "TEXT",
            "plan": "TEXT DEFAULT 'demo'",
            "status": "TEXT DEFAULT 'active'",
            "created_at": "TEXT",
        }.items():
            add_column(con, "stores", name, ddl)

        for name, ddl in {
            "id": "TEXT",
            "store_id": "TEXT DEFAULT 'store_demo'",
            "store_slug": "TEXT DEFAULT 'demo'",
            "sku": "TEXT",
            "name": "TEXT",
            "category": "TEXT DEFAULT 'General'",
            "description": "TEXT DEFAULT ''",
            "price_cents": "INTEGER DEFAULT 0",
            "stock": "INTEGER DEFAULT 0",
            "image_url": "TEXT DEFAULT ''",
            "created_at": "TEXT",
            "updated_at": "TEXT",
        }.items():
            add_column(con, "products", name, ddl)

        for name, ddl in {
            "id": "TEXT",
            "store_id": "TEXT DEFAULT 'store_demo'",
            "store_slug": "TEXT DEFAULT 'demo'",
            "buyer_name": "TEXT DEFAULT ''",
            "buyer_email": "TEXT DEFAULT ''",
            "buyer_phone": "TEXT DEFAULT ''",
            "notes": "TEXT DEFAULT ''",
            "subtotal_cents": "INTEGER DEFAULT 0",
            "tax_cents": "INTEGER DEFAULT 0",
            "shipping_cents": "INTEGER DEFAULT 0",
            "discount_cents": "INTEGER DEFAULT 0",
            "total_cents": "INTEGER DEFAULT 0",
            "currency": "TEXT DEFAULT 'USD'",
            "payment_mode": "TEXT DEFAULT 'manual'",
            "payment_status": "TEXT DEFAULT 'unpaid'",
            "status": "TEXT DEFAULT 'created'",
            "created_at": "TEXT",
        }.items():
            add_column(con, "orders", name, ddl)

        for name, ddl in {
            "order_id": "TEXT",
            "product_id": "TEXT",
            "sku": "TEXT",
            "name": "TEXT",
            "qty": "INTEGER DEFAULT 1",
            "unit_amount_cents": "INTEGER DEFAULT 0",
            "line_total_cents": "INTEGER DEFAULT 0",
        }.items():
            add_column(con, "order_items", name, ddl)

        con.execute(
            """
            INSERT OR IGNORE INTO stores (id, slug, name, brand, system, plan, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("store_demo", "demo", f"{BRAND} Demo Store", BRAND, SYSTEM, "demo", "active", now_iso()),
        )

        con.execute(
            """
            UPDATE stores
            SET slug = COALESCE(NULLIF(slug, ''), 'demo'),
                name = COALESCE(NULLIF(name, ''), ?),
                brand = COALESCE(NULLIF(brand, ''), ?),
                system = COALESCE(NULLIF(system, ''), ?),
                plan = COALESCE(NULLIF(plan, ''), 'demo'),
                status = COALESCE(NULLIF(status, ''), 'active'),
                created_at = COALESCE(NULLIF(created_at, ''), ?)
            WHERE id = 'store_demo'
            """,
            (f"{BRAND} Demo Store", BRAND, SYSTEM, now_iso()),
        )

        seed_products = [
            (
                "wolf-001",
                "store_demo",
                "WOLF-001",
                "Wolf Signature Hoodie",
                "Apparel",
                "Premium black signature hoodie for I AM THE ONE™ buyers.",
                9900,
                12,
                "/products/wolf-signature-hoodie.svg",
            ),
            (
                "wolf-core",
                "store_demo",
                "WOLF-CORE",
                "WOLF OS™ Core",
                "Software",
                "Foundational operator system package for modern storefront control.",
                9900,
                25,
                "/products/wolf-core.svg",
            ),
            (
                "iato-launch",
                "store_demo",
                "IATO-LAUNCH",
                "I AM THE ONE™ Launch Kit",
                "Launch",
                "Starter package for branded storefront deployment.",
                29900,
                7,
                "/products/iato-launch-kit.svg",
            ),
            (
                "operator-license",
                "store_demo",
                "WOLF-OPERATOR",
                "Operator Console License",
                "Software",
                "Owner dashboard and storefront control package.",
                49900,
                5,
                "/products/operator-console.svg",
            ),
        ]

        for item in seed_products:
            existing = con.execute(
                "SELECT id FROM products WHERE sku = ? LIMIT 1",
                (item[2],),
            ).fetchone()
            if not existing:
                con.execute(
                    """
                    INSERT INTO products (
                        id, store_id, store_slug, sku, name, category, description,
                        price_cents, stock, image_url, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*item[:2], "demo", *item[2:], now_iso(), now_iso()),
                )


        # Sales-ready demo fullness seed.
        # This keeps Render production looking full even if the SQLite file resets on deploy/restart.
        sales_ready_products = [
            (
                "prod_starter_storefront",
                "store_demo",
                "WOLF-STARTER",
                "Starter Storefront",
                "SaaS Package",
                "Buyer-ready storefront with responsive design, products, cart, checkout, inventory controls, and deployment assistance. Full project pricing starts at $1,500.",
                150000,
                9,
                "https://placehold.co/900x700/111827/FFFFFF?text=Starter+Storefront",
            ),
            (
                "prod_pro_dashboard",
                "store_demo",
                "WOLF-PRO",
                "Pro Storefront + WOLF OS™ Dashboard",
                "SaaS Package",
                "Everything in Starter plus the WOLF OS™ owner command center, orders, inventory, buyer leads, business intelligence, and revenue actions. Full project pricing starts at $4,500.",
                450000,
                5,
                "https://placehold.co/900x700/111827/FFFFFF?text=Pro+Dashboard",
            ),
            (
                "prod_custom_saas",
                "store_demo",
                "WOLF-CUSTOM",
                "Custom SaaS Buildout - 50% Deposit",
                "SaaS Package",
                "50% deposit for a custom SaaS platform starting at $9,000, including tailored workflows, dashboards, database features, automation, deployment, and launch support.",
                450000,
                3,
                "https://placehold.co/900x700/111827/FFFFFF?text=Custom+SaaS",
            ),
            (
                "prod_launch_kit",
                "store_demo",
                "WOLF-LAUNCH-KIT",
                "Digital Launch Kit",
                "Launch",
                "Brand copy, offer cards, product structure, demo pitch, and buyer-ready launch materials.",
                29900,
                12,
                "https://placehold.co/900x700/111827/FFFFFF?text=Launch+Kit",
            ),
            (
                "prod_brand_audit",
                "store_demo",
                "WOLF-AUDIT",
                "Brand + Storefront Audit",
                "Launch",
                "Fast review of a business offer, buyer path, storefront structure, and next launch steps.",
                19900,
                7,
                "https://placehold.co/900x700/111827/FFFFFF?text=Brand+Audit",
            ),
        ]

        # WOLF OS package pricing sync v20260719
        package_pricing_rows = (
            (
                "WOLF-STARTER",
                "Starter Storefront",
                "Buyer-ready storefront with responsive design, products, cart, checkout, inventory controls, and deployment assistance. Full project pricing starts at $1,500.",
                150000,
            ),
            (
                "WOLF-PRO",
                "Pro Storefront + WOLF OS™ Dashboard",
                "Everything in Starter plus the WOLF OS™ owner command center, orders, inventory, buyer leads, business intelligence, and revenue actions. Full project pricing starts at $4,500.",
                450000,
            ),
            (
                "WOLF-CUSTOM",
                "Custom SaaS Buildout - 50% Deposit",
                "50% deposit for a custom SaaS platform starting at $9,000, including tailored workflows, dashboards, database features, automation, deployment, and launch support.",
                450000,
            ),
        )
        for package_sku, package_name, package_description, package_price in package_pricing_rows:
            con.execute(
                """
                UPDATE products
                SET name = ?, description = ?, price_cents = ?, updated_at = ?
                WHERE sku = ?
                """,
                (
                    package_name,
                    package_description,
                    package_price,
                    now_iso(),
                    package_sku,
                ),
            )

        for item in sales_ready_products:
            existing = con.execute(
                "SELECT id FROM products WHERE sku = ? LIMIT 1",
                (item[2],),
            ).fetchone()
            if not existing:
                con.execute(
                    """
                    INSERT INTO products (
                        id, store_id, store_slug, sku, name, category, description,
                        price_cents, stock, image_url, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*item[:2], "demo", *item[2:], now_iso(), now_iso()),
                )

        sales_ready_leads = [
            (
                "REQ-DEMO-BLUE-RIDGE",
                "Taylor Reed",
                "Blue Ridge Apparel",
                "taylor@example.com",
                "555-0199",
                "Premium apparel, branded merch, hoodies, tees, and a buyer-ready storefront.",
                "$1,500+ Pro",
                "This week",
                "",
                "Looking for a premium apparel storefront with products, checkout, and a simple owner dashboard.",
                "startup_sales_ready_seed",
                "live",
            ),
            (
                "REQ-DEMO-SUMMIT",
                "Jordan Miles",
                "Summit Clean Exteriors",
                "jordan@example.com",
                "555-0188",
                "Pressure washing packages, exterior cleaning quotes, and local service leads.",
                "$499+ Starter",
                "Next 7 days",
                "",
                "Need a clean service storefront for pressure washing packages and quote requests.",
                "startup_sales_ready_seed",
                "live",
            ),
            (
                "REQ-DEMO-CROWN-CUT",
                "Marcus King",
                "Crown Cut Studio",
                "marcus@example.com",
                "555-0177",
                "Barber services, haircut packages, booking interest, and branded local offers.",
                "$299-$499",
                "Soon",
                "",
                "Want a simple barber shop demo with services, booking interest, and branded offer cards.",
                "startup_sales_ready_seed",
                "live",
            ),
        ]

        for lead in sales_ready_leads:
            existing = con.execute(
                "SELECT id FROM setup_requests WHERE id = ? LIMIT 1",
                (lead[0],),
            ).fetchone()
            if not existing:
                con.execute(
                    """
                    INSERT INTO setup_requests (
                        id, name, business_name, email, phone, what_i_sell,
                        budget_range, timeline, website, message, source, status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (*lead, now_iso()),
                )

        sales_ready_orders = [
            (
                "ORD-DEMO-BLUE-RIDGE",
                "Taylor Reed",
                "taylor@example.com",
                "555-0199",
                "Setup Call",
                150000,
                [
                    ("prod_pro_dashboard", "WOLF-PRO", "Pro Storefront + Owner Dashboard", 1, 150000),
                ],
            ),
            (
                "ORD-DEMO-SUMMIT",
                "Jordan Miles",
                "jordan@example.com",
                "555-0188",
                "Digital Delivery",
                49900,
                [
                    ("prod_starter_storefront", "WOLF-STARTER", "Starter Storefront", 1, 49900),
                ],
            ),
            (
                "ORD-DEMO-CROWN-CUT",
                "Marcus King",
                "marcus@example.com",
                "555-0177",
                "Launch Kit",
                29900,
                [
                    ("prod_launch_kit", "WOLF-LAUNCH-KIT", "Digital Launch Kit", 1, 29900),
                ],
            ),
        ]

        for order in sales_ready_orders:
            order_id, buyer_name, buyer_email, buyer_phone, notes, total_cents, lines = order
            existing = con.execute(
                "SELECT id FROM orders WHERE id = ? LIMIT 1",
                (order_id,),
            ).fetchone()
            if not existing:
                con.execute(
                    """
                    INSERT INTO orders (
                        id, store_id, store_slug, buyer_name, buyer_email, buyer_phone, notes,
                        subtotal_cents, tax_cents, shipping_cents, discount_cents, total_cents,
                        currency, payment_mode, payment_status, status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_id,
                        "store_demo",
                        "demo",
                        buyer_name,
                        buyer_email,
                        buyer_phone,
                        notes,
                        total_cents,
                        0,
                        0,
                        0,
                        total_cents,
                        "USD",
                        "manual",
                        "unpaid",
                        "created",
                        now_iso(),
                    ),
                )

                for product_id, sku, name, qty, unit_amount_cents in lines:
                    con.execute(
                        """
                        INSERT INTO order_items (
                            order_id, product_id, sku, name, qty, unit_amount_cents, line_total_cents
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            order_id,
                            product_id,
                            sku,
                            name,
                            qty,
                            unit_amount_cents,
                            qty * unit_amount_cents,
                        ),
                    )

        con.commit()
    finally:
        con.close()




# CUSTOMER_LAUNCH_MANAGER_TENANT_HELPERS_V1
def customer_password_digest(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        200_000,
    ).hex()


def customer_password_matches(password: str, salt: str, expected_hash: str) -> bool:
    actual_hash = customer_password_digest(password, salt)
    return secrets.compare_digest(actual_hash, str(expected_hash or ""))


def customer_token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def customer_store_slug(value: Any) -> str:
    raw = str(value or "").strip().lower()
    slug = "".join(
        character if character.isalnum() else "-"
        for character in raw
    )
    return "-".join(part for part in slug.split("-") if part)[:80]


def customer_temporary_password() -> str:
    return "WOLF-" + secrets.token_urlsafe(12)

def owner_token() -> str:
    return owner_api_token().strip()


def require_owner() -> tuple[bool, Any]:
    auth = request.headers.get("Authorization", "")
    token = ""

    if auth.lower().startswith("bearer "):
        token = auth.split(" ", 1)[1].strip()

    expected_token = owner_token()

    if (
        expected_token
        and token
        and secrets.compare_digest(token, expected_token)
    ):
        return True, None

    return False, (
        jsonify({
            "ok": False,
            "error": "Unauthorized owner request.",
        }),
        401,
    )


def product_dict(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["price_cents"] = int(data.get("price_cents") or 0)
    data["stock"] = int(data.get("stock") or 0)
    if not data.get("image_url"):
        data["image_url"] = f"https://placehold.co/900x700/png?text={data.get('sku') or 'PRODUCT'}"
    return data


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["JSON_SORT_KEYS"] = False
    app.config["DB_PATH"] = db_path_for(app)
    app.config["DATABASE_URL"] = os.getenv("DATABASE_URL", "").strip()
    app.config["DATABASE_ENGINE"] = database_engine(app)

    CORS(app, resources={r"/api/*": {"origins": cors_origins()}}, supports_credentials=False)

    ensure_schema(app)

    # WOLF_OS_V3_LEDGER_INITIALIZATION_V1
    from .payment_ledger_db_v3 import create_ledger_schema

    ledger_connection = connect_database(app)

    try:
        create_ledger_schema(ledger_connection)
        ledger_connection.commit()
    except Exception:
        ledger_connection.rollback()
        raise
    finally:
        ledger_connection.close()


    # CUSTOMER_LAUNCH_MANAGER_CUSTOMER_AUTH_V1
    def customer_owner_context() -> dict[str, Any] | None:
        cached = request.environ.get("wolf.customer_owner_context")
        if isinstance(cached, dict):
            return cached

        auth = request.headers.get("Authorization", "")
        token = ""
        if auth.lower().startswith("bearer "):
            token = auth.split(" ", 1)[1].strip()

        if not token:
            return None

        token_hash = customer_token_digest(token)
        con = connect(app)

        try:
            row = con.execute(
                """
                SELECT
                    ca.id AS account_id,
                    ca.store_id,
                    ca.email,
                    ca.display_name,
                    ca.active,
                    s.slug AS store_slug,
                    s.name AS store_name,
                    s.brand,
                    s.system,
                    s.plan,
                    s.status AS store_status
                FROM customer_accounts AS ca
                JOIN stores AS s
                    ON s.id = ca.store_id
                WHERE ca.token_hash = ?
                  AND ca.active = 1
                  AND LOWER(COALESCE(s.status, 'active')) = 'active'
                LIMIT 1
                """,
                (token_hash,),
            ).fetchone()
        finally:
            con.close()

        if row is None:
            return None

        context = dict(row)
        context["role"] = "customer_owner"
        request.environ["wolf.customer_owner_context"] = context
        return context

    def require_customer_owner() -> tuple[bool, Any]:
        context = customer_owner_context()
        if context is not None:
            return True, None

        return False, (
            jsonify(
                {
                    "ok": False,
                    "error": "Unauthorized customer owner request.",
                }
            ),
            401,
        )


    # WOLF_OS_V3_TRANSACTION_API_V1

    def v3_transaction_response(order_id, tenant_id=None):

        from .payment_freedom_bridge_v3 import record_payment_and_sync

        from .atomic_payment_service_v3 import (
            PaymentError,
            PaymentConflict,
            PaymentNotFound,
        )

        con = connect(app)

        try:
            if tenant_id is None:
                order = con.execute(
                    """
                    SELECT id, store_id, total_cents
                    FROM orders
                    WHERE id = ?
                    """,
                    (order_id,),
                ).fetchone()
            else:
                order = con.execute(
                    """
                    SELECT id, store_id, total_cents
                    FROM orders
                    WHERE id = ? AND store_id = ?
                    """,
                    (order_id, tenant_id),
                ).fetchone()

            if order is None:
                return jsonify({
                    "ok": False,
                    "error": "Order not found."
                }), 404

            store_id = order["store_id"]

            if request.method == "GET":

                rows = con.execute(
                    """
                    SELECT transaction_id,
                           amount_cents,
                           payment_reference,
                           created_at
                    FROM payment_transactions_v3
                    WHERE order_id = ?
                      AND store_id = ?
                    ORDER BY created_at, transaction_id
                    """,
                    (order_id, store_id),
                ).fetchall()

                transactions = [dict(row) for row in rows]

                received = sum(
                    int(row["amount_cents"])
                    for row in transactions
                )

                total = int(order["total_cents"] or 0)

                return jsonify({
                    "ok": True,
                    "order_id": order_id,
                    "store_id": store_id,
                    "total_cents": total,
                    "v3_received_cents": received,
                    "transactions": transactions,
                })

            payload = request.get_json(silent=True)

            if not isinstance(payload, dict):
                return jsonify({
                    "ok": False,
                    "error": "JSON object required."
                }), 400

            if "store_id" in payload:
                return jsonify({
                    "ok": False,
                    "error": "Tenant identity is server-controlled."
                }), 400

            transaction_id = payload.get("transaction_id")
            amount_cents = payload.get("amount_cents")
            reference = payload.get("payment_reference", "")

            if (
                not isinstance(transaction_id, str)
                or not transaction_id.strip()
                or len(transaction_id) > 128
            ):
                return jsonify({
                    "ok": False,
                    "error": "Valid transaction_id required."
                }), 400

            if (
                type(amount_cents) is not int
                or amount_cents <= 0
                or amount_cents > 9223372036854775807
            ):
                return jsonify({
                    "ok": False,
                    "error": "Valid positive integer amount_cents required."
                }), 400

            if not isinstance(reference, str) or len(reference) > 250:
                return jsonify({
                    "ok": False,
                    "error": "Invalid payment reference."
                }), 400

            # End the initial read transaction before
            # entering the certified payment service.
            con.rollback()

            result = record_payment_and_sync(
                con,
                transaction_id=transaction_id,
                store_id=store_id,
                order_id=order_id,
                amount_cents=amount_cents,
                payment_reference=reference,
            )

            return jsonify(result), (
                200 if result.get("duplicate") else 201
            )

        except PaymentNotFound as exc:
            con.rollback()
            return jsonify({
                "ok": False,
                "error": str(exc)
            }), 404

        except PaymentConflict as exc:
            con.rollback()
            return jsonify({
                "ok": False,
                "error": str(exc)
            }), 409

        except PaymentError as exc:
            con.rollback()
            return jsonify({
                "ok": False,
                "error": str(exc)
            }), 400

        except Exception:
            con.rollback()
            app.logger.exception("V3 transaction operation failed")

            return jsonify({
                "ok": False,
                "error": "Financial transaction could not be completed."
            }), 500

        finally:
            con.close()


    @app.route(
        "/api/owner/payment-transactions/<order_id>",
        methods=["GET", "POST"],
    )
    def owner_payment_transactions_v3(order_id):

        ok, error = require_owner()

        if not ok:
            return error

        return v3_transaction_response(order_id)


    @app.route(
        "/api/customer-owner/payment-transactions/<order_id>",
        methods=["GET", "POST"],
    )
    def customer_owner_payment_transactions_v3(order_id):

        ok, error = require_customer_owner()

        if not ok:
            return error

        context = customer_owner_context() or {}
        store_id = context.get("store_id")

        if not store_id:
            return jsonify({
                "ok": False,
                "error": "Authenticated tenant required."
            }), 401

        return v3_transaction_response(
            order_id,
            tenant_id=store_id,
        )


    @app.get("/")
    def root():
        return jsonify(
            {
                "ok": True,
                "app": APP_NAME,
                "brand": BRAND,
                "system": SYSTEM,
                "owner": OWNER,
                "message": "I AM THE ONE™ SaaS API is live.",
                "endpoints": [
                    "/api/health",
                    "/api/stores",
                    "/api/stores/demo/products",
                    "/api/stores/demo/checkout",
                    "/api/owner/login",
                    "/api/owner/orders",
                    "/api/owner/products",
                ],
            }
        )

    @app.get("/api/health")
    def health():
        con = connect(app)
        try:
            counts = {
                "stores": con.execute("SELECT COUNT(*) AS c FROM stores").fetchone()["c"],
                "products": con.execute("SELECT COUNT(*) AS c FROM products").fetchone()["c"],
                "orders": con.execute("SELECT COUNT(*) AS c FROM orders").fetchone()["c"],
                "setup_requests": con.execute("SELECT COUNT(*) AS c FROM setup_requests").fetchone()["c"],
            }
        finally:
            con.close()

        return jsonify(
            {
                "ok": True,
                "app": APP_NAME,
                "version": "v3-saas-functional",
                "brand": BRAND,
                "system": SYSTEM,
                "owner": OWNER,
                "database_engine": app.config["DATABASE_ENGINE"],
                "db_path": (
                    "postgresql"
                    if app.config["DATABASE_ENGINE"] == "postgresql"
                    else app.config["DB_PATH"]
                ),
                "counts": counts,
                "ts": now_iso(),
            }
        )

    @app.get("/api/stores")
    def stores():
        con = connect(app)
        try:
            rows = con.execute(
                """
                SELECT id, slug, name, brand, system, plan, status, created_at
                FROM stores
                ORDER BY slug
                """
            ).fetchall()
            return jsonify({"ok": True, "count": len(rows), "stores": [dict(row) for row in rows]})
        finally:
            con.close()

    @app.get("/api/stores/<slug>/products")
    def store_products(slug: str):
        con = connect(app)
        try:
            store = con.execute(
                "SELECT id, slug, name, brand, system, plan, status FROM stores WHERE slug = ? LIMIT 1",
                (slug,),
            ).fetchone()

            if not store:
                return jsonify({"ok": False, "error": f"Store not found: {slug}"}), 404

            rows = con.execute(
                """
                SELECT id, store_id, sku, name, category, description, price_cents, stock, image_url, updated_at
                FROM products
                WHERE store_id = ?
                ORDER BY category, name
                """,
                (store["id"],),
            ).fetchall()

            products = [product_dict(row) for row in rows]
            return jsonify({"ok": True, "store": dict(store), "count": len(products), "products": products})
        finally:
            con.close()


    @app.post("/api/stores/<slug>/products")
    def owner_create_store_product(slug: str):
        ok, error = require_owner()
        if not ok:
            return error

        payload = request.get_json(silent=True) or {}

        sku = str(payload.get("sku") or "").strip().upper()
        name = str(payload.get("name") or "").strip()
        category = str(payload.get("category") or "General").strip() or "General"
        description = str(payload.get("description") or "").strip()
        image_url = str(payload.get("image_url") or "").strip()

        try:
            price_cents = int(payload.get("price_cents") or 0)
        except (TypeError, ValueError):
            price_cents = 0

        try:
            stock = int(payload.get("stock") or 0)
        except (TypeError, ValueError):
            stock = 0

        if not sku:
            return jsonify({"ok": False, "error": "SKU is required."}), 400

        if not name:
            return jsonify({"ok": False, "error": "Product name is required."}), 400

        if price_cents < 0:
            return jsonify({"ok": False, "error": "Price cannot be negative."}), 400

        if stock < 0:
            return jsonify({"ok": False, "error": "Stock cannot be negative."}), 400

        con = connect(app)
        try:
            store = con.execute(
                "SELECT id, slug FROM stores WHERE slug = ? LIMIT 1",
                (slug,),
            ).fetchone()

            if not store:
                return jsonify({"ok": False, "error": f"Store not found: {slug}"}), 404

            duplicate = con.execute(
                "SELECT id FROM products WHERE store_id = ? AND sku = ? LIMIT 1",
                (store["id"], sku),
            ).fetchone()

            if duplicate:
                return jsonify({"ok": False, "error": f"SKU already exists: {sku}"}), 409

            base_id = "".join(
                ch.lower() if ch.isalnum() else "-"
                for ch in (sku or name)
            ).strip("-")

            product_id = base_id or f"product-{secrets.token_hex(4)}"

            existing_id = con.execute(
                "SELECT id FROM products WHERE id = ? LIMIT 1",
                (product_id,),
            ).fetchone()

            if existing_id:
                product_id = f"{product_id}-{secrets.token_hex(3)}"

            created_at = now_iso()

            con.execute(
                """
                INSERT INTO products (
                    id, store_id, store_slug, sku, name, category, description,
                    price_cents, stock, image_url, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    product_id,
                    store["id"],
                    store["slug"],
                    sku,
                    name,
                    category,
                    description,
                    price_cents,
                    stock,
                    image_url,
                    created_at,
                    created_at,
                ),
            )


            con.commit()

            row = con.execute(
                """
                SELECT id, store_id, sku, name, category, description, price_cents, stock, image_url, updated_at
                FROM products
                WHERE id = ?
                LIMIT 1
                """,
                (product_id,),
            ).fetchone()

            return jsonify({"ok": True, "product": product_dict(row)}), 201
        finally:
            con.close()



    @app.route(
        "/api/stores/<slug>/products/<product_id>",
        methods=["PUT"],
    )
    def owner_update_store_product(slug: str, product_id: str):
        ok, error = require_owner()
        if not ok:
            return error

        payload = request.get_json(silent=True) or {}

        if "stock" not in payload:
            return jsonify(
                {
                    "ok": False,
                    "error": "Stock is required.",
                }
            ), 400

        try:
            stock = int(payload.get("stock"))
        except (TypeError, ValueError):
            return jsonify(
                {
                    "ok": False,
                    "error": "Stock must be a whole number.",
                }
            ), 400

        if stock < 0:
            return jsonify(
                {
                    "ok": False,
                    "error": "Stock cannot be negative.",
                }
            ), 400

        con = connect(app)

        try:
            existing = con.execute(
                """
                SELECT p.id
                FROM products AS p
                INNER JOIN stores AS s
                    ON s.id = p.store_id
                WHERE p.id = ?
                  AND s.slug = ?
                LIMIT 1
                """,
                (product_id, slug),
            ).fetchone()

            if not existing:
                return jsonify(
                    {
                        "ok": False,
                        "error": f"Product not found: {product_id}",
                    }
                ), 404

            updated_at = now_iso()

            con.execute(
                """
                UPDATE products
                SET stock = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (stock, updated_at, product_id),
            )

            con.commit()

            row = con.execute(
                """
                SELECT
                    p.id,
                    p.store_id,
                    s.slug AS store_slug,
                    p.sku,
                    p.name,
                    p.category,
                    p.description,
                    p.price_cents,
                    p.stock,
                    p.image_url,
                    p.updated_at
                FROM products AS p
                INNER JOIN stores AS s
                    ON s.id = p.store_id
                WHERE p.id = ?
                LIMIT 1
                """,
                (product_id,),
            ).fetchone()

            return jsonify(
                {
                    "ok": True,
                    "message": "Stock updated.",
                    "product": product_dict(row),
                }
            )
        finally:
            con.close()


    @app.post("/api/stores/<slug>/checkout")
    def checkout(slug: str):
        payload = request.get_json(silent=True) or {}
        buyer = payload.get("buyer") or {}
        items = payload.get("items") or []

        payment_request = payload.get("payment_request") or {}

        if not isinstance(payment_request, dict):
            return jsonify(
                {
                    "ok": False,
                    "error": "payment_request must be a JSON object.",
                }
            ), 400

        payment_plan = str(
            payment_request.get("plan") or "full"
        ).strip().lower()

        allowed_payment_plans = {
            "full",
            "deposit",
            "custom",
        }

        if payment_plan not in allowed_payment_plans:
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Payment plan must be full, deposit, or custom."
                    ),
                }
            ), 400

        buyer_name = str(buyer.get("name") or "").strip()
        buyer_email = str(buyer.get("email") or "").strip()
        buyer_phone = str(buyer.get("phone") or "").strip()
        notes = str(buyer.get("notes") or "").strip()

        if not buyer_name:
            return jsonify({"ok": False, "error": "Buyer name is required."}), 400
        if not buyer_email:
            return jsonify({"ok": False, "error": "Buyer email is required."}), 400
        if not isinstance(items, list) or not items:
            return jsonify({"ok": False, "error": "Cart is empty."}), 400

        currency = os.getenv("CURRENCY", "USD").upper()
        tax_bps = int(os.getenv("TAX_BPS", "0") or "0")
        shipping_cents = int(os.getenv("SHIPPING_CENTS", "0") or "0")
        discount_cents = int(os.getenv("DISCOUNT_CENTS", "0") or "0")
        payment_mode = os.getenv("PAYMENT_MODE", "manual").strip() or "manual"
        instructions = os.getenv("PAYMENT_INSTRUCTIONS", "Manual payment pending. Owner will contact buyer.")

        con = connect(app)
        try:
            con.execute("BEGIN IMMEDIATE")

            store = con.execute(
                "SELECT id, slug, name FROM stores WHERE slug = ? LIMIT 1",
                (slug,),
            ).fetchone()

            if not store:
                con.rollback()
                return jsonify({"ok": False, "error": f"Store not found: {slug}"}), 404

            order_lines: list[dict[str, Any]] = []
            subtotal_cents = 0

            for item in items:
                sku = str(item.get("sku") or "").strip()
                product_id = str(item.get("product_id") or item.get("id") or "").strip()
                qty = int(item.get("qty") or item.get("quantity") or 1)

                if qty <= 0:
                    con.rollback()
                    return jsonify({"ok": False, "error": "Quantity must be at least 1."}), 400

                if sku:
                    product = con.execute(
                        "SELECT * FROM products WHERE store_id = ? AND sku = ? LIMIT 1 FOR UPDATE",
                        (store["id"], sku),
                    ).fetchone()
                else:
                    product = con.execute(
                        "SELECT * FROM products WHERE store_id = ? AND id = ? LIMIT 1 FOR UPDATE",
                        (store["id"], product_id),
                    ).fetchone()

                if not product:
                    con.rollback()
                    return jsonify({"ok": False, "error": f"Product not found: {sku or product_id}"}), 404

                stock = int(product["stock"] or 0)
                unit = int(product["price_cents"] or 0)

                if stock < qty:
                    con.rollback()
                    return jsonify(
                        {
                            "ok": False,
                            "error": f"Not enough stock for {product['name']}. Available: {stock}.",
                        }
                    ), 409

                line_total = unit * qty
                subtotal_cents += line_total

                order_lines.append(
                    {
                        "product_id": product["id"],
                        "sku": product["sku"],
                        "name": product["name"],
                        "qty": qty,
                        "unit_amount_cents": unit,
                        "line_total_cents": line_total,
                    }
                )

            tax_cents = round(subtotal_cents * tax_bps / 10000)
            total_cents = max(0, subtotal_cents + tax_cents + shipping_cents - discount_cents)
            if payment_plan == "deposit":
                deposit_percent = 50
                amount_due_now_cents = round(
                    total_cents * deposit_percent / 100
                )
                payment_terms = (
                    "50% deposit requested now. "
                    "Andrew provides accepted payment instructions directly. "
                    "The remaining balance is due under the agreed delivery terms."
                )
            elif payment_plan == "custom":
                deposit_percent = 0
                amount_due_now_cents = 0
                payment_terms = (
                    "Custom payment plan requested. "
                    "Andrew will confirm the schedule and accepted payment method directly."
                )
            else:
                payment_plan = "full"
                deposit_percent = 100
                amount_due_now_cents = total_cents
                payment_terms = (
                    "Pay in full. "
                    "Andrew provides accepted payment instructions directly."
                )

            amount_paid_cents = 0
            balance_due_cents = total_cents

            order_id = "ORD-" + secrets.token_hex(5).upper()
            created_at = now_iso()

            con.execute(
                """
                INSERT INTO orders (
                    id, store_id, store_slug, buyer_name, buyer_email, buyer_phone, notes,
                    subtotal_cents, tax_cents, shipping_cents, discount_cents, total_cents,
                    currency, payment_mode, payment_status, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    store["id"],
                    store["slug"],
                    buyer_name,
                    buyer_email,
                    buyer_phone,
                    notes,
                    subtotal_cents,
                    tax_cents,
                    shipping_cents,
                    discount_cents,
                    total_cents,
                    currency,
                    payment_mode,
                    "unpaid",
                    "created",
                    created_at,
                ),
            )

            con.execute(
                """
                INSERT INTO order_payment_plans (
                    order_id,
                    payment_plan,
                    deposit_percent,
                    amount_due_now_cents,
                    amount_paid_cents,
                    balance_due_cents,
                    payment_terms,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order_id,
                    payment_plan,
                    deposit_percent,
                    amount_due_now_cents,
                    amount_paid_cents,
                    balance_due_cents,
                    payment_terms,
                    created_at,
                    created_at,
                ),
            )

            for line in order_lines:
                con.execute(
                    """
                    INSERT INTO order_items (
                        order_id, product_id, sku, name, qty, unit_amount_cents, line_total_cents
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_id,
                        line["product_id"],
                        line["sku"],
                        line["name"],
                        line["qty"],
                        line["unit_amount_cents"],
                        line["line_total_cents"],
                    ),
                )

                con.execute(
                    "UPDATE products SET stock = stock - ?, updated_at = ? WHERE id = ?",
                    (line["qty"], now_iso(), line["product_id"]),
                )

            con.commit()

            return jsonify(
                {
                    "ok": True,
                    "order_id": order_id,
                    "order": {
                        "id": order_id,
                        "buyer_name": buyer_name,
                        "buyer_email": buyer_email,
                        "subtotal_cents": subtotal_cents,
                        "tax_cents": tax_cents,
                        "shipping_cents": shipping_cents,
                        "discount_cents": discount_cents,
                        "total_cents": total_cents,
                        "total_display": money(total_cents),
                        "currency": currency,
                        "payment_mode": payment_mode,
                        "payment_status": "unpaid",
                        "payment_plan": payment_plan,
                        "deposit_percent": deposit_percent,
                        "amount_due_now_cents": amount_due_now_cents,
                        "amount_paid_cents": amount_paid_cents,
                        "balance_due_cents": balance_due_cents,
                        "payment_terms": payment_terms,
                        "status": "created",
                        "created_at": created_at,
                    },
                    "items": order_lines,
                    "payment": {
                        "mode": payment_mode,
                        "status": "unpaid",
                        "plan": payment_plan,
                        "deposit_percent": deposit_percent,
                        "amount_due_now_cents": amount_due_now_cents,
                        "amount_paid_cents": amount_paid_cents,
                        "balance_due_cents": balance_due_cents,
                        "terms": payment_terms,
                        "instructions": instructions,
                    },
                }
            )
        except Exception as exc:
            con.rollback()
            return jsonify({"ok": False, "error": f"Checkout failed: {type(exc).__name__}: {exc}"}), 500
        finally:
            con.close()

    @app.get("/api/orders/<order_id>/download")
    def order_download(order_id: str):
        from flask import Response

        buyer_email = str(request.args.get("email") or "").strip().lower()

        if not buyer_email:
            return jsonify({"ok": False, "error": "Buyer email required."}), 400

        con = connect(app)

        try:
            order = con.execute(
                "SELECT * FROM orders WHERE id = ? LIMIT 1",
                (order_id,),
            ).fetchone()

            if not order:
                return jsonify({"ok": False, "error": "Order not found."}), 404

            stored_email = str(order["buyer_email"] or "").strip().lower()

            if stored_email != buyer_email:
                return jsonify({"ok": False, "error": "Download access denied."}), 403

            items = con.execute(
                """
                SELECT sku, name, qty, unit_amount_cents, line_total_cents
                FROM order_items
                WHERE order_id = ?
                ORDER BY id ASC
                """,
                (order_id,),
            ).fetchall()
        finally:
            con.close()

        def cents(value):
            return f"${(int(value or 0) / 100):,.2f}"

        lines = [
            "I AM THE ONE™ / WOLF OS™ DIGITAL DELIVERY",
            "",
            f"Order ID: {order['id']}",
            f"Buyer: {order['buyer_name'] or 'Customer'}",
            f"Email: {order['buyer_email'] or ''}",
            f"Payment Status: {order['payment_status'] or 'manual / unpaid'}",
            f"Order Total: {cents(order['total_cents'])}",
            "",
            "Items:",
        ]

        for item in items:
            lines.append(
                f"- {item['name']} ({item['sku']}) x{item['qty']} = {cents(item['line_total_cents'])}"
            )

        lines += [
            "",
            "Delivery Instructions:",
            "Your order was created successfully.",
            "For manual payment mode, the owner confirms payment and delivers the final product/package.",
            "",
            "Copyright © 2026 Andrew Wolverton. All Rights Reserved.",
        ]

        body = "\n".join(lines)

        return Response(
            body,
            mimetype="text/plain",
            headers={
                "Content-Disposition": f'attachment; filename="{order_id}-delivery.txt"'
            },
        )


    @app.post("/api/setup-requests")
    def create_setup_request():
        payload = request.get_json(silent=True) or {}

        name = str(payload.get("name") or "").strip()
        business_name = str(payload.get("business_name") or "").strip()
        email = str(payload.get("email") or "").strip()
        phone = str(payload.get("phone") or "").strip()
        what_i_sell = str(payload.get("what_i_sell") or payload.get("whatISell") or "").strip()
        budget_range = str(payload.get("budget_range") or payload.get("budgetRange") or "").strip()
        timeline = str(payload.get("timeline") or "").strip()
        website = str(payload.get("website") or "").strip()
        message = str(payload.get("message") or "").strip()
        source = str(payload.get("source") or "homepage").strip() or "homepage"

        if not name:
            return jsonify({"ok": False, "error": "Name is required."}), 400
        if not email:
            return jsonify({"ok": False, "error": "Email is required."}), 400
        if not business_name:
            return jsonify({"ok": False, "error": "Business name is required."}), 400

        request_id = "REQ-" + secrets.token_hex(5).upper()
        created_at = now_iso()

        con = connect(app)
        try:
            con.execute(
                """
                INSERT INTO setup_requests (
                    id, name, business_name, email, phone, what_i_sell,
                    budget_range, timeline, website, message, source, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request_id,
                    name,
                    business_name,
                    email,
                    phone,
                    what_i_sell,
                    budget_range,
                    timeline,
                    website,
                    message,
                    source,
                    "new",
                    created_at,
                ),
            )
            con.commit()

            return jsonify(
                {
                    "ok": True,
                    "request_id": request_id,
                    "setup_request": {
                        "id": request_id,
                        "name": name,
                        "business_name": business_name,
                        "email": email,
                        "phone": phone,
                        "what_i_sell": what_i_sell,
                        "budget_range": budget_range,
                        "timeline": timeline,
                        "website": website,
                        "message": message,
                        "source": source,
                        "status": "new",
                        "created_at": created_at,
                    },
                }
            ), 201
        except Exception as exc:
            con.rollback()
            return jsonify({"ok": False, "error": f"Setup request failed: {type(exc).__name__}: {exc}"}), 500
        finally:
            con.close()

    @app.get("/api/owner/setup-requests")
    def owner_setup_requests():
        ok, error = require_owner()
        if not ok:
            return error

        con = connect(app)
        try:
            rows = con.execute(
                """
                SELECT *
                FROM setup_requests
                ORDER BY created_at DESC
                LIMIT 100
                """
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "count": len(rows),
                    "setup_requests": [dict(row) for row in rows],
                }
            )
        finally:
            con.close()

    @app.get("/api/owner/pipeline/activity")
    def owner_pipeline_activity():
        ok, error = require_owner()

        if not ok:
            return error

        lead_id = str(
            request.args.get("lead_id") or ""
        ).strip()

        try:
            limit = int(
                request.args.get("limit") or 50
            )
        except (TypeError, ValueError):
            limit = 50

        limit = max(
            1,
            min(limit, 200),
        )

        con = connect(app)

        try:
            params = []

            sql = """
                SELECT
                    pa.id,
                    pa.lead_id,
                    pa.activity_type,
                    pa.old_value,
                    pa.new_value,
                    pa.summary,
                    pa.created_at,
                    sr.business_name,
                    sr.name,
                    sr.email
                FROM pipeline_activity pa
                LEFT JOIN setup_requests sr
                    ON sr.id = pa.lead_id
            """

            if lead_id:
                sql += """
                    WHERE pa.lead_id = ?
                """

                params.append(lead_id)

            sql += """
                ORDER BY pa.created_at DESC
                LIMIT ?
            """

            params.append(limit)

            rows = con.execute(
                sql,
                tuple(params),
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "count": len(rows),
                    "activities": [
                        dict(row)
                        for row in rows
                    ],
                }
            )

        finally:
            con.close()

    @app.get("/api/owner/pipeline-activity")
    def owner_pipeline_activity_log():
        ok, error = require_owner()

        if not ok:
            return error

        lead_id = str(
            request.args.get("lead_id") or ""
        ).strip()

        try:
            limit = int(
                request.args.get("limit") or 50
            )
        except (TypeError, ValueError):
            limit = 50

        limit = max(
            1,
            min(limit, 200),
        )

        con = connect(app)

        try:
            params = []

            sql = """
                SELECT
                    pa.id,
                    pa.lead_id,
                    pa.activity_type,
                    pa.old_value,
                    pa.new_value,
                    pa.summary,
                    pa.created_at,
                    sr.business_name,
                    sr.name,
                    sr.email
                FROM pipeline_activity pa
                LEFT JOIN setup_requests sr
                    ON sr.id = pa.lead_id
            """

            if lead_id:
                sql += """
                    WHERE pa.lead_id = ?
                """

                params.append(lead_id)

            sql += """
                ORDER BY pa.created_at DESC
                LIMIT ?
            """

            params.append(limit)

            rows = con.execute(
                sql,
                tuple(params),
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "count": len(rows),
                    "activities": [
                        dict(row)
                        for row in rows
                    ],
                }
            )

        finally:
            con.close()

    @app.get("/api/owner/pipeline")
    def owner_pipeline():
        ok, error = require_owner()

        if not ok:
            return error

        con = connect(app)

        try:
            rows = con.execute(
                """
                SELECT
                    lead_id,
                    stage,
                    deal_value,
                    next_action,
                    updated_at
                FROM pipeline_deals
                ORDER BY updated_at DESC
                """
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "count": len(rows),
                    "pipeline_deals": [
                        dict(row)
                        for row in rows
                    ],
                }
            )
        finally:
            con.close()

    @app.put("/api/owner/pipeline/<lead_id>")
    def owner_update_pipeline_deal(lead_id: str):
        ok, error = require_owner()

        if not ok:
            return error

        payload = request.get_json(
            silent=True
        ) or {}

        allowed_stages = {
            "New",
            "Contacted",
            "Demo",
            "Proposal",
            "Closing",
            "Won",
            "Lost",
        }

        stage = str(
            payload.get("stage") or "New"
        ).strip()

        if stage not in allowed_stages:
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        f"Invalid pipeline stage: {stage}"
                    ),
                }
            ), 400

        try:
            deal_value = int(
                float(
                    payload.get(
                        "deal_value",
                        0,
                    )
                    or 0
                )
            )
        except (TypeError, ValueError):
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "deal_value must be numeric."
                    ),
                }
            ), 400

        deal_value = max(
            0,
            deal_value,
        )

        next_action = str(
            payload.get("next_action") or ""
        ).strip()

        con = connect(app)

        try:
            lead = con.execute(
                """
                SELECT id
                FROM setup_requests
                WHERE id = ?
                LIMIT 1
                """,
                (lead_id,),
            ).fetchone()

            if not lead:
                return jsonify(
                    {
                        "ok": False,
                        "error": "Buyer lead not found.",
                    }
                ), 404

            updated_at = now_iso()

            existing = con.execute(
                """
                SELECT
                    lead_id,
                    stage,
                    deal_value,
                    next_action
                FROM pipeline_deals
                WHERE lead_id = ?
                LIMIT 1
                """,
                (lead_id,),
            ).fetchone()

            activity_items = []

            if existing:
                if str(existing["stage"]) != stage:
                    activity_items.append(
                        (
                            "stage_changed",
                            str(existing["stage"]),
                            stage,
                            (
                                "Stage moved from "
                                f"{existing['stage']} to {stage}."
                            ),
                        )
                    )

                if int(existing["deal_value"]) != deal_value:
                    activity_items.append(
                        (
                            "deal_value_changed",
                            str(existing["deal_value"]),
                            str(deal_value),
                            (
                                "Deal value changed from "
                                f"${int(existing['deal_value']):,} "
                                f"to ${deal_value:,}."
                            ),
                        )
                    )

                if str(existing["next_action"]) != next_action:
                    activity_items.append(
                        (
                            "next_action_changed",
                            str(existing["next_action"]),
                            next_action,
                            "Next action updated.",
                        )
                    )

            else:
                activity_items.append(
                    (
                        "deal_created",
                        "",
                        stage,
                        (
                            "Deal entered the pipeline at "
                            f"{stage} with a ${deal_value:,} value."
                        ),
                    )
                )

            if existing:
                con.execute(
                    """
                    UPDATE pipeline_deals
                    SET
                        stage = ?,
                        deal_value = ?,
                        next_action = ?,
                        updated_at = ?
                    WHERE lead_id = ?
                    """,
                    (
                        stage,
                        deal_value,
                        next_action,
                        updated_at,
                        lead_id,
                    ),
                )
            else:
                con.execute(
                    """
                    INSERT INTO pipeline_deals (
                        lead_id,
                        stage,
                        deal_value,
                        next_action,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        lead_id,
                        stage,
                        deal_value,
                        next_action,
                        updated_at,
                    ),
                )

            con.commit()

            row = con.execute(
                """
                SELECT
                    lead_id,
                    stage,
                    deal_value,
                    next_action,
                    updated_at
                FROM pipeline_deals
                WHERE lead_id = ?
                LIMIT 1
                """,
                (lead_id,),
            ).fetchone()

            return jsonify(
                {
                    "ok": True,
                    "deal": dict(row),
                }
            )

        except Exception as exc:
            con.rollback()

            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Pipeline update failed: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                }
            ), 500

        finally:
            con.close()

    @app.get("/api/owner/pipeline-state")
    def owner_unified_pipeline_state():
        ok, error = require_owner()

        if not ok:
            return error

        con = connect(app)

        try:
            rows = con.execute(
                """
                SELECT
                    lead_id,
                    stage,
                    deal_value,
                    next_action,
                    updated_at
                FROM pipeline_deals
                ORDER BY updated_at DESC
                """
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "count": len(rows),
                    "pipeline_deals": [
                        dict(row)
                        for row in rows
                    ],
                }
            )

        finally:
            con.close()

    @app.put("/api/owner/pipeline-state/<lead_id>")
    def owner_update_unified_pipeline_state(
        lead_id: str
    ):
        ok, error = require_owner()

        if not ok:
            return error

        payload = request.get_json(
            silent=True
        )

        if payload is None:
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Request body must contain valid JSON."
                    ),
                }
            ), 400

        if not isinstance(payload, dict):
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Pipeline payload must be a JSON object."
                    ),
                }
            ), 400

        required_fields = {
            "stage",
            "deal_value",
            "next_action",
        }

        missing_fields = sorted(
            required_fields
            - set(payload.keys())
        )

        if missing_fields:
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Missing required pipeline fields: "
                        + ", ".join(missing_fields)
                    ),
                }
            ), 400

        allowed_stages = {
            "New",
            "Contacted",
            "Demo",
            "Proposal",
            "Closing",
            "Won",
            "Lost",
        }

        stage = str(
            payload["stage"]
        ).strip()

        if stage not in allowed_stages:
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        f"Invalid pipeline stage: {stage}"
                    ),
                }
            ), 400

        try:
            deal_value = int(
                float(
                    payload["deal_value"]
                )
            )

        except (TypeError, ValueError):
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "deal_value must be numeric."
                    ),
                }
            ), 400

        deal_value = max(
            0,
            deal_value,
        )

        next_action = str(
            payload["next_action"]
            if payload["next_action"] is not None
            else ""
        ).strip()

        con = connect(app)

        try:
            lead = con.execute(
                """
                SELECT
                    id,
                    business_name
                FROM setup_requests
                WHERE id = ?
                LIMIT 1
                """,
                (lead_id,),
            ).fetchone()

            if not lead:
                return jsonify(
                    {
                        "ok": False,
                        "error": "Buyer lead not found.",
                    }
                ), 404

            existing = con.execute(
                """
                SELECT
                    lead_id,
                    stage,
                    deal_value,
                    next_action
                FROM pipeline_deals
                WHERE lead_id = ?
                LIMIT 1
                """,
                (lead_id,),
            ).fetchone()

            updated_at = now_iso()

            changes = []

            if existing:
                old_stage = str(
                    existing["stage"] or ""
                )

                old_value = int(
                    existing["deal_value"] or 0
                )

                old_action = str(
                    existing["next_action"] or ""
                )

                if old_stage != stage:
                    changes.append(
                        (
                            "stage_changed",
                            old_stage,
                            stage,
                            (
                                "Stage moved from "
                                f"{old_stage} to {stage}."
                            ),
                        )
                    )

                if old_value != deal_value:
                    changes.append(
                        (
                            "deal_value_changed",
                            str(old_value),
                            str(deal_value),
                            (
                                "Deal value changed from "
                                f"${old_value:,} "
                                f"to ${deal_value:,}."
                            ),
                        )
                    )

                if old_action != next_action:
                    changes.append(
                        (
                            "next_action_changed",
                            old_action,
                            next_action,
                            "Next action updated.",
                        )
                    )

            else:
                changes.append(
                    (
                        "deal_created",
                        "",
                        stage,
                        (
                            "Deal entered the pipeline at "
                            f"{stage} with a "
                            f"${deal_value:,} value."
                        ),
                    )
                )

            con.execute(
                """
                INSERT INTO pipeline_deals (
                    lead_id,
                    stage,
                    deal_value,
                    next_action,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(lead_id)
                DO UPDATE SET
                    stage = excluded.stage,
                    deal_value = excluded.deal_value,
                    next_action = excluded.next_action,
                    updated_at = excluded.updated_at
                """,
                (
                    lead_id,
                    stage,
                    deal_value,
                    next_action,
                    updated_at,
                ),
            )

            for (
                activity_type,
                old_value,
                new_value,
                summary,
            ) in changes:
                con.execute(
                    """
                    INSERT INTO pipeline_activity (
                        id,
                        lead_id,
                        activity_type,
                        old_value,
                        new_value,
                        summary,
                        created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        new_id("ACT"),
                        lead_id,
                        activity_type,
                        old_value,
                        new_value,
                        summary,
                        updated_at,
                    ),
                )

            con.commit()

            deal = con.execute(
                """
                SELECT
                    lead_id,
                    stage,
                    deal_value,
                    next_action,
                    updated_at
                FROM pipeline_deals
                WHERE lead_id = ?
                LIMIT 1
                """,
                (lead_id,),
            ).fetchone()

            snapshot = con.execute(
                """
                SELECT
                    lead_id,
                    stage,
                    deal_value,
                    next_action,
                    updated_at
                FROM pipeline_deals
                ORDER BY updated_at DESC
                """
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "deal": dict(deal),
                    "activities_written": len(changes),
                    "pipeline_deals": [
                        dict(row)
                        for row in snapshot
                    ],
                }
            )

        except Exception as exc:
            con.rollback()

            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Unified pipeline update failed: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                }
            ), 500

        finally:
            con.close()

    @app.post("/api/owner/login")
    def owner_login():
        payload = request.get_json(silent=True) or {}
        supplied = str(payload.get("password") or "").strip()

        configured = _clean_owner_env_value(
            os.getenv("ADMIN_PASSWORD", ""),
            "",
        )

        allowed_passwords: list[str] = []

        if configured:
            allowed_passwords.append(configured)

        if insecure_local_auth_enabled():
            allowed_passwords.append("WOLF-DEMO")

        if not allowed_passwords:
            return jsonify(
                {
                    "ok": False,
                    "error": "Owner authentication is not configured.",
                }
            ), 503

        if not any(
            secrets.compare_digest(supplied, password)
            for password in allowed_passwords
        ):
            return jsonify(
                {
                    "ok": False,
                    "error": "Invalid owner password.",
                }
            ), 401

        return jsonify(
            {
                "ok": True,
                "token": owner_token(),
                "owner": OWNER,
                "brand": BRAND,
                "system": SYSTEM,
            }
        )



    # CUSTOMER_LAUNCH_MANAGER_ROUTES_V1
    @app.route("/api/owner/customer-accounts", methods=["GET", "POST"])
    def owner_customer_accounts():
        ok, error = require_owner()
        if not ok:
            return error

        con = connect(app)

        try:
            if request.method == "GET":
                rows = con.execute(
                    """
                    SELECT
                        ca.id AS account_id,
                        ca.store_id,
                        ca.email,
                        ca.display_name,
                        ca.active,
                        ca.created_at,
                        ca.updated_at,
                        s.slug AS store_slug,
                        s.name AS store_name,
                        s.brand,
                        s.system,
                        s.plan,
                        s.status AS store_status
                    FROM customer_accounts AS ca
                    JOIN stores AS s
                        ON s.id = ca.store_id
                    ORDER BY ca.created_at DESC
                    LIMIT 250
                    """
                ).fetchall()

                return jsonify(
                    {
                        "ok": True,
                        "count": len(rows),
                        "customer_accounts": [dict(row) for row in rows],
                    }
                )

            payload = request.get_json(silent=True) or {}

            business_name = str(
                payload.get("business_name")
                or payload.get("store_name")
                or ""
            ).strip()
            store_slug = customer_store_slug(
                payload.get("store_slug") or business_name
            )
            owner_name = str(
                payload.get("owner_name")
                or payload.get("display_name")
                or business_name
            ).strip()
            owner_email = str(payload.get("owner_email") or "").strip().lower()
            brand = str(payload.get("brand") or business_name).strip() or business_name
            system_name = str(payload.get("system") or SYSTEM).strip() or SYSTEM
            plan = str(payload.get("plan") or "starter").strip().lower() or "starter"
            temporary_password = str(
                payload.get("temporary_password")
                or customer_temporary_password()
            ).strip()

            if not business_name:
                return jsonify({"ok": False, "error": "Business name is required."}), 400

            if not store_slug:
                return jsonify({"ok": False, "error": "A valid store slug is required."}), 400

            if not owner_email or "@" not in owner_email:
                return jsonify({"ok": False, "error": "A valid owner email is required."}), 400

            if len(temporary_password) < 8:
                return jsonify(
                    {
                        "ok": False,
                        "error": "Temporary password must contain at least 8 characters.",
                    }
                ), 400

            duplicate_store = con.execute(
                "SELECT id FROM stores WHERE LOWER(slug) = LOWER(?) LIMIT 1",
                (store_slug,),
            ).fetchone()

            if duplicate_store is not None:
                return jsonify(
                    {
                        "ok": False,
                        "error": f"Store slug already exists: {store_slug}",
                    }
                ), 409

            duplicate_email = con.execute(
                "SELECT id FROM customer_accounts WHERE LOWER(email) = LOWER(?) LIMIT 1",
                (owner_email,),
            ).fetchone()

            if duplicate_email is not None:
                return jsonify(
                    {
                        "ok": False,
                        "error": f"Customer owner email already exists: {owner_email}",
                    }
                ), 409

            created_at = now_iso()
            store_id = f"store-{store_slug}-{secrets.token_hex(3)}"
            account_id = f"acct-{secrets.token_hex(8)}"
            password_salt = secrets.token_hex(16)
            password_hash = customer_password_digest(
                temporary_password,
                password_salt,
            )

            con.execute(
                """
                INSERT INTO stores (
                    id,
                    slug,
                    name,
                    brand,
                    system,
                    plan,
                    status,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    store_id,
                    store_slug,
                    business_name,
                    brand,
                    system_name,
                    plan,
                    "active",
                    created_at,
                ),
            )

            con.execute(
                """
                INSERT INTO customer_accounts (
                    id,
                    store_id,
                    email,
                    display_name,
                    password_salt,
                    password_hash,
                    token_hash,
                    active,
                    created_at,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    account_id,
                    store_id,
                    owner_email,
                    owner_name,
                    password_salt,
                    password_hash,
                    "",
                    1,
                    created_at,
                    created_at,
                ),
            )

            con.commit()

            return jsonify(
                {
                    "ok": True,
                    "customer_account": {
                        "account_id": account_id,
                        "store_id": store_id,
                        "store_slug": store_slug,
                        "store_name": business_name,
                        "owner_name": owner_name,
                        "owner_email": owner_email,
                        "plan": plan,
                        "temporary_password": temporary_password,
                        "storefront_path": f"/#store/{store_slug}",
                        "owner_login_path": "/#customer-owner",
                    },
                    "security_note": (
                        "The temporary password is returned once. "
                        "Store it securely and deliver it privately."
                    ),
                }
            ), 201
        except Exception as exc:
            con.rollback()
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Customer account operation failed: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                }
            ), 500
        finally:
            con.close()

    @app.post("/api/customer-owner/login")
    def customer_owner_login():
        payload = request.get_json(silent=True) or {}
        owner_email = str(payload.get("email") or "").strip().lower()
        password = str(payload.get("password") or "").strip()
        store_slug = customer_store_slug(payload.get("store_slug") or "")

        if not owner_email or not password:
            return jsonify(
                {
                    "ok": False,
                    "error": "Email and password are required.",
                }
            ), 400

        con = connect(app)

        try:
            params: list[Any] = [owner_email]
            sql = """
                SELECT
                    ca.*,
                    s.slug AS store_slug,
                    s.name AS store_name,
                    s.brand,
                    s.system,
                    s.plan,
                    s.status AS store_status
                FROM customer_accounts AS ca
                JOIN stores AS s
                    ON s.id = ca.store_id
                WHERE LOWER(ca.email) = LOWER(?)
            """

            if store_slug:
                sql += " AND LOWER(s.slug) = LOWER(?)"
                params.append(store_slug)

            sql += " LIMIT 1"

            account = con.execute(sql, tuple(params)).fetchone()

            if account is None:
                return jsonify({"ok": False, "error": "Invalid customer owner login."}), 401

            account_data = dict(account)

            if int(account_data.get("active") or 0) != 1:
                return jsonify({"ok": False, "error": "Customer owner account is disabled."}), 403

            if str(account_data.get("store_status") or "active").lower() != "active":
                return jsonify({"ok": False, "error": "Customer store is not active."}), 403

            if not customer_password_matches(
                password,
                str(account_data.get("password_salt") or ""),
                str(account_data.get("password_hash") or ""),
            ):
                return jsonify({"ok": False, "error": "Invalid customer owner login."}), 401

            token = "wolf_customer_" + secrets.token_urlsafe(32)
            token_hash = customer_token_digest(token)
            updated_at = now_iso()

            con.execute(
                """
                UPDATE customer_accounts
                SET token_hash = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    token_hash,
                    updated_at,
                    account_data["id"],
                ),
            )
            con.commit()

            return jsonify(
                {
                    "ok": True,
                    "token": token,
                    "role": "customer_owner",
                    "owner": {
                        "account_id": account_data["id"],
                        "display_name": account_data.get("display_name") or "Store Owner",
                        "email": account_data.get("email") or owner_email,
                    },
                    "store": {
                        "id": account_data["store_id"],
                        "slug": account_data["store_slug"],
                        "name": account_data["store_name"],
                        "brand": account_data.get("brand") or account_data["store_name"],
                        "system": account_data.get("system") or SYSTEM,
                        "plan": account_data.get("plan") or "starter",
                    },
                }
            )
        finally:
            con.close()

    @app.post("/api/customer-owner/logout")
    def customer_owner_logout():
        ok, error = require_customer_owner()
        if not ok:
            return error

        context = customer_owner_context() or {}
        con = connect(app)

        try:
            con.execute(
                """
                UPDATE customer_accounts
                SET token_hash = '', updated_at = ?
                WHERE id = ?
                """,
                (
                    now_iso(),
                    context.get("account_id"),
                ),
            )
            con.commit()
            return jsonify({"ok": True})
        finally:
            con.close()

    @app.get("/api/customer-owner/session")
    def customer_owner_session():
        ok, error = require_customer_owner()
        if not ok:
            return error

        context = customer_owner_context() or {}
        return jsonify({"ok": True, "session": context})

    @app.get("/api/customer-owner/store")
    def customer_owner_store():
        ok, error = require_customer_owner()
        if not ok:
            return error

        context = customer_owner_context() or {}
        return jsonify(
            {
                "ok": True,
                "store": {
                    "id": context.get("store_id"),
                    "slug": context.get("store_slug"),
                    "name": context.get("store_name"),
                    "brand": context.get("brand"),
                    "system": context.get("system"),
                    "plan": context.get("plan"),
                    "status": context.get("store_status"),
                },
            }
        )

    @app.get("/api/customer-owner/orders")
    def customer_owner_orders():
        ok, error = require_customer_owner()
        if not ok:
            return error

        context = customer_owner_context() or {}
        con = connect(app)

        try:
            rows = con.execute(
                """
                SELECT
                    o.*,
                    COALESCE(p.payment_plan, 'full') AS payment_plan,
                    COALESCE(p.deposit_percent, 100) AS deposit_percent,
                    COALESCE(p.amount_due_now_cents, o.total_cents) AS amount_due_now_cents,
                    COALESCE(
                        p.amount_paid_cents,
                        CASE
                            WHEN LOWER(COALESCE(o.payment_status, 'unpaid')) = 'paid'
                            THEN o.total_cents
                            ELSE 0
                        END
                    ) AS amount_paid_cents,
                    COALESCE(
                        p.balance_due_cents,
                        CASE
                            WHEN LOWER(COALESCE(o.payment_status, 'unpaid')) = 'paid'
                            THEN 0
                            ELSE o.total_cents
                        END
                    ) AS balance_due_cents,
                    COALESCE(
                        p.payment_terms,
                        'The store owner provides accepted payment instructions directly.'
                    ) AS payment_terms
                FROM orders AS o
                LEFT JOIN order_payment_plans AS p
                    ON p.order_id = o.id
                WHERE o.store_id = ?
                ORDER BY o.created_at DESC
                LIMIT 250
                """,
                (context.get("store_id"),),
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "count": len(rows),
                    "orders": [dict(row) for row in rows],
                }
            )
        finally:
            con.close()

    @app.route("/api/customer-owner/products", methods=["GET", "POST"])
    def customer_owner_products():
        ok, error = require_customer_owner()
        if not ok:
            return error

        context = customer_owner_context() or {}
        store_id = str(context.get("store_id") or "")
        store_slug = str(context.get("store_slug") or "")
        con = connect(app)

        try:
            if request.method == "POST":
                payload = request.get_json(silent=True) or {}
                sku = str(payload.get("sku") or "").strip().upper()
                name = str(payload.get("name") or "").strip()
                category = str(payload.get("category") or "General").strip() or "General"
                description = str(payload.get("description") or "").strip()
                image_url = str(payload.get("image_url") or "").strip()

                try:
                    price_cents = int(payload.get("price_cents") or 0)
                except (TypeError, ValueError):
                    price_cents = 0

                try:
                    stock = int(payload.get("stock") or 0)
                except (TypeError, ValueError):
                    stock = 0

                if not sku:
                    return jsonify({"ok": False, "error": "SKU is required."}), 400

                if not name:
                    return jsonify({"ok": False, "error": "Product name is required."}), 400

                if price_cents < 0 or stock < 0:
                    return jsonify(
                        {
                            "ok": False,
                            "error": "Price and stock cannot be negative.",
                        }
                    ), 400

                duplicate = con.execute(
                    """
                    SELECT id
                    FROM products
                    WHERE store_id = ? AND sku = ?
                    LIMIT 1
                    """,
                    (store_id, sku),
                ).fetchone()

                if duplicate is not None:
                    return jsonify(
                        {
                            "ok": False,
                            "error": f"SKU already exists in this store: {sku}",
                        }
                    ), 409

                base_id = customer_store_slug(sku or name) or "product"
                product_id = f"{store_slug}-{base_id}"

                existing_id = con.execute(
                    "SELECT id FROM products WHERE id = ? LIMIT 1",
                    (product_id,),
                ).fetchone()

                if existing_id is not None:
                    product_id = f"{product_id}-{secrets.token_hex(3)}"

                created_at = now_iso()

                con.execute(
                    """
                    INSERT INTO products (
                        id,
                        store_id,
                        store_slug,
                        sku,
                        name,
                        category,
                        description,
                        price_cents,
                        stock,
                        image_url,
                        created_at,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        product_id,
                        store_id,
                        store_slug,
                        sku,
                        name,
                        category,
                        description,
                        price_cents,
                        stock,
                        image_url,
                        created_at,
                        created_at,
                    ),
                )
                con.commit()

                row = con.execute(
                    """
                    SELECT
                        id,
                        store_id,
                        store_slug,
                        sku,
                        name,
                        category,
                        description,
                        price_cents,
                        stock,
                        image_url,
                        updated_at
                    FROM products
                    WHERE id = ?
                    LIMIT 1
                    """,
                    (product_id,),
                ).fetchone()

                return jsonify(
                    {
                        "ok": True,
                        "product": product_dict(row),
                    }
                ), 201

            rows = con.execute(
                """
                SELECT
                    id,
                    store_id,
                    store_slug,
                    sku,
                    name,
                    category,
                    description,
                    price_cents,
                    stock,
                    image_url,
                    updated_at
                FROM products
                WHERE store_id = ?
                ORDER BY category, name
                """,
                (store_id,),
            ).fetchall()

            products = [product_dict(row) for row in rows]
            return jsonify(
                {
                    "ok": True,
                    "count": len(products),
                    "products": products,
                }
            )
        finally:
            con.close()

    # WOLF_OS_CUSTOMER_PAYMENT_FREEDOM_ORDER_FEED_V1
    @app.get("/api/customer-owner/payment-freedom")
    def customer_owner_payment_freedom():
        ok, error = require_customer_owner()

        if not ok:
            return error

        context = customer_owner_context() or {}
        con = connect(app)

        try:
            rows = con.execute(
                """
                SELECT
                    o.id AS order_id,
                    o.store_id,
                    o.store_slug,
                    o.buyer_name,
                    o.buyer_email,
                    o.total_cents,
                    o.created_at,

                    COALESCE(
                        NULLIF(r.payment_status, ''),
                        NULLIF(o.payment_status, ''),
                        'unpaid'
                    ) AS payment_status,

                    COALESCE(
                        NULLIF(r.payment_method, ''),
                        'manual'
                    ) AS payment_method,

                    COALESCE(
                        NULLIF(r.provider, ''),
                        'owner_directed'
                    ) AS provider,

                    COALESCE(r.payment_link, '') AS payment_link,
                    COALESCE(r.payment_reference, '') AS payment_reference,
                    COALESCE(r.amount_cents, 0) AS amount_cents,
                    COALESCE(r.note, '') AS note,

                    COALESCE(
                        p.payment_plan,
                        'full'
                    ) AS payment_plan,

                    COALESCE(
                        p.deposit_percent,
                        100
                    ) AS deposit_percent,

                    COALESCE(
                        p.amount_due_now_cents,
                        o.total_cents
                    ) AS amount_due_now_cents,

                    COALESCE(
                        p.amount_paid_cents,
                        CASE
                            WHEN LOWER(
                                COALESCE(o.payment_status, 'unpaid')
                            ) = 'paid'
                            THEN o.total_cents
                            ELSE 0
                        END
                    ) AS amount_paid_cents,

                    COALESCE(
                        p.balance_due_cents,
                        CASE
                            WHEN LOWER(
                                COALESCE(o.payment_status, 'unpaid')
                            ) = 'paid'
                            THEN 0
                            ELSE o.total_cents
                        END
                    ) AS balance_due_cents,

                    COALESCE(
                        p.payment_terms,
                        'The store owner provides accepted payment instructions directly.'
                    ) AS payment_terms,

                    COALESCE(
                        r.updated_at,
                        o.created_at
                    ) AS updated_at,

                    CASE
                        WHEN r.order_id IS NULL THEN 0
                        ELSE 1
                    END AS record_saved

                FROM orders AS o

                LEFT JOIN payment_freedom_records AS r
                    ON r.order_id = o.id

                LEFT JOIN order_payment_plans AS p
                    ON p.order_id = o.id

                WHERE o.store_id = ?

                ORDER BY
                    COALESCE(r.updated_at, o.created_at) DESC

                LIMIT 250
                """,
                (context.get("store_id"),),
            ).fetchall()

            records = [dict(row) for row in rows]

            return jsonify(
                {
                    "ok": True,
                    "count": len(records),

                    # Existing portal compatibility.
                    "records": records,

                    # Explicit API name retained for other clients.
                    "payment_records": records,
                }
            )
        finally:
            con.close()

    @app.put("/api/customer-owner/payment-freedom/<order_id>")
    def customer_owner_update_payment_freedom(order_id: str):
        ok, error = require_customer_owner()
        if not ok:
            return error

        context = customer_owner_context() or {}
        payload = request.get_json(silent=True) or {}
        payment_status = str(
            payload.get("payment_status") or "unpaid"
        ).strip().lower()
        allowed_statuses = {
            "unpaid",
            "deposit_due",
            "deposit_paid",
            "partially_paid",
            "paid",
            "refunded",
            "cancelled",
        }

        if payment_status not in allowed_statuses:
            return jsonify(
                {
                    "ok": False,
                    "error": "Unsupported payment status.",
                }
            ), 400

        payment_method = str(payload.get("payment_method") or "manual").strip()[:80]
        provider = str(payload.get("provider") or "owner_directed").strip()[:80]
        payment_link = str(payload.get("payment_link") or "").strip()[:1000]
        payment_reference = str(payload.get("payment_reference") or "").strip()[:250]
        note = str(payload.get("note") or "").strip()[:2000]

        con = connect(app)

        try:


            # WOLF_OS_V3_LEGACY_LOCK_V1
            if con.engine == "sqlite":
                con.execute("BEGIN IMMEDIATE")

            order = con.execute(
                """
                SELECT *
                FROM orders
                WHERE id = ? AND store_id = ?
                LIMIT 1
                """ + (" FOR UPDATE" if con.engine == "postgresql" else ""),
                (
                    order_id,
                    context.get("store_id"),
                ),
            ).fetchone()

            if order is None:
                con.rollback()
                return jsonify({"ok": False, "error": "Order not found."}), 404

            from .payment_protection_v3 import (
                require_legacy_payment_write_allowed,
                V3PaymentProtected,
            )

            try:
                require_legacy_payment_write_allowed(con, order_id)
            except V3PaymentProtected as exc:
                con.rollback()
                return jsonify({
                    "ok": False,
                    "error": str(exc),
                }), 409

            try:
                amount_cents = int(
                    payload.get("amount_cents")
                    if payload.get("amount_cents") is not None
                    else order["total_cents"]
                )
            except (TypeError, ValueError):
                con.rollback()
                return jsonify(
                    {
                        "ok": False,
                        "error": "amount_cents must be a whole number.",
                    }
                ), 400

            amount_cents = max(0, amount_cents)

            con.execute(
                """
                UPDATE orders
                SET payment_status = ?
                WHERE id = ? AND store_id = ?
                """,
                (
                    payment_status,
                    order_id,
                    context.get("store_id"),
                ),
            )

            existing = con.execute(
                """
                SELECT order_id
                FROM payment_freedom_records
                WHERE order_id = ?
                LIMIT 1
                """,
                (order_id,),
            ).fetchone()

            if existing is None:
                con.execute(
                    """
                    INSERT INTO payment_freedom_records (
                        order_id,
                        payment_status,
                        payment_method,
                        provider,
                        payment_link,
                        payment_reference,
                        amount_cents,
                        note,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                    """,
                    (
                        order_id,
                        payment_status,
                        payment_method,
                        provider,
                        payment_link,
                        payment_reference,
                        amount_cents,
                        note,
                    ),
                )
            else:
                con.execute(
                    """
                    UPDATE payment_freedom_records
                    SET
                        payment_status = ?,
                        payment_method = ?,
                        provider = ?,
                        payment_link = ?,
                        payment_reference = ?,
                        amount_cents = ?,
                        note = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE order_id = ?
                    """,
                    (
                        payment_status,
                        payment_method,
                        provider,
                        payment_link,
                        payment_reference,
                        amount_cents,
                        note,
                        order_id,
                    ),
                )

            total_cents = int(order["total_cents"] or 0)
            amount_paid_cents = (
                total_cents
                if payment_status == "paid"
                else amount_cents
                if payment_status in {"deposit_paid", "partially_paid"}
                else 0
            )
            balance_due_cents = max(0, total_cents - amount_paid_cents)

            con.execute(
                """
                UPDATE order_payment_plans
                SET
                    amount_paid_cents = ?,
                    balance_due_cents = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE order_id = ?
                """,
                (
                    amount_paid_cents,
                    balance_due_cents,
                    order_id,
                ),
            )

            con.commit()

            record = con.execute(
                """
                SELECT *
                FROM payment_freedom_records
                WHERE order_id = ?
                LIMIT 1
                """,
                (order_id,),
            ).fetchone()

            return jsonify(
                {
                    "ok": True,
                    "payment": dict(record),
                    "payment_status": payment_status,
                    "amount_paid_cents": amount_paid_cents,
                    "balance_due_cents": balance_due_cents,
                }
            )
        except Exception as exc:
            con.rollback()
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Customer payment update failed: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                }
            ), 500
        finally:
            con.close()

    @app.get("/api/owner/orders")
    def owner_orders():
        ok, error = require_owner()
        if not ok:
            return error

        con = connect(app)
        try:
            rows = con.execute(
                """
                SELECT
                    o.*,
                    COALESCE(p.payment_plan, 'full') AS payment_plan,
                    COALESCE(p.deposit_percent, 100) AS deposit_percent,
                    COALESCE(
                        p.amount_due_now_cents,
                        o.total_cents
                    ) AS amount_due_now_cents,
                    COALESCE(
                        p.amount_paid_cents,
                        CASE
                            WHEN LOWER(COALESCE(o.payment_status, 'unpaid')) = 'paid'
                            THEN o.total_cents
                            ELSE 0
                        END
                    ) AS amount_paid_cents,
                    COALESCE(
                        p.balance_due_cents,
                        CASE
                            WHEN LOWER(COALESCE(o.payment_status, 'unpaid')) = 'paid'
                            THEN 0
                            ELSE o.total_cents
                        END
                    ) AS balance_due_cents,
                    COALESCE(
                        p.payment_terms,
                        'Andrew provides accepted payment instructions directly.'
                    ) AS payment_terms
                FROM orders AS o
                LEFT JOIN order_payment_plans AS p
                    ON p.order_id = o.id
                ORDER BY o.created_at DESC
                LIMIT 100
                """
            ).fetchall()
            return jsonify({"ok": True, "count": len(rows), "orders": [dict(row) for row in rows]})
        finally:
            con.close()

    # PAYMENT_FREEDOM_BACKEND_V1
    def ensure_payment_freedom_table(con):
        con.execute(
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
        con.commit()

    @app.get("/api/owner/payment-freedom")
    def owner_payment_freedom():
        ok, error = require_owner()

        if not ok:
            return error

        con = connect(app)

        try:
            ensure_payment_freedom_table(con)

            rows = con.execute(
                """
                SELECT *
                FROM payment_freedom_records
                ORDER BY updated_at DESC
                LIMIT 200
                """
            ).fetchall()

            return jsonify(
                {
                    "ok": True,
                    "count": len(rows),
                    "payments": [
                        dict(row)
                        for row in rows
                    ],
                }
            )
        finally:
            con.close()

    @app.put("/api/owner/orders/<order_id>/payment-status")
    def owner_update_order_payment_status(
        order_id: str
    ):
        ok, error = require_owner()

        if not ok:
            return error

        payload = request.get_json(
            silent=True
        )

        if not isinstance(payload, dict):
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "Request body must "
                        "be a JSON object."
                    ),
                }
            ), 400

        if "payment_status" not in payload:
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "payment_status is required."
                    ),
                }
            ), 400

        payment_status = str(
            payload["payment_status"]
            or ""
        ).strip().lower()

        allowed_statuses = {
            "unpaid",
            "pending",
            "deposit_due",
            "deposit_paid",
            "partially_paid",
            "paid",
            "refunded",
            "cancelled",
        }

        if payment_status not in allowed_statuses:
            return jsonify(
                {
                    "ok": False,
                    "error": (
                        "payment_status must be one of: "
                        + ", ".join(
                            sorted(allowed_statuses)
                        )
                        + "."
                    ),
                }
            ), 400

        con = connect(app)

        try:
            ensure_payment_freedom_table(con)

            # WOLF_OS_V3_LEGACY_LOCK_V1
            if con.engine == "sqlite":
                con.execute("BEGIN IMMEDIATE")
            elif con.engine == "postgresql":
                con.execute(
                    "SELECT id FROM orders WHERE id = ? FOR UPDATE",
                    (order_id,),
                ).fetchone()

            from .payment_protection_v3 import (
                require_legacy_payment_write_allowed,
                V3PaymentProtected,
            )

            try:
                require_legacy_payment_write_allowed(con, order_id)
            except V3PaymentProtected as exc:
                con.rollback()
                return jsonify({
                    "ok": False,
                    "error": str(exc),
                }), 409


            order = con.execute(
                """
                SELECT *
                FROM orders
                WHERE id = ?
                LIMIT 1
                """,
                (order_id,),
            ).fetchone()

            if order is None:
                con.rollback()
                return jsonify(
                    {
                        "ok": False,
                        "error": "Order not found.",
                    }
                ), 404

            existing = con.execute(
                """
                SELECT *
                FROM payment_freedom_records
                WHERE order_id = ?
                LIMIT 1
                """,
                (order_id,),
            ).fetchone()

            existing_data = (
                dict(existing)
                if existing is not None
                else {}
            )

            def payment_text(
                key: str,
                default: str,
                maximum: int
            ) -> str:
                value = str(
                    payload.get(
                        key,
                        existing_data.get(
                            key,
                            default
                        )
                    )
                    or ""
                ).strip()

                if len(value) > maximum:
                    raise ValueError(
                        f"{key} must be "
                        f"{maximum} characters or fewer."
                    )

                return value

            try:
                payment_method = payment_text(
                    "payment_method",
                    "manual",
                    120
                )
                provider = payment_text(
                    "provider",
                    "owner_directed",
                    120
                )
                payment_link = payment_text(
                    "payment_link",
                    "",
                    1000
                )
                payment_reference = payment_text(
                    "payment_reference",
                    "",
                    160
                )
                note = payment_text(
                    "note",
                    "",
                    1000
                )
            except ValueError as exc:
                con.rollback()
                return jsonify(
                    {
                        "ok": False,
                        "error": str(exc),
                    }
                ), 400

            if (
                payment_link
                and not payment_link.lower().startswith(
                    ("https://", "http://")
                )
            ):
                con.rollback()
                return jsonify(
                    {
                        "ok": False,
                        "error": (
                            "payment_link must start with "
                            "http:// or https://."
                        ),
                    }
                ), 400

            default_amount = (
                existing_data.get("amount_cents")
                if existing_data
                else order["total_cents"]
            )

            try:
                amount_cents = int(
                    payload.get(
                        "amount_cents",
                        default_amount or 0
                    )
                )
            except (
                TypeError,
                ValueError
            ):
                con.rollback()
                return jsonify(
                    {
                        "ok": False,
                        "error": (
                            "amount_cents must be "
                            "a whole number."
                        ),
                    }
                ), 400

            if amount_cents < 0:
                con.rollback()
                return jsonify(
                    {
                        "ok": False,
                        "error": (
                            "amount_cents cannot "
                            "be negative."
                        ),
                    }
                ), 400

            previous_status = str(
                order["payment_status"]
                or "unpaid"
            ).strip().lower()

            if previous_status != payment_status:
                con.execute(
                    """
                    UPDATE orders
                    SET payment_status = ?
                    WHERE id = ?
                    """,
                    (
                        payment_status,
                        order_id,
                    ),
                )

            # PAYMENT_FREEDOM_PLAN_SYNC_V2
            total_cents = int(order["total_cents"] or 0)

            if payment_status == "paid":
                plan_amount_paid_cents = total_cents
                plan_balance_due_cents = 0
            else:
                plan_amount_paid_cents = 0
                plan_balance_due_cents = total_cents

            existing_plan = con.execute(
                """
                SELECT order_id
                FROM order_payment_plans
                WHERE order_id = ?
                LIMIT 1
                """,
                (order_id,),
            ).fetchone()

            if existing_plan:
                con.execute(
                    """
                    UPDATE order_payment_plans
                    SET amount_paid_cents = ?,
                        balance_due_cents = ?,
                        updated_at = ?
                    WHERE order_id = ?
                    """,
                    (
                        plan_amount_paid_cents,
                        plan_balance_due_cents,
                        now_iso(),
                        order_id,
                    ),
                )
            else:
                timestamp = now_iso()
                con.execute(
                    """
                    INSERT INTO order_payment_plans (
                        order_id,
                        payment_plan,
                        deposit_percent,
                        amount_due_now_cents,
                        amount_paid_cents,
                        balance_due_cents,
                        payment_terms,
                        created_at,
                        updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order_id,
                        "full",
                        100,
                        total_cents,
                        plan_amount_paid_cents,
                        plan_balance_due_cents,
                        (
                            "Andrew provides accepted payment "
                            "instructions directly."
                        ),
                        timestamp,
                        timestamp,
                    ),
                )

            con.execute(
                """
                INSERT INTO payment_freedom_records (
                    order_id,
                    payment_status,
                    payment_method,
                    provider,
                    payment_link,
                    payment_reference,
                    amount_cents,
                    note,
                    updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(order_id)
                DO UPDATE SET
                    payment_status = excluded.payment_status,
                    payment_method = excluded.payment_method,
                    provider = excluded.provider,
                    payment_link = excluded.payment_link,
                    payment_reference = excluded.payment_reference,
                    amount_cents = excluded.amount_cents,
                    note = excluded.note,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (
                    order_id,
                    payment_status,
                    payment_method,
                    provider,
                    payment_link,
                    payment_reference,
                    amount_cents,
                    note,
                ),
            )

            con.commit()

            updated_order = con.execute(
                """
                SELECT *
                FROM orders
                WHERE id = ?
                LIMIT 1
                """,
                (order_id,),
            ).fetchone()

            payment_record = con.execute(
                """
                SELECT *
                FROM payment_freedom_records
                WHERE order_id = ?
                LIMIT 1
                """,
                (order_id,),
            ).fetchone()

            return jsonify(
                {
                    "ok": True,
                    "changed": (
                        previous_status
                        != payment_status
                    ),
                    "previous_payment_status": (
                        previous_status
                    ),
                    "payment_status": (
                        payment_status
                    ),
                    "order": dict(
                        updated_order
                    ),
                    "payment": dict(
                        payment_record
                    ),
                }
            )
        finally:
            con.close()


    @app.route("/api/owner/products", methods=["GET", "POST"])
    def owner_products():
        ok, error = require_owner()
        if not ok:
            return error

        con = connect(app)
        try:
            if request.method == "POST":
                payload = request.get_json(silent=True) or {}

                sku = str(payload.get("sku") or "").strip().upper()
                name = str(payload.get("name") or "").strip()
                category = str(payload.get("category") or "General").strip() or "General"
                description = str(payload.get("description") or "").strip()
                image_url = str(payload.get("image_url") or "").strip()

                try:
                    price_cents = int(payload.get("price_cents") or 0)
                except (TypeError, ValueError):
                    price_cents = 0

                try:
                    stock = int(payload.get("stock") or 0)
                except (TypeError, ValueError):
                    stock = 0

                if not sku:
                    return jsonify({"ok": False, "error": "SKU is required."}), 400

                if not name:
                    return jsonify({"ok": False, "error": "Product name is required."}), 400

                if price_cents < 0:
                    return jsonify({"ok": False, "error": "Price cannot be negative."}), 400

                if stock < 0:
                    return jsonify({"ok": False, "error": "Stock cannot be negative."}), 400

                store = con.execute(
                    "SELECT id, slug FROM stores WHERE slug = ? LIMIT 1",
                    ("demo",),
                ).fetchone()

                if not store:
                    return jsonify({"ok": False, "error": "Demo store not found."}), 404

                duplicate = con.execute(
                    "SELECT id FROM products WHERE store_id = ? AND sku = ? LIMIT 1",
                    (store["id"], sku),
                ).fetchone()

                if duplicate:
                    return jsonify({"ok": False, "error": f"SKU already exists: {sku}"}), 409

                base_id = "".join(
                    ch.lower() if ch.isalnum() else "-"
                    for ch in (sku or name)
                ).strip("-")

                product_id = base_id or f"product-{secrets.token_hex(4)}"

                existing_id = con.execute(
                    "SELECT id FROM products WHERE id = ? LIMIT 1",
                    (product_id,),
                ).fetchone()

                if existing_id:
                    product_id = f"{product_id}-{secrets.token_hex(3)}"

                created_at = now_iso()

                con.execute(
                    """
                    INSERT INTO products (
                        id, store_id, store_slug, sku, name, category, description,
                        price_cents, stock, image_url, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        product_id,
                        store["id"],
                        store["slug"],
                        sku,
                        name,
                        category,
                        description,
                        price_cents,
                        stock,
                        image_url,
                        created_at,
                        created_at,
                    ),
                )

                con.commit()

                row = con.execute(
                    """
                    SELECT id, store_id, sku, name, category, description, price_cents, stock, image_url, updated_at
                    FROM products
                    WHERE id = ?
                    LIMIT 1
                    """,
                    (product_id,),
                ).fetchone()

                return jsonify({"ok": True, "product": product_dict(row)}), 201

            rows = con.execute(
                """
                SELECT id, store_id, sku, name, category, description, price_cents, stock, image_url, updated_at
                FROM products
                ORDER BY category, name
                """
            ).fetchall()
            products = [product_dict(row) for row in rows]
            return jsonify({"ok": True, "count": len(products), "products": products})
        finally:
            con.close()


    from .routes.analytics import analytics_bp, init_analytics_db

    with app.app_context():
        init_analytics_db()

    app.register_blueprint(analytics_bp)

    return app





