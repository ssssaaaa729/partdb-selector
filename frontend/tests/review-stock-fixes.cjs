// Review regressions execute the actual TS/SFC functions, without network or writes.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const ts = require('../node_modules/typescript');
const source = file => fs.readFileSync(path.join(__dirname, '../src', file), 'utf8');
const compile = text => ts.transpileModule(text, { compilerOptions: {
  target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS } }).outputText;

function detailHarness() {
  const view = source('views/PartDetailView.vue');
  const stock = { id: 77, stock: 6, stock_revision: '11', stock_stale: false,
    stock_state: 'known', locations: [{ record_id: 501, amount: 6, stock_state: 'known' }],
    stock_by_location: [{ record_id: 501, amount: 6, stock_state: 'known' }], pending_record_ids: [501] };
  const context = { detail: { value: stock }, stockRequestError: { value: '' },
    stockRefreshing: { value: true }, stockGeneration: 0, stockCommandsInFlight: 0,
    deferredRecoveryResults: [], remembered: [], retries: 0, document: { hidden: false } };
  context.rememberStock = stock => context.remembered.push(stock);
  context.retryCurrentStock = () => { context.retries++; };
  vm.createContext(context);
  const fields = view.match(/const stockFields = \[[\s\S]*?as const;/)[0];
  const functions = view.slice(view.indexOf('function applyStock'), view.indexOf('const recovery ='));
  vm.runInContext(compile(fields + '\n' + functions), context);
  return context;
}

test('review: older stale successful receipt cannot clear newer confirmed balance or bridge', () => {
  const h = detailHarness();
  h.recoveredResult({ status: 'succeeded', record_id: 501, stock: {
    id: 77, stock_revision: '10', stock_stale: true, stock: null, stock_state: 'unavailable' } });
  assert.equal(h.detail.value.stock, 6);
  assert.equal(h.detail.value.stock_by_location[0].amount, 6);
  assert.equal(h.detail.value.stock_revision, '11');
  assert.equal(h.detail.value.stock_stale, false);
  assert.equal(h.remembered.length, 0);
  assert.equal(h.stockGeneration, 0);
});

test('review: receipt without sortable stock evidence keeps balance and requests real refresh', () => {
  const h = detailHarness();
  h.recoveredResult({ status: 'succeeded', record_id: 501, stock: null });
  assert.equal(h.detail.value.stock, 6);
  assert.equal(h.remembered.length, 0);
  assert.equal(h.retries, 1);
  assert.match(h.stockRequestError.value, /库存余额尚未核实/);
});

test('review: newer source observation accepts a legitimate return, not a numerical minimum', () => {
  const h = detailHarness();
  assert.equal(h.applyStock({ ...h.detail.value, stock: 14, stock_revision: '12' }), true);
  assert.equal(h.detail.value.stock, 14);
  assert.equal(h.remembered.length, 1);
});

async function flush() { for (let i = 0; i < 25; i++) await Promise.resolve(); }
function recoveryHarness(commands = []) {
  const context = { exports: {}, registered: [], received: [], calls: [], forgotten: [], callbacks: [],
    now: 0, timers: new Map(), serial: 0, cleanup: () => {},
    AbortController, Date, Error, Number, Promise,
    document: { hidden: false, addEventListener() {}, removeEventListener() {} },
    navigator: { onLine: true }, window: { addEventListener() {}, removeEventListener() {} },
    ref: value => ({ value }), computed: get => ({ get value() { return get(); } }),
    ApiError: class ApiError extends Error {},
    savedOperations: () => commands,
    validOperation: () => true,
    sameOperation: (a, b) => ['operation_id', 'part_id', 'record_id', 'direction', 'quantity'].every(k => a[k] === b[k]),
    rememberOperation: () => true,
  };
  context.forgetOperation = id => context.forgotten.push(id);
  context.watch = (get, run) => run(get(), undefined, cleanup => { context.cleanup = cleanup; });
  context.setTimeout = (run, delay) => { const id = ++context.serial;
    context.timers.set(id, { at: context.now + delay, run }); return id; };
  context.clearTimeout = id => context.timers.delete(id);
  context.api = { getPendingStockOperations: async () => [],
    getStockOperation: async (id, signal) => {
      context.calls.push(id);
      const command = commands.find(c => c.operation_id === id);
      if (command.record_id !== 503) await new Promise((resolve, reject) => {
        const timer = context.setTimeout(resolve, 12000);
        signal.addEventListener('abort', () => { context.clearTimeout(timer); reject(new Error('abort')); }, { once: true });
      });
      return { ...command, status: command.record_id === 503 ? 'succeeded' : 'pending',
        stock: null, message: 'verified' };
    } };
  vm.createContext(context);
  const code = source('composables/useStockOperationRecovery.ts').replace(/^import[\s\S]*?;\r?\n/gm, '');
  vm.runInContext(compile(code), context);
  context.recovery = context.exports.useStockOperationRecovery(() => 77, result => context.received.push(result),
    () => context.callbacks.push('started'), () => context.callbacks.push('settled'));
  context.advance = async milliseconds => {
    await flush();
    const end = context.now + milliseconds;
    for (;;) {
      const next = [...context.timers.entries()].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
      if (!next) break;
      context.now = next[1].at;
      context.timers.delete(next[0]);
      next[1].run();
      await flush();
    }
    context.now = end;
    await flush();
  };
  return context;
}

test('review: empty recovery polling never invalidates a 12-second normal stock read', async () => {
  const h = recoveryHarness();
  await h.advance(12000);
  assert.equal(h.received.length, 0);
  assert.equal(h.callbacks.length, 0);
  assert.equal(h.recovery.checking.value, false);
  h.cleanup();
});

test('review: slow A/B cannot starve C terminal lookup; each request has its own budget', async () => {
  const commands = [501, 502, 503].map(record_id => ({ operation_id: `review_operation_${record_id}`,
    part_id: 77, record_id, direction: 'take', quantity: 2 }));
  const h = recoveryHarness(commands);
  await flush();
  assert.deepEqual(h.calls, commands.map(c => c.operation_id));
  assert.ok(h.received.some(result => result.record_id === 503 && result.status === 'succeeded'));
  assert.ok(h.forgotten.includes(commands[2].operation_id));
  await h.advance(65000);
  assert.ok(h.calls.filter(id => id === commands[0].operation_id).length >= 3);
  assert.equal(h.recovery.pendingRecordIds.value.length, 2);
  h.cleanup();
});
