const state = {
  dashboard: null,
  operations: null,
  products: [],
  marketplaces: [],
  marketplaceProducts: [],
  operationFilter: { productId: null, marketplace: null, reason: '' },
  initialDetailOpened: false,
  editingSaleId: null,
  editingExternalId: null,
  editingReceiptId: null,
  editingReceiptExternalId: null
};
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => document.querySelectorAll(selector);

function marketplaceTitle(code) {
  const found = state.marketplaces.find((item) => item.code === code);
  return found ? found.title : code;
}

function escapeHtml(value) {
  return String(value).replace(/[&<>'"]/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;'
  })[char]);
}

function money(kopecks) {
  const hasKopecks = Math.abs(kopecks % 100) > 0;
  return new Intl.NumberFormat('ru-RU', {
    style: 'currency', currency: 'RUB',
    minimumFractionDigits: hasKopecks ? 2 : 0,
    maximumFractionDigits: hasKopecks ? 2 : 0
  }).format(kopecks / 100);
}

function quantity(value) {
  return new Intl.NumberFormat('ru-RU').format(value);
}

function dateRu(value) {
  const [year, month, day] = value.split('-');
  return `${day}.${month}.${year}`;
}

function profitClass(value) {
  return value > 0 ? 'positive' : value < 0 ? 'negative' : '';
}

function margin(value) {
  return value === null ? '—' : `${new Intl.NumberFormat('ru-RU').format(value)}%`;
}

function ratioPercent(part, total) {
  return total ? Math.round(part / total * 10000) / 100 : null;
}

function emptyRow(columns, text = 'Нет операций за выбранный период') {
  return `<tr><td colspan="${columns}" class="empty-cell">${escapeHtml(text)}</td></tr>`;
}

function setDelta(selector, current, previous, invert = false) {
  const element = $(selector);
  if (!element) return;
  if (!previous) {
    element.textContent = 'Нет данных за прошлый период';
    element.className = 'kpi-delta';
    return;
  }
  const change = Math.round((current - previous) / Math.abs(previous) * 1000) / 10;
  const sign = change > 0 ? '+' : change < 0 ? '−' : '';
  const label = change === 0
    ? 'без изменений'
    : `${sign}${new Intl.NumberFormat('ru-RU').format(Math.abs(change))}%`;
  element.textContent = `${label} к прошлому периоду`;
  const good = invert ? change < 0 : change > 0;
  const bad = invert ? change > 0 : change < 0;
  element.className = `kpi-delta${good ? ' good' : bad ? ' bad' : ''}`;
}

function renderDaily(daily) {
  const container = $('#daily-chart');
  if (!daily.length) {
    container.innerHTML = '<p class="muted">Нет продаж за выбранный период</p>';
    return;
  }
  const maxValue = Math.max(...daily.map((day) => Math.max(day.revenue_kopecks, Math.abs(day.profit_kopecks))), 1);
  container.innerHTML = `<div class="daily-bars">${daily.map((day) => {
    const revenueHeight = Math.max(day.revenue_kopecks / maxValue * 100, 1.5);
    const profitHeight = Math.max(Math.abs(day.profit_kopecks) / maxValue * 100, 1.5);
    const title = `${dateRu(day.date)} · выручка ${money(day.revenue_kopecks)} · прибыль ${money(day.profit_kopecks)}`;
    return `<div class="daily-day" title="${escapeHtml(title)}">
      <div class="daily-bar-group">
        <div class="daily-bar revenue" style="height:${revenueHeight.toFixed(1)}%"></div>
        <div class="daily-bar profit${day.profit_kopecks < 0 ? ' loss' : ''}" style="height:${profitHeight.toFixed(1)}%"></div>
      </div>
      <span class="daily-label">${dateRu(day.date).slice(0, 5)}</span>
    </div>`;
  }).join('')}</div>`;
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers }
  });
  if (!response.ok) {
    let message = `Ошибка запроса: ${response.status}`;
    try {
      const body = await response.json();
      if (typeof body.detail === 'string') message = body.detail;
      else if (Array.isArray(body.detail)) message = body.detail.map((item) => item.msg).join('; ');
    } catch (_) { }
    throw new Error(message);
  }
  return response.json();
}

