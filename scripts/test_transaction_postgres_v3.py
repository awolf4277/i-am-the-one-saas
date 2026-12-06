import ast
import getpass
import uuid

from pathlib import Path
from urllib.parse import quote

import psycopg

from psycopg import sql
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]

SOURCE = ROOT / "scripts" / "test_transaction_api_v3.py"

if not SOURCE.is_file():
    raise RuntimeError("Certified SQLite API suite missing.")

source = SOURCE.read_text(encoding="utf-8-sig")


def replace_once(text, old, new):

    if text.count(old) != 1:
        raise RuntimeError(
            f"Source anchor mismatch: {old}"
        )

    return text.replace(old, new, 1)


old = '''    columns = db.execute(
        f"PRAGMA table_info({table})"
    ).fetchall()'''

new = '''    columns = db.execute(
        """
        SELECT
            column_name AS name,
            data_type AS type,
            column_default AS dflt_value,
            CASE
                WHEN is_nullable = 'NO' THEN 1
                ELSE 0
            END AS "notnull",
            CASE
                WHEN is_identity = 'YES' THEN 1
                ELSE 0
            END AS pk
        FROM information_schema.columns
        WHERE table_schema = current_schema()
          AND table_name = ?
        ORDER BY ordinal_position
        """,
        (table,),
    ).fetchall()'''

source = replace_once(source, old, new)

source = replace_once(
    source,
    'elif "INT" in kind or "REAL" in kind:',
    'elif any(t in kind for t in '
    '("INT", "REAL", "NUMERIC", "DOUBLE", "DECIMAL")):',
)

source = replace_once(
    source,
    'elif "BLOB" in kind:',
    'elif "BLOB" in kind or "BYTEA" in kind:',
)

source = replace_once(
    source,
    'os.environ["DATABASE_URL"] = ""',
    'os.environ["DATABASE_URL"] = PG_TEST_DSN',
)

source = replace_once(
    source,
    'assert app.config["DATABASE_ENGINE"] == "sqlite"',
    'assert app.config["DATABASE_ENGINE"] == "postgresql"',
)

source = replace_once(
    source,
    '    assert str(app.config["DB_PATH"]) == expected_path',
    '''    isolation_connection = connect_database(app)

    try:

        identity = isolation_connection.execute(
            """
            SELECT
                current_database() AS database,
                current_schema() AS schema
            """
        ).fetchone()

        assert identity["database"] == PG_TEST_DATABASE
        assert identity["schema"] == "public"

    finally:
        isolation_connection.close()

    print("PASS: Dedicated PostgreSQL database verified")''',
)

source = replace_once(
    source,
    'print("PASS: Temporary SQLite isolation verified")',
    'print("PASS: PostgreSQL application engine verified")',
)

source = replace_once(
    source,
    "TEMPORARY TEST DATABASE REMOVED",
    "TEMPORARY LOCAL WORK DIRECTORY REMOVED",
)

ast.parse(source)

compiled = compile(
    source,
    str(SOURCE),
    "exec",
)

print("=" * 65)
print("WOLF OS V3 - POSTGRESQL AUTHENTICATED API")
print("=" * 65)

print("PASS: Certified fixture adaptation")
print("PASS: Adapted Python syntax")

password = getpass.getpass(
    "PostgreSQL laboratory password: "
)

base = {
    "host": "127.0.0.1",
    "port": 55432,
    "dbname": "wolf_v3_test",
    "user": "wolf_lab_admin",
    "password": password,
    "connect_timeout": 15,
}

admin = psycopg.connect(
    **base,
    autocommit=True,
    row_factory=dict_row,
)

database = "wolf_api_cert_" + uuid.uuid4().hex

created = False

try:

    identity = admin.execute(
        """
        SELECT
            current_database() AS database,
            current_user AS operator,
            host(inet_server_addr()) AS host,
            inet_server_port() AS port,
            current_setting('data_directory') AS directory
        """
    ).fetchone()

    assert identity["database"] == "wolf_v3_test"
    assert identity["operator"] == "wolf_lab_admin"
    assert identity["host"] == "127.0.0.1"
    assert identity["port"] == 55432

    directory = (
        identity["directory"]
        .replace("\\", "/")
        .rstrip("/")
        .lower()
    )

    assert directory == "x:/wolf-postgres-lab/data"

    print("PASS: PostgreSQL laboratory identity verified")

    admin.execute(
        sql.SQL(
            "CREATE DATABASE {} TEMPLATE template0"
        ).format(
            sql.Identifier(database)
        )
    )

    created = True

    print("PASS: Dedicated test database created")
    print("TEST DATABASE:", database)

    test_dsn = (
        "postgresql://wolf_lab_admin:"
        + quote(password, safe="")
        + "@127.0.0.1:55432/"
        + database
        + "?connect_timeout=15"
    )

    test_config = dict(base)
    test_config["dbname"] = database

    with psycopg.connect(
        **test_config,
        row_factory=dict_row,
    ) as probe:

        row = probe.execute(
            "SELECT current_database() AS database"
        ).fetchone()

        assert row["database"] == database

    print("PASS: Disposable database connection verified")

    test_env = {
        "__name__": "__main__",
        "__file__": str(SOURCE),
        "PG_TEST_DSN": test_dsn,
        "PG_TEST_DATABASE": database,
    }

    print()
    print("=== EXECUTE CERTIFIED API ASSERTIONS ===")

    exec(compiled, test_env)

    assert test_env["passed"] == 33

finally:

    try:

        if created:

            admin.execute(
                sql.SQL(
                    "DROP DATABASE {} WITH (FORCE)"
                ).format(
                    sql.Identifier(database)
                )
            )

            print("PASS: Dedicated test database removed")

    finally:
        admin.close()

print("=" * 65)
print("POSTGRESQL AUTHENTICATED API CERTIFICATION: PASS")
print("=" * 65)
