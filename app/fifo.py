import sqlite3
from collections import defaultdict


class InsufficientStockError(ValueError):
    pass


def rebuild_fifo(connection: sqlite3.Connection) -> None:
    receipts = connection.execute(
        """
        SELECT id, product_id, received_on, quantity, unit_cost_kopecks
        FROM receipts
        ORDER BY received_on, id
        """
    ).fetchall()
    sales = connection.execute(
        """
        SELECT s.id, s.product_id, s.marketplace, s.sold_on, s.quantity, s.external_id, p.name AS product_name
        FROM sales s
        JOIN products p ON p.id = s.product_id
        ORDER BY s.sold_on, s.id
        """
    ).fetchall()

    lots = [
        {
            "id": receipt["id"],
            "product_id": receipt["product_id"],
            "received_on": receipt["received_on"],
            "remaining": receipt["quantity"],
            "unit_cost_kopecks": receipt["unit_cost_kopecks"],
        }
        for receipt in receipts
    ]
    lots_by_product = defaultdict(list)
    for lot in lots:
        lots_by_product[lot["product_id"]].append(lot)
    first_active_lot = defaultdict(int)
    allocations = []

    for sale in sales:
        required = sale["quantity"]
        product_lots = lots_by_product[sale["product_id"]]
        start = first_active_lot[sale["product_id"]]
        while start < len(product_lots) and product_lots[start]["remaining"] == 0:
            start += 1
        first_active_lot[sale["product_id"]] = start

        cursor = start
        while required and cursor < len(product_lots):
            lot = product_lots[cursor]
            if lot["received_on"] > sale["sold_on"]:
                break
            allocated = min(required, lot["remaining"])
            lot["remaining"] -= allocated
            required -= allocated
            allocations.append(
                (
                    sale["id"],
                    lot["id"],
                    allocated,
                    lot["unit_cost_kopecks"],
                )
            )
            cursor += 1

        if required:
            raise InsufficientStockError(
                f"Недостаточно остатков: {sale['product_name']} на {sale['sold_on']} "
                f"({sale['marketplace']}), не хватает {required} шт."
            )

    connection.execute("DELETE FROM fifo_allocations")
    connection.executemany(
        """
        INSERT INTO fifo_allocations (sale_id, receipt_id, quantity, unit_cost_kopecks)
        VALUES (?, ?, ?, ?)
        """,
        allocations,
    )