let toastTimer;
function showToast(message, isError = false) {
  const toast = $('#toast');
  clearTimeout(toastTimer);
  toast.textContent = message;
  toast.className = `toast visible${isError ? ' error' : ''}`;
  toastTimer = setTimeout(() => { toast.className = 'toast'; }, 5000);
}

function periodQuery() {
  return new URLSearchParams({ from: $('#date-from').value, to: $('#date-to').value });
}

function renderDashboard(data) {
  const totals = data.totals;
  $('#kpi-profit').textContent = money(totals.profit_kopecks);
  $('#kpi-margin').textContent = `Маржинальность ${margin(totals.margin_percent)}`;
  $('#kpi-revenue').textContent = money(totals.revenue_kopecks);
  $('#kpi-quantity').textContent = `${quantity(totals.quantity)} ед. продано`;
  $('#kpi-cogs').textContent = money(totals.cogs_kopecks);
  $('#kpi-expenses').textContent = money(totals.expenses_kopecks);
  $('#kpi-inventory').textContent = money(totals.inventory_value_kopecks);
  $('#kpi-inventory-quantity').textContent = `${quantity(totals.inventory_quantity)} ед. на конец периода`;
  $('#inventory-as-of').textContent = `По состоянию на ${dateRu(data.period.to)}`;

  const previous = data.previous ? data.previous.totals : null;
  setDelta('#kpi-profit-delta', totals.profit_kopecks, previous ? previous.profit_kopecks : 0);
  setDelta('#kpi-revenue-delta', totals.revenue_kopecks, previous ? previous.revenue_kopecks : 0);
  setDelta('#kpi-cogs-delta', totals.cogs_kopecks, previous ? previous.cogs_kopecks : 0, true);
  setDelta('#kpi-expenses-delta', totals.expenses_kopecks, previous ? previous.expenses_kopecks : 0, true);
  renderDaily(data.daily || []);

  $('#products-body').innerHTML = data.by_product.length ? data.by_product.map((item) => `
    <tr>
      <td><button class="table-link" type="button" data-filter-product="${item.product_id}">${escapeHtml(item.label)}</button></td>
      <td class="num">${quantity(item.quantity)} шт.</td>
      <td class="num">${money(item.revenue_kopecks)}</td>
      <td class="num">${money(item.cogs_kopecks)}</td>
      <td class="num">${money(item.expenses_kopecks)}</td>
      <td class="num">${margin(item.expense_ratio_percent)}</td>
      <td class="num"><strong class="${profitClass(item.profit_kopecks)}">${money(item.profit_kopecks)}</strong></td>
      <td class="num">${margin(item.margin_percent)}</td>
    </tr>`).join('') : emptyRow(8);

  const expenses = [
    { name: 'Комиссия', key: 'commission_kopecks', color: '#3468c0' },
    { name: 'Логистика', key: 'logistics_kopecks', color: '#d48236' },
    { name: 'Реклама', key: 'advertising_kopecks', color: '#7b61a8' }
  ];
  const maxExpense = Math.max(...expenses.map((item) => data.expenses[item.key]), 1);
  $('#expense-breakdown').innerHTML = expenses.map((item) => {
    const value = data.expenses[item.key];
    const share = totals.expenses_kopecks ? value / totals.expenses_kopecks * 100 : 0;
    return `<div class="expense-item">
      <div class="expense-item-head"><span>${item.name}</span><strong>${money(value)}</strong></div>
      <div class="expense-track"><div class="expense-fill" style="width:${value / maxExpense * 100}%;--bar-color:${item.color}"></div></div>
      <div class="expense-percent">${margin(Math.round(share * 10) / 10)} всех расходов площадок</div>
    </div>`;
  }).join('');
  $('#expense-total').textContent = money(totals.expenses_kopecks);

  $('#marketplace-cards').innerHTML = data.by_marketplace.length ? data.by_marketplace.map((item) => `
    <article class="marketplace-card">
      <div class="marketplace-head">
        <h3><button class="card-link" type="button" data-filter-marketplace="${escapeHtml(item.marketplace)}">${escapeHtml(marketplaceTitle(item.marketplace))}</button></h3>
        <span class="marketplace-profit ${profitClass(item.profit_kopecks)}">${money(item.profit_kopecks)}</span>
      </div>
      <div class="marketplace-stats">
        <div><span>Выручка</span><strong>${money(item.revenue_kopecks)}</strong></div>
        <div><span>Себестоимость</span><strong>${money(item.cogs_kopecks)}</strong></div>
        <div><span>Расходы МП</span><strong>${money(item.expenses_kopecks)}</strong></div>
        <div><span>Расходы / выручка</span><strong>${margin(item.expense_ratio_percent)}</strong></div>
        <div><span>Маржинальность</span><strong>${margin(item.margin_percent)}</strong></div>
      </div>
    </article>`).join('') : '<p class="muted">Нет продаж за выбранный период</p>';

  $('#inventory-body').innerHTML = data.inventory.length ? data.inventory.map((item) => `
    <tr>
      <td><strong>${escapeHtml(item.product_name)}</strong></td>
      <td class="num">${quantity(item.quantity)} шт.</td>
      <td class="num"><strong>${money(item.value_kopecks)}</strong></td>
      <td class="num">${item.days_of_stock === null || item.days_of_stock === undefined ? '—' : quantity(item.days_of_stock)}</td>
      <td><div class="lot-list">${item.lots.map((lot) => `<span class="lot-chip">${dateRu(lot.received_on)} · ${lot.quantity} шт. × ${money(lot.unit_cost_kopecks)}</span>`).join('')}</div></td>
    </tr>`).join('') : emptyRow(5, 'Товарных остатков нет');
}

