// Ticket 06 browser recovery acceptance. Controlled API fixtures only.
// Run centrally against an already-started Vite server; never contacts Part-DB.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('./helpers/local-browser.cjs');
const base = process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173';
const storagePrefix = 'selector.stock-operation.v1.';

async function setup() {
  const browser = await chromium.launch({ headless: true,
    executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  const context = await browser.newContext();
  const state = { operations: new Map(), posts: [], queries: [], discoveries: 0,
    amount: 8, mode: 'known', revision: 10, verdict: 'pending', loseResponse: true,
    balanceFailure: false, executeRejected: false, dropBeforeSend: false, invalidLookup: false, rejectHttp: false };
  const stock = () => {
    const records = [501, 502].map(record_id => ({ record_id, part_id: 77, location_id: record_id,
      location: record_id === 501 ? 'A02-H1-L5' : 'OTHER', origin: 'lots',
      amount: record_id === 501 ? (state.mode === 'unknown' ? null : state.amount) : 3,
      stock_state: record_id === 501 ? state.mode : 'known',
      instock_unknown: record_id === 501 && state.mode === 'unknown', quantity_unit: 'piece' }));
    return { id: 77, stock: state.amount + 3, stock_source: 'lots', stock_state: 'mixed',
      has_unknown_stock: state.mode === 'unknown', locations: records, stock_by_location: records,
      location_notes: [], stock_source_loaded_at: '2026-12-24T08:00:00Z', stock_stale: false,
      stock_revision: String(state.revision), stock_error: null, stock_write_enabled: true,
      stock_write_reason: null, pending_record_ids: [...state.operations.values()]
        .filter(item => item.status === 'pending').map(item => item.record_id) };
  };
  const detail = () => ({ ...stock(), name: '恢复测试器件', mpn: '', description: '', manufacturer: null,
    category: null, footprint: null, core_parameters: [], datasheet_links: [], partdb_url: null,
    updated_at: null, parameters: [], manufacturer_url: null });
  await context.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/meta') return route.fulfill({ json: { site_title: '测试', demo_mode: false,
      stale: false, available: true, refreshing: false, counts: {}, partdb_public_url: '' } });
    if (path === '/api/parts/77/stock-movements') {
      const command = route.request().postDataJSON();
      state.posts.push(command);
      if (state.rejectHttp) return route.fulfill({ status: 403,
        json: { detail: { code: 'stock_origin_denied', message: '本次未发送' } } });
      if (state.dropBeforeSend) return route.abort('failed');
      if ([...state.operations.values()].some(item => item.record_id === command.record_id && item.status === 'pending')) {
        return route.fulfill({ status: 409, json: { detail: { code: 'record_pending', message: '待确认' } } });
      }
      assert.ok(await route.request().frame().evaluate(id => !!localStorage.getItem('selector.stock-operation.v1.' + id), command.operation_id),
        'operation identity must be saved before POST');
      if (!state.executeRejected) state.amount -= command.quantity;
      state.revision++;
      const result = { ...command, part_id: 77, status: 'pending', code: 'pending', message: '待确认',
        created_at: '2026-12-24T08:00:00Z', updated_at: '2026-12-24T08:00:01Z',
        location: 'A02-H1-L5', before_amount: null, after_amount: null, stock: null };
      state.operations.set(command.operation_id, result);
      if (state.loseResponse) return route.abort('failed');
      return route.fulfill({ status: 202, json: result });
    }
    if (path === '/api/parts/77/stock-operations') {
      state.discoveries++;
      return route.fulfill({ json: [...state.operations.values()].filter(item => item.status === 'pending') });
    }
    if (path.startsWith('/api/stock-operations/')) {
      state.queries.push(path);
      const result = state.operations.get(path.split('/').pop());
      if (!result) return route.fulfill({ status: 404, json: { detail: { code: 'not_found', message: '未找到' } } });
      if (state.invalidLookup) return route.fulfill({ json: { ...result, record_id: 999, status: 'succeeded' } });
      if (state.verdict !== 'pending') {
        result.status = state.verdict;
        result.code = state.verdict === 'succeeded' ? 'ok' : 'target_changed';
        result.message = state.verdict === 'succeeded' ? '操作已确认成功' : '记录变化，本次未执行，请重新确认';
      }
      return route.fulfill({ json: { ...result,
        stock: result.status === 'pending' || state.balanceFailure ? null : stock() } });
    }
    if (path === '/api/parts/77/stock') return route.fulfill({ json: stock() });
    if (path === '/api/parts/77') return route.fulfill({ json: detail() });
    return route.fulfill({ json: [] });
  });
  const page = await context.newPage();
  await page.clock.install();
  await page.goto(base + '/parts/77');
  await page.locator('.stock-record-actions[data-record-id="501"]').waitFor();
  const row = (id = 501) => page.locator(`.stock-record-actions[data-record-id="${id}"]`);
  async function submit() {
    await row().getByRole('button', { name: '领用', exact: true }).click();
    await page.getByRole('dialog').getByLabel('操作数量').fill('2');
    await page.getByRole('button', { name: '确认领用', exact: true }).click();
    await page.locator('.stock-operation-recovery article[data-operation-status="pending"]').waitFor();
    await page.getByRole('dialog').getByText('正在核实本次操作结果，请勿重复提交；当前未自动重发', { exact: true }).first().waitFor();
    // Recovery is outside the modal: close it as a user would, never force-click
    // through the overlay. Closing must not clear the pending operation.
    await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click();
    await page.getByRole('dialog').waitFor({ state: 'hidden' });
  }
  async function retry() {
    const response = page.waitForResponse('**/api/stock-operations/*');
    await page.getByRole('button', { name: '继续核实操作结果（不重新提交）' }).click();
    await response;
  }
  return { browser, context, page, state, row, submit, retry };
}

