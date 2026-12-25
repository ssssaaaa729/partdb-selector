const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('./helpers/local-browser.cjs');
const base = process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173';

test('本地演示 API 回归分类、参数、封装、关键词、规格书和默认关闭写入', async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  try {
    const page = await browser.newPage();
    const meta = await (await page.request.get(base + '/api/meta')).json();
    assert.equal(meta.demo_mode, true, 'This test must only use the controlled demo API');
    const params = new URLSearchParams({ category: '2', filters: JSON.stringify({
      通道数量: { values: ['2'] }, 增益带宽积: { min: 1, max: 5 },
    }) });
    await page.goto(base + '/search?' + params);
    await page.waitForFunction(() => document.querySelectorAll('.part-card').length === 2);
    assert.deepEqual((await page.locator('.part-card h2 a, .part-card h3 a').allTextContents()).map(x => x.trim()).sort(),
      ['LM358DR', 'TL072CDR']);
    assert.match(await page.locator('.search-sidebar .cat-item.is-active').innerText(), /运算放大器/);
    const bandwidth = page.locator('.search-sidebar .dynamic-filter').filter({ hasText: '增益带宽积' });
    assert.equal(await bandwidth.locator('input').first().inputValue(), '1');
    await page.locator('.search-sidebar .el-select').first().click();
    await page.getByRole('option', { name: 'SOIC-8', exact: true }).click();
    await page.waitForURL(url => url.searchParams.get('footprint') === '4');
    await page.getByRole('textbox', { name: '搜索器件' }).fill('LM358');
    await page.getByRole('button', { name: '搜索', exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll('.part-card').length === 1);
    await page.getByRole('link', { name: 'LM358DR', exact: true }).click();
    await page.locator('.detail-page').waitFor();
    const sheet = page.getByRole('link', { name: 'TI LM358 数据手册', exact: true });
    assert.equal(await sheet.getAttribute('href'), 'https://www.ti.com/lit/ds/symlink/lm358.pdf');
    assert.equal(await sheet.getAttribute('rel'), 'noopener noreferrer');
    // Inspect only: never navigate to the external datasheet or real Part-DB.
    const before = await (await page.request.get(base + '/api/parts/1006/stock')).json();
    assert.equal(before.stock_write_enabled, false);
    const after = await (await page.request.get(base + '/api/parts/1006/stock')).json();
    assert.equal(after.stock, before.stock);
    assert.deepEqual(after.stock_by_location, before.stock_by_location);
  } finally { await browser.close(); }
});

test('详情隐藏停止库存请求，切回立即发起读取，离开清理定时器', async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  try {
    const page = await browser.newPage();
    await page.clock.install();
    let reads = 0;
    const stock = { id: 77, stock: 8, stock_source: 'lots', stock_state: 'known', has_unknown_stock: false,
      locations: [], stock_by_location: [], location_notes: [], stock_source_loaded_at: '2026-12-24T08:00:00Z',
      stock_stale: false, stock_revision: '10', stock_error: null, stock_write_enabled: false,
      stock_write_reason: 'test-only', pending_record_ids: [] };
    await page.route('**/api/**', route => {
      const path = new URL(route.request().url()).pathname;
      if (path === '/api/parts/77/stock') { reads++; return route.fulfill({ json: stock }); }
      if (path === '/api/parts/77') return route.fulfill({ json: { ...stock, name: 'AD8000', mpn: '',
        description: '', manufacturer: null, category: null, footprint: null, core_parameters: [],
        datasheet_links: [], partdb_url: null, updated_at: null, parameters: [], manufacturer_url: null } });
      if (path === '/api/meta') return route.fulfill({ json: { site_title: '测试', demo_mode: false,
        stale: false, available: true, refreshing: false, counts: {}, partdb_public_url: '' } });
      return route.fulfill({ json: [] });
    });
    await page.goto(base + '/parts/77');
    await page.locator('.stock-card__number').waitFor();
    await page.getByText('库存最后更新', { exact: false }).waitFor();
    const initial = reads;
    assert.ok(initial >= 1);
    const visibility = hidden => page.evaluate(hidden => {
      Object.defineProperty(document, 'hidden', { configurable: true, value: hidden });
      document.dispatchEvent(new Event('visibilitychange'));
    }, hidden);
    await visibility(true);
    await page.clock.runFor(90_000);
    assert.equal(reads, initial);
    const resumed = page.waitForResponse('**/api/parts/77/stock');
    await visibility(false);
    await resumed;
    assert.equal(reads, initial + 1);
    await page.goto(base + '/search');
    await page.waitForURL('**/search');
    const left = reads;
    await page.clock.runFor(90_000);
    assert.equal(reads, left);
  } finally { await browser.close(); }
});