function activateTab(name) {
  $$('.tab').forEach((tab) => {
    const active = tab.dataset.tab === name;
    tab.classList.toggle('active', active);
    tab.setAttribute('aria-selected', String(active));
  });
  $('#sales-panel').classList.toggle('hidden', name !== 'sales');
  $('#receipts-panel').classList.toggle('hidden', name !== 'receipts');
}

let highlightScrollTimer;
let highlightRemoveTimer;

function scrollAndHighlight(selector) {
  const target = $(selector);
  if (!target) return;
  clearTimeout(highlightScrollTimer);
  clearTimeout(highlightRemoveTimer);
  $$('.panel-highlight').forEach((item) => item.classList.remove('panel-highlight'));

  target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  highlightScrollTimer = setTimeout(() => {
    target.classList.add('panel-highlight');
    highlightRemoveTimer = setTimeout(() => target.classList.remove('panel-highlight'), 1800);
  }, 320);
}

function applyOperationFilter(filter, shouldScroll = true) {
  state.operationFilter = filter;
  if (state.operations) renderOperations(state.operations);
  if (filter.marketplace || filter.productId || filter.reason) activateTab('sales');
  if (shouldScroll) scrollAndHighlight('#operations');
}

function renderOperations(data) {
  const filter = state.operationFilter;
  const sales = data.sales.filter((sale) =>
    (!filter.productId || sale.product_id === filter.productId) &&
    (!filter.marketplace || sale.marketplace === filter.marketplace)
  );
  const receipts = filter.marketplace
    ? []
    : data.receipts.filter((receipt) => !filter.productId || receipt.product_id === filter.productId);

  const hasFilter = Boolean(filter.productId || filter.marketplace || filter.reason);
  $('#operation-filter-bar').classList.toggle('hidden', !hasFilter);
  if (hasFilter) {
    const label = filter.reason || `Продаж по фильтру: ${sales.length}`;
    $('#operation-filter-text').textContent = `${label}. Показано продаж: ${sales.length} из ${data.sales.length}.`;
  }

  $('#sales-body').innerHTML = sales.length ? sales.map((sale) => `
    <tr>
      <td>${dateRu(sale.sold_on)}</td>
      <td><span class="badge ${sale.marketplace === 'WB' ? 'wb' : ''}">${escapeHtml(marketplaceTitle(sale.marketplace))}</span></td>
      <td><button class="table-link" type="button" data-filter-product="${sale.product_id}">${escapeHtml(sale.product_name)}</button></td>
      <td class="num">${sale.quantity} шт.</td>
      <td class="num">${money(sale.revenue_kopecks)}</td>
      <td class="num">${money(sale.cogs_kopecks)}</td>
      <td class="num">${money(sale.expenses_kopecks)}</td>
      <td class="num"><strong class="${profitClass(sale.profit_kopecks)}">${money(sale.profit_kopecks)}</strong></td>
      <td><div class="operation-actions"><button class="detail-button" data-sale-id="${sale.id}" type="button">Расчёт</button><button class="detail-button" data-edit-sale-id="${sale.id}" type="button">Изменить</button><button class="detail-button danger" data-delete-sale-id="${sale.id}" type="button">Удалить</button></div></td>
    </tr>`).join('') : emptyRow(9, hasFilter ? 'По текущему фильтру продаж не найдено' : 'Нет операций за выбранный период');

  if (sales.length) {
    const sum = (key) => sales.reduce((acc, sale) => acc + sale[key], 0);
    const revenue = sum('revenue_kopecks');
    const cogs = sum('cogs_kopecks');
    const expenses = sum('expenses_kopecks');
    const profit = sum('profit_kopecks');
    $('#sales-summary').innerHTML = `
      <tr>
        <td colspan="4">Итого по показанным продажам (${sales.length})</td>
        <td class="num">${money(revenue)}</td>
        <td class="num">${money(cogs)}</td>
        <td class="num">${money(expenses)}</td>
        <td class="num ${profitClass(profit)}">${money(profit)} · ${margin(ratioPercent(profit, revenue))}</td>
        <td></td>
      </tr>`;
  } else {
    $('#sales-summary').innerHTML = '';
  }

  const receiptsEmptyText = filter.marketplace
    ? 'Поступления не привязаны к площадке — сбросьте фильтр площадки'
    : 'Нет поступлений за выбранный период';
  $('#receipts-body').innerHTML = receipts.length ? receipts.map((receipt) => `
    <tr>
      <td>${dateRu(receipt.received_on)}</td>
      <td><strong>${escapeHtml(receipt.product_name)}</strong></td>
      <td class="num">${receipt.quantity} шт.</td>
      <td class="num">${money(receipt.unit_cost_kopecks)}</td>
      <td class="num"><strong>${money(receipt.total_cost_kopecks)}</strong></td>
      <td><div class="operation-actions"><button class="detail-button" data-edit-receipt-id="${receipt.id}" type="button">Изменить</button><button class="detail-button danger" data-delete-receipt-id="${receipt.id}" type="button">Удалить</button></div></td>
    </tr>`).join('') : emptyRow(6, receiptsEmptyText);
}

