# EXPIM — прототип управленческой аналитики

Локальный веб-прототип для товарного бизнеса на Ozon и Wildberries: финансовый результат, эффективность товаров и площадок, расходы, остатки и детализация каждой продажи до закупочных FIFO-партий.

![Дашборд](docs/screenshots/dashboard.png)

![Детализация продажи](docs/screenshots/sale-detail.png)

## Запуск

Требуется Python 3.11+.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --reload
```

Открыть **http://127.0.0.1:8000**. При первом запуске создаётся `data/expim.db` с данными задания; frontend-сборка не нужна. Путь к БД можно изменить через `EXPIM_DB`.

Если `data/expim.db` создана до появления справочника площадок, пересоздайте её: `python -m app.reset_db`.

```bash
# Пересоздать демонстрационную базу
.venv/bin/python -m app.reset_db

# Запустить автотесты (14 функций, ~0,3 с)
.venv/bin/pytest -q
```

Тесты покрывают эталонные KPI, FIFO и остатки, backdated-изменения, откат при нехватке товара, HTTP API (включая правку/удаление поступлений и удаление продаж), валидацию справочника площадок и SKU, дневную динамику и сравнение периодов, WAL-режим SQLite и независимую сверку FIFO на 200 детерминированных наборах. Интерактивная OpenAPI-документация доступна на `/docs`.

## Что проверить в интерфейсе

- Нажать **«Из каких операций?»** у прибыли или выручки: откроются формирующие показатель продажи с контрольным итогом.
- Нажать на товар или маркетплейс, чтобы отфильтровать журнал.
- Открыть **«Расчёт»** продажи 05.12: `1 × 800 + 1 × 1 000 = 1 800 ₽` себестоимости FIFO.
- Добавить поступление или продажу через кнопки над журналом. Период автоматически расширится, если операция находится вне фильтра.
- Нажать **«Изменить»** у продажи 05.12, установить дату `02.12.2026` и количество `1`. Продажа спишет партию по 800 ₽, а итоги декабря станут: выручка 5 400 ₽, себестоимость 3 000 ₽, прибыль 1 110 ₽, остатки 3 800 ₽.
- Вкладка **«Поступления»**: «Изменить» меняет партию с пересчётом FIFO, «Удалить» отклоняется с 422, если на партию опираются продажи.
- **«Удалить»** в строке продажи возвращает товар в остаток и пересчитывает прибыль.
- Кнопка **«Экспорт продаж CSV»** выгружает показанный период (UTF-8 BOM, разделитель `;`, суммы в рублях) для дальнейшей работы в Excel.
- Панель **«Выручка и прибыль по дням»** показывает дневную динамику, а в KPI-карточках выводится изменение к предыдущему периоду той же длины (для демо-данных за декабрь он пуст — отображается «Нет данных за прошлый период»).
- В форме продажи поле **«SKU на площадке»** заполняется по выбранному товару и площадке; при нескольких SKU нужно выбрать конкретный.

Прямая ссылка `/?sale=1` открывает детализацию конкретной продажи.

## Контрольный результат

Период: `01.12.2026–31.12.2026`. Расходы задания трактуются как суммы на соответствующую строку продажи: комиссия в каждой строке равна 10% её выручки.

| Показатель | Значение |
|---|---:|
| Выручка | 6 900 ₽ |
| Себестоимость FIFO | 4 000 ₽ |
| Комиссия / логистика / реклама | 690 / 270 / 330 ₽ |
| Расходы площадок | 1 290 ₽ |
| Управленческая прибыль | 1 610 ₽ |
| Маржинальность | 23,33% |
| Остатки | 4 шт. на 2 800 ₽ |

Товар А: выручка 4 500 ₽, прибыль 850 ₽, маржинальность 18,89%. Товар Б: 2 400 ₽, 760 ₽, 31,67%. Ozon: прибыль 1 410 ₽; Wildberries: 200 ₽.

## Что реализовано

- KPI за период: выручка, себестоимость, расходы, управленческая прибыль и маржинальность.
- Сравнение с предыдущим периодом той же длины и дневная динамика выручки/прибыли.
- Группировки по товарам и площадкам, структура расходов и их доля в выручке.
- Остатки на конец выбранного периода с составом, стоимостью партий и запасом в днях.
- Drill-down от KPI, товара и площадки к операциям; формула прибыли и строки FIFO для каждой продажи.
- Добавление, редактирование и удаление поступлений; добавление, редактирование и удаление продаж.
- Пересчёт после операций задним числом и транзакционный откат при нехватке остатка.
- Справочник площадок `marketplaces`: подключение новой площадки — запись в справочнике и адаптер, без правки CHECK-ограничений и товарной модели.
- Внутренний товар связан с внешними SKU через `marketplace_products`; SKU продажи выбирается явно, неоднозначность возвращает 422.
- Уникальность строки реализации: `UNIQUE (marketplace, external_id, product_id)` — многотоварное отправление Ozon может иметь один `external_id` на разные товары.
- Деньги хранятся целыми копейками; входные суммы проходят через `Decimal`; SQLite работает в WAL-режиме.
- Экспорт продаж периода в CSV.

## Задание №1 — архитектура и данные

```mermaid
flowchart LR
    OZ[Ozon API] --> CONN[Коннекторы площадок]
    WB[Wildberries API] --> CONN
    CONN --> RAW[raw_payloads + sync_runs]
    RAW --> NORM[Нормализация и идемпотентный upsert]
    NORM --> OPS[receipts + sales + sale_expenses]
    PRODUCTS[products + marketplace_products] --> OPS
    OPS --> FIFO[fifo_allocations]
    FIFO --> REPORT[Отчётный SQL]
    REPORT --> API[FastAPI] --> UI[Web-дашборд]
    OPS --> TARGET[returns + financial_operations]
    PRODUCTS --> WMS[Склад и закупки]
    TARGET --> FIN[Финансы и выплаты]
    REPORT --> AI[ИИ-ассистенты]
