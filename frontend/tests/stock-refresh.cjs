const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('./helpers/local-browser.cjs');

test('详情库存定时读取，失败时保留数字和最后更新时间，恢复后自动更新', async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  try {
    const page = await browser.newPage();
    await page.clock.install();
    let amount = 8;
    let revision = 10;
    let fail = false;
    let reads = 0;
    const stock = () => ({ id: 77, stock: amount, stock_source: 'lots', stock_state: 'known',
      has_unknown_stock: false, locations: [], stock_by_location: [{ record_id: 501, part_id: 77,
        location_id: 10, location: 'A02-H1-L5', amount, origin: 'lots', stock_state: 'known', instock_unknown: false,
        quantity_unit: 'piece' }],
      location_notes: [], stock_source_loaded_at: '2026-12-24T08:00:00Z', stock_stale: false,
      stock_revision: String(revision), stock_error: null, stock_write_enabled: false,
      stock_write_reason: '测试环境关闭', pending_record_ids: [] });
    await page.route('**/api/**', route => {
      const path = new URL(route.request().url()).pathname;
      if (path === '/api/meta') return route.fulfill({ json: { site_title: '测试', demo_mode: false,
        stale: false, available: true, refreshing: false, counts: {}, partdb_public_url: '' } });
      if (path === '/api/parts/77/stock') {
        reads++;
        return fail ? route.fulfill({ status: 503, json: { detail: { message: '库存读取失败' } } })
          : route.fulfill({ json: stock() });
      }
      if (path === '/api/parts/77') return route.fulfill({ json: { ...stock(), name: 'AD8000',
        mpn: '', description: '保留资料', manufacturer: null, category: null, footprint: null,
        core_parameters: [], datasheet_links: [], partdb_url: null, updated_at: null,
        parameters: [], manufacturer_url: null } });
      return route.fulfill({ json: [] });
    });
    await page.goto((process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173') + '/parts/77');
    await page.waitForSelector('.stock-card__number');
    await page.getByText(/库存最后更新：/).waitFor();
    assert.ok(reads >= 1);
    assert.equal(await page.getByText('库存可能过期', { exact: false }).count(), 0);

    amount = 3; revision++;
    await page.clock.runFor(30_000);
    await page.locator('.stock-card__number').filter({ hasText: /^3$/ }).waitFor();
    assert.match(await page.locator('.stock-location-list').innerText(), /3/);

    fail = true;
    await page.clock.runFor(30_000);
    assert.equal(await page.locator('.stock-card__number').innerText(), '3');
    assert.match(await page.locator('.stock-card__hint').filter({ hasText: '库存最后更新' }).innerText(), /库存最后更新：/);
    assert.equal(await page.getByText('库存读取失败', { exact: false }).count(), 0);
    assert.equal(await page.getByText('库存可能过期', { exact: false }).count(), 0);

    fail = false; amount = 14; revision++;
    await page.clock.runFor(30_000);
    await page.locator('.stock-card__number').filter({ hasText: /^14$/ }).waitFor();
    assert.match(await page.locator('.stock-location-list').innerText(), /14/);
  } finally {
    await browser.close();
  }
});