async function loadAll() {
  const stateElement = $('.system-state');
  stateElement.className = 'system-state';
  $('#system-status').textContent = 'Обновляем данные';
  try {
    const query = periodQuery();
    const [dashboard, operations] = await Promise.all([
      api(`/api/dashboard?${query}`),
      api(`/api/operations?${query}`)
    ]);
    state.dashboard = dashboard;
    state.operations = operations;
    renderDashboard(dashboard);
    renderOperations(operations);
    stateElement.className = 'system-state ready';
    $('#system-status').textContent = 'Данные актуальны';

    const saleParam = new URLSearchParams(window.location.search).get('sale');
    if (!state.initialDetailOpened && saleParam && /^\d+$/.test(saleParam)) {
      state.initialDetailOpened = true;
      await showSaleDetail(Number(saleParam));
    }
  } catch (error) {
    stateElement.className = 'system-state error';
    $('#system-status').textContent = 'Ошибка загрузки';
    showToast(error.message, true);
  }
}

async function loadReferences() {
  const [products, marketplaces, marketplaceProducts] = await Promise.all([
    api('/api/products'),
    api('/api/marketplaces'),
    api('/api/marketplace-products')
  ]);
  state.products = products;
  state.marketplaces = marketplaces;
  state.marketplaceProducts = marketplaceProducts;
  $$('.product-select').forEach((select) => {
    select.innerHTML = state.products.map((product) => `<option value="${product.id}">${escapeHtml(product.name)} · ${escapeHtml(product.sku)}</option>`).join('');
  });
  $$('select[name="marketplace"]').forEach((select) => {
    const current = select.value;
    select.innerHTML = state.marketplaces
      .map((item) => `<option value="${escapeHtml(item.code)}">${escapeHtml(item.title)}</option>`)
      .join('');
    if (current) select.value = current;
  });
  refreshSkuOptions();
}