```

Рабочее ядро: `products` → `receipts`/`sales` → `fifo_allocations` → отчётный SQL → FastAPI/UI. Коннекторы и сырые журналы синхронизации относятся к следующему этапу.

```mermaid
erDiagram
    MARKETPLACES ||--o{ MARKETPLACE_PRODUCTS : "код площадки"
    MARKETPLACES ||--o{ SALES : "код площадки"
    MARKETPLACES ||--o{ SYNC_RUNS : "код площадки"
    PRODUCTS ||--o{ MARKETPLACE_PRODUCTS : "внешние SKU"
    PRODUCTS ||--o{ RECEIPTS : "партии"
    PRODUCTS ||--o{ SALES : "продажи"
    MARKETPLACE_PRODUCTS ||--o{ SALES : "SKU продажи"
    SALES ||--|| SALE_EXPENSES : "расходы"
    SALES ||--o{ FIFO_ALLOCATIONS : "списание"
    RECEIPTS ||--o{ FIFO_ALLOCATIONS : "списано из партии"
    SYNC_RUNS ||--o{ RAW_PAYLOADS : "сырые ответы"
    SALES ||--o{ RETURNS : "исходная продажа"

    MARKETPLACES {
        TEXT code PK
        TEXT title
    }
    PRODUCTS {
        INTEGER id PK
        TEXT sku UK
        TEXT name
    }
    MARKETPLACE_PRODUCTS {
        INTEGER id PK
        INTEGER product_id FK
        TEXT marketplace FK
        TEXT external_id
    }
    RECEIPTS {
        INTEGER id PK
        INTEGER product_id FK
        TEXT received_on
        INTEGER quantity
        INTEGER unit_cost_kopecks
        TEXT external_id
    }
    SALES {
        INTEGER id PK
        INTEGER product_id FK
        INTEGER marketplace_product_id FK
        TEXT marketplace FK
        TEXT sold_on
        INTEGER quantity
        INTEGER unit_price_kopecks
        TEXT external_id
    }
    SALE_EXPENSES {
        INTEGER sale_id PK
        INTEGER commission_kopecks
        INTEGER logistics_kopecks
        INTEGER advertising_kopecks
    }
    FIFO_ALLOCATIONS {
        INTEGER id PK
        INTEGER sale_id FK
        INTEGER receipt_id FK
        INTEGER quantity
        INTEGER unit_cost_kopecks
    }
    SYNC_RUNS {
        INTEGER id PK
        TEXT marketplace FK
        TEXT entity
        TEXT status
    }
    RAW_PAYLOADS {
        INTEGER id PK
        INTEGER sync_run_id FK
        TEXT marketplace FK
        TEXT payload
        TEXT payload_hash
    }
    RETURNS {
        INTEGER id PK
        INTEGER original_sale_id FK
        INTEGER product_id FK
        TEXT returned_on
        INTEGER quantity
        TEXT disposition
    }
```

| Сущность | Где | Назначение |
|---|---|---|
| `marketplaces` | `app/schema.sql` | Справочник кодов площадок; расширяется записью, а не правкой CHECK |
| `products` | `app/schema.sql` | Единый внутренний товар |
| `marketplace_products` | `app/schema.sql` | Несколько внешних SKU площадок на один внутренний товар |
| `receipts` | `app/schema.sql` | Закупочные партии с количеством и ценой за единицу |
| `sales` | `app/schema.sql` | Продажа с датой, площадкой, внешней операцией и ссылкой на SKU |
| `sale_expenses` | `app/schema.sql` | Комиссия, логистика и реклама суммами на продажу |
| `fifo_allocations` | `app/schema.sql` | Проверяемая связь продажи со списанными закупочными партиями |
| `sync_runs` | `docs/target_schema.sql` | Запуски загрузки из площадок: статус, окно периода, счётчики записей |
| `raw_payloads` | `docs/target_schema.sql` | Сырые JSON-ответы площадок с хэшем для аудита и повторной нормализации |
| `returns`, `return_cost_items` | `docs/target_schema.sql` | Возвраты с привязкой к исходной продаже и списанным партиям |
| `financial_operations` | `docs/target_schema.sql` | Начисления, удержания и фактические выплаты площадок |

Полная рабочая схема с ограничениями и индексами: [app/schema.sql](app/schema.sql).

[docs/target_schema.sql](docs/target_schema.sql) добавляет этап синхронизации (`sync_runs`, `raw_payloads`) и расширение операционной модели: `returns`, `return_cost_items`, `financial_operations`. Возврат ссылается на исходную продажу и её закупочные партии; пригодный товар становится отдельным движением с датой возврата. Финансовый журнал разделяет начисления, дополнительные удержания и фактические выплаты.

### Интеграция и расширение

1. Адаптеры Ozon и WB загружают данные с пагинацией, учётом rate limit, таймаутов и повторов.
2. Сырые ответы и статусы запусков сохраняются в `raw_payloads` и `sync_runs` для аудита и повторной нормализации (DDL — в [docs/target_schema.sql](docs/target_schema.sql)).
3. Внешний SKU сопоставляется с внутренним `product_id`; неизвестные SKU попадают в очередь разбора. Если у товара несколько SKU на площадке, продажа без явного `marketplace_product_id` отклоняется с 422, а не привязывается молча к первому.
4. Upsert по `(marketplace, external_id, product_id)` пропускает неизменённые записи и корректно принимает многотоварные отправления. Изменение старой операции обновляет её и пересчитывает затронутый FIFO.
5. Полнота контролируется интервалами, числом операций и сверкой сумм с независимыми отчётами площадок.

Новые модули используют общие `product_id`, нормализованные операции и финансовый журнал. SQLite выбран для локального прототипа (включён WAL); для параллельных интеграций и production предусмотрен переход на PostgreSQL. Добавление площадки требует записи в справочник `marketplaces` и адаптера: ограничений `CHECK (marketplace IN …)` и `Literal` в коде больше нет.

## FIFO и отчётный SQL

Партии сортируются по `(received_on, id)`, продажи — по `(sold_on, id)`. Будущая партия не списывается в более раннюю продажу. После создания или изменения операции распределения перестраиваются в той же транзакции.

```text
Выручка        = quantity × unit_price
Себестоимость  = Σ(FIFO allocation quantity × receipt unit_cost)
Прибыль        = Выручка − Себестоимость − Комиссия − Логистика − Реклама
Маржинальность = Прибыль / Выручка × 100%
```

Остатки рассчитываются на конец периода, поэтому поздние продажи не изменяют исторический остаток. Основной запрос `SALES_REPORT_SQL` находится в `app/reports.py`:

```sql
WITH cogs AS (
    SELECT f.sale_id, SUM(f.quantity * f.unit_cost_kopecks) AS cogs_kopecks
    FROM fifo_allocations f
    JOIN sales filtered_sale ON filtered_sale.id = f.sale_id
    WHERE filtered_sale.sold_on BETWEEN :start AND :end
    GROUP BY f.sale_id
)
SELECT
    s.id, s.external_id, s.sold_on, s.product_id,
    p.name AS product_name, s.marketplace,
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
WHERE s.sold_on BETWEEN :start AND :end
ORDER BY s.sold_on DESC, s.id DESC;
```

## API

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/dashboard?from=YYYY-MM-DD&to=YYYY-MM-DD` | Показатели дашборда, дневная динамика и предыдущий период |
| GET | `/api/operations?from=...&to=...` | Поступления и продажи |
| GET | `/api/sales/{id}` | Формула и FIFO-детализация |
| POST | `/api/receipts` | Добавить поступление |
| PUT | `/api/receipts/{id}` | Обновить поступление и пересчитать FIFO |
| DELETE | `/api/receipts/{id}` | Удалить поступление; 422, если на него опираются продажи |
| POST | `/api/sales` | Добавить продажу |
| PUT | `/api/sales/{id}` | Обновить продажу, расходы и FIFO |
| DELETE | `/api/sales/{id}` | Удалить продажу и пересчитать FIFO |
| GET | `/api/products` | Справочник товаров |
| GET | `/api/marketplaces` | Справочник площадок |
| GET | `/api/marketplace-products?product_id=&marketplace=` | Внешние SKU товара на площадке |
| GET | `/api/health` | Health-check |

При `PUT` отсутствующий `external_id` сохраняет прежний идентификатор. Неизвестная площадка, отсутствующий или неоднозначный SKU возвращают 422 с понятным сообщением; конфликт внешнего ключа — 409; нехватка остатка — 422. Изменения в любом из этих случаев откатываются.

Дашборд дополнительно возвращает `daily` (выручка, себестоимость, расходы и прибыль по дням с продажами), `previous` (тот же набор показателей за период той же длины непосредственно перед выбранным) и `days_of_stock` у остатков.

## Ограничения и развитие

- Один пользователь и один склад; production потребует ролей, аудита и складских документов.
- Возвраты и финансовые операции спроектированы в целевой схеме, но не включены в рабочий UI.
- Расходы вводятся вручную суммами на продажу; следующий этап — фактические начисления площадок и сверка выплат.
- Полный пересчёт FIFO подходит для прототипа. При росте данных нужен пересчет конкретного товара от контрольной точки и материализованные отчётные срезы.
- SQLite в WAL допускает параллельные чтения, но остаётся БД с одним писателем; параллельные интеграции — на PostgreSQL.
- Налоги и общехозяйственные расходы не входят в управленческую прибыль по условию задания.
- Демо-данные покрывают только декабрь 2026, поэтому сравнение с предыдущим периодом для периода по умолчанию отображается как «Нет данных за прошлый период».

## Что сделано после ревью прототипа

| Направление | Что изменено |
|---|---|
| Упаковка репозитория | Удалены артефакты браузерного профиля и лишние `.db`, добавлены `.gitignore` и история коммитов; скриншоты пересняты с актуального UI |
| Расширяемость площадок | `marketplaces` вместо `CHECK`/`Literal`/хардкода в JS; `/api/marketplaces` |
| Корректность данных | `UNIQUE (marketplace, external_id, product_id)` для многотоварных отправлений; 422 на неоднозначный или отсутствующий SKU; явный `marketplace_product_id` |
| Полнота операций | `PUT`/`DELETE /api/receipts/{id}`, `DELETE /api/sales/{id}` с пересчётом FIFO и откатом; кнопки в UI |
| Устойчивость SQLite | `PRAGMA journal_mode=WAL` для файловой БД, тест на режим журнала |
| Аналитика | Дневная динамика, сравнение с предыдущим периодом, дни запаса, экспорт CSV, favicon |
| Документация | ER-диаграмма, DDL `sync_runs`/`raw_payloads`, актуализированы API, тесты и ограничения |

Ответы на задание №3: [docs/operations.md](docs/operations.md). Порядок развития: интеграции и возвраты → сверка выплат → склады и закупки → production-эксплуатация → ИИ-ассистент поверх проверенных показателей.
