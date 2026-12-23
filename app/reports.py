import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

SALES_REPORT_SQL = """
WITH cogs AS (
    SELECT f.sale_id, SUM(f.quantity * f.unit_cost_kopecks) AS cogs_kopecks
    FROM fifo_allocations f
    JOIN sales filtered_sale ON filtered_sale.id = f.sale_id
    WHERE filtered_sale.sold_on BETWEEN :start AND :end
    GROUP BY f.sale_id
)
SELECT
    s.id,
    s.external_id,
    s.sold_on,
    s.product_id,
    p.name AS product_name,
    s.marketplace,
    mp.external_id AS marketplace_product_external_id,
    s.quantity,
    s.unit_price_kopecks,
    s.quantity * s.unit_price_kopecks AS revenue_kopecks,
    COALESCE(c.cogs_kopecks, 0) AS cogs_kopecks,
    COALESCE(e.commission_kopecks, 0) AS commission_kopecks,
    COALESCE(e.logistics_kopecks, 0) AS logistics_kopecks,
    COALESCE(e.advertising_kopecks, 0) AS advertising_kopecks
FROM sales s
JOIN products p ON p.id = s.product_id
LEFT JOIN marketplace_products mp ON mp.id = s.marketplace_product_id
LEFT JOIN cogs c ON c.sale_id = s.id
LEFT JOIN sale_expenses e ON e.sale_id = s.id
WHERE s.sold_on BETWEEN :start AND :end
ORDER BY s.sold_on DESC, s.id DESC
"""

INVENTORY_SQL = """
SELECT
    r.id AS receipt_id,
    r.product_id,
    p.name AS product_name,
    r.received_on,
    r.unit_cost_kopecks,
    r.quantity - COALESCE(
        SUM(CASE WHEN s.sold_on <= :end THEN f.quantity ELSE 0 END), 0
    ) AS remaining_quantity
FROM receipts r
JOIN products p ON p.id = r.product_id
LEFT JOIN fifo_allocations f ON f.receipt_id = r.id
LEFT JOIN sales s ON s.id = f.sale_id
WHERE r.received_on <= :end
GROUP BY r.id, r.product_id, p.name, r.received_on, r.unit_cost_kopecks, r.quantity
ORDER BY p.name, r.received_on, r.id
"""


def money_metrics() -> dict[str, int]:
    return {
        "quantity": 0,
        "revenue_kopecks": 0,
        "cogs_kopecks": 0,
        "commission_kopecks": 0,
        "logistics_kopecks": 0,
        "advertising_kopecks": 0,
        "expenses_kopecks": 0,
        "profit_kopecks": 0,
    }


def enrich_sale(row: sqlite3.Row) -> dict[str, Any]:
    sale = dict(row)
    sale["expenses_kopecks"] = (
        sale["commission_kopecks"]
        + sale["logistics_kopecks"]
        + sale["advertising_kopecks"]
    )
    sale["profit_kopecks"] = (
        sale["revenue_kopecks"] - sale["cogs_kopecks"] - sale["expenses_kopecks"]
    )
    return sale


def summarise(sales: list[dict[str, Any]]) -> dict[str, int | float | None]:
    totals: dict[str, int | float | None] = money_metrics()
    for sale in sales:
        for key in money_metrics():
            totals[key] += sale[key]
    revenue = totals["revenue_kopecks"]
    totals["margin_percent"] = (
        round(totals["profit_kopecks"] / revenue * 100, 2) if revenue else None
    )
    totals["expense_ratio_percent"] = (
        round(totals["expenses_kopecks"] / revenue * 100, 2) if revenue else None
    )
    return totals


