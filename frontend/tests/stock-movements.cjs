// Ticket 05 browser acceptance. Run centrally against an already-started Vite server.
// API routes are controlled fixtures, NOT proof of a real upstream's atomicity.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');

async function setup() {
  const browser = await chromium.launch({ headless: true,
    executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  const page = await browser.newPage();
  await page.clock.install();
  const state = { amount: 8, zero: 0, revision: 10, mode: 'known', status: 'succeeded',
    readFail: false, requests: [], holdRead: null, holdCommand: null };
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
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/meta') return route.fulfill({ json: { site_title: '测试', demo_mode: false,
      stale: false, available: true, refreshing: false, counts: {}, partdb_public_url: '' } });
    if (path === '/api/parts/77/stock-movements') {
      const body = route.request().postDataJSON();
      state.requests.push(body);
      assert.equal(route.request().headers()['x-selector-stock-command'], '1');
      if (state.holdCommand) await state.holdCommand;
      const before = body.record_id === 502 ? state.zero : state.amount;
      if (state.status === 'succeeded') {
        const next = before + (body.direction === 'take' ? -body.quantity : body.quantity);
        if (body.record_id === 502) state.zero = next; else state.amount = next;
      }
      state.revision++;
      const current = stock();
      if (state.status === 'pending') current.pending_record_ids = [body.record_id];
      if (state.readFail) {
        current.stock = null; current.stock_state = 'unavailable'; current.stock_stale = true;
        current.stock_error = '变动后的库存余额尚未核实';
        current.stock_by_location = current.stock_by_location.map(record => record.stock_state === 'known'
          ? { ...record, amount: null, stock_state: 'invalid' } : record);
        current.locations = current.stock_by_location;
      }
      return route.fulfill({ status: state.status === 'pending' ? 202 : 200, json: {
        ...body, part_id: 77, status: state.status,
        code: state.status === 'rejected' ? 'insufficient_stock' : state.status === 'pending' ? 'pending' : 'ok',
        message: state.status === 'rejected' ? '实时库存不足，本次未执行' : '结果',
        created_at: '2026-12-24T08:00:00Z', updated_at: '2026-12-24T08:00:01Z',
        location: 'A02-H1-L5', before_amount: before,
        after_amount: state.status === 'succeeded' ? state.amount : null, stock: current,
      } });
    }
    if (path === '/api/parts/77/stock') {
      const captured = stock();
      if (state.holdRead) await state.holdRead;
      return route.fulfill({ json: captured });
    }
    if (path === '/api/parts/77') return route.fulfill({ json: { ...stock(), name: 'AD8000',
      mpn: '', description: '资料保留', manufacturer: null, category: null, footprint: null,
      core_parameters: [], datasheet_links: [], partdb_url: null, updated_at: null,
      parameters: [], manufacturer_url: null } });
    return route.fulfill({ json: [] });
  });
  await page.goto((process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173') + '/parts/77');
  await page.locator('.stock-record-actions[data-record-id="501"]').waitFor();
  const row = id => page.locator(`.stock-record-actions[data-record-id="${id}"]`);
  const dialog = () => page.getByRole('dialog');
  return { browser, page, state, row, dialog };
}

test('领用归零、零库存仅归还、未知与非个单位无数量按钮，严格输入与稳定目标', async () => {
  const { browser, page, state, row, dialog } = await setup();
  try {
    assert.equal(await row(503).getByRole('button').count(), 0);
    assert.equal(await row(504).getByRole('button').count(), 0);
    assert.equal(await row(502).getByRole('button', { name: '领用', exact: true }).isDisabled(), true);
    assert.equal(await row(502).getByRole('button', { name: '归还', exact: true }).isEnabled(), true);
    await row(501).getByRole('button', { name: '领用', exact: true }).click();
    assert.match(await dialog().innerText(), /AD8000[\s\S]*A02-H1-L5[\s\S]*#501/);
    for (const value of ['', '0', '-1', '1.5', '1e2', 'abc', '9007199254740992', '12345678901234567']) {
      await dialog().getByRole('textbox', { name: '操作数量' }).fill(value);
      assert.equal(await dialog().getByRole('button', { name: '确认领用' }).isDisabled(), true);
    }
    await dialog().getByRole('textbox', { name: '操作数量' }).fill('8');
    await dialog().getByRole('button', { name: '确认领用' }).click();
    await dialog().waitFor({ state: 'hidden' });
    assert.equal(state.requests.length, 1);
    assert.deepEqual({ ...state.requests[0], operation_id: 'ID' },
      { operation_id: 'ID', record_id: 501, direction: 'take', quantity: 8 });
    assert.equal(await row(501).getByRole('button', { name: '领用', exact: true }).isDisabled(), true);
    await row(502).getByRole('button', { name: '归还', exact: true }).click();
    await dialog().getByRole('textbox', { name: '操作数量' }).fill('3');
    await dialog().getByRole('button', { name: '确认归还' }).click();
    await dialog().waitFor({ state: 'hidden' });
    assert.equal(state.requests[1].record_id, 502);
    assert.notEqual(state.requests[0].operation_id, state.requests[1].operation_id);
    assert.match(await page.locator('.stock-card__number').innerText(), /已计数 5/);
  } finally { await browser.close(); }
});

test('刷新保留输入；尚未提交时变为免计数停止提交', async () => {
  const { browser, page, state, row, dialog } = await setup();
  try {
    await row(501).getByRole('button', { name: '领用', exact: true }).click();
    await dialog().getByRole('textbox', { name: '操作数量' }).fill('3');
    state.amount = 5; state.revision++;
    await page.clock.runFor(30_000);
    await dialog().getByText('5 个', { exact: true }).waitFor();
    assert.equal(await dialog().getByRole('textbox', { name: '操作数量' }).inputValue(), '3');
    state.mode = 'unknown'; state.revision++;
    await page.clock.runFor(30_000);
    await dialog().getByText('该记录已改为免计数取用，无需提交数量').waitFor();
    assert.equal(await dialog().getByRole('button', { name: '确认领用' }).isDisabled(), true);
    assert.equal(state.requests.length, 0);
  } finally { await browser.close(); }
});

test('明确拒绝保留输入并显示实时不足', async () => {
  const { browser, state, row, dialog } = await setup();
  try {
    await row(501).getByRole('button', { name: '领用', exact: true }).click();
    await dialog().getByRole('textbox', { name: '操作数量' }).fill('2');
    state.amount = 1; state.status = 'rejected';
    await dialog().getByRole('button', { name: '确认领用' }).click();
    await dialog().getByText('实时库存不足，本次未执行').waitFor();
    assert.equal(await dialog().getByRole('textbox', { name: '操作数量' }).inputValue(), '2');
    assert.equal(state.requests.length, 1);
  } finally { await browser.close(); }
});

test('已发送后模式变未知仍保持本次pending，禁止新命令与自动重发', async () => {
  const { browser, page, state, row, dialog } = await setup();
  try {
    await row(501).getByRole('button', { name: '领用', exact: true }).click();
    await dialog().getByRole('textbox', { name: '操作数量' }).fill('2');
    state.status = 'pending'; state.mode = 'unknown';
    await dialog().getByRole('button', { name: '确认领用' }).click();
    await dialog().getByText('正在核实本次操作结果，请勿重复提交；当前未自动重发', { exact: true }).first().waitFor();
    assert.equal(await dialog().getByRole('button', { name: '确认领用' }).isDisabled(), true);
    await page.clock.runFor(60_000);
    assert.equal(state.requests.length, 1);
  } finally { await browser.close(); }
});

test('操作成功但余额读取失败不改报失败、不显示推算余额', async () => {
  const { browser, page, state, row, dialog } = await setup();
  try {
    await row(501).getByRole('button', { name: '领用', exact: true }).click();
    await dialog().getByRole('textbox', { name: '操作数量' }).fill('2');
    state.readFail = true;
    await dialog().getByRole('button', { name: '确认领用' }).click();
    await dialog().waitFor({ state: 'hidden' });
    assert.equal(await page.locator('.stock-card__number').innerText(), '库存不可确认');
    assert.match(await page.locator('.stock-stale').innerText(), /库存余额尚未核实/);
    assert.equal(state.requests.length, 1);
  } finally { await browser.close(); }
});

test('变动前发出的延迟库存响应不能覆盖成功结果', async () => {
  const { browser, page, state, row, dialog } = await setup();
  try {
    let release;
    state.holdRead = new Promise(resolve => { release = resolve; });
    await page.clock.runFor(30_000);
    await row(501).getByRole('button', { name: '领用', exact: true }).click();
    await dialog().getByRole('textbox', { name: '操作数量' }).fill('8');
    await dialog().getByRole('button', { name: '确认领用' }).click();
    await dialog().waitFor({ state: 'hidden' });
    state.holdRead = null; release();
    await page.clock.runFor(100);
    assert.equal(await row(501).getByRole('button', { name: '领用', exact: true }).isDisabled(), true);
    assert.match(await page.locator('.stock-card__number').innerText(), /已计数 2/);
  } finally { await browser.close(); }
});
