import os
import sqlite3
from pathlib import Path

from app.fifo import rebuild_fifo

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT_DIR / "data" / "expim.db"
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def database_path() -> Path:
    return Path(os.environ.get("EXPIM_DB", DEFAULT_DB_PATH))


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db_path = path if path is not None else database_path()
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(db_path), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    if str(db_path) != ":memory:":
        # WAL снижает вероятность блокировок при параллельных чтениях и записи.
        connection.execute("PRAGMA journal_mode = WAL")
    return connection


def init_db(connection: sqlite3.Connection, seed: bool = True) -> None:
    connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    ensure_marketplaces(connection)
    if seed and connection.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
        seed_demo(connection)
    with connection:
        rebuild_fifo(connection)


def ensure_marketplaces(connection: sqlite3.Connection) -> None:
    """Справочник площадок пополняется идемпотентно, в том числе для уже существующих БД."""
    with connection:
        connection.executemany(
            "INSERT OR IGNORE INTO marketplaces (code, title) VALUES (?, ?)",
            [("Ozon", "Ozon"), ("WB", "Wildberries")],
        )
        # Площадки, уже встречающиеся в данных, но отсутствующие в справочнике.
        connection.execute(
            """
            INSERT OR IGNORE INTO marketplaces (code, title)
            SELECT DISTINCT marketplace, marketplace FROM sales
            """
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO marketplaces (code, title)
            SELECT DISTINCT marketplace, marketplace FROM marketplace_products
            """
        )


def seed_demo(connection: sqlite3.Connection) -> None:
    with connection:
        connection.executemany(
            "INSERT INTO products (id, sku, name) VALUES (?, ?, ?)",
            [(1, "A-001", "Товар А"), (2, "B-001", "Товар Б")],
        )
        connection.executemany(
            """
            INSERT INTO marketplace_products (product_id, marketplace, external_id)
            VALUES (?, ?, ?)
            """,
            [
                (1, "Ozon", "OZ-A-001"),
                (1, "WB", "WB-A-001"),
                (2, "Ozon", "OZ-B-001"),
                (2, "WB", "WB-B-001"),
            ],
        )
        connection.executemany(
            """
            INSERT INTO receipts
                (id, product_id, received_on, quantity, unit_cost_kopecks, external_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (1, 1, "2026-12-01", 1, 80_000, "demo-receipt-1"),
                (2, 1, "2026-12-03", 3, 100_000, "demo-receipt-2"),
                (3, 2, "2026-12-04", 5, 60_000, "demo-receipt-3"),
            ],
        )
        connection.executemany(
            """
            INSERT INTO sales
                (id, product_id, marketplace_product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
            VALUES (
                ?, ?, (
                    SELECT id FROM marketplace_products
                    WHERE product_id = ? AND marketplace = ? AND external_id = ?
                ), ?, ?, ?, ?, ?
            )
            """,
            [
                (1, 1, 1, "Ozon", "OZ-A-001", "Ozon", "2026-12-05", 2, 150_000, "demo-sale-1"),
                (2, 1, 1, "WB", "WB-A-001", "WB", "2026-12-06", 1, 150_000, "demo-sale-2"),
                (3, 2, 2, "Ozon", "OZ-B-001", "Ozon", "2026-12-07", 2, 120_000, "demo-sale-3"),
            ],
        )
        connection.executemany(
            """
            INSERT INTO sale_expenses
                (sale_id, commission_kopecks, logistics_kopecks, advertising_kopecks)
            VALUES (?, ?, ?, ?)
            """,
            [
                (1, 30_000, 10_000, 15_000),
                (2, 15_000, 5_000, 10_000),
                (3, 24_000, 12_000, 8_000),
            ],
        )


def reset_database(path: str | Path | None = None) -> None:
    db_path = Path(path) if path is not None else database_path()
    connection = connect(db_path)
    try:
        connection.executescript(
            """
            DROP TABLE IF EXISTS fifo_allocations;
            DROP TABLE IF EXISTS sale_expenses;
            DROP TABLE IF EXISTS sales;
            DROP TABLE IF EXISTS receipts;
            DROP TABLE IF EXISTS marketplace_products;
            DROP TABLE IF EXISTS products;
            DROP TABLE IF EXISTS marketplaces;
            """
        )
        init_db(connection)
    finally:
        connection.close()