function refreshSkuOptions(selectedId = null) {
  const select = $('#sale-sku');
  if (!select) return;
  const form = $('#sale-form').elements;
  const productId = Number(form.product_id.value);
  const marketplace = form.marketplace.value;
  const options = state.marketplaceProducts.filter(
    (item) => item.product_id === productId && item.marketplace === marketplace
  );
  if (!options.length) {
    select.innerHTML = '<option value="">— нет SKU на площадке —</option>';
    return;
  }
  select.innerHTML = options
    .map((item) => `<option value="${item.id}">${escapeHtml(item.external_id)}</option>`)
    .join('');
  if (selectedId) select.value = String(selectedId);
}

async function showSaleDetail(saleId) {
  try {
    const detail = await api(`/api/sales/${saleId}`);
    const sale = detail.sale;
    $('#detail-title').textContent = `${sale.product_name} · ${dateRu(sale.sold_on)}`;
    const productExternalId = sale.marketplace_product_external_id
      ? `<span>ID товара на площадке: ${escapeHtml(sale.marketplace_product_external_id)}</span>`
      : '';
    $('#sale-detail').innerHTML = `
      <div class="detail-summary">
        <span class="badge ${sale.marketplace === 'WB' ? 'wb' : ''}">${escapeHtml(marketplaceTitle(sale.marketplace))}</span>
        <span>${sale.external_id ? `Операция: ${escapeHtml(sale.external_id)}` : ''}</span>
        ${productExternalId}
      </div>
      <div class="formula-list">
        <div class="formula-row"><span>Выручка</span><strong>${sale.quantity} × ${money(sale.unit_price_kopecks)} = ${money(sale.revenue_kopecks)}</strong></div>
        <div class="formula-row"><span>Себестоимость FIFO</span><strong>− ${money(sale.cogs_kopecks)}</strong></div>
        <div class="formula-row"><span>Комиссия</span><strong>− ${money(sale.commission_kopecks)}</strong></div>
        <div class="formula-row"><span>Логистика</span><strong>− ${money(sale.logistics_kopecks)}</strong></div>
        <div class="formula-row"><span>Реклама</span><strong>− ${money(sale.advertising_kopecks)}</strong></div>
        <div class="formula-row total"><span>Прибыль</span><strong>${money(sale.profit_kopecks)}</strong></div>
      </div>
      <h3 class="detail-subtitle">Какие закупочные партии списаны</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>Партия</th><th>Дата поступления</th><th class="num">Кол-во</th><th class="num">Закупочная цена</th><th class="num">Себестоимость</th></tr></thead>
        <tbody>${detail.allocations.map((lot) => `<tr><td>#${lot.receipt_id}</td><td>${dateRu(lot.received_on)}</td><td class="num">${lot.quantity} шт.</td><td class="num">${money(lot.unit_cost_kopecks)}</td><td class="num"><strong>${money(lot.total_cost_kopecks)}</strong></td></tr>`).join('')}</tbody>
      </table></div>
      <p class="detail-note">Комиссия, логистика и реклама заданы суммами на всю продажу и не умножаются на количество. Себестоимость рассчитана по хронологии продаж и поступлений.</p>`;
    $('#detail-dialog').showModal();
  } catch (error) {
    showToast(error.message, true);
  }
}

function openNewReceipt() {
  state.editingReceiptId = null;
  state.editingReceiptExternalId = null;
  $('#receipt-form').reset();
  $('#receipt-dialog-title').textContent = 'Добавить поступление';
  $('#receipt-submit').textContent = 'Сохранить поступление';
  $('#receipt-dialog').showModal();
}

function openReceiptEditor(receiptId) {
  const receipt = (state.operations ? state.operations.receipts : []).find((item) => item.id === receiptId);
  if (!receipt) {
    showToast('Поступление не найдено в текущем периоде', true);
    return;
  }
  state.editingReceiptId = receiptId;
  state.editingReceiptExternalId = receipt.external_id;
  const fields = $('#receipt-form').elements;
  fields.product_id.value = String(receipt.product_id);
  fields.received_on.value = receipt.received_on;
  fields.quantity.value = receipt.quantity;
  fields.unit_cost.value = receipt.unit_cost_kopecks / 100;
  $('#receipt-dialog-title').textContent = 'Изменить поступление';
  $('#receipt-submit').textContent = 'Сохранить изменения';
  $('#receipt-dialog').showModal();
}

function openNewSale() {
  state.editingSaleId = null;
  state.editingExternalId = null;
  $('#sale-form').reset();
  $('#sale-dialog-title').textContent = 'Добавить продажу';
  $('#sale-submit').textContent = 'Сохранить продажу';
  refreshSkuOptions();
  $('#sale-dialog').showModal();
}

async function openSaleEditor(saleId) {
  try {
    const { sale } = await api(`/api/sales/${saleId}`);
    state.editingSaleId = saleId;
    state.editingExternalId = sale.external_id;
    const fields = $('#sale-form').elements;
    fields.product_id.value = String(sale.product_id);
    fields.marketplace.value = sale.marketplace;
    fields.sold_on.value = sale.sold_on;
    fields.quantity.value = sale.quantity;
    fields.unit_price.value = sale.unit_price_kopecks / 100;
    ['commission', 'logistics', 'advertising'].forEach((key) => {
      fields[key].value = sale[`${key}_kopecks`] / 100;
    });
    refreshSkuOptions(sale.marketplace_product_id);
    $('#sale-dialog-title').textContent = 'Изменить продажу';
    $('#sale-submit').textContent = 'Сохранить изменения';
    $('#sale-dialog').showModal();
  } catch (error) {
    showToast(error.message, true);
  }
}

function formPayload(form) {
  const values = Object.fromEntries(new FormData(form).entries());
  ['product_id', 'quantity'].forEach((key) => { values[key] = Number(values[key]); });
  ['unit_cost', 'unit_price', 'commission', 'logistics', 'advertising'].forEach((key) => {
    if (key in values) values[key] = Number(values[key]);
  });
  if ('marketplace_product_id' in values) {
    values.marketplace_product_id = values.marketplace_product_id ? Number(values.marketplace_product_id) : null;
  }
  return values;
}

async function submitOperation(event, url, dialogId, successMessage, method = 'POST', externalId = null) {
  event.preventDefault();
  const form = event.target;
  const submit = form.querySelector('[type="submit"]');
  const values = formPayload(form);
  if (externalId) values.external_id = externalId;
  submit.disabled = true;
  try {
    await api(url, { method, body: JSON.stringify(values) });
    $(`#${dialogId}`).close();

    const operationDate = values.received_on || values.sold_on;
    const fromInput = $('#date-from');
    const toInput = $('#date-to');
    let periodExpanded = false;
    if (operationDate < fromInput.value) {
      fromInput.value = operationDate;
      periodExpanded = true;
    }
    if (operationDate > toInput.value) {
      toInput.value = operationDate;
      periodExpanded = true;
    }
    state.operationFilter = { productId: null, marketplace: null, reason: '' };
    await loadAll();
    if (dialogId === 'sale-dialog') {
      state.editingSaleId = null;
      state.editingExternalId = null;
    }
    if (dialogId === 'receipt-dialog') {
      state.editingReceiptId = null;
      state.editingReceiptExternalId = null;
    }
    showToast(periodExpanded
      ? `${successMessage} Период фильтра расширен до даты операции.`
      : successMessage);
  } catch (error) {
    showToast(error.message, true);
  } finally {
    submit.disabled = false;
  }
}