def group_sales(sales: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sale in sales:
        grouped[sale[key]].append(sale)
    result = []
    for value, items in grouped.items():
        summary = summarise(items)
        if key == "product_id":
            summary.update({"product_id": value, "label": items[0]["product_name"]})
        else:
            summary.update({"marketplace": value, "label": value})
        result.append(summary)
    return sorted(result, key=lambda item: item["profit_kopecks"], reverse=True)


def get_sales(connection: sqlite3.Connection, start: str, end: str) -> list[dict[str, Any]]:
    rows = connection.execute(SALES_REPORT_SQL, {"start": start, "end": end}).fetchall()
    return [enrich_sale(row) for row in rows]


def daily_series(sales: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Дневная динамика показателей периода — база для графика «утреннего обзора»."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sale in sales:
        grouped[sale["sold_on"]].append(sale)
    return [{"date": sold_on, **summarise(items)} for sold_on, items in sorted(grouped.items())]


def previous_period(start: str, end: str) -> tuple[str, str]:
    """Предыдущий период той же длины, непосредственно предшествующий выбранному."""
    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end)
    span = (end_date - start_date).days
    previous_end = start_date - timedelta(days=1)
    previous_start = previous_end - timedelta(days=span)
    return previous_start.isoformat(), previous_end.isoformat()


def get_inventory(connection: sqlite3.Connection, end: str) -> list[dict[str, Any]]:
    rows = connection.execute(INVENTORY_SQL, {"end": end}).fetchall()
    products: dict[int, dict[str, Any]] = {}
    for row in rows:
        if row["remaining_quantity"] <= 0:
            continue
        product = products.setdefault(
            row["product_id"],
            {
                "product_id": row["product_id"],
                "product_name": row["product_name"],
                "quantity": 0,
                "value_kopecks": 0,
                "lots": [],
            },
        )
        value = row["remaining_quantity"] * row["unit_cost_kopecks"]
        product["quantity"] += row["remaining_quantity"]
        product["value_kopecks"] += value
        product["lots"].append(
            {
                "receipt_id": row["receipt_id"],
                "received_on": row["received_on"],
                "quantity": row["remaining_quantity"],
                "unit_cost_kopecks": row["unit_cost_kopecks"],
                "value_kopecks": value,
            }
        )
    return list(products.values())


def get_dashboard(connection: sqlite3.Connection, start: str, end: str) -> dict[str, Any]:
    sales = get_sales(connection, start, end)
    totals = summarise(sales)
    inventory = get_inventory(connection, end)

    days_in_period = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    sold_by_product: dict[int, int] = defaultdict(int)
    for sale in sales:
        sold_by_product[sale["product_id"]] += sale["quantity"]
    for item in inventory:
        sold = sold_by_product[item["product_id"]]
        # Дни запаса: на сколько хватит остатка при средней скорости продаж периода.
        if sold:
            raw_days = item["quantity"] * days_in_period / sold
            item["days_of_stock"] = int(
                Decimal(str(raw_days)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            )
        else:
            item["days_of_stock"] = None

    totals["inventory_quantity"] = sum(item["quantity"] for item in inventory)
    totals["inventory_value_kopecks"] = sum(item["value_kopecks"] for item in inventory)

    previous_start, previous_end = previous_period(start, end)
    previous_totals = summarise(get_sales(connection, previous_start, previous_end))

    return {
        "period": {"from": start, "to": end},
        "totals": totals,
        "daily": daily_series(sales),
        "previous": {
            "period": {"from": previous_start, "to": previous_end},
            "totals": previous_totals,
        },
        "by_product": group_sales(sales, "product_id"),
        "by_marketplace": group_sales(sales, "marketplace"),
        "expenses": {
            "commission_kopecks": totals["commission_kopecks"],
            "logistics_kopecks": totals["logistics_kopecks"],
            "advertising_kopecks": totals["advertising_kopecks"],
        },
        "inventory": inventory,
    }


def get_operations(connection: sqlite3.Connection, start: str, end: str) -> dict[str, Any]:
    receipts = connection.execute(
        """
        SELECT r.id, r.external_id, r.received_on, r.product_id, p.name AS product_name,
               r.quantity, r.unit_cost_kopecks,
               r.quantity * r.unit_cost_kopecks AS total_cost_kopecks
        FROM receipts r
        JOIN products p ON p.id = r.product_id
        WHERE r.received_on BETWEEN ? AND ?
        ORDER BY r.received_on DESC, r.id DESC
        """,
        (start, end),
    ).fetchall()
    return {
        "receipts": [dict(row) for row in receipts],
        "sales": get_sales(connection, start, end),
    }


def get_sale_detail(connection: sqlite3.Connection, sale_id: int) -> dict[str, Any] | None:
    row = connection.execute(
        """
        WITH cogs AS (
            SELECT sale_id, SUM(quantity * unit_cost_kopecks) AS cogs_kopecks
            FROM fifo_allocations
            WHERE sale_id = :sale_id
            GROUP BY sale_id
        )
        SELECT s.id, s.external_id, s.sold_on, s.product_id, p.name AS product_name,
               s.marketplace, s.marketplace_product_id,
               mp.external_id AS marketplace_product_external_id,
               s.quantity, s.unit_price_kopecks,
               s.quantity * s.unit_price_kopecks AS revenue_kopecks,
               COALESCE(c.cogs_kopecks, 0) AS cogs_kopecks,
               COALESCE(e.commission_kopecks, 0) AS commission_kopecks,
               COALESCE(e.logistics_kopecks, 0) AS logistics_kopecks,
               COALESCE(e.advertising_kopecks, 0) AS advertising_kopecks
        FROM sales s
        JOIN products p ON p.id = s.product_id
        LEFT JOIN marketplace_products mp ON mp.id = s.marketplace_product_id
        LEFT JOIN cogs c ON c.sale_id = s.id
        LEFT JOIN sale_expenses e ON e.sale_id = s.id
        WHERE s.id = :sale_id
        """,
        {"sale_id": sale_id},
    ).fetchone()
    if row is None:
        return None
    allocations = connection.execute(
        """
        SELECT f.receipt_id, r.received_on, f.quantity, f.unit_cost_kopecks,
               f.quantity * f.unit_cost_kopecks AS total_cost_kopecks
        FROM fifo_allocations f
        JOIN receipts r ON r.id = f.receipt_id
        WHERE f.sale_id = ?
        ORDER BY r.received_on, r.id
        """,
        (sale_id,),
    ).fetchall()
    return {"sale": enrich_sale(row), "allocations": [dict(item) for item in allocations]}
