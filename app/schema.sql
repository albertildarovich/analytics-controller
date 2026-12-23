PRAGMA foreign_keys = ON;

-- Справочник площадок: подключение новой площадки — запись в справочнике и адаптер,
-- без переработки товарной модели, остатков и FIFO.
CREATE TABLE IF NOT EXISTS marketplaces (
    code TEXT PRIMARY KEY,
    title TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS marketplace_products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    external_id TEXT NOT NULL,
    UNIQUE (marketplace, external_id)
);

CREATE TABLE IF NOT EXISTS receipts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    received_on TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_kopecks INTEGER NOT NULL CHECK (unit_cost_kopecks >= 0),
    external_id TEXT UNIQUE
);

CREATE TABLE IF NOT EXISTS sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES products(id),
    marketplace_product_id INTEGER REFERENCES marketplace_products(id),
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    sold_on TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_kopecks INTEGER NOT NULL CHECK (unit_price_kopecks >= 0),
    -- Идентификатор строки реализации площадки. Строка отправления Ozon содержит
    -- несколько товаров, поэтому уникальность задаётся вместе с product_id.
    external_id TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (marketplace, external_id, product_id)
);

CREATE TABLE IF NOT EXISTS sale_expenses (
    sale_id INTEGER PRIMARY KEY REFERENCES sales(id) ON DELETE CASCADE,
    commission_kopecks INTEGER NOT NULL DEFAULT 0 CHECK (commission_kopecks >= 0),
    logistics_kopecks INTEGER NOT NULL DEFAULT 0 CHECK (logistics_kopecks >= 0),
    advertising_kopecks INTEGER NOT NULL DEFAULT 0 CHECK (advertising_kopecks >= 0)
);

CREATE TABLE IF NOT EXISTS fifo_allocations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    receipt_id INTEGER NOT NULL REFERENCES receipts(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_kopecks INTEGER NOT NULL CHECK (unit_cost_kopecks >= 0),
    UNIQUE (sale_id, receipt_id)
);

CREATE INDEX IF NOT EXISTS idx_receipts_product_date ON receipts(product_id, received_on, id);
CREATE INDEX IF NOT EXISTS idx_sales_date ON sales(sold_on, id);
CREATE INDEX IF NOT EXISTS idx_sales_product_marketplace ON sales(product_id, marketplace);
CREATE INDEX IF NOT EXISTS idx_fifo_receipt ON fifo_allocations(receipt_id);
CREATE INDEX IF NOT EXISTS idx_fifo_sale ON fifo_allocations(sale_id);
