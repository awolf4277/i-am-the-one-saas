"""
WOLF OS V3 - Payment Protection Guard

Prevents legacy payment updates from overwriting
orders already managed by the V3 transaction ledger.

This module does not modify database records.
"""


class V3PaymentProtected(Exception):
    pass


def has_v3_payments(connection, order_id):
    """
    Return True when an order has V3 payment transactions.

    Supports SQLite and PostgreSQL through db_compat.
    """

    if not isinstance(order_id, str) or not order_id.strip():
        raise ValueError("Valid order ID required")

    columns = connection.execute(
        "PRAGMA table_info(payment_transactions_v3)"
    ).fetchall()

    # The V3 schema has not been installed yet.
    if not columns:
        return False

    row = connection.execute(
        """
        SELECT COUNT(*) AS payment_count
        FROM payment_transactions_v3
        WHERE order_id = ?
        """,
        (order_id.strip(),),
    ).fetchone()

    return int(row["payment_count"]) > 0


def require_legacy_payment_write_allowed(connection, order_id):
    """
    Raise an exception if V3 owns the payment history.
    """

    if has_v3_payments(connection, order_id):
        raise V3PaymentProtected(
            "This order is managed by WOLF OS V3. "
            "Use the V3 payment transaction service."
        )

    return True