$('#period-form').addEventListener('submit', (event) => {
  event.preventDefault();
  if ($('#date-from').value > $('#date-to').value) {
    showToast('Дата начала должна быть не позже даты окончания', true);
    return;
  }
  loadAll();
});

$('#open-receipt').addEventListener('click', openNewReceipt);
$('#open-sale').addEventListener('click', openNewSale);
$('#receipt-form').addEventListener('submit', (event) => {
  const editing = state.editingReceiptId !== null;
  submitOperation(
    event,
    editing ? `/api/receipts/${state.editingReceiptId}` : '/api/receipts',
    'receipt-dialog',
    editing ? 'Поступление обновлено. FIFO и показатели пересчитаны.' : 'Поступление добавлено. Показатели пересчитаны.',
    editing ? 'PUT' : 'POST',
    editing ? state.editingReceiptExternalId : null
  );
});
$('#sale-form').addEventListener('submit', (event) => {
  const editing = state.editingSaleId !== null;
  submitOperation(
    event,
    editing ? `/api/sales/${state.editingSaleId}` : '/api/sales',
    'sale-dialog',
    editing ? 'Продажа обновлена. FIFO и показатели пересчитаны.' : 'Продажа добавлена. FIFO и показатели пересчитаны.',
    editing ? 'PUT' : 'POST',
    editing ? state.editingExternalId : null
  );
});
$('#sale-form').addEventListener('change', (event) => {
  if (event.target.matches('select[name="product_id"], select[name="marketplace"]')) {
    refreshSkuOptions();
  }
});

