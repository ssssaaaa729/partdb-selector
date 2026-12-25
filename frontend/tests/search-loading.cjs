const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('./helpers/local-browser.cjs');
const base = process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173';

test('站点状态与首批结果未返回时仍可提交新关键词', async () => {
  const browser = await chromium.launch({ headless: true,
    executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  const page = await browser.newPage();
  const searches = [];
  let release;
  const held = new Promise(resolve => { release = resolve; });
  const empty = { items: [], total: 0, page: 1, page_size: 12, stale: false, source_loaded_at: null, warnings: [] };
  try {
    await page.route('**/api/**', async route => {
      const path = new URL(route.request().url()).pathname;
      if (path === '/api/meta') {
        await held;
        return route.fulfill({ json: { demo_mode: true, available: true, counts: { parts: 1 } } });
      }
      if (path === '/api/parts/search') {
        const { q } = route.request().postDataJSON();
        searches.push(q);
        if (!q) await held;
        return route.fulfill({ json: empty });
      }
      return route.fulfill({ json: [] });
    });
    await page.goto(`${base}/search`);
    await page.getByText('正在从 Part-DB 读取器件…').waitFor({ timeout: 3500 });
    await page.getByRole('textbox', { name: '搜索器件' }).fill('LM358');
    await page.getByRole('button', { name: '搜索', exact: true }).click();
    await page.getByText('没有匹配的器件').waitFor({ timeout: 3500 });
    assert.deepEqual(searches, ['', 'LM358']);
  } finally {
    release();
    await browser.close();
  }
});
