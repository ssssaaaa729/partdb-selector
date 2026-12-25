// 07 browser acceptance: run centrally with an already-started Vite server.
// The API is a controlled fixture; backend ordering/filtering has separate tests.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('./helpers/local-browser.cjs');
const base = process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173';

async function setup(query = '', extraCount = 0) {
  const browser = await chromium.launch({ headless: true,
    executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 } });
  await page.clock.install();
  const state = { amounts: { 77: 8, 88: 10, 99: 0 }, revision: 100,
    searches: [], reads: [], writes: [], failStock: false, failSearch: false, failMetadata: false, holdSearch: null, previewAmounts: null, holdRefresh: null };
  const ids = [77, 88, 99, ...Array.from({ length: extraCount }, (_, i) => 100 + i)];
  ids.forEach(id => { state.amounts[id] ??= 5; });
  function stock(id) {
    const records = [{ record_id: id * 10, part_id: id, location_id: 1, location: 'A02-H1-L5',
      amount: state.amounts[id], origin: 'lots', stock_state: 'known', instock_unknown: false, quantity_unit: 'piece' }];
    if (id === 99) records.push({ ...records[0], record_id: 991, amount: null,
      stock_state: 'unknown', instock_unknown: true });
    return { id, stock: state.amounts[id], stock_source: 'lots', stock_state: id === 99 ? 'mixed' : 'known',
      has_unknown_stock: id === 99, locations: records, stock_by_location: records, location_notes: [],
      stock_source_loaded_at: '2026-12-24T08:00:00Z', stock_revision: String(state.revision),
      stock_stale: false, stock_error: null, stock_write_enabled: true, stock_write_reason: null, pending_record_ids: [] };
  }
  function summary(id) {
    return { ...stock(id), name: `Part ${id}`, mpn: '', description: 'target', manufacturer: null,
      category: { id: 2, name: '放大器', full_path: '模拟 / 放大器' },
      footprint: { id: 4, name: 'SOIC-8', full_path: 'SOIC-8', parent_id: null },
      core_parameters: [], datasheet_links: [], partdb_url: null, updated_at: null };
  }
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/meta') return route.fulfill({ json: { demo_mode: true, available: true,
      stale: false, refreshing: false, counts: { parts: ids.length }, partdb_public_url: '', compare_limit: 4 } });
    if (state.failMetadata && ['/api/categories', '/api/footprints'].includes(path)) {
      return route.fulfill({ status: 503, json: { detail: '目录元数据不可用' } });
    }
    if (path === '/api/categories') return route.fulfill({ json: [{ id: 1, name: '模拟', parent_id: null,
      full_path: '模拟', part_count: ids.length, children: [{ id: 2, name: '放大器', parent_id: 1,
        full_path: '模拟 / 放大器', part_count: ids.length, children: [] }] }] });
    if (path === '/api/footprints') return route.fulfill({ json: [summary(77).footprint] });
    if (path === '/api/filters') return route.fulfill({ json: { category_id: 2, parameters: [
      { name: '带宽', type: 'range', symbol: '', unit: 'MHz', min: 0, max: 20, options: [] }] } });
    if (path === '/api/parts/search') {
      const body = route.request().postDataJSON();
      state.searches.push(body);
      if (state.failSearch) return route.fulfill({ status: 503, json: { detail: '搜索暂不可用' } });
      const mode = new URL(route.request().url()).searchParams.get('stock');
      const modern = state.previewAmounts !== null;
      const isPreview = modern && mode === 'preview';
      let parts = ids.map(id => {
        const part = summary(id);
        return isPreview ? { ...part, stock: state.previewAmounts[id] } : part;
      }).filter(p => (!body.in_stock_only || p.stock > 0 || p.has_unknown_stock)
        && (!body.q || `${p.name} target`.toLowerCase().includes(body.q.toLowerCase())));
      parts.sort((a, b) => {
        if (body.sort?.startsWith('stock_')) {
          const group = Number(a.has_unknown_stock) - Number(b.has_unknown_stock);
          if (group) return group;
          const diff = body.sort === 'stock_desc' ? b.stock - a.stock : a.stock - b.stock;
          if (diff) return diff;
        }
        return a.name.localeCompare(b.name) || a.id - b.id;
      });
      const pageSize = body.page_size || 12;
      const number = Math.min(body.page || 1, Math.max(1, Math.ceil(parts.length / pageSize)));
      const payload = { items: parts.slice((number - 1) * pageSize, number * pageSize), total: parts.length,
        page: number, page_size: pageSize, stale: false, source_loaded_at: null, warnings: [] };
      if (modern) Object.assign(payload, { stock_refresh_needed: isPreview,
        stock_revision: String(state.revision) });
      const hold = mode === 'refresh' ? state.holdRefresh : state.holdSearch;
      if (mode === 'refresh') state.holdRefresh = null;
      else state.holdSearch = null;
      if (hold) { hold.enter(); await hold.promise; }
      return route.fulfill({ json: payload });
    }
    const match = path.match(/^\/api\/parts\/(\d+)(.*)$/);
    if (match) {
      const id = Number(match[1]);
      if (match[2] === '/stock-movements') {
        const body = route.request().postDataJSON();
        state.writes.push(body);
        const before = state.amounts[id];
        state.amounts[id] += body.direction === 'take' ? -body.quantity : body.quantity;
        state.revision++;
        return route.fulfill({ json: { ...body, part_id: id, status: 'succeeded', code: 'ok', message: '已确认成功',
          created_at: '2026-12-24T08:00:00Z', updated_at: '2026-12-24T08:00:01Z', location: 'A02-H1-L5',
          before_amount: before, after_amount: state.amounts[id], stock: stock(id) } });
      }
      if (match[2] === '/stock') {
        state.reads.push(id);
        if (state.failStock) return route.fulfill({ status: 503, json: { detail: '库存读取失败' } });
        return route.fulfill({ json: stock(id) });
      }
      return route.fulfill({ json: { ...summary(id), parameters: [], manufacturer_url: null } });
    }
    return route.fulfill({ json: [] });
  });
  await page.goto(`${base}/search${query}`);
  await page.locator('.part-card').first().waitFor();
  const card = id => page.locator('.part-card').filter({ has: page.getByRole('link', { name: `Part ${id}`, exact: true }) });
  async function move(id, direction, quantity) {
    const recordId = id * 10;
    await page.locator('.stock-location-list li').filter({ hasText: `记录 #${recordId}` })
      .getByRole('button', { name: '取用/归还', exact: true }).click();
    await page.waitForURL(`**/parts/${id}/stock/${recordId}/action`);
    const uiDirection = direction === '领用' ? '取用' : direction;
    await page.getByRole('radio', { name: uiDirection, exact: true }).check();
    await page.getByRole('textbox', { name: '操作数量' }).fill(String(quantity));
    await page.getByRole('button', { name: '确定', exact: true }).click();
    await page.waitForURL(new RegExp(`/parts/${id}$`));
  }
  async function returned() {
    await page.locator('.search-page').waitFor();
    await page.waitForFunction(() => !document.querySelector('.search-page')?.textContent.includes('正在同步库存'));
  }
  return { browser, page, state, card, move, returned };
}

