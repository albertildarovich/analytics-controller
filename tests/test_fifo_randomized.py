import random
from collections import defaultdict
from contextlib import closing

from app.db import connect, init_db
from app.fifo import rebuild_fifo
from app.reports import get_inventory


def reference_fifo(receipts, sales):
    remaining = {receipt["id"]: receipt["quantity"] for receipt in receipts}
    expected = {}
    for sale in sorted(sales, key=lambda item: (item["sold_on"], item["id"])):
        required = sale["quantity"]
        allocations = []
        for receipt in sorted(receipts, key=lambda item: (item["received_on"], item["id"])):
            if (
                receipt["product_id"] != sale["product_id"]
                or receipt["received_on"] > sale["sold_on"]
                or remaining[receipt["id"]] == 0
            ):
                continue
            allocated = min(required, remaining[receipt["id"]])
            remaining[receipt["id"]] -= allocated
            required -= allocated
            allocations.append(
                (receipt["id"], allocated, receipt["unit_cost_kopecks"])
            )
            if required == 0:
                break
        assert required == 0
        expected[sale["id"]] = allocations
    return expected, remaining


def test_fifo_matches_independent_reference_on_200_deterministic_datasets():
    for seed in range(200):
        rng = random.Random(seed)
        with closing(connect(":memory:")) as connection:
            init_db(connection, seed=False)
            connection.executemany(
                "INSERT INTO products (id, sku, name) VALUES (?, ?, ?)",
                [(1, "A", "Товар А"), (2, "B", "Товар Б")],
            )
            receipts = []
            for product_id in (1, 2):
                for _ in range(rng.randint(2, 5)):
                    receipt_id = len(receipts) + 1
                    receipts.append(
                        {
                            "id": receipt_id,
                            "product_id": product_id,
                            "received_on": f"2026-12-{rng.randint(1, 10):02d}",
                            "quantity": rng.randint(1, 5),
                            "unit_cost_kopecks": rng.randrange(10_000, 200_001, 25),
                        }
                    )
            connection.executemany(
                """
                INSERT INTO receipts
                    (id, product_id, received_on, quantity, unit_cost_kopecks, external_id)
                VALUES (:id, :product_id, :received_on, :quantity, :unit_cost_kopecks, :id)
                """,
                receipts,
            )

            sales = []
            day = 1
            for _ in range(rng.randint(4, 14)):
                day = min(10, day + rng.randint(0, 1))
                sold_on = f"2026-12-{day:02d}"
                candidates = []
                for product_id in (1, 2):
                    available = sum(
                        receipt["quantity"]
                        for receipt in receipts
                        if receipt["product_id"] == product_id
                        and receipt["received_on"] <= sold_on
                    ) - sum(sale["quantity"] for sale in sales if sale["product_id"] == product_id)
                    if available > 0:
                        candidates.append((product_id, available))
                if not candidates:
                    continue
                product_id, available = rng.choice(candidates)
                sale = {
                    "id": len(sales) + 1,
                    "product_id": product_id,
                    "sold_on": sold_on,
                    "quantity": rng.randint(1, min(4, available)),
                    "unit_price_kopecks": 250_000,
                    "external_id": f"sale-{len(sales) + 1}",
                }
                sales.append(sale)
                connection.execute(
                    """
                    INSERT INTO sales
                        (id, product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
                    VALUES (:id, :product_id, 'Ozon', :sold_on, :quantity, :unit_price_kopecks, :external_id)
                    """,
                    sale,
                )

            rebuild_fifo(connection)
            expected, remaining = reference_fifo(receipts, sales)
            actual = defaultdict(list)
            rows = connection.execute(
                """
                SELECT f.sale_id, f.receipt_id, f.quantity, f.unit_cost_kopecks
                FROM fifo_allocations f
                JOIN receipts r ON r.id = f.receipt_id
                ORDER BY f.sale_id, r.received_on, r.id
                """
            ).fetchall()
            for row in rows:
                actual[row["sale_id"]].append(
                    (row["receipt_id"], row["quantity"], row["unit_cost_kopecks"])
                )
            assert dict(actual) == expected, f"FIFO mismatch for seed {seed}"

            expected_inventory = defaultdict(lambda: [0, 0])
            for receipt in receipts:
                quantity = remaining[receipt["id"]]
                if quantity:
                    item = expected_inventory[receipt["product_id"]]
                    item[0] += quantity
                    item[1] += quantity * receipt["unit_cost_kopecks"]
            actual_inventory = {
                item["product_id"]: [item["quantity"], item["value_kopecks"]]
                for item in get_inventory(connection, "2026-12-10")
            }
            assert actual_inventory == dict(expected_inventory), f"Inventory mismatch for seed {seed}"
