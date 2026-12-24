// All browser acceptance runs are restricted to a controlled loopback site.
const base = new URL(process.env.SELECTOR_TEST_URL || 'http://127.0.0.1:5173');
if (!['http:', 'https:'].includes(base.protocol)
    || !['127.0.0.1', 'localhost', '[::1]'].includes(base.hostname)
    || base.username || base.password) {
  throw new Error('Browser acceptance requires a controlled loopback SELECTOR_TEST_URL');
}
const runtime = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
module.exports.chromium = {
  async launch(options) {
    const browser = await runtime.chromium.launch(options);
    const newContext = browser.newContext.bind(browser);
    browser.newContext = async (contextOptions = {}) => {
      const context = await newContext({ ...contextOptions, serviceWorkers: 'block' });
      // Test-specific API mocks are installed later and take precedence. Any
      // unmocked HTTP request outside this exact local origin is aborted.
      await context.route('**/*', route => new URL(route.request().url()).origin === base.origin
        ? route.continue() : route.abort('blockedbyclient'));
      return context;
    };
    browser.newPage = async (pageOptions = {}) => (await browser.newContext(pageOptions)).newPage();
    return browser;
  },
};
