import pytest
from fastapi.testclient import TestClient

from app.db import connect
from app.main import create_app


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "api-test.db"


@pytest.fixture
def client(db_path):
    with TestClient(create_app(db_path)) as test_client:
        yield test_client


def sale_payload(**overrides):
    payload = {
        "product_id": 1,
        "marketplace": "Ozon",
        "sold_on": "2026-12-08",
        "quantity": 1,
        "unit_price": 1600,
        "commission": 160,
        "logistics": 100,
        "advertising": 0,
        "external_id": "api-sale-1",
    }
    payload.update(overrides)
    return payload


def test_api_creates_operations_recalculates_and_rejects_duplicates(client):
    assert client.get("/api/health").json() == {"status": "ok"}
    initial = client.get("/api/dashboard", params={"from": "2026-12-01", "to": "2026-12-31"})
    assert initial.status_code == 200
    assert initial.json()["totals"]["profit_kopecks"] == 161_000

    receipt = client.post(
        "/api/receipts",
        json={
            "product_id": 1,
            "received_on": "2026-12-08",
            "quantity": 2,
            "unit_cost": 900,
            "external_id": "api-receipt-1",
        },
    )
    assert receipt.status_code == 201
    assert client.post("/api/sales", json=sale_payload()).status_code == 201

    dashboard = client.get(
        "/api/dashboard", params={"from": "2026-12-01", "to": "2026-12-31"}
    ).json()
    totals = dashboard["totals"]
    assert totals["revenue_kopecks"] == 850_000
    assert totals["cogs_kopecks"] == 500_000
    assert totals["expenses_kopecks"] == 155_000
    assert totals["profit_kopecks"] == 195_000
    assert totals["inventory_value_kopecks"] == 360_000

    operations = client.get(
        "/api/operations", params={"from": "2026-12-08", "to": "2026-12-08"}
    ).json()
    assert len(operations["receipts"]) == 1
    assert len(operations["sales"]) == 1
    assert client.post("/api/sales", json=sale_payload()).status_code == 409
    assert client.post("/api/sales", json=sale_payload(product_id=999)).status_code == 422
    assert client.get(
        "/api/dashboard", params={"from": "2026-12-31", "to": "2026-12-01"}
    ).status_code == 422


def test_api_updates_backdated_sale_and_rolls_back_invalid_changes(client):
    payload = sale_payload(
        sold_on="2026-12-02",
        unit_price=1500,
        commission=300,
        logistics=100,
        advertising=150,
    )
    del payload["external_id"]
    response = client.put("/api/sales/1", json=payload)
    assert response.status_code == 200
    assert response.json() == {"id": 1, "status": "updated"}

    detail = client.get("/api/sales/1").json()
    assert detail["sale"]["external_id"] == "demo-sale-1"
    assert detail["sale"]["cogs_kopecks"] == 80_000
    assert [(item["receipt_id"], item["quantity"]) for item in detail["allocations"]] == [(1, 1)]

    totals = client.get(
        "/api/dashboard", params={"from": "2026-12-01", "to": "2026-12-31"}
    ).json()["totals"]
    assert totals["revenue_kopecks"] == 540_000
    assert totals["cogs_kopecks"] == 300_000
    assert totals["expenses_kopecks"] == 129_000
    assert totals["profit_kopecks"] == 111_000
    assert totals["inventory_value_kopecks"] == 380_000

    oversell = client.put("/api/sales/1", json={**payload, "quantity": 10})
    assert oversell.status_code == 422
    assert "Недостаточно остатков" in oversell.json()["detail"]
    assert client.get("/api/sales/1").json()["sale"]["quantity"] == 1

    conflict = client.put(
        "/api/sales/1",
        json={**payload, "marketplace": "WB", "external_id": "demo-sale-2"},
    )
    assert conflict.status_code == 409
    unchanged = client.get("/api/sales/1").json()["sale"]
    assert unchanged["marketplace"] == "Ozon"
    assert unchanged["external_id"] == "demo-sale-1"
    assert client.put("/api/sales/999", json=payload).status_code == 404


def test_api_validates_marketplace_against_lookup(client):
    marketplaces = client.get("/api/marketplaces").json()
    assert {"code": "WB", "title": "Wildberries"} in marketplaces
    assert {"code": "Ozon", "title": "Ozon"} in marketplaces

    unknown = client.post("/api/sales", json=sale_payload(marketplace="YandexMarket"))
    assert unknown.status_code == 422
    assert "Неизвестная площадка" in unknown.json()["detail"]

    unknown_update = client.put(
        "/api/sales/1", json=sale_payload(marketplace="YandexMarket")
    )
    assert unknown_update.status_code == 422


def test_api_rejects_ambiguous_or_missing_marketplace_sku(client, db_path):
    connection = connect(db_path)
    try:
        with connection:
            connection.execute(
                """
                INSERT INTO marketplace_products (product_id, marketplace, external_id)
                VALUES (1, 'Ozon', 'OZ-A-002')
                """
            )
    finally:
        connection.close()

    ambiguous = client.post("/api/sales", json=sale_payload(external_id="api-sale-sku"))
    assert ambiguous.status_code == 422
    assert "несколько SKU" in ambiguous.json()["detail"]

    skus = client.get(
        "/api/marketplace-products", params={"product_id": 1, "marketplace": "Ozon"}
    ).json()
    assert [item["external_id"] for item in skus] == ["OZ-A-001", "OZ-A-002"]
    chosen = next(item["id"] for item in skus if item["external_id"] == "OZ-A-002")

    created = client.post(
        "/api/sales",
        json=sale_payload(external_id="api-sale-sku", marketplace_product_id=chosen),
    )
    assert created.status_code == 201
    detail = client.get(f"/api/sales/{created.json()['id']}").json()
    assert detail["sale"]["marketplace_product_external_id"] == "OZ-A-002"

    foreign_sku = client.post(
        "/api/sales",
        json=sale_payload(
            external_id="api-sale-foreign",
            product_id=2,
            marketplace_product_id=chosen,
        ),
    )
    assert foreign_sku.status_code == 422
    assert "не относится" in foreign_sku.json()["detail"]

    connection = connect(db_path)
    try:
        with connection:
            connection.execute(
                "INSERT INTO products (id, sku, name) VALUES (3, 'C-001', 'Товар В')"
            )
    finally:
        connection.close()
    missing = client.post(
        "/api/sales", json=sale_payload(external_id="api-sale-no-sku", product_id=3)
    )
    assert missing.status_code == 422
    assert "нет SKU" in missing.json()["detail"]


