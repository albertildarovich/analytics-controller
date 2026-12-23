import sqlite3
import uuid
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Generator

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.db import connect, database_path, init_db
from app.fifo import InsufficientStockError, rebuild_fifo
from app.reports import get_dashboard, get_operations, get_sale_detail

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_START = date(2026, 12, 1)
DEFAULT_END = date(2026, 12, 31)


class ReceiptCreate(BaseModel):
    product_id: int = Field(gt=0)
    received_on: date
    quantity: int = Field(gt=0)
    unit_cost: Decimal = Field(ge=0)
    external_id: str | None = Field(default=None, max_length=200)


class SaleCreate(BaseModel):
    product_id: int = Field(gt=0)
    marketplace: str = Field(min_length=1, max_length=50)
    marketplace_product_id: int | None = Field(default=None, gt=0)
    sold_on: date
    quantity: int = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    commission: Decimal = Field(default=Decimal(0), ge=0)
    logistics: Decimal = Field(default=Decimal(0), ge=0)
    advertising: Decimal = Field(default=Decimal(0), ge=0)
    external_id: str | None = Field(default=None, max_length=200)


def kopecks(value: Decimal) -> int:
    return int((value * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def get_db(request: Request) -> Generator[sqlite3.Connection, None, None]:
    connection = connect(request.app.state.db_path)
    try:
        yield connection
    finally:
        connection.close()


def ensure_product(connection: sqlite3.Connection, product_id: int) -> None:
    if not connection.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone():
        raise HTTPException(status_code=422, detail="Товар не найден")


def ensure_marketplace(connection: sqlite3.Connection, code: str) -> None:
    if not connection.execute("SELECT 1 FROM marketplaces WHERE code = ?", (code,)).fetchone():
        raise HTTPException(status_code=422, detail=f"Неизвестная площадка: {code}")


def resolve_marketplace_product_id(
    connection: sqlite3.Connection,
    product_id: int,
    marketplace: str,
    requested_id: int | None = None,
) -> int:
    """Определяет внешний SKU продажи: явный выбор, либо единственный SKU товара на площадке."""
    if requested_id is not None:
        row = connection.execute(
            """
            SELECT id FROM marketplace_products
            WHERE id = ? AND product_id = ? AND marketplace = ?
            """,
            (requested_id, product_id, marketplace),
        ).fetchone()
        if row is None:
            raise HTTPException(
                status_code=422,
                detail="SKU не относится к выбранному товару и площадке",
            )
        return row["id"]

    rows = connection.execute(
        """
        SELECT id FROM marketplace_products
        WHERE product_id = ? AND marketplace = ?
        ORDER BY id LIMIT 2
        """,
        (product_id, marketplace),
    ).fetchall()
    if not rows:
        raise HTTPException(
            status_code=422,
            detail=f"У товара нет SKU на площадке {marketplace} — заведите сопоставление товара",
        )
    if len(rows) > 1:
        raise HTTPException(
            status_code=422,
            detail=(
                f"У товара несколько SKU на площадке {marketplace} — "
                "укажите marketplace_product_id"
            ),
        )
    return rows[0]["id"]


def create_app(db_path: str | Path | None = None) -> FastAPI:
    selected_path = db_path if db_path is not None else database_path()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        connection = connect(selected_path)
        try:
            init_db(connection)
        finally:
            connection.close()
        yield

    application = FastAPI(
        title="EXPIM — управленческая аналитика",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.db_path = selected_path

    @application.exception_handler(InsufficientStockError)
    async def stock_error_handler(_request: Request, error: InsufficientStockError):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @application.get("/api/health")
    def health():
        return {"status": "ok"}

    @application.get("/api/products")
    def products(connection: sqlite3.Connection = Depends(get_db)):
        rows = connection.execute("SELECT id, sku, name FROM products ORDER BY name").fetchall()
        return [dict(row) for row in rows]

    @application.get("/api/marketplaces")
    def marketplaces(connection: sqlite3.Connection = Depends(get_db)):
        rows = connection.execute(
            "SELECT code, title FROM marketplaces ORDER BY title"
        ).fetchall()
        return [dict(row) for row in rows]

    @application.get("/api/marketplace-products")
    def marketplace_products(
        product_id: int | None = None,
        marketplace: str | None = None,
        connection: sqlite3.Connection = Depends(get_db),
    ):
        query = """
            SELECT mp.id, mp.product_id, p.name AS product_name, mp.marketplace, mp.external_id
            FROM marketplace_products mp
            JOIN products p ON p.id = mp.product_id
            WHERE 1 = 1
        """
        params: list[object] = []
        if product_id is not None:
            query += " AND mp.product_id = ?"
            params.append(product_id)
        if marketplace is not None:
            query += " AND mp.marketplace = ?"
            params.append(marketplace)
        query += " ORDER BY mp.marketplace, mp.external_id"
        return [dict(row) for row in connection.execute(query, params).fetchall()]

    @application.get("/api/dashboard")
    def dashboard(
        start: date = Query(DEFAULT_START, alias="from"),
        end: date = Query(DEFAULT_END, alias="to"),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        if start > end:
            raise HTTPException(status_code=422, detail="Дата начала позже даты окончания")
        return get_dashboard(connection, start.isoformat(), end.isoformat())

    @application.get("/api/operations")
    def operations(
        start: date = Query(DEFAULT_START, alias="from"),
        end: date = Query(DEFAULT_END, alias="to"),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        if start > end:
            raise HTTPException(status_code=422, detail="Дата начала позже даты окончания")
        return get_operations(connection, start.isoformat(), end.isoformat())

    @application.get("/api/sales/{sale_id}")
    def sale_detail(sale_id: int, connection: sqlite3.Connection = Depends(get_db)):
        detail = get_sale_detail(connection, sale_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="Продажа не найдена")
        return detail

    @application.post("/api/receipts", status_code=status.HTTP_201_CREATED)
    def add_receipt(
        payload: ReceiptCreate,
        connection: sqlite3.Connection = Depends(get_db),
    ):
        ensure_product(connection, payload.product_id)
        try:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO receipts
                        (product_id, received_on, quantity, unit_cost_kopecks, external_id)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        payload.product_id,
                        payload.received_on.isoformat(),
                        payload.quantity,
                        kopecks(payload.unit_cost),
                        payload.external_id or f"manual-receipt-{uuid.uuid4()}",
                    ),
                )
                rebuild_fifo(connection)
            return {"id": cursor.lastrowid, "status": "created"}
        except sqlite3.IntegrityError as error:
            raise HTTPException(status_code=409, detail="Поступление с таким external_id уже есть") from error

    @application.put("/api/receipts/{receipt_id}")
    def update_receipt(
        receipt_id: int,
        payload: ReceiptCreate,
        connection: sqlite3.Connection = Depends(get_db),
    ):
        ensure_product(connection, payload.product_id)
        existing = connection.execute(
            "SELECT id, external_id FROM receipts WHERE id = ?", (receipt_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Поступление не найдено")
        try:
            with connection:
                connection.execute(
                    """
                    UPDATE receipts
                    SET product_id = ?, received_on = ?, quantity = ?,
                        unit_cost_kopecks = ?, external_id = ?
                    WHERE id = ?
                    """,
                    (
                        payload.product_id,
                        payload.received_on.isoformat(),
                        payload.quantity,
                        kopecks(payload.unit_cost),
                        payload.external_id or existing["external_id"],
                        receipt_id,
                    ),
                )
                rebuild_fifo(connection)
            return {"id": receipt_id, "status": "updated"}
        except sqlite3.IntegrityError as error:
            raise HTTPException(status_code=409, detail="Поступление с таким external_id уже есть") from error

    @application.delete("/api/receipts/{receipt_id}")
    def delete_receipt(receipt_id: int, connection: sqlite3.Connection = Depends(get_db)):
        existing = connection.execute(
            "SELECT 1 FROM receipts WHERE id = ?", (receipt_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Поступление не найдено")
        # Если на поступление уже опираются продажи, rebuild_fifo вернёт 422 и откатит удаление.
        with connection:
            # Аллокации пересчитываются полностью, поэтому ссылки на удаляемое поступление не держим.
            connection.execute("DELETE FROM fifo_allocations")
            connection.execute("DELETE FROM receipts WHERE id = ?", (receipt_id,))
            rebuild_fifo(connection)
        return {"id": receipt_id, "status": "deleted"}

    @application.post("/api/sales", status_code=status.HTTP_201_CREATED)
    def add_sale(
        payload: SaleCreate,
        connection: sqlite3.Connection = Depends(get_db),
    ):
        ensure_product(connection, payload.product_id)
        ensure_marketplace(connection, payload.marketplace)
        try:
            with connection:
                cursor = connection.execute(
                    """
                    INSERT INTO sales
                        (product_id, marketplace_product_id, marketplace, sold_on, quantity, unit_price_kopecks, external_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        payload.product_id,
                        resolve_marketplace_product_id(
                            connection,
                            payload.product_id,
                            payload.marketplace,
                            payload.marketplace_product_id,
                        ),
                        payload.marketplace,
                        payload.sold_on.isoformat(),
                        payload.quantity,
                        kopecks(payload.unit_price),
                        payload.external_id or f"manual-sale-{uuid.uuid4()}",
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO sale_expenses
                        (sale_id, commission_kopecks, logistics_kopecks, advertising_kopecks)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        cursor.lastrowid,
                        kopecks(payload.commission),
                        kopecks(payload.logistics),
                        kopecks(payload.advertising),
                    ),
                )
                rebuild_fifo(connection)
            return {"id": cursor.lastrowid, "status": "created"}
        except sqlite3.IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Продажа с таким external_id уже есть на этой площадке",
            ) from error

    @application.put("/api/sales/{sale_id}")
    def update_sale(
        sale_id: int,
        payload: SaleCreate,
        connection: sqlite3.Connection = Depends(get_db),
    ):
        ensure_product(connection, payload.product_id)
        ensure_marketplace(connection, payload.marketplace)
        existing = connection.execute(
            "SELECT id, external_id FROM sales WHERE id = ?", (sale_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Продажа не найдена")
        try:
            with connection:
                connection.execute(
                    """
                    UPDATE sales
                    SET product_id = ?, marketplace_product_id = ?, marketplace = ?,
                        sold_on = ?, quantity = ?, unit_price_kopecks = ?,
                        external_id = ?, updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        payload.product_id,
                        resolve_marketplace_product_id(
                            connection,
                            payload.product_id,
                            payload.marketplace,
                            payload.marketplace_product_id,
                        ),
                        payload.marketplace,
                        payload.sold_on.isoformat(),
                        payload.quantity,
                        kopecks(payload.unit_price),
                        payload.external_id or existing["external_id"],
                        sale_id,
                    ),
                )
                connection.execute(
                    """
                    INSERT INTO sale_expenses
                        (sale_id, commission_kopecks, logistics_kopecks, advertising_kopecks)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(sale_id) DO UPDATE SET
                        commission_kopecks = excluded.commission_kopecks,
                        logistics_kopecks = excluded.logistics_kopecks,
                        advertising_kopecks = excluded.advertising_kopecks
                    """,
                    (
                        sale_id,
                        kopecks(payload.commission),
                        kopecks(payload.logistics),
                        kopecks(payload.advertising),
                    ),
                )
                rebuild_fifo(connection)
            return {"id": sale_id, "status": "updated"}
        except sqlite3.IntegrityError as error:
            raise HTTPException(
                status_code=409,
                detail="Продажа с таким external_id уже есть на этой площадке",
            ) from error

    @application.delete("/api/sales/{sale_id}")
    def delete_sale(sale_id: int, connection: sqlite3.Connection = Depends(get_db)):
        existing = connection.execute(
            "SELECT 1 FROM sales WHERE id = ?", (sale_id,)
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Продажа не найдена")
        with connection:
            connection.execute("DELETE FROM sales WHERE id = ?", (sale_id,))
            rebuild_fifo(connection)
        return {"id": sale_id, "status": "deleted"}

    application.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return application


app = create_app()
