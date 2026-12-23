-- Целевое расширение ядра задания №1. Выполняется после app/schema.sql.
--
-- 1. Загрузка данных с площадок: sync_runs фиксирует каждый запуск адаптера,
--    raw_payloads хранит исходные ответы API для аудита и повторной нормализации.
-- 2. Операционная модель расширяется возвратами и финансовым журналом.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sync_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    entity TEXT NOT NULL CHECK (
        entity IN ('sales', 'returns', 'financial_operations', 'marketplace_products')
    ),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('running', 'success', 'partial', 'failed')),
    window_from TEXT,
    window_to TEXT,
    records_received INTEGER NOT NULL DEFAULT 0 CHECK (records_received >= 0),
    records_applied INTEGER NOT NULL DEFAULT 0 CHECK (records_applied >= 0),
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS raw_payloads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sync_run_id INTEGER NOT NULL REFERENCES sync_runs(id) ON DELETE CASCADE,
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    entity TEXT NOT NULL,
    external_id TEXT,
    payload TEXT NOT NULL,          -- исходный JSON ответа площадки
    payload_hash TEXT NOT NULL,     -- sha256 нормализованного JSON для пропуска неизменённых
    received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (marketplace, entity, payload_hash)
);

CREATE TABLE IF NOT EXISTS returns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    external_id TEXT NOT NULL,
    original_sale_id INTEGER NOT NULL REFERENCES sales(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    returned_on TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    disposition TEXT NOT NULL CHECK (disposition IN ('sellable', 'quarantine', 'written_off')),
    UNIQUE (marketplace, external_id, product_id)
);

CREATE TABLE IF NOT EXISTS return_cost_items (
    return_id INTEGER NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
    original_receipt_id INTEGER NOT NULL REFERENCES receipts(id),
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    unit_cost_kopecks INTEGER NOT NULL CHECK (unit_cost_kopecks >= 0),
    PRIMARY KEY (return_id, original_receipt_id)
);

CREATE TABLE IF NOT EXISTS financial_operations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    marketplace TEXT NOT NULL REFERENCES marketplaces(code),
    external_id TEXT NOT NULL,
    operation_type TEXT NOT NULL CHECK (
        operation_type IN (
            'sale_income', 'commission', 'logistics', 'advertising',
            'storage', 'penalty', 'compensation', 'return_expense', 'payout', 'other'
        )
    ),
    occurred_on TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('income', 'expense')),
    amount_kopecks INTEGER NOT NULL CHECK (amount_kopecks >= 0),
    sale_id INTEGER REFERENCES sales(id),
    return_id INTEGER REFERENCES returns(id),
    note TEXT,
    UNIQUE (marketplace, external_id)
);

CREATE INDEX IF NOT EXISTS idx_raw_payloads_run ON raw_payloads(sync_run_id);
CREATE INDEX IF NOT EXISTS idx_raw_payloads_external ON raw_payloads(marketplace, entity, external_id);
CREATE INDEX IF NOT EXISTS idx_sync_runs_status ON sync_runs(marketplace, status, started_at);
CREATE INDEX IF NOT EXISTS idx_returns_sale ON returns(original_sale_id);
CREATE INDEX IF NOT EXISTS idx_returns_product_date ON returns(product_id, returned_on, id);
CREATE INDEX IF NOT EXISTS idx_fin_ops_sale ON financial_operations(sale_id);
CREATE INDEX IF NOT EXISTS idx_fin_ops_return ON financial_operations(return_id);
CREATE INDEX IF NOT EXISTS idx_fin_ops_date_type ON financial_operations(occurred_on, operation_type);
