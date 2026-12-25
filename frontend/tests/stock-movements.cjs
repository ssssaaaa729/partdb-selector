// Stock movement browser acceptance: dedicated action page, success notice and history.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('./helpers/local-browser.cjs');
const base = process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173';

async function setup() {
  const browser = await chromium.launch({ headless: true,
    executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  const page = await browser.newPage();
  await page.clock.install();
  const state = { amount: 8, zero: 0, revision: 10, mode: 'known', status: 'succeeded',
    failStockRead: false, requests: [], stockReads: 0, history: [] };

  const stock = () => {
    const records = [
      { record_id: 501, amount: state.mode === 'known' ? state.amount : null, stock_state: state.mode,
        instock_unknown: state.mode === 'unknown', location: 'A02-H1-L5', quantity_unit: 'piece' },
      { record_id: 502, amount: state.zero, stock_state: 'known', instock_unknown: false,
        location: 'A10-H3-L7', quantity_unit: 'piece' },
      { record_id: 503, amount: null, stock_state: 'unknown', instock_unknown: true,
        location: 'A11-H1-L4', quantity_unit: 'piece' },
      { record_id: 504, amount: 2, stock_state: 'known', instock_unknown: false,
        location: 'METRES', quantity_unit: 'unsupported' },
    ].map(record => ({ part_id: 77, location_id: record.record_id, origin: 'lots', ...record }));
    return { id: 77, stock: state.amount + state.zero + 2, stock_source: 'lots', stock_state: 'mixed',
      has_unknown_stock: true, locations: records, stock_by_location: records, location_notes: [],
      stock_source_loaded_at: '2026-12-24T08:00:00Z', stock_stale: false,
      stock_revision: String(state.revision), stock_error: null, stock_write_enabled: true,
      stock_write_reason: null, pending_record_ids: [] };
  };
  const detail = () => ({ ...stock(), name: 'AD8000', mpn: '', description: '资料保留', manufacturer: null,
    category: null, footprint: null, core_parameters: [], datasheet_links: [], partdb_url: null,
    updated_at: null, parameters: [], manufacturer_url: null });

  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/meta') return route.fulfill({ json: { site_title: '测试', demo_mode: false,
      stale: false, available: true, refreshing: false, counts: {}, partdb_public_url: '' } });
    if (path === '/api/parts/77/stock-movements') {
      const body = route.request().postDataJSON();
      state.requests.push(body);
      assert.equal(route.request().headers()['x-selector-stock-command'], '1');
      const before = body.record_id === 502 ? state.zero : state.amount;
      if (state.status === 'succeeded') {
        const next = before + (body.direction === 'take' ? -body.quantity : body.quantity);
        if (body.record_id === 502) state.zero = next; else state.amount = next;
      }
      state.revision++;
      const current = stock();
      if (state.status === 'pending') current.pending_record_ids = [body.record_id];
      return route.fulfill({ status: state.status === 'pending' ? 202 : 200, json: {
        ...body, part_id: 77, status: state.status,
        code: state.status === 'rejected' ? 'insufficient_stock' : state.status === 'pending' ? 'pending' : 'ok',
        message: state.status === 'rejected' ? '实时库存不足，本次未执行' : '结果',
        created_at: '2026-12-24T08:00:00Z', updated_at: '2026-12-24T08:00:01Z',
        location: body.record_id === 502 ? 'A10-H3-L7' : 'A02-H1-L5', before_amount: before,
        after_amount: state.status === 'succeeded' ? (body.record_id === 502 ? state.zero : state.amount) : null,
        stock: current,
      } });
    }
    if (path === '/api/parts/77/stock') {
      state.stockReads++;
      if (state.failStockRead) return route.fulfill({ status: 503, json: { detail: { message: '库存读取失败' } } });
      return route.fulfill({ json: stock() });
    }
    if (path === '/api/parts/77') return route.fulfill({ json: detail() });
    if (path === '/api/stock-history') return route.fulfill({ json: state.history });
    return route.fulfill({ json: [] });
  });

  await page.goto(base + '/parts/77');
  await page.locator('.stock-action-link').first().waitFor();
  const entry = id => page.locator('.stock-location-list li').filter({ hasText: `记录 #${id}` });
  return { browser, page, state, entry };
}

async function openAction(page, entry, recordId = 501) {
  await entry(recordId).getByRole('button', { name: '取用/归还', exact: true }).click();
  await page.waitForURL(`**/parts/77/stock/${recordId}/action`);
  await page.getByRole('heading', { name: '取用 / 归还' }).waitFor();
}

