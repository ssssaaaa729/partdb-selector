const { test } = require('node:test');
const assert = require('node:assert/strict');
const { chromium } = require('./helpers/local-browser.cjs');

test('真实演示 API 的库存通过搜索、详情和对比页面呈现', async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.SELECTOR_TEST_BROWSER || undefined });
  try {
    const page = await browser.newPage();
    const url = process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173';
    await page.goto(`${url}/search`);
    await page.waitForSelector('.part-card');
    assert.equal(await page.getByRole('heading', { name: '只看有数量库存／免计数库存' }).count(), 1);
    assert.equal(await page.locator('.filter-section').filter({ hasText: '只看有数量库存／免计数库存' }).innerText().then(text => /大于 0 或有免计数记录/.test(text)), true);
    const card = (name) => page.locator('.part-card').filter({
      has: page.getByRole('link', { name, exact: true }),
    });
    assert.equal(await card('LM358DR').locator('.stock-number').innerText(), '0');
    assert.equal(await card('LM324DR').locator('.stock-number').innerText(), '0');
    assert.equal(await card('OPA333AIDBVR').locator('.stock-number').innerText(), '免计数取用');
    assert.equal(await card('TL072CDR').locator('.stock-number').innerText(), '已计数 2 个，另有免计数库存');
    assert.equal(await card('GRM188R61E106KA73D').locator('.stock-number').innerText(), '120');
    const stockSwitch = page.locator('.search-sidebar .el-switch__core');
    await stockSwitch.click();
    await page.waitForFunction(() => ![...document.querySelectorAll('.part-card a')].some(link => link.textContent?.trim() === 'LM358DR'));
    assert.equal(await page.locator('.muted').filter({ hasText: /^共 4 个结果$/ }).count(), 1);
    assert.equal(await card('OPA333AIDBVR').locator('.stock-number').innerText(), '免计数取用');
    const sort = page.locator('.sort-select');
    await sort.click();
    await page.getByRole('option', { name: '库存从高到低（免计数靠后）' }).click();
    await page.waitForFunction(() => document.querySelector('.part-card a')?.textContent?.trim() === 'CC0603KRX7R9BB104');
    assert.equal(await page.locator('.muted').filter({ hasText: /^共 4 个结果$/ }).count(), 1);
    await stockSwitch.click();
    await page.waitForFunction(() => [...document.querySelectorAll('.part-card a')].some(link => link.textContent?.trim() === 'LM358DR'));
    await card('OPA333AIDBVR').getByRole('button', { name: '加入对比' }).click();
    await card('TL072CDR').getByRole('button', { name: '加入对比' }).click();
    await card('LM358DR').getByRole('button', { name: '加入对比' }).click();
    await card('TL072CDR').getByRole('link', { name: 'TL072CDR', exact: true }).click();
    await page.waitForSelector('.stock-location-list');
    assert.equal(await page.locator('.stock-card__number').innerText(), '已计数 2 个，另有免计数库存');
    const records = await page.locator('.stock-location-list li').allTextContents();
    assert.equal(records.length, 2);
    assert.match(records[0], /记录 #10041/);
    assert.match(records[1], /免计数取用.*记录 #10042/s);
    await page.goto(`${url}/parts/1002`);
    await page.waitForSelector('.stock-location-list');
    assert.equal(await page.locator('.stock-card__number').innerText(), '免计数取用');
    assert.match(await page.locator('.stock-card__hint').filter({ hasText: '实物以现场为准' }).innerText(), /实物以现场为准/);
    assert.equal(await page.locator('input').count(), 0);
    assert.equal(await page.getByRole('button', { name: /领用|归还/ }).count(), 0);
    await page.goto(`${url}/compare`);
    await page.waitForSelector('.compare-table');
    const stockRow = page.locator('tr').filter({ has: page.getByRole('rowheader', { name: '库存', exact: true }) });
    assert.deepEqual(await stockRow.locator('strong').allTextContents(), ['免计数取用', '已计数 2 个，另有免计数库存', '0']);
    await page.route('**/api/parts/1002', route => route.fulfill({
      status: 503, contentType: 'application/json', body: JSON.stringify({ detail: { message: '库存读取失败' } }),
    }));
    await page.goto(`${url}/parts/1002`);
    await page.waitForSelector('.page-state--error');
    assert.match(await page.locator('.page-state--error').innerText(), /库存读取失败/);
    assert.equal(await page.locator('.stock-card__number').count(), 0);
  } finally {
    await browser.close();
  }
});