function csvCell(value) {
  const text = String(value ?? '');
  return /[";\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function rub(kopecks) {
  return (kopecks / 100).toFixed(2).replace('.', ',');
}

function exportSalesCsv() {
  const sales = state.operations ? state.operations.sales : [];
  if (!sales.length) {
    showToast('Нет продаж за выбранный период для экспорта', true);
    return;
  }
  const header = ['Дата', 'Площадка', 'Товар', 'Количество', 'Выручка, ₽', 'Себестоимость, ₽', 'Расходы, ₽', 'Прибыль, ₽', 'Маржа, %', 'Операция'];
  const rows = sales.map((sale) => [
    sale.sold_on,
    marketplaceTitle(sale.marketplace),
    sale.product_name,
    sale.quantity,
    rub(sale.revenue_kopecks),
    rub(sale.cogs_kopecks),
    rub(sale.expenses_kopecks),
    rub(sale.profit_kopecks),
    sale.margin_percent === null ? '' : sale.margin_percent,
    sale.external_id
  ]);
  const csv = [header, ...rows].map((row) => row.map(csvCell).join(';')).join('\r\n');
  const blob = new Blob([`\uFEFF${csv}`], { type: 'text/csv;charset=utf-8;' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = `expim-sales-${$('#date-from').value}_${$('#date-to').value}.csv`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(link.href);
  showToast(`Экспортировано продаж: ${sales.length}`);
}

$('#export-csv').addEventListener('click', exportSalesCsv);

async function deleteOperation(url, confirmText, successMessage) {
  if (!window.confirm(confirmText)) return;
  try {
    await api(url, { method: 'DELETE' });
    await loadAll();
    showToast(successMessage);
  } catch (error) {
    showToast(error.message, true);
  }
}

document.addEventListener('click', (event) => {
  const productButton = event.target.closest('[data-filter-product]');
  if (productButton) {
    applyOperationFilter({
      productId: Number(productButton.dataset.filterProduct),
      marketplace: null,
      reason: 'Продажи выбранного товара за выбранный период'
    });
    return;
  }

  const marketplaceButton = event.target.closest('[data-filter-marketplace]');
  if (marketplaceButton) {
    applyOperationFilter({
      productId: null,
      marketplace: marketplaceButton.dataset.filterMarketplace,
      reason: 'Продажи выбранного маркетплейса за выбранный период'
    });
    return;
  }

  const drillButton = event.target.closest('[data-drill]');
  if (drillButton) {
    const kind = drillButton.dataset.drill;
    if (kind === 'inventory') {
      scrollAndHighlight('#inventory');
      return;
    }
    const reasons = {
      profit: 'Показаны все продажи периода, из которых сложилась чистая прибыль',
      revenue: 'Показаны все продажи периода, формирующие выручку',
      cogs: 'Показаны продажи периода; кнопка «Расчёт» показывает списанные FIFO-партии',
      expenses: 'Показаны продажи периода, по которым начислены комиссия, логистика и реклама'
    };
    applyOperationFilter({ productId: null, marketplace: null, reason: reasons[kind] || '' });
  }
});

$$('.topnav a').forEach((link) => link.addEventListener('click', (event) => {
  const href = link.getAttribute('href');
  if (href && href.startsWith('#') && $(href)) {
    event.preventDefault();
    scrollAndHighlight(href);
  }
}));

$('#reset-operation-filter').addEventListener('click', () => {
  applyOperationFilter({ productId: null, marketplace: null, reason: '' }, false);
});
$('#sales-body').addEventListener('click', (event) => {
  const detailButton = event.target.closest('[data-sale-id]');
  if (detailButton) {
    showSaleDetail(Number(detailButton.dataset.saleId));
    return;
  }
  const editButton = event.target.closest('[data-edit-sale-id]');
  if (editButton) {
    openSaleEditor(Number(editButton.dataset.editSaleId));
    return;
  }
  const deleteButton = event.target.closest('[data-delete-sale-id]');
  if (deleteButton) {
    deleteOperation(
      `/api/sales/${deleteButton.dataset.deleteSaleId}`,
      'Удалить продажу? FIFO-партии и все показатели будут пересчитаны.',
      'Продажа удалена. FIFO и показатели пересчитаны.'
    );
  }
});

$('#receipts-body').addEventListener('click', (event) => {
  const editButton = event.target.closest('[data-edit-receipt-id]');
  if (editButton) {
    openReceiptEditor(Number(editButton.dataset.editReceiptId));
    return;
  }
  const deleteButton = event.target.closest('[data-delete-receipt-id]');
  if (deleteButton) {
    deleteOperation(
      `/api/receipts/${deleteButton.dataset.deleteReceiptId}`,
      'Удалить поступление? Если на него опираются продажи, удаление будет отклонено.',
      'Поступление удалено. FIFO и показатели пересчитаны.'
    );
  }
});

$$('[data-close]').forEach((button) => button.addEventListener('click', () => $(`#${button.dataset.close}`).close()));
$$('dialog').forEach((dialog) => dialog.addEventListener('click', (event) => {
  if (event.target === dialog) {
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  }
}));

$$('.tab').forEach((tab) => tab.addEventListener('click', () => activateTab(tab.dataset.tab)));

Promise.all([loadReferences(), loadAll()]).catch((error) => showToast(error.message, true));