test('领用归零后服务端移出筛选、总数与失效页码同步；混合零库存仍保留', async () => {
  const { browser, page, state, card, move, returned } = await setup('?stock=1&sort=stock_desc&page=2&page_size=1');
  try {
    await card(77).getByRole('link', { name: 'Part 77', exact: true }).click();
    await move(77, '领用', 8);
    await page.getByRole('link', { name: '返回器件列表' }).click();
    await returned();
    assert.equal(await card(77).count(), 0);
    assert.equal(await card(99).count(), 1);
    assert.match(await card(99).innerText(), /已计数 0 个，另有免计数库存/);
    assert.match(await page.locator('.results-toolbar').innerText(), /2 个结果/);
    assert.equal(new URL(page.url()).searchParams.get('page'), '2');
    assert.equal(state.searches.at(-1).in_stock_only, true);
    assert.equal(state.writes.length, 1);
    assert.ok(state.reads.filter(id => id === 77).length >= 2);
    assert.equal(await page.locator('.part-card').getByRole('button', { name: /取用|归还/ }).count(), 0);
  } finally { await browser.close(); }
});

test('归还后跨页排序允许变位，筛选减少使最后一页钳制', async () => {
  const { browser, page, state, card, move, returned } = await setup('?stock=1&sort=stock_desc&page=2&page_size=1');
  try {
    await card(77).getByRole('link', { name: 'Part 77', exact: true }).click();
    await move(77, '归还', 20);
    await page.goBack();
    await returned();
    assert.equal(await card(88).count(), 1); // 77 moved to page 1, no local-page sorting.
    assert.equal(new URL(page.url()).searchParams.get('page'), '2');
    await page.locator('.el-pager li').filter({ hasText: /^3$/ }).click();
    await card(99).waitFor();
    await card(99).getByRole('link', { name: 'Part 99', exact: true }).click();
    await page.locator('.detail-page').waitFor();
    // Concurrent take elsewhere shrinks the old last page; return rechecks server pagination.
    state.amounts[77] = 0; state.revision++;
    await page.getByRole('link', { name: '返回器件列表' }).click();
    await returned();
    assert.equal(new URL(page.url()).searchParams.get('page'), '2');
    assert.equal(await card(99).count(), 1);
  } finally { await browser.close(); }
});