test('已写丢响应：刷新保存原ID，权威成功后清理，不重发', async () => {
  const { browser, page, state, row, submit, retry } = await setup();
  try {
    await submit();
    const id = state.posts[0].operation_id;
    assert.equal(state.amount, 6);
    await page.reload();
    await page.locator('.stock-operation-recovery article[data-operation-status="pending"]').waitFor();
    assert.equal(await row().getByRole('button', { name: '领用', exact: true }).isDisabled(), true);
    state.verdict = 'succeeded';
    await retry();
    await page.locator('article[data-operation-status="succeeded"]').waitFor();
    assert.equal(await page.evaluate(key => localStorage.getItem(key), storagePrefix + id), null);
    assert.equal(state.posts.length, 1);
    assert.equal(state.amount, 6);
  } finally { await browser.close(); }
});

test('相同余额与错误命令回执不作为成功，同记录阻塞、其他记录可用', async () => {
  const { browser, page, state, row, submit, retry } = await setup();
  try {
    await submit();
    state.amount = 6; // A coincidentally equal balance is not an operation result.
    await retry();
    state.invalidLookup = true;
    await retry();
    assert.equal(await page.locator('article[data-operation-status="pending"]').count(), 1);
    assert.equal(await row().getByRole('button', { name: '领用', exact: true }).isDisabled(), true);
    assert.equal(await row(502).getByRole('button', { name: '归还', exact: true }).isEnabled(), true);
    assert.equal(state.posts.length, 1);
  } finally { await browser.close(); }
});

test('发送前断线与404不解除保护，不偷偷重试', async () => {
  const { browser, page, state, submit, retry } = await setup();
  try {
    state.dropBeforeSend = true;
    await submit();
    await retry();
    await page.getByText(/服务端暂未找到此标识/).waitFor();
    assert.equal(state.amount, 8);
    await page.reload();
    await page.locator('article[data-operation-status="pending"]').waitFor();
    assert.equal(state.posts.length, 1);
  } finally { await browser.close(); }
});

test('模式变为免计数仍核实原操作，成功后余额失败不变失败', async () => {
  const { browser, page, state, submit, retry } = await setup();
  try {
    await submit();
    state.mode = 'unknown';
    state.balanceFailure = true;
    await page.reload();
    await page.locator('article[data-operation-status="pending"]').waitFor();
    state.verdict = 'succeeded';
    await retry();
    await page.locator('article[data-operation-status="succeeded"]').getByText(/操作已确认成功，库存余额尚未核实/).waitFor();
    assert.equal(state.posts.length, 1);
  } finally { await browser.close(); }
});

test('没有浏览器本地ID的另一个客户端从服务端恢复保护', async () => {
  const { browser, context, page, state, submit } = await setup();
  try {
    await submit();
    const id = state.posts[0].operation_id;
    await page.evaluate(key => localStorage.removeItem(key), storagePrefix + id);
    const second = await context.newPage();
    await second.goto(base + '/parts/77');
    await second.locator('article[data-operation-status="pending"]').waitFor();
    assert.equal(await second.locator('.stock-record-actions[data-record-id="501"]').getByRole('button', { name: '领用', exact: true }).isDisabled(), true);
    assert.equal(state.posts.length, 1);
  } finally { await browser.close(); }
});

test('离开详情清理轮询，返回和短暂离线重连继续核实而非提交', async () => {
  const { browser, context, page, state, submit } = await setup();
  try {
    await submit();
    await page.goto(base + '/search');
    const count = state.queries.length;
    await page.clock.fastForward(31000);
    assert.equal(state.queries.length, count);
    await page.goto(base + '/parts/77');
    await page.locator('article[data-operation-status="pending"]').waitFor();
    await context.setOffline(true);
    await page.getByText(/当前离线，已暂停核实/).waitFor();
    const offlineCount = state.queries.length;
    await page.clock.fastForward(31000);
    assert.equal(state.queries.length, offlineCount);
    state.verdict = 'succeeded';
    await context.setOffline(false);
    await page.locator('article[data-operation-status="succeeded"]').waitFor();
    assert.equal(state.posts.length, 1);
  } finally { await browser.close(); }
});

test('本地存储不可用时禁止发送，而不是留下不可恢复的写入', async () => {
  const { browser, page, state, row } = await setup();
  try {
    await page.evaluate(() => { Storage.prototype.setItem = () => { throw new Error('blocked'); }; });
    await row().getByRole('button', { name: '领用', exact: true }).click();
    await page.getByRole('dialog').getByLabel('操作数量').fill('2');
    await page.getByRole('button', { name: '确认领用', exact: true }).click();
    await page.getByText(/无法保存操作恢复标识，本次未发送/).waitFor();
    assert.equal(state.posts.length, 0);
  } finally { await browser.close(); }
});


test('可信未执行后允许重新确认新操作，不自动补偿或复用ID', async () => {
  const { browser, page, state, row, submit, retry } = await setup();
  try {
    state.executeRejected = true;
    await submit();
    state.verdict = 'rejected';
    await retry();
    await page.locator('article[data-operation-status="rejected"]').waitFor();
    assert.equal(state.amount, 8);
    assert.equal(state.posts.length, 1);
    assert.equal(await row().getByRole('button', { name: '领用', exact: true }).isEnabled(), true);
    state.executeRejected = false;
    state.verdict = 'pending';
    await submit();
    assert.equal(state.posts.length, 2);
    assert.notEqual(state.posts[0].operation_id, state.posts[1].operation_id);
    assert.equal(state.amount, 6);
  } finally { await browser.close(); }
});
