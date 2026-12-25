// Recovery acceptance for the dedicated action page and background pending protection.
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
    executeRejected: false, dropBeforeSend: false, invalidLookup: false };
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
      if (state.dropBeforeSend) return route.abort('failed');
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
        stock: result.status === 'pending' ? null : stock() } });
    }
    if (path === '/api/parts/77/stock') return route.fulfill({ json: stock() });
    if (path === '/api/parts/77') return route.fulfill({ json: detail() });
    if (path === '/api/stock-history') return route.fulfill({ json: [...state.operations.values()] });
    return route.fulfill({ json: [] });
  });

  const page = await context.newPage();
  await page.clock.install();
  await page.goto(base + '/parts/77');
  await page.locator('.stock-action-link').first().waitFor();
  const entry = (targetPage = page, id = 501) =>
    targetPage.locator('.stock-location-list li').filter({ hasText: `记录 #${id}` });
  const actionButton = (targetPage = page, id = 501) =>
    entry(targetPage, id).getByRole('button', { name: '取用/归还', exact: true });
  async function submit(targetPage = page, quantity = 2) {
    await actionButton(targetPage, 501).click();
    await targetPage.waitForURL('**/parts/77/stock/501/action');
    await targetPage.getByRole('textbox', { name: '操作数量' }).fill(String(quantity));
    await targetPage.getByRole('button', { name: '确定', exact: true }).click();
  }
  async function waitForPendingProtection(targetPage = page) {
    await targetPage.waitForURL('**/parts/77');
    await targetPage.waitForFunction(() => {
      const button = [...document.querySelectorAll('.stock-location-list li')]
        .find(li => li.textContent?.includes('记录 #501'))?.querySelector('.stock-action-link');
      return button instanceof HTMLButtonElement && button.disabled;
    });
  }
  return { browser, context, page, state, stock, actionButton, submit, waitForPendingProtection };
}

test('响应丢失后保持同一操作标识和同记录保护，权威确认后恢复且不自动重发', async () => {
  const { browser, page, state, actionButton, submit, waitForPendingProtection } = await setup();
  try {
    await submit(page, 2);
    await waitForPendingProtection(page);
    assert.equal(state.posts.length, 1);
    assert.equal(await page.locator('.stock-operation-recovery').count(), 0);
    assert.equal(await actionButton(page, 501).isDisabled(), true);

    state.verdict = 'succeeded';
    await page.clock.runFor(10_050);
    await page.waitForFunction(() => {
      const button = [...document.querySelectorAll('.stock-location-list li')]
        .find(li => li.textContent?.includes('记录 #501'))?.querySelector('.stock-action-link');
      return button instanceof HTMLButtonElement && !button.disabled;
    });
    assert.equal(state.posts.length, 1);
    assert.equal(await page.evaluate(key => localStorage.getItem(key), storagePrefix + state.posts[0].operation_id), null);
  } finally { await browser.close(); }
});

test('发送前断线与404不解除保护、不偷偷重试，刷新后仍保持', async () => {
  const { browser, page, state, actionButton, submit, waitForPendingProtection } = await setup();
  try {
    state.dropBeforeSend = true;
    await submit(page, 2);
    await waitForPendingProtection(page);
    await page.clock.runFor(31_000);
    assert.equal(state.posts.length, 1);
    assert.equal(await actionButton(page, 501).isDisabled(), true);
    await page.reload();
    await page.locator('.stock-action-link').first().waitFor();
    await page.clock.runFor(100);
    assert.equal(await actionButton(page, 501).isDisabled(), true);
    assert.equal(state.posts.length, 1);
  } finally { await browser.close(); }
});

test('没有浏览器本地标识的另一个客户端仍能从服务端发现待确认保护', async () => {
  const { browser, context, page, state, submit } = await setup();
  try {
    await submit(page, 2);
    await page.waitForURL('**/parts/77');
    const id = state.posts[0].operation_id;
    await page.evaluate(key => localStorage.removeItem(key), storagePrefix + id);
    const second = await context.newPage();
    await second.goto(base + '/parts/77');
    await second.locator('.stock-action-link').first().waitFor();
    await second.waitForFunction(() => {
      const button = [...document.querySelectorAll('.stock-location-list li')]
        .find(li => li.textContent?.includes('记录 #501'))?.querySelector('.stock-action-link');
      return button instanceof HTMLButtonElement && button.disabled;
    });
    assert.equal(state.posts.length, 1);
  } finally { await browser.close(); }
});

test('本地存储不可用时禁止发送，不会留下不可恢复的操作', async () => {
  const { browser, page, state, actionButton } = await setup();
  try {
    await page.evaluate(() => { Storage.prototype.setItem = () => { throw new Error('blocked'); }; });
    await actionButton(page, 501).click();
    await page.waitForURL('**/parts/77/stock/501/action');
    await page.getByRole('textbox', { name: '操作数量' }).fill('2');
    await page.getByRole('button', { name: '确定', exact: true }).click();
    await page.getByText(/无法保存操作恢复标识，本次未发送/).waitFor();
    assert.equal(state.posts.length, 0);
  } finally { await browser.close(); }
});

test('可信未执行后可重新确认，新操作使用新标识', async () => {
  const { browser, page, state, actionButton, submit, waitForPendingProtection } = await setup();
  try {
    state.executeRejected = true;
    await submit(page, 2);
    await waitForPendingProtection(page);
    state.verdict = 'rejected';
    await page.clock.runFor(10_050);
    await page.waitForFunction(() => {
      const button = [...document.querySelectorAll('.stock-location-list li')]
        .find(li => li.textContent?.includes('记录 #501'))?.querySelector('.stock-action-link');
      return button instanceof HTMLButtonElement && !button.disabled;
    });
    assert.equal(state.amount, 8);
    assert.equal(state.posts.length, 1);
    state.executeRejected = false;
    state.verdict = 'pending';
    await submit(page, 2);
    await waitForPendingProtection(page);
    assert.equal(state.posts.length, 2);
    assert.notEqual(state.posts[0].operation_id, state.posts[1].operation_id);
    assert.equal(state.amount, 6);
  } finally { await browser.close(); }
});