test('详情返回链接与浏览器后退保留完整查询、参数、页大小并恢复滚动', async () => {
  const params = new URLSearchParams({ q: 'target', category: '2', footprint: '4', stock: '1',
    filters: JSON.stringify({ 带宽: { min: 5, max: 15 } }), sort: 'stock_desc', page: '2', page_size: '12' });
  const { browser, page, state, returned } = await setup(`?${params}`, 30);
  try {
    const original = Object.fromEntries(new URL(page.url()).searchParams);
    await page.locator('.part-card').nth(5).scrollIntoViewIfNeeded();
    const top = await page.evaluate(() => window.scrollY);
    assert.ok(top > 100);
    await page.locator('.part-card').nth(5).getByRole('link').first().click();
    await page.locator('.detail-page').waitFor();
    await page.getByRole('link', { name: '返回器件列表' }).click();
    await returned();
    assert.deepEqual(Object.fromEntries(new URL(page.url()).searchParams), original);
    await page.waitForFunction(top => Math.abs(window.scrollY - top) < 100, top);
    assert.deepEqual(state.searches.at(-1), { q: 'target', category_id: 2, footprint_id: 4, in_stock_only: true,
      filters: [{ name: '带宽', min: 5, max: 15 }], page: 2, page_size: 12, sort: 'stock_desc' });
    assert.equal(await page.locator('.search-sidebar .filter-number').first().inputValue(), '5');
    await page.locator('.part-card').first().getByRole('link').first().click();
    await page.locator('.detail-page').waitFor();
    await page.goBack();
    await returned();
    assert.deepEqual(Object.fromEntries(new URL(page.url()).searchParams), original);
  } finally { await browser.close(); }
});

test('返回时库存和搜索失败保留详情已确认的新值，只显示最后更新时间，恢复后刷新', async () => {
  const { browser, page, state, card, move, returned } = await setup('?sort=stock_desc');
  try {
    await card(77).getByRole('link', { name: 'Part 77', exact: true }).click();
    await move(77, '归还', 12);
    await page.locator('.stock-card__number').filter({ hasText: /^20$/ }).waitFor();
    state.failStock = true; state.failSearch = true;
    await page.goBack();
    await returned();
    assert.match(await card(77).locator('.stock-number').innerText(), /20/);
    await page.getByText(/库存最后更新：/).waitFor();
    assert.equal(await page.getByText('陈旧', { exact: false }).count(), 0);
    assert.equal(await page.locator('.inline-banner--warn').count(), 0);
    assert.match(await page.locator('.results-toolbar').innerText(), /3 个结果/);
    assert.equal(state.writes.length, 1);
    state.failStock = false; state.failSearch = false;
    await page.reload();
    await returned();
    await page.waitForFunction(() => !document.querySelector('.inline-banner'));
    assert.equal(await page.locator('.part-card').first().getByRole('link').first().innerText(), 'Part 77');
  } finally { await browser.close(); }
});