def test_api_edits_and_deletes_receipts_with_fifo_recalculation(client):
    updated = client.put(
        "/api/receipts/3",
        json={
            "product_id": 2,
            "received_on": "2026-12-04",
            "quantity": 4,
            "unit_cost": 700,
            "external_id": "demo-receipt-3",
        },
    )
    assert updated.status_code == 200
    assert updated.json() == {"id": 3, "status": "updated"}

    detail = client.get("/api/sales/3").json()["sale"]
    assert detail["cogs_kopecks"] == 140_000
    totals = client.get(
        "/api/dashboard", params={"from": "2026-12-01", "to": "2026-12-31"}
    ).json()["totals"]
    assert totals["cogs_kopecks"] == 420_000
    assert totals["profit_kopecks"] == 141_000
    assert totals["inventory_value_kopecks"] == 240_000

    conflict = client.put(
        "/api/receipts/3",
        json={
            "product_id": 2,
            "received_on": "2026-12-04",
            "quantity": 4,
            "unit_cost": 700,
            "external_id": "demo-receipt-1",
        },
    )
    assert conflict.status_code == 409
    assert client.put(
        "/api/receipts/999",
        json={
            "product_id": 2,
            "received_on": "2026-12-04",
            "quantity": 1,
            "unit_cost": 700,
        },
    ).status_code == 404

    # Первое поступление товара А ещё не «съедено» целиком: удаление допустимо и пересчитывает FIFO.
    assert client.delete("/api/receipts/1").status_code == 200
    assert client.get("/api/sales/1").json()["sale"]["cogs_kopecks"] == 200_000

    # Второе поступление обеспечивает остаток товара А: без него продажи не покрыть.
    blocked = client.delete("/api/receipts/2")
    assert blocked.status_code == 422
    assert "Недостаточно остатков" in blocked.json()["detail"]
    assert client.delete("/api/receipts/999").status_code == 404

    operations = client.get(
        "/api/operations", params={"from": "2026-12-01", "to": "2026-12-31"}
    ).json()
    assert [item["id"] for item in operations["receipts"]] == [3, 2]


def test_api_deletes_sale_and_recalculates_inventory(client):
    deleted = client.delete("/api/sales/1")
    assert deleted.status_code == 200
    assert deleted.json() == {"id": 1, "status": "deleted"}
    assert client.get("/api/sales/1").status_code == 404
    assert client.delete("/api/sales/1").status_code == 404

    dashboard = client.get(
        "/api/dashboard", params={"from": "2026-12-01", "to": "2026-12-31"}
    ).json()
    totals = dashboard["totals"]
    assert totals["revenue_kopecks"] == 390_000
    assert totals["cogs_kopecks"] == 200_000
    assert totals["expenses_kopecks"] == 74_000
    assert totals["profit_kopecks"] == 116_000
    assert totals["inventory_value_kopecks"] == 480_000


def test_api_dashboard_returns_daily_series_previous_period_and_stock_days(client):
    dashboard = client.get(
        "/api/dashboard", params={"from": "2026-12-01", "to": "2026-12-31"}
    ).json()

    assert [item["date"] for item in dashboard["daily"]] == [
        "2026-12-05",
        "2026-12-06",
        "2026-12-07",
    ]
    assert sum(item["revenue_kopecks"] for item in dashboard["daily"]) == 690_000
    assert dashboard["daily"][0]["profit_kopecks"] == 65_000

    assert dashboard["previous"]["period"] == {"from": "2026-10-31", "to": "2026-11-30"}
    assert dashboard["previous"]["totals"]["revenue_kopecks"] == 0

    inventory = {item["product_name"]: item for item in dashboard["inventory"]}
    # Товар А: остаток 1 шт при продажах 3 шт за 31 день → 10 дней запаса.
    assert inventory["Товар А"]["days_of_stock"] == 10
    # Товар Б: остаток 3 шт при продажах 2 шт за 31 день → 46.5 → 47 дней.
    assert inventory["Товар Б"]["days_of_stock"] == 47

    later = client.get(
        "/api/dashboard", params={"from": "2026-12-06", "to": "2026-12-08"}
    ).json()
    assert later["previous"]["period"] == {"from": "2026-12-03", "to": "2026-12-05"}
    assert later["previous"]["totals"]["revenue_kopecks"] == 300_000
    assert later["previous"]["totals"]["profit_kopecks"] == 65_000

    empty = client.get(
        "/api/dashboard", params={"from": "2026-11-01", "to": "2026-11-30"}
    ).json()
    assert empty["daily"] == []
    assert empty["totals"]["margin_percent"] is None
    assert empty["totals"]["profit_kopecks"] == 0
    assert all(item["days_of_stock"] is None for item in empty["inventory"])