test('详情页只对可计数按个记录显示取用/归还按钮，独立页面支持选择方向和严格输入', async () => {
  const { browser, page, entry } = await setup();
  try {
    assert.equal(await entry(501).getByRole('button', { name: '取用/归还', exact: true }).isEnabled(), true);
    assert.equal(await entry(502).getByRole('button', { name: '取用/归还', exact: true }).isEnabled(), true);
    assert.equal(await entry(503).getByRole('button', { name: '取用/归还' }).count(), 0);
    assert.equal(await entry(504).getByRole('button', { name: '取用/归还' }).count(), 0);

    await openAction(page, entry, 501);
    assert.match(await page.locator('.stock-action-facts').innerText(), /AD8000/);
    assert.match(await page.locator('.stock-action-facts').innerText(), /A02-H1-L5/);
    assert.equal(await page.getByRole('radio', { name: '取用' }).isChecked(), true);
    assert.equal(await page.getByRole('button', { name: '确定', exact: true }).isDisabled(), true);

    await page.getByRole('textbox', { name: '操作数量' }).fill('0');
    await page.getByText('请输入大于 0 的整数').waitFor();
    await page.getByRole('textbox', { name: '操作数量' }).fill('9');
    await page.getByText('取用数量不能超过当前库存数量').waitFor();
    assert.equal(await page.getByRole('button', { name: '确定', exact: true }).isDisabled(), true);

    await page.getByRole('radio', { name: '归还' }).check();
    assert.equal(await page.getByRole('button', { name: '确定', exact: true }).isEnabled(), true);
  } finally { await browser.close(); }
});

test('取用成功后主动刷新、显示绿色成功通知十秒并在历史页可查看', async () => {
  const { browser, page, state, entry } = await setup();
  try {
    state.history = [{
      operation_id: 'history-operation-0001', part_id: 77, part_name: 'AD8000', record_id: 501,
      direction: 'take', quantity: 2, status: 'succeeded', code: 'ok', message: '操作已确认成功',
      created_at: '2026-12-24T08:00:00Z', updated_at: '2026-12-24T08:00:01Z',
      location: 'A02-H1-L5', before_amount: 8, after_amount: 6, stock: null,
    }];
    await page.evaluate(() => {
      window.__selectorSessionSentinel = 'keep-session';
      sessionStorage.setItem('selector-login-sentinel', 'keep-login');
    });
    await openAction(page, entry, 501);
    await page.getByRole('textbox', { name: '操作数量' }).fill('2');
    const readsBefore = state.stockReads;
    await page.getByRole('button', { name: '确定', exact: true }).click();

    const notice = page.locator('.el-notification').filter({ hasText: '操作成功！' });
    await notice.waitFor();
    assert.match(await notice.innerText(), /取用A02-H1-L5位置的AD8000器件2个/);
    assert.match(await notice.innerText(), /可在历史记录查看/);
    await page.waitForURL('**/parts/77');
    await page.getByText(/已计数 8 个/).waitFor();
    assert.equal(state.requests.length, 1);
    assert.deepEqual({ ...state.requests[0], operation_id: 'ID' }, {
      operation_id: 'ID', record_id: 501, direction: 'take', quantity: 2,
    });
    assert.ok(state.stockReads > readsBefore, 'success must trigger a fresh stock read');
    assert.equal(await page.evaluate(() => window.__selectorSessionSentinel), 'keep-session');
    assert.equal(await page.evaluate(() => sessionStorage.getItem('selector-login-sentinel')), 'keep-login');
    assert.equal(await page.locator('.stock-operation-recovery').count(), 0);

    await page.clock.runFor(10_500);
    assert.equal(await notice.count(), 0);

    await page.getByRole('link', { name: '历史记录', exact: true }).click();
    await page.waitForURL('**/history');
    const rows = page.locator('.history-entry');
    await rows.first().waitFor();
    assert.equal(await rows.count(), 1);
    assert.match(await rows.first().innerText(), /取用A02-H1-L5位置的AD8000器件2个/);
    assert.match(await rows.first().innerText(), /history-operation-0001/);
  } finally { await browser.close(); }
});

test('归还成功通知内容与页面同步正确', async () => {
  const { browser, page, state, entry } = await setup();
  try {
    await openAction(page, entry, 502);
    await page.getByRole('radio', { name: '归还' }).check();
    await page.getByRole('textbox', { name: '操作数量' }).fill('3');
    await page.getByRole('button', { name: '确定', exact: true }).click();
    const notice = page.locator('.el-notification').filter({ hasText: '操作成功！' });
    await notice.waitFor();
    assert.match(await notice.innerText(), /归还A10-H3-L7位置的AD8000器件3个/);
    assert.match(await notice.innerText(), /可在历史记录查看/);
    await page.waitForURL('**/parts/77');
    await page.getByText(/已计数 13 个/).waitFor();
    assert.equal(state.requests[0].direction, 'return');
    assert.equal(state.requests[0].quantity, 3);
  } finally { await browser.close(); }
});

test('明确拒绝不显示成功通知，保留填写结果并更新页面提示', async () => {
  const { browser, page, state, entry } = await setup();
  try {
    state.status = 'rejected';
    await openAction(page, entry, 501);
    await page.getByRole('textbox', { name: '操作数量' }).fill('2');
    await page.getByRole('button', { name: '确定', exact: true }).click();
    const notice = page.locator('.el-notification').filter({ hasText: '操作未执行' });
    await notice.waitFor();
    assert.match(await notice.innerText(), /实时库存不足，本次未执行/);
    assert.equal(await page.locator('.el-notification').filter({ hasText: '操作成功！' }).count(), 0);
    assert.equal(new URL(page.url()).pathname, '/parts/77/stock/501/action');
    assert.equal(await page.getByRole('textbox', { name: '操作数量' }).inputValue(), '2');
    assert.equal(state.requests.length, 1);
  } finally { await browser.close(); }
});