test('旧查询迟到不能覆盖新查询，列表不持续轮询库存或自动重排', async () => {
  const { browser, page, state, card } = await setup();
  let release;
  try {
    let entered;
    const ready = new Promise(resolve => { entered = resolve; });
    state.holdSearch = { enter: entered, promise: new Promise(resolve => { release = resolve; }) };
    const input = page.getByRole('textbox', { name: '搜索器件' });
    await input.fill('Part 77');
    await page.getByRole('button', { name: '搜索', exact: true }).click();
    await ready;
    await input.fill('Part 88');
    await page.getByRole('button', { name: '搜索', exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll('.part-card').length === 1
      && document.querySelector('.part-card')?.textContent.includes('Part 88'));
    const older = page.waitForResponse(response => new URL(response.url()).pathname === '/api/parts/search');
    release();
    await older;
    await page.clock.runFor(100);
    assert.equal(await card(77).count(), 0);
    assert.equal(await card(88).count(), 1);
    const counts = [state.searches.length, state.reads.length];
    await page.clock.runFor(61_000);
    assert.deepEqual([state.searches.length, state.reads.length], counts);
  } finally { release?.(); await browser.close(); }
});


test('返回时连目录元数据也读取失败，仍保旧结果及详情新库存，恢复后可重试', async () => {
  const { browser, page, state, card, move, returned } = await setup('?sort=stock_desc');
  try {
    await card(77).getByRole('link', { name: 'Part 77', exact: true }).click();
    await move(77, '归还', 12);
    await page.locator('.stock-card__number').filter({ hasText: /^20$/ }).waitFor();
    state.failMetadata = true;
    await page.goBack();
    await returned();
    assert.match(await card(77).locator('.stock-number').innerText(), /20/);
    await page.getByText(/库存最后更新：/).waitFor();
    state.failMetadata = false;
    await page.reload();
    await returned();
    await page.waitForFunction(() => !document.querySelector('.inline-banner'));
    assert.equal(await page.locator('.part-card').first().getByRole('link').first().innerText(), 'Part 77');
    assert.equal(state.writes.length, 1);
  } finally { await browser.close(); }
});


test('新排序先显示当前条件的缓存结果，库存回查完成后更新排序和数量', async () => {
  const { browser, page, state, card } = await setup('?page_size=1');
  let release;
  try {
    let entered;
    const ready = new Promise(resolve => { entered = resolve; });
    state.previewAmounts = { ...state.amounts };
    state.amounts[77] = 20;
    state.holdRefresh = { enter: entered, promise: new Promise(resolve => { release = resolve; }) };
    await page.locator('.sort-select').click();
    await page.getByText('库存从高到低（免计数靠后）', { exact: true }).click();
    await ready;
    await page.getByText('显示缓存结果，正在后台更新库存…').waitFor();
    await card(88).waitFor();
    assert.equal(await card(77).count(), 0);
    assert.match(await card(88).locator('.stock-number').innerText(), /10/);
    assert.equal(state.reads.length, 0);
    release();
    await card(77).waitFor();
    assert.equal(await card(88).count(), 0);
    assert.match(await card(77).locator('.stock-number').innerText(), /20/);
    assert.equal(await page.getByText('显示缓存结果，正在后台更新库存…').count(), 0);
  } finally { release?.(); await browser.close(); }
});


test('上一条搜索的后台库存结果不能盖掉新关键词', async () => {
  const { browser, page, state, card } = await setup();
  let release;
  try {
    let entered;
    const ready = new Promise(resolve => { entered = resolve; });
    state.previewAmounts = { ...state.amounts };
    state.holdRefresh = { enter: entered, promise: new Promise(resolve => { release = resolve; }) };
    const input = page.getByRole('textbox', { name: '搜索器件' });
    const submit = page.getByRole('button', { name: '搜索', exact: true });
    await input.fill('Part 77'); await submit.click();
    await ready;
    await card(77).waitFor();
    await input.fill('Part 88'); await submit.click();
    await card(88).waitFor();
    release();
    await page.clock.runFor(300);
    assert.equal(await card(77).count(), 0);
    assert.equal(await card(88).count(), 1);
  } finally { release?.(); await browser.close(); }
});
