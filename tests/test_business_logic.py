import sqlite3

import pytest

from app.db import connect, init_db
from app.fifo import InsufficientStockError, rebuild_fifo
from app.reports import get_dashboard, get_inventory, get_sale_detail


@pytest.fixture
def connection():
    db = connect(":memory:")
    init_db(db)
    yield db
    db.close()


def test_fifo_consumes_multiple_receipts_and_calculates_inventory(connection):
    sale = get_sale_detail(connection, 1)

    assert sale["sale"]["cogs_kopecks"] == 180_000
    assert sale["sale"]["marketplace_product_external_id"] == "OZ-A-001"
    assert [(item["receipt_id"], item["quantity"]) for item in sale["allocations"]] == [
        (1, 1),
        (2, 1),
    ]

    inventory = {item["product_name"]: item for item in get_inventory(connection, "2026-12-31")}
    assert inventory["Товар А"]["quantity"] == 1
    assert inventory["Товар А"]["value_kopecks"] == 100_000
    assert inventory["Товар Б"]["quantity"] == 3
    assert inventory["Товар Б"]["value_kopecks"] == 180_000


def test_dashboard_calculates_profit_expenses_and_marketplaces(connection):
    dashboard = get_dashboard(connection, "2026-12-01", "2026-12-31")
    totals = dashboard["totals"]

    assert totals["revenue_kopecks"] == 690_000
    assert totals["cogs_kopecks"] == 400_000
    assert totals["commission_kopecks"] == 69_000
    assert totals["logistics_kopecks"] == 27_000
    assert totals["advertising_kopecks"] == 33_000
    assert totals["expenses_kopecks"] == 129_000
    assert totals["profit_kopecks"] == 161_000
    assert totals["margin_percent"] == 23.33
    assert totals["expense_ratio_percent"] == 18.7
    assert totals["inventory_value_kopecks"] == 280_000

    products = {item["label"]: item for item in dashboard["by_product"]}
    assert products["Товар А"]["profit_kopecks"] == 85_000
    assert products["Товар Б"]["profit_kopecks"] == 76_000

    marketplaces = {item["marketplace"]: item for item in dashboard["by_marketplace"]}
    assert marketplaces["Ozon"]["revenue_kopecks"] == 540_000
    assert marketplaces["Ozon"]["profit_kopecks"] == 141_000
    assert marketplaces["WB"]["revenue_kopecks"] == 150_000
    assert marketplaces["WB"]["profit_kopecks"] == 20_000


def test_backdated_sale_reallocates_fifo_and_rolls_back_stock_shortage(connection):
    with connection:
        cursor = connection.execute(
            """
            INSERT INTO sales
                (product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
            VALUES (1, 'Ozon', '2026-12-02', 1, 150000, 'backdated-sale')
            """
        )
        connection.execute(
            "INSERT INTO sale_expenses (sale_id) VALUES (?)",
            (cursor.lastrowid,),
        )
        rebuild_fifo(connection)

    backdated = get_sale_detail(connection, cursor.lastrowid)
    later_sale = get_sale_detail(connection, 1)
    assert backdated["sale"]["cogs_kopecks"] == 80_000
    assert later_sale["sale"]["cogs_kopecks"] == 200_000
    assert [(item["receipt_id"], item["quantity"]) for item in later_sale["allocations"]] == [(2, 2)]

    early_period = get_dashboard(connection, "2026-12-01", "2026-12-04")
    assert early_period["totals"]["revenue_kopecks"] == 150_000
    assert early_period["totals"]["profit_kopecks"] == 70_000
    assert early_period["totals"]["inventory_value_kopecks"] == 600_000

    full_period = get_dashboard(connection, "2026-12-01", "2026-12-31")
    assert full_period["totals"]["cogs_kopecks"] == 500_000
    assert full_period["totals"]["profit_kopecks"] == 211_000
    assert full_period["totals"]["inventory_value_kopecks"] == 180_000

    sales_before = connection.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
    with pytest.raises(InsufficientStockError):
        with connection:
            connection.execute(
                """
                INSERT INTO sales
                    (product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
                VALUES (1, 'Ozon', '2026-12-01', 5, 150000, 'oversell')
                """
            )
            rebuild_fifo(connection)

    assert connection.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == sales_before
    assert get_sale_detail(connection, 1)["sale"]["cogs_kopecks"] == 200_000

    with connection:
        for marketplace in ("Ozon", "WB"):
            connection.execute(
                """
                INSERT INTO sales
                    (product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
                VALUES (2, ?, '2026-12-08', 1, 120000, 'shared-order-id')
                """,
                (marketplace,),
            )
        rebuild_fifo(connection)

    assert connection.execute(
        "SELECT COUNT(*) FROM sales WHERE external_id = 'shared-order-id'"
    ).fetchone()[0] == 2

    with pytest.raises(sqlite3.IntegrityError):
        with connection:
            connection.execute(
                """
                INSERT INTO sales
                    (product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
                VALUES (2, 'Ozon', '2026-12-09', 1, 120000, 'shared-order-id')
                """
            )


def test_multi_item_posting_shares_external_id_across_products(connection):
    with connection:
        for product_id in (1, 2):
            connection.execute(
                """
                INSERT INTO sales
                    (product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
                VALUES (?, 'Ozon', '2026-12-09', 1, 150000, 'ozon-posting-42')
                """,
                (product_id,),
            )
        rebuild_fifo(connection)

    assert connection.execute(
        """
        SELECT COUNT(*) FROM sales
        WHERE marketplace = 'Ozon' AND external_id = 'ozon-posting-42'
        """
    ).fetchone()[0] == 2


def test_marketplace_lookup_rejects_unknown_code(connection):
    codes = {row["code"] for row in connection.execute("SELECT code FROM marketplaces")}
    assert codes == {"Ozon", "WB"}

    with pytest.raises(sqlite3.IntegrityError):
        with connection:
            connection.execute(
                """
                INSERT INTO sales
                    (product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
                VALUES (2, 'YandexMarket', '2026-12-09', 1, 150000, 'unknown-marketplace')
                """
            )


def test_file_database_switches_to_wal(tmp_path):
    database = connect(tmp_path / "wal.db")
    try:
        init_db(database, seed=False)
        assert database.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        database.close()
